#!/usr/bin/env python3
"""Self-test of qc_cleanup.py, which `binc qc cleanup --selftest` runs."""

from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts"))
from test_support import (CASE_EMAIL, CASE_NAME, CASE_TIMEOUT, case_binc, case_commit, case_env,  # noqa: E402
                          case_git, case_identity, case_init, case_refusal, case_show, case_tool_env, end_selftest,
                          run_cases)

SCRIPT = Path(__file__).resolve().with_name("qc_cleanup.py")


# Self-test. Each case makes its own git repositories and its own state folder in a temporary folder, and runs
# qc_cleanup.py as a command, so the cases do not depend on how the code is split. No case reads or changes the
# project repository or a real state folder.

CASE_SCRIPT = SCRIPT
CASE_PLUGIN_DIR = CASE_SCRIPT.parents[3]
CASE_STATE_SCRIPT = CASE_PLUGIN_DIR / "scripts" / "binc_state.py"
CASE_HASH = r"[0-9a-f]{7,40}"


@dataclass
class CaseAttempt:
    """A repository and the input of one run of the tool that must refuse.

    Attributes:
        repo: Root of the git repository.
        groups: The groups of the groups file.
        base: The value of --base.
        spellings: For each placeholder of the expected message, each text that it can show.
    """

    repo: Path
    groups: list[dict]
    base: str
    spellings: dict[str, list[str]] = field(default_factory=dict)


def case_author_env(k: int) -> dict[str, str]:
    """Return the environment of author k: its own name, email, and date, and a committer that is not the identity
    of the repository."""
    return {"GIT_AUTHOR_NAME": f"Author {k}", "GIT_AUTHOR_EMAIL": f"author{k}@example.com",
            "GIT_AUTHOR_DATE": f"2026-0{k}-1{k}T10:0{k}:00+0{k}:00",
            "GIT_COMMITTER_NAME": "Setup Committer", "GIT_COMMITTER_EMAIL": "setup@example.com"}


def case_commits(repo: Path, count: int, authors: bool = False) -> list[str]:
    """Add count commits, and return their full hashes, the oldest first.

    With authors, commit k has the author of case_author_env(k).
    """
    hashes = []
    for k in range(1, count + 1):
        extra = case_author_env(k) if authors else {}
        hashes.append(case_commit(repo, f"Change {k}", {f"file{k}.txt": f"text {k}\n"}, **extra))
    return hashes


def case_change(repo: Path, k: int, message: str, files: dict[str, str | None]) -> str:
    """Write each file with its text, or delete it for None, commit all with message and the author of
    case_author_env(k), and return the full hash."""
    for name, text in files.items():
        path = repo / name
        if text is None:
            path.unlink()
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
    case_git(repo, "add", "-A")
    case_git(repo, "commit", "-q", "-m", message, **case_author_env(k))
    return case_git(repo, "rev-parse", "HEAD")


def case_clone(folder: Path) -> tuple[Path, str]:
    """Make an upstream repository with one commit on main, and clone it.

    Returns:
        The clone, with main on the upstream main, and the full hash of the upstream commit.
    """
    origin = case_init(folder / "origin")
    upstream = case_commit(origin, "Start", {"README.md": "start\n"})
    case_git(folder, "clone", "-q", str(origin), str(folder / "work"))
    repo = folder / "work"
    case_identity(repo)
    return repo, upstream


def case_prefixes(full: str) -> list[str]:
    """Return each abbreviation of a full hash that the tool can print: 7 characters or more."""
    return [full[:length] for length in range(7, len(full) + 1)]


def case_state(repo: Path) -> tuple[str, ...]:
    """Return HEAD, the branch of HEAD, each ref, and the status of the working tree."""
    branch = subprocess.run(["git", "-C", str(repo), "symbolic-ref", "-q", "HEAD"], env=case_env(),
                            capture_output=True, text=True).stdout.strip()
    return (case_git(repo, "rev-parse", "HEAD"), branch, case_git(repo, "for-each-ref"),
            case_git(repo, "status", "--porcelain"))


def case_branches(repo: Path) -> list[str]:
    """Return the full name of each branch."""
    return case_git(repo, "for-each-ref", "--format=%(refname)", "refs/heads").split()


def case_worktrees(repo: Path) -> list[str]:
    """Return the path of each worktree that git worktree list --porcelain shows."""
    return [line.removeprefix("worktree ") for line in case_git(repo, "worktree", "list", "--porcelain").splitlines()
            if line.startswith("worktree ")]


