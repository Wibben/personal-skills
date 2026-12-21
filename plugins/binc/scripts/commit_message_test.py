#!/usr/bin/env python3
"""Self-test of commit_message.py, which `binc message --selftest` runs."""

from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
import tempfile
import types
from pathlib import Path

# The limit cases call message_faults in this process. The command cases run commit_message.py and the binc tool
# as commands in a temporary folder outside git, with no BINC_SESSION. No case reads or changes the project.

CASE_SCRIPT = Path(__file__).resolve().with_name("commit_message.py")
CASE_TOOL = Path(__file__).resolve().parents[1] / "tools" / "binc"
# Seconds for one run of a command. A wrong build can wait forever on stdin.
CASE_TIMEOUT = 60
CASE_WITHIN = "commit_message: within the limits"


def case_line(prefix: str, width: int) -> str:
    """Return prefix padded with x to exactly width characters."""
    assert len(prefix) <= width, f"the prefix {prefix!r} is longer than {width}"
    return prefix + "x" * (width - len(prefix))


def case_text(*lines: str) -> str:
    """Return the lines as one message text that ends with a newline."""
    return "\n".join(lines) + "\n"


def case_module() -> types.ModuleType:
    """Load commit_message.py as a new module, and write no bytecode next to it."""
    assert CASE_SCRIPT.is_file(), f"{CASE_SCRIPT} does not exist, so message_faults and `check` are missing"
    spec = importlib.util.spec_from_file_location("commit_message_case", CASE_SCRIPT)
    assert spec is not None and spec.loader is not None, f"cannot load {CASE_SCRIPT}"
    module = importlib.util.module_from_spec(spec)
    bytecode, sys.dont_write_bytecode = sys.dont_write_bytecode, True
    try:
        spec.loader.exec_module(module)
    finally:
        sys.dont_write_bytecode = bytecode
    assert callable(getattr(module, "message_faults", None)), f"{CASE_SCRIPT} has no function message_faults"
    return module


def case_faults(text: str, expected: list[str]) -> None:
    """Assert that message_faults(text) returns a list with the expected fault texts, in any order."""
    faults = case_module().message_faults(text)
    assert isinstance(faults, list), f"message_faults returned {faults!r}, expected a list"
    assert sorted(faults) == sorted(expected), \
        f"message_faults returned {faults!r}, expected {expected!r}, for the message:\n{text}"


def case_env() -> dict[str, str]:
    """Return the environment with no BINC_SESSION and no GIT_ variable."""
    return {key: value for key, value in os.environ.items() if not key.startswith("GIT_") and key != "BINC_SESSION"}


def case_run(folder: Path, command: list[str], stdin: str = "") -> subprocess.CompletedProcess:
    """Run command in folder with stdin, and return the result."""
    return subprocess.run(command, cwd=folder, input=stdin, capture_output=True, text=True, timeout=CASE_TIMEOUT,
                          env=case_env())


def case_show(result: subprocess.CompletedProcess) -> str:
    return f"exit {result.returncode}, stdout {result.stdout!r}, stderr {result.stderr!r}"


def case_outcome(result: subprocess.CompletedProcess, code: int, stdout: list[str], what: str) -> None:
    """Assert the exit code, the stdout lines in any order, and no traceback."""
    assert "Traceback" not in result.stderr, f"{what}: the command crashed: {case_show(result)}"
    assert result.returncode == code, f"{what}: expected exit {code}, got {case_show(result)}"
    assert sorted(result.stdout.splitlines()) == sorted(stdout), \
        f"{what}: expected the stdout lines {stdout!r}, got {case_show(result)}"


# A message within each limit: 2 bullets, each with one continuation line.
CASE_GOOD = case_text("Add the message check to the build loop", "",
                      "- Add `binc message check`, which prints one line for each",
                      "  limit that a message breaks.",
                      "- Run it in steps 4 and 7 of the build loop, before the",
                      "  cold read.")
# A message with a summary of 73 characters and 5 bullets of one line each.
CASE_SUMMARY_BULLETS = case_text(case_line("Add ", 73), "", *(f"- Bullet {n}." for n in range(1, 6)))
# A message with line 3 of 84 columns and bullet 2 of 4 lines.
CASE_LINE_BULLET = case_text("Add the check", "", case_line("- First ", 84), "- Second", "  two", "  three",
                             "  four")


def within_limits_test(folder: Path) -> None:
    case_faults("Add the message check\n", [])
    case_faults(CASE_GOOD, [])
    # The form of `git log -1 --format=%B`: an empty line at the end.
    case_faults(CASE_GOOD + "\n", [])
    case_faults(case_text("Fix the summary of a dry run", "", "The dry run printed the old summary of each group.",
                          "", "- Print the new summary.", "- Keep the last line."), [])


def summary_test(folder: Path) -> None:
    case_faults(case_text(case_line("Add ", 75), "", "- One bullet."), ["summary: 75 characters, limit 72"])
    # The 80-column limit is for each other line, so a summary of 81 characters breaks the summary limit only.
    case_faults(case_text(case_line("Add ", 81), "", "- One bullet."), ["summary: 81 characters, limit 72"])


