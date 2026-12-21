#!/usr/bin/env python3
"""Self-test of commit_amend.py, which `binc commit amend --selftest` runs."""

from __future__ import annotations

import functools
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import types
from pathlib import Path

# Each case makes its own git repository and its own BINC_HOME in a temporary folder, and runs commit_amend.py and
# hr.py as commands. No case reads or changes the project repository or a real state folder.

CASE_SCRIPT = Path(__file__).resolve().with_name("commit_amend.py")
HR_SCRIPT = Path(__file__).resolve().parents[1] / "skills" / "hr" / "scripts" / "hr.py"
# Seconds for one run of a tool. A wrong build can loop forever.
CASE_TIMEOUT = 60
CASE_NAME = "Commit Amend Tester"
CASE_EMAIL = "amend@example.com"
CASE_ROLE = "machinist"
# The success lines of an amend. A refusal line is a commit_amend: line that matches neither of them.
CASE_SUCCESS = re.compile(r"commit_amend: (?:[0-9a-f]{7,40} -> [0-9a-f]{7,40}|remapped \d+ task records?)")
# The map file of an amend, relative to the state folder.
CASE_MAP = Path("handoffs") / "amend-map.json"


def case_env(**extra: str) -> dict[str, str]:
    """Return an environment with no GIT_ variable, no BINC_SESSION, and no global git config, plus extra."""
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_") and key != "BINC_SESSION"}
    env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", **extra)
    return env


def case_tool_env(folder: Path) -> dict[str, str]:
    """Return the environment of a tool run: case_env with the BINC_HOME of the case, and no repository above it."""
    return case_env(GIT_CEILING_DIRECTORIES=str(folder.parent), BINC_HOME=str(folder / "binc-home"))


def case_git(tree: Path, *args: str) -> str:
    """Run git in tree, and return its stripped stdout."""
    return subprocess.run(["git", "-C", str(tree), *args], env=case_env(), capture_output=True, text=True,
                          check=True).stdout.strip()


def case_probe(tree: Path, *args: str) -> str:
    """Run git in tree, and return its stripped stdout, or an empty text when git fails."""
    result = subprocess.run(["git", "-C", str(tree), *args], env=case_env(), capture_output=True, text=True)
    return result.stdout.strip() if result.returncode == 0 else ""


def case_commit(tree: Path, message: str, files: dict[str, str]) -> str:
    """Write each file with its text, commit all with message, and return the full hash."""
    for name, text in files.items():
        (tree / name).write_text(text)
    case_git(tree, "add", "-A")
    case_git(tree, "commit", "-q", "-m", message)
    return case_git(tree, "rev-parse", "HEAD")


def case_repo(folder: Path) -> Path:
    """Make the main tree <folder>/main with HEAD on main, and the commit Base with README.md and shared.txt."""
    repo = folder / "main"
    repo.mkdir(parents=True)
    case_git(repo, "init", "-q")
    case_git(repo, "symbolic-ref", "HEAD", "refs/heads/main")
    case_git(repo, "config", "user.name", CASE_NAME)
    case_git(repo, "config", "user.email", CASE_EMAIL)
    case_commit(repo, "Base", {"README.md": "start\n", "shared.txt": "line 1\nline 2\nline 3\n"})
    return repo


def case_show(result: subprocess.CompletedProcess) -> str:
    return f"exit {result.returncode}, stdout {result.stdout!r}, stderr {result.stderr!r}"


def case_amend(folder: Path, cwd: Path, *args: str) -> subprocess.CompletedProcess:
    """Run commit_amend.py with args in cwd, with the BINC_HOME <folder>/binc-home."""
    assert CASE_SCRIPT.is_file(), f"{CASE_SCRIPT} does not exist, so the command `commit amend` is missing"
    return subprocess.run([sys.executable, str(CASE_SCRIPT), *args], cwd=cwd, capture_output=True, text=True,
                          timeout=CASE_TIMEOUT, env=case_tool_env(folder))


def case_hr(folder: Path, cwd: Path, *args: str) -> str:
    """Run hr.py with args in cwd, with the BINC_HOME <folder>/binc-home, and return its stripped stdout."""
    result = subprocess.run([sys.executable, str(HR_SCRIPT), *args], cwd=cwd, capture_output=True, text=True,
                            timeout=CASE_TIMEOUT, env=case_tool_env(folder))
    assert result.returncode == 0, f"the setup step hr.py {args[0]} failed: {case_show(result)}"
    return result.stdout.strip()


