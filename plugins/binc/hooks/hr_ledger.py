#!/usr/bin/env python3
"""Write one binc ledger line for each event of a subagent.

Runs as a hook on SubagentStart, SubagentStop, PostToolUse, PostToolUseFailure,
and PreToolUse for Bash. It ignores the main session's tool calls. A
SubagentStart claims the oldest open binding of its agent type. For a bound
worker, it records the files that each Bash command changes.

Usage: hr_ledger.py < hook input | hr_ledger.py --selftest
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

PLUGIN_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PLUGIN_DIR / "skills" / "hr" / "scripts"))
sys.path.insert(0, str(PLUGIN_DIR / "scripts"))
import hr  # noqa: E402
from binc_state import state_dir  # noqa: E402

ERROR_CHARS = 200


def worktree_root(cwd: Path) -> Path:
    result = subprocess.run(["git", "-C", str(cwd), "rev-parse", "--show-toplevel"],
                            capture_output=True, text=True)
    return Path(result.stdout.strip()) if result.returncode == 0 else cwd


def dirty_files(root: Path) -> dict[str, list]:
    """Map each file that git reports as changed or untracked to its size and mtime."""
    result = subprocess.run(["git", "-C", str(root), "status", "--porcelain=v1", "-z", "-uall"],
                            capture_output=True, text=True)
    files = {}
    entries = iter(result.stdout.split("\0"))
    for entry in entries:
        if len(entry) < 4:
            continue
        if entry[0] in "RC":
            next(entries, None)
        path = root / entry[3:]
        stat = path.stat() if path.exists() else None
        files[str(path)] = [stat.st_size, stat.st_mtime_ns] if stat else None
    return files


def tool_command(tool: str, tool_input: dict) -> str:
    """Name a tool call so that two identical calls give the same text."""
    if tool == "Bash":
        return tool_input.get("command", "")
    return f"{tool} {json.dumps(tool_input, sort_keys=True)}"[:ERROR_CHARS]


@dataclass
class HrLedgerParams:
    """Inputs of HrLedger.

    Attributes:
        event: The hook input, as Claude Code sends it on stdin.
    """

    event: dict = field(default_factory=dict)


class HrLedger:
    def __init__(self, params: HrLedgerParams | None = None) -> None:
        self.params = params if params is not None else HrLedgerParams()
        self.event = self.params.event
        self.cwd = Path(self.event.get("cwd") or ".")

    def run(self) -> None:
        event, agent_id = self.event.get("hook_event_name"), self.event.get("agent_id")
        if not agent_id:
            return
        self.state = state_dir(self.cwd)
        binding = hr.binding_for_agent(self.state, agent_id)
        # SendMessage resumes a worker with a second SubagentStart and the same agent_id: keep its binding.
        if event == "SubagentStart" and binding is None:
            binding = hr.claim_binding(self.state, agent_id, self.event.get("agent_type", ""))
        if event == "PreToolUse":
            if binding:
                self.snapshot_path().write_text(json.dumps(dirty_files(worktree_root(self.cwd))))
            return
        record = {"event": event, "agent_id": agent_id, "agent_type": self.event.get("agent_type"),
                  "worker": binding["worker"] if binding else None}
        if event in ("PostToolUse", "PostToolUseFailure"):
            record.update(self.tool_record(binding))
        elif event == "SubagentStop":
            transcript = self.event.get("agent_transcript_path")
            record["tokens"] = hr.sum_transcript_usage(Path(transcript)) if transcript else None
        hr.append_ledger(self.state, self.event["session_id"], record)

    def snapshot_path(self) -> Path:
        folder = self.state / "ledger" / "snapshots"
        folder.mkdir(parents=True, exist_ok=True)
        return folder / f"{self.event['agent_id']}.json"

    def tool_record(self, binding: dict | None) -> dict:
        tool, tool_input = self.event.get("tool_name", ""), self.event.get("tool_input") or {}
        record: dict = {"tool": tool, "paths": []}
        if tool in hr.FILE_TOOLS and tool_input.get(hr.FILE_TOOLS[tool]):
            record["paths"] = [str((self.cwd / tool_input[hr.FILE_TOOLS[tool]]).resolve())]
        elif tool == "Bash" and binding and self.snapshot_path().is_file():
            before = json.loads(self.snapshot_path().read_text())
            self.snapshot_path().unlink()
            after = dirty_files(worktree_root(self.cwd))
            record["paths"] = sorted(p for p in set(before) | set(after) if before.get(p) != after.get(p)
                                     or (p in before) != (p in after))
        if self.event.get("hook_event_name") == "PostToolUseFailure":
            record["command"] = tool_command(tool, tool_input)
            record["error"] = str(self.event.get("error", ""))[:ERROR_CHARS]
        if binding and record["paths"]:
            record["outside"] = hr.outside_scope(record["paths"], binding["paths"], worktree_root(self.cwd))
            if not binding.get("allow_test_changes"):
                deleted = [p for p in record["paths"] if hr.is_test_file(p) and not Path(p).exists()]
                if deleted:
                    record["tests"] = deleted
        return record


def selftest() -> None:
    def git(*args: str, cwd: Path) -> None:
        subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)

    with tempfile.TemporaryDirectory() as temp:
        base = Path(temp).resolve()
        os.environ["BINC_HOME"] = str(base / "home")
        repo = base / "repo"
        repo.mkdir()
        git("init", "-q", cwd=repo)

        def send(**event: object) -> None:
            HrLedger(HrLedgerParams(event={"session_id": "s1", "cwd": str(repo), **event})).run()

        state = state_dir(repo)
        ledger = state / "ledger" / "s1.jsonl"
        send(hook_event_name="SubagentStart", agent_id="a1", agent_type="general-purpose")
        send(hook_event_name="PostToolUse", agent_id="a1", agent_type="general-purpose", tool_name="Edit",
             tool_input={"file_path": "x.py"}, tool_response={})
        send(hook_event_name="PostToolUseFailure", agent_id="a1", agent_type="general-purpose",
             tool_name="Bash", tool_input={"command": "false"}, error="Exit code 1")
        send(hook_event_name="PostToolUse", tool_name="Edit", tool_input={"file_path": "y.py"}, tool_response={})
        lines = [json.loads(line) for line in ledger.read_text().splitlines()]
        assert [r["event"] for r in lines] == ["SubagentStart", "PostToolUse", "PostToolUseFailure"], lines
        assert lines[1]["paths"] == [str(repo / "x.py")] and lines[2]["command"] == "false", lines
        assert (state / "ledger" / "current").read_text().strip() == "s1"

        transcript = base / "agent-a1.jsonl"
        usage = {"input_tokens": 1, "cache_creation_input_tokens": 2, "cache_read_input_tokens": 3,
                 "output_tokens": 4}
        records = [{"message": {"id": "m1", "model": "m", "usage": usage}},
                   {"message": {"id": "m1", "model": "m", "usage": usage}},
                   {"type": "user", "message": {"content": "x"}},
                   {"message": {"id": "m2", "model": "m", "usage": usage}}]
        transcript.write_text("".join(json.dumps(r) + "\n" for r in records))
        send(hook_event_name="SubagentStop", agent_id="a1", agent_type="general-purpose",
             agent_transcript_path=str(transcript))
        stop = json.loads(ledger.read_text().splitlines()[-1])
        assert stop["tokens"] == {"input": 2, "cache_write": 4, "cache_read": 6, "output": 8, "model": "m"}, stop

        worker = hr.Hr(hr.HrParams(state=state, session="s1")).hire("machinist")
        hr.Hr(hr.HrParams(state=state, session="s1")).bind(str(worker), "binc:machinist", ["src/**"])
        send(hook_event_name="SubagentStart", agent_id="a2", agent_type="binc:machinist")
        bash = {"agent_id": "a2", "agent_type": "binc:machinist", "tool_name": "Bash",
                "tool_input": {"command": "touch src/a.py notes.md"}}
        send(hook_event_name="PreToolUse", **bash)
        (repo / "src").mkdir()
        (repo / "src" / "a.py").write_text("x")
        (repo / "notes.md").write_text("x")
        send(hook_event_name="PostToolUse", tool_response={}, **bash)
        last = json.loads(ledger.read_text().splitlines()[-1])
        assert last["worker"] == str(worker), last

        boss = hr.Hr(hr.HrParams(state=state, session="s1"))
        waiting = boss.hire("machinist")
        boss.bind(str(waiting), "binc:machinist", ["docs/**"])
        send(hook_event_name="SubagentStart", agent_id="a2", agent_type="binc:machinist")
        resumed = json.loads(ledger.read_text().splitlines()[-1])
        assert resumed["worker"] == str(worker), f"a resumed agent took another binding: {resumed}"
        assert hr.binding_for_agent(state, "a2")["paths"] == ["src/**"], "the resumed agent lost its paths"
        assert next(b for b in hr.load_bindings(state) if b["worker"] == str(waiting))["agent_id"] is None, \
            "the waiting binding was claimed"
        assert last["paths"] == [str(repo / "notes.md"), str(repo / "src" / "a.py")], last
        assert last["outside"] == [str(repo / "notes.md")], last

        (repo / "src" / "test_a.py").write_text("def test_a():\n    assert True\n")
        git("add", "-A", cwd=repo)
        git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "x", cwd=repo)
        rm = {**bash, "tool_input": {"command": "rm src/test_a.py"}}
        send(hook_event_name="PreToolUse", **rm)
        (repo / "src" / "test_a.py").unlink()
        send(hook_event_name="PostToolUse", tool_response={}, **rm)
        last = json.loads(ledger.read_text().splitlines()[-1])
        assert last.get("tests") == [str(repo / "src" / "test_a.py")], last
    print("hr_ledger: selftest passed")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--selftest", action="store_true", help="Run the self-test and exit.")
    if parser.parse_args().selftest:
        selftest()
        return
    HrLedger(HrLedgerParams(event=json.load(sys.stdin))).run()


if __name__ == "__main__":
    main()
