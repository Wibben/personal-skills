#!/usr/bin/env python3
"""Self-test of binc_path.py, which `python3 plugins/binc/hooks/binc_path.py --selftest` runs."""

from __future__ import annotations

import json
import os
import shlex
import sys
import subprocess
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from binc_path import add_to_env_file  # noqa: E402

SCRIPT = Path(__file__).resolve().with_name("binc_path.py")


def session_cases(base: Path, tools: Path) -> list[str]:
    """Step 10b: the env file gives each Bash command the session ID. Return the names of the failed cases."""
    failed: list[str] = []

    def session_of(env_file: Path) -> str:
        """Source the env file in a shell with no BINC_SESSION, and return what $BINC_SESSION gives."""
        env = {key: value for key, value in os.environ.items() if key != "BINC_SESSION"}
        result = subprocess.run(["sh", "-c", f'. {shlex.quote(str(env_file))} && printf %s "$BINC_SESSION"'],
                                capture_output=True, text=True, env=env, timeout=60)
        assert result.returncode == 0, f"sourcing {env_file} fails: {result.stderr.strip()}"
        return result.stdout

    def session_lines(env_file: Path) -> list[str]:
        return [line for line in env_file.read_text().splitlines() if line.startswith("export BINC_SESSION=")]

    def repeat_case() -> None:
        env_file = base / "repeat" / "env.sh"
        env_file.parent.mkdir()
        add_to_env_file(env_file, tools, "s1")
        add_to_env_file(env_file, tools, "s1")
        assert len(session_lines(env_file)) == 1, f"two calls with s1 leave {session_lines(env_file)}"
        assert env_file.read_text().count("export PATH") == 1, "a call with a session repeated the PATH line"
        assert session_of(env_file) == "s1", f"the env file gives {session_of(env_file)!r}, not s1"

    def change_case() -> None:
        # A resume or a second session in one env file: the last line gives the current session.
        env_file = base / "change" / "env.sh"
        env_file.parent.mkdir()
        add_to_env_file(env_file, tools, "s1")
        add_to_env_file(env_file, tools, "s2")
        assert session_of(env_file) == "s2", f"after a call with s2, the env file gives {session_of(env_file)!r}"
        add_to_env_file(env_file, tools, "s1")
        assert session_of(env_file) == "s1", f"after a next call with s1, the env file gives {session_of(env_file)!r}"
        assert len(session_lines(env_file)) == 3, \
            f"the calls s1, s2, s1 do not add one line each at the end: {session_lines(env_file)}"
        assert env_file.read_text().splitlines()[-1] == session_lines(env_file)[-1], \
            "the last session line is not the last line of the file"

    def quote_case() -> None:
        env_file = base / "quote" / "env.sh"
        env_file.parent.mkdir()
        odd = "a b'c$(echo x);d"
        add_to_env_file(env_file, tools, odd)
        assert session_of(env_file) == odd, f"the env file gives {session_of(env_file)!r}, not the quoted ID {odd!r}"
        assert len(session_lines(env_file)) == 1, f"one call adds {session_lines(env_file)}"

    def no_session_case() -> None:
        env_file = base / "none" / "env.sh"
        env_file.parent.mkdir()
        add_to_env_file(env_file, tools, None)
        add_to_env_file(env_file, tools)
        assert not session_lines(env_file), f"a call with no session wrote {session_lines(env_file)}"
        assert env_file.read_text().count("export PATH") == 1, "the PATH line is not there once"

    def hook_case() -> None:
        # main() reads the hook input from stdin. Input that is not JSON gives only the PATH line.
        def hook(env_file: Path, stdin: str) -> subprocess.CompletedProcess:
            env_file.parent.mkdir(exist_ok=True)
            env = {key: value for key, value in os.environ.items() if key != "BINC_SESSION"}
            env["CLAUDE_ENV_FILE"] = str(env_file)
            return subprocess.run([sys.executable, "-I", str(SCRIPT)], input=stdin, env=env,
                                  capture_output=True, text=True, timeout=60)

        event = {"session_id": "hook-s9", "hook_event_name": "SessionStart", "source": "startup",
                 "cwd": str(base), "transcript_path": str(base / "t.jsonl")}
        started = base / "hook" / "env.sh"
        out = hook(started, json.dumps(event))
        assert out.returncode == 0, f"the hook exits {out.returncode}: {out.stderr.strip()}"
        assert session_of(started) == "hook-s9", f"after a SessionStart event, the env file gives {session_of(started)!r}"
        assert started.read_text().count("export PATH") == 1, "the hook did not write the PATH line once"
        for label, stdin in (("not JSON", "not json\n"), ("empty", "")):
            plain = base / f"hook-{label.replace(' ', '-')}" / "env.sh"
            out = hook(plain, stdin)
            assert out.returncode == 0, f"the hook with {label} input exits {out.returncode}: {out.stderr.strip()}"
            assert plain.is_file() and plain.read_text().count("export PATH") == 1 and not session_lines(plain), \
                f"the hook with {label} input does not write only the PATH line"

    for case in (repeat_case, change_case, quote_case, no_session_case, hook_case):
        try:
            case()
        except Exception as error:  # noqa: BLE001  # report each failing case, then fail once
            failed.append(case.__name__)
            detail = str(error) if isinstance(error, AssertionError) else f"{type(error).__name__}: {error}"
            print(f"binc_path: FAIL {case.__name__}: {detail}", file=sys.stderr)
    return failed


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
        failed = session_cases(Path(temp).resolve(), tools)
    if failed:
        raise SystemExit(f"binc_path: selftest failed: {', '.join(failed)}")
    print("binc_path: selftest passed")


if __name__ == "__main__":
    selftest()