def case_hire(folder: Path, repo: Path) -> Path:
    """Hire a worker in the project of repo, and return its personnel file."""
    return Path(case_hr(folder, repo, "hire", CASE_ROLE).splitlines()[-1])


def case_report(folder: Path, repo: Path, worker: Path, commit: str, agent_id: str) -> None:
    """Record a task of worker with commit, as hr.py report writes it. agent_id names the record."""
    report = {"did": f"task {agent_id}", "learned": "none", "blockers": "none", "commit": commit, "tokens": {},
              "agent_id": agent_id}
    case_hr(folder, repo, "report", str(worker), json.dumps(report))


@functools.cache
def case_hr_module() -> types.ModuleType:
    """Load hr.py as a new module, and write no bytecode file."""
    spec = importlib.util.spec_from_file_location("hr_case", HR_SCRIPT)
    assert spec is not None and spec.loader is not None, f"cannot load {HR_SCRIPT}"
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name], bytecode, sys.dont_write_bytecode = module, sys.dont_write_bytecode, True
    try:
        spec.loader.exec_module(module)
    finally:
        sys.dont_write_bytecode = bytecode
        sys.modules.pop(spec.name, None)
    return module


def case_records(worker: Path) -> dict[str, dict]:
    """Return each task record of worker by its agent_id."""
    return {entry["agent_id"]: entry for entry in case_hr_module().Personnel.load(worker).log}


def case_abbrev(full: str) -> str:
    """Return a pattern that matches full and each abbreviation of it of 7 or more characters."""
    return f"{full[:7]}[0-9a-f]{{0,{len(full) - 7}}}"


def case_lines(result: subprocess.CompletedProcess, patterns: list[str]) -> None:
    """Assert that the commit_amend: lines of stdout hold a line for each pattern, in the order of the patterns."""
    lines = [line for line in result.stdout.splitlines() if line.startswith("commit_amend: ")]
    found = 0
    for line in lines:
        if found < len(patterns) and re.fullmatch(patterns[found], line):
            found += 1
    assert found == len(patterns), f"stdout has no line that matches {patterns[found]!r} after the lines of " \
                                   f"{patterns[:found]}: {case_show(result)}"


def case_done(result: subprocess.CompletedProcess, what: str, old: str, new: str, remapped: int) -> None:
    """Assert that the amend exited 0 with no traceback, and printed the hashes and the count of remapped records."""
    assert result.returncode == 0 and "Traceback" not in result.stderr, \
        f"{what}: the amend does not exit 0 with no traceback: {case_show(result)}"
    case_lines(result, [rf"commit_amend: {case_abbrev(old)} -> {case_abbrev(new)}",
                        rf"commit_amend: remapped {remapped} task records?"])


def case_amended(tree: Path, branch: str, old: str, what: str) -> str:
    """Assert that HEAD of tree is on branch, is a new commit, and has the parent of old. Return the new hash."""
    new = case_git(tree, "rev-parse", "HEAD")
    assert new != old, f"{what}: HEAD is still the old commit {old}"
    head = case_probe(tree, "symbolic-ref", "-q", "HEAD")
    assert head == f"refs/heads/{branch}", f"{what}: HEAD is on {head!r}, expected refs/heads/{branch}"
    parents = (case_git(tree, "rev-parse", f"{new}^@"), case_git(tree, "rev-parse", f"{old}^@"))
    assert parents[0] == parents[1], \
        f"{what}: the new HEAD has the parents {parents[0].split()}, expected the parents of the old HEAD " \
        f"{parents[1].split()}, as an amend gives"
    return new


def case_file(tree: Path, commit: str, name: str) -> str | None:
    """Return the text of the file name in commit, or None when commit has no such file."""
    result = subprocess.run(["git", "-C", str(tree), "show", f"{commit}:{name}"], env=case_env(),
                            capture_output=True, text=True)
    return result.stdout if result.returncode == 0 else None


def case_message(tree: Path, commit: str) -> str:
    return case_git(tree, "log", "-1", "--format=%B", commit)


