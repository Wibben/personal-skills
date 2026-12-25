#!/usr/bin/env python3
"""Check that the hooks of a plugin run when the first python3 on the PATH is old or does not start.

Each command of <plugin>/hooks/hooks.json runs with each stub python3 first on
the PATH: a Python 3.8, a shim that exits 127, and a link to a missing file. It
must exit 0. hooks/run_python.sh must run a script with -I, pass its stdin, its
arguments, and its exit code, and match the copy of the sibling plugin. With
RUN_PYTHON_DIRS empty, it must print one line and exit 1 when no Python passes.
For a plugin with a tools/binc file, the test also checks the binc command.

Usage: python3 -I plugins/binc/hooks/run_python_test.py --plugin <plugin root>
"""

from __future__ import annotations

import argparse
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

SESSION = "s-run-python-test"
PROBE_ARGS = ["two words", "", "-c", "$HOME *", "--flag=1"]
PROBE_STDIN = "line 1\nline 2 \u00e9\n"
PROBE_EXIT = 7
PROBE = f"""\
import json
import sys

print(json.dumps({{"argv": sys.argv[1:], "stdin": sys.stdin.buffer.read().decode("utf-8"),
                  "isolated": sys.flags.isolated, "executable": sys.executable}}))
sys.exit({PROBE_EXIT})
"""
# The stub of Python 3.8 runs on the real interpreter. A -c check sees version 3.8, and each script fails.
OLD_PYTHON = """\
import collections
import sys

old = collections.namedtuple("version_info", "major minor micro releaselevel serial")(3, 8, 20, "final", 0)
args = sys.argv[1:]
while args:
    arg = args.pop(0)
    if arg in ("-V", "--version"):
        print("Python 3.8.20")
        sys.exit(0)
    if arg in ("-X", "-W"):
        args = args[1:]
    elif arg.startswith("-") and not arg.startswith("--") and arg.endswith("c") and args:
        code = args.pop(0)
        sys.argv = ["-c", *args]
        sys.version_info, sys.hexversion = old, 0x030814F0
        sys.version = "3.8.20 (default, Oct  1 2024, 00:00:00) \\n[Clang 16.0.0 ]"
        exec(compile(code, "<string>", "exec"), {"__name__": "__main__"})
        sys.exit(0)
    elif arg == "-" or not arg.startswith("-"):
        break
print("AttributeError: 'PosixPath' object has no attribute 'is_relative_to' (a stub of Python 3.8)", file=sys.stderr)
sys.exit(1)
"""
SHIM = '#!/bin/sh\necho "pyenv: python3: command not found" >&2\nexit 127\n'
# A shim that reads all of its stdin and fails. A version check that gives it the real stdin loses the hook input.
STDIN_SHIM = "#!/bin/sh\ncat >/dev/null\nexit 1\n"
STUBS = {
    "old": "the first python3 is Python 3.8, which each script fails on",
    "exit127": "the first python3 is a shim that exits 127",
    "dangling": "the first python3 is a link to a missing file, and no other python3 is on the PATH",
}
# The launcher checks no fixed install folder in these cases. In the dangling case, only a versioned name can pass.
NO_FIXED_DIRS = ("dangling", "none")
SIBLINGS = {"binc": "setup-session", "setup-session": "binc"}


