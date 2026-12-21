#!/usr/bin/env python3
"""Self-test of teams.py, which `binc teams --selftest` runs."""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import re
import resource
import signal
import subprocess
import sys
import tempfile
import types
from collections.abc import Callable, Iterator
from pathlib import Path

# Each case makes its own git repository, its worktrees, and its own BINC_HOME in a temporary folder, and runs
# teams.py as a command, so the cases do not depend on how the code is split. A case that must make a failure
# at one point of the sync runs Teams in this process instead. No case reads or changes the project repository
# or a real state folder.

CASE_SCRIPT = Path(__file__).resolve().with_name("teams.py")
# Seconds for one run of the tool. A wrong build can loop forever.
CASE_TIMEOUT = 60
CASE_NAME = "Tiger Team Tester"
CASE_EMAIL = "teams@example.com"
# The success lines of a sync. A refusal line is a teams: line that matches none of them.
CASE_SUCCESS = re.compile(r"teams: (?:\S+: fast-forward|\S+: rebased \d+ commits?|HEAD is [0-9a-f]{7,40})")


def case_env(**extra: str) -> dict[str, str]:
    """Return an environment with no GIT_ variable, no BINC_SESSION, and no global git config, plus extra."""
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_") and key != "BINC_SESSION"}
    env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", **extra)
    return env


def case_git(tree: Path, *args: str) -> str:
    """Run git in tree, and return its stripped stdout."""
    return subprocess.run(["git", "-C", str(tree), *args], env=case_env(), capture_output=True, text=True,
                          check=True).stdout.strip()


def case_probe(tree: Path, *args: str) -> str:
    """Run git in tree, and return its stripped stdout, or an empty text when git fails."""
    result = subprocess.run(["git", "-C", str(tree), *args], env=case_env(), capture_output=True, text=True)
    return result.stdout.strip() if result.returncode == 0 else ""


def case_commit(tree: Path, subject: str, files: dict[str, str]) -> str:
    """Write each file with its text, commit all with subject, and return the full hash."""
    for name, text in files.items():
        (tree / name).write_text(text)
    case_git(tree, "add", "-A")
    case_git(tree, "commit", "-q", "-m", subject)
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


def case_worktree(repo: Path, branch: str, start: str = "main") -> Path:
    """Add the worktree <folder>/wt-<branch> with the new branch at start, and return its path."""
    path = repo.parent / f"wt-{branch}"
    case_git(repo, "worktree", "add", "-q", "-b", branch, str(path), start)
    return path


def case_two_teams(folder: Path) -> tuple[Path, dict[str, Path]]:
    """Make a main tree, alpha with one commit on main, and beta with one commit on main that changes another file.

    Returns:
        The main tree, and the worktree of each branch.
    """
    repo = case_repo(folder)
    trees = {name: case_worktree(repo, name) for name in ("alpha", "beta")}
    case_commit(trees["alpha"], "Alpha 1", {"alpha.txt": "alpha\n"})
    case_commit(trees["beta"], "Beta 1", {"beta.txt": "beta\n"})
    return repo, trees


def case_sync(folder: Path, repo: Path, *branches: str) -> subprocess.CompletedProcess:
    """Run teams.py sync with the map file <folder>/map.json, in folder, which is not in a repository."""
    assert CASE_SCRIPT.is_file(), f"{CASE_SCRIPT} does not exist, so the command `teams sync` is missing"
    command = [sys.executable, str(CASE_SCRIPT), "sync", "--repo", str(repo), "--map", str(folder / "map.json"),
               *branches]
    return subprocess.run(command, cwd=folder, capture_output=True, text=True, timeout=CASE_TIMEOUT,
                          env=case_env(GIT_CEILING_DIRECTORIES=str(folder.parent),
                                       BINC_HOME=str(folder / "binc-home")))


def case_show(result: subprocess.CompletedProcess) -> str:
    return f"exit {result.returncode}, stdout {result.stdout!r}, stderr {result.stderr!r}"


