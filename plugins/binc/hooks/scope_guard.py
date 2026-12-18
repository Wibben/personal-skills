#!/usr/bin/env python3
"""Stop a bound binc worker before it edits a file outside its scope, or weakens a test.

Runs as a PreToolUse hook on Edit, Write, NotebookEdit, and Bash. A bound
worker's Bash command that pushes, resets hard, cleans, or deletes a folder
tree is denied before it runs. It allows every
call from the main session and from agents that no binding claims. An edit
that leaves a test file with fewer tests or assertions needs a binding that
allows test changes. A denied call never reaches PostToolUse, so the guard
writes its own ledger line.

Usage: scope_guard.py < hook input | scope_guard.py --selftest
"""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

PLUGIN_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PLUGIN_DIR / "skills" / "hr" / "scripts"))
sys.path.insert(0, str(PLUGIN_DIR / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import re  # noqa: E402

import hr  # noqa: E402
from binc_state import state_dir  # noqa: E402
from hr_ledger import worktree_root  # noqa: E402


# Commands that a bound worker never runs. The Chief Engineer pushes and resets, with the Client's permission.
UNSAFE = [(re.compile(pattern), label) for pattern, label in (
    (r"\bgit\s+push\b", "git push"),
    (r"\bgit\s+reset\b[^;&|]*--hard\b", "git reset --hard"),
    (r"\bgit\s+clean\b", "git clean"),
    (r"\brm\s+(?:-\w*[rR]\w*|--recursive)\b", "rm -r"),
)]


@dataclass
class ScopeGuardParams:
    """Inputs of ScopeGuard.

    Attributes:
        event: The PreToolUse hook input, as Claude Code sends it on stdin.
    """

    event: dict = field(default_factory=dict)


class ScopeGuard:
    def __init__(self, params: ScopeGuardParams | None = None) -> None:
        self.params = params if params is not None else ScopeGuardParams()
        self.event = self.params.event

    def decide(self) -> dict | None:
        """Return the hook output that denies the call, or None to allow it."""
        agent_id, tool = self.event.get("agent_id"), self.event.get("tool_name", "")
        if tool == "Bash" and agent_id:
            return self.check_command(agent_id)
        target = (self.event.get("tool_input") or {}).get(hr.FILE_TOOLS.get(tool, ""))
        if not agent_id or not target:
            return None
        cwd = Path(self.event.get("cwd") or ".")
        state = state_dir(cwd)
        binding = hr.binding_for_agent(state, agent_id)
        if binding is None:
            return None
        path = str((cwd / target).resolve())
        outside = hr.outside_scope([path], binding["paths"], worktree_root(cwd))
        if outside:
            reason = (f"binc HR: {path} is outside your scope. You may edit only {', '.join(binding['paths'])}, "
                      "relative to your worktree root. Report the edit you need as a blocker.")
            return self.deny(state, binding, tool, path, reason, outside=outside)
        if hr.is_test_file(path) and not binding.get("allow_test_changes") and self.weakens(tool, path):
            reason = (f"binc HR: this edit leaves {path} with fewer tests or assertions. Deleting or weakening "
                      "a test needs the Client's approval. Fix the code instead, or report it as a blocker.")
            return self.deny(state, binding, tool, path, reason, tests=[path])
        return None

    def check_command(self, agent_id: str) -> dict | None:
        """Deny a bound worker's command that pushes, resets hard, cleans, or deletes a folder tree."""
        command = (self.event.get("tool_input") or {}).get("command", "")
        found = [label for pattern, label in UNSAFE if pattern.search(command)]
        if not found:
            return None
        cwd = Path(self.event.get("cwd") or ".")
        state = state_dir(cwd)
        binding = hr.binding_for_agent(state, agent_id)
        if binding is None:
            return None
        reason = (f"binc HR: a worker never runs {', '.join(found)}. The Chief Engineer does that, with the "
                  "Client's permission. Report what you need as a blocker.")
        return self.deny(state, binding, "Bash", command[:200], reason, unsafe=found)

    def weakens(self, tool: str, path: str) -> bool:
        tool_input = self.event.get("tool_input") or {}
        if tool == "Edit":
            before, after = tool_input.get("old_string", ""), tool_input.get("new_string", "")
        elif tool == "Write":
            before = Path(path).read_text(errors="replace") if Path(path).is_file() else ""
            after = tool_input.get("content", "")
        else:
            return False
        return hr.test_markers(after) < hr.test_markers(before)

    def deny(self, state: Path, binding: dict, tool: str, path: str, reason: str, **found: list) -> dict:
        record = {"event": "ScopeDenied", "agent_id": self.event.get("agent_id"),
                  "agent_type": self.event.get("agent_type"), "worker": binding["worker"], "tool": tool, **found}
        if tool == "Bash":
            record["command"] = path
        else:
            record["paths"] = [path]
        hr.append_ledger(state, self.event["session_id"], record)
        return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                       "permissionDecisionReason": reason}}