class RunPythonTest:
    """Run the hook commands of one plugin with each stub python3, and collect one result for each step."""

    def __init__(self, plugin: Path, base: Path) -> None:
        self.plugin = plugin
        self.base = base
        self.path = os.environ.get("PATH", os.defpath)
        self.shell = shutil.which("sh", path=self.path) or "/bin/sh"
        self.results: list[tuple[bool, str, str, str]] = []
        self.hook_runs = 0

    def commands(self) -> list[tuple[str, str, str, float]]:
        """Return (event, matcher, command, timeout in seconds) for each command hook of hooks.json."""
        config = json.loads((self.plugin / "hooks" / "hooks.json").read_text())
        return [(event, group.get("matcher") or "", hook["command"], float(hook.get("timeout", 60)))
                for event, groups in config["hooks"].items() for group in groups
                for hook in group["hooks"] if hook.get("type") == "command"]

    def stub_path(self, case: str) -> tuple[str, str]:
        """Make the stub python3 of a case in <case>/venv/bin. Return the PATH and the venv folder."""
        venv = self.base / case / "venv"
        folder = venv / "bin"
        folder.mkdir(parents=True)
        stub = folder / "python3"
        if case == "old":
            script = self.base / case / "old_python.py"
            script.write_text(OLD_PYTHON)
            stub.write_text(f"#!/bin/sh\nexec {shlex.quote(sys.executable)} -I {shlex.quote(str(script))} \"$@\"\n")
            stub.chmod(0o755)
            return f"{folder}{os.pathsep}{self.path}", str(venv)
        if case in ("exit127", "stdin"):
            stub.write_text(SHIM if case == "exit127" else STDIN_SHIM)
            stub.chmod(0o755)
            return f"{folder}{os.pathsep}{self.path}", str(venv)
        stub.symlink_to(self.base / case / "missing" / "python3")
        # No folder with a python3, a python3.N, or uv follows the stub. The versioned link in tools is the only good Python.
        tools = self.base / case / "tools"
        tools.mkdir()
        for name, target in (("sh", self.shell), ("git", shutil.which("git", path=self.path)),
                             (self.versioned(case).name, sys.executable)):
            if target:
                (tools / name).symlink_to(target)
        names = ("python3", "uv", *(f"python3.{minor}" for minor in range(9, 15)))
        rest = [entry for entry in self.path.split(os.pathsep)
                if entry and not any(os.access(os.path.join(entry, name), os.X_OK) for name in names)]
        return os.pathsep.join([str(folder), str(tools), *rest]), str(venv)

    def versioned(self, case: str) -> Path:
        """Return the python3.N link of the tools folder of a case."""
        return self.base / case / "tools" / f"python3.{sys.version_info.minor}"

    def environment(self, case: str, part: str, path: str, venv: str) -> dict[str, str]:
        """Return a hook environment whose state folders are all in <case>/<part>, so no real state changes."""
        folder = self.base / case / part
        for name in ("home", "binc", "data", "config", "project", "env"):
            (folder / name).mkdir(parents=True, exist_ok=True)
        # A fresh fetch stamp: setup-session starts no fetch in the background.
        (folder / "data" / "personal-skills.fetched").touch()
        fixed = {"RUN_PYTHON_DIRS": ""} if case in NO_FIXED_DIRS else {}
        return {**fixed,
            "PATH": path, "VIRTUAL_ENV": venv, "HOME": str(folder / "home"), "BINC_HOME": str(folder / "binc"),
            "CLAUDE_PLUGIN_ROOT": str(self.plugin), "CLAUDE_PLUGIN_DATA": str(folder / "data"),
            "CLAUDE_CONFIG_DIR": str(folder / "config"), "CLAUDE_PROJECT_DIR": str(folder / "project"),
            "CLAUDE_ENV_FILE": str(folder / "env" / "env.sh"),
            "SETUP_SESSION_REPO": str(folder / "no-repository"), "SETUP_SESSION_CLAUDE": str(folder / "no-claude"),
        }

    def event(self, name: str, matcher: str, project: str) -> str:
        """Return a sample hook input for the event, with a tool that the matcher accepts."""
        event = {"session_id": SESSION, "cwd": project, "hook_event_name": name}
        tool = matcher.split("|")[0] if name.endswith("ToolUse") or name == "PostToolUseFailure" else ""
        if tool:
            event["tool_name"] = tool
            event["tool_input"] = {"command": "ls"} if tool == "Bash" else {
                "file_path": os.path.join(project, "note.txt"), "old_string": "a", "new_string": "b"}
        elif name in ("PreToolUse", "PostToolUse", "PostToolUseFailure"):
            event.update(tool_name="Bash", tool_input={"command": "ls"})
        if name == "PostToolUse":
            event["tool_response"] = {}
        if name == "PostToolUseFailure":
            event["error"] = "exit 1"
        if name.startswith("Subagent"):
            event.update(agent_id="a-run-python-test", agent_type="general-purpose")
        if name == "SessionStart":
            event["source"] = "startup"
        if name == "UserPromptSubmit":
            event["prompt"] = "hello"
        return json.dumps(event)

    def run(self, argv: list[str], env: dict[str, str], stdin: str, timeout: float):
        """Return the CompletedProcess, or a message when the process does not end in time."""
        try:
            return subprocess.run(argv, input=stdin.encode(), capture_output=True, env=env,
                                  cwd=env["CLAUDE_PROJECT_DIR"], timeout=timeout)
        except subprocess.TimeoutExpired:
            return f"did not end in {timeout:g} s"

    def record(self, passed: bool, case: str, step: str, detail: str) -> None:
        self.results.append((passed, case, step, detail))

    def check_hooks(self, case: str, path: str, venv: str) -> None:
        """Run each command of hooks.json with the stub first on the PATH. Each must exit 0 and print JSON or nothing."""
        env = self.environment(case, "hooks", path, venv)
        for name, matcher, command, timeout in self.commands():
            step = f"{name}{f'[{matcher}]' if matcher else ''} {command.rsplit('/hooks/', 1)[-1].replace(chr(34), '')}"
            result = self.run([self.shell, "-c", command], env, self.event(name, matcher, env["CLAUDE_PROJECT_DIR"]),
                              timeout)
            self.hook_runs += 1
            if isinstance(result, str):
                self.record(False, case, step, f"{result}: {STUBS[case]}")
                continue
            stdout, stderr = result.stdout.decode(errors="replace"), result.stderr.decode(errors="replace")
            last = (stderr.strip().splitlines() or [""])[-1][:160]
            if result.returncode != 0:
                self.record(False, case, step, f"exit {result.returncode}, expected 0 when {STUBS[case]}: {last}")
            elif "Traceback" in stderr:
                self.record(False, case, step, f"exit 0, but stderr holds a traceback: {last}")
            elif stdout.strip() and not self.is_json(stdout):
                self.record(False, case, step, f"stdout is not empty and not JSON: {stdout.strip()[:160]!r}")
            else:
                self.record(True, case, step, "exit 0")

    def is_json(self, text: str) -> bool:
        try:
            json.loads(text)
        except ValueError:
            return False
        return True

    def check_binc(self, case: str, path: str, venv: str) -> None:
        """Write the env file with the SessionStart hooks on the real PATH. Then run `binc state --help` with the stub."""
        env = self.environment(case, "binc-command", self.path, venv)
        for name, matcher, command, timeout in self.commands():
            if name == "SessionStart":
                self.run([self.shell, "-c", command], env, self.event(name, matcher, env["CLAUDE_PROJECT_DIR"]),
                         timeout)
        step = "binc state --help, from the env file of SessionStart"
        if not Path(env["CLAUDE_ENV_FILE"]).is_file():
            self.record(False, case, step, "the SessionStart hooks wrote no env file on the real PATH")
            return
        result = self.run([self.shell, "-c", '. "$CLAUDE_ENV_FILE" && binc state --help'], dict(env, PATH=path), "", 30)
        if isinstance(result, str):
            self.record(False, case, step, result)
            return
        stdout, stderr = result.stdout.decode(errors="replace"), result.stderr.decode(errors="replace")
        last = (stderr.strip().splitlines() or [""])[-1][:160]
        if result.returncode != 0:
            self.record(False, case, step, f"exit {result.returncode}, expected 0 when {STUBS[case]}: {last}")
        elif "usage:" not in stdout:
            self.record(False, case, step, f"stdout has no 'usage:': {stdout.strip()[:160]!r}")
        else:
            self.record(True, case, step, "exit 0, usage printed")

    def probe(self) -> Path:
        """Write the probe script in a folder whose name holds a space, and return its path."""
        probe = self.base / "probe folder" / "probe.py"
        probe.parent.mkdir(exist_ok=True)
        probe.write_text(PROBE)
        return probe

    def check_launcher(self, case: str, path: str, venv: str) -> None:
        """Run a probe script through run_python.sh. It must get -I, its stdin and arguments, and give its exit code.

        In a case of NO_FIXED_DIRS, the probe must run on the python3.N link of the tools folder.
        """
        step = "run_python.sh passes -I, stdin, the arguments, and the exit code"
        launcher = self.plugin / "hooks" / "run_python.sh"
        if not launcher.is_file():
            self.record(False, case, step, f"{launcher} does not exist")
            return
        env = self.environment(case, "launcher", path, venv)
        result = self.run([self.shell, str(launcher), str(self.probe()), *PROBE_ARGS], env, PROBE_STDIN, 30)
        if isinstance(result, str):
            self.record(False, case, step, result)
            return
        expected = {"argv": PROBE_ARGS, "stdin": PROBE_STDIN, "isolated": 1}
        stdout = result.stdout.decode(errors="replace")
        last = (result.stderr.decode(errors="replace").strip().splitlines() or [""])[-1][:160]
        lines = stdout.splitlines()
        report = json.loads(lines[0]) if len(lines) == 1 and stdout.endswith("\n") and self.is_json(lines[0]) else {}
        executable = report.pop("executable", None) if isinstance(report, dict) else None
        if report != expected:
            self.record(False, case, step, f"stdout {stdout[:300]!r}, expected only one line of {expected!r}; "
                                           f"isolated 1 is -I; stderr: {last}")
        elif case in NO_FIXED_DIRS and executable != str(self.versioned(case)):
            self.record(False, case, step, f"the script ran on {executable}, expected {self.versioned(case)}: "
                                           "RUN_PYTHON_DIRS is empty, so no fixed folder gives the interpreter")
        elif result.returncode != PROBE_EXIT:
            self.record(False, case, step,
                        f"exit {result.returncode}, expected the exit code {PROBE_EXIT} of the script; stderr: {last}")
        else:
            self.record(True, case, step, f"exit {PROBE_EXIT}, -I, stdin, and {len(PROBE_ARGS)} arguments passed")

    def check_no_python(self) -> None:
        """With RUN_PYTHON_DIRS empty and only a failing python3 on the PATH, the launcher prints one line and exits 1."""
        case, step = "none", "run_python.sh when no Python 3.9 or newer starts"
        launcher = self.plugin / "hooks" / "run_python.sh"
        folder = self.base / case / "venv" / "bin"
        folder.mkdir(parents=True)
        (folder / "python3").write_text(SHIM)
        (folder / "python3").chmod(0o755)
        env = self.environment(case, "launcher", str(folder), str(folder.parent))
        result = self.run([self.shell, str(launcher), str(self.probe()), *PROBE_ARGS], env, PROBE_STDIN, 10)
        if isinstance(result, str):
            self.record(False, case, step, result)
            return
        stdout, stderr = result.stdout.decode(errors="replace"), result.stderr.decode(errors="replace")
        lines = stderr.splitlines()
        if result.returncode != 1 or stdout:
            self.record(False, case, step, f"exit {result.returncode} and stdout {stdout[:160]!r}, expected exit 1 "
                                           "and no stdout: RUN_PYTHON_DIRS is empty, so no interpreter passes")
        elif len(lines) != 1 or "probe.py" not in lines[0] or "no Python 3.9 or newer" not in lines[0]:
            self.record(False, case, step, f"stderr {stderr[:300]!r}, expected one line that names probe.py "
                                           "and says no Python 3.9 or newer starts")
        else:
            self.record(True, case, step, "exit 1, one line on stderr")

    def check_copies(self) -> None:
        """The launcher of this plugin must be byte-identical to that of the sibling plugin, when it is present."""
        mine = self.plugin / "hooks" / "run_python.sh"
        other = self.plugin.parent / SIBLINGS.get(self.plugin.name, self.plugin.name) / "hooks" / "run_python.sh"
        if other == mine or not other.is_file():
            print(f"NOTE  no sibling plugin with hooks/run_python.sh next to {self.plugin}: the copies are not compared")
            return
        same = mine.is_file() and mine.read_bytes() == other.read_bytes()
        self.record(same, "copies", f"run_python.sh is the same as {other}",
                    "byte-identical" if same else "the two copies differ; keep them byte-identical")

    def run_all(self) -> bool:
        """Run each step, print one table of the results, and return True when all steps pass."""
        commands = self.commands()
        for case in STUBS:
            path, venv = self.stub_path(case)
            self.check_hooks(case, path, venv)
            if case in ("old", "dangling"):
                self.check_launcher(case, path, venv)
            if any("binc_path.py" in command for _, _, command, _ in commands):
                self.check_binc(case, path, venv)
        # The version check must not read the stdin of the script: the first python3 reads its stdin.
        self.check_launcher("stdin", *self.stub_path("stdin"))
        self.check_no_python()
        self.check_copies()
        for passed, case, step, detail in self.results:
            print(f"{'PASS' if passed else 'FAIL'}  {case:8}  {step}: {detail}")
        failed = sum(not passed for passed, *_ in self.results)
        ok = failed == 0 and bool(commands) and self.hook_runs == len(commands) * len(STUBS)
        print(f"RESULT run_python_test {self.plugin.name}: {'PASS' if ok else 'FAIL'} "
              f"(commands={len(commands)}, stubs={len(STUBS)}, hook_runs={self.hook_runs}, "
              f"steps={len(self.results)}, failed={failed})")
        return ok


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--plugin", required=True, type=Path,
                        help="Root folder of the plugin, which holds hooks/hooks.json.")
    args = parser.parse_args()
    plugin = args.plugin.resolve()
    if not (plugin / "hooks" / "hooks.json").is_file():
        parser.error(f"{plugin / 'hooks' / 'hooks.json'} does not exist")
    # A resolved path: Python can resolve the folder of sys.executable, such as /var to /private/var on macOS.
    base = Path(tempfile.mkdtemp(prefix="run_python_test-")).resolve()
    ok = RunPythonTest(plugin, base).run_all()
    if ok:
        shutil.rmtree(base)
    else:
        print(f"The files of the failed run are in {base}")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