def case_head_line(repo: Path) -> str:
    """Return the pattern of the line teams: HEAD is <hash>, with the hash of main or an abbreviation of it."""
    head = case_git(repo, "rev-parse", "main")
    return "teams: HEAD is (?:" + "|".join(head[:length] for length in range(7, 41)) + ")"


def case_lines(result: subprocess.CompletedProcess, patterns: list[str]) -> None:
    """Assert that the teams: lines of stdout hold a line for each pattern, in the order of the patterns."""
    lines = [line for line in result.stdout.splitlines() if line.startswith("teams: ")]
    found = 0
    for line in lines:
        if found < len(patterns) and re.fullmatch(patterns[found], line):
            found += 1
    assert found == len(patterns), f"stdout has no line that matches {patterns[found]!r} after the lines of " \
                                   f"{patterns[:found]}: {case_show(result)}"


def case_subjects(repo: Path, span: str) -> list[str]:
    """Return the subject of each commit of span, the oldest first."""
    return case_git(repo, "log", "--reverse", "--format=%s", span).splitlines()


def case_state(tree: Path) -> tuple[str, str, str]:
    """Return HEAD, the branch of HEAD or an empty text, and the status of the tree."""
    return (case_git(tree, "rev-parse", "HEAD"), case_probe(tree, "symbolic-ref", "-q", "HEAD"),
            case_git(tree, "status", "--porcelain"))


def case_snapshot(repo: Path, trees: dict[str, Path]) -> dict[str, object]:
    """Return the state of the main tree, the state of each worktree, and the tip of each branch."""
    snapshot: dict[str, object] = {"the main tree": case_state(repo)}
    snapshot.update({f"the worktree of {name}": case_state(path) for name, path in trees.items()})
    snapshot["the branches"] = case_git(repo, "for-each-ref", "--format=%(refname) %(objectname)", "refs/heads")
    return snapshot


def case_clean(tree: Path, branch: str, tip: str) -> None:
    """Assert that tree has HEAD on branch at tip, and no uncommitted change."""
    state = case_state(tree)
    assert state == (tip, f"refs/heads/{branch}", ""), \
        f"{tree.name} has (HEAD, branch, status) {state}, expected ({tip!r}, 'refs/heads/{branch}', '')"


def case_map(folder: Path, repo: Path, expected: dict[str, str]) -> None:
    """Assert that the map file holds exactly the expected entries. A key or a value can be an abbreviated hash."""
    path = folder / "map.json"
    assert path.is_file(), f"the sync wrote no map file {path}"
    entries = json.loads(path.read_text())["map"]
    full = {case_probe(repo, "rev-parse", "-q", "--verify", f"{old}^{{commit}}") or old:
            case_probe(repo, "rev-parse", "-q", "--verify", f"{new}^{{commit}}") or new
            for old, new in entries.items()}
    assert full == expected, f"the map is {entries}, expected {expected}"


def case_refused(folder: Path, repo: Path, trees: dict[str, Path], branches: tuple[str, ...], what: str,
                 name: str | None = None) -> subprocess.CompletedProcess:
    """Assert that the sync of branches exits 1 with a refusal line and changes nothing, and return its result.

    A refusal line starts with teams: and is no success line. With name, a refusal line names it.
    """
    before = case_before(folder, repo, trees)
    result = case_sync(folder, repo, *branches)
    refusals = [line for line in (result.stdout + result.stderr).splitlines()
                if line.startswith("teams: ") and not CASE_SUCCESS.fullmatch(line)]
    assert result.returncode == 1 and refusals and "Traceback" not in result.stderr, \
        f"{what}: the sync does not exit 1 with a refusal line 'teams: ...' and no traceback: {case_show(result)}"
    if name is not None:
        assert any(name in line for line in refusals), f"{what}: no refusal line names {name}: {case_show(result)}"
    case_unchanged(folder, repo, trees, before, what)
    return result


def case_entries(folder: Path) -> list[str]:
    """Return the name of each entry of folder, and of each entry of the folder map.json when it is a folder."""
    names = sorted(path.name for path in folder.iterdir())
    if (folder / "map.json").is_dir():
        names += sorted(f"map.json/{path.name}" for path in (folder / "map.json").iterdir())
    return names