def case_shift_root(repo: Path) -> Path:
    """Return the folder of the shift folders of the primary instance: binc/qc in the common git folder."""
    return Path(case_git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir")).resolve() / "binc" / "qc"


def case_groups(folder: Path, groups: list[dict]) -> Path:
    """Write the groups file in folder, and return its path."""
    path = folder / "groups.json"
    path.write_text(json.dumps({"groups": groups}))
    return path


def case_run(folder: Path, command: list[str], **extra: str) -> subprocess.CompletedProcess:
    """Run command in folder, which is not in a repository, with extra as environment variables.

    git does not look above folder for a repository. BINC_HOME is <folder>/binc-home, so the run has a state folder
    of its case.
    """
    return subprocess.run(command, cwd=folder, capture_output=True, text=True, timeout=CASE_TIMEOUT,
                          env=case_env(GIT_CEILING_DIRECTORIES=str(folder.parent),
                                       BINC_HOME=str(folder / "binc-home"), **extra))


def case_fold(folder: Path, *args: str, **extra: str) -> subprocess.CompletedProcess:
    """Run this script with args, in folder, with extra as environment variables."""
    return case_run(folder, [sys.executable, str(CASE_SCRIPT), *args], **extra)


def case_state_folder(folder: Path, repo: Path) -> Path:
    """Return the state folder of repo that binc_state.py prints, for a run in folder."""
    result = case_run(folder, [sys.executable, str(CASE_STATE_SCRIPT), str(repo)])
    assert result.returncode == 0, f"binc_state.py does not print the state folder: {case_show(result)}"
    return Path(result.stdout.strip())


def case_removals(result: subprocess.CompletedProcess) -> set[str]:
    """Return each stdout line that removes an item, or would remove one."""
    return {line for line in result.stdout.splitlines()
            if line.startswith(("qc_cleanup: removed ", "qc_cleanup: would remove "))}


def case_message(template: str, spellings: dict[str, list[str]]) -> re.Pattern:
    """Return the pattern of the stderr line qc_cleanup: template, with each placeholder as one of its spellings."""
    pattern = re.escape(template)
    for key, texts in spellings.items():
        choices = "|".join(re.escape(text) for text in sorted(set(texts), key=len, reverse=True))
        pattern = pattern.replace(re.escape("{" + key + "}"), f"(?:{choices})")
    return re.compile(f"qc_cleanup: {pattern}")


def case_refused(folder: Path, attempt: CaseAttempt, template: str, dry_run: bool = False,
                 check: str | None = None) -> None:
    """Assert that the tool exits 1 with the message, and leaves the repository and the map path as they were.

    A check command goes to the tool as --check.
    """
    before = case_state(attempt.repo)
    map_path = folder / "map.json"
    args = ["--groups", str(case_groups(folder, attempt.groups)), "--base", attempt.base,
            "--repo", str(attempt.repo)]
    args += ["--dry-run"] if dry_run else ["--map", str(map_path)]
    args += ["--check", check] if check is not None else []
    result = case_fold(folder, *args)
    pattern = case_message(template, attempt.spellings)
    case_refusal(result, "qc_cleanup", pattern.pattern, folder.name)
    shown = ", ".join(f"{key} = {texts[0]} or another spelling" for key, texts in attempt.spellings.items())
    assert result.returncode == 1 and any(pattern.fullmatch(line) for line in result.stderr.splitlines()), \
        f"{folder.name}: the tool does not exit 1 with the stderr line 'qc_cleanup: {template}'" \
        f"{f' ({shown})' if shown else ''}: {case_show(result)}"
    assert case_state(attempt.repo) == before, f"{folder.name}: the refusal changed HEAD, a ref, or the tree"
    assert not map_path.exists(), f"{folder.name}: the refusal wrote the map file"


def case_author(repo: Path, commit: str) -> str:
    return case_git(repo, "log", "-1", "--format=%an|%ae|%aI", commit)


def case_message_of(repo: Path, commit: str) -> str:
    return case_git(repo, "log", "-1", "--format=%B", commit)


def case_folded_line(result: subprocess.CompletedProcess, old: int, new: int, old_head: str) -> str:
    """Return the new short hash of the line folded <old> commits into <new> with the old HEAD old_head, or an empty
    text when no line matches."""
    line = re.compile(rf"qc_cleanup: folded {old} commits into {new}\. Old HEAD: ({CASE_HASH})\. "
                      rf"New HEAD: ({CASE_HASH})\.")
    found = [match.group(2) for match in map(line.fullmatch, result.stdout.splitlines())
             if match and old_head.startswith(match.group(1))]
    return found[0] if found else ""


def case_dry_line(line: str, n: int, commits: list[str], subject: str) -> bool:
    """Return True when line is the dry-run line of group n, with its commits and the subject of its message."""
    noun = "commit" if len(commits) == 1 else "commits"
    match = re.fullmatch(rf"group {n}: {len(commits)} {noun}, ({CASE_HASH})\^\.\.({CASE_HASH}), {re.escape(subject)}",
                         line)
    return bool(match) and commits[0].startswith(match.group(1)) and commits[-1].startswith(match.group(2))


def case_files(folder: Path) -> list[str]:
    """Return each path under folder, outside the .git folders."""
    return sorted(str(path.relative_to(folder)) for path in folder.rglob("*") if ".git" not in path.parts)


def case_clean_exit(result: subprocess.CompletedProcess, what: str) -> list[str]:
    """Assert that the run exits 1 with a qc_cleanup: line on stderr and no traceback, and return the qc_cleanup:
    lines."""
    lines = [line for line in result.stderr.splitlines() if line.startswith("qc_cleanup: ")]
    assert result.returncode == 1 and lines and "Traceback" not in result.stderr, \
        f"{what} does not exit 1 with a 'qc_cleanup:' stderr line and no traceback: {case_show(result)}"
    return lines


# Setups of refusal_test. Each one returns a run that fails only its own condition.

def detached_head(folder: Path) -> CaseAttempt:
    repo, upstream = case_clone(folder)
    commits = case_commits(repo, 2)
    case_git(repo, "checkout", "-q", "--detach")
    return CaseAttempt(repo, [{"commits": commits, "message": "Fold two"}], upstream)


def changed_tree(folder: Path) -> CaseAttempt:
    repo, upstream = case_clone(folder)
    commits = case_commits(repo, 2)
    (repo / "file1.txt").write_text("changed and not committed\n")
    return CaseAttempt(repo, [{"commits": commits, "message": "Fold two"}], upstream)


def other_base(folder: Path) -> CaseAttempt:
    repo, _ = case_clone(folder)
    case_git(repo, "checkout", "-q", "-b", "side")
    side = case_commit(repo, "Side work", {"side.txt": "side\n"})
    case_git(repo, "checkout", "-q", "main")
    commits = case_commits(repo, 2)
    return CaseAttempt(repo, [{"commits": commits, "message": "Fold two"}], "side",
                       {"base": ["side", *case_prefixes(side)]})


def merge_in_range(folder: Path) -> CaseAttempt:
    repo, upstream = case_clone(folder)
    case_commits(repo, 1)
    case_git(repo, "checkout", "-q", "-b", "topic")
    case_commit(repo, "Topic work", {"topic.txt": "topic\n"})
    case_git(repo, "checkout", "-q", "main")
    case_commit(repo, "Main work", {"main.txt": "main\n"})
    case_git(repo, "merge", "-q", "--no-ff", "--no-edit", "-m", "Merge topic", "topic")
    merge = case_git(repo, "rev-parse", "HEAD")
    commits = case_git(repo, "rev-list", "--reverse", f"{upstream}..HEAD").split()
    return CaseAttempt(repo, [{"commits": commits, "message": "Fold all"}], upstream,
                       {"hash": case_prefixes(merge)})


def pushed_commit(folder: Path) -> CaseAttempt:
    repo, upstream = case_clone(folder)
    commits = case_commits(repo, 3)
    case_git(repo, "update-ref", "refs/remotes/origin/main", commits[0])
    return CaseAttempt(repo, [{"commits": commits[:1], "message": "Change 1"},
                              {"commits": commits[1:], "message": "Fold two"}], upstream,
                       {"hash": case_prefixes(commits[0])})


def empty_group(folder: Path) -> CaseAttempt:
    repo, _ = case_clone(folder)
    commits = case_commits(repo, 2)
    return CaseAttempt(repo, [{"commits": commits, "message": "Fold two"},
                              {"commits": [], "message": "Nothing"}], "origin/main")


def unknown_commit(folder: Path) -> CaseAttempt:
    repo, _ = case_clone(folder)
    commits = case_commits(repo, 2)
    return CaseAttempt(repo, [{"commits": commits[:1], "message": "Change 1"},
                              {"commits": [commits[1], "deadbeefdeadbeef"], "message": "Change 2"}],
                       "origin/main", {"hash": ["deadbeefdeadbeef"]})


def wrong_order(folder: Path) -> CaseAttempt:
    repo, upstream = case_clone(folder)
    commits = case_commits(repo, 3)
    return CaseAttempt(repo, [{"commits": [commits[0], commits[2]], "message": "One and three"},
                              {"commits": [commits[1]], "message": "Change 2"}], "origin/main",
                       {"base": ["origin/main", *case_prefixes(upstream)]})


# The cases.

def fold_test(folder: Path) -> None:
    repo, upstream = case_clone(folder)
    old = case_commits(repo, 5, authors=True)
    old_tree = case_git(repo, "rev-parse", "HEAD^{tree}")
    # Short and full hashes, and keys that the tool ignores.
    groups = [{"commits": [old[0][:10], old[1]], "message": "Add the first two files",
               "fold_groups": "a key that the tool ignores"},
              {"commits": [old[2], old[3][:8], old[4]], "message": "Add the last three files\n\nThe body stays.",
               "why": "a key that the tool ignores"}]
    map_path = folder / "map.json"
    result = case_fold(folder, "--groups", str(case_groups(folder, groups)), "--map", str(map_path),
                       "--base", "origin/main", "--repo", str(repo))
    assert result.returncode == 0, f"the fold of 5 commits into 2 groups failed: {case_show(result)}"
    new = case_git(repo, "rev-list", "--reverse", "origin/main..HEAD").split()
    assert len(new) == 2, f"the range does not have 2 commits after the fold: {new}"
    messages = [case_message_of(repo, commit) for commit in new]
    assert messages == [group["message"] for group in groups], f"the new commits have other messages: {messages}"
    assert case_git(repo, "rev-parse", f"{new[0]}^") == upstream, "the first new commit is not a child of the base"
    assert case_git(repo, "rev-parse", "HEAD^{tree}") == old_tree, "the tree of the new HEAD is not the old tree"
    status = case_git(repo, "status", "--porcelain")
    assert status == "", f"git status --porcelain prints lines after the fold: {status!r}"
    assert case_git(repo, "symbolic-ref", "HEAD") == "refs/heads/main", "HEAD is not on main after the fold"
    assert case_branches(repo) == ["refs/heads/main"], f"the fold left a branch other than main: {case_branches(repo)}"
    assert case_git(repo, "rev-parse", "main@{1}") == old[4], "the reflog of main does not hold the old HEAD at main@{1}"
    expected = {old[0]: new[0], old[1]: new[0], old[2]: new[1], old[3]: new[1], old[4]: new[1]}
    found = json.loads(map_path.read_text())
    assert found == {"map": expected}, f"the map file is not {{'map': <5 full old hashes to new hashes>}}: {found}"
    for commit, first, last in zip(new, (old[0], old[2]), (old[1], old[4])):
        author = case_author(repo, commit)
        assert author == case_author(repo, last), \
            f"the new commit has the author {author}, not the name, email, and date of the last commit of its " \
            f"group: {case_author(repo, last)} (the first commit has {case_author(repo, first)})"
    committers = [case_git(repo, "log", "-1", "--format=%cn|%ce", commit) for commit in new]
    assert committers == [f"{CASE_NAME}|{CASE_EMAIL}"] * 2, \
        f"the committer of a new commit is not the identity of the session: {committers}"
    short = case_folded_line(result, 5, 2, old[4])
    assert short and new[1].startswith(short), \
        f"stdout has no line 'qc_cleanup: folded 5 commits into 2. Old HEAD: <short hash of {old[4]}>. " \
        f"New HEAD: <short hash of {new[1]}>.': {result.stdout!r}"


def keep_test(folder: Path) -> None:
    repo, upstream = case_clone(folder)
    old = case_commits(repo, 4)
    old_tree = case_git(repo, "rev-parse", "HEAD^{tree}")
    # Group 3 has one commit and its own message, but its parent changes, so it gets a new hash.
    groups = [{"commits": [old[0]], "message": "Change 1"},
              {"commits": [old[1], old[2]], "message": "Changes 2 and 3"},
              {"commits": [old[3]], "message": "Change 4"}]
    map_path = folder / "map.json"
    result = case_fold(folder, "--groups", str(case_groups(folder, groups)), "--map", str(map_path),
                       "--base", upstream, "--repo", str(repo))
    assert result.returncode == 0, f"the fold of 4 commits into 3 groups failed: {case_show(result)}"
    new = case_git(repo, "rev-list", "--reverse", f"{upstream}..HEAD").split()
    assert len(new) == 3 and new[0] == old[0], \
        f"the first group, one commit with its own message, does not keep its hash {old[0]}: {new}"
    assert new[2] != old[3] and case_git(repo, "rev-parse", f"{new[2]}^") == new[1], \
        f"the last group, one commit on a new parent, does not get a new commit on that parent: {new}"
    messages = [case_message_of(repo, commit) for commit in new]
    assert messages == ["Change 1", "Changes 2 and 3", "Change 4"], f"the commits have other messages: {messages}"
    assert case_git(repo, "rev-parse", "HEAD^{tree}") == old_tree, "the tree of the new HEAD is not the old tree"
    found = json.loads(map_path.read_text())
    assert found == {"map": {old[1]: new[1], old[2]: new[1], old[3]: new[2]}}, \
        f"the map does not hold exactly the 3 commits that got a new hash: {found}"
    assert case_branches(repo) == ["refs/heads/main"], f"the fold left a branch other than main: {case_branches(repo)}"
    assert case_git(repo, "rev-parse", "main@{1}") == old[3], "the reflog of main does not hold the old HEAD at main@{1}"
    assert case_folded_line(result, 4, 3, old[3]), \
        f"stdout has no line folded 4 commits into 3 with the old HEAD {old[3]}: {result.stdout!r}"


def reword_test(folder: Path) -> None:
    repo, upstream = case_clone(folder)
    old = case_commits(repo, 2)
    # One commit with a new message gets a new hash, and so does each commit after it.
    groups = [{"commits": [old[0]], "message": "A new message for change 1"},
              {"commits": [old[1]], "message": "Change 2"}]
    map_path = folder / "map.json"
    result = case_fold(folder, "--groups", str(case_groups(folder, groups)), "--map", str(map_path),
                       "--base", "HEAD~2", "--repo", str(repo))
    assert result.returncode == 0, f"the fold with a new message failed: {case_show(result)}"
    new = case_git(repo, "rev-list", "--reverse", f"{upstream}..HEAD").split()
    messages = [case_message_of(repo, commit) for commit in new]
    assert messages == ["A new message for change 1", "Change 2"], f"the commits have other messages: {messages}"
    assert not set(new) & set(old), f"a group with a new message, or after one, keeps its old hash: {new}"
    found = json.loads(map_path.read_text())
    assert found == {"map": dict(zip(old, new))}, f"the map is not the 2 old hashes to the 2 new hashes: {found}"


def no_change_test(folder: Path) -> None:
    repo, _ = case_clone(folder)
    old = case_commits(repo, 3)
    groups = [{"commits": [commit], "message": f"Change {k}"} for k, commit in enumerate(old, 1)]
    before = case_state(repo)
    map_path = folder / "map.json"
    result = case_fold(folder, "--groups", str(case_groups(folder, groups)), "--map", str(map_path),
                       "--base", "origin/main", "--repo", str(repo))
    assert result.returncode == 0 and "qc_cleanup: no change, each group keeps its commit" in result.stdout.splitlines(), \
        f"the tool does not exit 0 with 'qc_cleanup: no change, each group keeps its commit': {case_show(result)}"
    assert case_state(repo) == before, "a fold with no change moved HEAD or changed a ref"
    assert not map_path.exists(), "a fold with no change wrote the map file"


def dry_run_test(folder: Path) -> None:
    repo, upstream = case_clone(folder)
    old = case_commits(repo, 4)
    groups = [{"commits": old[:3], "message": "Subject one\n\nBody one."},
              {"commits": old[3:], "message": "Subject two\n\nBody two."}]
    groups_file = case_groups(folder, groups)
    before, files = case_state(repo), case_files(folder)
    result = case_fold(folder, "--groups", str(groups_file), "--dry-run", "--base", upstream[:7],
                       "--repo", str(repo))
    lines = result.stdout.splitlines()
    assert result.returncode == 0 and len(lines) == 3, f"the dry run does not print 3 lines: {case_show(result)}"
    assert case_dry_line(lines[0], 1, old[:3], "Subject one"), \
        f"line 1 is not 'group 1: 3 commits, <first>^..<last>, Subject one': {lines[0]!r}"
    assert case_dry_line(lines[1], 2, old[3:], "Subject two"), \
        f"line 2 is not 'group 2: 1 commit, <hash>^..<hash>, Subject two': {lines[1]!r}"
    assert lines[2] == "qc_cleanup: dry run, 4 commits into 2, no change", f"the last line is wrong: {lines[2]!r}"
    assert case_state(repo) == before, "the dry run moved HEAD or changed a ref"
    assert case_files(folder) == files, "the dry run wrote a file"
    # A dry run runs each check.
    attempt = CaseAttempt(repo, [{"commits": old[:2], "message": "One"}, {"commits": old[3:], "message": "Two"}],
                          upstream, {"base": case_prefixes(upstream)})
    case_refused(folder, attempt, "the groups do not cover {base}..HEAD exactly, in history order", dry_run=True)


def dry_run_long_test(folder: Path) -> None:
    repo, upstream = case_clone(folder)
    old = case_commits(repo, 4)
    # A summary of 73 characters, and 5 bullets of one line each.
    long_subject = "Fold group two, with a summary that is one character over the limit of 72"
    long_message = long_subject + "\n\n" + "\n".join(f"- Bullet {k} of the body." for k in range(1, 6))
    short = {"message": "Subject one\n\n- One bullet.", "subject": "Subject one", "faults": []}
    wide = {"message": long_message, "subject": long_subject,
            "faults": ["summary: 73 characters, limit 72", "bullets: 5, limit 4"]}
    before = case_state(repo)
    # History groups with the long message last and then first, and path groups. A path group prints no hashes.
    runs = [("history groups", [(old[:3], None, short), (old[3:], None, wide)]),
            ("history groups with the long message first", [(old[:3], None, wide), (old[3:], None, short)]),
            ("path groups", [(old[:3], ["file1.txt", "file2.txt", "file3.txt"], short),
                             (old[3:], ["file4.txt"], wide)])]
    for what, specs in runs:
        groups = [{"commits": commits, "message": text["message"], **({"paths": paths} if paths else {})}
                  for commits, paths, text in specs]
        result = case_fold(folder, "--groups", str(case_groups(folder, groups)), "--dry-run", "--base", upstream,
                           "--repo", str(repo))
        lines = result.stdout.splitlines()
        assert result.returncode == 0, f"the dry run of {what} does not exit 0: {case_show(result)}"
        # Each expected line is a text, or the n, the commits, and the subject of a history group line.
        expected: list[str | tuple] = []
        for n, (commits, paths, text) in enumerate(specs, 1):
            noun = "commit" if len(commits) == 1 else "commits"
            file_noun = "file" if len(paths or []) == 1 else "files"
            expected.append(f"group {n}: {len(commits)} {noun}, {len(paths)} {file_noun}, {text['subject']}" if paths
                            else (n, commits, text["subject"]))
            expected += [f"long: group {n}: {fault}" for fault in text["faults"]]
        expected.append("qc_cleanup: dry run, 4 commits into 2, no change")
        same = len(lines) == len(expected) and all(
            case_dry_line(line, *want) if isinstance(want, tuple) else line == want
            for line, want in zip(lines, expected))
        shown = [want if isinstance(want, str) else f"group {want[0]}: ..., {want[2]}" for want in expected]
        assert same, \
            f"the dry run of {what} does not print exactly the stdout lines {shown}, each long: line directly " \
            f"after the line of its group: {case_show(result)}"
    assert case_state(repo) == before, "a dry run with a long message moved HEAD or changed a ref"
    # A run that folds prints no long: line, and refuses nothing.
    map_path = folder / "map.json"
    groups = [{"commits": old[:3], "message": short["message"]}, {"commits": old[3:], "message": long_message}]
    result = case_fold(folder, "--groups", str(case_groups(folder, groups)), "--map", str(map_path),
                       "--base", upstream, "--repo", str(repo))
    printed = [line for line in (result.stdout + result.stderr).splitlines() if "long:" in line]
    assert result.returncode == 0 and not printed, \
        f"the fold of a group with a long message does not exit 0 with no long: line: {case_show(result)}"
    new = case_git(repo, "rev-list", "--reverse", f"{upstream}..HEAD").split()
    messages = [case_message_of(repo, commit) for commit in new]
    assert messages == [short["message"], long_message], \
        f"the fold of a group with a long message does not commit each message as it is: {messages}"


def refusal_test(folder: Path) -> None:
    table = [
        (detached_head, "HEAD is not on a branch"),
        (changed_tree, "the tree has uncommitted changes"),
        (other_base, "the base {base} is not an ancestor of HEAD"),
        (merge_in_range, "the range holds the merge commit {hash}"),
        (pushed_commit, "the commit {hash} is on a remote, and a pushed commit never folds"),
        (empty_group, "group 2 has no commits"),
        (unknown_commit, "group 2 names the unknown commit {hash}"),
        (wrong_order, "the groups do not cover {base}..HEAD exactly, in history order"),
    ]
    for setup, template in table:
        case_refused(folder / setup.__name__, setup(folder / setup.__name__), template)


def untracked_test(folder: Path) -> None:
    repo, upstream = case_clone(folder)
    commits = case_commits(repo, 2)
    (repo / "new.txt").write_text("a file that git does not track\n")
    case_refused(folder, CaseAttempt(repo, [{"commits": commits, "message": "Fold two"}], upstream),
                 "the tree has uncommitted changes")


def base_spelling_test(folder: Path) -> None:
    for spelling in ("full", "short"):
        attempt = other_base(folder / spelling)
        side = case_git(attempt.repo, "rev-parse", "side")
        attempt.base = side if spelling == "full" else side[:7]
        attempt.spellings = {"base": [attempt.base, *case_prefixes(side)]}
        case_refused(folder / spelling, attempt, "the base {base} is not an ancestor of HEAD")


def other_remote_test(folder: Path) -> None:
    repo, upstream = case_clone(folder)
    commits = case_commits(repo, 3)
    # The commit is on a remote ref that is not the upstream of main.
    case_git(repo, "update-ref", "refs/remotes/fork/wip", commits[0])
    attempt = CaseAttempt(repo, [{"commits": commits, "message": "Fold three"}], upstream,
                          {"hash": case_prefixes(commits[0])})
    case_refused(folder, attempt, "the commit {hash} is on a remote, and a pushed commit never folds")


def no_message_test(folder: Path) -> None:
    repo, upstream = case_clone(folder)
    commits = case_commits(repo, 2)
    attempt = CaseAttempt(repo, [{"commits": commits[:1], "message": "Change 1"},
                                 {"commits": commits[1:], "message": ""}], upstream)
    case_refused(folder, attempt, "group 2 has no message")


def not_commit_test(folder: Path) -> None:
    repo, upstream = case_clone(folder)
    commits = case_commits(repo, 2)
    # A full hash of a tree, and a full hash of no object: git rev-parse alone gives each one back.
    for name in (case_git(repo, "rev-parse", "HEAD^{tree}"), "deadbeef" * 5):
        attempt = CaseAttempt(repo, [{"commits": commits[:1], "message": "Change 1"},
                                     {"commits": [commits[1], name], "message": "Change 2"}], upstream,
                              {"hash": [name]})
        case_refused(folder, attempt, "group 2 names the unknown commit {hash}")


def cover_test(folder: Path) -> None:
    repo, upstream = case_clone(folder)
    commits = case_commits(repo, 3)
    template = "the groups do not cover {base}..HEAD exactly, in history order"
    for groups in ([{"commits": commits[:2], "message": "The last commit is missing"}],
                   [{"commits": commits[:1], "message": "One"}, {"commits": commits, "message": "One again"}],
                   [{"commits": [upstream, *commits], "message": "The base is not in the range"}]):
        case_refused(folder, CaseAttempt(repo, groups, upstream, {"base": case_prefixes(upstream)}), template)


def needs_base_test(folder: Path) -> None:
    repo, _ = case_clone(folder)
    commits = case_commits(repo, 2)
    before = case_state(repo)
    map_path = folder / "map.json"
    result = case_fold(folder, "--groups", str(case_groups(folder, [{"commits": commits, "message": "Fold two"}])),
                       "--map", str(map_path), "--repo", str(repo))
    assert result.returncode != 0 and "--base" in result.stderr, \
        f"a run with --groups and no --base does not fail with a message that names --base: {case_show(result)}"
    assert case_state(repo) == before and not map_path.exists(), "a run with no --base changed the repository"


def base_test(folder: Path) -> None:
    # A branch with an upstream: the merge-base with the upstream, not with the default branch.
    origin = case_init(folder / "upstream" / "origin")
    case_commit(origin, "Start", {"README.md": "start\n"})
    case_git(origin, "checkout", "-q", "-b", "topic")
    topic = case_commit(origin, "Topic", {"topic.txt": "topic\n"})
    case_git(origin, "checkout", "-q", "main")
    repo = folder / "upstream" / "work"
    case_git(folder, "clone", "-q", str(origin), str(repo))
    case_identity(repo)
    case_git(repo, "checkout", "-q", "-b", "topic", "--track", "origin/topic")
    case_commit(repo, "Work", {"work.txt": "work\n"})
    result = case_fold(folder, "--print-base", "--repo", str(repo))
    assert result.returncode == 0 and result.stdout.splitlines() == [topic], \
        f"--print-base does not print only the merge-base with the upstream, {topic}: {case_show(result)}"

    # No upstream: the merge-base with the target of origin/HEAD, not with the local main.
    repo, upstream = case_clone(folder / "default")
    case_commits(repo, 1)
    case_git(repo, "checkout", "-q", "-b", "feature")
    case_commit(repo, "Feature", {"feature.txt": "feature\n"})
    result = case_fold(folder, "--print-base", "--repo", str(repo))
    assert result.returncode == 0 and result.stdout.splitlines() == [upstream], \
        f"--print-base does not print only the merge-base with origin/HEAD, {upstream}: {case_show(result)}"

    # No remote: the merge-base with main.
    repo = case_init(folder / "local" / "work")
    fork = case_commit(repo, "A", {"a.txt": "a\n"})
    case_commit(repo, "B", {"b.txt": "b\n"})
    case_git(repo, "checkout", "-q", "-b", "feature", fork)
    case_commit(repo, "Feature", {"feature.txt": "feature\n"})
    result = case_fold(folder, "--print-base", "--repo", str(repo))
    assert result.returncode == 0 and result.stdout.splitlines() == [fork], \
        f"--print-base does not print only the merge-base with main, {fork}: {case_show(result)}"

    # No upstream, no remote, and no branch main.
    repo = case_init(folder / "none" / "work", branch="trunk")
    case_commit(repo, "A", {"a.txt": "a\n"})
    result = case_fold(folder, "--print-base", "--repo", str(repo))
    assert result.returncode == 1 and "qc_cleanup: no base: give --base" in result.stderr.splitlines(), \
        f"--print-base with no base does not exit 1 with 'qc_cleanup: no base: give --base': {case_show(result)}"


def cli_test(folder: Path) -> None:
    repo, _ = case_clone(folder)
    old = case_commits(repo, 2)
    groups_file = case_groups(folder, [{"commits": old, "message": "Fold two"}])
    result = case_binc(folder, "qc", "cleanup", "--groups", str(groups_file), "--dry-run", "--base", "origin/main",
                       "--repo", str(repo), env=case_tool_env(folder))
    lines = result.stdout.splitlines()
    assert result.returncode == 0 and len(lines) == 2 and case_dry_line(lines[0], 1, old, "Fold two") \
        and lines[1] == "qc_cleanup: dry run, 2 commits into 1, no change", \
        f"binc qc cleanup --dry-run does not print the group line and the last line: {case_show(result)}"


def groups_file_test(folder: Path) -> None:
    repo, _ = case_clone(folder)
    case_commits(repo, 2)
    before = case_state(repo)
    broken = folder / "broken.json"
    broken.write_text("not json")
    for groups_file in (folder / "missing.json", broken):
        result = case_fold(folder, "--groups", str(groups_file), "--map", str(folder / "map.json"),
                           "--base", "origin/main", "--repo", str(repo))
        assert result.returncode == 1 and "Traceback" not in result.stderr \
            and any(line.startswith("qc_cleanup: ") for line in result.stderr.splitlines()), \
            f"a groups file that is missing or not JSON does not give a 'qc_cleanup:' stderr line and no traceback: {case_show(result)}"
        assert case_state(repo) == before, "a bad groups file changed the repository"


def groups_shape_test(folder: Path) -> None:
    repo, _ = case_clone(folder)
    commits = case_commits(repo, 2)
    group = {"commits": commits, "message": "Fold two"}
    before = case_state(repo)
    map_path = folder / "map.json"
    groups_file = folder / "groups.json"
    for what, data in (("a JSON list at the top level", [group]),
                       ("one object as the groups entry, not a list", {"groups": group}),
                       ("a group that is a text", {"groups": [group, "Fold two"]}),
                       ("a group that is a list", {"groups": [commits]}),
                       ("a group that is null", {"groups": [None]}),
                       ("a group that is a number", {"groups": [group, 5]})):
        groups_file.write_text(json.dumps(data))
        result = case_fold(folder, "--groups", str(groups_file), "--map", str(map_path), "--base", "origin/main",
                           "--repo", str(repo))
        case_clean_exit(result, f"a groups file with {what}")
        assert case_state(repo) == before, f"a groups file with {what} changed HEAD, a ref, or the status"
        assert not map_path.exists(), f"a groups file with {what} wrote the map file"


def map_folder_test(folder: Path) -> None:
    repo, _ = case_clone(folder)
    commits = case_commits(repo, 2)
    groups_file = case_groups(folder, [{"commits": commits, "message": "Fold two"}])
    before = case_state(repo)
    (folder / "a folder").mkdir()
    for what, map_path in (("a --map path in a folder that does not exist", folder / "none" / "map.json"),
                           ("a --map path that is a folder", folder / "a folder")):
        result = case_fold(folder, "--groups", str(groups_file), "--map", str(map_path), "--base", "origin/main",
                           "--repo", str(repo))
        case_clean_exit(result, f"a fold with {what}")
        assert case_state(repo) == before, f"a fold with {what} moved HEAD or changed a ref"


def unknown_base_test(folder: Path) -> None:
    repo, _ = case_clone(folder)
    commits = case_commits(repo, 2)
    groups_file = case_groups(folder, [{"commits": commits, "message": "Fold two"}])
    before = case_state(repo)
    map_path = folder / "map.json"
    # A name that no ref has, and a full hash of no object.
    for base in ("nosuchbase", "deadbeef" * 5):
        result = case_fold(folder, "--groups", str(groups_file), "--map", str(map_path), "--base", base,
                           "--repo", str(repo))
        lines = case_clean_exit(result, f"a fold with the --base {base}, which does not resolve")
        # The base as the user gave it, not the text of a git command such as rev-parse <base>^{commit}.
        named = re.compile(rf"(?<![\w./-]){re.escape(base)}(?![\w./^-])")
        assert any(named.search(line) and not line.startswith("qc_cleanup: git ") for line in lines), \
            f"no 'qc_cleanup:' stderr line names the base {base} that does not resolve, outside the text of a git " \
            f"command: {case_show(result)}"
        assert case_state(repo) == before and not map_path.exists(), \
            f"a fold with the --base {base} changed the repository or wrote the map file"


def reorder_test(folder: Path) -> None:
    repo, _ = case_clone(folder)
    base = case_change(repo, 9, "Base files", {"a/old.txt": "old\n"})
    # Commits 1 and 3 change b/, and commits 2 and 4 change a/. Commit 4 also adds ab.txt, which group b owns.
    c1 = case_change(repo, 1, "Add two", {"b/two.txt": "two 1\n"})
    c2 = case_change(repo, 2, "Add one, drop old", {"a/one.txt": "one\n", "a/old.txt": None})
    c3 = case_change(repo, 3, "Change two", {"b/two.txt": "two 2\n"})
    c4 = case_change(repo, 4, "Add three and ab", {"a/three.txt": "three\n", "ab.txt": "ab\n"})
    # Group a comes first, though its oldest commit is newer than the oldest of group b. Group b lists its newest
    # commit first. The path a is not a folder above ab.txt.
    groups = [{"commits": [c2, c4], "paths": ["a"], "message": "Add the a files\n\nThe body stays."},
              {"commits": [c3, c1], "paths": ["b", "ab.txt"], "message": "Add the b files"}]
    groups_file = case_groups(folder, groups)

    before, files = case_state(repo), case_files(folder)
    result = case_fold(folder, "--groups", str(groups_file), "--dry-run", "--base", base, "--repo", str(repo))
    dry = ["group 1: 2 commits, 3 files, Add the a files", "group 2: 2 commits, 2 files, Add the b files"]
    assert result.returncode == 0 and result.stdout.splitlines()[:2] == dry, \
        f"the dry run of two path groups does not print the lines {dry} first: {case_show(result)}"
    assert case_state(repo) == before and case_files(folder) == files, \
        "the dry run of path groups moved HEAD, changed a ref or the status, or wrote a file"

    old_tree = case_git(repo, "rev-parse", "HEAD^{tree}")
    map_path = folder / "map.json"
    result = case_fold(folder, "--groups", str(groups_file), "--map", str(map_path), "--check", "true",
                       "--base", base, "--repo", str(repo))
    assert result.returncode == 0, f"the cleanup of 4 commits into 2 path groups failed: {case_show(result)}"
    new = case_git(repo, "rev-list", "--reverse", f"{base}..HEAD").split()
    assert len(new) == 2 and case_git(repo, "rev-parse", f"{new[0]}^") == base, \
        f"the range is not 2 new commits on the base after the cleanup: {new}"
    first = case_git(repo, "diff", "--name-only", "--no-renames", base, new[0]).split()
    assert first == ["a/old.txt", "a/one.txt", "a/three.txt"], \
        f"the first new commit does not change exactly the files of group a, at their version in HEAD: {first}"
    assert case_git(repo, "rev-parse", "HEAD^{tree}") == old_tree, "the tree of the new HEAD is not the old tree"
    status = case_git(repo, "status", "--porcelain")
    assert status == "", f"git status --porcelain prints lines after the cleanup: {status!r}"
    assert case_git(repo, "symbolic-ref", "HEAD") == "refs/heads/main", "HEAD is not on main after the cleanup"
    messages = [case_message_of(repo, commit) for commit in new]
    assert messages == [group["message"] for group in groups], f"the new commits have other messages: {messages}"
    found = json.loads(map_path.read_text())
    assert found == {"map": {c2: new[0], c4: new[0], c1: new[1], c3: new[1]}}, \
        f"the map does not send each old commit to the new commit of its group: {found}"
    for commit, newest in zip(new, (c4, c3)):
        assert case_author(repo, commit) == case_author(repo, newest), \
            f"the new commit has the author {case_author(repo, commit)}, not that of the newest commit of its " \
            f"group in the history: {case_author(repo, newest)}"


def check_test(folder: Path) -> None:
    repo, upstream = case_clone(folder)
    commits = [case_change(repo, k, f"Add {name}", {f"{name}/{k}.txt": f"{name} {k}\n"})
               for k, name in ((1, "x"), (2, "y"), (3, "z"))]
    # The order z, y, x gives each group a new commit. New commit 2 is the first one with y/2.txt.
    groups = [{"commits": [commits[2]], "paths": ["z"], "message": "Add z"},
              {"commits": [commits[1]], "paths": ["y"], "message": "Add y"},
              {"commits": [commits[0]], "paths": ["x"], "message": "Add x"}]
    case_refused(folder, CaseAttempt(repo, groups, upstream),
                 "the check failed on group 2 with exit status 3, and the branch did not move",
                 check="if [ -e y/2.txt ]; then exit 3; fi")
    worktrees = case_worktrees(repo)
    assert len(worktrees) == 1, f"git worktree list does not print one line after the failed check: {worktrees}"

    log = folder / "check.log"
    command = f"echo \"$(git rev-parse 'HEAD^{{tree}}') ${{GIT_INDEX_FILE-unset}}\" >> {shlex.quote(str(log))}"
    result = case_fold(folder, "--groups", str(case_groups(folder, groups)), "--map", str(folder / "map.json"),
                       "--check", command, "--base", upstream, "--repo", str(repo))
    assert result.returncode == 0, f"the cleanup with a check that passes failed: {case_show(result)}"
    new = case_git(repo, "rev-list", "--reverse", f"{upstream}..HEAD").split()
    assert len(new) == 3, f"the range does not have 3 commits after the cleanup: {new}"
    expected = [f"{case_git(repo, 'rev-parse', f'{commit}^{{tree}}')} unset" for commit in new[:2]]
    lines = log.read_text().splitlines() if log.exists() else []
    assert lines == expected, \
        f"the check did not run once in a tree of new commit 1, then of new commit 2, each with no GIT_INDEX_FILE: " \
        f"{lines}, not {expected}"


def paths_refusal_test(folder: Path) -> None:
    repo, upstream = case_clone(folder)
    x1 = case_change(repo, 1, "Add x 1", {"x/1.txt": "x 1\n"})
    y2 = case_change(repo, 2, "Add y 2", {"y/2.txt": "y 2\n"})
    x3 = case_change(repo, 3, "Add x 3", {"x/3.txt": "x 3\n"})
    group_x = {"commits": [x1, x3], "paths": ["x"], "message": "Add x"}
    group_y = {"commits": [y2], "paths": ["y"], "message": "Add y"}
    # Each setup fails only its own condition. README.md is in the base, and the range does not change it.
    table = [
        ([{"commits": [x1], "message": "Add x 1"}, {"commits": [y2, x3], "paths": ["x", "y"], "message": "Rest"}],
         "group 2 has paths, and group 1 has none"),
        ([{**group_x, "paths": ["x/1.txt"]}, group_y], "the file x/3.txt is in no group"),
        ([group_x, {**group_y, "paths": ["y", "x/3.txt"]}], "the file x/3.txt is in group 1 and in group 2"),
        ([{**group_x, "paths": ["x", "y"]}, {**group_y, "paths": ["README.md"]}], "group 2 owns no changed file"),
        ([{**group_x, "commits": [x1]}, group_y], "the groups do not cover {base}..HEAD exactly"),
    ]
    spellings = {"base": ["origin/main", *case_prefixes(upstream)]}
    # A dry run makes each of these refusals, and a run with no --check makes them before it needs --check.
    for n, (groups, template) in enumerate(table, 1):
        for dry_run in (True, False):
            setup = folder / f"setup-{n}-{'dry-run' if dry_run else 'map'}"
            setup.mkdir()
            case_refused(setup, CaseAttempt(repo, groups, "origin/main", spellings), template, dry_run=dry_run)
    setup = folder / "no-check"
    setup.mkdir()
    case_refused(setup, CaseAttempt(repo, [group_x, group_y], "origin/main"), "groups with paths need --check")


def sweep_test(folder: Path) -> None:
    repo, _ = case_clone(folder)
    state = case_state_folder(folder, repo)
    shift = case_shift_root(repo) / "x"
    clean, changed, client = shift / "clean", shift / "changed", folder / "client"
    for path in (clean, changed):
        case_git(repo, "worktree", "add", "-q", "--detach", str(path))
    # A new file that git does not track is a change too.
    (changed / "draft.txt").write_text("a change that the main worktree does not hold\n")
    case_git(repo, "worktree", "add", "-q", "-b", "add-colour-scheme", str(client))
    scratch = [state / "scratch" / "stage-1", state / "scratch" / "stage-2"]
    for path in scratch:
        path.mkdir(parents=True)
    (scratch[0] / "notes.md").write_text("notes\n")
    handoff = state / "handoffs" / "stage-1" / "report.md"
    handoff.parent.mkdir(parents=True)
    handoff.write_text("report\n")
    # The sweep needs no clean tree.
    (repo / "notes.txt").write_text("a file that git does not track\n")
    kept = f"worktree {changed}: it has changes"

    def snapshot() -> tuple:
        return (case_worktrees(repo), case_state(repo), case_files(state), case_git(changed, "status", "--porcelain"),
                clean.is_dir(), client.is_dir())

    before = snapshot()
    result = case_fold(folder, "--sweep", "--dry-run", "--repo", str(repo))
    lines = result.stdout.splitlines()
    expected = {f"qc_cleanup: would remove worktree {clean}",
                *(f"qc_cleanup: would remove scratch folder {path}" for path in scratch)}
    assert result.returncode == 0 and case_removals(result) == expected, \
        f"--sweep --dry-run does not list exactly {sorted(expected)} to remove: {case_show(result)}"
    assert f"qc_cleanup: would keep {kept}" in lines and lines[-1].startswith("qc_cleanup: dry run, would sweep"), \
        f"--sweep --dry-run does not print 'qc_cleanup: would keep {kept}', and last a line that starts with " \
        f"'qc_cleanup: dry run, would sweep': {case_show(result)}"
    assert snapshot() == before, "--sweep --dry-run changed a worktree, a ref, the status, or the state folder"

    result = case_fold(folder, "--sweep", "--repo", str(repo))
    lines = result.stdout.splitlines()
    expected = {f"qc_cleanup: removed worktree {clean}", *(f"qc_cleanup: removed scratch folder {path}" for path in scratch)}
    assert result.returncode == 0 and case_removals(result) == expected, \
        f"--sweep does not remove exactly {sorted(expected)}: {case_show(result)}"
    last = "qc_cleanup: swept 1 worktrees, 0 branches, 2 scratch folders"
    assert f"qc_cleanup: kept {kept}" in lines and lines[-1] == last, \
        f"--sweep does not print 'qc_cleanup: kept {kept}', and last '{last}': {case_show(result)}"
    worktrees = case_worktrees(repo)
    assert not clean.exists() and str(clean) not in worktrees, f"the clean worktree of the shift root stays: {worktrees}"
    assert not any(path.exists() for path in scratch) and handoff.is_file(), \
        "the sweep did not remove each scratch folder, or it removed the handoffs"
    assert changed.is_dir() and str(changed) in worktrees and case_git(changed, "status", "--porcelain"), \
        "the sweep removed the worktree of the shift root with a change that the main worktree does not hold"
    assert client.is_dir() and str(client) in worktrees and "refs/heads/add-colour-scheme" in case_branches(repo), \
        "the sweep removed the Client's worktree or the Client's branch add-colour-scheme"
    assert (repo / "notes.txt").is_file(), "the sweep removed a file of the main worktree"

    # The tree of --repo is never a candidate, also when it is a clean worktree of the shift root.
    own = shift / "own"
    case_git(repo, "worktree", "add", "-q", "--detach", str(own))
    result = case_fold(folder, "--sweep", "--repo", str(own))
    assert result.returncode == 0 and own.is_dir() and str(own) in case_worktrees(repo), \
        f"--sweep with --repo set to a clean worktree of the shift root does not keep that worktree: {case_show(result)}"


def made_test(folder: Path) -> None:
    repo, _ = case_clone(folder)
    made = case_state_folder(folder, repo) / "made.json"
    parts = [folder / f"part-{k}" for k in (1, 2, 3)]
    for k, part in enumerate(parts, 1):
        case_git(repo, "worktree", "add", "-q", "-b", f"part-{k}", str(part))
    case_git(repo, "branch", "backup/x")
    # Part 1: the main worktree holds its edit and its new file, uncommitted.
    for tree in (parts[0], repo):
        (tree / "README.md").write_text("merged\n")
        (tree / "new.txt").write_text("new\n")
    # Part 2: an edit that the main worktree does not hold.
    (parts[1] / "README.md").write_text("not merged\n")
    # Part 3: clean, with a commit that HEAD does not have.
    case_commit(parts[2], "Third work", {"third.txt": "third\n"})

    def recorded() -> list[tuple[str, str]]:
        """Return the path and the branch name of each entry of made.json, or [] when the file does not exist."""
        if not made.is_file():
            return []
        return sorted((str(Path(entry["path"]).resolve()), (entry["branch"] or "").removeprefix("refs/heads/"))
                      for entry in json.loads(made.read_text())["worktrees"])

    for run in (1, 2):
        result = case_fold(folder, "--made", str(parts[0]), "--repo", str(repo))
        assert result.returncode == 0, f"--made of part 1, run {run}, failed: {case_show(result)}"
        if run == 1:
            assert "qc_cleanup: recorded 1 worktrees" in result.stdout.splitlines(), \
                f"--made of one path does not print 'qc_cleanup: recorded 1 worktrees': {case_show(result)}"
    assert recorded() == [(str(parts[0]), "part-1")], \
        f"made.json does not hold part 1 one time, after two runs of --made on it: {recorded()}"

    plain = folder / "plain"
    plain.mkdir()
    text = made.read_text()
    for path in (repo, plain):
        result = case_fold(folder, "--made", str(path), "--repo", str(repo))
        line = f"qc_cleanup: {path} is not a linked worktree of this repository"
        assert result.returncode == 1 and line in result.stderr.splitlines(), \
            f"--made of {path} does not exit 1 with '{line}': {case_show(result)}"
        assert made.read_text() == text, f"--made of {path} changed made.json"

    result = case_fold(folder, "--made", str(parts[1]), str(parts[2]), "--repo", str(repo))
    assert result.returncode == 0, f"--made of parts 2 and 3 failed: {case_show(result)}"
    main_status = case_git(repo, "status", "--porcelain")
    result = case_fold(folder, "--sweep", "--repo", str(repo))
    lines = result.stdout.splitlines()
    assert result.returncode == 0, f"--sweep failed: {case_show(result)}"
    worktrees, branches = case_worktrees(repo), case_branches(repo)
    assert not parts[0].exists() and str(parts[0]) not in worktrees and "refs/heads/part-1" not in branches, \
        f"the sweep did not remove part 1, whose changes the main worktree holds, and its branch: {case_show(result)}"
    assert parts[1].is_dir() and str(parts[1]) in worktrees and "refs/heads/part-2" in branches \
        and f"qc_cleanup: kept worktree {parts[1]}: it has changes" in lines \
        and any(re.fullmatch(r"qc_cleanup: kept branch (refs/heads/)?part-2: a worktree uses it", line) for line in lines), \
        f"the sweep does not keep part 2 and its branch with the lines 'kept worktree {parts[1]}: it has changes' " \
        f"and 'kept branch part-2: a worktree uses it': {case_show(result)}"
    assert not parts[2].exists() and str(parts[2]) not in worktrees and "refs/heads/part-3" in branches \
        and any(re.fullmatch(r"qc_cleanup: kept branch (refs/heads/)?part-3: it holds commits that HEAD does not", line)
                for line in lines), \
        f"the sweep does not remove the clean part 3 and keep its branch with the line " \
        f"'kept branch part-3: it holds commits that HEAD does not': {case_show(result)}"
    assert "refs/heads/backup/x" in branches, "the sweep removed the branch backup/x, which made.json does not name"
    assert lines and lines[-1] == "qc_cleanup: swept 2 worktrees, 1 branches, 0 scratch folders", \
        f"the last line is not 'qc_cleanup: swept 2 worktrees, 1 branches, 0 scratch folders': {case_show(result)}"
    assert recorded() == sorted([(str(parts[1]), "part-2"), (str(parts[2]), "part-3")]), \
        f"made.json does not hold exactly the entries of parts 2 and 3: {recorded()}"
    assert case_git(repo, "status", "--porcelain") == main_status and (repo / "README.md").read_text() == "merged\n", \
        "the sweep changed the files of the main worktree"


def instance_sweep_test(folder: Path) -> None:
    repo, _ = case_clone(folder)
    session = "session-of-review"
    result = case_run(folder, [sys.executable, str(CASE_STATE_SCRIPT), str(repo), "--session", session,
                               "--use", "review"])
    assert result.returncode == 0, f"binc_state.py --use review failed: {case_show(result)}"
    binc = case_shift_root(repo).parent
    review, primary = binc / "qc-review" / "x" / "clean", binc / "qc" / "x" / "clean"
    for path in (review, primary):
        case_git(repo, "worktree", "add", "-q", "--detach", str(path))
    result = case_fold(folder, "--sweep", "--repo", str(repo), BINC_SESSION=session)
    worktrees = case_worktrees(repo)
    assert result.returncode == 0 and not review.exists() and str(review) not in worktrees, \
        f"the sweep of the instance review does not remove the clean worktree under binc/qc-review/: {case_show(result)}"
    assert primary.is_dir() and str(primary) in worktrees, \
        "the sweep of the instance review removed the worktree under binc/qc/ of the primary instance"


def fold_sweep_test(folder: Path) -> None:
    repo, _ = case_clone(folder)
    commits = case_commits(repo, 2)
    part = folder / "part"
    case_git(repo, "worktree", "add", "-q", "-b", "part-1", str(part), commits[0])
    made = case_state_folder(folder, repo) / "made.json"
    result = case_fold(folder, "--made", str(part), "--repo", str(repo))
    assert result.returncode == 0 and made.is_file(), f"--made did not write made.json: {case_show(result)}"
    map_path = folder / "map.json"
    # A dry run and a refusal sweep nothing.
    for groups, mode in (([{"commits": commits, "message": "Fold two"}], "--dry-run"),
                         ([{"commits": commits[:1], "message": "Fold one"}], "--map")):
        args = ["--groups", str(case_groups(folder, groups)), mode, *([str(map_path)] if mode == "--map" else []),
                "--base", "origin/main", "--repo", str(repo)]
        result = case_fold(folder, *args)
        assert part.is_dir() and str(part) in case_worktrees(repo) and made.is_file(), \
            f"a run with --groups and {'--dry-run' if mode == '--dry-run' else 'groups that do not cover'} swept the " \
            f"recorded worktree: {case_show(result)}"
    # A made.json that the sweep cannot read refuses the fold before the branch moves.
    good = made.read_text()
    made.write_text("not json")
    result = case_fold(folder, "--groups", str(case_groups(folder, [{"commits": commits, "message": "Fold two"}])),
                       "--map", str(map_path), "--base", "origin/main", "--repo", str(repo))
    assert result.returncode != 0 and not map_path.exists() \
        and len(case_git(repo, "rev-list", "origin/main..HEAD").split()) == 2, \
        f"a fold with a corrupt made.json moved the branch or wrote the map, and did not refuse before the move: {case_show(result)}"
    made.write_text(good)
    result = case_fold(folder, "--groups", str(case_groups(folder, [{"commits": commits, "message": "Fold two"}])),
                       "--map", str(map_path), "--base", "origin/main", "--repo", str(repo))
    assert result.returncode == 0 and len(case_git(repo, "rev-list", "origin/main..HEAD").split()) == 1, \
        f"the fold of 2 commits into 1 failed: {case_show(result)}"
    assert not part.exists() and str(part) not in case_worktrees(repo), \
        f"the fold did not sweep the recorded worktree: {case_show(result)}"
    assert case_branches(repo) == ["refs/heads/main"], \
        f"the fold did not remove the branch of the recorded worktree, at a commit of the old HEAD: {case_branches(repo)}"
    assert not made.exists(), "made.json exists after the sweep removed its only worktree and branch"


def scratch_link_test(folder: Path) -> None:
    repo, _ = case_clone(folder)
    state = case_state_folder(folder, repo)
    state.mkdir(parents=True, exist_ok=True)
    scratch = state / "scratch"

    def outside(name: str) -> list[Path]:
        """Make a folder outside the state folder, with a file and a subfolder with a file, and return the paths."""
        top = folder / name
        (top / "sub").mkdir(parents=True)
        (top / "file.txt").write_text("outside\n")
        (top / "sub" / "notes.md").write_text("outside notes\n")
        return [top, top / "file.txt", top / "sub", top / "sub" / "notes.md"]

    # The scratch folder is a link to a folder outside the state folder, and then a scratch entry is.
    for what, paths, link in (("<state>/scratch", outside("linked-scratch"), scratch),
                              ("<state>/scratch/x", outside("linked-entry"), scratch / "x")):
        if link == scratch / "x":
            scratch.unlink()
            scratch.mkdir()
        link.symlink_to(paths[0], target_is_directory=True)
        result = case_fold(folder, "--sweep", "--repo", str(repo))
        refused = result.returncode == 1 and any(line.startswith("qc_cleanup: ") for line in result.stderr.splitlines())
        assert (result.returncode == 0 or refused) and "Traceback" not in result.stderr, \
            f"--sweep with {what} as a link to an outside folder does not exit 0, or exit 1 with a 'qc_cleanup:' " \
            f"stderr line, with no traceback: {case_show(result)}"
        lost = [str(path) for path in paths if not os.path.lexists(path)]
        assert not lost, f"--sweep with {what} as a link to an outside folder removed {lost} outside the state " \
                         f"folder: {case_show(result)}"
        assert (paths[1].read_text(), paths[3].read_text()) == ("outside\n", "outside notes\n"), \
            f"--sweep with {what} as a link to an outside folder changed a file outside the state folder"


def made_dry_run_test(folder: Path) -> None:
    repo, _ = case_clone(folder)
    made = case_state_folder(folder, repo) / "made.json"
    parts = [folder / f"part-{k}" for k in (1, 2)]
    for k, part in enumerate(parts, 1):
        case_git(repo, "worktree", "add", "-q", "-b", f"part-{k}", str(part))
    # With no made.json, and then with a made.json that holds part 1.
    for step, part in enumerate(parts):
        before = made.read_text() if made.is_file() else None
        result = case_fold(folder, "--made", str(part), "--dry-run", "--repo", str(repo))
        assert "Traceback" not in result.stderr, f"--made {part} --dry-run gives a traceback: {case_show(result)}"
        after = made.read_text() if made.is_file() else None
        assert after == before, \
            f"--made {part} --dry-run recorded the worktree: made.json was {before!r} and is {after!r}: " \
            f"{case_show(result)}"
        if step == 0:
            result = case_fold(folder, "--made", str(part), "--repo", str(repo))
            assert result.returncode == 0 and made.is_file(), f"--made of part 1 failed: {case_show(result)}"


def case_one_refusal(result: subprocess.CompletedProcess, repo: Path, what: str) -> None:
    """Assert that the run exits 1 with no traceback, and that stderr is one 'qc_cleanup: ' line that names repo,
    and that does not name the folder None."""
    lines = [line for line in result.stderr.splitlines() if line.strip()]
    assert result.returncode == 1 and "Traceback" not in result.stderr and len(lines) == 1 \
        and lines[0].startswith("qc_cleanup: ") and str(repo) in lines[0] and "None" not in lines[0], \
        f"{what}: the run is not exit 1 with one stderr line 'qc_cleanup: ...' that names {repo}, no traceback, " \
        f"and no folder None: {case_show(result)}"


def no_toplevel_sweep_test(folder: Path) -> None:
    """The sweep refuses a --repo that has no top level: the .git folder of a repository, whose common
    git folder resolves."""
    repo, _ = case_clone(folder)
    gitdir = (repo / ".git").resolve()
    before = case_state(repo)
    result = case_fold(folder, "--sweep", "--repo", str(gitdir))
    case_one_refusal(result, gitdir, "--sweep with --repo <repo>/.git")
    assert case_state(repo) == before, "a refused sweep moved HEAD, changed a ref, or changed the status"


def no_toplevel_fold_test(folder: Path) -> None:
    """A fold of path groups refuses when git rev-parse --show-toplevel fails for --repo.

    The fold runs with a stub git first on PATH, which fails each --show-toplevel and passes each other command to
    git. So the check of the groups passes, and the fold reaches the tree of each group.
    """
    repo, _ = case_clone(folder)
    base = case_change(repo, 9, "Base files", {"a/old.txt": "old\n"})
    c1 = case_change(repo, 1, "Add two", {"b/two.txt": "two\n"})
    c2 = case_change(repo, 2, "Add one", {"a/one.txt": "one\n"})
    groups_file = case_groups(folder, [{"commits": [c2], "paths": ["a"], "message": "Add the a files"},
                                       {"commits": [c1], "paths": ["b"], "message": "Add the b files"}])
    stub = folder / "stub-bin"
    stub.mkdir()
    real = subprocess.run(["which", "git"], capture_output=True, text=True, check=True).stdout.strip()
    (stub / "git").write_text(f"#!{sys.executable}\nimport os, sys\n"
                              "if '--show-toplevel' in sys.argv:\n"
                              "    sys.exit('fatal: this operation must be run in a work tree')\n"
                              f"os.execv({real!r}, [{real!r}, *sys.argv[1:]])\n")
    (stub / "git").chmod(0o755)
    before, map_path = case_state(repo), folder / "map.json"
    result = case_fold(folder, "--groups", str(groups_file), "--map", str(map_path), "--check", "true",
                       "--base", base, "--repo", str(repo), PATH=f"{stub}{os.pathsep}{os.environ['PATH']}")
    case_one_refusal(result, repo, "a fold of path groups where git rev-parse --show-toplevel fails")
    assert case_state(repo) == before and not map_path.exists(), \
        "a refused fold moved HEAD, changed a ref or the status, or wrote the map"


def selftest() -> None:
    failed = run_cases("qc_cleanup", (groups_file_test, fold_test, keep_test, reword_test, no_change_test, dry_run_test,
                                      dry_run_long_test, refusal_test, untracked_test, base_spelling_test,
                                      other_remote_test, no_message_test, not_commit_test, cover_test, needs_base_test,
                                      base_test, cli_test, groups_shape_test, map_folder_test, unknown_base_test,
                                      reorder_test, check_test, paths_refusal_test, sweep_test, made_test,
                                      instance_sweep_test, fold_sweep_test, scratch_link_test, made_dry_run_test,
                                      no_toplevel_sweep_test, no_toplevel_fold_test),
                                      folders=True)
    end_selftest("qc_cleanup", failed)


if __name__ == "__main__":
    selftest()
