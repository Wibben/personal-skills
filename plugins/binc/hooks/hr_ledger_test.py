#!/usr/bin/env python3
"""Self-test of hr_ledger.py, which `python3 plugins/binc/hooks/hr_ledger.py --selftest` runs."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from hr_ledger import HrLedgerParams, HrLedger  # noqa: E402
import hr  # noqa: E402
from binc_state import state_dir  # noqa: E402


def selftest() -> None:
    import contextlib
    import io
    import re
    from datetime import datetime, timedelta, timezone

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

        failed: list[str] = []

        def run_case(case) -> None:  # noqa: ANN001
            """Run one case. Report its failure, and go on with the next case."""
            try:
                case()
            except (Exception, SystemExit) as error:  # noqa: BLE001  # report each failing case, then fail once
                failed.append(case.__name__)
                detail = str(error) if isinstance(error, AssertionError) else f"{type(error).__name__}: {error}"
                print(f"hr_ledger: FAIL {case.__name__}: {detail}", file=sys.stderr)

        def stop_tokens_case() -> None:
            # Step 3a: a transcript line with no timestamp counts after the SubagentStart, and gives wall_s 0.
            assert stop["tokens"] == {"input": 2, "cache_write": 4, "cache_read": 6, "output": 8, "model": "m",
                                      "wall_s": 0}, f"the SubagentStop line has no wall_s 0: {stop}"

        run_case(stop_tokens_case)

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

        def last_line() -> dict:
            return json.loads(ledger.read_text().splitlines()[-1])

        def stamp(when: datetime) -> str:
            """Write a time as a transcript does: milliseconds and a Z."""
            return when.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.") + f"{when.microsecond // 1000:03d}Z"

        def write_transcript(path: Path, lines: list[tuple[datetime, str, tuple[int, ...]]]) -> None:
            path.write_text("".join(json.dumps({"timestamp": stamp(when), "message": {
                "id": message_id, "model": "m", "usage": dict(zip(hr.TOKEN_KEYS.values(), numbers))}}) + "\n"
                for when, message_id, numbers in lines))

        def one_run_case() -> None:
            # Step 3a: a SubagentStop line holds the tokens and the time of the run after the last SubagentStart.
            earlier = datetime.now(timezone.utc) - timedelta(hours=2)
            with open(ledger, "a") as out:
                out.write(json.dumps({"event_timestamp": earlier.isoformat(timespec="seconds"),
                                      "event": "SubagentStart", "agent_id": "a3", "agent_type": "general-purpose",
                                      "worker": None}) + "\n")
            send(hook_event_name="SubagentStart", agent_id="a3", agent_type="general-purpose")
            started = datetime.fromisoformat(last_line()["event_timestamp"])
            hour = timedelta(hours=1)
            resumed = base / "agent-a3.jsonl"
            write_transcript(resumed, [(started - 1.5 * hour, "r1", (1000, 1000, 1000, 1000)),
                                       (started - hour, "r2", (1000, 1000, 1000, 1000)),
                                       (started + hour, "r3", (10, 20, 30, 40)),
                                       (started + hour + timedelta(seconds=45), "r4", (100, 200, 300, 400))])
            send(hook_event_name="SubagentStop", agent_id="a3", agent_type="general-purpose",
                 agent_transcript_path=str(resumed))
            tokens = last_line()["tokens"]
            assert tokens == {"input": 110, "cache_write": 220, "cache_read": 330, "output": 440, "model": "m",
                              "wall_s": 45}, \
                f"the SubagentStop line does not hold only the run after the last SubagentStart: {tokens}"

            # With no SubagentStart of the agent in the ledger, the sum covers the whole transcript.
            whole = base / "agent-a9.jsonl"
            write_transcript(whole, [(started - hour, "w1", (1, 2, 3, 4)),
                                     (started - hour + timedelta(seconds=20), "w2", (1, 2, 3, 4))])
            send(hook_event_name="SubagentStop", agent_id="a9", agent_type="general-purpose",
                 agent_transcript_path=str(whole))
            tokens = last_line()["tokens"]
            assert tokens == {"input": 2, "cache_write": 4, "cache_read": 6, "output": 8, "model": "m",
                              "wall_s": 20}, \
                f"an agent with no SubagentStart does not get the whole transcript: {tokens}"

        def read_paths_case() -> None:
            # Step 3a: a Read, a Grep, or a Glob records read_paths, and keeps paths empty.
            send(hook_event_name="PostToolUse", agent_id="a1", agent_type="general-purpose", tool_name="Read",
                 tool_input={"file_path": "x.py"}, tool_response={})
            read = last_line()
            assert read.get("read_paths") == [str(repo / "x.py")] and read["paths"] == [], \
                f"a Read of x.py does not give read_paths [{repo / 'x.py'}] and empty paths: {read}"
            for tool in ("Grep", "Glob"):
                send(hook_event_name="PostToolUse", agent_id="a1", agent_type="general-purpose", tool_name=tool,
                     tool_input={"pattern": "x", "path": "src"}, tool_response={})
                found = last_line()
                assert found.get("read_paths") == [str(repo / "src")] and found["paths"] == [], \
                    f"a {tool} of src does not give read_paths [{repo / 'src'}] and empty paths: {found}"
            send(hook_event_name="PostToolUse", agent_id="a2", agent_type="binc:machinist", tool_name="Read",
                 tool_input={"file_path": "notes.md"}, tool_response={})
            bound = last_line()
            assert bound.get("read_paths") == [str(repo / "notes.md")] and not bound.get("outside"), \
                f"a bound worker's Read outside its paths gives no read_paths, or counts as outside: {bound}"

        def call_case() -> None:
            # Step 3b: each tool line names its call. Equal calls give one call, and other calls another.
            def call_of(tool: str, tool_input: dict, failure: bool = False) -> str | None:
                send(hook_event_name="PostToolUseFailure" if failure else "PostToolUse", agent_id="a1",
                     agent_type="general-purpose", tool_name=tool, tool_input=tool_input, tool_response={},
                     **({"error": "Exit code 1"} if failure else {}))
                return last_line().get("call")

            calls = [call_of("Read", {"file_path": path}) for path in ("x.py", "x.py", "y.py")]
            assert calls[0] and re.fullmatch(r"[0-9a-f]{12}", calls[0]), \
                f"a Read line has no call of 12 hex digits: {calls}"
            assert calls[0] == calls[1] and calls[2] != calls[0], \
                f"two equal Reads do not give one call, or a Read of y.py gives the same call: {calls}"
            failure = call_of("Bash", {"command": "false"}, failure=True)
            assert failure and re.fullmatch(r"[0-9a-f]{12}", failure), \
                f"a PostToolUseFailure line has no call: {failure}"
            long = "d" * 250
            assert call_of("Read", {"file_path": f"{long}/a.py"}) != call_of("Read", {"file_path": f"{long}/b.py"}), \
                "two Reads of long paths that differ after 200 characters give one call"
            assert call_of("Grep", {"path": "src"}) != call_of("Glob", {"path": "src"}), \
                "a Grep and a Glob with the same input give one call"
            ordered = call_of("Read", {"file_path": "x.py", "limit": 5})
            assert ordered == call_of("Read", {"limit": 5, "file_path": "x.py"}), \
                "one Read input with its keys in another order gives another call"

        def unbound_denial_case() -> None:
            # Step 8e: a binc agent that no binding claims, such as a Chief Inspector, runs `git clean -n`.
            # The guard denies it, and the last ScopeDenied line of the session's ledger has no worker.
            sys.path.insert(0, str(Path(__file__).resolve().parent))
            from scope_guard import ScopeGuard, ScopeGuardParams

            inspector = {"agent_id": "c1", "agent_type": "binc:chief-inspector"}
            send(hook_event_name="SubagentStart", **inspector)
            started = last_line()
            assert started["event"] == "SubagentStart" and started["worker"] is None, \
                f"the SubagentStart line of an unbound Chief Inspector has a worker: {started}"
            clean = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": "git clean -n"},
                     **inspector}
            denial = ScopeGuard(ScopeGuardParams(event={"session_id": "s1", "cwd": str(repo), **clean})).decide()
            send(**clean)
            assert denial and denial["hookSpecificOutput"]["permissionDecision"] == "deny", \
                f"the guard allowed git clean -n of an unbound binc:chief-inspector agent: {denial}"
            denied = [json.loads(line) for line in ledger.read_text().splitlines() if "ScopeDenied" in line]
            last = denied[-1] if denied else {}
            assert last.get("worker", "missing") is None and last.get("unsafe") == ["git clean"] \
                and last.get("agent_type") == "binc:chief-inspector", \
                f"the last ScopeDenied line is not the Chief Inspector's, with worker null and unsafe ['git clean']: " \
                f"{last}"
            assert (state / "ledger" / "current").read_text().strip() == "s1", "ledger/current does not name s1"
            printed = io.StringIO()
            with contextlib.redirect_stdout(printed):
                hr.Hr(hr.HrParams(state=state, session="s1")).watch(follow=False)
            assert not [line for line in printed.getvalue().splitlines() if " None " in line], \
                f"the watch prints a line for a denial with no worker: {printed.getvalue()}"

        def instance_ledger_case() -> None:
            # Step 10b: an event of a session that uses a secondary instance goes to the ledger of that instance.
            from binc_state import use_instance

            before = ledger.read_text()
            review, _ = use_instance(repo, "s2", "review")
            assert review != state, f"use_instance gives the primary folder {review}"
            send(session_id="s2", hook_event_name="SubagentStart", agent_id="r1", agent_type="general-purpose")
            own = review / "ledger" / "s2.jsonl"
            lines = [json.loads(line) for line in own.read_text().splitlines()] if own.is_file() else []
            assert [(r.get("event"), r.get("agent_id")) for r in lines] == [("SubagentStart", "r1")], \
                f"ledger/s2.jsonl of the review instance does not hold the one SubagentStart line of r1: {lines}"
            assert not (state / "ledger" / "s2.jsonl").exists(), "the primary folder got a ledger/s2.jsonl"
            assert ledger.read_text() == before, "the s1 ledger of the primary folder changed"

            # A bound worker of the instance: its SubagentStart claims the binding of the instance, not the
            # open binc:machinist binding of the primary folder.
            open_before = [b["worker"] for b in hr.load_bindings(state) if b["agent_id"] is None]
            builder = hr.Hr(hr.HrParams(state=review, session="s2"))
            worker = builder.hire("machinist")
            builder.bind(str(worker), "binc:machinist", ["lib/**"])
            send(session_id="s2", hook_event_name="SubagentStart", agent_id="r2", agent_type="binc:machinist")
            last = json.loads(own.read_text().splitlines()[-1])
            assert last.get("agent_id") == "r2" and last.get("worker") == str(worker), \
                f"the SubagentStart line of r2 does not name the worker of the review instance: {last}"
            open_after = [b["worker"] for b in hr.load_bindings(state) if b["agent_id"] is None]
            assert open_after == open_before, \
                f"r2 of session s2 claimed a binding of the primary folder: open {open_before} became {open_after}"

        for case in (one_run_case, read_paths_case, call_case, unbound_denial_case, instance_ledger_case):
            run_case(case)
    if failed:
        sys.exit(f"hr_ledger: selftest failed: {', '.join(failed)}")
    print("hr_ledger: selftest passed")


if __name__ == "__main__":
    selftest()
