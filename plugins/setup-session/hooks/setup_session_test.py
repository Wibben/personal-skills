#!/usr/bin/env python3
"""Self-test of setup_session.py, which `python3 -I plugins/setup-session/hooks/setup_session.py --selftest` runs.

Each case makes its own start state in a temporary folder. It points the hook at a local test
repository and a stub `claude`, and sets HOME, CLAUDE_PLUGIN_DATA, and an empty CLAUDE_CONFIG_DIR.
So no case uses the network or writes in the real ~/.claude.
"""

from __future__ import annotations

import contextlib
import fcntl
import io
import json
import os
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Callable

sys.path.insert(0, str(Path(__file__).resolve().parent))
import setup_session  # noqa: E402

HOOK = Path(__file__).resolve().with_name("setup_session.py")
GIT = shutil.which("git") or "git"
COMMIT_FLAGS = ("-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false")
HOOK_TIMEOUT_S = 60  # The timeout of the SessionStart entry in hooks/hooks.json.
CLONE_DELAY_S = 0.5
LEFT_JOIN_S = 20
HOUR_S = 3600
SLOW_FETCH_S = 30
FETCH_LIMIT_S = 15
NOT_UPDATED = ", so the skills did not update"
LIST_LIMIT_S = 0.3
# The module constants that a case can set. The runner restores each one after each case.
CONSTANTS = ("REPO", "CLAUDE", "LOCK_WAIT_S", "START_TIMEOUT_S", "LIST_TIMEOUT_S")
BUILT_IN = {"id": "code-review@claude-plugins-official", "scope": "builtin", "enabled": True}
_left: list[threading.Thread] = []


class Fixture:
    """The start state of one case: a test repository, a home, a data folder, and a stub claude."""

    def __init__(self, base: Path) -> None:
        self.base = base
        self.repo = base / "repo"
        self.url = self.repo.as_uri()
        self.home = base / "home"
        self.config = self.home / ".claude"
        self.data = base / "data"
        self.clone = self.data / "personal-skills"
        self.lock = self.data / "personal-skills.lock"
        self.stamp = self.data / "personal-skills.fetched"
        self.project = base / "project"
        self.plugin_root = base / "plugin"
        self.claude = base / "claude"
        self.git_env = dict(os.environ, HOME=str(self.home), GIT_CONFIG_NOSYSTEM="1",
                            GIT_CONFIG_GLOBAL=os.devnull, GIT_TERMINAL_PROMPT="0")
        for folder in (self.home, self.project, self.plugin_root):
            folder.mkdir(parents=True)
        self.claude.write_text("#!/bin/sh\necho '[]'\n")
        self.claude.chmod(0o755)

    def env(self) -> dict[str, str]:
        """Return the environment that points the hook at this fixture."""
        return {"HOME": str(self.home), "CLAUDE_PLUGIN_DATA": str(self.data), "CLAUDE_CONFIG_DIR": "",
                "CLAUDE_PLUGIN_ROOT": str(self.plugin_root), "CLAUDE_PROJECT_DIR": str(self.project)}

    def enter(self) -> None:
        """Point the imported hook module at this fixture. The runner restores both after the case."""
        os.environ.update(self.env())
        setup_session.REPO = self.url
        setup_session.CLAUDE = str(self.claude)

    def git(self, *args: Any) -> str:
        result = subprocess.run([GIT, *map(str, args)], capture_output=True, text=True, timeout=30,
                                env=self.git_env)
        assert result.returncode == 0, f"fixture: git {args[0]} exits {result.returncode}: {result.stderr.strip()}"
        return result.stdout.strip()

    def commit(self, text: str) -> str:
        """Commit a new text of the demo skill in the test repository, and return the commit."""
        (self.repo / "skills" / "demo" / "SKILL.md").write_text(f"---\nname: demo\n---\n\n{text}\n")
        self.git("-C", self.repo, "add", "-A")
        self.git("-C", self.repo, *COMMIT_FLAGS, "commit", "--quiet", "-m", text)
        return self.head(self.repo)

    def make_repo(self) -> str:
        """Make the test repository with commit 1, and return the commit."""
        for path, text in (("skills/demo/SKILL.md", ""), ("plugins/setup-session/rules/demo.md", "# Demo rule\n"),
                           ("plugins/binc/.claude-plugin/plugin.json", "{}\n")):
            (self.repo / path).parent.mkdir(parents=True, exist_ok=True)
            (self.repo / path).write_text(text)
        self.git("init", "--quiet", self.repo)
        return self.commit("one")

    def clone_repo(self) -> None:
        """Make the shallow clone that the hook keeps, at the HEAD of the test repository."""
        self.data.mkdir(parents=True, exist_ok=True)
        self.git("clone", "--quiet", "--depth", "1", self.url, self.clone)

    def head(self, folder: Path) -> str:
        return self.git("-C", folder, "rev-parse", "HEAD")


def _grab(lock: Path) -> int:
    """Take the lock on the lock file as another session does, and return its descriptor."""
    lock.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(lock, os.O_RDWR | os.O_CREAT)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        os.close(fd)
        raise AssertionError(f"fixture: {lock} is held, so the test cannot take it") from None
    return fd


def _flock_free(lock: Path) -> bool:
    """Return True when another holder can take the lock on the lock file at once. Let it go again."""
    fd = os.open(lock, os.O_RDWR)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return False
    finally:
        os.close(fd)
    return True


def _within(limit_s: float, function: Callable[..., Any], *args: Any) -> Any:
    """Return the result of the call, or fail when it does not end in limit_s seconds."""
    box: dict[str, Any] = {}

    def target() -> None:
        try:
            box["value"] = function(*args)
        except BaseException as error:  # noqa: BLE001  # the caller raises it again
            box["error"] = error

    thread = threading.Thread(target=target, daemon=True)
    thread.start()
    thread.join(limit_s)
    if thread.is_alive():
        _left.append(thread)
        raise AssertionError(f"{function.__name__}{args} did not end in {limit_s} s")
    if "error" in box:
        raise box["error"]
    return box["value"]


def _enter(clone: Path, wait_s: float) -> Any:
    """Return what locked(clone, wait_s) yields."""
    with setup_session.locked(clone, wait_s) as got:
        return got


def _enter_and_probe(clone: Path, wait_s: float, lock: Path) -> tuple[Any, bool, bool]:
    """Return what locked() yields, and whether the lock file exists and is free in its with block."""
    with setup_session.locked(clone, wait_s) as got:
        exists = lock.is_file()
        return got, exists, exists and _flock_free(lock)


def _printed(function: Callable[..., Any], *args: Any) -> str:
    """Return the standard output of the call."""
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        function(*args)
    return out.getvalue()


def _files(folder: Path) -> list[str]:
    return sorted(str(p.relative_to(folder)) for p in folder.rglob("*")) if folder.is_dir() else []


def _with_text(texts: list[str], text: str) -> list[str]:
    return [t for t in texts if text in t]


def lock_excludes(base: Path) -> None:
    """locked() holds <clone>.lock while it yields True, and yields False while another holder has it."""
    world = Fixture(base)
    world.enter()
    clone, lock = world.clone, world.lock
    got, exists, free = _within(2, _enter_and_probe, clone, 0, lock)
    assert got is True, f"locked(clone, 0) on a machine with no data folder yields {got!r}, not True"
    assert exists, f"locked(clone, 0) yields True, and {lock} does not exist in its with block"
    assert not free, f"locked(clone, 0) yields True, and another holder can take {lock} in its with block"
    assert _flock_free(lock), f"{lock} is still held after the with block of locked(clone, 0) ends"

    fd = _grab(lock)
    try:
        got = _within(2, _enter, clone, 0)
        assert got is False, f"locked(clone, 0) yields {got!r} while another holder has {lock}, not False"
        start = time.monotonic()
        got = _within(5, _enter, clone, 0.3)
        waited = time.monotonic() - start
        assert got is False, f"locked(clone, 0.3) yields {got!r} while another holder has {lock}, not False"
        assert waited >= 0.2, f"locked(clone, 0.3) gave up after {waited:.2f} s, not after about 0.3 s"
    finally:
        os.close(fd)

    # The holder lets the lock go while locked() waits: locked() gets it on a later try.
    fd = _grab(lock)
    threading.Timer(0.3, os.close, [fd]).start()
    start = time.monotonic()
    got = _within(5, _enter, clone, 3)
    waited = time.monotonic() - start
    assert got is True, f"locked(clone, 3) yields {got!r} when the holder lets the lock go after 0.3 s, not True"
    assert waited < 2, f"locked(clone, 3) took {waited:.2f} s for a lock that the holder let go after 0.3 s"
    got = _within(2, _enter, clone, 0)
    assert got is True, f"locked(clone, 0) yields {got!r} after the holder let the lock go, not True"


