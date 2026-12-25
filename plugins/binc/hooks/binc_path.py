#!/usr/bin/env python3
"""Put the binc command on the PATH of the session's Bash commands.

Runs as a SessionStart hook. Claude Code reads $CLAUDE_ENV_FILE before each
Bash command, in the main session and in subagents, so `binc` works there
without a bin/ folder, which claude.ai refuses in an uploaded plugin.

A plugin that claude.ai syncs loses the executable bit on its files. So the
hook does not put tools/ on the PATH. It writes a launcher, next to the env
file, that runs tools/binc through hooks/run_python.sh, and puts the
launcher's folder on the PATH.

The hook also reads the session_id of its input, and writes it as
BINC_SESSION. So a binc command finds the instance that its session uses,
as each hook of the session does with the session_id of its event.

Usage: binc_path.py (as a hook) | binc_path.py --selftest
"""

from __future__ import annotations

import argparse
import json
import os
import shlex
import sys
from pathlib import Path

HOOKS = Path(__file__).resolve().parent
TOOLS = HOOKS.parent / "tools"


def write_launcher(folder: Path, tools: Path) -> None:
    """Write folder/binc, which runs tools/binc through run_python.sh whatever the file mode of either."""
    folder.mkdir(parents=True, exist_ok=True)
    launcher = folder / "binc"
    run_python = shlex.quote(str(HOOKS / "run_python.sh"))
    launcher.write_text(f'#!/bin/sh\nexec sh {run_python} {shlex.quote(str(tools / "binc"))} "$@"\n')
    launcher.chmod(0o755)


def export_line(folder: Path) -> str:
    return f'export PATH={shlex.quote(str(folder))}:"$PATH"\n'


def add_to_env_file(env_file: Path, tools: Path, session: str | None = None) -> None:
    """Write the launcher, and append the PATH line once, so a resume or a compaction does not repeat it.

    With a session, also append its BINC_SESSION line when the last such line
    of the file is not the line of this session. So the last line gives the
    current session, and a second run adds nothing.
    """
    folder = env_file.parent / "binc-launcher"
    write_launcher(folder, tools)
    line = export_line(folder)
    if not env_file.is_file() or line not in env_file.read_text():
        with open(env_file, "a") as out:
            out.write(line)
    if not session:
        return
    session_line = f"export BINC_SESSION={shlex.quote(session)}"
    last = [old for old in env_file.read_text().splitlines() if old.startswith("export BINC_SESSION=")][-1:]
    if last != [session_line]:
        with open(env_file, "a") as out:
            out.write(session_line + "\n")


def hook_session() -> str | None:
    """Return the session_id of the hook input on stdin, or None for a terminal or input that is not JSON."""
    if sys.stdin is None or sys.stdin.isatty():
        return None
    try:
        event = json.loads(sys.stdin.read())
    except ValueError:
        return None
    session = event.get("session_id") if isinstance(event, dict) else None
    return session if isinstance(session, str) and session else None


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--selftest", action="store_true", help="Run the self-test and exit.")
    if parser.parse_args().selftest:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import binc_path_test
        binc_path_test.selftest()
        return
    env_file = os.environ.get("CLAUDE_ENV_FILE")
    if env_file:
        add_to_env_file(Path(env_file), TOOLS, hook_session())


if __name__ == "__main__":
    main()