def case_snapshot(tree: Path, worker: Path) -> dict[str, object]:
    """Return HEAD, the branch of HEAD, the status, and the refs of tree, and the task records of worker."""
    return {"HEAD": case_git(tree, "rev-parse", "HEAD"), "the branch": case_probe(tree, "symbolic-ref", "-q", "HEAD"),
            "the status": case_git(tree, "status", "--porcelain"),
            "the refs": case_git(tree, "for-each-ref", "--format=%(refname) %(objectname)"),
            "the task records": case_records(worker)}


def case_unchanged(tree: Path, worker: Path, before: dict[str, object], what: str) -> None:
    """Assert that the case_snapshot of tree and worker is still before."""
    after = case_snapshot(tree, worker)
    changed = [f"{key} was {before[key]!r} and is {after[key]!r}" for key in before if before[key] != after[key]]
    assert not changed, f"{what}: the refused amend changed {'; '.join(changed)}"


def case_refused(result: subprocess.CompletedProcess, what: str, pattern: str = "") -> None:
    """Assert that the amend exited 1 with no traceback, and printed a refusal line that pattern finds."""
    refusals = [line for line in (result.stdout + result.stderr).splitlines()
                if line.startswith("commit_amend: ") and not CASE_SUCCESS.fullmatch(line)]
    found = [line for line in refusals if re.search(pattern, line)]
    assert result.returncode == 1 and found and "Traceback" not in result.stderr, \
        f"{what}: the amend does not exit 1 with no traceback and a refusal line 'commit_amend: ...' that " \
        f"{pattern!r} finds: {case_show(result)}"


def case_state(worker: Path) -> Path:
    """Return the state folder that holds the personnel file worker."""
    return next(parent.parent for parent in worker.parents if parent.name == "personnel")


def case_map(worker: Path) -> object:
    """Return the JSON of the map file in the state folder of worker, or None when there is no map file."""
    path = case_state(worker) / CASE_MAP
    return json.loads(path.read_text()) if path.is_file() else None


def amend_test(folder: Path) -> None:
    repo = case_repo(folder)
    base_shared = (repo / "shared.txt").read_text()
    old = case_commit(repo, "Stage 1\n\nThe body of stage 1.", {"stage.txt": "one\n"})
    (repo / "stage.txt").write_text("one\ntwo\n")
    case_git(repo, "add", "stage.txt")
    (repo / "shared.txt").write_text("not staged\n")
    what = "an amend of a staged change, with no --repo"
    result = case_amend(folder, repo)
    new = case_amended(repo, "main", old, what)
    case_done(result, what, old, new, 0)
    assert case_file(repo, new, "stage.txt") == "one\ntwo\n", \
        f"{what}: stage.txt of the new HEAD is {case_file(repo, new, 'stage.txt')!r}, expected the staged 'one\\ntwo\\n'"
    assert case_file(repo, new, "shared.txt") == base_shared, \
        f"{what}: the new HEAD holds the change of shared.txt that was not staged"
    status = case_git(repo, "status", "--porcelain")
    assert status == "M shared.txt", f"{what}: the status is {status!r}, expected only the unstaged shared.txt"
    assert case_message(repo, new) == case_message(repo, old), \
        f"{what}: the message is {case_message(repo, new)!r}, expected the old message {case_message(repo, old)!r}"


def all_test(folder: Path) -> None:
    repo = case_repo(folder)
    old = case_commit(repo, "Stage 1", {"stage.txt": "one\n"})
    (repo / "shared.txt").write_text("changed\n")
    (repo / "README.md").unlink()
    (repo / "new.txt").write_text("new\n")
    what = "an amend with --all"
    result = case_amend(folder, repo, "--all")
    new = case_amended(repo, "main", old, what)
    case_done(result, what, old, new, 0)
    files = {name: case_file(repo, new, name) for name in ("README.md", "new.txt", "shared.txt", "stage.txt")}
    expected = {"README.md": None, "new.txt": "new\n", "shared.txt": "changed\n", "stage.txt": "one\n"}
    assert files == expected, f"{what}: the new HEAD holds {files} (None: no file), expected {expected}, with the " \
                              "changed file, the deleted file, and the untracked file"
    status = case_git(repo, "status", "--porcelain")
    assert status == "", f"{what}: the status is {status!r}, expected no change"
    assert case_message(repo, new) == "Stage 1", f"{what}: the message is {case_message(repo, new)!r}, expected 'Stage 1'"