def lock_times_out(base: Path) -> None:
    """Without the lock in LOCK_WAIT_S, run() changes nothing, and choose_binc() saves the answer but links nothing. Each gives one warning."""
    world = Fixture(base)
    world.enter()
    first = world.make_repo()
    world.clone_repo()
    second = world.commit("two")
    setup_session.LOCK_WAIT_S = 0.2
    demo, binc = world.config / "skills" / "demo", world.config / "skills" / setup_session.BINC
    project = world.project

    fd = _grab(world.lock)
    try:
        changes, warnings, *_ = _within(5, setup_session.run, True, project)
        assert not _with_text(warnings, "update lock"), \
            f"run(True) takes the lock, but --check takes no lock: it warns {warnings}"
        assert "installed demo" in changes, f"run(True) while another holder has the lock reports {changes}"

        start = time.monotonic()
        result = _within(3, setup_session.run, False, project)
        waited = time.monotonic() - start
        changes, warnings, changed_rules, skills_changed, question = result
        assert len(warnings) == 1 and "update lock" in warnings[0], \
            f"run(False) while another holder has the lock warns {warnings}, not one warning that holds 'update lock'"
        assert waited >= 0.15, f"run(False) gave up on the lock after {waited:.2f} s, not after LOCK_WAIT_S (0.2 s)"
        assert (changes, changed_rules, skills_changed, question) == ([], [], False, None), \
            f"run(False) without the lock returns the changes {changes}, rules {changed_rules}, " \
            f"skills_changed {skills_changed}, and question {question!r}, not none"
        assert world.head(world.clone) == first, "run(False) without the lock moved the HEAD of the clone"
        assert not os.path.lexists(demo), f"run(False) without the lock made {demo}"
        assert not _files(world.config), f"run(False) without the lock wrote in the config folder: {_files(world.config)}"

        lines = _within(3, _printed, setup_session.choose_binc, "yes").splitlines()
        assert lines[:1] == ["saved: binc yes"], f"choose_binc('yes') without the lock prints {lines}"
        assert any(line.startswith("warning: ") and "update lock" in line for line in lines), \
            f"choose_binc('yes') without the lock prints {lines}, and no warning that holds 'update lock'"
        choices = json.loads((world.data / "choices.json").read_text())
        assert choices.get(setup_session.BINC) == "yes", f"choose_binc('yes') without the lock saved {choices}"
        assert not os.path.lexists(binc), f"choose_binc('yes') without the lock made {binc}"
    finally:
        os.close(fd)

    lines = _within(30, _printed, setup_session.choose_binc, "yes").splitlines()
    assert binc.is_symlink(), f"choose_binc('yes') with the lock free did not link {binc}: {lines}"
    changes, warnings, *_ = _within(30, setup_session.run, False, project)
    assert not _with_text(warnings, "update lock"), f"run(False) with the lock free warns {warnings}"
    assert demo.is_symlink() and demo.resolve() == (world.clone / "skills" / "demo").resolve(), \
        f"run(False) with the lock free did not link {demo}: {changes}, {warnings}"
    assert world.head(world.clone) == second, "run(False) with the lock free did not update the clone to commit 2"


def lock_two_starts(base: Path) -> None:
    """Two hook processes start together on a machine with no clone. Both update, and the clone is whole."""
    world = Fixture(base)
    head = world.make_repo()
    # A slow first clone makes the two starts overlap, as two sessions on a slow network do.
    slow_git = base / "bin" / "git"
    slow_git.parent.mkdir()
    slow_git.write_text(f'#!/bin/sh\nif [ "$1" = clone ]; then sleep {CLONE_DELAY_S}; fi\n'
                        f'exec {shlex.quote(GIT)} "$@"\n')
    slow_git.chmod(0o755)
    env = _hook_env(world, slow_git.parent)
    stdin = base / "stdin.json"
    stdin.write_text("{}")
    runs = []
    for number in (1, 2):
        out, err = base / f"out{number}.txt", base / f"err{number}.txt"
        with open(stdin) as source, open(out, "w") as sink, open(err, "w") as errors:
            process = subprocess.Popen([sys.executable, "-I", str(HOOK)], stdin=source, stdout=sink,
                                       stderr=errors, env=env)
        runs.append((process, out, err))
    deadline = time.monotonic() + HOOK_TIMEOUT_S
    try:
        for process, _, _ in runs:
            process.wait(max(0.0, deadline - time.monotonic()))
    except subprocess.TimeoutExpired:
        raise AssertionError(f"the two hook processes did not end in {HOOK_TIMEOUT_S} s") from None
    finally:
        for process, _, _ in runs:
            if process.poll() is None:
                process.kill()
                process.wait()

    for number, (process, out, err) in enumerate(runs, 1):
        text = out.read_text() + err.read_text()
        assert process.returncode == 0, f"hook process {number} exits {process.returncode}: {text.strip()}"
        for bad in ("could not update", "setup failed", "update lock"):
            assert bad not in text, f"the output of hook process {number} holds {bad!r}: {text.strip()}"
    status = world.git("-C", world.clone, "status", "--porcelain")
    assert status == "", f"git status of the clone after two starts is not clean:\n{status}"
    assert world.head(world.clone) == head, "the HEAD of the clone is not the HEAD of the test repository"
    partial = world.clone.with_name(world.clone.name + ".partial")
    assert not partial.exists(), f"{partial} stayed after two starts"
    demo = world.config / "skills" / "demo"
    assert demo.is_symlink() and demo.resolve() == (world.clone / "skills" / "demo").resolve(), \
        f"{demo} is not a link into the clone after two starts"


def _broken_lock(base: Path) -> tuple[Fixture, str]:
    """Make a clone at commit 1, commit 2 in the test repository, and a folder at <clone>.lock.

    So locked() cannot open the lock file, and raises OSError. Return the fixture and commit 1.
    """
    world = Fixture(base)
    world.enter()
    first = world.make_repo()
    world.clone_repo()
    world.commit("two")
    world.lock.mkdir()
    setup_session.LOCK_WAIT_S = 0.2
    return world, first


def lockerr_run(base: Path) -> None:
    """When the lock file cannot be opened, run(False) gives one warning and changes nothing."""
    world, first = _broken_lock(base)
    result = _within(3, setup_session.run, False, world.project)
    changes, warnings, changed_rules, skills_changed, question = result
    assert len(warnings) == 1 and "could not open the update lock" in warnings[0], \
        f"run(False) with a folder at <clone>.lock warns {warnings}, " \
        "not one warning that holds 'could not open the update lock'"
    assert (changes, changed_rules, skills_changed, question) == ([], [], False, None), \
        f"run(False) with no lock returns the changes {changes}, rules {changed_rules}, " \
        f"skills_changed {skills_changed}, and question {question!r}, not none"
    assert world.head(world.clone) == first, "run(False) with no lock moved the HEAD of the clone"
    assert not _files(world.config), f"run(False) with no lock wrote in the config folder: {_files(world.config)}"


def lockerr_binc(base: Path) -> None:
    """When the lock file cannot be opened, choose_binc() saves the answer, warns, and links nothing."""
    world, _ = _broken_lock(base)
    binc = world.config / "skills" / setup_session.BINC
    lines = _within(3, _printed, setup_session.choose_binc, "yes").splitlines()
    assert lines[:1] == ["saved: binc yes"], f"choose_binc('yes') with a folder at <clone>.lock prints {lines}"
    assert len(lines) == 2 and lines[1].startswith("warning: ") and "could not open the update lock" in lines[1], \
        f"choose_binc('yes') with no lock prints {lines}, " \
        "not one warning line after the saved line that holds 'could not open the update lock'"
    choices = json.loads((world.data / "choices.json").read_text())
    assert choices.get(setup_session.BINC) == "yes", f"choose_binc('yes') with no lock saved {choices}"
    assert not os.path.lexists(binc), f"choose_binc('yes') with no lock made {binc}"