def case_before(folder: Path, repo: Path, trees: dict[str, Path]) -> dict[str, object]:
    """Return case_snapshot, plus the entries of folder, which holds the map file."""
    snapshot = case_snapshot(repo, trees)
    snapshot["the entries of the folder of the map"] = case_entries(folder)
    return snapshot


def case_unchanged(folder: Path, repo: Path, trees: dict[str, Path], before: dict[str, object], what: str) -> None:
    """Assert that the sync left no map file, and changed no part of before."""
    assert not (folder / "map.json").is_file(), f"{what}: the sync left the map file {folder / 'map.json'}"
    after = case_before(folder, repo, trees)
    changed = [f"{key} was {before[key]!r} and is {after[key]!r}" for key in before if before[key] != after[key]]
    assert not changed, f"{what}: the sync changed {'; '.join(changed)}"


def case_module() -> types.ModuleType:
    """Load CASE_SCRIPT as a new module, and write no bytecode file."""
    assert CASE_SCRIPT.is_file(), f"{CASE_SCRIPT} does not exist, so the class Teams is missing"
    spec = importlib.util.spec_from_file_location("teams_case", CASE_SCRIPT)
    assert spec is not None and spec.loader is not None, f"cannot load {CASE_SCRIPT}"
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name], bytecode, sys.dont_write_bytecode = module, sys.dont_write_bytecode, True
    try:
        spec.loader.exec_module(module)
    finally:
        sys.dont_write_bytecode = bytecode
        sys.modules.pop(spec.name, None)
    return module


@contextlib.contextmanager
def case_environ(folder: Path) -> Iterator[None]:
    """Give this process the environment of case_sync, and restore the old environment at the end."""
    old, new = dict(os.environ), case_env(GIT_CEILING_DIRECTORIES=str(folder.parent),
                                          BINC_HOME=str(folder / "binc-home"))
    os.environ.clear()
    os.environ.update(new)
    try:
        yield
    finally:
        os.environ.clear()
        os.environ.update(old)


@contextlib.contextmanager
def case_file_limit(size: int) -> Iterator[None]:
    """Stop each write of this process past size bytes of a file, as a full disk does. A child keeps the old limit.

    A write of more bytes then writes the first size bytes, and fails with EFBIG.
    """
    limits = resource.getrlimit(resource.RLIMIT_FSIZE)
    popen = subprocess.Popen

    class Popen(popen):  # type: ignore[misc, valid-type]
        def __init__(self, *args: object, **kwargs: object) -> None:
            kwargs.setdefault("preexec_fn", lambda: resource.setrlimit(resource.RLIMIT_FSIZE, limits))
            super().__init__(*args, **kwargs)

    handler = signal.signal(signal.SIGXFSZ, signal.SIG_IGN)
    subprocess.Popen = Popen  # type: ignore[misc]
    resource.setrlimit(resource.RLIMIT_FSIZE, (size, limits[1]))
    try:
        yield
    finally:
        resource.setrlimit(resource.RLIMIT_FSIZE, limits)
        subprocess.Popen = popen  # type: ignore[misc]
        signal.signal(signal.SIGXFSZ, handler)


def case_in_process(folder: Path, repo: Path, branches: tuple[str, ...], make: Callable[[types.ModuleType], type],
                    guard: contextlib.AbstractContextManager | None = None) -> tuple[types.ModuleType,
                                                                                    BaseException | None]:
    """Run the sync of branches in this process, with the map file <folder>/map.json.

    Args:
        make: Returns the class to run, a subclass of Teams of the module that it gets.
        guard: A context that the sync runs in.

    Returns:
        The module of CASE_SCRIPT, and the error that the sync raised, or None.
    """
    module = case_module()
    teams = make(module)(module.TeamsParams(map=folder / "map.json", branches=list(branches), repo=repo))
    with case_environ(folder), contextlib.redirect_stdout(io.StringIO()), guard or contextlib.nullcontext():
        try:
            teams.sync()
        except BaseException as error:  # noqa: BLE001  # the case checks the error, KeyboardInterrupt too
            return module, error
    return module, None


