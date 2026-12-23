#!/usr/bin/env python3
"""Clean up the commits that are not pushed: fold each group of the Record Clerk of a QC shift into one commit.

It refuses a range that it must not rewrite. Then it sweeps the worktrees,
the branches, and the scratch folders that binc made.

Usage: qc_cleanup.py --groups FILE (--map FILE [--check CMD] | --dry-run) --base REF [--repo DIR]
       | --sweep [--dry-run] [--repo DIR] | --made PATH... [--repo DIR] | --print-base [--repo DIR] | --selftest
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

PLUGIN_DIR = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(PLUGIN_DIR / "scripts"))
from binc_state import git_common_dir, instance_info, state_dir, write_whole  # noqa: E402
from commit_message import message_faults  # noqa: E402

# Seconds for one run of the check command. A run that reaches it fails the check.
CHECK_TIMEOUT_S = 1800


@dataclass
class QcCleanupParams:
    """Inputs of QcCleanup.

    Attributes:
        groups: JSON file of the groups: history groups, the oldest commit first, or groups with paths, in the new
            order. None with print_base, sweep, or made.
        base: The commit before the first commit of the range. A run with groups needs it.
        repo: Root of the git repository.
        map: File for the map of each old hash to its new hash. A run with groups that is not a dry run needs it.
        dry_run: Run each check, print each group, and change nothing.
        print_base: Print the base of the commits that are not pushed, and clean up nothing.
        check: Shell command that must pass in a worktree of each new commit but the last one. Groups with paths
            need it, except in a dry run.
        sweep: Remove the worktrees, the branches, and the scratch folders that binc made, and fold nothing.
        made: Paths of linked worktrees to record in made.json, so that the sweep removes them.
    """

    groups: Path | None = None
    base: str | None = None
    repo: Path = field(default_factory=Path.cwd)
    map: Path | None = None
    dry_run: bool = False
    print_base: bool = False
    check: str | None = None
    sweep: bool = False
    made: list[str] | None = None


class QcCleanupError(Exception):
    """A refusal of QcCleanup. Its text is the reason, without the qc_cleanup: prefix."""


class QcCleanup:
    def __init__(self, params: QcCleanupParams | None = None) -> None:
        self.params = params if params is not None else QcCleanupParams()

    def run(self) -> None:
        """Print the base, record worktrees, sweep, or check the groups and then print them or fold them.

        A run with groups that is not a dry run sweeps after the fold. A refusal before the fold raises
        QcCleanupError with its reason, and leaves the repository as it was.
        """
        if self.params.print_base:
            print(self.unpushed_base())
            return
        if self.params.made is not None:
            self.record()
            return
        if self.params.sweep:
            self.sweep(None)
            return
        branch, head, base, groups = self.check()
        count = sum(len(commits) for commits, _, _ in groups)
        if self.params.dry_run:
            for n, (commits, message, files) in enumerate(groups, 1):
                noun = "commit" if len(commits) == 1 else "commits"
                subject = message.splitlines()[0]
                if files is not None:
                    file_noun = "file" if len(files) == 1 else "files"
                    print(f"group {n}: {len(commits)} {noun}, {len(files)} {file_noun}, {subject}")
                else:
                    first, last = (self.git("rev-parse", "--short", commit) for commit in (commits[0], commits[-1]))
                    print(f"group {n}: {len(commits)} {noun}, {first}^..{last}, {subject}")
                for fault in message_faults(message):
                    print(f"long: group {n}: {fault}")
            print(f"qc_cleanup: dry run, {count} commits into {len(groups)}, no change")
            return
        # The sweep reads made.json after the branch moves, so a bad file must refuse before it moves.
        self.made_entries(state_dir(self.params.repo) / "made.json")
        folded = self.fold(branch, head, base, groups)
        if folded:
            print(f"qc_cleanup: folded {count} commits into {len(groups)}. Old HEAD: "
                  f"{self.git('rev-parse', '--short', head)}. New HEAD: {self.git('rev-parse', '--short', 'HEAD')}.")
        else:
            print("qc_cleanup: no change, each group keeps its commit")
        self.sweep(head if folded else None)

    def git(self, *args: str, env: dict[str, str] | None = None, stdin: str | None = None) -> str:
        """Run git in the repository, and return its stripped stdout. A failure raises CalledProcessError."""
        return subprocess.run(["git", "-C", str(self.params.repo), *args], env=env, input=stdin, capture_output=True,
                              text=True, check=True).stdout.strip()

    def names(self, *args: str) -> list[str]:
        """Run git in the repository, and return each entry of its stdout, which -z separates with NUL."""
        stdout = subprocess.run(["git", "-C", str(self.params.repo), *args], capture_output=True, text=True,
                                check=True).stdout
        return [name for name in stdout.split("\0") if name]

    def probe(self, *args: str) -> str | None:
        """Run git in the repository, and return its stripped stdout, or None when git fails."""
        result = subprocess.run(["git", "-C", str(self.params.repo), *args], capture_output=True, text=True)
        return result.stdout.strip() if result.returncode == 0 else None

    def unpushed_base(self) -> str:
        """Return the full hash of the merge-base of HEAD and the upstream, or else of HEAD and the default branch.

        The default branch is the target of origin/HEAD, or else main. Raise QcCleanupError when neither gives a base.
        """
        other = self.probe("rev-parse", "-q", "--verify", "@{upstream}")
        if other is None:
            default = self.probe("symbolic-ref", "-q", "refs/remotes/origin/HEAD") or "main"
            other = self.probe("rev-parse", "-q", "--verify", f"{default}^{{commit}}")
        base = self.probe("merge-base", "HEAD", other) if other else None
        if not base:
            raise QcCleanupError("no base: give --base")
        return base

    def check(self) -> tuple[str, str, str, list[tuple[list[str], str, list[str] | None]]]:
        """Check the conditions of a cleanup in a fixed order. Raise QcCleanupError with the reason of the first
        that fails.

        History groups cover the range in history order. Groups with paths cover it in any order, and each file
        that the range changes is under the paths of exactly one group.

        Returns:
            The ref of the branch, the full hash of HEAD, the full hash of the base, and for each group its full
            hashes in history order, its message, and the changed files that it owns, or None for a history group.
        """
        base_name = self.params.base
        branch = self.probe("symbolic-ref", "-q", "HEAD")
        if branch is None:
            raise QcCleanupError("HEAD is not on a branch")
        if self.git("status", "--porcelain"):
            raise QcCleanupError("the tree has uncommitted changes")
        head = self.git("rev-parse", "HEAD")
        base = self.probe("rev-parse", "-q", "--verify", f"{base_name}^{{commit}}")
        if base is None:
            raise QcCleanupError(f"the base {base_name} is not a commit")
        if self.probe("merge-base", "--is-ancestor", base, head) is None:
            raise QcCleanupError(f"the base {base_name} is not an ancestor of HEAD")
        merges = self.git("rev-list", "--min-parents=2", f"{base}..{head}").split()
        if merges:
            raise QcCleanupError(f"the range holds the merge commit {merges[0]}")
        commits = self.git("rev-list", "--reverse", f"{base}..{head}").split()
        unpushed = set(self.git("rev-list", f"{base}..{head}", "--not", "--remotes").split())
        pushed = [commit for commit in commits if commit not in unpushed]
        if pushed:
            raise QcCleanupError(f"the commit {pushed[0]} is on a remote, and a pushed commit never folds")
        try:
            entries = json.loads(self.params.groups.read_text())["groups"]
        except (OSError, ValueError, KeyError, TypeError) as error:
            raise QcCleanupError(f"cannot read the groups from {self.params.groups}: {error!r}") from error
        if not isinstance(entries, list):
            raise QcCleanupError(f"the groups entry of {self.params.groups} is not a list")
        for n, entry in enumerate(entries, 1):
            if not isinstance(entry, dict):
                raise QcCleanupError(f"group {n} is not a JSON object")
            if not entry.get("commits"):
                raise QcCleanupError(f"group {n} has no commits")
            if not isinstance(entry["commits"], list) or not all(isinstance(name, str) for name in entry["commits"]):
                raise QcCleanupError(f"the commits of group {n} are not a list of texts")
            if not isinstance(entry.get("message", ""), str):
                raise QcCleanupError(f"the message of group {n} is not a text")
            if not entry.get("message", "").strip():
                raise QcCleanupError(f"group {n} has no message")
            paths = entry.get("paths")
            if paths is not None and (not isinstance(paths, list) or not all(isinstance(path, str) for path in paths)):
                raise QcCleanupError(f"the paths of group {n} are not a list of texts")
        with_paths = [n for n, entry in enumerate(entries, 1) if entry.get("paths") is not None]
        without = [n for n in range(1, len(entries) + 1) if n not in with_paths]
        if with_paths and without:
            raise QcCleanupError(f"group {with_paths[0]} has paths, and group {without[0]} has none")
        groups = []
        for n, entry in enumerate(entries, 1):
            full = []
            for name in entry["commits"]:
                # A full hash of any object, or of no object, resolves without ^{commit}.
                resolved = self.probe("rev-parse", "-q", "--verify", f"{name}^{{commit}}")
                if resolved is None:
                    raise QcCleanupError(f"group {n} names the unknown commit {name}")
                full.append(resolved)
            groups.append(full)
        messages = [entry["message"].strip() for entry in entries]
        if not with_paths:
            if [commit for full in groups for commit in full] != commits:
                raise QcCleanupError(f"the groups do not cover {base_name}..HEAD exactly, in history order")
            return branch, head, base, [(full, message, None) for full, message in zip(groups, messages)]
        owned: list[list[str]] = [[] for _ in entries]
        for name in self.names("diff", "--name-only", "--no-renames", "-z", base, head):
            # A path owns a file when it is the file, or a folder above it. A path is not a glob.
            owners = [n for n, entry in enumerate(entries, 1)
                      if any(name == path.rstrip("/") or name.startswith(path.rstrip("/") + "/")
                             for path in entry["paths"])]
            if not owners:
                raise QcCleanupError(f"the file {name} is in no group")
            if len(owners) > 1:
                raise QcCleanupError(f"the file {name} is in group {owners[0]} and in group {owners[1]}")
            owned[owners[0] - 1].append(name)
        for n, files in enumerate(owned, 1):
            if not files:
                raise QcCleanupError(f"group {n} owns no changed file")
        if sorted(commit for full in groups for commit in full) != sorted(commits):
            raise QcCleanupError(f"the groups do not cover {base_name}..HEAD exactly")
        if not self.params.dry_run and self.params.check is None:
            raise QcCleanupError("groups with paths need --check")
        order = {commit: k for k, commit in enumerate(commits)}
        return branch, head, base, [(sorted(full, key=order.__getitem__), message, files)
                                    for full, message, files in zip(groups, messages, owned)]

    def fold(self, branch: str, head: str, base: str, groups: list[tuple[list[str], str, list[str] | None]]) -> bool:
        """Build one commit for each group on base, run the check on each new commit but the last, then move
        the branch from head to the last one.

        A history group takes the tree of its last commit. A group with paths takes the tree of path_trees. A group
        of one commit keeps it when its message, its parent, and its tree stay. A new commit has the author of the
        newest commit of its group. The branch moves only when the new tip has the tree of head, and its reflog
        holds head.

        Returns:
            True when the branch moved, or False when each group keeps its commit.
        """
        if groups[0][2] is None:
            trees = [self.git("rev-parse", f"{commits[-1]}^{{tree}}") for commits, _, _ in groups]
        else:
            trees = self.path_trees(base, head, groups)
        tip, tips = base, []
        mapping: dict[str, str] = {}
        for (commits, message, _), tree in zip(groups, trees):
            last = commits[-1]
            if len(commits) == 1 and self.git("rev-parse", f"{last}^") == tip \
                    and self.git("log", "-1", "--format=%B", last) == message \
                    and self.git("rev-parse", f"{last}^{{tree}}") == tree:
                tip = last
            else:
                # The raw date keeps the time zone of the author.
                name, email, date = self.git("log", "-1", "--date=raw", "--format=%an%x00%ae%x00%ad",
                                             last).split("\0")
                env = dict(os.environ, GIT_AUTHOR_NAME=name, GIT_AUTHOR_EMAIL=email, GIT_AUTHOR_DATE=date)
                tip = self.git("commit-tree", tree, "-p", tip, "-m", message, env=env)
                mapping.update(dict.fromkeys(commits, tip))
            tips.append(tip)
        if tip == head:
            return False
        if self.git("rev-parse", f"{tip}^{{tree}}") != self.git("rev-parse", f"{head}^{{tree}}"):
            raise QcCleanupError(f"the new tip {tip} has another tree, and the branch did not move")
        if self.params.check is not None:
            self.run_checks(tips[:-1])
        try:
            self.params.map.write_text(json.dumps({"map": mapping}, indent=2) + "\n")
        except OSError as error:
            raise QcCleanupError(f"cannot write the map to {self.params.map}: {error.strerror}") from error
        try:
            self.git("update-ref", "-m", "binc qc cleanup", branch, tip, head)
        except subprocess.CalledProcessError:
            self.params.map.unlink()
            raise
        return True

    def path_trees(self, base: str, head: str, groups: list[tuple[list[str], str, list[str] | None]]) -> list[str]:
        """Return the tree of each group with paths, in a temporary index that no other git call uses.

        The tree of a group is the tree before it, with each file that the group owns at its version in head. A
        file that head does not have leaves the tree. The first group starts from the tree of base.
        """
        top = self.git("rev-parse", "--show-toplevel")
        entries = {line.split("\t", 1)[1]: line for line in self.names("ls-tree", "-r", "-z", "--full-tree", head)}
        # Mode 0 removes the path from the index.
        removed = f"0 {'0' * len(head)}\t"
        trees = []
        with tempfile.TemporaryDirectory() as temp:
            env = dict(os.environ, GIT_INDEX_FILE=str(Path(temp) / "index"))
            self.git("read-tree", base, env=env)
            for _, _, files in groups:
                info = "".join(f"{entries.get(name, removed + name)}\0" for name in files)
                self.git("-C", top, "update-index", "-z", "--index-info", env=env, stdin=info)
                trees.append(self.git("write-tree", env=env))
        return trees

    def shift_root(self) -> Path:
        """Return the folder that holds the shift folders of the instance: binc/qc, or binc/qc-<name>."""
        info = instance_info(state_dir(self.params.repo))
        return git_common_dir(self.params.repo) / "binc" / ("qc" if info is None else f"qc-{info['name']}")

    def run_checks(self, tips: list[str]) -> None:
        """Run the check command with sh -c in a detached worktree of each commit, one at a time.

        Raise QcCleanupError for the first run that fails. The worktree goes after each run.
        """
        place = self.shift_root() / ".check"
        if place.exists():
            self.git("worktree", "remove", "--force", str(place))
        env = {key: value for key, value in os.environ.items() if key != "GIT_INDEX_FILE"}
        for n, tip in enumerate(tips, 1):
            self.git("worktree", "add", "--detach", str(place), tip)
            try:
                # The output of the check goes to stderr, so that stdout keeps only the lines of the tool.
                code = subprocess.run(["sh", "-c", self.params.check], cwd=place, env=env, stdout=sys.stderr,
                                      timeout=CHECK_TIMEOUT_S).returncode
            except subprocess.TimeoutExpired:
                raise QcCleanupError(f"the check failed on group {n}: it ran for {CHECK_TIMEOUT_S} s, and the "
                                     "branch did not move") from None
            finally:
                self.git("worktree", "remove", "--force", str(place))
            if code != 0:
                raise QcCleanupError(f"the check failed on group {n} with exit status {code}, and the branch did "
                                     "not move")

    def worktrees(self) -> list[dict[str, str]]:
        """Return each entry of git worktree list --porcelain, the main worktree first, with each line as a key and
        its value."""
        return [dict((line.split(" ", 1) + [""])[:2] for line in block.splitlines())
                for block in self.git("worktree", "list", "--porcelain").split("\n\n")]

    def made_entries(self, made: Path) -> list[dict]:
        """Return the entries of made.json, or [] when the file does not exist."""
        if not made.is_file():
            return []
        try:
            entries = json.loads(made.read_text())["worktrees"]
        except (OSError, ValueError, KeyError, TypeError) as error:
            raise QcCleanupError(f"cannot read the worktrees from {made}: {error!r}") from error
        if not isinstance(entries, list) or not all(isinstance(entry, dict) and isinstance(entry.get("path"), str)
                                                    for entry in entries):
            raise QcCleanupError(f"the worktrees entry of {made} is not a list of objects with a path")
        return entries

    def record(self) -> None:
        """Add each path of made to made.json in the state folder, with the branch of its worktree.

        Each path must be a linked worktree of the repository. A path that the file holds stays one entry. A dry run
        refuses, so that it records nothing.
        """
        if self.params.dry_run:
            raise QcCleanupError("--made does not take --dry-run")
        linked = {Path(entry["worktree"]).resolve(): entry for entry in self.worktrees()[1:]}
        found = []
        for path in self.params.made:
            entry = linked.get(Path(path).resolve())
            if entry is None:
                raise QcCleanupError(f"{path} is not a linked worktree of this repository")
            found.append(entry)
        made = state_dir(self.params.repo) / "made.json"
        entries = self.made_entries(made)
        known = {Path(entry["path"]).resolve() for entry in entries}
        for entry in found:
            if Path(entry["worktree"]).resolve() not in known:
                entries.append({"path": entry["worktree"], "branch": entry.get("branch")})
                known.add(Path(entry["worktree"]).resolve())
        made.parent.mkdir(parents=True, exist_ok=True)
        write_whole(made, json.dumps({"worktrees": entries}, indent=2) + "\n")
        print(f"qc_cleanup: recorded {len(found)} worktrees")

    def sweep(self, old_head: str | None, only: set[str] | None = None) -> list[tuple[str, str]]:
        """Remove the worktrees, the branches, and the scratch folders that binc made, and print a line for each.

        The candidates are each linked worktree under the shift root, and each recorded worktree, but never the
        tree of the repository. A candidate with changes goes only when the tree of the repository holds the same
        bytes for each changed path. The branch of a recorded worktree goes when no worktree uses it and HEAD,
        old_head, or a remote holds each of its commits. With only, an item goes only when only holds its path or
        its ref. A dry run changes nothing.

        Returns:
            The kind and the path or the ref of each item that went, or that a dry run would remove.
        """
        dry_run = self.params.dry_run
        removed, kept = ("would remove", "would keep") if dry_run else ("removed", "kept")
        if not dry_run:
            self.git("worktree", "prune")
        state = state_dir(self.params.repo)
        made = state / "made.json"
        entries = self.made_entries(made)
        recorded = {Path(entry["path"]).resolve() for entry in entries}
        root = self.shift_root()
        top = Path(self.git("rev-parse", "--show-toplevel")).resolve()
        # A dry run does not prune, so it skips the entries that the prune removes.
        listed = [entry for entry in self.worktrees() if "prunable" not in entry]
        gone: set[Path] = set()
        items: list[tuple[str, str]] = []
        for entry in listed[1:]:
            path = Path(entry["worktree"]).resolve()
            if path == top or not (path.is_relative_to(root) or path in recorded) \
                    or (only is not None and entry["worktree"] not in only):
                continue
            try:
                status = self.names("-C", entry["worktree"], "status", "--porcelain=v1", "-z", "-uall")
                changed, k = [], 0
                while k < len(status):
                    changed.append(status[k][3:])
                    # A rename or a copy gives its source path as the next entry.
                    if "R" in status[k][:2] or "C" in status[k][:2]:
                        k += 1
                        changed.append(status[k])
                    k += 1
                if not all(self.merged(path / name, top / name) for name in changed):
                    print(f"qc_cleanup: {kept} worktree {entry['worktree']}: it has changes")
                    continue
                if not dry_run:
                    self.git("worktree", "remove", *(["--force"] if changed else []), entry["worktree"])
            except subprocess.CalledProcessError as error:
                print(f"qc_cleanup: {kept} worktree {entry['worktree']}: {error.stderr.strip()}")
                continue
            print(f"qc_cleanup: {removed} worktree {entry['worktree']}")
            gone.add(path)
            items.append(("worktree", entry["worktree"]))
        used = {entry.get("branch") for entry in listed if Path(entry["worktree"]).resolve() not in gone}
        branches = 0
        for entry in entries:
            ref = entry.get("branch")
            if not isinstance(ref, str) or self.probe("rev-parse", "-q", "--verify", ref) is None \
                    or (only is not None and ref not in only):
                continue
            name = ref.removeprefix("refs/heads/")
            if ref in used:
                print(f"qc_cleanup: {kept} branch {name}: a worktree uses it")
            elif self.git("rev-list", "-1", ref, "--not", "HEAD", *([old_head] if old_head else []), "--remotes"):
                print(f"qc_cleanup: {kept} branch {name}: it holds commits that HEAD does not")
            else:
                if not dry_run:
                    self.git("branch", "-D", name)
                print(f"qc_cleanup: {removed} branch {name}")
                branches += 1
                items.append(("recorded branch", ref))
        if not dry_run and entries:
            alive = {Path(entry["worktree"]).resolve() for entry in listed} - gone
            entries = [entry for entry in entries if Path(entry["path"]).resolve() in alive
                       or (isinstance(entry.get("branch"), str)
                           and self.probe("rev-parse", "-q", "--verify", entry["branch"]) is not None)]
            if entries:
                write_whole(made, json.dumps({"worktrees": entries}, indent=2) + "\n")
            else:
                made.unlink()
        scratch = state / "scratch"
        # The sweep follows no link, neither the scratch folder nor an entry in it, so it removes nothing outside
        # the state folder.
        folders = sorted(path for path in scratch.iterdir() if path.is_dir() and not path.is_symlink()
                         and (only is None or str(path) in only)) \
            if scratch.is_dir() and not scratch.is_symlink() else []
        for path in folders:
            if not dry_run:
                shutil.rmtree(path)
            print(f"qc_cleanup: {removed} scratch folder {path}")
            items.append(("scratch folder", str(path)))
        counts = f"{len(gone)} worktrees, {branches} branches, {len(folders)} scratch folders"
        print(f"qc_cleanup: dry run, would sweep {counts}" if dry_run else f"qc_cleanup: swept {counts}")
        return items

    def merged(self, candidate: Path, tree: Path) -> bool:
        """Return True when both paths hold the same bytes, or when neither exists."""
        if not os.path.lexists(candidate) and not os.path.lexists(tree):
            return True
        return candidate.is_file() and tree.is_file() and candidate.read_bytes() == tree.read_bytes()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0],
                                     argument_default=argparse.SUPPRESS)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--groups", type=Path,
                      help='JSON file {"groups": [{"commits": [...], "message": "...", "paths": [...]}]}. Without '
                           '"paths", the oldest commit first. With "paths" in each group, the new order.')
    mode.add_argument("--print-base", action="store_true",
                      help="Print the base of the commits that are not pushed, and clean up nothing.")
    mode.add_argument("--sweep", action="store_true",
                      help="Remove the worktrees, the branches, and the scratch folders that binc made, and fold "
                           "nothing. A run with --groups that is not a dry run also sweeps.")
    mode.add_argument("--made", nargs="+", metavar="PATH",
                      help="Record each linked worktree, so that the sweep removes it and its branch.")
    mode.add_argument("--selftest", action="store_true", help="Run the self-test, and clean up nothing.")
    parser.add_argument("--base", help="The commit before the first commit of the first group. --groups needs it.")
    parser.add_argument("--map", type=Path, help="File for the map of each old hash to its new hash.")
    parser.add_argument("--check",
                        help="Shell command that must pass in a worktree of each new commit but the last one, before "
                             "the branch moves. Groups with paths need it, except in a dry run.")
    parser.add_argument("--dry-run", action="store_true",
                        help="Run the checks of the groups, print each group or each item of the sweep, "
                        "and change nothing. --check does not run. After the line of a group, a long: line "
                        "gives each limit that its message breaks.")
    parser.add_argument("--repo", type=Path, help="Root of the git repository. Default: the current folder.")
    args = vars(parser.parse_args())
    if args.pop("selftest", False):
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import qc_cleanup_test
        qc_cleanup_test.selftest()
        return
    if "groups" in args and "base" not in args:
        parser.error("--groups needs --base")
    if "groups" in args and "map" not in args and "dry_run" not in args:
        parser.error("--groups needs --map or --dry-run")
    try:
        QcCleanup(QcCleanupParams(**args)).run()
    except QcCleanupError as error:
        sys.exit(f"qc_cleanup: {error}")
    except subprocess.CalledProcessError as error:
        sys.exit(f"qc_cleanup: {' '.join(error.cmd)} failed: {error.stderr.strip()}")


if __name__ == "__main__":
    main()