def message_test(folder: Path) -> None:
    repo = case_repo(folder)
    old = case_commit(repo, "Stage 1", {"stage.txt": "one\n"})
    text = "Stage 1 with a new subject\n\nA new body line.\n"
    message = folder / "message.txt"
    message.write_text(text)
    what = "an amend with --message, and --repo from a folder outside the repository"
    result = case_amend(folder, folder, "--repo", str(repo), "--message", str(message))
    new = case_amended(repo, "main", old, what)
    case_done(result, what, old, new, 0)
    assert case_message(repo, new) == text.strip(), \
        f"{what}: the message is {case_message(repo, new)!r}, expected the text of the file {text.strip()!r}"
    trees = (case_git(repo, "rev-parse", f"{new}^{{tree}}"), case_git(repo, "rev-parse", f"{old}^{{tree}}"))
    assert trees[0] == trees[1], f"{what}: the new HEAD has the tree {trees[0]}, expected the old tree {trees[1]}"


def remap_test(folder: Path) -> None:
    repo = case_repo(folder)
    base = case_git(repo, "rev-parse", "HEAD")
    old = case_commit(repo, "Stage 1", {"stage.txt": "one\n"})
    worker = case_hire(folder, repo)
    case_report(folder, repo, worker, old[:7], "short")
    case_report(folder, repo, worker, old, "full")
    case_report(folder, repo, worker, base[:7], "other")
    (repo / "stage.txt").write_text("one\ntwo\n")
    case_git(repo, "add", "stage.txt")
    what = "an amend of HEAD with task records of the old hash"
    result = case_amend(folder, folder, "--repo", str(repo))
    new = case_amended(repo, "main", old, what)
    case_done(result, what, old, new, 2)
    records = case_records(worker)
    found = {agent: (records[agent].get("commit"), records[agent].get("folded_from")) for agent in records}
    expected = {"short": (new, [old[:7]]), "full": (new, [old]), "other": (base[:7], None)}
    assert found == expected, f"{what}: the records have (commit, folded_from) {found}, expected {expected}"
    assert case_map(worker) == {"map": {old: new}}, f"{what}: the map file {case_state(worker) / CASE_MAP} holds " \
                                                    f"{case_map(worker)} (None: no file), expected {{'map': {{old: new}}}}"


def pushed_test(folder: Path) -> None:
    repo = case_repo(folder)
    pushed = case_commit(repo, "Stage 1", {"stage.txt": "one\n"})
    remote = folder / "remote.git"
    case_git(folder, "clone", "-q", "--bare", str(repo), str(remote))
    case_git(repo, "remote", "add", "origin", str(remote))
    case_git(repo, "fetch", "-q", "origin")
    worker = case_hire(folder, repo)
    case_report(folder, repo, worker, pushed[:7], "pushed")
    (repo / "stage.txt").write_text("one\ntwo\n")
    case_git(repo, "add", "stage.txt")
    (repo / "extra.txt").write_text("extra\n")
    what = "an amend with --all of a HEAD that origin/main holds"
    before = case_snapshot(repo, worker)
    result = case_amend(folder, repo, "--all")
    case_refused(result, what)
    case_unchanged(repo, worker, before, what)
    old = case_commit(repo, "Stage 2", {"stage2.txt": "two\n"})
    (repo / "stage2.txt").write_text("two\nthree\n")
    case_git(repo, "add", "stage2.txt")
    what = "an amend of a HEAD that is not on the remote, on a parent that is"
    result = case_amend(folder, repo)
    new = case_amended(repo, "main", old, what)
    case_done(result, what, old, new, 0)
    assert case_git(repo, "rev-parse", "refs/remotes/origin/main") == pushed, \
        f"{what}: the amend moved origin/main"


def missing_message_test(folder: Path) -> None:
    repo = case_repo(folder)
    old = case_commit(repo, "Stage 1", {"stage.txt": "one\n"})
    worker = case_hire(folder, repo)
    case_report(folder, repo, worker, old[:7], "stage")
    (repo / "stage.txt").write_text("one\ntwo\n")
    (repo / "extra.txt").write_text("extra\n")
    what = "an amend with --all, an untracked file, and a --message file that does not exist"
    before = case_snapshot(repo, worker)
    result = case_amend(folder, repo, "--all", "--message", str(folder / "missing.txt"))
    case_refused(result, what)
    case_unchanged(repo, worker, before, what)
    assert case_map(worker) is None, f"{what}: the refused amend wrote the map file {case_state(worker) / CASE_MAP}"