def selftest() -> None:
    with tempfile.TemporaryDirectory() as temp:
        base = Path(temp).resolve()
        os.environ["BINC_HOME"] = str(base / "home")
        repo = base / "repo"
        repo.mkdir()
        state = state_dir(repo)
        boss = hr.Hr(hr.HrParams(state=state, session="s1"))
        worker = str(boss.hire("machinist"))
        boss.bind(worker, "binc:machinist", ["src/**"])
        hr.claim_binding(state, "a1", "binc:machinist")

        def decide(path: str, agent_id: str | None = "a1", **tool_input: str) -> dict | None:
            event = {"session_id": "s1", "cwd": str(repo), "hook_event_name": "PreToolUse",
                     "tool_name": "Edit", "tool_input": {"file_path": path, **tool_input}}
            if agent_id:
                event.update(agent_id=agent_id, agent_type="binc:machinist")
            return ScopeGuard(ScopeGuardParams(event=event)).decide()

        ledger = state / "ledger" / "s1.jsonl"
        assert decide("src/a/b.py") is None, "an edit inside the scope was denied"
        assert not ledger.exists(), "an allowed edit wrote a ledger line"
        denial = decide("README.md")
        assert denial and denial["hookSpecificOutput"]["permissionDecision"] == "deny", denial
        assert "src/**" in denial["hookSpecificOutput"]["permissionDecisionReason"], denial
        assert len(ledger.read_text().splitlines()) == 1, "a denial must add exactly one ledger line"
        assert decide("README.md", agent_id=None) is None, "a main-session edit was denied"
        assert decide("README.md", agent_id="unbound") is None, "an unbound agent's edit was denied"

        printed = io.StringIO()
        with contextlib.redirect_stdout(printed):
            boss.watch(follow=False)
        lines = printed.getvalue().splitlines()
        assert len(lines) == 1 and lines[0].startswith(f"BREACH {worker} scope "), lines

        test = "src/test_stats.py"
        weaker = decide(test, old_string="    assert a\n    assert b\n", new_string="    assert a\n")
        assert weaker and "fewer tests" in weaker["hookSpecificOutput"]["permissionDecisionReason"], weaker
        assert decide(test, old_string="    assert a\n", new_string="    assert a\n    assert b\n") is None
        assert decide("src/stats.py", old_string="assert a", new_string="") is None, "a non-test file was guarded"
        printed = io.StringIO()
        with contextlib.redirect_stdout(printed):
            boss.watch(follow=False)
        assert printed.getvalue().splitlines()[-1].startswith(f"BREACH {worker} tests "), printed.getvalue()
        boss.bind(worker, "binc:machinist", ["src/**"], allow_test_changes=True)
        hr.claim_binding(state, "a1", "binc:machinist")
        assert decide(test, old_string="assert a", new_string="") is None, "an allowed test change was denied"

        def bash(command: str, agent_id: str | None = "a1") -> dict | None:
            event = {"session_id": "s1", "cwd": str(repo), "hook_event_name": "PreToolUse",
                     "tool_name": "Bash", "tool_input": {"command": command}}
            if agent_id:
                event.update(agent_id=agent_id, agent_type="binc:machinist")
            return ScopeGuard(ScopeGuardParams(event=event)).decide()

        for command in ("git push origin main", "git push --force", "git reset --hard HEAD~1",
                        "git clean -fdx", "rm -rf build", "cd x && rm -r y"):
            assert bash(command), f"{command} was allowed"
        for command in ("ls -la", "git status", "rm notes.txt", "python3 -m unittest", "git reset HEAD file"):
            assert bash(command) is None, f"{command} was denied"
        assert bash("git push", agent_id=None) is None, "the main session was denied"
        assert bash("git push", agent_id="unbound") is None, "an unbound agent was denied"
        printed = io.StringIO()
        with contextlib.redirect_stdout(printed):
            hr.Hr(hr.HrParams(state=state, session="s1")).watch(follow=False)
        assert any(line.startswith(f"STRIKE {worker} unsafe") for line in printed.getvalue().splitlines()), \
            printed.getvalue()
    print("scope_guard: selftest passed")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--selftest", action="store_true", help="Run the self-test and exit.")
    if parser.parse_args().selftest:
        selftest()
        return
    decision = ScopeGuard(ScopeGuardParams(event=json.load(sys.stdin))).decide()
    if decision:
        print(json.dumps(decision))


if __name__ == "__main__":
    main()