def line_test(folder: Path) -> None:
    # Line 4 is in a bullet, and line 6 is in a paragraph after the bullets.
    case_faults(case_text("Add the check", "", "- First bullet.", case_line("- Second ", 84), "",
                          case_line("Paragraph ", 81)),
                ["line 4: 84 columns, limit 80", "line 6: 81 columns, limit 80"])


def bullets_test(folder: Path) -> None:
    case_faults(case_text("Add the check", "", *(f"- Bullet {n}." for n in range(1, 6))), ["bullets: 5, limit 4"])
    # An empty line between two runs of bullets: the limit is for the whole message.
    case_faults(case_text("Add the check", "", "- One.", "- Two.", "- Three.", "", "- Four.", "- Five."),
                ["bullets: 5, limit 4"])


def bullet_lines_test(folder: Path) -> None:
    # Bullet 2 has 4 lines. Its last line has no indent, and it is still a line of the bullet.
    case_faults(case_text("Add the check", "", "- One.", "- Two", "  two b", "  two c", "two d", "- Three.", "",
                          "A paragraph of", "two lines."),
                ["bullet 2: 4 lines, limit 3"])


def at_limits_test(folder: Path) -> None:
    # Summary 72, line 3 and line 5 at 80 columns, 4 bullets, and bullets 2 and 4 at 3 lines. Bullet 4 ends at
    # the empty line, so the paragraph after it is not a line of the bullet.
    case_faults(case_text(case_line("Add ", 72), "", case_line("- One ", 80), "- Two", case_line("  two b ", 80),
                          "  two c", "- Three.", "- Four", "  four b", "  four c", "", case_line("Paragraph ", 80)),
                [])


def empty_test(folder: Path) -> None:
    # An empty message is one fault, so `git log -1 --format=%B | binc message check -` fails when git fails.
    case_faults("", ["the message is empty"])
    case_faults(" \n\n", ["the message is empty"])
    assert CASE_SCRIPT.is_file(), f"{CASE_SCRIPT} does not exist, so the command `check` is missing"
    case_outcome(case_run(folder, [sys.executable, str(CASE_SCRIPT), "check", "-"], ""), 1,
                 ["long: the message is empty"], "check - with empty stdin")


def stdin_test(folder: Path) -> None:
    assert CASE_SCRIPT.is_file(), f"{CASE_SCRIPT} does not exist, so the command `check` is missing"
    command = [sys.executable, str(CASE_SCRIPT), "check"]
    case_outcome(case_run(folder, [*command, "-"], CASE_GOOD), 0, [CASE_WITHIN], "check - with a good message")
    case_outcome(case_run(folder, [*command, "-"], CASE_LINE_BULLET), 1,
                 ["long: line 3: 84 columns, limit 80", "long: bullet 2: 4 lines, limit 3"],
                 "check - with a message of 2 faults")
    missing, directory = folder / "missing.txt", folder / "a-folder"
    directory.mkdir()
    binary = folder / "binary.bin"
    binary.write_bytes(b"\xff\xfe")
    for path in (missing, directory, binary):
        result = case_run(folder, [*command, str(path)])
        what = f"check {path.name}, which cannot be read"
        case_outcome(result, 1, [], what)
        assert f"commit_message: cannot read {path}" in result.stderr, \
            f"{what}: expected 'commit_message: cannot read {path}' on stderr, got {case_show(result)}"


def binc_tool_test(folder: Path) -> None:
    good, long = folder / "good.txt", folder / "long.txt"
    good.write_text(CASE_GOOD)
    long.write_text(CASE_SUMMARY_BULLETS)
    command = [sys.executable, str(CASE_TOOL), "message", "check"]
    case_outcome(case_run(folder, [*command, str(good)]), 0, [CASE_WITHIN], "binc message check good.txt")
    case_outcome(case_run(folder, [*command, str(long)]), 1,
                 ["long: summary: 73 characters, limit 72", "long: bullets: 5, limit 4"],
                 "binc message check long.txt")


def selftest() -> None:
    failed: list[str] = []
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp).resolve()
        for case in (within_limits_test, summary_test, line_test, bullets_test, bullet_lines_test, at_limits_test,
                     empty_test, stdin_test, binc_tool_test):
            folder = root / case.__name__
            folder.mkdir()
            try:
                case(folder)
            except (Exception, SystemExit) as error:  # noqa: BLE001  # report each failing case, then fail once
                failed.append(case.__name__)
                detail = str(error) if isinstance(error, AssertionError) else f"{type(error).__name__}: {error}"
                print(f"commit_message: FAIL {case.__name__}: {detail}", file=sys.stderr)
    if failed:
        sys.exit(f"commit_message: selftest failed: {', '.join(failed)}")
    print("commit_message: selftest passed")


if __name__ == "__main__":
    selftest()