def map_write_test(folder: Path) -> None:
    repo = case_repo(folder)
    old = case_commit(repo, "Stage 1", {"stage.txt": "one\n"})
    worker = case_hire(folder, repo)
    case_report(folder, repo, worker, old[:7], "stage")
    (case_state(worker) / CASE_MAP.parent).write_text("a file, so the map file cannot go in it\n")
    (repo / "stage.txt").write_text("one\ntwo\n")
    case_git(repo, "add", "stage.txt")
    records = case_records(worker)
    what = "an amend whose map file cannot be written, because handoffs is a file"
    result = case_amend(folder, repo)
    new = case_amended(repo, "main", old, what)
    case_refused(result, what, rf"(?i)^(?=.*\b{case_abbrev(new)}\b)"
                               r"(?=.*\bno task records? (?:was |were |has |have )?(?:moved|remapped))")
    assert case_records(worker) == records, \
        f"{what}: the task records are {case_records(worker)}, expected the records before the amend {records}"


def remap_fail_test(folder: Path) -> None:
    repo = case_repo(folder)
    old = case_commit(repo, "Stage 1", {"stage.txt": "one\n"})
    worker = case_hire(folder, repo)
    case_report(folder, repo, worker, old[:7], "stage")
    # hr.py reads each *.md below personnel as a personnel file, so this folder makes the remap fail.
    worker.with_name("BROKEN-Folder.md").mkdir()
    (repo / "stage.txt").write_text("one\ntwo\n")
    case_git(repo, "add", "stage.txt")
    what = "an amend whose remap fails, because a personnel file is a folder"
    result = case_amend(folder, repo)
    new = case_amended(repo, "main", old, what)
    map_file = case_state(worker) / CASE_MAP
    case_refused(result, what, re.escape(str(map_file)))
    assert case_map(worker) == {"map": {old: new}}, \
        f"{what}: the map file {map_file} holds {case_map(worker)} (None: no file), expected {{'map': {{old: new}}}}"


def worktree_test(folder: Path) -> None:
    repo = case_repo(folder)
    tree = folder / "wt-floor"
    case_git(repo, "worktree", "add", "-q", "-b", "floor", str(tree), "main")
    old = case_commit(tree, "Floor 1", {"floor.txt": "floor\n"})
    worker = case_hire(folder, repo)
    case_report(folder, repo, worker, old[:7], "floor")
    (tree / "floor.txt").write_text("floor\nfixed\n")
    case_git(tree, "add", "floor.txt")
    main_state = (case_git(repo, "rev-parse", "HEAD"), case_git(repo, "status", "--porcelain"))
    what = "an amend with --repo on a linked worktree"
    result = case_amend(folder, folder, "--repo", str(tree))
    new = case_amended(tree, "floor", old, what)
    case_done(result, what, old, new, 1)
    assert case_file(tree, new, "floor.txt") == "floor\nfixed\n", \
        f"{what}: floor.txt of the new HEAD is {case_file(tree, new, 'floor.txt')!r}, expected 'floor\\nfixed\\n'"
    now = (case_git(repo, "rev-parse", "HEAD"), case_git(repo, "status", "--porcelain"))
    assert now == main_state, f"{what}: the main tree has (HEAD, status) {now}, expected {main_state}"
    record = case_records(worker)["floor"]
    found = (record.get("commit"), record.get("folded_from"))
    assert found == (new, [old[:7]]), \
        f"{what}: the record of the project has (commit, folded_from) {found}, expected {(new, [old[:7]])}"


def selftest() -> None:
    failed: list[str] = []
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp).resolve()
        for case in (amend_test, all_test, message_test, remap_test, pushed_test, missing_message_test, map_write_test,
                     remap_fail_test, worktree_test):
            folder = root / case.__name__
            folder.mkdir()
            try:
                case(folder)
            except (Exception, SystemExit) as error:  # noqa: BLE001  # report each failing case, then fail once
                failed.append(case.__name__)
                detail = str(error) if isinstance(error, AssertionError) else f"{type(error).__name__}: {error}"
                print(f"commit_amend: FAIL {case.__name__}: {detail}", file=sys.stderr)
    if failed:
        sys.exit(f"commit_amend: selftest failed: {', '.join(failed)}")
    print("commit_amend: selftest passed")


if __name__ == "__main__":
    selftest()