def _set_age(path: Path, age_s: float) -> float:
    """Make the file with a time age_s seconds ago, and return that time."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch()
    when = time.time() - age_s
    os.utime(path, (when, when))
    return when


def _stop(pid_file: Path) -> None:
    """Stop the process whose ID the file holds, so that a call that did not end can end."""
    with contextlib.suppress(OSError, ValueError):
        os.kill(int(pid_file.read_text()), signal.SIGKILL)


def _linked(world: Fixture, name: str) -> bool:
    link = world.config / "skills" / name
    return link.is_symlink() and link.resolve() == (world.clone / "skills" / name).resolve()


def start_fetches(base: Path) -> None:
    """Each SessionStart event fetches, also when <clone>.fetched is new. A fetch that works renews that file."""
    world = Fixture(base)
    world.enter()
    world.make_repo()
    world.clone_repo()
    second = world.commit("two")
    old = _set_age(world.stamp, HOUR_S)
    changes, warnings, *_ = _within(30, setup_session.run, False, world.project)
    assert world.head(world.clone) == second, \
        f"run(False) with a <clone>.fetched of 1 hour did not fetch commit 2: {changes}, {warnings}"
    assert not _with_text(warnings, "could not update"), f"run(False) with a reachable origin warns {warnings}"
    assert world.stamp.stat().st_mtime > old + HOUR_S / 2, "run(False) fetched, and did not renew <clone>.fetched"

    env = _hook_env(world)
    for source, text in (("resume", "three"), ("compact", "four")):
        commit = world.commit(text)
        result = subprocess.run([sys.executable, "-I", str(HOOK)], input=json.dumps({"source": source}),
                                capture_output=True, text=True, timeout=HOOK_TIMEOUT_S, env=env)
        output = (result.stdout + result.stderr).strip()
        assert result.returncode == 0, f"the hook process with the source {source} exits {result.returncode}: {output}"
        assert "could not update" not in output, f"the hook process with the source {source} prints {output}"
        assert world.head(world.clone) == commit, \
            f"the hook process with the source {source} and a new <clone>.fetched did not fetch commit '{text}'"


def start_syncs(base: Path) -> None:
    """A SessionStart event links each skill of the clone, also a skill that its fetch brings."""
    world = Fixture(base)
    world.enter()
    world.make_repo()
    world.clone_repo()
    extra = world.repo / "skills" / "extra" / "SKILL.md"
    extra.parent.mkdir(parents=True)
    extra.write_text("---\nname: extra\n---\n\nextra\n")
    world.commit("two")
    _set_age(world.stamp, HOUR_S)
    changes, warnings, _, skills_changed, _ = _within(30, setup_session.run, False, world.project)
    assert "installed demo" in changes, f"run(False) with no <config>/skills/demo returns the changes {changes}"
    assert skills_changed is True, f"run(False) installed demo, and returns skills_changed {skills_changed!r}"
    assert _linked(world, "demo"), f"run(False) did not link <config>/skills/demo into the clone: {warnings}"
    assert "installed extra" in changes and _linked(world, "extra"), \
        f"run(False) did not link the skill extra, which commit 2 adds, into the clone: {changes}, {warnings}"


def start_offline(base: Path) -> None:
    """When the fetch fails, a SessionStart event warns and syncs from the clone. The clone and its time stay."""
    world = Fixture(base)
    world.enter()
    first = world.make_repo()
    world.clone_repo()
    world.git("-C", world.clone, "remote", "set-url", "origin", base / "missing")
    old = _set_age(world.stamp, HOUR_S)
    changes, warnings, *_ = _within(30, setup_session.run, False, world.project)
    hits = [w for w in _with_text(warnings, "could not update") if "using the copy on this machine" in w]
    assert hits, f"run(False) with an unreachable origin and a <clone>.fetched of 1 hour warns {warnings}, " \
        "not 'could not update' with 'using the copy on this machine'"
    assert world.head(world.clone) == first, "run(False) with an unreachable origin moved the HEAD of the clone"
    assert abs(world.stamp.stat().st_mtime - old) < 1, "run(False) renewed <clone>.fetched after a failed fetch"
    assert _linked(world, "demo"), f"run(False) after a failed fetch did not link demo from the clone: {changes}"


def _run_stalled(world: Fixture, command: str) -> None:
    """Run run(False) with START_TIMEOUT_S 0.5, while each git command `command` stalls.

    A git script on the PATH runs `exec sleep` for that command, so that the timeout stops the sleep
    itself, and no sleep keeps the output pipes open. Each other command runs the real git.
    """
    pid_file = world.base / f"{command}.pid"
    slow_git = world.base / "bin" / "git"
    slow_git.parent.mkdir()
    slow_git.write_text(f'#!/bin/sh\nfor arg in "$@"; do\n  if [ "$arg" = {command} ]; then\n'
                        f'    echo $$ > {shlex.quote(str(pid_file))}\n    exec sleep {SLOW_FETCH_S}\n  fi\ndone\n'
                        f'exec {shlex.quote(GIT)} "$@"\n')
    slow_git.chmod(0o755)
    os.environ["PATH"] = f"{slow_git.parent}{os.pathsep}{os.environ.get('PATH', '')}"
    setup_session.START_TIMEOUT_S = 0.5
    try:
        _, warnings, *_ = _within(5, setup_session.run, False, world.project)
    except AssertionError:
        _stop(pid_file)
        raise
    hits = [w for w in _with_text(warnings, "could not update") if f"{command} took longer than 0.5 s" in w]
    assert hits, f"run(False) with a git {command} that stalls and START_TIMEOUT_S 0.5 warns {warnings}, " \
        f"not 'could not update' with '{command} took longer than 0.5 s'"


def start_timeout(base: Path) -> None:
    """At a SessionStart event, a fetch that stalls stops after START_TIMEOUT_S, and not after GIT_TIMEOUT_S."""
    world = Fixture(base)
    world.enter()
    first = world.make_repo()
    world.clone_repo()
    world.commit("two")
    _run_stalled(world, "fetch")
    assert world.head(world.clone) == first, "run(False) with a fetch that stalls moved the HEAD of the clone"


def start_timeout_reset(base: Path) -> None:
    """At a SessionStart event, a reset that stalls after a fetch that works stops after START_TIMEOUT_S."""
    world = Fixture(base)
    world.enter()
    first = world.make_repo()
    world.clone_repo()
    world.commit("two")
    old = _set_age(world.stamp, HOUR_S)
    _run_stalled(world, "reset")
    assert world.head(world.clone) == first, "run(False) with a reset that stalls moved the HEAD of the clone"
    assert abs(world.stamp.stat().st_mtime - old) < 1, "run(False) renewed <clone>.fetched after a reset that stalled"


def start_timeout_clone(base: Path) -> None:
    """At a SessionStart event on a machine with no clone, a first clone that stalls stops after START_TIMEOUT_S."""
    world = Fixture(base)
    world.enter()
    world.make_repo()
    _run_stalled(world, "clone")
    partial = world.clone.with_name(world.clone.name + ".partial")
    assert not os.path.lexists(world.clone), f"run(False) with a clone that stalls left {world.clone}"
    assert not os.path.lexists(partial), f"run(False) with a clone that stalls left {partial}"
    assert not world.stamp.exists(), "run(False) with a clone that stalls made <clone>.fetched"
    assert not os.path.lexists(world.config / "skills" / "demo"), "run(False) with no clone linked demo"


def _tried(world: Fixture) -> Path:
    return world.data / "personal-skills.tried"


def _hook_env(world: Fixture, path: Path | None = None) -> dict[str, str]:
    """Return the environment of a hook process for the fixture, with the folder path first on the PATH."""
    env = dict(os.environ, **world.env(), SETUP_SESSION_REPO=world.url, SETUP_SESSION_CLAUDE=str(world.claude))
    if path is not None:
        env["PATH"] = f"{path}{os.pathsep}{os.environ.get('PATH', '')}"
    return env


def _hook(env: dict[str, str], option: str, limit_s: float) -> tuple[str, float]:
    """Run the hook with the option, and return its output and its time. Fail unless it exits 0 in limit_s.

    Its stdin stays open, as a Bash command can have it, so a hook that reads stdin does not end.
    """
    read_end, write_end = os.pipe()
    start = time.monotonic()
    try:
        result = subprocess.run([sys.executable, "-I", str(HOOK), option], stdin=read_end, capture_output=True,
                                text=True, timeout=limit_s, env=env)
    except subprocess.TimeoutExpired:
        raise AssertionError(f"the hook process with {option} did not end in {limit_s} s, or a process that it "
                             "started kept its output open") from None
    finally:
        os.close(read_end)
        os.close(write_end)
    took = time.monotonic() - start
    output = (result.stdout + result.stderr).strip()
    assert result.returncode == 0, f"the hook process with {option} exits {result.returncode}: {output}"
    return output, took


def _slow_fetch_git(world: Fixture, delay_s: float) -> tuple[Path, Path]:
    """Put a git script that waits delay_s before each fetch. Return its folder and the file of its fetch PIDs.

    The script runs `exec` for the real git after the wait, so each PID in the file is alive until its fetch ends.
    """
    pid_file = world.base / "fetch.pids"
    slow_git = world.base / "bin" / "git"
    slow_git.parent.mkdir()
    slow_git.write_text(f'#!/bin/sh\nfor arg in "$@"; do\n  if [ "$arg" = fetch ]; then\n'
                        f'    echo $$ >> {shlex.quote(str(pid_file))}\n    sleep {delay_s}\n  fi\ndone\n'
                        f'exec {shlex.quote(GIT)} "$@"\n')
    slow_git.chmod(0o755)
    return slow_git.parent, pid_file


def _pids(pid_file: Path) -> list[int]:
    return [int(line) for line in pid_file.read_text().split()] if pid_file.is_file() else []


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _lock_free(world: Fixture) -> bool:
    return not world.lock.exists() or _flock_free(world.lock)


def _settle(world: Fixture, pid_file: Path) -> None:
    """Wait until each fetch of the slow git ends and the lock is free, so no process writes in the folder later.

    Stop each fetch that is still alive after LEFT_JOIN_S.
    """
    deadline = time.monotonic() + LEFT_JOIN_S
    while time.monotonic() < deadline:
        if not any(_alive(pid) for pid in _pids(pid_file)) and _lock_free(world):
            return
        time.sleep(0.2)
    for pid in _pids(pid_file):
        with contextlib.suppress(OSError):
            os.kill(pid, signal.SIGKILL)


def stale_due(base: Path) -> None:
    """fetch_due() is true when <clone>.fetched is older than 24 hours or absent, and <clone>.tried is not newer than 10 minutes."""
    world = Fixture(base)
    world.enter()
    world.data.mkdir(parents=True)
    tried = _tried(world)
    # The second now is 10 days before the clock, so a fetch_due() that reads the clock and not now fails.
    for label, now in (("the clock", time.time()), ("10 days ago", time.time() - 10 * 24 * HOUR_S)):
        steps = (("a <clone>.fetched of 1 minute", 60, None, False),
                 ("a <clone>.fetched of 23 hours", 23 * HOUR_S, None, False),
                 ("a <clone>.fetched of 25 hours", 25 * HOUR_S, None, True),
                 ("no <clone>.fetched", None, None, True),
                 ("no <clone>.fetched and a <clone>.tried of 1 minute", None, 60, False),
                 ("a <clone>.fetched of 25 hours and a <clone>.tried of 1 minute", 25 * HOUR_S, 60, False),
                 ("a <clone>.fetched of 25 hours and a <clone>.tried of 9 minutes", 25 * HOUR_S, 9 * 60, False),
                 ("a <clone>.fetched of 25 hours and a <clone>.tried of 11 minutes", 25 * HOUR_S, 11 * 60, True),
                 ("no <clone>.fetched and a <clone>.tried of 11 minutes", None, 11 * 60, True),
                 ("a <clone>.fetched of 1 minute and a <clone>.tried of 11 minutes", 60, 11 * 60, False))
        for text, fetched_age, tried_age, expected in steps:
            for path, age in ((world.stamp, fetched_age), (tried, tried_age)):
                path.unlink(missing_ok=True)
                if age is not None:
                    path.touch()
                    os.utime(path, (now - age, now - age))
            got = setup_session.fetch_due(world.clone, now)
            assert bool(got) is expected, \
                f"fetch_due(clone, now) with now at {label} and {text} returns {got!r}, not {expected}"


def stale_fresh_no_spawn(base: Path) -> None:
    """--if-stale starts no fetch with a new <clone>.fetched, or with a new <clone>.tried. It prints nothing."""
    world = Fixture(base)
    first = world.make_repo()
    world.clone_repo()
    world.commit("two")
    env = _hook_env(world)
    _set_age(world.stamp, 60)
    try:
        output, _ = _hook(env, "--if-stale", 2)
        assert output == "", f"the hook process with --if-stale and a new <clone>.fetched prints {output!r}"
        assert not _tried(world).exists(), \
            "the hook process with --if-stale and a new <clone>.fetched made <clone>.tried"
        time.sleep(1.5)
        assert world.head(world.clone) == first, \
            "the clone fetched commit 2 after --if-stale with a <clone>.fetched of 1 minute"

        # A fetch failed 1 minute ago, so this prompt does not try again.
        _set_age(world.stamp, 25 * HOUR_S)
        tried = _set_age(_tried(world), 60)
        output, _ = _hook(env, "--if-stale", 2)
        assert output == "", f"the hook process with --if-stale and a new <clone>.tried prints {output!r}"
        assert abs(_tried(world).stat().st_mtime - tried) < 1, \
            "the hook process with --if-stale and a <clone>.tried of 1 minute renewed <clone>.tried"
        time.sleep(1.5)
        assert world.head(world.clone) == first, \
            "the clone fetched commit 2 after --if-stale with a <clone>.tried of 1 minute"
        assert not _files(world.config), f"--if-stale wrote in the config folder: {_files(world.config)}"
    finally:
        _settle(world, world.base / "fetch.pids")


def stale_background_fetch(base: Path) -> None:
    """With a stale clone, --if-stale ends at once, and a detached process fetches while it holds the update lock."""
    world = Fixture(base)
    first = world.make_repo()
    world.clone_repo()
    second = world.commit("two")
    old = _set_age(world.stamp, 25 * HOUR_S)
    folder, pid_file = _slow_fetch_git(world, 3)
    try:
        output, took = _hook(_hook_env(world, folder), "--if-stale", 2)
        assert world.head(world.clone) == first, \
            f"the clone is at commit 2 when --if-stale ends after {took:.2f} s, so the prompt waited for the fetch"
        assert output == "", f"the hook process with --if-stale and a stale clone prints {output!r}"
        assert _tried(world).is_file(), "the hook process with --if-stale and a stale clone made no <clone>.tried"

        deadline = time.monotonic() + LEFT_JOIN_S
        while not _pids(pid_file) and time.monotonic() < deadline:
            time.sleep(0.05)
        assert _pids(pid_file), f"no git fetch started in {LEFT_JOIN_S} s after --if-stale with a stale clone"
        assert world.lock.exists() and not _flock_free(world.lock), \
            "the background process runs git fetch, and no process holds <clone>.lock"

        done = False
        while not done and time.monotonic() < deadline:
            time.sleep(0.2)
            done = (world.head(world.clone) == second and world.stamp.stat().st_mtime > old + HOUR_S
                    and _lock_free(world))
        assert world.head(world.clone) == second, \
            f"the background process of --if-stale did not fetch commit 2 in {LEFT_JOIN_S} s"
        assert world.stamp.stat().st_mtime > old + HOUR_S, \
            "the background process of --if-stale fetched, and did not renew <clone>.fetched"
        assert done, f"the background process of --if-stale still holds <clone>.lock after {LEFT_JOIN_S} s"
        assert not _files(world.config), \
            f"the background process of --if-stale wrote in the config folder: {_files(world.config)}"
    finally:
        _settle(world, pid_file)


def stale_offline(base: Path) -> None:
    """--refresh-stale with an unreachable origin, and each option with no usable data folder, exit 0 and print nothing."""
    world = Fixture(base)
    first = world.make_repo()
    world.clone_repo()
    world.git("-C", world.clone, "remote", "set-url", "origin", base / "missing")
    old = _set_age(world.stamp, 25 * HOUR_S)
    output, _ = _hook(_hook_env(world), "--refresh-stale", 30)
    assert output == "", f"the hook process with --refresh-stale and an unreachable origin prints {output!r}"
    assert world.head(world.clone) == first, "--refresh-stale with an unreachable origin moved the HEAD of the clone"
    assert abs(world.stamp.stat().st_mtime - old) < 1, \
        "--refresh-stale renewed <clone>.fetched after a failed fetch"

    # A data folder that is a file makes each path below it fail with an OSError.
    env = dict(_hook_env(world), CLAUDE_PLUGIN_DATA=str(world.project / "data-file"))
    (world.project / "data-file").write_text("not a folder\n")
    for option in ("--if-stale", "--refresh-stale"):
        output, _ = _hook(env, option, 5)
        assert output == "", f"the hook process with {option} and a data folder that is a file prints {output!r}"
    assert (world.project / "data-file").read_text() == "not a folder\n", "a hook process changed the data file"


def stale_locked(base: Path) -> None:
    """--refresh-stale skips when another process holds the lock, or when <clone>.fetched is new. Otherwise it fetches."""
    world = Fixture(base)
    first = world.make_repo()
    world.clone_repo()
    second = world.commit("two")
    env = _hook_env(world)
    _set_age(world.stamp, 25 * HOUR_S)
    fd = _grab(world.lock)
    try:
        output, _ = _hook(env, "--refresh-stale", 2)
        assert output == "", f"the hook process with --refresh-stale while another holder has the lock prints {output!r}"
        assert world.head(world.clone) == first, \
            "--refresh-stale fetched while another holder has <clone>.lock"
    finally:
        os.close(fd)

    _set_age(world.stamp, 60)
    output, _ = _hook(env, "--refresh-stale", 30)
    assert output == "", f"the hook process with --refresh-stale and a new <clone>.fetched prints {output!r}"
    assert world.head(world.clone) == first, "--refresh-stale fetched with a <clone>.fetched of 1 minute"

    old = _set_age(world.stamp, 25 * HOUR_S)
    output, _ = _hook(env, "--refresh-stale", 30)
    assert output == "", f"the hook process with --refresh-stale and a free lock prints {output!r}"
    assert world.head(world.clone) == second, \
        "--refresh-stale with a free lock and a <clone>.fetched of 25 hours did not fetch commit 2"
    assert world.stamp.stat().st_mtime > old + HOUR_S, "--refresh-stale fetched, and did not renew <clone>.fetched"
    assert not _files(world.config), f"--refresh-stale wrote in the config folder: {_files(world.config)}"


def _fetch_process(env: dict[str, str]) -> tuple[int, list[str], str]:
    """Run the hook with --fetch, and return its exit code, its stdout lines, and its stderr.

    Its stdin stays open, as a Bash command can have it, so a hook that reads stdin does not end.
    """
    read_end, write_end = os.pipe()
    try:
        result = subprocess.run([sys.executable, "-I", str(HOOK), "--fetch"], stdin=read_end, capture_output=True,
                                text=True, timeout=FETCH_LIMIT_S, env=env)
    except subprocess.TimeoutExpired:
        raise AssertionError(f"the hook process with --fetch did not end in {FETCH_LIMIT_S} s, "
                             "so it reads its stdin or waits for the lock") from None
    finally:
        os.close(read_end)
        os.close(write_end)
    return result.returncode, result.stdout.splitlines(), result.stderr.strip()


def _probe_git(world: Fixture, fail: str = "", empty: str = "") -> tuple[Path, Path]:
    """Put a git script that records whether <clone>.lock is held at each git command. Return its folder and record.

    Each record line is `held` or `free`, then the arguments. With fail, each git command `fail` writes
    `stub: <fail> failed` on stderr and exits 1. With empty, each git command `empty` prints nothing and
    exits 0. Each other command runs the real git.
    """
    probe, record = world.base / "probe.py", world.base / "git-calls.txt"
    probe.write_text("import fcntl, os, sys\n"
                     "try:\n    fd = os.open(sys.argv[1], os.O_RDWR)\nexcept OSError:\n    print('free')\n"
                     "    sys.exit()\n"
                     "try:\n    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)\nexcept BlockingIOError:\n"
                     "    print('held')\nelse:\n    print('free')\n")
    failing = (f'for arg in "$@"; do\n  if [ "$arg" = {fail} ]; then\n'
               f'    echo "stub: {fail} failed" >&2\n    exit 1\n  fi\ndone\n') if fail else ""
    if empty:
        failing += f'for arg in "$@"; do\n  if [ "$arg" = {empty} ]; then\n    exit 0\n  fi\ndone\n'
    probe_git = world.base / "bin" / "git"
    probe_git.parent.mkdir(exist_ok=True)
    probe_git.write_text(f"#!/bin/sh\nstate=$({shlex.quote(sys.executable)} -I {shlex.quote(str(probe))} "
                         f"{shlex.quote(str(world.lock))})\n"
                         f'echo "$state $*" >> {shlex.quote(str(record))}\n{failing}'
                         f'exec {shlex.quote(GIT)} "$@"\n')
    probe_git.chmod(0o755)
    return probe_git.parent, record


def _exits(function: Callable[..., Any], *args: Any) -> tuple[Any, list[str]]:
    """Return the code of the SystemExit that the call raises, or 'no SystemExit', and its stdout lines."""
    out = io.StringIO()
    code: Any = "no SystemExit"
    with contextlib.redirect_stdout(out):
        try:
            function(*args)
        except SystemExit as error:
            code = error.code
    return code, out.getvalue().splitlines()


def force_fetches(base: Path) -> None:
    """--fetch reads no stdin, fetches with a new <clone>.fetched, syncs, and prints `fetched: <clone> at <hash>` first.

    Each git command of the hook, the read of the hash included, runs while it holds the update lock.
    """
    world = Fixture(base)
    world.make_repo()
    world.clone_repo()
    second = world.commit("two")
    _set_age(world.stamp, 60)
    folder, record = _probe_git(world)
    code, lines, errors = _fetch_process(_hook_env(world, folder))
    assert code == 0, f"the hook process with --fetch and a reachable origin exits {code}: {lines}, {errors}"
    assert world.head(world.clone) == second, \
        f"the hook process with --fetch and a <clone>.fetched of 1 minute did not fetch commit 2: {lines}"
    short = world.git("-C", world.clone, "rev-parse", "--short", "HEAD")
    assert second.startswith(short), f"fixture: the short hash {short} is not of commit 2 {second}"
    first_line = lines[0] if lines else ""
    assert first_line.startswith("fetched: ") and str(world.clone) in first_line and first_line.endswith(f" at {short}"), \
        f"the first line of --fetch is {first_line!r}, not 'fetched: {world.clone} at {short}': {lines}"
    assert "installed demo" in lines and _linked(world, "demo"), \
        f"the hook process with --fetch did not sync demo, or printed no line 'installed demo': {lines}"
    assert not _warnings(lines), f"--fetch that worked warns: {lines}"

    calls = record.read_text().splitlines() if record.is_file() else []
    assert any(" fetch " in call for call in calls), f"fixture: the probe git recorded no fetch: {calls}"
    free = [call for call in calls if not call.startswith("held ")]
    assert not free, f"the hook process with --fetch ran git without the update lock: {free}"


def force_offline(base: Path) -> None:
    """--fetch exits 1 when the fetch fails or the hash cannot be read, prints no fetched line, and still syncs."""
    world = Fixture(base)
    first = world.make_repo()
    world.clone_repo()
    second = world.commit("two")
    world.git("-C", world.clone, "remote", "set-url", "origin", base / "missing")
    old = _set_age(world.stamp, 60)
    code, lines, errors = _fetch_process(_hook_env(world))
    assert code == 1, f"the hook process with --fetch and an unreachable origin exits {code}: {lines}, {errors}"
    assert not [line for line in lines if line.startswith("fetched: ")], \
        f"--fetch with an unreachable origin prints a fetched line: {lines}"
    assert [line for line in _warnings(lines) if "could not update" in line], \
        f"--fetch with an unreachable origin prints no line 'warning: ' with 'could not update': {lines}"
    assert world.head(world.clone) == first, "--fetch with an unreachable origin moved the HEAD of the clone"
    assert abs(world.stamp.stat().st_mtime - old) < 1, "--fetch renewed <clone>.fetched after a failed fetch"
    assert "installed demo" in lines and _linked(world, "demo"), \
        f"--fetch with an unreachable origin did not sync demo from the copy on this machine: {lines}"

    # The fetch works, and the read of the hash fails: the fetch counts as one that did not work.
    world.git("-C", world.clone, "remote", "set-url", "origin", world.url)
    folder, _ = _probe_git(world, fail="rev-parse")
    code, lines, errors = _fetch_process(_hook_env(world, folder))
    assert code == 1, f"--fetch with a git rev-parse that fails exits {code}: {lines}, {errors}"
    assert not [line for line in lines if line.startswith("fetched: ")], \
        f"--fetch with a git rev-parse that fails prints a fetched line: {lines}"
    hits = [line for line in _warnings(lines)
            if "could not read the commit of the clone (" in line and "stub: rev-parse failed" in line]
    assert hits, f"--fetch with a git rev-parse that fails prints no line 'warning: could not read the commit " \
        f"of the clone (stub: rev-parse failed)': {lines}, {errors}"
    assert world.head(world.clone) == second, f"--fetch with a reachable origin did not fetch commit 2: {lines}"


def force_locked(base: Path) -> None:
    """Without the update lock in LOCK_WAIT_S, fetch_now() prints one warning, changes nothing, and raises SystemExit(1)."""
    world = Fixture(base)
    world.enter()
    first = world.make_repo()
    world.clone_repo()
    world.commit("two")
    setup_session.LOCK_WAIT_S = 0.2
    fd = _grab(world.lock)
    try:
        start = time.monotonic()
        code, lines = _within(3, _exits, setup_session.fetch_now, world.project)
        waited = time.monotonic() - start
    finally:
        os.close(fd)
    expected = f"warning: another session holds the update lock{NOT_UPDATED}"
    assert code == 1, f"fetch_now() while another holder has the lock ends with {code!r}, not SystemExit(1): {lines}"
    assert lines == [expected], f"fetch_now() while another holder has the lock prints {lines}, not [{expected!r}]"
    assert waited >= 0.15, f"fetch_now() gave up on the lock after {waited:.2f} s, not after LOCK_WAIT_S (0.2 s)"
    assert world.head(world.clone) == first, "fetch_now() without the lock moved the HEAD of the clone"
    assert not _files(world.config), f"fetch_now() without the lock wrote in the config folder: {_files(world.config)}"

    # A folder at <clone>.lock: locked() cannot open the lock file.
    world.lock.unlink()
    world.lock.mkdir()
    code, lines = _within(3, _exits, setup_session.fetch_now, world.project)
    assert code == 1, f"fetch_now() with a folder at <clone>.lock ends with {code!r}, not SystemExit(1): {lines}"
    assert len(lines) == 1 and lines[0].startswith("warning: could not open the update lock") \
        and lines[0].endswith(NOT_UPDATED), \
        f"fetch_now() with a folder at <clone>.lock prints {lines}, not one line " \
        f"'warning: could not open the update lock (...){NOT_UPDATED}'"
    assert world.head(world.clone) == first, "fetch_now() with a folder at <clone>.lock moved the HEAD of the clone"
    assert not _files(world.config), f"fetch_now() with no lock wrote in the config folder: {_files(world.config)}"


def _warnings(lines: list[str]) -> list[str]:
    return [line for line in lines if line.startswith("warning: ")]


def forceerr_sync(base: Path) -> None:
    """When the sync raises OSError, --fetch prints `warning: setup failed: <error>`, exits 1, and shows no traceback."""
    world = Fixture(base)
    world.make_repo()
    world.clone_repo()
    world.commit("two")
    # A file at <config>/rules makes the write of a rule raise FileExistsError, after the fetch worked.
    rules = world.config / "rules"
    rules.parent.mkdir(parents=True)
    rules.write_text("not a folder\n")
    code, lines, errors = _fetch_process(_hook_env(world))
    assert code == 1, f"--fetch with a sync that raises OSError exits {code}: {lines}, {errors}"
    assert "Traceback" not in errors, f"--fetch with a sync that raises OSError shows a traceback: {errors}"
    assert not [line for line in lines if line.startswith("fetched: ")], \
        f"--fetch with a sync that raises OSError prints a fetched line: {lines}"
    warnings = _warnings(lines)
    assert len(warnings) == 1 and warnings[0].startswith("warning: setup failed: ") and str(rules) in warnings[0], \
        f"--fetch with a file at {rules} prints the warnings {warnings}, not one 'warning: setup failed: <error>' " \
        f"that names {rules}: {lines}, {errors}"
    assert rules.read_text() == "not a folder\n", f"--fetch changed the file at {rules}"


def forceerr_empty_hash(base: Path) -> None:
    """When git rev-parse exits 0 and prints nothing, --fetch exits 1, prints no fetched line, and warns once."""
    world = Fixture(base)
    world.make_repo()
    world.clone_repo()
    second = world.commit("two")
    folder, _ = _probe_git(world, empty="rev-parse")
    code, lines, errors = _fetch_process(_hook_env(world, folder))
    expected = "could not read the commit of the clone (git rev-parse printed no commit)"
    assert code == 1, f"--fetch with a git rev-parse that prints nothing exits {code}: {lines}, {errors}"
    assert not [line for line in lines if line.startswith("fetched: ")], \
        f"--fetch with a git rev-parse that prints nothing prints a fetched line: {lines}"
    warnings = _warnings(lines)
    assert len(warnings) == 1 and expected in warnings[0], \
        f"--fetch with a git rev-parse that prints nothing warns {warnings}, not one warning with {expected!r}"
    assert world.head(world.clone) == second, f"--fetch with a reachable origin did not fetch commit 2: {lines}"


def _synced(name: str, install: Path, enabled: bool = True) -> dict[str, Any]:
    """Return the entry of `claude plugin list --json` for a skill that claude.ai syncs as a plugin."""
    return {"id": f"{name}@synced", "version": "1.0.0", "scope": "user", "enabled": enabled,
            "installPath": str(install)}


def _plugin_folder(world: Fixture, folder: str) -> Path:
    return world.config / "plugins" / "synced" / "b1" / folder


def _plugin_copy(install: Path, source: Path | None, skill: str = "demo") -> Path:
    """Make a plugin folder as claude.ai syncs it, with a copy of source as skills/<skill>. Return the folder.

    The folder is in <config>/plugins/synced/, so a build that globs that folder finds each generation.
    """
    (install / ".claude-plugin").mkdir(parents=True)
    (install / ".claude-plugin" / "plugin.json").write_text(json.dumps({"name": skill}) + "\n")
    if source is not None:
        shutil.copytree(source, install / "skills" / skill)
    return install


def _list_stub(world: Fixture, entries: Any = (), script: str = "") -> Path:
    """Make the stub claude print the entries as JSON for `plugin list --json`. Return the file of its calls.

    The stub writes its arguments in that file at each call, and exits 3 for other arguments. With
    script, it runs that shell text in place of the print.
    """
    listing, record = world.base / "list.json", world.base / "claude-calls.txt"
    listing.write_text(json.dumps(list(entries)))
    world.claude.write_text(f'#!/bin/sh\necho "$*" >> {shlex.quote(str(record))}\n'
                            f'if [ "$*" != "plugin list --json" ]; then\n  echo "stub: arguments $*" >&2\n'
                            f'  exit 3\nfi\n{script or "cat " + shlex.quote(str(listing))}\n')
    world.claude.chmod(0o755)
    return record


def _calls(record: Path) -> list[str]:
    return record.read_text().splitlines() if record.is_file() else []


def _skill_clone(world: Fixture) -> Path:
    """Make <clone>/skills/demo as a fetched clone holds it. Return the skill folder."""
    skill = world.clone / "skills" / "demo"
    (skill / "references").mkdir(parents=True)
    (skill / "SKILL.md").write_text("---\nname: demo\n---\n\nThe demo skill.\n")
    (skill / "references" / "note.md").write_text("A note.\n")
    return skill


def _sync(world: Fixture, write: bool, plugins: Any) -> tuple[list[str], list[str]]:
    return setup_session.sync_skills(world.config, world.clone, world.project, write, plugins)


def plugin_copy_found(base: Path) -> None:
    """A skill that claude.ai syncs as the plugin <name>@synced gets no link and no warning. The list runs once."""
    world = Fixture(base)
    world.enter()
    world.make_repo()
    world.clone_repo()
    install = _plugin_copy(_plugin_folder(world, "demo~g2"), world.repo / "skills" / "demo")
    record = _list_stub(world, [BUILT_IN, _synced("demo", install)])
    demo = world.config / "skills" / "demo"
    changes, warnings, *_ = _within(30, setup_session.run, False, world.project)
    assert not os.path.lexists(demo), \
        f"run(False) made {demo}, and the list holds demo@synced with a copy at {install}: {changes}, {warnings}"
    assert not _with_text(changes, "installed demo"), f"run(False) with a plugin copy of demo returns {changes}"
    assert not _with_text(warnings, "differs"), f"run(False) with a plugin copy equal to the clone warns {warnings}"
    assert not _with_text(warnings, "were not installed"), \
        f"run(False) with a stub claude that lists the plugins warns {warnings}"
    assert _calls(record) == ["plugin list --json"], \
        f"run(False) ran the stub claude with {_calls(record)}, not once with 'plugin list --json'"

    # The answer no to the binc question still lists the plugins, because the skills need the list.
    setup_session.save_choice(world.data, setup_session.BINC, "no")
    changes, warnings, *_ = _within(5, setup_session.run, True, world.project)
    assert not _with_text(changes, "installed demo") and not _with_text(warnings, "were not installed"), \
        f"run(True) with the answer no and a plugin copy of demo returns {changes}, {warnings}"
    assert len(_calls(record)) == 2, \
        f"run(True) with the answer no ran the stub claude {len(_calls(record)) - 1} times, not once"

    # A plugin that the Client disabled stays in the list, so it still counts as a copy.
    _list_stub(world, [_synced("demo", install, enabled=False), BUILT_IN])
    changes, warnings, *_ = _within(5, setup_session.run, True, world.project)
    assert not _with_text(changes, "installed demo") and not _with_text(warnings, "were not installed"), \
        f"run(True) with a disabled plugin copy of demo returns {changes}, {warnings}"


def plugin_link_removed(base: Path) -> None:
    """sync_skills() removes the hook's own link of a skill that claude.ai syncs as a plugin. --check only reports it."""
    world = Fixture(base)
    source = _skill_clone(world)
    install = _plugin_copy(_plugin_folder(world, "demo~g2"), source)
    plugins = [BUILT_IN, _synced("demo", install)]
    link = world.config / "skills" / "demo"
    link.parent.mkdir(parents=True)
    link.symlink_to(source)
    changes, warnings = _sync(world, False, plugins)
    assert link.is_symlink(), "sync_skills() with write False removed the link of demo"
    assert _with_text(changes, "removed the local link for demo"), \
        f"sync_skills() with write False and a plugin copy of demo returns the changes {changes}"
    changes, warnings = _sync(world, True, plugins)
    assert not os.path.lexists(link), f"sync_skills() with write True kept {link} beside a plugin copy of demo"
    assert _with_text(changes, "removed the local link for demo"), \
        f"sync_skills() with write True and a plugin copy of demo returns the changes {changes}"
    assert not warnings, f"sync_skills() with a plugin copy equal to the clone warns {warnings}"


