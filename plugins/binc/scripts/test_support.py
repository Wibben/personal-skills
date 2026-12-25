#!/usr/bin/env python3
"""Helpers that the binc self-tests share: the case runner, the test repository, the git runs of a case, its
environment, the module loader, and the checks of the output, a refusal, and a denial."""

from __future__ import annotations

import contextlib
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import types
from collections.abc import Callable, Iterable, Iterator
from pathlib import Path

# Seconds for one run of a tool. A wrong build can loop forever.
CASE_TIMEOUT = 60
# The git identity of each test repository.
CASE_NAME = "Case Tester"
CASE_EMAIL = "case@example.com"


def run_cases(prefix: str, cases: Iterable[Callable[..., object]], *args: object, folders: bool = False,
              group: str = "") -> list[str]:
    """Call each case, print each failure to stderr, and return the names of the failed cases.

    A failure is an exception or a SystemExit, so one failed case does not stop the run. Each failure prints
    '<prefix>: FAIL <name>: <detail>'. <detail> is the text of an AssertionError, and '<type>: <text>' for each
    other error. With group, <name> is '<group>.<case name>'. A case that runs nested cases returns the list of
    their failed names, and run_cases adds them to its own.

    Args:
        args: The arguments of each case call.
        folders: Make one temporary folder, and call each case with one argument instead of args: a new subfolder
            with the name of the case.
    """
    failed: list[str] = []
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp).resolve()
        for case in cases:
            name = f"{group}.{case.__name__}" if group else case.__name__
            try:
                if folders:
                    folder = root / case.__name__
                    folder.mkdir()
                    nested = case(folder)
                else:
                    nested = case(*args)
            except (Exception, SystemExit) as error:  # noqa: BLE001  # report each failing case, then fail once
                failed.append(name)
                detail = str(error) if isinstance(error, AssertionError) else f"{type(error).__name__}: {error}"
                print(f"{prefix}: FAIL {name}: {detail}", file=sys.stderr)
            else:
                if isinstance(nested, list):
                    failed += nested
    return failed


def end_selftest(prefix: str, failed: list[str]) -> None:
    """Exit with '<prefix>: selftest failed: <names>' when a case failed, else print '<prefix>: selftest passed'."""
    if failed:
        sys.exit(f"{prefix}: selftest failed: {', '.join(failed)}")
    print(f"{prefix}: selftest passed")


def case_env(**extra: str) -> dict[str, str]:
    """Return an environment with no GIT_ variable, no BINC_SESSION, and no global git config, plus extra."""
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_") and key != "BINC_SESSION"}
    env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", **extra)
    return env


def case_tool_env(folder: Path) -> dict[str, str]:
    """Return the environment of a tool run: case_env with the BINC_HOME of the case, and no repository above it."""
    return case_env(GIT_CEILING_DIRECTORIES=str(folder.parent), BINC_HOME=str(folder / "binc-home"))


