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
from test_support import case_commit, case_git, case_init, case_last_record, end_selftest, run_cases  # noqa: E402
import hr  # noqa: E402
from binc_state import state_dir  # noqa: E402


def selftest() -> None:
    import re
    from datetime import datetime, timedelta, timezone

    with tempfile.TemporaryDirectory() as temp:
        base = Path(temp).resolve()
        os.environ["BINC_HOME"] = str(base / "home")
        # No event reads a real transcript of Claude Code.
        os.environ["CLAUDE_CONFIG_DIR"] = str(base / "claude-config")
        repo = case_init(base / "repo")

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
        stop = case_last_record(ledger)

        def stop_tokens_case() -> None:
            # A transcript line with no timestamp counts after the SubagentStart, and gives wall_s 0.
            assert stop["tokens"] == {"input": 2, "cache_write": 4, "cache_read": 6, "output": 8, "model": "m",
                                      "wall_s": 0}, f"the SubagentStop line has no wall_s 0: {stop}"

        failed = run_cases("hr_ledger", (stop_tokens_case,))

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
        last = case_last_record(ledger)
        assert last["worker"] == str(worker), last

        boss = hr.Hr(hr.HrParams(state=state, session="s1"))
        waiting = boss.hire("machinist")
        boss.bind(str(waiting), "binc:machinist", ["docs/**"])
        send(hook_event_name="SubagentStart", agent_id="a2", agent_type="binc:machinist")
        resumed = case_last_record(ledger)
        assert resumed["worker"] == str(worker), f"a resumed agent took another binding: {resumed}"
        assert hr.binding_for_agent(state, "a2")["paths"] == ["src/**"], "the resumed agent lost its paths"
        assert next(b for b in hr.load_bindings(state) if b["worker"] == str(waiting))["agent_id"] is None, \
            "the waiting binding was claimed"
        assert last["paths"] == [str(repo / "notes.md"), str(repo / "src" / "a.py")], last
        assert last["outside"] == [str(repo / "notes.md")], last

        (repo / "src" / "test_a.py").write_text("def test_a():\n    assert True\n")
        case_commit(repo, "x", {})
        rm = {**bash, "tool_input": {"command": "rm src/test_a.py"}}
        send(hook_event_name="PreToolUse", **rm)
        (repo / "src" / "test_a.py").unlink()
        send(hook_event_name="PostToolUse", tool_response={}, **rm)
        last = case_last_record(ledger)
        assert last.get("tests") == [str(repo / "src" / "test_a.py")], last

        def last_line() -> dict:
            return case_last_record(ledger)

        def stamp(when: datetime) -> str:
            """Write a time as a transcript does: milliseconds and a Z."""
            return when.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.") + f"{when.microsecond // 1000:03d}Z"

        def write_transcript(path: Path, lines: list[tuple[datetime, str, tuple[int, ...]]]) -> None:
            path.write_text("".join(json.dumps({"timestamp": stamp(when), "message": {
                "id": message_id, "model": "m", "usage": dict(zip(hr.TOKEN_KEYS.values(), numbers))}}) + "\n"
                for when, message_id, numbers in lines))

        def one_run_case() -> None:
            # A SubagentStop line holds the tokens and the time of the run after the last SubagentStart.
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
            # A Read, a Grep, or a Glob records read_paths, and keeps paths empty.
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
            # Each tool line names its call. Equal calls give one call, and other calls another.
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
            # A binc agent that no binding claims, such as a Chief Inspector, starts. Its SubagentStart
            # line has no worker, and ledger/current names the session.
            inspector = {"agent_id": "c1", "agent_type": "binc:chief-inspector"}
            send(hook_event_name="SubagentStart", **inspector)
            started = last_line()
            assert started["event"] == "SubagentStart" and started["worker"] is None, \
                f"the SubagentStart line of an unbound Chief Inspector has a worker: {started}"
            assert (state / "ledger" / "current").read_text().strip() == "s1", "ledger/current does not name s1"

        def instance_ledger_case() -> None:
            # An event of a session that uses a secondary instance goes to the ledger of that instance.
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
            last = case_last_record(own)
            assert last.get("agent_id") == "r2" and last.get("worker") == str(worker), \
                f"the SubagentStart line of r2 does not name the worker of the review instance: {last}"
            open_after = [b["worker"] for b in hr.load_bindings(state) if b["agent_id"] is None]
            assert open_after == open_before, \
                f"r2 of session s2 claimed a binding of the primary folder: open {open_before} became {open_after}"

        tree_a, tree_b = base / "tree-a", base / "tree-b"
        (tree_a / "src").mkdir(parents=True)
        (tree_a / "src" / "a.py").write_text("x = 1\n")
        case_init(tree_a)
        case_commit(tree_a, "x", {})
        case_git(tree_a, "worktree", "add", "-q", "--detach", str(tree_b))

        def binding_root_case() -> None:
            # binding_root gives the tree of the binding, or else the worktree root of the cwd.
            from hr_ledger import binding_root

            bound = {"worker": "w.md", "agent_type": "binc:machinist", "paths": ["src/**"], "agent_id": "x"}
            root = binding_root({**bound, "tree": str(tree_b)}, tree_a / "src")
            assert root is not None and Path(root) == tree_b, \
                f"binding_root of a binding with the tree {tree_b}, from the cwd {tree_a / 'src'}, gives {root}"
            root = binding_root(bound, tree_a / "src")
            assert root is not None and Path(root) == tree_a, \
                f"binding_root of a binding with no tree, from the cwd {tree_a / 'src'}, gives {root}, not {tree_a}"

        def tree_binding_case() -> None:
            # The cwd of the agent is tree A, and its binding has the tree B. The record of a Bash
            # command holds the changes in B, with outside from B. A change in A, also by another worker, is not in it.
            own = state_dir(tree_a)
            own_ledger = own / "ledger" / "s1.jsonl"
            boss = hr.Hr(hr.HrParams(state=own, session="s1"))
            worker = boss.hire("machinist")
            boss.bind(str(worker), "binc:machinist", ["src/**"], tree=tree_b)
            (tree_a / "src" / "dirty.py").write_text("x\n")

            def send_in(cwd: Path, **event: object) -> dict:
                HrLedger(HrLedgerParams(event={"session_id": "s1", "cwd": str(cwd), **event})).run()
                return case_last_record(own_ledger)

            agent = {"agent_id": "t1", "agent_type": "binc:machinist"}
            send_in(tree_a, hook_event_name="SubagentStart", **agent)

            def bash_in(cwd: Path, command: str, *changes: Path, other: dict | None = None) -> dict:
                """Send the PreToolUse and the PostToolUse of a Bash command that writes each file of changes."""
                event = {**(other or agent), "tool_name": "Bash", "tool_input": {"command": command}}
                send_in(cwd, hook_event_name="PreToolUse", **event)
                for path in changes:
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_text("x\n")
                return send_in(cwd, hook_event_name="PostToolUse", tool_response={}, **event)

            inside, other_worker = tree_b / "src" / "b.py", tree_a / "src" / "other.py"
            record = bash_in(tree_a, "touch src/b.py", inside, other_worker)
            assert record.get("worker") == str(worker), f"the record of the Bash command has no worker: {record}"
            assert record.get("paths") == [str(inside)], \
                f"a Bash command of a worker bound to the tree B changed {inside}, and in the same time another " \
                f"worker changed {other_worker} in A. The paths are not [{inside}]: {record}"
            assert not record.get("outside"), \
                f"a Bash change of {inside}, inside src/** of the tree B, has an entry in outside: {record}"
            notes = tree_b / "notes.md"
            record = bash_in(tree_a, "touch notes.md", notes)
            assert record.get("paths") == [str(notes)] and record.get("outside") == [str(notes)], \
                f"a Bash change of {notes}, outside src/** of the tree B, does not give paths and outside " \
                f"[{notes}]: {record}"

            edits = {tree_b / "src" / "e.py": None, tree_a / "src" / "e.py": [str(tree_a / "src" / "e.py")]}
            for path, outside in edits.items():
                record = send_in(tree_a, hook_event_name="PostToolUse", tool_name="Edit", tool_response={},
                                 tool_input={"file_path": str(path)}, **agent)
                assert record.get("paths") == [str(path)] and (record.get("outside") or None) == outside, \
                    f"an Edit of {path} by a worker bound to src/** of the tree B does not give outside {outside}: " \
                    f"{record}"

            # A binding with no tree uses the worktree root of the cwd, also from a subfolder.
            plain = boss.hire("machinist")
            boss.bind(str(plain), "binc:machinist", ["src/**"])
            second = {"agent_id": "t2", "agent_type": "binc:machinist"}
            send_in(tree_a / "src", hook_event_name="SubagentStart", **second)
            changed = tree_a / "src" / "c.py"
            record = bash_in(tree_a / "src", "touch c.py", changed, other=second)
            assert record.get("worker") == str(plain) and record.get("paths") == [str(changed)] \
                and not record.get("outside"), \
                f"a Bash change of {changed} by a worker bound to src/** with no tree, from the cwd " \
                f"{tree_a / 'src'}, does not give paths [{changed}] and no outside: {record}"

        def stop_usage_case() -> None:
            # A Stop event of the main session writes one SessionUsage line for the Chief Engineer.
            # A Stop event of a subagent, or of a project with no Chief Engineer, writes no line.
            plain, own = base / "stop-plain", base / "stop-own"
            for folder in (plain, own):
                case_init(folder)
            day, second = datetime(2026, 6, 1, 9, 0, tzinfo=timezone.utc), timedelta(seconds=1)
            messages = [(day, "u1", (1, 2, 3, 4)), (day + 10 * second, "u2", (10, 20, 30, 40))]
            main = base / "stop-main.jsonl"
            write_transcript(main, messages)
            stop = {"session_id": "s7", "hook_event_name": "Stop", "transcript_path": str(main)}

            send(cwd=str(plain), **stop)
            plain_state = state_dir(plain)
            made = sorted(plain_state.rglob("*")) if plain_state.exists() else []
            assert not (plain_state / "ledger" / "s7.jsonl").exists() and made == [], \
                f"a Stop event in a project with no Chief Engineer writes the files {made}"

            own_state = state_dir(own)
            chief = hr.Hr(hr.HrParams(state=own_state)).chief_engineer()
            own_ledger = own_state / "ledger" / "s7.jsonl"

            def own_lines() -> list[dict]:
                return [json.loads(line) for line in own_ledger.read_text().splitlines()] \
                    if own_ledger.is_file() else []

            def usage_line(until: datetime, numbers: tuple[int, ...]) -> dict:
                return {"event": "SessionUsage", "worker": str(chief),
                        "tokens": [{**dict(zip(hr.TOKEN_KEYS, numbers)), "model": "m"}], "until": stamp(until)}

            send(cwd=str(own), **stop)
            lines = [{key: value for key, value in line.items() if key != "event_timestamp"} for line in own_lines()]
            expected = usage_line(day + 10 * second, (11, 22, 33, 44))
            assert lines == [expected], \
                f"a Stop event of the main session does not write the one line {expected}: {lines}"
            send(cwd=str(own), **stop)
            assert len(own_lines()) == 1, f"a second Stop event with no new message writes a line: {own_lines()}"

            write_transcript(main, messages + [(day + 20 * second, "u3", (100, 200, 300, 400))])
            before = own_ledger.read_text()
            send(cwd=str(own), agent_id="a1", agent_type="general-purpose", **stop)
            assert own_ledger.read_text() == before, \
                f"a Stop event with an agent_id writes a line: {own_lines()[len(before.splitlines()):]}"
            send(cwd=str(own), session_id="s7", hook_event_name="SubagentStop", agent_id="a1",
                 agent_type="general-purpose", agent_transcript_path=str(main))
            usage = [line for line in own_lines() if line.get("event") == "SessionUsage"]
            assert len(usage) == 1, f"a SubagentStop event writes a SessionUsage line: {usage}"

            hook = Path(__file__).resolve().with_name("hr_ledger.py")
            missing = {**stop, "cwd": str(own), "transcript_path": str(base / "stop-missing.jsonl")}
            before = own_ledger.read_text()
            result = subprocess.run([sys.executable, "-I", str(hook)], input=json.dumps(missing),
                                    capture_output=True, text=True, timeout=60)
            assert result.returncode == 0 and "Traceback" not in result.stderr \
                and own_ledger.read_text() == before, \
                f"the hook run for a Stop event with no transcript file does not exit 0 with no line: exit " \
                f"{result.returncode}, stderr {result.stderr!r}, lines {own_lines()[len(before.splitlines()):]}"

            send(cwd=str(own), **stop)
            usage = [{key: value for key, value in line.items() if key != "event_timestamp"}
                     for line in own_lines() if line.get("event") == "SessionUsage"]
            expected = usage_line(day + 20 * second, (100, 200, 300, 400))
            assert usage[1:] == [expected], \
                f"the next Stop event of the main session does not write the line of u3 only, {expected}: {usage}"

        def rename_paths_case() -> None:
            # dirty_files gives the new path and the old path of a rename in each status column. The
            # old path has no size and no time, as a deleted file.
            from hr_ledger import dirty_files

            tree = case_init(base / "rename-paths")
            case_git(tree, "config", "status.renames", "true")
            case_commit(tree, "Base", {"index-old.txt": "one\ntwo\nthree\nfour\n",
                                       "work-old.txt": "five\nsix\nseven\neight\n"})
            case_git(tree, "mv", "index-old.txt", "index-new.txt")
            (tree / "work-old.txt").rename(tree / "work-new.txt")
            case_git(tree, "add", "-N", "work-new.txt")
            status = case_git(tree, "status", "--porcelain=v1").splitlines()
            assert "R  index-old.txt -> index-new.txt" in status and " R work-old.txt -> work-new.txt" in status, \
                f"the fixture has no rename in the index and in the worktree: {status}"
            files = dirty_files(tree)
            expected = {str(tree / name) for name in ("index-new.txt", "index-old.txt", "work-new.txt",
                                                      "work-old.txt")}
            assert set(files) == expected, \
                f"dirty_files of a tree with a rename in the index and one in the worktree gives the paths " \
                f"{sorted(files)}, not {sorted(expected)}. git status: {status}"
            for name in ("index-new.txt", "work-new.txt"):
                stat = (tree / name).stat()
                assert files[str(tree / name)] == [stat.st_size, stat.st_mtime_ns], \
                    f"dirty_files gives {files[str(tree / name)]} for the new path {name}, not its size and time"
            for name in ("index-old.txt", "work-old.txt"):
                assert files[str(tree / name)] is None, \
                    f"dirty_files gives {files[str(tree / name)]} for the old path {name}, not None"

        def no_git_paths_case() -> None:
            # Outside git, dirty_files gives an empty map and raises nothing, so the hook does not fail.
            from hr_ledger import dirty_files

            outside = base / "no-git-paths"
            outside.mkdir()
            (outside / "a.txt").write_text("x\n")
            probe = subprocess.run(["git", "-C", str(outside), "rev-parse", "--git-dir"], capture_output=True,
                                   text=True)
            assert probe.returncode != 0, f"the folder {outside} is inside a git repository: {probe.stdout!r}"
            for folder in (outside, base / "no-such-folder"):
                files = dirty_files(folder)
                assert files == {}, f"dirty_files of {folder}, outside git, gives {files}, not {{}}"

        failed += run_cases("hr_ledger", (one_run_case, read_paths_case, call_case, unbound_denial_case,
                                          instance_ledger_case, binding_root_case, tree_binding_case, stop_usage_case,
                                          rename_paths_case, no_git_paths_case))
    end_selftest("hr_ledger", failed)


if __name__ == "__main__":
    selftest()