def plugin_current_generation(base: Path) -> None:
    """sync_skills() compares the copy at the installPath of <name>@synced, and not another generation."""
    world = Fixture(base)
    source = _skill_clone(world)
    stale = _plugin_copy(_plugin_folder(world, "demo"), source)
    (stale / "skills" / "demo" / "SKILL.md").write_text("---\nname: demo\n---\n\nThe old demo skill.\n")
    current = _plugin_copy(_plugin_folder(world, "demo~g2"), source)
    for install, label, expected in ((current, "the current generation demo~g2", False),
                                     (stale, "the old generation demo, which differs", True)):
        changes, warnings = _sync(world, True, [_synced("demo", install)])
        hits = _with_text(warnings, "differs from the repository")
        assert bool(hits) is expected, \
            f"sync_skills() with the installPath of {label} warns {warnings}, " \
            f"{'not' if expected else 'and'} a warning that holds 'differs from the repository'"
        assert not os.path.lexists(world.config / "skills" / "demo"), \
            f"sync_skills() with the installPath of {label} linked demo: {changes}"


def plugin_without_skill(base: Path) -> None:
    """sync_skills() links a skill when no entry <name>@synced has <installPath>/skills/<name>/SKILL.md."""
    world = Fixture(base)
    source = _skill_clone(world)
    empty = _plugin_copy(_plugin_folder(world, "demo~g2"), None)
    (empty / "skills" / "demo").mkdir(parents=True)
    (empty / "skills" / "demo" / "README.md").write_text("No SKILL.md here.\n")
    # Two entries that are not demo@synced, each with a SKILL.md at skills/demo.
    market = _plugin_copy(world.config / "plugins" / "cache" / "market" / "demo", source)
    other = _plugin_copy(_plugin_folder(world, "demox"), source)
    plugins = [{"id": "demo@market", "scope": "user", "enabled": True, "installPath": str(market)},
               _synced("demox", other), _synced("demo", empty)]
    link = world.config / "skills" / "demo"
    changes, warnings = _sync(world, True, plugins)
    assert link.is_symlink() and link.resolve() == source.resolve(), \
        f"sync_skills() did not link demo when demo@synced has no skills/demo/SKILL.md, and demo@market and " \
        f"demox@synced have one: {changes}, {warnings}"
    assert "installed demo" in changes, f"sync_skills() linked demo, and returns the changes {changes}"
    assert not _with_text(warnings, "differs"), f"sync_skills() with no copy of demo warns {warnings}"

    link.unlink()
    changes, warnings = _sync(world, False, [BUILT_IN, {"id": "demo@synced", "scope": "user", "enabled": True}])
    assert "installed demo" in changes, \
        f"sync_skills() with a demo@synced entry that has no installPath returns {changes}, {warnings}"


