#!/usr/bin/env python3
"""Start a tiger team, or put the commits of each tiger team branch on the main branch, with no merge commit.

Usage: teams.py start [--repo DIR] PLAN TEAM | sync [--repo DIR] --map FILE BRANCH... | --selftest
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

PLUGIN_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN_DIR / "skills" / "qc" / "scripts"))
from binc_state import git_common_dir  # noqa: E402
from qc_cleanup import QcCleanup, QcCleanupError, QcCleanupParams  # noqa: E402


@dataclass
class TeamsParams:
    """Inputs of Teams.

    Attributes:
        map: File for the map of each old hash to its new hash. The sync needs it. None for start.
        branches: Tiger team branches to put on the main branch, in this order.
        repo: The main tree. Its branch is the main branch.
        plan: The plan file of the tiger team that start makes. Its name ends in _plan.md.
        team: The tiger team that start makes. A line - **Tiger team:** <team> of the plan names it.
    """

    map: Path | None = None
    branches: list[str] = field(default_factory=list)
    repo: Path = field(default_factory=Path.cwd)
    plan: Path | None = None
    team: str | None = None


class TeamsError(Exception):
    """A refusal of Teams. Its text is the reason, without the teams: prefix."""


class Teams:
    def __init__(self, params: TeamsParams | None = None) -> None:
        self.params = params if params is not None else TeamsParams()

    def start(self) -> None:
        """Make the shift folder, the branch, and the worktree of the team at HEAD, and record the worktree for the sweep.

        The last line of stdout is the worktree. A refusal of a check raises TeamsError with its reason.
        A failed git command, such as a second start, raises CalledProcessError. When the record fails,
        the worktree and the branch go, and the shift folder stays.
        """
        repo, plan, team = self.params.repo, self.params.plan, self.params.team
        if self.git(repo, "status", "--porcelain"):
            raise TeamsError("the main tree has uncommitted changes")
        try:
            lines = plan.read_text().splitlines()
        except (OSError, UnicodeDecodeError) as error:
            raise TeamsError(f"cannot read the plan {plan}: {getattr(error, 'strerror', None) or error}") from error
        if f"- **Tiger team:** {team}" not in map(str.strip, lines):
            raise TeamsError(f"the plan {plan} has no line - **Tiger team:** {team}")
        stem = plan.name.removesuffix("_plan.md")
        shift = git_common_dir(repo) / "binc" / "qc" / f"binc-{stem}-{team}"
        shift.mkdir(parents=True, exist_ok=True)
        tree, branch = shift / "worktree", f"binc/{stem}/{team}"
        self.git(repo, "worktree", "add", "-q", "-b", branch, str(tree), "HEAD")
        try:
            QcCleanup(QcCleanupParams(repo=repo, made=[str(tree)])).record()
        except BaseException as error:
            self.probe(repo, "worktree", "remove", "--force", str(tree))
            self.probe(repo, "branch", "-D", branch)
            if not isinstance(error, QcCleanupError):
                raise
            raise TeamsError(f"cannot record the worktree {tree}: {error}. The worktree and the branch {branch} "
                             "are removed") from error
        print(tree)

    def sync(self) -> None:
        """Rebase each branch on the tip of the branches before it, then fast-forward the main branch to the last tip.

        A branch that holds the tip stays as it is. A refusal raises TeamsError with its reason. After a refusal or
        an interrupt, each branch is at its old tip, the main branch did not move, and no map file of the sync stays.
        """
        trees = self.check()
        tip = self.git(self.params.repo, "rev-parse", "HEAD")
        lines: list[str] = []
        mapping: dict[str, str] = {}
        # The worktree and the old tip of each branch that the sync started to rebase.
        rebased: list[tuple[Path, str]] = []
        try:
            for branch in self.params.branches:
                tree, old_tip = trees[branch], self.git(self.params.repo, "rev-parse", f"refs/heads/{branch}")
                if self.probe(self.params.repo, "merge-base", "--is-ancestor", tip, old_tip) is not None:
                    lines.append(f"teams: {branch}: fast-forward")
                    tip = old_tip
                    continue
                old = self.git(self.params.repo, "rev-list", "--reverse", f"{tip}..{old_tip}").split()
                rebased.append((tree, old_tip))
                self.rebase(branch, tree, tip)
                new_tip = self.git(tree, "rev-parse", "HEAD")
                new = self.git(self.params.repo, "rev-list", "--reverse", f"{tip}..{new_tip}").split()
                if len(new) != len(old):
                    raise TeamsError(f"the rebase of {branch} gave {len(new)} commits for its {len(old)} commits, "
                                       "and no branch moved")
                mapping.update(zip(old, new))
                lines.append(f"teams: {branch}: rebased {len(new)} commits")
                tip = new_tip
            # A write that stops part-way leaves only the temporary file, and the cleanup removes it.
            temp = self.params.map.with_name(f".{self.params.map.name}.{os.getpid()}")
            try:
                temp.write_text(json.dumps({"map": mapping}, indent=2) + "\n")
                os.replace(temp, self.params.map)
            except BaseException as error:
                with contextlib.suppress(OSError):
                    temp.unlink()
                if not isinstance(error, OSError):
                    raise
                raise TeamsError(f"cannot write the map to {self.params.map}: {error.strerror}, and no branch "
                                   "moved") from error
            try:
                self.git(self.params.repo, "merge", "-q", "--ff-only", tip)
            except BaseException:
                with contextlib.suppress(OSError):
                    self.params.map.unlink()
                raise
        except BaseException:
            for tree, old_tip in reversed(rebased):
                self.probe(tree, "rebase", "--abort")
                self.git(tree, "reset", "-q", "--keep", old_tip)
            raise
        lines.append(f"teams: HEAD is {self.git(self.params.repo, 'rev-parse', '--short', 'HEAD')}")
        print("\n".join(lines))

    def git(self, tree: Path, *args: str) -> str:
        """Run git in tree, and return its stripped stdout. A failure raises CalledProcessError."""
        return subprocess.run(["git", "-C", str(tree), *args], capture_output=True, text=True,
                              check=True).stdout.strip()

    def probe(self, tree: Path, *args: str) -> str | None:
        """Run git in tree, and return its stripped stdout, or None when git fails."""
        result = subprocess.run(["git", "-C", str(tree), *args], capture_output=True, text=True)
        return result.stdout.strip() if result.returncode == 0 else None

    def check(self) -> dict[str, Path]:
        """Check the main tree and each branch. Raise TeamsError with the reason of the first check that fails.

        Returns:
            The worktree of each branch.
        """
        repo = self.params.repo
        if self.probe(repo, "symbolic-ref", "-q", "HEAD") is None:
            raise TeamsError("HEAD is not on a branch")
        if self.git(repo, "status", "--porcelain"):
            raise TeamsError("the main tree has uncommitted changes")
        entries = [dict((line.split(" ", 1) + [""])[:2] for line in block.splitlines())
                   for block in self.git(repo, "worktree", "list", "--porcelain").split("\n\n")]
        # A prunable entry has no folder, so it is no worktree.
        worktrees = {entry["branch"]: Path(entry["worktree"]) for entry in entries
                     if "branch" in entry and "prunable" not in entry}
        trees = {}
        for branch in self.params.branches:
            if self.probe(repo, "rev-parse", "-q", "--verify", f"refs/heads/{branch}") is None:
                raise TeamsError(f"the branch {branch} does not exist")
            tree = worktrees.get(f"refs/heads/{branch}")
            if tree is None:
                raise TeamsError(f"the branch {branch} has no worktree")
            if self.git(tree, "status", "--porcelain"):
                raise TeamsError(f"the worktree of {branch} has uncommitted changes")
            trees[branch] = tree
        return trees

    def rebase(self, branch: str, tree: Path, tip: str) -> None:
        """Rebase branch on tip in its worktree. When the rebase stops, abort it, and raise TeamsError.

        The error names the branch and each file in conflict.
        """
        # The config rebase.updateRefs can move other branches, and a failure restores only the rebased branches.
        result = subprocess.run(["git", "-C", str(tree), "rebase", "-q", "--no-update-refs", tip],
                                capture_output=True, text=True)
        if result.returncode == 0:
            return
        conflicts = self.probe(tree, "diff", "--name-only", "--diff-filter=U")
        self.probe(tree, "rebase", "--abort")
        if conflicts:
            raise TeamsError(f"the rebase of {branch} stopped on a conflict in {', '.join(conflicts.splitlines())}, "
                               "and no branch moved")
        raise TeamsError(f"the rebase of {branch} failed: {(result.stderr or result.stdout).strip()}. No branch "
                           "moved")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0], argument_default=argparse.SUPPRESS)
    parser.add_argument("--selftest", action="store_true", help="Run the self-test, and change no repository.")
    commands = parser.add_subparsers(dest="command")
    start = commands.add_parser("start", argument_default=argparse.SUPPRESS,
                                help="Make the branch and the worktree of one tiger team at HEAD, and print the "
                                     "worktree.")
    start.add_argument("--repo", type=Path, help="The main tree. Default: the current folder.")
    start.add_argument("plan", type=Path, metavar="PLAN", help="The plan file. Its name ends in _plan.md.")
    start.add_argument("team", metavar="TEAM", help="The tiger team. A line - **Tiger team:** TEAM of the plan "
                                                    "names it.")
    sync = commands.add_parser("sync", argument_default=argparse.SUPPRESS,
                               help="Put the commits of each branch on the main branch, and write the map.")
    sync.add_argument("--repo", type=Path, help="The main tree. Default: the current folder.")
    sync.add_argument("--map", type=Path, required=True,
                      help='File for the map {"map": {<old hash>: <new hash>}} of each rebased commit.')
    sync.add_argument("branches", nargs="+", metavar="BRANCH",
                      help="Tiger team branch with a worktree. The sync takes the branches in the given order.")
    args = vars(parser.parse_args())
    if args.pop("selftest", False):
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import teams_test
        teams_test.selftest()
        return
    command = args.pop("command", None)
    if command is None:
        parser.error("give start, sync, or --selftest")
    try:
        getattr(Teams(TeamsParams(**args)), command)()
    except TeamsError as error:
        sys.exit(f"teams: {error}")
    except subprocess.CalledProcessError as error:
        sys.exit(f"teams: {' '.join(error.cmd)} failed: {error.stderr.strip()}")


if __name__ == "__main__":
    main()