def case_merge_fails(error: BaseException) -> Callable[[types.ModuleType], type]:
    """Return a make for case_in_process: its git merge raises error, and runs no git."""
    def make(module: types.ModuleType) -> type:
        class CaseTeams(module.Teams):  # type: ignore[name-defined]
            def git(self, tree: Path, *args: str) -> str:
                if args[:1] == ("merge",):
                    raise error
                return super().git(tree, *args)
        return CaseTeams
    return make


def rebase_test(folder: Path) -> None:
    repo = case_repo(folder)
    base = case_git(repo, "rev-parse", "HEAD")
    alpha, beta = case_worktree(repo, "alpha"), case_worktree(repo, "beta")
    alpha_tip = case_commit(alpha, "Alpha 1", {"alpha.txt": "alpha\n"})
    old = {"Beta 1": case_commit(beta, "Beta 1", {"beta.txt": "beta\n"}),
           "Beta 2": case_commit(beta, "Beta 2", {"beta2.txt": "beta 2\n"})}
    result = case_sync(folder, repo, "alpha", "beta")
    assert result.returncode == 0, f"sync alpha beta does not exit 0: {case_show(result)}"
    case_lines(result, ["teams: alpha: fast-forward", "teams: beta: rebased 2 commits", case_head_line(repo)])
    head = case_git(repo, "rev-parse", "main")
    subjects = case_subjects(repo, f"{base}..main")
    assert subjects == ["Alpha 1", "Beta 1", "Beta 2"], \
        f"main has the commits {subjects} after Base, expected Alpha 1, Beta 1, and Beta 2, with no merge commit"
    assert case_git(repo, "rev-parse", "alpha") == alpha_tip, "alpha held the tip, and the sync moved it"
    assert alpha_tip in case_git(repo, "rev-list", head).split(), "main does not hold the commit of alpha"
    files = {name: (repo / name).read_text() for name in ("alpha.txt", "beta.txt", "beta2.txt")
             if (repo / name).exists()}
    assert files == {"alpha.txt": "alpha\n", "beta.txt": "beta\n", "beta2.txt": "beta 2\n"}, \
        f"the main tree holds {files}, expected the changes of alpha and beta"
    case_clean(repo, "main", head)
    case_clean(beta, "beta", head)
    new = dict(zip(subjects, case_git(repo, "rev-list", "--reverse", f"{base}..main").split()))
    case_map(folder, repo, {old[subject]: new[subject] for subject in old})


def fast_forward_test(folder: Path) -> None:
    repo = case_repo(folder)
    alpha = case_worktree(repo, "alpha")
    alpha_tip = case_commit(alpha, "Alpha 1", {"alpha.txt": "alpha\n"})
    beta = case_worktree(repo, "beta", "alpha")
    beta_tip = case_commit(beta, "Beta 1", {"beta.txt": "beta\n"})
    result = case_sync(folder, repo, "alpha", "beta")
    assert result.returncode == 0, f"sync alpha beta, with beta on alpha, does not exit 0: {case_show(result)}"
    case_lines(result, ["teams: alpha: fast-forward", "teams: beta: fast-forward", case_head_line(repo)])
    tips = (case_git(repo, "rev-parse", "main"), case_git(repo, "rev-parse", "alpha"))
    assert tips == (beta_tip, alpha_tip), f"(main, alpha) is {tips}, expected the old tips ({beta_tip}, {alpha_tip})"
    case_clean(repo, "main", beta_tip)
    case_clean(beta, "beta", beta_tip)
    assert (repo / "beta.txt").is_file(), "the main tree does not hold beta.txt after the fast-forward"
    case_map(folder, repo, {})


def head_tip_test(folder: Path) -> None:
    repo = case_repo(folder)
    base = case_git(repo, "rev-parse", "HEAD")
    alpha = case_worktree(repo, "alpha")
    old = case_commit(alpha, "Alpha 1", {"alpha.txt": "alpha\n"})
    case_commit(repo, "Main 2", {"main.txt": "main\n"})
    result = case_sync(folder, repo, "alpha")
    assert result.returncode == 0, f"sync alpha, with a newer commit on main, does not exit 0: {case_show(result)}"
    case_lines(result, ["teams: alpha: rebased 1 commits?", case_head_line(repo)])
    subjects = case_subjects(repo, f"{base}..main")
    assert subjects == ["Main 2", "Alpha 1"], f"main has the commits {subjects} after Base, expected Main 2, Alpha 1"
    head = case_git(repo, "rev-parse", "main")
    case_clean(alpha, "alpha", head)
    case_map(folder, repo, {old: head})