def plugin_list_fails(base: Path) -> None:
    """When `claude plugin list` fails, the hook links no skill, keeps each link, and warns once with each name."""
    world = Fixture(base)
    world.enter()
    world.make_repo()
    extra = world.repo / "skills" / "extra" / "SKILL.md"
    extra.parent.mkdir(parents=True)
    extra.write_text("---\nname: extra\n---\n\nextra\n")
    world.commit("two")
    world.clone_repo()
    links = {name: world.config / "skills" / name for name in ("demo", "extra")}
    _list_stub(world, script='echo "stub: list failed" >&2\nexit 1')

    def expect(label: str, check: bool, missing: tuple[str, ...]) -> None:
        changes, warnings, *_ = _within(5, setup_session.run, check, world.project)
        hits = _with_text(warnings, "were not installed")
        if not missing:
            assert not hits, f"run({check}) {label} with each skill linked warns {hits}"
            return
        assert len(hits) == 1 and all(name in hits[0] for name in missing), \
            f"run({check}) {label} warns {warnings}, not one warning with 'were not installed' that names {missing}"
        named = [name for name in links if name not in missing and name in hits[0]]
        assert not named, f"run({check}) {label} names the linked skills {named} in {hits[0]!r}"
        for name in missing:
            assert not os.path.lexists(links[name]), f"run({check}) {label} made {links[name]}: {changes}"
            assert f"installed {name}" not in changes, f"run({check}) {label} returns the changes {changes}"

    expect("with a stub claude that exits 1", False, ("demo", "extra"))
    for name in ("demo", "extra"):
        links[name].parent.mkdir(parents=True, exist_ok=True)
        links[name].symlink_to(world.clone / "skills" / name)
        expect(f"with a stub claude that exits 1 and the link of {name}", False,
               () if name == "extra" else ("extra",))
        assert _linked(world, name), f"run(False) with a stub claude that exits 1 removed the link of {name}"
    for link in links.values():
        link.unlink()

    pid_file = base / "claude.pid"
    setup_session.LIST_TIMEOUT_S = LIST_LIMIT_S
    for label, script in (("that prints nothing", "exit 0"),
                          ("that prints a JSON object", "echo " + shlex.quote(json.dumps(_synced("demo", base)))),
                          ("that prints text that is not JSON", "echo 'not json'"),
                          (f"that stalls, with LIST_TIMEOUT_S {LIST_LIMIT_S}",
                           f"echo $$ > {shlex.quote(str(pid_file))}\nexec sleep {SLOW_FETCH_S}")):
        _list_stub(world, script=script)
        try:
            expect(f"with a stub claude {label}", True, ("demo", "extra"))
        except AssertionError:
            _stop(pid_file)
            raise
    setup_session.CLAUDE = str(base / "no-such-claude")
    expect("with no claude command", True, ("demo", "extra"))


