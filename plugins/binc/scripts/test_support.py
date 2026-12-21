#!/usr/bin/env python3
"""Helpers that the binc self-tests share: the git runs of a case, its environment, and the refusal check."""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

# Seconds for one run of a tool. A wrong build can loop forever.
CASE_TIMEOUT = 60


def case_env(**extra: str) -> dict[str, str]:
    """Return an environment with no GIT_ variable, no BINC_SESSION, and no global git config, plus extra."""
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_") and key != "BINC_SESSION"}
    env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", **extra)
    return env


def case_tool_env(folder: Path) -> dict[str, str]:
    """Return the environment of a tool run: case_env with the BINC_HOME of the case, and no repository above it."""
    return case_env(GIT_CEILING_DIRECTORIES=str(folder.parent), BINC_HOME=str(folder / "binc-home"))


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