def conflict_test(folder: Path) -> None:
    repo = case_repo(folder)
    trees = {name: case_worktree(repo, name) for name in ("alpha", "beta", "gamma")}
    case_commit(trees["alpha"], "Alpha 1", {"alpha.txt": "alpha\n"})
    case_commit(trees["beta"], "Beta 1", {"shared.txt": "line 1\nline 2 beta\nline 3\n"})
    case_commit(trees["gamma"], "Gamma 1", {"shared.txt": "line 1\nline 2 gamma\nline 3\n"})
    result = case_refused(folder, repo, trees, ("alpha", "beta", "gamma"), "a conflict in gamma", "gamma")
    # The files in conflict can follow the line that names the branch.
    named = False
    for output in (result.stdout, result.stderr):
        lines = output.splitlines()
        for k, line in enumerate(lines):
            if line.startswith("teams: ") and "gamma" in line and any("shared.txt" in later for later in lines[k:]):
                named = True
    assert named, f"no teams: line names gamma with the file in conflict shared.txt: {case_show(result)}"


def dropped_test(folder: Path) -> None:
    repo = case_repo(folder)
    trees = {name: case_worktree(repo, name) for name in ("alpha", "beta")}
    case_commit(trees["alpha"], "Alpha 1", {"alpha.txt": "alpha\n"})
    case_commit(trees["beta"], "Beta copy of Alpha 1", {"alpha.txt": "alpha\n"})
    case_commit(trees["beta"], "Beta 1", {"beta.txt": "beta\n"})
    case_refused(folder, repo, trees, ("alpha", "beta"), "a rebase of beta that drops a commit", "beta")


def dirty_test(folder: Path) -> None:
    for where in ("main", "alpha", "beta"):
        sub = folder / where
        sub.mkdir()
        repo, trees = case_two_teams(sub)
        tree = repo if where == "main" else trees[where]
        (tree / "README.md").write_text("changed\n")
        case_refused(sub, repo, trees, ("alpha", "beta"), f"an uncommitted change in the tree of {where}",
                     "uncommitted changes")


def refusal_test(folder: Path) -> None:
    detached = folder / "detached"
    detached.mkdir()
    repo, trees = case_two_teams(detached)
    case_git(repo, "checkout", "-q", "--detach")
    case_refused(detached, repo, trees, ("alpha", "beta"), "HEAD on no branch")
    no_tree = folder / "no-worktree"
    no_tree.mkdir()
    repo, trees = case_two_teams(no_tree)
    delta = case_worktree(repo, "delta", "alpha")
    case_commit(delta, "Delta 1", {"delta.txt": "delta\n"})
    case_git(repo, "worktree", "remove", str(delta))
    case_refused(no_tree, repo, trees, ("alpha", "delta"), "the branch delta with no worktree")


def missing_branch_test(folder: Path) -> None:
    repo, trees = case_two_teams(folder)
    case_refused(folder, repo, trees, ("alpha", "ghost", "beta"), "the branch ghost that does not exist",
                 "teams: the branch ghost does not exist")


def map_refusal_test(folder: Path) -> None:
    # In each part, the sync rebases beta before it writes the map, so a refusal must put beta back.
    sub = folder / "map-folder"
    sub.mkdir()
    repo, trees = case_two_teams(sub)
    (sub / "map.json").mkdir()
    what = "a --map path that is a folder"
    before = case_before(sub, repo, trees)
    result = case_sync(sub, repo, "alpha", "beta")
    refused = any(line.startswith("teams: cannot write the map") for line in result.stderr.splitlines())
    assert result.returncode == 1 and refused and "Traceback" not in result.stderr, \
        f"{what}: the sync does not exit 1 with 'teams: cannot write the map' and no traceback: {case_show(result)}"
    case_unchanged(sub, repo, trees, before, what)
    sub = folder / "read-only"
    sub.mkdir()
    repo, trees = case_two_teams(sub)
    sub.chmod(0o555)
    try:
        case_refused(sub, repo, trees, ("alpha", "beta"), "a --map path in a folder that is not writable",
                     "teams: cannot write the map")
    finally:
        sub.chmod(0o755)


