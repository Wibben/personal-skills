#!/usr/bin/env python3
"""Self-test of hr_inbox.py, which `python3 plugins/binc/hooks/hr_inbox.py --selftest` runs."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from hr_inbox import HrInboxParams, HrInbox  # noqa: E402
import hr  # noqa: E402
from binc_state import state_dir  # noqa: E402

SCRIPT = Path(__file__).resolve().with_name("hr_inbox.py")


def selftest() -> None:
    prefix = "binc inbox, from the Chief Engineer:\n\n"
    failed: list[str] = []

    def run_case(case) -> None:  # noqa: ANN001
        """Run one case. Report its failure, and go on with the next case."""
        try:
            case()
        except (Exception, SystemExit) as error:  # noqa: BLE001  # report each failing case, then fail once
            failed.append(case.__name__)
            detail = str(error) if isinstance(error, AssertionError) else f"{type(error).__name__}: {error}"
            print(f"hr_inbox: FAIL {case.__name__}: {detail}", file=sys.stderr)

    with tempfile.TemporaryDirectory() as temp:
        base = Path(temp).resolve()
        os.environ["BINC_HOME"] = str(base / "home")
        repo = base / "repo"
        repo.mkdir()
        subprocess.run(["git", "init", "-q"], cwd=repo, check=True, capture_output=True)
        state = state_dir(repo)
        ledger = state / "ledger" / "s1.jsonl"
        boss = hr.Hr(hr.HrParams(state=state, session="s1"))
        workers = {}
        for agent_id in ("a1", "a2", "a3", "a4", "a5"):
            workers[agent_id] = boss.hire("machinist")
            boss.bind(str(workers[agent_id]), "binc:machinist", ["src/**"])
            hr.claim_binding(state, agent_id, "binc:machinist")

        def inbox(agent_id: str) -> Path:
            return state / "inbox" / workers[agent_id].name

        def delivered(agent_id: str) -> Path:
            return state / "inbox" / "delivered" / workers[agent_id].name

        def put(agent_id: str, text: str) -> None:
            inbox(agent_id).parent.mkdir(parents=True, exist_ok=True)
            inbox(agent_id).write_text(text)

        def event(agent_id: str | None) -> dict:
            """Return the PostToolUse event of a Read by the agent, or by the main session for None."""
            out = {"session_id": "s1", "cwd": str(repo), "hook_event_name": "PostToolUse", "tool_name": "Read",
                   "tool_input": {"file_path": "x.py"}, "tool_response": {}}
            return {**out, "agent_id": agent_id, "agent_type": "binc:machinist"} if agent_id else out

        def deliver(hook_event: dict) -> object:
            """Run the hook on one event, and return what HrInbox.run returns."""
            return HrInbox(HrInboxParams(event=hook_event)).run()

        def deliveries(agent_id: str) -> list[dict]:
            lines = ledger.read_text().splitlines() if ledger.is_file() else []
            return [record for record in map(json.loads, lines)
                    if record.get("event") == "InboxDelivered" and record.get("agent_id") == agent_id]

        def context_of(result: object, what: str) -> str:
            """Return the additionalContext of a hook result, after a check of its form."""
            assert isinstance(result, dict) and set(result) == {"hookSpecificOutput"}, \
                f"{what} gives {result!r}, not an object with only hookSpecificOutput"
            output = result["hookSpecificOutput"]
            assert output.get("hookEventName") == "PostToolUse" and isinstance(output.get("additionalContext"), str), \
                f"{what} gives no hookEventName PostToolUse and additionalContext: {output!r}"
            return output["additionalContext"]

        def delivery_case() -> None:
            # Step 9c: a bound agent with one message gets it, and the inbox moves to inbox/delivered/.
            message = "NOTE\ntext: Use the scratch folder for each temporary file.\n"
            put("a1", message)
            context = context_of(deliver(event("a1")), "an event of a bound agent with one message")
            assert context in (prefix + message, prefix + message.strip()), \
                f"the additionalContext is not {prefix!r} and the message: {context!r}"
            assert not inbox("a1").exists(), "the inbox file stays after the hook gave its text"
            kept = delivered("a1").read_text() if delivered("a1").is_file() else ""
            assert message.strip() in kept, f"inbox/delivered/ does not hold the message: {kept!r}"
            last = json.loads(ledger.read_text().splitlines()[-1]) if ledger.is_file() else {}
            assert last.get("event") == "InboxDelivered" and last.get("agent_id") == "a1" \
                and last.get("agent_type") == "binc:machinist" and last.get("worker") == str(workers["a1"]) \
                and last.get("chars") in (len(message), len(message.strip())), \
                f"the last ledger line is not the InboxDelivered line of a1, its worker, and its characters: {last}"

        def second_event_case() -> None:
            # Step 9c: a second event of the same agent returns nothing, and writes no ledger line.
            put("a2", "NOTE\ntext: Run the unit tests first.\n")
            context_of(deliver(event("a2")), "the first event of a2")
            count = len(deliveries("a2"))
            result = deliver(event("a2"))
            assert not result, f"a second event of the same agent returns {result!r}"
            assert len(deliveries("a2")) == count, "a second event with an empty inbox writes an InboxDelivered line"

        def empty_inbox_case() -> None:
            # Step 9c: an agent with an empty inbox file gets nothing.
            put("a5", "")
            result = deliver(event("a5"))
            assert not result and not deliveries("a5"), \
                f"an empty inbox gives {result!r}, and {len(deliveries('a5'))} InboxDelivered lines"

        def left_alone(hook_event: dict, what: str) -> None:
            """Fill the inbox of each bound worker, run the hook, and check that it gives nothing and changes none."""
            messages = {agent_id: f"NOTE\ntext: Keep the commit small, {agent_id}.\n" for agent_id in workers}
            for agent_id, message in messages.items():
                put(agent_id, message)
            result = deliver(hook_event)
            changed = [agent_id for agent_id, message in messages.items()
                       if not inbox(agent_id).is_file() or inbox(agent_id).read_text() != message]
            for agent_id in messages:
                inbox(agent_id).unlink(missing_ok=True)
            assert not result, f"{what} returns {result!r}"
            assert not changed, f"{what} changed the inbox of {', '.join(changed)}"

        def no_agent_case() -> None:
            # Step 9c: an event of the main session returns nothing, and leaves each inbox as it is.
            left_alone(event(None), "an event with no agent_id")

        def unbound_agent_case() -> None:
            # Step 9c: an event of an agent with no binding returns nothing, and leaves each inbox as it is.
            left_alone(event("z9"), "an event of an agent with no binding")

        def own_inbox_case() -> None:
            # Step 9c: an agent gets only the text of its own inbox.
            put("a3", "NOTE\ntext: for a3 only\n")
            put("a4", "NOTE\ntext: for a4 only\n")
            context = context_of(deliver(event("a4")), "an event of a4")
            assert "for a4 only" in context and "for a3 only" not in context, \
                f"a4 does not get only its own inbox: {context!r}"
            assert inbox("a3").read_text() == "NOTE\ntext: for a3 only\n", "the inbox of a3 changed"

        def delivered_log_case() -> None:
            # Step 9c: inbox/delivered/ keeps each text that the worker got, each after a line with the time.
            for text in ("NOTE\ntext: first of two\n", "NOTE\ntext: second of two\n"):
                put("a1", text)
                context_of(deliver(event("a1")), f"the event after the inbox {text!r}")
            lines = delivered("a1").read_text().splitlines() if delivered("a1").is_file() else []
            marks = [lines.index(line) for line in ("text: first of two", "text: second of two") if line in lines]
            assert len(marks) == 2 and marks[0] < marks[1], \
                f"inbox/delivered/ does not keep both texts in order: {lines}"
            timed = [i for i, line in enumerate(lines) if re.search(r"\d:\d\d", line)]
            assert any(marks[0] < i < marks[1] for i in timed), \
                f"inbox/delivered/ has no line with the time before the second text: {lines}"

        def fired_case() -> None:
            # Step 9c: an inbox of a fired worker stays in its file, and no hook gives it to an agent.
            message = "NOTE\ntext: Stop after this file.\n"
            put("a3", message)
            boss.fire(str(workers["a3"]))
            result = deliver(event("a3"))
            assert not result, f"an event of the agent of a fired worker returns {result!r}"
            assert inbox("a3").is_file() and inbox("a3").read_text() == message, "the inbox of a fired worker changed"

        def hook_run_case() -> None:
            # Step 9c: the hook, run as hooks.json runs it, prints the object as JSON, and prints nothing for no inbox.
            message = "NOTE\ntext: Read the plan again.\n"
            put("a4", message)

            def run_hook() -> subprocess.CompletedProcess:
                return subprocess.run([sys.executable, "-I", str(SCRIPT)], cwd=repo,
                                      input=json.dumps(event("a4")), capture_output=True, text=True, timeout=60)

            out = run_hook()
            assert out.returncode == 0, f"the hook exits {out.returncode}: {out.stderr.strip()}"
            try:
                result = json.loads(out.stdout)
            except ValueError:
                raise AssertionError(f"the hook with a message in the inbox prints no JSON: {out.stdout!r}") from None
            context = context_of(result, "the hook run")
            assert context.startswith(prefix) and message.strip() in context, \
                f"the printed additionalContext is not {prefix!r} and the message: {context!r}"
            again = run_hook()
            assert again.returncode == 0 and not again.stdout.strip(), \
                f"the hook with an empty inbox exits {again.returncode} and prints {again.stdout!r}"

        def instance_inbox_case() -> None:
            # Step 10b: the hook finds the binding and the inbox in the instance of the event's session.
            from binc_state import use_instance

            review, _ = use_instance(repo, "s2", "review")
            builder = hr.Hr(hr.HrParams(state=review, session="s2"))
            worker = builder.hire("machinist")
            builder.bind(str(worker), "binc:machinist", ["src/**"])
            hr.claim_binding(review, "r1", "binc:machinist")
            message = "NOTE\ntext: for the review instance\n"
            (review / "inbox").mkdir(parents=True, exist_ok=True)
            (review / "inbox" / worker.name).write_text(message)
            result = deliver({**event("r1"), "session_id": "s2"})
            assert result, "an agent bound in the review instance, with session s2, got nothing from its inbox"
            assert message.strip() in context_of(result, "the event of r1 with session s2"), \
                "the text is not the inbox of the review worker"
            own = review / "ledger" / "s2.jsonl"
            lines = [json.loads(line) for line in own.read_text().splitlines()] if own.is_file() else []
            assert lines and lines[-1].get("event") == "InboxDelivered" and lines[-1].get("worker") == str(worker), \
                f"ledger/s2.jsonl of the review instance has no InboxDelivered line of its worker: {lines}"
            assert not (state / "ledger" / "s2.jsonl").exists(), "the delivery of session s2 went to the primary folder"

        for case in (delivery_case, second_event_case, empty_inbox_case, no_agent_case, unbound_agent_case,
                     own_inbox_case, delivered_log_case, fired_case, hook_run_case, instance_inbox_case):
            run_case(case)
    if failed:
        sys.exit(f"hr_inbox: selftest failed: {', '.join(failed)}")
    print("hr_inbox: selftest passed")


if __name__ == "__main__":
    selftest()
