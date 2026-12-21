#!/usr/bin/env python3
"""Write one binc ledger line for each event of a subagent, and the token use of the Chief Engineer.

Runs as a hook on SubagentStart, SubagentStop, PostToolUse, PostToolUseFailure,
PreToolUse for Bash, and Stop. It ignores the main session's tool calls. A
SubagentStart claims the oldest open binding of its agent type. For a bound
worker, it records the files that each Bash command changes. A Stop of the
main session records the tokens of the session since the last such record.

Usage: hr_ledger.py < hook input | hr_ledger.py --selftest
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

PLUGIN_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PLUGIN_DIR / "skills" / "hr" / "scripts"))
sys.path.insert(0, str(PLUGIN_DIR / "scripts"))
import hr  # noqa: E402
from binc_state import state_dir  # noqa: E402

ERROR_CHARS = 200
CALL_ID_CHARS = 12


def worktree_root(cwd: Path) -> Path:
    result = subprocess.run(["git", "-C", str(cwd), "rev-parse", "--show-toplevel"],
                            capture_output=True, text=True)
    return Path(result.stdout.strip()) if result.returncode == 0 else cwd


def binding_root(binding: dict, cwd: Path) -> Path:
    """Return the tree of the binding, or else the worktree root of cwd."""
    return Path(binding["tree"]) if binding.get("tree") else worktree_root(cwd)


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


def call_id(tool: str, tool_input: dict) -> str:
    """Name a tool call in 12 hex digits, so that two equal calls give one ID, at any length."""
    text = f"{tool} {json.dumps(tool_input, sort_keys=True)}"
    return hashlib.sha1(text.encode()).hexdigest()[:CALL_ID_CHARS]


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
        if event == "Stop":
            if not agent_id:
                transcript = self.event.get("transcript_path")
                session = self.event["session_id"]
                hr.record_session_usage(state_dir(self.cwd, session), session,
                                        Path(transcript) if transcript else None)
            return
        if not agent_id:
            return
        self.state = state_dir(self.cwd, self.event.get("session_id"))
        binding = hr.binding_for_agent(self.state, agent_id)
        # SendMessage resumes a worker with a second SubagentStart and the same agent_id: keep its binding.
        if event == "SubagentStart" and binding is None:
            binding = hr.claim_binding(self.state, agent_id, self.event.get("agent_type", ""))
        if event == "PreToolUse":
            if binding:
                self.snapshot_path().write_text(json.dumps(dirty_files(binding_root(binding, self.cwd))))
            return
        record = {"event": event, "agent_id": agent_id, "agent_type": self.event.get("agent_type"),
                  "worker": binding["worker"] if binding else None}
        if event in ("PostToolUse", "PostToolUseFailure"):
            record.update(self.tool_record(binding))
        elif event == "SubagentStop":
            transcript = self.event.get("agent_transcript_path")
            record["tokens"] = hr.sum_transcript_usage(Path(transcript), self.last_start()) if transcript else None
        hr.append_ledger(self.state, self.event["session_id"], record)

    def last_start(self) -> str | None:
        """Return the time of the agent's last SubagentStart in the session's ledger, or None.

        A resumed agent appends to the transcript of its first run. So the
        SubagentStop line counts only the run after that start.
        """
        ledger = hr.Hr(hr.HrParams(state=self.state, session=self.event["session_id"])).read_ledger()
        starts = [r["event_timestamp"] for r in ledger
                  if r.get("event") == "SubagentStart" and r.get("agent_id") == self.event["agent_id"]]
        return starts[-1] if starts else None

    def snapshot_path(self) -> Path:
        folder = self.state / "ledger" / "snapshots"
        folder.mkdir(parents=True, exist_ok=True)
        return folder / f"{self.event['agent_id']}.json"

    def tool_record(self, binding: dict | None) -> dict:
        tool, tool_input = self.event.get("tool_name", ""), self.event.get("tool_input") or {}
        record: dict = {"tool": tool, "paths": [], "call": call_id(tool, tool_input)}
        if tool in hr.FILE_TOOLS and tool_input.get(hr.FILE_TOOLS[tool]):
            record["paths"] = [str((self.cwd / tool_input[hr.FILE_TOOLS[tool]]).resolve())]
        elif tool in hr.READ_TOOLS and tool_input.get(hr.READ_TOOLS[tool]):
            # Not in paths: the scope check and the stall count read paths as changed files.
            record["read_paths"] = [str((self.cwd / tool_input[hr.READ_TOOLS[tool]]).resolve())]
        elif tool == "Bash" and binding and self.snapshot_path().is_file():
            before = json.loads(self.snapshot_path().read_text())
            self.snapshot_path().unlink()
            after = dirty_files(binding_root(binding, self.cwd))
            record["paths"] = sorted(p for p in set(before) | set(after) if before.get(p) != after.get(p)
                                     or (p in before) != (p in after))
        if self.event.get("hook_event_name") == "PostToolUseFailure":
            record["command"] = tool_command(tool, tool_input)
            record["error"] = str(self.event.get("error", ""))[:ERROR_CHARS]
        if binding and record["paths"]:
            record["outside"] = hr.outside_scope(record["paths"], binding["paths"], binding_root(binding, self.cwd))
            if not binding.get("allow_test_changes"):
                deleted = [p for p in record["paths"] if hr.is_test_file(p) and not Path(p).exists()]
                if deleted:
                    record["tests"] = deleted
        return record


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--selftest", action="store_true", help="Run the self-test and exit.")
    if parser.parse_args().selftest:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import hr_ledger_test
        hr_ledger_test.selftest()
        return
    HrLedger(HrLedgerParams(event=json.load(sys.stdin))).run()


if __name__ == "__main__":
    main()