def plugin_old_folder(base: Path) -> None:
    """sync_skills() still finds a claude.ai copy in <config>/skills/synced/*/<name>. One equal copy of two is enough."""
    world = Fixture(base)
    source = _skill_clone(world)
    old = world.config / "skills" / "synced" / "b1" / "demo"
    shutil.copytree(source, old)
    changes, warnings = _sync(world, True, [])
    assert not os.path.lexists(world.config / "skills" / "demo"), \
        f"sync_skills() with an empty list and a copy in skills/synced linked demo: {changes}"
    assert not _with_text(changes, "installed demo") and not warnings, \
        f"sync_skills() with an empty list and an equal copy in skills/synced returns {changes}, {warnings}"

    (old / "SKILL.md").write_text("---\nname: demo\n---\n\nThe old demo skill.\n")
    changes, warnings = _sync(world, True, [])
    assert _with_text(warnings, "differs from the repository"), \
        f"sync_skills() with a copy in skills/synced that differs warns {warnings}"
    install = _plugin_copy(_plugin_folder(world, "demo~g2"), source)
    changes, warnings = _sync(world, True, [_synced("demo", install)])
    assert not warnings, f"sync_skills() with a plugin copy equal to the clone and an old copy that differs " \
        f"warns {warnings}"


def fetcherr_reworded(base: Path) -> None:
    """fetch_now() reads a failed fetch from the sixth value of _refresh_and_sync(), and not from the warning text."""
    world = Fixture(base)
    world.enter()
    world.make_repo()
    world.clone_repo()
    short = world.git("-C", world.clone, "rev-parse", "--short", "HEAD")
    real = setup_session._refresh_and_sync
    try:
        setup_session._refresh_and_sync = lambda *args, **kwargs: (
            [], ["the network is away"], [], False, None, OSError("stub: the network is away"))
        code, lines = _within(5, _exits, setup_session.fetch_now, world.project)
        assert code == 1, f"fetch_now() with an OSError as fetch_error and the warning 'the network is away' " \
            f"ends with {code!r}, not SystemExit(1): {lines}"
        assert not [line for line in lines if line.startswith("fetched: ")], \
            f"fetch_now() with an OSError as fetch_error prints a fetched line: {lines}"
        assert [line for line in _warnings(lines) if "the network is away" in line], \
            f"fetch_now() with the warning 'the network is away' does not print it: {lines}"

        setup_session._refresh_and_sync = lambda *args, **kwargs: (
            [], ["could not update the moon"], [], False, None, None)
        code, lines = _within(5, _exits, setup_session.fetch_now, world.project)
        assert code == "no SystemExit", f"fetch_now() with None as fetch_error and the warning " \
            f"'could not update the moon' ends with SystemExit({code!r}): {lines}"
        first_line = lines[0] if lines else ""
        assert first_line.startswith("fetched: ") and first_line.endswith(f" at {short}"), \
            f"fetch_now() with None as fetch_error prints the first line {first_line!r}, not 'fetched: ... at " \
            f"{short}': {lines}"
    finally:
        setup_session._refresh_and_sync = real