def map_partial_test(folder: Path) -> None:
    repo, trees = case_two_teams(folder)
    what = "a map write that stops after 64 bytes"
    before = case_before(folder, repo, trees)
    module, error = case_in_process(folder, repo, ("alpha", "beta"), lambda module: module.Teams,
                                    case_file_limit(64))
    assert isinstance(error, module.TeamsError) and "cannot write the map" in str(error), \
        f"{what}: the sync raised {error!r}, expected the TeamsError 'cannot write the map ...'"
    case_unchanged(folder, repo, trees, before, what)


def merge_failure_test(folder: Path) -> None:
    repo, trees = case_two_teams(folder)
    what = "a git merge --ff-only that fails after the map write"
    before = case_before(folder, repo, trees)
    failure = subprocess.CalledProcessError(128, ["git", "merge", "-q", "--ff-only"], "",
                                            "fatal: Not possible to fast-forward, aborting.")
    module, error = case_in_process(folder, repo, ("alpha", "beta"), case_merge_fails(failure))
    assert isinstance(error, (module.TeamsError, subprocess.CalledProcessError)), \
        f"{what}: the sync raised {error!r}, expected a TeamsError or the CalledProcessError of git merge"
    case_unchanged(folder, repo, trees, before, what)


def merge_interrupt_test(folder: Path) -> None:
    repo, trees = case_two_teams(folder)
    what = "an interrupt in git merge --ff-only after the map write"
    before = case_before(folder, repo, trees)
    _, error = case_in_process(folder, repo, ("alpha", "beta"), case_merge_fails(KeyboardInterrupt()))
    assert isinstance(error, KeyboardInterrupt), f"{what}: the sync raised {error!r}, expected KeyboardInterrupt"
    case_unchanged(folder, repo, trees, before, what)


def interrupt_test(folder: Path) -> None:
    repo = case_repo(folder)
    trees = {name: case_worktree(repo, name) for name in ("alpha", "beta", "gamma")}
    for name, tree in trees.items():
        case_commit(tree, f"{name.title()} 1", {f"{name}.txt": f"{name}\n"})
    what = "an interrupt at the rebase of gamma, after the rebase of beta"
    before = case_before(folder, repo, trees)

    def make(module: types.ModuleType) -> type:
        class CaseTeams(module.Teams):  # type: ignore[name-defined]
            def rebase(self, branch: str, *args: object) -> None:
                if branch == "gamma":
                    raise KeyboardInterrupt
                super().rebase(branch, *args)
        return CaseTeams

    _, error = case_in_process(folder, repo, ("alpha", "beta", "gamma"), make)
    assert isinstance(error, KeyboardInterrupt), f"{what}: the sync raised {error!r}, expected KeyboardInterrupt"
    case_unchanged(folder, repo, trees, before, what)


def selftest() -> None:
    failed: list[str] = []
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp).resolve()
        for case in (rebase_test, fast_forward_test, head_tip_test, conflict_test, dropped_test, dirty_test,
                     refusal_test, missing_branch_test, map_refusal_test, map_partial_test, merge_failure_test,
                     merge_interrupt_test, interrupt_test):
            folder = root / case.__name__
            folder.mkdir()
            try:
                case(folder)
            except (Exception, SystemExit) as error:  # noqa: BLE001  # report each failing case, then fail once
                failed.append(case.__name__)
                detail = str(error) if isinstance(error, AssertionError) else f"{type(error).__name__}: {error}"
                print(f"teams: FAIL {case.__name__}: {detail}", file=sys.stderr)
    if failed:
        sys.exit(f"teams: selftest failed: {', '.join(failed)}")
    print("teams: selftest passed")


if __name__ == "__main__":
    selftest()
