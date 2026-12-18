#!/usr/bin/env python3
"""Put the binc command on the PATH of the session's Bash commands.

Runs as a SessionStart hook. Claude Code reads $CLAUDE_ENV_FILE before each
Bash command, in the main session and in subagents, so `binc` works there
without a bin/ folder, which claude.ai refuses in an uploaded plugin.

A plugin that claude.ai syncs loses the executable bit on its files. So the
hook does not put tools/ on the PATH. It writes a launcher, next to the env
file, that runs tools/binc with python3, and puts the launcher's folder on
the PATH.

Usage: binc_path.py (as a hook) | binc_path.py --selftest
"""

from __future__ import annotations

import argparse
import os
import shlex
import subprocess
import tempfile
from pathlib import Path

TOOLS = Path(__file__).resolve().parent.parent / "tools"


def write_launcher(folder: Path, tools: Path) -> None:
    """Write folder/binc, which runs tools/binc with python3 whatever its file mode."""
    folder.mkdir(parents=True, exist_ok=True)
    launcher = folder / "binc"
    launcher.write_text(f'#!/bin/sh\nexec python3 -I {shlex.quote(str(tools / "binc"))} "$@"\n')
    launcher.chmod(0o755)


def export_line(folder: Path) -> str:
    return f'export PATH={shlex.quote(str(folder))}:"$PATH"\n'


def add_to_env_file(env_file: Path, tools: Path) -> None:
    """Write the launcher, and append the PATH line once, so a resume or a compaction does not repeat it."""
    folder = env_file.parent / "binc-launcher"
    write_launcher(folder, tools)
    line = export_line(folder)
    if not env_file.is_file() or line not in env_file.read_text():
        with open(env_file, "a") as out:
            out.write(line)


def selftest() -> None:
    with tempfile.TemporaryDirectory() as temp:
        env_file, tools = Path(temp) / "env.sh", Path(temp) / "plugin dir" / "tools"
        tools.mkdir(parents=True)
        (tools / "binc").write_text("import sys\nprint('binc-ok', *sys.argv[1:])\n")
        (tools / "binc").chmod(0o644)  # as claude.ai syncs it: not executable
        add_to_env_file(env_file, tools)
        add_to_env_file(env_file, tools)
        assert env_file.read_text().count("export PATH") == 1, "a second run repeated the line"
        result = subprocess.run(["sh", "-c", f". {shlex.quote(str(env_file))} && binc a 'b c'"],
                                capture_output=True, text=True)
        assert result.stdout.strip() == "binc-ok a b c", result
    print("binc_path: selftest passed")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--selftest", action="store_true", help="Run the self-test and exit.")
    if parser.parse_args().selftest:
        selftest()
        return
    env_file = os.environ.get("CLAUDE_ENV_FILE")
    if env_file:
        add_to_env_file(Path(env_file), TOOLS)


if __name__ == "__main__":
    main()