def fetcherr_value(base: Path) -> None:
    """The sixth value of _refresh_and_sync() is the OSError of a failed fetch, and None for a fetch that works or --check."""
    world = Fixture(base)
    world.enter()
    world.make_repo()
    world.clone_repo()
    second = world.commit("two")
    world.git("-C", world.clone, "remote", "set-url", "origin", base / "missing")
    result = _within(30, setup_session._refresh_and_sync, False, world.project)
    assert len(result) == 6, f"_refresh_and_sync(False) returns {len(result)} values, not 6"
    error, warnings = result[5], result[1]
    assert isinstance(error, OSError), \
        f"_refresh_and_sync(False) with an unreachable origin returns {error!r} as fetch_error, not an OSError"
    assert [w for w in _with_text(warnings, "could not update") if str(error) in w], \
        f"fetch_error {error!r} is not the error in the warning of the failed fetch: {warnings}"

    result = _within(30, setup_session._refresh_and_sync, True, world.project)
    assert len(result) == 6 and result[5] is None, \
        f"_refresh_and_sync(True) with an unreachable origin returns {result[5:]!r} as fetch_error, not None"

    world.git("-C", world.clone, "remote", "set-url", "origin", world.url)
    result = _within(30, setup_session._refresh_and_sync, False, world.project)
    assert len(result) == 6 and result[5] is None, \
        f"_refresh_and_sync(False) with the origin of the test repository returns {result[5:]!r} as " \
        f"fetch_error, not None: {result[1]}"
    assert world.head(world.clone) == second, "fixture: _refresh_and_sync(False) did not fetch commit 2"


# List entries that are not JSON objects: a number, a text, null, a list, and a boolean.
ODD_ENTRIES: tuple[Any, ...] = (5, "demo@synced", None, ["demo@synced"], True)


def pluginodd_entry(base: Path) -> None:
    """installed_ids() and synced_copies() skip an entry that is not an object, and still count the entries beside it."""
    world = Fixture(base)
    world.enter()
    world.make_repo()
    world.clone_repo()
    install = _plugin_copy(_plugin_folder(world, "demo~g2"), world.clone / "skills" / "demo")
    plugins = [*ODD_ENTRIES, BUILT_IN, {"id": "binc@synced", "scope": "user", "enabled": True},
               _synced("demo", install), *ODD_ENTRIES]
    ids = setup_session.installed_ids(plugins)
    assert ids == {"binc@synced"}, f"installed_ids() with entries that are not objects returns {ids!r}, " \
        "not {'binc@synced'}"
    changes, warnings = _sync(world, False, plugins)
    assert not _with_text(changes, "installed demo") and not warnings, \
        f"sync_skills() with entries that are not objects beside demo@synced returns {changes}, {warnings}"

    _list_stub(world, plugins)
    changes, warnings, *_ = _within(5, setup_session.run, True, world.project)
    assert not _with_text(changes, "installed demo"), \
        f"run(True) with a list that holds entries that are not objects returns {changes}, {warnings}"
    assert not _with_text(warnings, "could not list"), \
        f"run(True) with a list that holds entries that are not objects warns {warnings}"


def pluginodd_path_type(base: Path) -> None:
    """synced_copies() skips an installPath that is not a text, so sync_skills() links the skill as with no copy."""
    world = Fixture(base)
    source = _skill_clone(world)
    install = _plugin_copy(_plugin_folder(world, "demo~g2"), source)
    for path in (5, None, [str(install)], {"path": str(install)}, True):
        entry = dict(_synced("demo", install), installPath=path)
        changes, warnings = _sync(world, False, [BUILT_IN, entry])
        assert "installed demo" in changes and not warnings, \
            f"sync_skills() with the installPath {path!r} returns {changes}, {warnings}, not 'installed demo'"


def pluginodd_relative_path(base: Path) -> None:
    """synced_copies() skips an empty or relative installPath, also when that path exists in the working folder."""
    world = Fixture(base)
    source = _skill_clone(world)
    work = base / "work"
    # A copy at <work>/rel/demo~g2/skills/demo, and at <work>/skills/demo for the empty installPath.
    _plugin_copy(work / "rel" / "demo~g2", source)
    shutil.copytree(source, work / "skills" / "demo")
    here = os.getcwd()
    os.chdir(work)
    try:
        for path in ("", "rel/demo~g2", "./rel/demo~g2", "."):
            entry = dict(_synced("demo", work), installPath=path)
            changes, warnings = _sync(world, False, [entry])
            assert "installed demo" in changes and not warnings, \
                f"sync_skills() with the installPath {path!r} and a copy at that path under the working folder " \
                f"returns {changes}, {warnings}, not 'installed demo'"
    finally:
        os.chdir(here)


def pluginodd_id_type(base: Path) -> None:
    """installed_ids() skips an entry whose id is not a text, and sync_binc() still reads the binc@synced beside it."""
    world = Fixture(base)
    world.enter()
    (world.clone / "plugins" / "binc" / ".claude-plugin").mkdir(parents=True)
    (world.clone / "plugins" / "binc" / ".claude-plugin" / "plugin.json").write_text("{}\n")
    odd = [{"id": 5}, {"id": None}, {"id": ["binc@synced"]}, {"id": {"binc": "synced"}}, {"id": True},
           {"installPath": str(base)}]
    plugins = [*odd, {"id": "binc@synced", "scope": "user", "enabled": True}, *odd]
    ids = setup_session.installed_ids(plugins)
    assert ids == {"binc@synced"}, f"installed_ids() with ids that are not texts returns {ids!r}, not {{'binc@synced'}}"

    setup_session.save_choice(world.data, setup_session.BINC, "yes")
    link = world.config / "skills" / setup_session.BINC
    changes, warnings, question = setup_session.sync_binc(world.config, world.clone, world.data, True, plugins)
    assert not os.path.lexists(link) and not warnings and question is None, \
        f"sync_binc() with ids that are not texts beside binc@synced made {link} or returns {changes}, " \
        f"{warnings}, {question!r}"


def _skill_md(name: str = "name: demo", description: str = 'description: "The demo skill, for a test."',
              version: str = "version: 1", body: str = "Use the demo.", last: str = "The last line.") -> str:
    """Return a SKILL.md with a front matter as the repository writes it, and a body with a `---` line in it."""
    return (f"---\n{name}\n{description}\nargument-hint: '<topic>'\n{version}\n---\n\n# Demo\n\n{body}\n\n---\n\n"
            f"{last}\n")


def _skill_folder(folder: Path, files: dict[str, str | bytes]) -> Path:
    """Make a skill folder with references/note.md and the files, and return it."""
    for name, text in {"references/note.md": "A note.\n", **files}.items():
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(text, bytes):
            path.write_bytes(text)
        else:
            path.write_text(text, encoding="utf-8")
    return folder


def _compare(base: Path, files_a: dict[str, str | bytes], files_b: dict[str, str | bytes]) -> tuple[Any, Any]:
    """Make two skill folders, and return what same_skill() gives for (a, b) and for (b, a).

    An error that same_skill() raises comes back as a text that starts with 'raised'.
    """
    pair = base / f"pair{len(list(base.iterdir()))}"
    a, b = _skill_folder(pair / "a", files_a), _skill_folder(pair / "b", files_b)
    results = []
    for first, second in ((a, b), (b, a)):
        try:
            results.append(_within(2, setup_session.same_skill, first, second))
        except AssertionError:
            raise
        except Exception as error:  # noqa: BLE001  # the assert of the caller reports it
            results.append(f"raised {type(error).__name__}: {error}")
    return results[0], results[1]


def _expect_same(base: Path, label: str, files_a: dict[str, str | bytes], files_b: dict[str, str | bytes],
                 expected: bool) -> None:
    got = _compare(base, files_a, files_b)
    assert got == (expected, expected), \
        f"same_skill() returns {got[0]!r} for (a, b) and {got[1]!r} for (b, a), not {expected}, for {label}"


