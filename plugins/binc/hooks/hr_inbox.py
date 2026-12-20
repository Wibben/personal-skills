#!/usr/bin/env python3
"""Give a bound worker the text of its inbox at its next tool call.

Runs as a hook on PostToolUse. It ignores the main session's tool calls,
and each agent with no binding.

Usage: hr_inbox.py < hook input | hr_inbox.py --selftest
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path

PLUGIN_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PLUGIN_DIR / "skills" / "hr" / "scripts"))
sys.path.insert(0, str(PLUGIN_DIR / "scripts"))
import hr  # noqa: E402
from binc_state import state_dir  # noqa: E402


@dataclass
class HrInboxParams:
    """Inputs of HrInbox.

    Attributes:
        event: The hook input, as Claude Code sends it on stdin.
    """

    event: dict = field(default_factory=dict)


class HrInbox:
    def __init__(self, params: HrInboxParams | None = None) -> None:
        self.params = params if params is not None else HrInboxParams()
        self.event = self.params.event

    def run(self) -> dict | None:
        """Return the hook output that gives a bound agent its inbox, or None when there is nothing to give."""
        agent_id = self.event.get("agent_id")
        if not agent_id:
            return None
        state = state_dir(Path(self.event.get("cwd") or "."), self.event.get("session_id"))
        binding = hr.binding_for_agent(state, agent_id)
        if binding is None:
            return None
        text = hr.take_inbox(state, binding["worker"])
        if not text:
            return None
        hr.append_ledger(state, self.event["session_id"],
                         {"event": "InboxDelivered", "agent_id": agent_id, "agent_type": self.event.get("agent_type"),
                          "worker": binding["worker"], "chars": len(text)})
        return {"hookSpecificOutput": {"hookEventName": "PostToolUse",
                                       "additionalContext": f"binc inbox, from the Chief Engineer:\n\n{text}"}}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--selftest", action="store_true", help="Run the self-test and exit.")
    if parser.parse_args().selftest:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import hr_inbox_test
        hr_inbox_test.selftest()
        return
    output = HrInbox(HrInboxParams(event=json.load(sys.stdin))).run()
    if output:
        print(json.dumps(output))


if __name__ == "__main__":
    main()