def case_binc(cwd: Path, *args: str, env: dict[str, str] | None = None, stdin: str | None = None,
              timeout: float = CASE_TIMEOUT, plugin: Path | None = None) -> subprocess.CompletedProcess:
    """Run `python3 -I <plugin>/tools/binc <args>` in cwd, and return the result.

    Args:
        env: The environment of the run. Default: the environment of this process.
        stdin: The text on the stdin of the run.
        timeout: The seconds after which the run fails the case with an AssertionError that names the command.
        plugin: The root of the plugin. Default: the plugin of this file.
    """
    tool = (plugin or Path(__file__).resolve().parents[1]) / "tools" / "binc"
    try:
        return subprocess.run([sys.executable, "-I", str(tool), *args], cwd=cwd, env=env, input=stdin,
                              capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise AssertionError(f"binc {' '.join(args)}: no end after {timeout} s") from None


def case_git(tree: Path, *args: str, **extra: str) -> str:
    """Run git in tree, with extra as environment variables, and return its stripped stdout."""
    return subprocess.run(["git", "-C", str(tree), *args], env=case_env(**extra), capture_output=True, text=True,
                          check=True).stdout.strip()


def case_probe(tree: Path, *args: str) -> str:
    """Run git in tree, and return its stripped stdout, or an empty text when git fails."""
    result = subprocess.run(["git", "-C", str(tree), *args], env=case_env(), capture_output=True, text=True)
    return result.stdout.strip() if result.returncode == 0 else ""


def case_commit(tree: Path, subject: str, files: dict[str, str | bytes | None], body: str = "",
                **extra: str) -> str:
    """Write each file with its text or bytes, delete each file with None, commit all, and return the full hash.

    extra goes to the environment of git commit, for example an author or a date.
    """
    for name, content in files.items():
        path = tree / name
        if content is None:
            path.unlink()
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            path.write_bytes(content)
        else:
            path.write_text(content)
    case_git(tree, "add", "-A")
    case_git(tree, "commit", "-q", "--allow-empty", "-m", subject, *(["-m", body] if body else []), **extra)
    return case_git(tree, "rev-parse", "HEAD")


def case_identity(repo: Path) -> None:
    """Set user.name and user.email of repo to CASE_NAME and CASE_EMAIL."""
    case_git(repo, "config", "user.name", CASE_NAME)
    case_git(repo, "config", "user.email", CASE_EMAIL)


def case_init(repo: Path, branch: str = "main") -> Path:
    """Make repo a repository with HEAD on branch and the identity of the self-test. The folder can exist."""
    repo.mkdir(parents=True, exist_ok=True)
    case_git(repo, "init", "-q")
    case_git(repo, "symbolic-ref", "HEAD", f"refs/heads/{branch}")
    case_identity(repo)
    return repo


def case_repo(folder: Path, files: dict[str, str | bytes] | None = None) -> Path:
    """Make the main tree <folder>/main with HEAD on main, and the commit Base with README.md and files."""
    repo = case_init(folder / "main")
    case_commit(repo, "Base", {"README.md": "start\n", **(files or {})})
    return repo


def case_load(path: Path, name: str) -> types.ModuleType:
    """Load the script path as a new module with the name name, and write no bytecode file."""
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None, f"cannot load {path}"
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
    """Give this process the environment case_tool_env(folder), and restore the old environment at the end."""
    old, new = dict(os.environ), case_tool_env(folder)
    os.environ.clear()
    os.environ.update(new)
    try:
        yield
    finally:
        os.environ.clear()
        os.environ.update(old)


def case_show(result: subprocess.CompletedProcess) -> str:
    return f"exit {result.returncode}, stdout {result.stdout!r}, stderr {result.stderr!r}"


def case_refusal(result: subprocess.CompletedProcess, prefix: str, pattern: str, what: str,
                 success: re.Pattern | None = None) -> list[str]:
    """Assert that the run exits 1 with no traceback, and that pattern finds a refusal line.

    A refusal line is a line of stdout or stderr that starts with '<prefix>: ' and that success does not match in
    full. pattern names the reason of the refusal, so a refusal for another reason fails the check.

    Returns:
        Each refusal line, the lines of stdout first.

    Raises:
        ValueError: pattern is empty, so it names no reason.
    """
    if not pattern:
        raise ValueError(f"{what}: case_refusal needs a pattern that names the reason of the refusal")
    refusals = [line for line in result.stdout.splitlines() + result.stderr.splitlines()
                if line.startswith(f"{prefix}: ") and not (success and success.fullmatch(line))]
    assert result.returncode == 1 and any(re.search(pattern, line) for line in refusals) \
        and "Traceback" not in result.stderr, \
        f"{what}: the run does not exit 1 with no traceback and a refusal line '{prefix}: ...' that {pattern!r} " \
        f"finds: {case_show(result)}"
    return refusals


def case_lines(result: subprocess.CompletedProcess, prefix: str, patterns: list[str]) -> None:
    """Assert that the '<prefix>: ' lines of stdout hold a line for each pattern, in the order of the patterns."""
    lines = [line for line in result.stdout.splitlines() if line.startswith(f"{prefix}: ")]
    found = 0
    for line in lines:
        if found < len(patterns) and re.fullmatch(patterns[found], line):
            found += 1
    assert found == len(patterns), f"stdout has no line that matches {patterns[found]!r} after the lines of " \
                                   f"{patterns[:found]}: {case_show(result)}"


def case_denied(result: dict | None) -> bool:
    """Return True when result, the output of a PreToolUse hook, denies the call."""
    return bool(result) and result["hookSpecificOutput"]["permissionDecision"] == "deny"


def case_last_record(ledger: Path) -> dict:
    """Return the last line of the ledger file as a record, or an empty record when the file does not exist."""
    return json.loads(ledger.read_text().splitlines()[-1]) if ledger.is_file() else {}


def seeded(seed: int) -> tuple[int, int, int, int]:
    """Return the four token counts of a message with seed: seed, 3 seed, 5 seed, and 7 seed.

    Each message of a case gets another power of 2, so a sum shows which messages it holds.
    """
    return seed, 3 * seed, 5 * seed, 7 * seed