def format_quoted_name(base: Path) -> None:
    """same_skill() is true for two SKILL.md files that differ only in the quotes of front-matter values."""
    plain = _skill_md()
    for label, other in (('name: demo and name: "demo"', _skill_md(name='name: "demo"')),
                         ("name: demo and name: 'demo'", _skill_md(name="name: 'demo'")),
                         ("description: \"...\" and description: ... with no quotes",
                          _skill_md(description="description: The demo skill, for a test.")),
                         ('name: "demo", version: "1", and a description with no quotes',
                          _skill_md(name='name: "demo"', version='version: "1"',
                                    description="description: The demo skill, for a test."))):
        _expect_same(base, f"two SKILL.md files that differ only in {label}", {"SKILL.md": plain},
                     {"SKILL.md": other}, True)
    _expect_same(base, "two SKILL.md files that differ only in name: \"demo\" and name: 'demo'",
                 {"SKILL.md": _skill_md(name='name: "demo"')}, {"SKILL.md": _skill_md(name="name: 'demo'")}, True)


def format_bad_bytes(base: Path) -> None:
    """same_skill() reads a SKILL.md that is not UTF-8 or has a front matter with no end, and raises nothing."""
    plain = _skill_md(body="Use the @ demo.").encode("utf-8").replace(b"@", b"\xff")
    quoted = _skill_md(name='name: "demo"', body="Use the @ demo.").encode("utf-8").replace(b"@", b"\xff")
    _expect_same(base, "two SKILL.md files with the byte 0xff in the body, that differ only in name: demo and "
                 'name: "demo"', {"SKILL.md": plain}, {"SKILL.md": quoted}, True)
    _expect_same(base, "two equal SKILL.md files with the byte 0xff in the body", {"SKILL.md": plain},
                 {"SKILL.md": plain}, True)
    equal = _skill_md().encode("utf-8")
    _expect_same(base, "two SKILL.md files where one has the byte 0xff in a line after the front matter",
                 {"SKILL.md": equal}, {"SKILL.md": equal.replace(b"Use the demo.", b"Use the \xff demo.")}, False)
    _expect_same(base, "two SKILL.md files where one has the byte 0xff at the end", {"SKILL.md": equal},
                 {"SKILL.md": equal + b"\xff"}, False)
    for text in ("", "---", "---\n", '---\nname: "demo"\n', '---\nname: "demo"', "---\n---\n", "\n\n"):
        got = _compare(base, {"SKILL.md": text}, {"SKILL.md": text.replace('"demo"', "demo")})
        assert all(isinstance(value, bool) for value in got), \
            f"same_skill() returns {got!r} for a SKILL.md with the text {text!r}, not a bool"


def format_real_change(base: Path) -> None:
    """same_skill() is false when a value differs in more than its quotes, or an indent, the body, or another file differs."""
    plain = _skill_md()
    _expect_same(base, 'two SKILL.md files that differ only in name: demo and name: "demo"', {"SKILL.md": plain},
                 {"SKILL.md": _skill_md(name='name: "demo"')}, True)
    pairs = (
        ("different description values", plain, _skill_md(description='description: "The old demo skill."')),
        ("a description in quotes and a different description with no quotes", plain,
         _skill_md(description="description: The old demo skill.")),
        ("one different line in the middle of the body", plain, _skill_md(body="Use the demo with care.")),
        ("one different last line", plain, _skill_md(last="The new last line.")),
        ("version: 1 and the same line with an indent of 2", plain, _skill_md(version="  version: 1")),
        ('version: "1" and the same line with an indent of 2', _skill_md(version='version: "1"'),
         _skill_md(version='  version: "1"')),
        ('a body line name: demo and name: "demo" before a --- line', _skill_md(body="name: demo"),
         _skill_md(body='name: "demo"')),
        ("a body line name: demo and name: 'demo' before a --- line", _skill_md(body="name: demo"),
         _skill_md(body="name: 'demo'")),
        ('a last line name: demo and name: "demo"', _skill_md(last="name: demo"), _skill_md(last='name: "demo"')),
        ("name: demo and name: \"demo' with no pair of quotes", plain, _skill_md(name="name: \"demo'")),
        ('name: demo and name: "demo with one quote', plain, _skill_md(name='name: "demo')),
        ('name: demo and name: demo" with one quote', plain, _skill_md(name='name: demo"')),
        ('name: demo and name: ""demo"" with two pairs of quotes', plain, _skill_md(name='name: ""demo""')),
        ('a front-matter line   - Read and   - "Read", which is not a key: value line',
         _skill_md(version="tools:\n  - Read"), _skill_md(version='tools:\n  - "Read"')),
    )
    for label, text_a, text_b in pairs:
        _expect_same(base, f"two SKILL.md files with {label}", {"SKILL.md": text_a}, {"SKILL.md": text_b}, False)

    for label, files_a, files_b in (
            ('references/note.md that is name: demo in one and name: "demo" in the other',
             {"references/note.md": "name: demo\n"}, {"references/note.md": 'name: "demo"\n'}),
            ('references/SKILL.md that has name: demo in one and name: "demo" in the other',
             {"references/SKILL.md": "---\nname: demo\n---\n\nA note.\n"},
             {"references/SKILL.md": '---\nname: "demo"\n---\n\nA note.\n'}),
            ("references/extra.md in one folder only", {}, {"references/extra.md": "More.\n"})):
        _expect_same(base, f"two folders with equal SKILL.md files and a {label}", {"SKILL.md": plain, **files_a},
                     {"SKILL.md": plain, **files_b}, False)

    # A text whose first line is not --- has no front matter, also when a block between --- lines follows.
    for text in ('# Demo\n\n---\nname: "demo"\n---\n\nThe end.\n', '\n---\nname: "demo"\n---\n\nThe end.\n'):
        _expect_same(base, f"two SKILL.md files with no front matter: {text!r} and the same with name: demo",
                     {"SKILL.md": text}, {"SKILL.md": text.replace('"demo"', "demo")}, False)
        key = setup_session.skill_md_key(text)
        assert key == text, f"skill_md_key({text!r}) returns {key!r}, not the text with no change"


def format_no_warning(base: Path) -> None:
    """sync_skills() gives no warning for a plugin copy whose SKILL.md has name: "demo", and warns for a body change."""
    world = Fixture(base)
    source = _skill_clone(world)
    install = _plugin_copy(base / "synced" / "b1" / "demo", source)
    copy = install / "skills" / "demo" / "SKILL.md"
    copy.write_text('---\nname: "demo"\n---\n\nThe demo skill.\n')
    plugins = [BUILT_IN, _synced("demo", install)]
    for write in (False, True):
        changes, warnings = _within(5, _sync, world, write, plugins)
        assert not warnings, f"sync_skills() with write {write} and a plugin copy that has name: \"demo\" in place " \
            f"of name: demo warns {warnings}"
        assert not _with_text(changes, "installed demo"), \
            f"sync_skills() with write {write} and a plugin copy of demo returns the changes {changes}"
    assert not os.path.lexists(world.config / "skills" / "demo"), \
        f"sync_skills() with a plugin copy of demo made {world.config / 'skills' / 'demo'}"

    copy.write_text('---\nname: "demo"\n---\n\nThe new demo skill.\n')
    changes, warnings = _within(5, _sync, world, True, plugins)
    assert _with_text(warnings, "differs from the repository"), \
        f"sync_skills() with a plugin copy whose line after the front matter differs warns {warnings}, not a " \
        "warning that holds 'differs from the repository'"


CASES: tuple[Callable[[Path], None], ...] = (lock_excludes, lock_times_out, lock_two_starts,
                                             lockerr_run, lockerr_binc,
                                             start_fetches, start_syncs, start_offline, start_timeout,
                                             start_timeout_reset, start_timeout_clone,
                                             stale_due, stale_fresh_no_spawn, stale_background_fetch,
                                             stale_offline, stale_locked,
                                             force_fetches, force_offline, force_locked,
                                             forceerr_sync, forceerr_empty_hash,
                                             plugin_copy_found, plugin_link_removed, plugin_current_generation,
                                             plugin_without_skill, plugin_list_fails, plugin_old_folder,
                                             fetcherr_reworded, fetcherr_value,
                                             pluginodd_entry, pluginodd_path_type, pluginodd_relative_path,
                                             pluginodd_id_type,
                                             format_quoted_name, format_bad_bytes, format_real_change,
                                             format_no_warning)


def _run_case(case: Callable[[Path], None]) -> str | None:
    """Run one case in a temporary folder. Return None when it passes, and the reason when it fails."""
    saved_env = dict(os.environ)
    saved = {name: getattr(setup_session, name) for name in CONSTANTS}
    try:
        with tempfile.TemporaryDirectory() as temp:
            try:
                case(Path(temp).resolve())
            finally:
                for thread in _left:
                    thread.join(LEFT_JOIN_S)
                _left.clear()
    except (Exception, SystemExit) as error:  # noqa: BLE001  # report each failing case, then fail once
        return str(error) if isinstance(error, AssertionError) else f"{type(error).__name__}: {error}"
    finally:
        os.environ.clear()
        os.environ.update(saved_env)
        for name, value in saved.items():
            setattr(setup_session, name, value)
    return None


def selftest() -> None:
    """Run each case, also after a case fails. Print `ok <case>` for each pass."""
    failed = []
    for case in CASES:
        reason = _run_case(case)
        if reason is None:
            print(f"ok {case.__name__}", flush=True)
        else:
            failed.append(case.__name__)
            print(f"setup_session_test: FAIL {case.__name__}: {reason}", file=sys.stderr, flush=True)
    if failed:
        raise SystemExit(f"setup_session_test: selftest failed: {', '.join(failed)}")


if __name__ == "__main__":
    selftest()
    print("setup_session_test: selftest passed")
