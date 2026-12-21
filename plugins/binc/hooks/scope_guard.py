#!/usr/bin/env python3
"""Stop a bound binc worker before it edits a file outside its scope, or weakens a test.

Runs as a PreToolUse hook on Edit, Write, NotebookEdit, SendMessage, and Bash. It denies a SendMessage of the main
session to a bound worker that runs. It denies a push, a hard reset, a clean, a recursive rm, and binc hr send by each
binc agent, bound or not. It denies an edit by a bound worker outside its paths, and an edit that removes a test or an
assertion that a test file holds at HEAD, unless the binding allows test changes. A worker can change or remove each
test and assertion that it added and did not commit. The record of the event's session gives the state folder and the
tree. When a secondary instance shares the main worktree, its agents edit there only binc-out/<name>/ and the git
folder, bound or not. A denied call never reaches PostToolUse, so the guard writes its own ledger line.
Usage: scope_guard.py < hook input | scope_guard.py --selftest
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

PLUGIN_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PLUGIN_DIR / "skills" / "hr" / "scripts"))
sys.path.insert(0, str(PLUGIN_DIR / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import re  # noqa: E402

import hr  # noqa: E402
from binc_state import instance_info, session_tree, state_dir  # noqa: E402
from hr_ledger import binding_root  # noqa: E402


# Commands that no binc agent runs, bound or not. The Chief Engineer pushes and resets, with the Client's permission.
# Only the Chief Engineer sends to an inbox. A send is binc hr or hr.py, an optional --session and its value, and send.
UNSAFE = [(re.compile(pattern), label) for pattern, label in (
    (r"\bgit\s+push\b", "git push"),
    (r"\bgit\s+reset\b[^;&|]*--hard\b", "git reset --hard"),
    (r"\bgit\s+clean\b", "git clean"),
    (r"\brm\s+(?:-\w*[rR]\w*|--recursive)\b", "rm -r"),
    (r"\b(?:binc\s+hr|hr\.py)\s+(?:--ses\w*(?:\s+|=)\S+\s+)?send\b", "binc hr send"),
)]
# The opener of a heredoc: <<WORD, <<-WORD, <<'WORD', or <<"WORD". A here-string <<< is not one.
HEREDOC = re.compile(r"(?<!<)<<-?\s*(['\"]?)(\w+)\1")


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
        if tool == "SendMessage" and not agent_id:
            return self.check_message()
        target = (self.event.get("tool_input") or {}).get(hr.FILE_TOOLS.get(tool, ""))
        if not agent_id or not target:
            return None
        cwd = Path(self.event.get("cwd") or ".")
        state = state_dir(cwd, self.event.get("session_id"))
        binding = hr.binding_for_agent(state, agent_id)
        path = str((cwd / target).resolve())
        if self.outside_instance_tree(state, path, cwd):
            name = instance_info(state)["name"]
            reason = (f"binc: the instance `{name}` shares the main worktree with the primary instance. Its agents "
                      f"edit only `binc-out/{name}/` there. Report the edit that you need as a blocker.")
            return self.deny(state, binding, tool, path, reason, tree=[path])
        if binding is None:
            return None
        outside = hr.outside_scope([path], binding["paths"], binding_root(binding, cwd))
        if outside:
            reason = (f"binc HR: {path} is outside your scope. You may edit only {', '.join(binding['paths'])}, "
                      "relative to your worktree root. Report the edit you need as a blocker.")
            return self.deny(state, binding, tool, path, reason, outside=outside)
        if hr.is_test_of_test(path):
            reason = (f"binc: `{path}` is a test of a test, by its name. binc never writes one. "
                      "Test the script itself, or report what you need as a blocker.")
            return self.deny(state, binding, tool, path, reason, test_of_test=[path])
        if hr.is_test_file(path) and not binding.get("allow_test_changes") and self.weakens(tool, path):
            reason = (f"binc HR: this edit leaves {path} with fewer tests or assertions. Deleting or weakening "
                      "a test needs the Client's approval. Fix the code instead, or report it as a blocker.")
            return self.deny(state, binding, tool, path, reason, tests=[path])
        return None

    def check_command(self, agent_id: str) -> dict | None:
        """Deny a command of each binc agent, bound or not, that pushes, resets hard, cleans, deletes a tree, or sends.

        A send is binc hr send, which puts a message in the inbox of a worker.
        The guard reads the whole text of the command, heredoc text included.
        When each unsafe text is in a heredoc body, the ledger line has the key
        unsafe_data in place of unsafe.
        """
        command = (self.event.get("tool_input") or {}).get("command", "")
        found = [label for pattern, label in UNSAFE if pattern.search(command)]
        if not found:
            return None
        code = self.without_heredoc_bodies(command)
        key = "unsafe" if any(pattern.search(code) for pattern, _ in UNSAFE) else "unsafe_data"
        cwd = Path(self.event.get("cwd") or ".")
        state = state_dir(cwd, self.event.get("session_id"))
        binding = hr.binding_for_agent(state, agent_id)
        if binding is None and not (self.event.get("agent_type") or "").startswith("binc:"):
            return None
        labels = "`, `".join(found)
        reason = (f"binc HR: the text of this command holds `{labels}`, and a worker never runs that. The guard reads "
                  "the whole command, heredoc text included. Write a file with the Edit or the Write tool, never with "
                  "a script inside a Bash command. Only the Chief Engineer runs such a command. Report what you need "
                  "as a blocker.")
        return self.deny(state, binding, "Bash", command[:200], reason, **{key: found})

    def check_message(self) -> dict | None:
        """Deny a SendMessage of the main session to a bound worker that runs, and write no ledger line.

        The main session has no agent_id, so the ledger hook writes no line for
        its tool calls, and binc hr watch judges only a worker.
        """
        to = (self.event.get("tool_input") or {}).get("to")
        if not to:
            return None
        session = self.event.get("session_id")
        state = state_dir(Path(self.event.get("cwd") or "."), session)
        binding = hr.binding_for_agent(state, to)
        if binding is None or not hr.Hr(hr.HrParams(state=state, session=session)).running(to):
            return None
        worker = binding["worker"]
        return denial(f"binc HR: the agent {to} is the bound worker {worker}, and it runs. Put the message in its "
                      f"inbox: binc hr send {worker} <file>. The file holds a message of policy.md, \"Messages\". "
                      "Use SendMessage after the worker ends its turn.")

    def without_heredoc_bodies(self, command: str) -> str:
        """Return command without the body of each heredoc: the lines after the opener, to a line of only its word.

        The end test strips white space, so the body never runs past the end
        that the shell sees.
        """
        lines, word = [], None
        for line in command.split("\n"):
            if word is not None:
                if line.strip() == word:
                    word = None
                continue
            lines.append(line)
            opener = HEREDOC.search(self.without_arithmetic(line))
            if opener:
                word = opener.group(2)
        # An opener with no end line is no heredoc: keep the whole command.
        return "\n".join(lines) if word is None else command

    def without_arithmetic(self, line: str) -> str:
        """Return line without each arithmetic expansion $(( ... )), nested parentheses included.

        A << inside one is a shift, never a heredoc opener. An expansion with
        no close runs to the end of the line.
        """
        start = line.find("$((")
        while start != -1:
            depth, end = 2, start + 3
            while end < len(line) and depth:
                depth += {"(": 1, ")": -1}.get(line[end], 0)
                end += 1
            line = line[:start] + line[end:]
            start = line.find("$((")
        return line

    def outside_instance_tree(self, state: Path, path: str, cwd: Path) -> bool:
        """Return True for an edit by a session that shares the main worktree, of a file of that worktree.

        The tree comes from the record of the event's session. The file is
        outside the git folder and outside binc-out/<name>/. The two folders
        come from instance.json, so the cwd of the agent does not count.
        """
        info = instance_info(state)
        if not info or not info.get("git_dir") or not info.get("main_worktree") \
                or session_tree(cwd, self.event.get("session_id")) != "shared":
            return False
        root, target = Path(info["main_worktree"]), Path(path)
        if not target.is_relative_to(root) or target.is_relative_to(Path(info["git_dir"])):
            return False
        return bool(hr.outside_scope([path], [f"**/binc-out/{info['name']}/**"], root))

    def head_text(self, path: str) -> str:
        """Return the text of the file at path at HEAD, or an empty text when git fails for any reason."""
        try:
            shown = subprocess.run(["git", "-C", str(Path(path).parent), "show", f"HEAD:./{Path(path).name}"],
                                   capture_output=True, check=False)
        except (OSError, subprocess.SubprocessError):
            return ""
        return shown.stdout.decode(errors="replace") if shown.returncode == 0 else ""

    def weakens(self, tool: str, path: str) -> bool:
        """Return True when the edit removes a test or an assertion that the file holds at HEAD.

        The file must lose markers, and lose a copy of a marker line of HEAD,
        or end with fewer markers than HEAD. A marker line is a line that
        hr.TEST_MARKERS finds, after the white space at its two ends is removed.
        """
        tool_input = self.event.get("tool_input") or {}
        before = Path(path).read_text(errors="replace") if Path(path).is_file() else ""
        if tool == "Edit":
            old, new = tool_input.get("old_string", ""), tool_input.get("new_string", "")
            after = before.replace(old, new, -1 if tool_input.get("replace_all") else 1)
        elif tool == "Write":
            after = tool_input.get("content", "")
        else:
            return False
        if hr.test_markers(after) >= hr.test_markers(before):
            return False
        head = self.head_text(path)
        kept_before, kept_after, kept_head = (Counter(line.strip() for line in text.splitlines())
                                              for text in (before, after, head))
        lost = any(kept_after[line] < min(kept_before[line], kept_head[line])
                   for line in kept_head if hr.TEST_MARKERS.search(line))
        return lost or hr.test_markers(after) < hr.test_markers(head)

    def deny(self, state: Path, binding: dict | None, tool: str, path: str, reason: str, **found: list) -> dict:
        """Write the ScopeDenied ledger line, and return the denial. With no binding, the line has no worker."""
        record = {"event": "ScopeDenied", "agent_id": self.event.get("agent_id"),
                  "agent_type": self.event.get("agent_type"), "worker": binding["worker"] if binding else None,
                  "tool": tool, **found}
        if tool == "Bash":
            record["command"] = path
        else:
            record["paths"] = [path]
        hr.append_ledger(state, self.event["session_id"], record)
        return denial(reason)


def denial(reason: str) -> dict:
    """Return the PreToolUse hook output that denies the call, with reason."""
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                   "permissionDecisionReason": reason}}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--selftest", action="store_true", help="Run the self-test and exit.")
    if parser.parse_args().selftest:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import scope_guard_test
        scope_guard_test.selftest()
        return
    decision = ScopeGuard(ScopeGuardParams(event=json.load(sys.stdin))).decide()
    if decision:
        print(json.dumps(decision))


if __name__ == "__main__":
    main()
