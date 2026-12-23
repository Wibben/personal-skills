#!/usr/bin/env python3
"""Self-test of hr.py, which `binc hr --selftest` runs."""

from __future__ import annotations

import contextlib
import io
import json
import os
import random
import re
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

sys.path.insert(0, str(Path(__file__).resolve().parent))
from hr import (  # noqa: E402
    PLUGIN_DIR, NAMES, STANDING_NOTES_LINES, LESSONS_LIMIT, PROJECT_FACTS, STRIKE_LIMIT, TOKEN_KEYS, CORRECTIONS,
    MESSAGES, now_timestamp, append_ledger, load_bindings, claim_binding, binding_for_agent, take_inbox,
    format_message, parse_message, outside_scope, is_test_file, test_markers, sum_transcript_usage, Personnel,
    HrParams, Hr, Watcher, policy_path,
)
import hr as script_module  # noqa: E402
from binc_state import state_dir  # noqa: E402


def selftest() -> None:
    failed: list[str] = []

    def run_case(case, *args: object) -> None:
        """Run one case. Report its failure, and go on with the next case."""
        try:
            case(*args)
        except (Exception, SystemExit) as error:  # noqa: BLE001  # report each failing case, then fail once
            failed.append(case.__name__)
            detail = str(error) if isinstance(error, AssertionError) else f"{type(error).__name__}: {error}"
            print(f"hr: FAIL {case.__name__}: {detail}", file=sys.stderr)

    with tempfile.TemporaryDirectory() as temp:
        os.environ["BINC_HOME"] = temp
        # Stage 10: no case reads a real transcript of Claude Code.
        os.environ["CLAUDE_CONFIG_DIR"] = str(Path(temp) / "claude-config")
        hr = Hr(HrParams(state=Path(temp) / "demo-000000", session="s1"))
        first, second = hr.hire("machinist"), hr.hire("machinist")
        assert first != second and first.is_file(), (first, second)
        with swapped(NAMES=(first.stem.split("-")[-1], "Zed", "Yan"), SPECIAL_NAMES={}):
            hr.fire(str(first))
            third = hr.hire("machinist")
        assert third.stem.endswith("Zed") or third.stem.endswith("Yan"), f"{third} reuses a fired name"

        hr.bind(str(second), "binc:machinist", ["src/**"])
        assert claim_binding(hr.state, "agent-a", "binc:machinist")["worker"] == str(second)
        hr.bind(str(third), "binc:machinist", ["docs/**"])
        assert claim_binding(hr.state, "agent-b", "binc:machinist")["worker"] == str(third)
        assert binding_for_agent(hr.state, "agent-a")["worker"] == str(second)
        assert claim_binding(hr.state, "agent-c", "binc:machinist") is None

        root = Path("/repo")
        assert outside_scope(["/repo/src/a/b.py", "/repo/docs/x.md"], ["src/**"], root) == ["/repo/docs/x.md"]
        assert outside_scope(["/repo/src/b.py"], ["src/*.py"], root) == []
        assert outside_scope(["/repo/src/a/b.py"], ["src/*.py"], root) == ["/repo/src/a/b.py"]
        assert outside_scope(["/state/h/x.md"], ["/state/h/*.md"], root) == []

        assert is_test_file("src/test_stats.py") and is_test_file("tests/data.json") and is_test_file("a/b.spec.ts")
        assert not is_test_file("src/stats.py") and not is_test_file("src/contest.py")
        assert test_markers("def test_a():\n    assert x\n    assert y\n") == 3

        def report_review_case() -> None:
            task = {"did": "d", "learned": "keep the build warm", "blockers": "", "past_plan": [],
                    "metrics": {"green_first_try": [1, 1]},
                    "tokens": {"input": 5, "cache_write": 1, "cache_read": 2, "output": 3, "model": "m"}}
            hr.period("start", "plan-1")
            try:
                for _ in range(2):
                    hr.report(str(second), json.dumps(task))
                person = Personnel.load(second)
                assert person.tokens == {"input": 10, "cache_write": 2, "cache_read": 4, "output": 6}, person.tokens
                assert person.log[0]["period"] == "plan-1"
                assert f"- **Policy:** {policy_path(PLUGIN_DIR)}" in second.read_text(), \
                    "the file does not name the policy"
                lines = hr.review("machinist", None)
                assert any(line.startswith(f"NOT JUDGED {second} green_first_try: 2 of 3") for line in lines), lines
                hr.report(str(second), json.dumps({**task, "metrics": {"green_first_try": [0, 1]}}))
                lines = hr.review("machinist", None)
                assert any(line.startswith(f"PASS {second} green_first_try 0.67") for line in lines), lines
                assert "- keep the build warm" in hr.lessons_path("machinist").read_text()
            finally:
                hr.period("end", None)

        run_case(report_review_case)

        def chief_engineer_case() -> None:
            chief = hr.chief_engineer()
            assert chief == hr.chief_engineer(), "a second call named another Chief Engineer"
            # Step 4a: the Chief Engineer's name comes from its name bank, not only from NAMES.
            assert chief.parent.name == "office", chief
            assert any(worker_name(chief) in group for group in hr.name_bank("chief-engineer")), \
                f"{chief} has a name that is in no group of name_bank('chief-engineer')"
            assert chief not in hr.worker_files("machinist"), "the Chief Engineer counts as a Machinist"

        run_case(chief_engineer_case)

        def tokens_case() -> None:
            # Step 3a: the tokens of a label hold wall_s. A transcript with no timestamp gives 0.
            run = Path(temp) / "run"
            run.mkdir()
            (run / "journal.jsonl").write_text(
                json.dumps({"type": "started", "agentId": "x1", "label": "Inspector: logic"}) + "\n"
                + json.dumps({"type": "started", "agentId": "x2", "label": "Chief Inspector"}) + "\n")
            for agent, numbers in (("x1", (1, 2, 3, 4)), ("x2", (10, 20, 30, 40))):
                usage = dict(zip(TOKEN_KEYS.values(), numbers))
                lines_out = [{"message": {"id": f"{agent}-m1", "model": "m", "usage": usage}},
                             {"message": {"id": f"{agent}-m1", "model": "m", "usage": usage}},
                             {"message": {"id": f"{agent}-m2", "model": "m", "usage": usage}}]
                (run / f"agent-{agent}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in lines_out))
            totals = hr.tokens(run)
            assert totals["Inspector: logic"] == {"input": 2, "cache_write": 4, "cache_read": 6, "output": 8,
                                                  "model": "m", "wall_s": 0}, \
                f"a transcript with no timestamp does not give wall_s 0: {totals}"
            assert totals["Chief Inspector"]["output"] == 80, totals

        run_case(tokens_case)
        for case in (lessons_test, fire_test, escaped_test, wall_time_test, time_test, agent_id_test,
                     restart_test, restart_cli_test,
                     numeral_test, name_bank_test, both_lists_test, draw_order_test, architect_draw_test,
                     chief_name_test, theme_names_test, theme_cli_test, special_rate_test,
                     roster_test, fire_reason_test, review_all_test, zero_total_test, restaff_test,
                     restaff_refusal_test, running_test,
                     directives_test, directive_command_test, correction_test, state_folder_cli_test,
                     correction_message_test, message_cli_test, message_check_cli_test, take_inbox_test,
                     send_cli_test, send_limit_test, remap_test, remap_cli_test, ledger_tokens_test,
                     ledger_unbound_test, bind_space_test, bind_tree_test, bind_tree_cli_test, policy_path_test,
                     forgive_test,
                     reset_test, reset_missing_test,
                     reset_unbound_tree_test, report_whole_test, report_fault_test, report_type_test,
                     log_file_test, report_chars_test, past_plan_test, bad_past_plan_test,
                     other_role_past_plan_test, fact_past_plan_test, missing_worker_past_plan_test,
                     item_text_past_plan_test, report_metric_type_test, drop_lesson_test, no_lessons_drop_test,
                     compact_period_end_test, compact_logs_test, compact_no_period_test, compact_bad_metric_test,
                     transcript_runs_test, session_usage_test, period_usage_test, ledger_partial_test,
                     period_next_test, transcript_partial_test):
            run_case(case, Path(temp))
        for case in (stall_window_case, stall_line_case, stall_distinct_case, stall_repeat_case,
                     stall_newest_case, special_data_case, architect_stall_case, architect_glob_case,
                     message_table_case, message_format_case, message_round_trip_case, message_parse_case,
                     delivered_watch_case, test_of_test_case, strike_limit_case, unsafe_data_case,
                     forgive_zero_case, reset_idle_case, period_fail_case, marker_method_test):
            run_case(case)
    if failed:
        sys.exit(f"hr: selftest failed: {', '.join(failed)}")
    print("hr: selftest passed")


def transcript_line(when: str | None, message_id: str | None) -> str:
    """Return one transcript line: a message with usage 1, 2, 3, 4, or a user line when message_id is None."""
    record: dict = {} if when is None else {"timestamp": when}
    if message_id is None:
        record.update(type="user", message={"role": "user", "content": "x"})
    else:
        record["message"] = {"id": message_id, "model": "m", "usage": dict(zip(TOKEN_KEYS.values(), (1, 2, 3, 4)))}
    return json.dumps(record) + "\n"


def wall_time_test(base: Path) -> None:
    """Step 3a: wall_s is the time from the first to the last timestamp of a transcript, in whole seconds."""
    one = base / "wall-one.jsonl"
    one.write_text(transcript_line("2026-12-18T09:11:38.430Z", None)
                   + transcript_line("2026-12-18T09:12:08.430Z", "m1")
                   + transcript_line("2026-12-18T09:13:08.430Z", "m2"))
    usage = sum_transcript_usage(one)
    assert usage.get("wall_s") == 90, f"timestamps from 09:11:38 to 09:13:08 do not give wall_s 90: {usage}"
    assert (usage["input"], usage["output"]) == (2, 8), f"the timestamps changed the token sums: {usage}"

    run = base / "wall-run"
    run.mkdir()
    (run / "journal.jsonl").write_text(
        json.dumps({"type": "started", "agentId": "y1", "label": "Machinist"}) + "\n"
        + json.dumps({"type": "started", "agentId": "y2", "label": "Machinist"}) + "\n")
    (run / "agent-y1.jsonl").write_text(transcript_line("2026-12-18T10:00:00.000Z", "y1-m1")
                                        + transcript_line("2026-12-18T10:00:30.000Z", "y1-m2"))
    (run / "agent-y2.jsonl").write_text(transcript_line("2026-12-18T11:00:00.000Z", "y2-m1")
                                        + transcript_line("2026-12-18T11:01:00.000Z", "y2-m2"))
    totals = hr_for(base, "wall-000000").tokens(run)
    assert totals["Machinist"].get("wall_s") == 90, \
        f"binc hr tokens does not add the wall_s of each agent of a label (30 + 60): {totals}"
    assert totals["Machinist"]["input"] == 4, totals


def hr_for(base: Path, folder: str) -> Hr:
    return Hr(HrParams(state=base / folder))


def time_test(base: Path) -> None:
    """Step 3a: the personnel file holds the total time, and review prints the time of each task."""
    hr = hr_for(base, "time-000000")
    tokens = {"input": 1, "cache_write": 0, "cache_read": 0, "output": 1, "model": "m"}
    task = {"did": "d", "learned": "", "blockers": ""}
    worker = hr.hire("toolmaker")
    for wall_s in (30, 60):
        hr.report(str(worker), json.dumps({**task, "tokens": {**tokens, "wall_s": wall_s}}))
    header = worker.read_text().split("## Standing notes", 1)[0].splitlines()
    assert "- **Time:** 90 s" in header, f"two tasks of 30 s and 60 s give no header line '- **Time:** 90 s': {header}"
    lines = [line for line in hr.review("toolmaker", None) if line.strip().startswith(f"tokens {worker} ")]
    assert len(lines) == 2 and lines[0].endswith(", wall_s 30") and lines[1].endswith(", wall_s 60"), \
        f"review does not end the task lines with ', wall_s 30' and ', wall_s 60': {lines}"

    # A personnel file with no Time line parses as 0 s.
    legacy = hr.hire("toolmaker")
    legacy.write_text("".join(line for line in legacy.read_text().splitlines(keepends=True)
                              if not line.startswith("- **Time:**")))
    hr.report(str(legacy), json.dumps({**task, "tokens": {**tokens, "wall_s": 30}}))
    hr.report(str(legacy), json.dumps(task))
    assert "- **Time:** 30 s" in legacy.read_text().splitlines(), \
        f"a file with no Time line and one task of 30 s has no line '- **Time:** 30 s':\n{legacy.read_text()}"


def agent_id_test(base: Path) -> None:
    """Step 3a: a report can name its agent, and the log keeps the agent ID."""
    hr = hr_for(base, "agent-id-000000")
    worker = hr.hire("machinist")
    errors = io.StringIO()
    try:
        with contextlib.redirect_stderr(errors):
            hr.report(str(worker), json.dumps({"did": "d", "learned": "", "blockers": "", "past_plan": [],
                                               "agent_id": "a7f3"}))
    except SystemExit:
        raise AssertionError(f"binc hr report refused the agent_id key: {errors.getvalue().strip()}") from None
    entry = Personnel.load(worker).log[-1]
    assert entry.get("agent_id") == "a7f3", f"the log entry does not keep agent_id: {entry}"


LEDGER_PAST = "2020-01-01T00:00:00+00:00"


def ledger_future(second: int) -> str:
    """Return a ledger time of the year 2099, which is after each record of the self-test."""
    return f"2099-01-01T00:00:{second:02d}+00:00"


def stop_line(when: str, worker: str | None, agent_id: str, tokens: dict | None) -> dict:
    """Return a SubagentStop ledger line with a fixed time."""
    return {"event_timestamp": when, "event": "SubagentStop", "agent_id": agent_id, "worker": worker,
            "tokens": tokens}


def usage(numbers: tuple[int, ...], model: str, wall_s: int | None = None) -> dict:
    """Return the tokens of one run: the numbers in the order of TOKEN_KEYS, the model, and wall_s when given."""
    tokens = {**dict(zip(TOKEN_KEYS, numbers)), "model": model}
    return tokens if wall_s is None else {**tokens, "wall_s": wall_s}


def ledger_tokens_test(base: Path) -> None:
    """Step 2b: a report with no tokens gets the sum of the worker's stop lines after its last record."""
    hr = Hr(HrParams(state=base / "ledger-tokens-000000", session="s1"))
    worker, other, fresh = hr.hire("machinist"), hr.hire("machinist"), hr.hire("machinist")
    task = {"did": "d", "learned": "", "blockers": "", "past_plan": []}
    for line in (stop_line(LEDGER_PAST, str(worker), "agent-t0", usage((1000,) * 4, "m0", 1000)),
                 stop_line(ledger_future(1), str(worker), "agent-t1", usage((1, 2, 3, 4), "m1")),
                 stop_line(ledger_future(2), str(worker), "agent-t3", usage((10, 20, 30, 40), "m3", 60)),
                 stop_line(ledger_future(3), str(worker), "agent-t2", None),
                 stop_line(ledger_future(4), str(other), "agent-o1", usage((10 ** 6,) * 4, "mo", 10 ** 6)),
                 stop_line(LEDGER_PAST, str(fresh), "agent-f1", usage((7, 0, 0, 9), "mf", 5))):
        append_ledger(hr.state, "s1", line)
    given = usage((5, 6, 7, 8), "given", 30)
    hr.report(str(worker), json.dumps({**task, "tokens": given, "agent_id": "agent-given"}))
    entry = Personnel.load(worker).log[-1]
    assert (entry.get("tokens"), entry.get("agent_id")) == (given, "agent-given"), \
        f"a report with tokens and agent_id does not keep both as given: {entry}"
    # A stop line at the same second as the last record is not after it.
    append_ledger(hr.state, "s1", stop_line(entry["recorded_timestamp"], str(worker), "agent-same",
                                            usage((10 ** 4,) * 4, "same", 10 ** 4)))
    hr.report(str(worker), json.dumps(task))
    entry = Personnel.load(worker).log[-1]
    filled = usage((11, 22, 33, 44), "m3", 60)
    assert entry.get("tokens") == filled, \
        f"a report with no tokens does not get the sum of the worker's stop lines after its last record " \
        f"{filled}: {entry.get('tokens')}"
    assert entry.get("agent_id") == "agent-t2", \
        f"a report with no agent_id does not get the agent of the worker's last stop line, agent-t2: {entry}"
    person = Personnel.load(worker)
    assert (person.tokens, person.wall_s) == ({"input": 16, "cache_write": 28, "cache_read": 40, "output": 52}, 90), \
        f"the header does not add the given and the filled tokens and time: {person.tokens}, {person.wall_s} s"
    hr.report(str(fresh), json.dumps(task))
    tokens = Personnel.load(fresh).log[-1].get("tokens")
    assert tokens == usage((7, 0, 0, 9), "mf", 5), \
        f"a worker with an empty log does not get the tokens of its stop line of 2020: {tokens}"

    project, cli_hr = cli_project(base, "ledger-tokens-project")
    cli_worker = cli_hr.hire("machinist")
    line_tokens = usage((3, 1, 4, 1), "mc", 9)
    append_ledger(cli_hr.state, "s9", stop_line(ledger_future(1), str(cli_worker), "agent-c1", line_tokens))
    out = run_binc(project, "report", str(cli_worker), json.dumps(task))
    assert out.returncode == 0, f"binc hr report with no tokens exits {out.returncode}: {out.stderr.strip()}"
    tokens = Personnel.load(cli_worker).log[-1].get("tokens")
    assert tokens == line_tokens, \
        f"binc hr report with no tokens does not record the tokens of the stop line in ledger/current: {tokens}"


def ledger_unbound_test(base: Path) -> None:
    """Step 2b: a worker with no binding gets the tokens of the stop lines of the agent_id that its report gives."""
    hr = Hr(HrParams(state=base / "ledger-unbound-000000", session="s1"))
    named, unnamed = hr.hire("process-engineer"), hr.hire("process-engineer")
    line_tokens = usage((2, 7, 1, 8), "mu", 12)
    append_ledger(hr.state, "s1", stop_line(ledger_future(1), None, "agent-u1", line_tokens))
    task = {"did": "d", "learned": "", "blockers": ""}
    hr.report(str(named), json.dumps({**task, "agent_id": "agent-u1"}))
    tokens = Personnel.load(named).log[-1].get("tokens")
    assert tokens == line_tokens, \
        f"a report with agent_id agent-u1 and no tokens does not get the tokens of the stop line of agent-u1: {tokens}"
    hr.report(str(unnamed), json.dumps(task))
    entry = Personnel.load(unnamed).log[-1]
    assert entry.get("tokens") is None and "agent_id" not in entry, \
        f"a report with no agent_id gets the tokens or the agent of a stop line with no worker: {entry}"


def report_whole_test(base: Path) -> None:
    """Stage 3: a report with one bad fact records nothing. The same report with the fact fixed records all of it."""
    project, hr = cli_project(base, "report-whole-project")
    worker = hr.hire("machinist")
    claims = ["The build host is hw1.", "x" * 314, "The tests run with python3."]

    def report() -> subprocess.CompletedProcess:
        facts = [{"claim": claim, "source": {"ref": "README.md"}} for claim in claims]
        return run_binc(project, "report", str(worker),
                        json.dumps({"did": "d", "learned": "", "blockers": "", "past_plan": [], "facts": facts}))

    out = report()
    assert out.returncode == 1 and "fact 2" in out.stderr and "300" in out.stderr, \
        f"a report whose fact 2 has a claim of 314 characters exits {out.returncode} with no message that names " \
        f"fact 2 and the limit 300: {out.stderr.strip()[-300:]!r}"
    log = Personnel.load(worker).log
    assert log == [], f"a report with a bad fact 2 writes the task to the log: {log}"
    written = sorted(str(path.relative_to(hr.state)) for path in hr.state.rglob("facts.jsonl"))
    assert not written, f"a report with a bad fact 2 writes facts: {written}"
    text = json.dumps({"did": "d", "learned": "", "blockers": "", "past_plan": [],
                       "facts": [{"claim": "A claim.", "source": "README.md"}]})
    out = run_binc(project, "report", str(worker), text)
    assert out.returncode == 1 and "fact 1" in out.stderr, \
        f"a report whose fact 1 has a string source exits {out.returncode} with no message that names fact 1: " \
        f"{out.stderr.strip()[-300:]!r}"

    claims[1] = "y" * 300
    out = report()
    assert out.returncode == 0, \
        f"the same report with a claim of 300 characters exits {out.returncode}: {out.stderr.strip()[-300:]}"
    log = Personnel.load(worker).log
    assert len(log) == 1, f"the fixed report does not record one task: {len(log)} tasks"
    facts_file = hr.state / "consultants" / PROJECT_FACTS / "facts.jsonl"
    recorded = [json.loads(line).get("claim") for line in facts_file.read_text().splitlines()] \
        if facts_file.is_file() else []
    assert recorded == claims, \
        f"the fixed report does not record its three facts in {facts_file}: {[c[:30] for c in recorded]}"
    text = json.dumps({"did": "d", "learned": "", "blockers": "", "past_plan": [],
                       "facts": [{"claim": None, "source": {"ref": "README.md"}}]})
    out = run_binc(project, "report", str(worker), text)
    assert out.returncode == 1 and "fact 1" in out.stderr, \
        f"a report whose fact 1 has a null claim exits {out.returncode} with no message that names fact 1: " \
        f"{out.stderr.strip()[-300:]!r}"


def refused_report(project: Path, hr: Hr, worker: Path, facts: object, why: str, words: str) -> None:
    """Send a report with facts through `binc hr report`. It must exit 1 with words on stderr and record nothing."""
    out = run_binc(project, "report", str(worker),
                   json.dumps({"did": "d", "learned": "", "blockers": "", "past_plan": [], "facts": facts}))
    assert out.returncode == 1 and words in out.stderr and "Traceback" not in out.stderr, \
        f"a report with {why} exits {out.returncode} with no line {words!r}, or with a traceback: " \
        f"{out.stderr.strip()[-300:]!r}"
    log = Personnel.load(worker).log
    assert log == [], f"a report with {why} writes the task to the log: {log}"
    written = sorted(str(path.relative_to(hr.state)) for path in hr.state.rglob("facts.jsonl"))
    assert not written, f"a report with {why} writes facts: {written}"


def report_fault_test(base: Path) -> None:
    """Stage 3 QC: a report whose fact 2 has no source.ref or no seen date records nothing."""
    project, hr = cli_project(base, "report-fault-project")
    worker = hr.hire("machinist")
    good = {"claim": "The build host is hw1.", "source": {"ref": "README.md"}}
    for fault, why in (({"claim": "B.", "source": {"locator": "line 4"}}, "a fact 2 with no source.ref"),
                       ({"claim": "B.", "source": {"ref": ""}}, "a fact 2 with an empty source.ref"),
                       ({"claim": "B.", "source": {"ref": "README.md"}, "seen": ""}, "a fact 2 with no seen date"),
                       ({"claim": "B.", "source": {"ref": "README.md"}, "seen": None}, "a fact 2 with a null seen")):
        refused_report(project, hr, worker, [good, fault, good], why, "fact 2")


def report_type_test(base: Path) -> None:
    """Stage 3 QC: a fact that is not an object, or facts that are not a list, exit 1 with no traceback."""
    project, hr = cli_project(base, "report-type-project")
    worker = hr.hire("machinist")
    good = {"claim": "The build host is hw1.", "source": {"ref": "README.md"}}
    for fault in ("The tests run with python3.", 7, [good]):
        refused_report(project, hr, worker, [good, fault], f"the fact 2 {fault!r}, not an object",
                       "fact 2 of the report was refused")
    for facts in ("The tests run with python3.", good, 5):
        refused_report(project, hr, worker, facts, f"the facts {facts!r}, not a list", "facts must be a list")


def log_file(path: Path) -> Path:
    """Return the log file of a personnel file, by the name that hr/SKILL.md gives: <ROLE>-<Name>.log.jsonl."""
    return path.with_suffix(".log.jsonl")


def log_lines(path: Path) -> list[dict]:
    """Return the JSON object of each line of the log file of a personnel file."""
    return [json.loads(line) for line in log_file(path).read_text().splitlines() if line.strip()]


def old_form(path: Path, dids: list[str]) -> list[dict]:
    """Add a performance log block of the old form, with one task for each did, to a personnel file. Return the tasks."""
    tasks = [{"recorded_timestamp": f"2026-12-01T00:00:0{n}+00:00", "period": None, "metrics": {},
              "tokens": {"input": n, "cache_write": 0, "cache_read": 0, "output": n, "model": "m", "wall_s": n},
              "did": did, "learned": "", "blockers": ""} for n, did in enumerate(dids, 1)]
    path.write_text(path.read_text().rstrip() + "\n\n## Performance log\n\n"
                    "One JSON object for each task. HR writes it from the task's report.\n\n```jsonl\n"
                    + "".join(json.dumps(task) + "\n" for task in tasks) + "```\n")
    return tasks


def log_file_test(base: Path) -> None:
    """Stage 4: HR writes each task record to the log file of the worker, and reads a personnel file of the old form."""
    hr = hr_for(base, "log-file-000000")
    worker = hr.hire("machinist")
    tokens = {"input": 1, "cache_write": 2, "cache_read": 3, "output": 4, "model": "m"}
    dids = ["Built the parser of task one.", "Built the writer of task two."]
    for did in dids:
        hr.report(str(worker), json.dumps({"did": did, "learned": "", "blockers": "", "past_plan": [],
                                           "tokens": tokens}))
    text = worker.read_text()
    assert "```jsonl" not in text and not any(did in text for did in dids), \
        f"after two reports, the personnel file holds a jsonl block or the did text of a task:\n{text}"
    assert "- **Tokens:** input 2, cache_write 4, cache_read 6, output 8" in text.splitlines(), \
        f"the header of the personnel file does not hold the tokens of both tasks:\n{text}"
    assert Personnel.log_path(worker) == log_file(worker), \
        f"Personnel.log_path gives {Personnel.log_path(worker)}, not {log_file(worker)}"
    assert log_file(worker).is_file(), f"two reports write no log file {log_file(worker)}"
    assert [line.get("did") for line in log_lines(worker)] == dids, \
        f"the log file does not hold one JSON object with its did for each of the two tasks: " \
        f"{log_file(worker).read_text()!r}"
    person = Personnel.load(worker)
    assert [task.get("did") for task in person.log] == dids, f"Personnel.load does not give the two tasks: {person.log}"
    assert person.tokens == {"input": 2, "cache_write": 4, "cache_read": 6, "output": 8}, person.tokens

    # A personnel file of the old form holds its log in a jsonl block.
    old = hr.hire("machinist")
    assert not log_file(old).exists(), f"a new hire with an empty log has a log file {log_file(old)}"
    old_dids = ["Old task one.", "Old task two."]
    old_form(old, old_dids)
    assert [task.get("did") for task in Personnel.load(old).log] == old_dids, \
        f"Personnel.load does not give the two tasks of a file of the old form: {Personnel.load(old).log}"
    review = hr.review("machinist", None)
    for path, form in ((worker, "a log file"), (old, "the old form")):
        lines = [line for line in review if line.strip().startswith(f"tokens {path} ")]
        assert len(lines) == 2, f"review does not print a tokens line for each task of a file with {form}: {lines}"
    stopped = old.read_text()
    hr.report(str(old), json.dumps({"did": "New task three.", "learned": "", "blockers": "", "past_plan": [],
                                    "tokens": tokens}))
    assert [line.get("did") for line in log_lines(old)] == [*old_dids, "New task three."], \
        f"a report to a file of the old form does not give a log file of three tasks: {log_file(old).read_text()!r}"
    assert "```jsonl" not in old.read_text(), f"a report to a file of the old form keeps its jsonl block:\n" \
                                              f"{old.read_text()}"
    # A save that stops after the log file keeps the old block. The log file wins, and no task counts twice.
    old.write_text(stopped)
    count = len(Personnel.load(old).log)
    assert count == 3, f"a file with a jsonl block and a log file of 3 tasks loads {count} tasks, not 3"

    target = hr.fire(str(worker))
    assert target.is_file() and log_file(target).is_file(), \
        f"after fire, alumni/ does not hold the personnel file and the log file: {sorted(target.parent.iterdir())}"
    assert [line.get("did") for line in log_lines(target)] == dids, "the log file in alumni/ lost a task"
    assert not worker.exists() and not log_file(worker).exists(), \
        f"after fire, personnel/ still holds a file of the worker: {sorted(worker.parent.iterdir())}"
    assert not [path for path in hr.worker_files(alumni=True) if path.name.endswith(".jsonl")], \
        f"worker_files gives a log file: {hr.worker_files(alumni=True)}"

    # binc hr move-logs moves the log of each file of the old form, in personnel/ and in alumni/.
    project, cli_hr = cli_project(base, "log-file-project")
    staff, gone = cli_hr.hire("machinist"), cli_hr.hire("toolmaker")
    staff_tasks = old_form(staff, ["Staff task one.", "Staff task two."])
    gone_tasks = old_form(gone, ["Alumnus task one."])
    alumnus = cli_hr.state / "alumni" / gone.name
    alumnus.parent.mkdir(parents=True, exist_ok=True)
    alumnus.write_text(gone.read_text())
    gone.unlink()
    before = {path: Personnel.load(path) for path in (staff, alumnus)}
    out = run_binc(project, "move-logs")
    assert out.returncode == 0, f"binc hr move-logs exits {out.returncode}: {out.stderr.strip()[-300:]}"
    lines = out.stdout.splitlines()
    assert lines[-1:] == ["moved the logs of 2 files"], \
        f"the last line of binc hr move-logs is not 'moved the logs of 2 files': {out.stdout!r}"
    assert sorted(Path(line).resolve() for line in lines[:-1]) == sorted([staff.resolve(), alumnus.resolve()]), \
        f"binc hr move-logs does not print the path of the file in personnel/ and in alumni/: {out.stdout!r}"
    for path, tasks in ((staff, staff_tasks), (alumnus, gone_tasks)):
        assert log_file(path).is_file() and log_lines(path) == tasks, \
            f"binc hr move-logs does not write the tasks of {path.name} to its log file"
        assert "```jsonl" not in path.read_text(), f"binc hr move-logs leaves the jsonl block in {path}"
        assert Personnel.load(path) == before[path], f"binc hr move-logs changed the header, notes, or log of {path}"
    out = run_binc(project, "move-logs")
    assert (out.returncode, out.stdout.splitlines()) == (0, ["moved the logs of 0 files"]), \
        f"a second binc hr move-logs is not exit 0 with only 'moved the logs of 0 files': {out.returncode} " \
        f"{out.stdout!r} {out.stderr.strip()[-300:]!r}"


def report_chars_test(base: Path) -> None:
    """Stage 4: binc hr report refuses a did, a learned, or a blockers text longer than REPORT_CHARS."""
    limit = report_limit()
    project, hr = cli_project(base, "report-chars-project")
    worker = hr.hire("machinist")
    for key in ("learned", "did", "blockers"):
        report = {"did": "d", "learned": "", "blockers": "", "past_plan": [], key: "x" * (limit + 1)}
        out = run_binc(project, "report", str(worker), json.dumps(report))
        assert out.returncode == 1 and key in out.stderr and str(limit) in out.stderr \
            and "Traceback" not in out.stderr, \
            f"a report whose {key} has {limit + 1} characters exits {out.returncode} with no message that names " \
            f"{key} and the limit {limit}, or with a traceback: {out.stderr.strip()[-300:]!r}"
        assert not log_file(worker).exists() and Personnel.load(worker).log == [], \
            f"a report whose {key} has {limit + 1} characters records a task"
    out = run_binc(project, "report", str(worker),
                   json.dumps({"did": "d", "learned": "y" * limit, "blockers": "", "past_plan": []}))
    assert out.returncode == 0, \
        f"a report whose learned has {limit} characters exits {out.returncode}: {out.stderr.strip()[-300:]}"
    log = Personnel.load(worker).log
    assert [task.get("learned") for task in log] == ["y" * limit], \
        f"a report whose learned has {limit} characters does not record one task with the whole text: {log}"


# The refusal of a Machinist report with no past_plan key. Each other past_plan refusal ends with PAST_PLAN_END.
PAST_PLAN_MISSING = "the report of a machinist needs past_plan"
PAST_PLAN_END = "Nothing is recorded"
PAST_PLAN_ITEM = "Refuses a negative count."


def plan_report(**extra: object) -> str:
    """Return the JSON of a report with a did, an empty learned and blockers, and the extra keys."""
    return json.dumps({"did": "d", "learned": "", "blockers": "", **extra})


def report_limit() -> int:
    limit = vars(script_module).get("REPORT_CHARS")
    assert isinstance(limit, int), "hr.py has no int REPORT_CHARS"
    return limit


def no_lock_files(state: Path) -> dict[str, bytes]:
    """Return state_files of state with no lock file. Only a lock file can change on a refused report."""
    return {name: data for name, data in state_files(state).items() if Path(name).name != ".lock"}


def refused_past_plan(project: Path, hr: Hr, worker: Path, report: str, why: str, words: str) -> None:
    """Send report through `binc hr report`. It must exit 1 with words, with no traceback, and change no state file.

    Each refusal other than PAST_PLAN_MISSING must also end with PAST_PLAN_END.
    """
    before = no_lock_files(hr.state)
    out = run_binc(project, "report", str(worker), report, timeout_s=CLI_TIMEOUT_S)
    message = out.stderr.strip()
    assert out.returncode == 1 and words in message and "Traceback" not in message, \
        f"a report with {why} exits {out.returncode} with no message that holds {words!r}, or with a traceback: " \
        f"{message[-300:]!r}"
    if words != PAST_PLAN_MISSING:
        assert message.rstrip(".").endswith(PAST_PLAN_END), \
            f"the refusal of a report with {why} does not end with {PAST_PLAN_END!r}: {message[-300:]!r}"
    changed = changed_files(before, no_lock_files(hr.state))
    assert not changed, f"a refused report with {why} changes these state files: {changed}"


def recorded_past_plan(project: Path, worker: Path, past_plan: list, why: str) -> None:
    """Send a report with past_plan through `binc hr report`. It must exit 0 and add one record with the same list."""
    count = len(Personnel.load(worker).log)
    out = run_binc(project, "report", str(worker), plan_report(past_plan=past_plan), timeout_s=CLI_TIMEOUT_S)
    assert out.returncode == 0, f"a report with {why} exits {out.returncode}: {out.stderr.strip()[-300:]!r}"
    log = Personnel.load(worker).log
    assert len(log) == count + 1, f"a report with {why} adds {len(log) - count} records, not 1"
    assert "past_plan" in log[-1] and log[-1]["past_plan"] == past_plan, \
        f"the record of a report with {why} does not hold past_plan {past_plan!r}: {log[-1]}"


def past_plan_test(base: Path) -> None:
    """Stage 2: a Machinist report with no past_plan is refused. An empty list and a list of texts are recorded."""
    limit = report_limit()
    project, hr = cli_project(base, "past-plan-project")
    worker = hr.hire("machinist")
    assert Personnel.load(worker).role == "machinist", f"the fixture worker {worker} has no role machinist"
    refused_past_plan(project, hr, worker, plan_report(), "no past_plan from a machinist", PAST_PLAN_MISSING)
    assert Personnel.load(worker).log == [], "a refused Machinist report records a task"
    recorded_past_plan(project, worker, [], "an empty past_plan from a machinist")
    recorded_past_plan(project, worker, [PAST_PLAN_ITEM], "a past_plan of one text from a machinist")
    recorded_past_plan(project, worker, ["Adds the option --dry-run.", "y" * limit],
                       f"a past_plan with a text of {limit} characters from a machinist")
    refused_past_plan(project, hr, worker, plan_report(), "no past_plan from a machinist with 3 records",
                      PAST_PLAN_MISSING)
    out = run_binc(project, "report", "--help", timeout_s=CLI_TIMEOUT_S)
    assert out.returncode == 0 and "past_plan" in out.stdout, \
        f"the help text of binc hr report does not name past_plan: {out.stdout[-400:]!r}"


def bad_past_plan_test(base: Path) -> None:
    """Stage 2: past_plan that is not a list, or that holds a bad item at the middle or at the end, is refused."""
    limit = report_limit()
    project, hr = cli_project(base, "bad-past-plan-project")
    worker = hr.hire("machinist")
    for value, what in ((PAST_PLAN_ITEM, "a text"), ({"item": PAST_PLAN_ITEM}, "an object"), (None, "null")):
        refused_past_plan(project, hr, worker, plan_report(past_plan=value), f"a past_plan that is {what}",
                          "past_plan")
    for item, what in ((7, "a number"), ("", "an empty text"), (" \t\n", "a text of only white space"),
                       ("x" * (limit + 1), f"a text of {limit + 1} characters")):
        middle, end = [PAST_PLAN_ITEM, item, PAST_PLAN_ITEM], [PAST_PLAN_ITEM, item]
        for items, where in ((middle, "item 2 of 3"), (end, "item 2 of 2")):
            refused_past_plan(project, hr, worker, plan_report(past_plan=items),
                              f"a past_plan whose {where} is {what}", "past_plan")
    assert Personnel.load(worker).log == [], "a refused Machinist report records a task"


def other_role_past_plan_test(base: Path) -> None:
    """Stage 2: a Toolmaker report needs no past_plan. When it holds one, the same checks apply."""
    project, hr = cli_project(base, "other-role-past-plan-project")
    worker = hr.hire("toolmaker")
    out = run_binc(project, "report", str(worker), plan_report(), timeout_s=CLI_TIMEOUT_S)
    assert out.returncode == 0, \
        f"a Toolmaker report with no past_plan exits {out.returncode}: {out.stderr.strip()[-300:]!r}"
    log = Personnel.load(worker).log
    assert len(log) == 1, f"a Toolmaker report with no past_plan records {len(log)} tasks, not 1"
    recorded_past_plan(project, worker, [PAST_PLAN_ITEM], "a past_plan of one text from a toolmaker")
    refused_past_plan(project, hr, worker, plan_report(past_plan=PAST_PLAN_ITEM),
                      "a past_plan that is a text from a toolmaker", "past_plan")
    refused_past_plan(project, hr, worker, plan_report(past_plan=None), "a past_plan that is null from a toolmaker",
                      "past_plan")
    refused_past_plan(project, hr, worker, plan_report(past_plan=[PAST_PLAN_ITEM, ""]),
                      "a past_plan whose item 2 of 2 is empty from a toolmaker", "past_plan")


def fact_past_plan_test(base: Path) -> None:
    """Stage 2: a Machinist report with a good fact and a bad or a missing past_plan stores no fact and no task."""
    project, hr = cli_project(base, "fact-past-plan-project")
    worker = hr.hire("machinist")
    facts = [{"claim": "The build host is hw1.", "source": {"ref": "README.md"}}]
    refused_past_plan(project, hr, worker, plan_report(facts=facts),
                      "a good fact and no past_plan from a machinist", PAST_PLAN_MISSING)
    refused_past_plan(project, hr, worker, plan_report(past_plan=PAST_PLAN_ITEM, facts=facts),
                      "a good fact and a past_plan that is a text", "past_plan")
    refused_past_plan(project, hr, worker, plan_report(past_plan=[PAST_PLAN_ITEM, ""], facts=facts),
                      "a good fact and a past_plan whose item 2 of 2 is empty", "past_plan")
    written = sorted(str(path.relative_to(hr.state)) for path in hr.state.rglob("facts.jsonl"))
    assert not written, f"a refused report with a good fact writes facts: {written}"
    out = run_binc(project, "report", str(worker), plan_report(past_plan=[], facts=facts), timeout_s=CLI_TIMEOUT_S)
    assert out.returncode == 0, \
        f"a report with a good fact and an empty past_plan exits {out.returncode}: {out.stderr.strip()[-300:]!r}"
    log = Personnel.load(worker).log
    assert len(log) == 1 and log[0].get("past_plan") == [], \
        f"a report with a good fact and an empty past_plan does not record one task with past_plan []: {log}"
    facts_file = hr.state / "consultants" / PROJECT_FACTS / "facts.jsonl"
    stored = [json.loads(line).get("claim") for line in facts_file.read_text().splitlines()] \
        if facts_file.is_file() else []
    assert stored == [facts[0]["claim"]], \
        f"a report with a good fact and an empty past_plan does not store the fact in {facts_file}: {stored}"


def missing_worker_past_plan_test(base: Path) -> None:
    """Stage 2: a report for a personnel file that does not exist is refused for the file before any key check."""
    hr = hr_for(base, "missing-worker-past-plan-000000")
    hr.hire("machinist")
    missing = hr.state / "personnel" / "execution" / "MACHINIST-Nobody.md"
    for report, what in ((json.dumps({"did": "d"}), "no learned and no blockers"),
                         (plan_report(past_plan=[], bogus=1), "an unknown key"),
                         (plan_report(), "no past_plan")):
        before = state_files(hr.state)
        message = exits(hr.report, str(missing), report)
        assert "no personnel file" in message, \
            f"a report with {what} for a personnel file that does not exist is not refused with " \
            f"'no personnel file': {message.strip()!r}"
        changed = changed_files(before, state_files(hr.state))
        assert not changed, f"a report with {what} for a missing personnel file changes these state files: {changed}"


def item_text_past_plan_test(base: Path) -> None:
    """Stage 2: an item that is not a text with words gets one refusal text, and a long item gets its count."""
    limit = report_limit()
    hr = hr_for(base, "item-text-past-plan-000000")
    worker = hr.hire("machinist")
    bad = {what: exits(hr.report, str(worker), plan_report(past_plan=[PAST_PLAN_ITEM, item])).strip()
           for item, what in ((7, "a number"), (None, "null"), ([], "a list"), ("", "an empty text"),
                              (" \t\n", "a text of only white space"))}
    assert len(set(bad.values())) == 1, f"the items that are not a text with words get more than one refusal: {bad}"
    count = limit + 7
    long = exits(hr.report, str(worker), plan_report(past_plan=[PAST_PLAN_ITEM, "x" * count])).strip()
    assert str(count) in long, f"the refusal of an item of {count} characters does not give {count}: {long!r}"
    assert long != bad["an empty text"], \
        f"an item of {count} characters gets the same refusal as an empty item: {long!r}"
    assert Personnel.load(worker).log == [], "a refused Machinist report records a task"


# A metric that is text. Report refuses it, and compaction fails on it.
BAD_METRIC_VALUE = "8f78ea507"


def report_metric_type_test(base: Path) -> None:
    """T1: a report with a bad metric, or with metrics that are not an object, records nothing.

    A bad metric is not a number or a [hits, total] pair of numbers. A number and a pair are recorded.
    """
    project, hr = cli_project(base, "report-metric-type-project")
    worker = hr.hire("machinist")
    for value, what in ((BAD_METRIC_VALUE, "a text"), ([1, 2, 3], "a list of three numbers"), (True, "a bool"),
                        ([1, "2"], "a list of a number and a text")):
        middle = {"green_first_try": [1, 1], "commit": value, "escaped": 0}
        end = {"green_first_try": [1, 1], "commit": value}
        for metrics, where in ((middle, "metric 2 of 3"), (end, "metric 2 of 2")):
            refused_past_plan(project, hr, worker, plan_report(past_plan=[], metrics=metrics),
                              f"a {where}, commit, that is {what}", "metric commit was refused")
    for metrics, what in (([["green_first_try", 1]], "a list"), ("green_first_try", "a text"), (None, "null")):
        refused_past_plan(project, hr, worker, plan_report(past_plan=[], metrics=metrics),
                          f"metrics that are {what}, not an object", "metrics")
    assert Personnel.load(worker).log == [], "a refused report with a bad metric records a task"
    for metrics in ({"escaped": 1}, {"green_first_try": [2, 3]}, {"ratio": 0.5, "edit_taken": [1, 2]}):
        count = len(Personnel.load(worker).log)
        out = run_binc(project, "report", str(worker), plan_report(past_plan=[], metrics=metrics),
                       timeout_s=CLI_TIMEOUT_S)
        assert out.returncode == 0, f"a report with the metrics {metrics} exits {out.returncode}: " \
                                    f"{out.stderr.strip()[-300:]!r}"
        log = Personnel.load(worker).log
        assert len(log) == count + 1 and log[-1].get("metrics") == metrics, \
            f"a report with the metrics {metrics} does not add one record with those metrics: {log[-1:]}"


def state_files(state: Path) -> dict[str, bytes]:
    """Return the bytes of each file of a state folder, by its path in the folder."""
    return {str(path.relative_to(state)): path.read_bytes() for path in sorted(state.rglob("*")) if path.is_file()}


def changed_files(before: dict[str, bytes], after: dict[str, bytes]) -> list[str]:
    return sorted(name for name in before.keys() | after.keys() if before.get(name) != after.get(name))


def lesson_bullets(path: Path) -> list[str]:
    return [line for line in path.read_text().splitlines() if line.startswith("- ")] if path.is_file() else []


def bullet_text(bullet: str) -> str:
    """Return the text of a bullet of a lessons file, without its "(last supported ...)" tail."""
    return re.sub(r" \(last supported [^()]*\)$", "", bullet[2:])


def lesson_texts(path: Path) -> list[str]:
    return [bullet_text(bullet) for bullet in lesson_bullets(path)]


def dropped_path(hr: Hr, role: str) -> Path:
    """Return the file of the dropped lessons of role: _dropped-<ROLE>.md, next to its lessons file."""
    return hr.lessons_path(role).parent / f"_dropped-{role.upper()}.md"


def refused_drop(project: Path, hr: Hr, numbers: list[str], why: str) -> None:
    """Check that `binc hr drop-lesson inspector <numbers>` exits 1 with no traceback, and changes no file."""
    before = state_files(hr.state)
    out = run_binc(project, "drop-lesson", "inspector", *numbers, timeout_s=CLI_TIMEOUT_S)
    assert out.returncode == 1 and "Traceback" not in out.stderr, \
        f"drop-lesson with {why} exits {out.returncode}, not 1 with no traceback: {out.stderr.strip()[-300:]!r}"
    changed = changed_files(before, state_files(hr.state))
    assert not changed, f"drop-lesson with {why} changed the files {changed}"


# The lessons of the drop-lesson case. The first two are near-duplicates.
NEAR_DUPLICATE = "With no edits, skip `binc qc metrics`."
DROPPED = "Skip `binc qc metrics` when the crew has no edits."
FOUR_JOBS = "Run the build with 4 jobs."
KEPT = ("Compare the task file with the part diff.", "Name each caller of a changed function.")


def drop_lesson_test(base: Path) -> None:
    """T6: binc hr drop-lesson drops lessons for good, with their near-duplicates. The other lessons stay."""
    project, hr = cli_project(base, "drop-lesson-project")
    reviewer = hr.hire("inspector")
    for learned in (NEAR_DUPLICATE, KEPT[0], DROPPED, FOUR_JOBS, KEPT[1]):
        hr.report(str(reviewer), json.dumps({"did": "d", "learned": learned, "blockers": ""}))
    hr.rebuild_lessons("inspector")
    lessons = hr.lessons_path("inspector")
    bullets = lesson_bullets(lessons)
    texts = lesson_texts(lessons)
    assert texts == [KEPT[1], FOUR_JOBS, DROPPED, KEPT[0]], f"the fixture does not give 4 lessons: {bullets}"

    refused_drop(project, hr, ["0"], "the number 0")
    refused_drop(project, hr, ["5"], "the number 5 of 4 bullets")
    refused_drop(project, hr, ["3", "5"], "a bullet number and the number 5 of 4 bullets")

    numbers = [str(texts.index(DROPPED) + 1), str(texts.index(FOUR_JOBS) + 1)]
    out = run_binc(project, "drop-lesson", "inspector", *numbers, timeout_s=CLI_TIMEOUT_S)
    assert out.returncode == 0,f"drop-lesson inspector {' '.join(numbers)} exits {out.returncode}: " \
                                f"{out.stderr.strip()[-300:]}"
    assert "dropped 2 lessons of inspector" in out.stdout.splitlines(), \
        f"drop-lesson of 2 bullets does not print 'dropped 2 lessons of inspector': {out.stdout!r}"
    kept = [bullet for bullet in bullets if bullet_text(bullet) in KEPT]
    assert lesson_bullets(lessons) == kept, \
        f"after drop-lesson, the lessons file does not hold only the 2 other bullets, unchanged: " \
        f"{lesson_bullets(lessons)}"
    dropped = dropped_path(hr, "inspector")
    assert dropped.is_file() and {f"- {DROPPED}", f"- {FOUR_JOBS}"} <= set(lesson_bullets(dropped)), \
        f"{dropped.name} does not hold a bullet with the text of each dropped lesson, with no tail: " \
        f"{dropped.read_text() if dropped.is_file() else 'no file'!r}"
    refused_drop(project, hr, ["3"], "the number 3 of 2 bullets")

    # Later reports give each dropped text again, a near-duplicate of one, and a lesson with other numbers.
    # The Client adds a dropped text to the file by hand.
    by_hand = "Keep each fixture under one second."
    other_numbers = "Run the build with 8 jobs."
    for learned in (DROPPED, FOUR_JOBS, "Skip `binc qc metrics` if a crew has no edits.", other_numbers, by_hand):
        hr.report(str(reviewer), json.dumps({"did": "d", "learned": learned, "blockers": ""}))
    dropped.write_text(dropped.read_text() + f"- {by_hand}\n")
    hr.review("inspector", None)
    texts = lesson_texts(lessons)
    assert sorted(texts) == sorted([other_numbers, *KEPT]), \
        f"after later reports and a review, the lessons are not the 2 kept lessons and the lesson with other " \
        f"numbers: a dropped text, a near-duplicate of one, or a text that the Client added came back: " \
        f"{lesson_bullets(lessons)}"


def no_lessons_drop_test(base: Path) -> None:
    """T6: drop-lesson for a role with no lessons file, or for an unknown role, exits 1 and writes no file.

    The message names the role.
    """
    project, hr = cli_project(base, "no-lessons-project")
    hr.hire("toolmaker")
    for role, what in (("toolmaker", "a role with no lessons"), ("no-such-role", "an unknown role")):
        before = state_files(hr.state)
        out = run_binc(project, "drop-lesson", role, "1", timeout_s=CLI_TIMEOUT_S)
        assert out.returncode == 1 and role in out.stderr and "Traceback" not in out.stderr, \
            f"drop-lesson 1 for {what} exits {out.returncode}, not 1 with a message that names {role} and no " \
            f"traceback: {out.stderr.strip()[-300:]!r}"
        changed = changed_files(before, state_files(hr.state))
        assert not changed, f"drop-lesson 1 for {what} changed the files {changed}"


# The periods of the compaction cases, oldest first. p1 ended more than 3 periods before p5 ends.
# No record is in p2. It stays whole in both cases, because it is one of the last 4 ended periods.
OLD_PERIOD = "p1"
LATER_PERIODS = ("p3", "p4", "p5")
COMPACTED_LINE = re.compile(r"compacted (\d+) records of (\d+) workers")


def task_record(number: int, period: str | None, model: str, metrics: dict | None = None,
                learned: str = "") -> dict:
    """Return a task record as binc hr report writes it. Each number gives other tokens and a later time."""
    return {"recorded_timestamp": f"2026-11-01T00:{number:02d}:00+00:00", "period": period,
            "metrics": metrics or {}, "tokens": usage((number, 2 * number, 3 * number, 4 * number), model, 10 * number),
            "did": f"Did task {number}.", "learned": learned, "blockers": f"Blocker of task {number}.",
            "agent_id": f"agent-{number}"}


def compaction_project(base: Path, name: str, open_period: str) -> tuple[Path, Hr, dict[Path, list[dict]]]:
    """Make a project with 4 workers and their log files, and open_period open after the ended periods before it.

    Return the project, its Hr, and the records of each log file. One worker is an alumnus, and one has
    records of the later periods only.
    """
    project, hr = cli_project(base, name)
    machinist, inspector, alumnus, recent = (hr.hire(role) for role in ("machinist", "inspector", "toolmaker",
                                                                         "machinist"))
    alumnus = hr.fire(str(alumnus))
    logs = {
        machinist: [task_record(1, "p1", "sonnet", {"green_first_try": [1, 1]}),
                    task_record(2, "p1", "opus", {"green_first_try": [0, 1]}),
                    task_record(3, "p1", "sonnet", learned="A lesson of p1."),
                    task_record(4, None, "sonnet", learned="A lesson of no period."),
                    task_record(5, "p3", "sonnet", {"green_first_try": [1, 1]}, "A lesson of p3."),
                    task_record(6, "p4", "opus"), task_record(7, "p5", "sonnet")],
        inspector: [task_record(11, "p1", "sonnet", {"edit_taken": [2, 3]}),
                    task_record(12, "p1", "sonnet", {"edit_taken": [1, 1], "escaped": [1, 1]}),
                    task_record(13, "p3", "haiku", {"edit_taken": [0, 2]})],
        alumnus: [task_record(21, "p1", "opus", learned="A lesson of the alumnus."), task_record(22, "p4", "opus")],
        recent: [task_record(31, "p4", "sonnet"), task_record(32, "p5", "sonnet")],
    }
    if open_period == "p6":
        logs[machinist].append(task_record(8, "p6", "sonnet"))
    for path, records in logs.items():
        Personnel.log_path(path).write_text("".join(json.dumps(entry) + "\n" for entry in records))
    periods = ["p1", "p2", "p3", "p4", "p5", "p6"]
    (hr.state / "period.json").write_text(json.dumps(
        {"name": open_period, "start_timestamp": "2026-11-02T00:00:00+00:00", "end_timestamp": None,
         "ended": periods[:periods.index(open_period)]}, indent=2) + "\n")
    return project, hr, logs


def compaction_measures(hr: Hr) -> dict:
    """Return what a compaction must not change.

    These are the lines of binc finance cost for each period and for all, and the token sums of the review lines
    by period and personnel file. They are also the roster lines, with the task count of each worker, and the
    KPI verdict lines of a review of the open period.
    """
    sys.path.insert(0, str(PLUGIN_DIR / "skills" / "finance" / "scripts"))
    import finance  # noqa: E402  # the finance module imports this one, so it loads only when a case needs it
    periods = ["p1", "p3", "p4", "p5"]
    staff = finance.Finance(finance.FinanceParams(state=hr.state))
    measures: dict = {"cost of all": staff.cost(periods), "roster lines": hr.roster(),
                      "verdict lines of the open period": verdicts(hr.review_all(None))}
    for period in periods:
        measures[f"cost of {period}"] = staff.cost([period])
        sums: dict[str, dict[str, int]] = {}
        for line in hr.review_all(period):
            found = re.match(r"\s*tokens (\S+) ", line)
            if found:
                total = sums.setdefault(found.group(1), {})
                for key, value in re.findall(r"\b(input|cache_write|cache_read|output|wall_s) (\d+)", line):
                    total[key] = total.get(key, 0) + int(value)
        measures[f"review tokens of {period}"] = sums
    return measures


def verdicts(lines: list[str]) -> list[str]:
    """Return the KPI verdict lines of review lines: each line that is not a tokens line."""
    return [line for line in lines if not line.startswith("  tokens ")]


def check_summary_not_task(hr: Hr, where: str) -> None:
    """Check that the KPI judge takes no summary record as a task: a review of OLD_PERIOD judges 0 tasks."""
    lines = verdicts(hr.review_all(OLD_PERIOD))
    judged = [line for line in lines if not re.fullmatch(r"NOT JUDGED \S+ \S+: 0 of \d+ tasks", line)]
    assert lines and not judged, \
        f"{where}: a review of {OLD_PERIOD} takes a summary record as a task for a KPI: {judged or 'no verdict line'}"


def summed_tokens(entries: list[dict]) -> dict[str, dict[str, int]]:
    """Return the tokens and the wall_s of the entries, summed for each model."""
    out: dict[str, dict[str, int]] = {}
    for tokens in entries:
        total = out.setdefault(tokens.get("model"), {})
        for key in (*TOKEN_KEYS, "wall_s"):
            total[key] = total.get(key, 0) + tokens.get(key, 0)
    return out


def check_compacted(logs: dict[Path, list[dict]], where: str) -> None:
    """Check that each worker's records of OLD_PERIOD are one summary record, and that each other record stays whole."""
    for path, before in logs.items():
        after = log_lines(path)
        kept = [entry for entry in before if entry.get("period") != OLD_PERIOD]
        assert [entry for entry in after if entry.get("period") != OLD_PERIOD] == kept, \
            f"{where}: the records of {path.name} of the periods {', '.join(LATER_PERIODS)}, of the open period, " \
            f"or of no period did not stay whole: {after}"
        old = [entry for entry in before if entry.get("period") == OLD_PERIOD]
        summaries = [entry for entry in after if entry.get("period") == OLD_PERIOD]
        if not old:
            continue
        assert len(summaries) == 1, f"{where}: {path.name} has {len(summaries)} records of {OLD_PERIOD}, not one " \
                                    f"summary: {summaries}"
        summary = summaries[0]
        metrics: dict[str, list[int]] = {}
        for entry in old:
            for metric, (hits, total) in entry["metrics"].items():
                sums = metrics.setdefault(metric, [0, 0])
                sums[0], sums[1] = sums[0] + hits, sums[1] + total
        tokens = summary.get("tokens")
        models = [entry.get("model") for entry in tokens] if isinstance(tokens, list) else None
        assert summary.get("summary") is True and summary.get("tasks") == len(old) \
            and summary.get("metrics") == metrics \
            and summary.get("recorded_timestamp") == old[-1]["recorded_timestamp"], \
            f"{where}: the record of {OLD_PERIOD} of {path.name} is not a summary with tasks {len(old)}, the metrics " \
            f"{metrics}, and the last recorded_timestamp: {summary}"
        assert models is not None and len(models) == len(set(models)) \
            and summed_tokens(tokens) == summed_tokens([entry["tokens"] for entry in old]), \
            f"{where}: the tokens of the summary of {path.name} are not one entry for each model with the tokens " \
            f"and the wall_s of its {len(old)} records summed: {tokens}"
        text = [key for key in ("did", "learned", "blockers", "facts") if key in summary]
        assert not text, f"{where}: the summary of {path.name} keeps the keys {text}"


def compacted_line(out: subprocess.CompletedProcess, what: str) -> tuple[int, int]:
    """Return the numbers of the 'compacted <records> records of <workers> workers' line of a run."""
    assert out.returncode == 0, f"{what} exits {out.returncode}: {out.stderr.strip()[-300:]}"
    lines = [COMPACTED_LINE.fullmatch(line) for line in out.stdout.splitlines()]
    found = [line for line in lines if line]
    assert len(found) == 1, f"{what} does not print one line 'compacted <records> records of <workers> workers': " \
                            f"{out.stdout!r}"
    return int(found[0].group(1)), int(found[0].group(2))


def old_records(logs: dict[Path, list[dict]]) -> int:
    """Return the count of the records of OLD_PERIOD."""
    return sum(entry.get("period") == OLD_PERIOD for records in logs.values() for entry in records)


def compact_period_end_test(base: Path) -> None:
    """T7: binc hr period end compacts the records of each period that ended more than 3 periods before.

    The measures of compaction_measures stay the same, and the KPI judge takes no summary as a task.
    """
    project, hr, logs = compaction_project(base, "compact-end-project", "p5")
    before = compaction_measures(hr)
    out = run_binc(project, "period", "end", timeout_s=CLI_TIMEOUT_S)
    records, workers = compacted_line(out, "binc hr period end")
    assert (records, workers) == (old_records(logs), 3), \
        f"binc hr period end prints 'compacted {records} records of {workers} workers', not the " \
        f"{old_records(logs)} records of {OLD_PERIOD} of 3 workers"
    check_compacted(logs, "binc hr period end")
    after = compaction_measures(hr)
    for key, value in before.items():
        assert after[key] == value, f"binc hr period end changed the {key}: {value} before, {after[key]} after"
    check_summary_not_task(hr, "binc hr period end")


def compact_logs_test(base: Path) -> None:
    """T7: binc hr compact-logs compacts now, --dry-run changes no file, and a second run changes nothing.

    The measures of compaction_measures stay the same, and the KPI judge takes no summary as a task.
    """
    project, hr, logs = compaction_project(base, "compact-logs-project", "p6")
    before = compaction_measures(hr)
    files = state_files(hr.state)
    dry = compacted_line(run_binc(project, "compact-logs", "--dry-run", timeout_s=CLI_TIMEOUT_S),
                         "binc hr compact-logs --dry-run")
    changed = changed_files(files, state_files(hr.state))
    assert not changed, f"binc hr compact-logs --dry-run changed the files {changed}"
    real = compacted_line(run_binc(project, "compact-logs", timeout_s=CLI_TIMEOUT_S), "binc hr compact-logs")
    assert real == (old_records(logs), 3), \
        f"binc hr compact-logs prints 'compacted {real[0]} records of {real[1]} workers', not the " \
        f"{old_records(logs)} records of {OLD_PERIOD} of 3 workers"
    assert dry == real, f"compact-logs --dry-run prints {dry}, and compact-logs prints {real}"
    check_compacted(logs, "binc hr compact-logs")
    after = compaction_measures(hr)
    for key, value in before.items():
        assert after[key] == value, f"binc hr compact-logs changed the {key}: {value} before, {after[key]} after"
    check_summary_not_task(hr, "binc hr compact-logs")
    files = state_files(hr.state)
    again = compacted_line(run_binc(project, "compact-logs", timeout_s=CLI_TIMEOUT_S),
                           "a second binc hr compact-logs")
    assert again == (0, 0), f"a second binc hr compact-logs prints 'compacted {again[0]} records of {again[1]} " \
                            f"workers', not 0 records of 0 workers"
    changed = changed_files(files, state_files(hr.state))
    assert not changed, f"a second binc hr compact-logs changed the files {changed}"


def compact_no_period_test(base: Path) -> None:
    """T7: binc hr compact-logs with no period.json prints 0 records of 0 workers, and creates or changes no file.

    The one worker has records of no period.
    """
    project, hr = cli_project(base, "compact-no-period-project")
    worker = hr.hire("machinist")
    Personnel.log_path(worker).write_text("".join(
        json.dumps(task_record(number, None, "sonnet", {"green_first_try": [1, 1]})) + "\n" for number in (1, 2)))
    assert not (hr.state / "period.json").exists(), "the fixture has a period.json"
    files = state_files(hr.state)
    out = run_binc(project, "compact-logs", timeout_s=CLI_TIMEOUT_S)
    assert (out.returncode, out.stdout.splitlines()) == (0, ["compacted 0 records of 0 workers"]), \
        f"binc hr compact-logs with no period.json is not exit 0 with only 'compacted 0 records of 0 workers': " \
        f"{out.returncode} {out.stdout!r} {out.stderr.strip()[-300:]!r}"
    changed = changed_files(files, state_files(hr.state))
    assert not changed, f"binc hr compact-logs with no period.json created or changed the files {changed}"


def compact_bad_metric_test(base: Path) -> None:
    """T2: a bad old record makes the compaction fail with the worker file and the record, and with no traceback.

    A bad record has a text metric, metrics that are null, or metrics that are a list. The error for a text
    metric also names the metric.
    """
    text_metric = {"edit_taken": [1, 2], "commit": BAD_METRIC_VALUE, "escaped": [0, 1]}
    for number, (metrics, what, words) in enumerate(((text_metric, "a text metric", ("commit",)),
                                                     (None, "metrics that are null", ()),
                                                     ([1, 2], "metrics that are a list", ()))):
        refused_compaction(base, f"compact-bad-metric-project-{number}", metrics, what, words)


def refused_compaction(base: Path, name: str, metrics: object, what: str, words: tuple[str, ...]) -> None:
    """Check that period end and compact-logs fail on an old record with metrics, and change no log of the worker.

    The bad record is in the middle of the inspector's records of OLD_PERIOD. The worker files of the
    machinists come before it. The error must name the worker file, the recorded_timestamp, and words.
    """
    project, hr, logs = compaction_project(base, name, "p5")
    inspector = next(path for path in logs if Personnel.load(path).role == "inspector")
    bad = {**task_record(14, OLD_PERIOD, "sonnet"), "metrics": metrics}
    records = logs[inspector]
    records.insert(1, bad)
    Personnel.log_path(inspector).write_text("".join(json.dumps(entry) + "\n" for entry in records))
    before = Personnel.log_path(inspector).read_text()
    for args in (("period", "end"), ("compact-logs",), ("compact-logs", "--dry-run")):
        run = f"binc hr {' '.join(args)}"
        out = run_binc(project, *args, timeout_s=CLI_TIMEOUT_S)
        message = out.stderr.strip()
        assert out.returncode == 1 and not re.search(r"Traceback|TypeError|AttributeError", message), \
            f"{run} with {what} in an old record exits {out.returncode}, not 1 with no traceback, no TypeError, " \
            f"and no AttributeError: {message[-300:]!r}"
        missing = [text for text in (str(inspector), *words, bad["recorded_timestamp"]) if text not in message]
        assert not missing, f"the error of {run} with {what} does not name {missing}: {message[-300:]!r}"
        if words:
            assert "compact-logs" in message, \
                f"the error of {run} with {what} does not tell to run compact-logs: {message[-300:]!r}"
        others = [path.name for path in logs if path != inspector and str(path) in message]
        assert not others, f"the error of {run} with {what} names the worker files {others}, which hold no bad record"
        assert Personnel.log_path(inspector).read_text() == before, \
            f"{run} with {what} in an old record changed the log of {inspector.name}"


def bind_space_test(base: Path) -> None:
    """Step 2c: a bind refuses a path that holds white space, and writes no binding."""
    hr = hr_for(base, "bind-space-000000")
    worker = hr.hire("machinist")
    message = exits(hr.bind, str(worker), "binc:machinist", ["src/** docs/**"])
    assert "a path holds white space: src/** docs/**" in message and "Give each path as its own argument" in message, \
        f"the refusal of the path 'src/** docs/**' does not name it and say to give each path as its own argument: " \
        f"{message!r}"
    exits(hr.bind, str(worker), "binc:machinist", ["src/**", "docs/**\nlib/**"])
    assert load_bindings(hr.state) == [], f"a refused bind wrote a binding: {load_bindings(hr.state)}"
    hr.bind(str(worker), "binc:machinist", ["src/**", "docs/**"])
    bindings = [(b["worker"], b["paths"]) for b in load_bindings(hr.state)]
    assert bindings == [(str(worker), ["src/**", "docs/**"])], \
        f"a bind of the two paths src/** and docs/** does not write one binding with both: {bindings}"


def git_worktrees(base: Path, name: str) -> tuple[Path, Path]:
    """Make the git repository <name>-a, with src/a.py and one commit, and its linked worktree <name>-b."""
    main, linked = base / f"{name}-a", base / f"{name}-b"
    (main / "src").mkdir(parents=True)
    (main / "src" / "a.py").write_text("x = 1\n")
    commit = ("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "x")
    for args in (("init", "-q"), ("add", "-A"), commit, ("worktree", "add", "-q", "--detach", str(linked))):
        subprocess.run(["git", *args], cwd=main, check=True, capture_output=True)
    return main.resolve(), linked.resolve()


def bind_tree_test(base: Path) -> None:
    """Stage 2: bind with a tree stores the root of a git worktree as tree. Another path fails, and records nothing."""
    main, linked = git_worktrees(base, "bind-tree")
    hr = hr_for(base, "bind-tree-000000")
    worker = hr.hire("machinist")
    hr.bind(str(worker), "binc:machinist", ["src/**"])
    plain = [b.get("tree") for b in load_bindings(hr.state)]
    assert plain == [None], f"a bind with no tree stores a tree: {plain}"
    claim_binding(hr.state, "t0", "binc:machinist")
    for number, tree in enumerate((linked, main), start=1):
        hr.bind(str(worker), "binc:machinist", ["src/**"], tree=tree)
        stored = [(b.get("tree"), b["paths"]) for b in load_bindings(hr.state) if b["worker"] == str(worker)]
        assert stored == [(str(tree), ["src/**"])], \
            f"a bind with the worktree root {tree} does not store it as tree, with the paths ['src/**']: {stored}"
        claim_binding(hr.state, f"t{number}", "binc:machinist")
    plain_folder = base / "bind-tree-plain"
    plain_folder.mkdir()
    before = (hr.state / "bindings.json").read_bytes()
    for bad, what in ((linked / "src", "a folder inside a worktree"), (plain_folder, "a folder outside git"),
                      (base / "bind-tree-missing", "a path that does not exist")):
        errors = io.StringIO()
        try:
            with contextlib.redirect_stderr(errors), contextlib.redirect_stdout(io.StringIO()):
                hr.bind(str(worker), "binc:machinist", ["src/**"], tree=bad)
        except SystemExit:
            pass
        else:
            raise AssertionError(f"a bind with the tree {bad}, {what}, did not fail")
        assert (hr.state / "bindings.json").read_bytes() == before, \
            f"a failed bind with the tree {bad}, {what}, changed bindings.json: {load_bindings(hr.state)}"


def policy_path_test(base: Path) -> None:
    """A save from a copy in a linked worktree names the policy.md of the main tree. Another save is unchanged."""
    main, linked = git_worktrees(base, "policy")
    (main / "src" / "policy.md").write_text("policy\n")
    hr = hr_for(base, "policy-000000")
    for plugin_dir, want, what in ((linked / "src", main / "src" / "policy.md", "a linked worktree"),
                                   (main / "src", main / "src" / "policy.md", "the main tree")):
        with swapped(PLUGIN_DIR=plugin_dir):
            worker = hr.hire("machinist")
        assert f"- **Policy:** {want}\n" in worker.read_text(), \
            f"a save from a copy in {what} does not write the policy path {want}: {worker.read_text()}"
    plain = base / "policy-plain"
    plain.mkdir()
    assert policy_path(plain) == plain / "policy.md", \
        f"a copy outside git does not keep its own policy path: {policy_path(plain)}"


def bind_tree_cli_test(base: Path) -> None:
    """Stage 2: binc hr bind --tree, run in tree A, stores the absolute root of tree B. Another path fails."""
    main, linked = git_worktrees(base, "bind-cli")
    state = state_dir(main)
    worker = Hr(HrParams(state=state)).hire("machinist")

    def bind(tree: str) -> subprocess.CompletedProcess:
        return run_binc(main, "bind", str(worker), "binc:machinist", "--paths", "src/**", "--tree", tree,
                        timeout_s=CLI_TIMEOUT_S)

    relative = os.path.relpath(linked, main)
    out = bind(relative)
    assert out.returncode == 0, \
        f"binc hr bind --tree {relative}, run in {main}, exits {out.returncode}: {out.stderr.strip()!r}"
    stored = [b.get("tree") for b in load_bindings(state) if b["worker"] == str(worker)]
    assert len(stored) == 1 and stored[0] and Path(stored[0]).is_absolute() and Path(stored[0]).resolve() == linked, \
        f"binc hr bind --tree {relative}, run in {main}, does not store the absolute path of {linked}: {stored}"
    claim_binding(state, "c1", "binc:machinist")
    plain_folder = base / "bind-cli-plain"
    plain_folder.mkdir()
    before = (state / "bindings.json").read_bytes()
    for bad in ("src", str(plain_folder), str(base / "bind-cli-missing")):
        out = bind(bad)
        assert out.returncode != 0 and "Traceback" not in out.stderr, \
            f"binc hr bind --tree {bad}, run in {main}, does not fail cleanly: exit {out.returncode}, " \
            f"stderr {out.stderr.strip()!r}"
        assert (state / "bindings.json").read_bytes() == before, \
            f"binc hr bind --tree {bad} changed bindings.json: {load_bindings(state)}"


def restart_test(base: Path) -> None:
    """Step 3c: Hr.restart counts the restarts of a stage in the open period, and refuses the third."""
    hr = hr_for(base, "restart-000000")

    def refused(stage: str) -> str:
        errors = io.StringIO()
        try:
            with contextlib.redirect_stderr(errors), contextlib.redirect_stdout(io.StringIO()):
                count = hr.restart(stage)
        except SystemExit as error:
            assert error.code == 1, f"restart {stage} exits {error.code}, not 1"
            return errors.getvalue()
        raise AssertionError(f"restart {stage} did not exit. It returned {count}")

    def counted(stage: str) -> int:
        with contextlib.redirect_stdout(io.StringIO()):
            return hr.restart(stage)

    assert "no period is open" in refused("stage-1"), "restart with no period does not fail with 'no period is open'"
    hr.period("start", "r1")
    counts = [counted("stage-1"), counted("stage-1")]
    assert counts == [1, 2], f"two restarts of stage-1 return {counts}, not [1, 2]"
    message = refused("stage-1")
    assert "stage-1 reached the cap of 2 restarts. Stop and ask the Client." in message, \
        f"the third restart does not say 'Stop and ask the Client': {message!r}"
    assert counted("stage-2") == 1, "another stage does not start at 1"
    restarts = hr.current_period().get("restarts")
    assert restarts == {"stage-1": 2, "stage-2": 1}, f"period.json holds the restarts {restarts}"
    with contextlib.redirect_stdout(io.StringIO()):
        hr.restart("stage-1", reset=True)
    assert counted("stage-1") == 1, "a restart after --reset does not return 1"
    hr.period("end", None)
    assert "no period is open" in refused("stage-1"), "restart after the period end does not fail"
    hr.period("start", "r2")
    assert counted("stage-1") == 1, "a new period kept the restarts of the old one"

    # A period.json from before Step 3c has no restarts key.
    record = hr.current_period()
    record.pop("restarts", None)
    (hr.state / "period.json").write_text(json.dumps(record, indent=2) + "\n")
    assert counted("stage-3") == 1, "a period.json with no restarts key does not start at 1"


def restart_cli_test(base: Path) -> None:
    """Step 3c: binc hr restart <stage> [--reset] prints each count, and exits 1 at the cap."""
    home, project = base / "restart-home", base / "restart-project"
    project.mkdir()

    def binc(*args: str) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, str(PLUGIN_DIR / "tools" / "binc"), "hr", *args], cwd=project,
                              env={**os.environ, "BINC_HOME": str(home)}, capture_output=True, text=True)

    start = binc("period", "start", "demo")
    assert start.returncode == 0, start.stderr
    runs = [binc("restart", "stage-1") for _ in range(3)]
    for n in (1, 2):
        out = runs[n - 1]
        assert out.returncode == 0 and out.stdout.splitlines() == [f"restart {n} of 2 for stage-1"], \
            f"restart {n}: exit {out.returncode}, stdout {out.stdout!r}, stderr {out.stderr.strip()!r}"
    assert runs[2].returncode == 1 and "Stop and ask the Client" in runs[2].stderr, \
        f"restart 3: exit {runs[2].returncode}, stderr {runs[2].stderr.strip()!r}"
    reset = binc("restart", "stage-1", "--reset")
    assert reset.returncode == 0 and reset.stdout.splitlines() == ["restarts of stage-1 reset"], \
        f"--reset: exit {reset.returncode}, stdout {reset.stdout!r}, stderr {reset.stderr.strip()!r}"
    again = binc("restart", "stage-1")
    assert again.stdout.splitlines() == ["restart 1 of 2 for stage-1"], f"after --reset: {again.stdout!r}"


def watch_word(count: int) -> str:
    """Return the first word of the watch line of a worker's strike number count in a period."""
    return "STRIKE" if count < STRIKE_LIMIT else "RESET"


def strike_limit_case() -> None:
    # Stage 2: strikes under STRIKE_LIMIT print STRIKE, and each later one RESET. A weakened test stays a BREACH
    # and counts no strike. A WorkerReset line clears only its worker, and a PeriodEnd line clears each worker.
    watcher = Watcher()
    fail = {"event": "PostToolUseFailure", "worker": "W", "command": "make"}

    def fails(count: int) -> list[str]:
        return [line for _ in range(count) for line in watcher.feed(fail)]

    printed = [watcher.feed(fail) for _ in range(3)]
    assert printed == [[], [], ["STRIKE W repeat-fail make"]], f"the first three failures of make print {printed}"
    assert watcher.feed({"event": "PostToolUseFailure", "command": "make"}) == [], "a failure with no worker prints"
    printed = watcher.feed({"event": "PostToolUse", "worker": "W", "paths": ["/t"], "tests": ["/t"]})
    assert printed == ["BREACH W tests /t"], f"a weakened test of W prints {printed}"
    for count in range(2, STRIKE_LIMIT + 2):
        printed = fails(3)
        assert printed == [f"{watch_word(count)} W repeat-fail make"], \
            f"failures {3 * count - 2} to {3 * count} of make print {printed}, so strike {count} of W, " \
            f"after a BREACH tests line that counts no strike, is not a {watch_word(count)} line"
    other = {"event": "PostToolUse", "worker": "V", "paths": ["/x"], "outside": ["/x"]}
    printed = watcher.feed(other)
    assert printed == ["STRIKE V scope /x"], f"an edit of V outside its scope prints {printed}"
    for count in range(2, STRIKE_LIMIT):
        assert watcher.feed(other) == ["STRIKE V scope /x"], f"strike {count} of V is not a STRIKE line"
    assert fails(2) == [], "two failures of make after a strike print a line"
    printed = watcher.feed({"event": "WorkerReset", "worker": "W"})
    assert printed == [], f"a WorkerReset line prints {printed}"
    assert fails(1) == [], "after a WorkerReset line, one failure of make strikes: it kept the failures before"
    printed = fails(2)
    assert printed == ["STRIKE W repeat-fail make"], \
        f"the third failure of make after a WorkerReset line prints {printed}, not a first STRIKE line"
    printed = watcher.feed(other)
    assert printed == ["RESET V scope /x"], f"a WorkerReset line of W cleared V: strike {STRIKE_LIMIT} of V prints " \
                                            f"{printed}"
    watcher.feed({"event": "PeriodEnd"})
    printed = watcher.feed(other)
    assert printed == ["STRIKE V scope /x"], f"the first strike of V after a PeriodEnd line prints {printed}"


def unsafe_data_case() -> None:
    # Stage 2: the first unsafe_data line of a worker in a period is a NOTICE, and no strike. Each later one is an
    # unsafe strike. A WorkerReset or a PeriodEnd line gives the worker a NOTICE again.
    watcher = Watcher()
    record = {"event": "ScopeDenied", "worker": "W", "tool": "Bash", "unsafe_data": ["git clean"]}
    printed = watcher.feed(record)
    assert printed == ["NOTICE W unsafe-data git clean"], f"the first unsafe_data line of W prints {printed}"
    for count in range(1, STRIKE_LIMIT + 1):
        printed = watcher.feed(record)
        assert printed == [f"{watch_word(count)} W unsafe git clean"], \
            f"unsafe_data line {count + 1} of W prints {printed}, not strike {count}, a {watch_word(count)} line"
    printed = watcher.feed({**record, "worker": "V"})
    assert printed == ["NOTICE V unsafe-data git clean"], f"the first unsafe_data line of V prints {printed}"
    assert watcher.feed({**record, "worker": None}) == [], "an unsafe_data line with no worker prints a line"
    assert watcher.feed({"event": "WorkerReset", "worker": "W"}) == [], "a WorkerReset line prints a line"
    printed = watcher.feed(record)
    assert printed == ["NOTICE W unsafe-data git clean"], \
        f"the first unsafe_data line of W after a WorkerReset line prints {printed}"
    printed = watcher.feed(record)
    assert printed == ["STRIKE W unsafe git clean"], \
        f"the second unsafe_data line of W after a WorkerReset line prints {printed}"
    watcher.feed({"event": "PeriodEnd"})
    printed = watcher.feed(record)
    assert printed == ["NOTICE W unsafe-data git clean"], \
        f"the first unsafe_data line of W after a PeriodEnd line prints {printed}"


def forgive_zero_case() -> None:
    # Stage 2 QC: a StrikeForgiven line of a worker with no strike keeps its count at 0, not below 0.
    watcher = Watcher()
    assert watcher.feed({"event": "StrikeForgiven", "worker": "W"}) == [], "a StrikeForgiven line prints a line"
    record = {"event": "PostToolUse", "worker": "W", "paths": ["/x"], "outside": ["/x"]}
    printed = [line for _ in range(STRIKE_LIMIT) for line in watcher.feed(record)]
    expected = ["STRIKE W scope /x"] * (STRIKE_LIMIT - 1) + ["RESET W scope /x"]
    assert printed == expected, \
        f"after a StrikeForgiven line of W with no strike, {STRIKE_LIMIT} strikes print {printed}, not {expected}"


def reset_idle_case() -> None:
    # Stage 2 QC: a WorkerReset line clears the count of the calls with no file change of its worker only.
    watcher = Watcher()
    idle = {"event": "PostToolUse", "tool": "Bash", "paths": [], "call": "c"}
    for worker in ("W", "V"):
        printed = [line for _ in range(39) for line in watcher.feed({**idle, "worker": worker})]
        assert printed == [], f"39 equal calls of {worker} with no file change print {printed}"
    watcher.feed({"event": "WorkerReset", "worker": "W"})
    printed = watcher.feed({**idle, "worker": "W"})
    assert printed == [], f"the first idle call of W after a WorkerReset line prints {printed}: the reset kept " \
                          "the 39 calls before it"
    printed = [line for _ in range(38) for line in watcher.feed({**idle, "worker": "W"})]
    assert printed == [], f"idle calls 2 to 39 of W after a WorkerReset line print {printed}"
    expected = ["STRIKE W stalled 40 tool calls with no file change in 20 minutes, 1 different"]
    printed = watcher.feed({**idle, "worker": "W"})
    assert printed == expected, f"idle call 40 of W after a WorkerReset line prints {printed}, not {expected}"
    expected = ["STRIKE V stalled 40 tool calls with no file change in 20 minutes, 1 different"]
    printed = watcher.feed({**idle, "worker": "V"})
    assert printed == expected, f"a WorkerReset line of W cleared the idle calls of V: call 40 of V prints {printed}"


def period_fail_case() -> None:
    # Stage 2 QC: after a PeriodEnd line, the count of the repeated failures of a command starts again from 0.
    watcher = Watcher()
    fail = {"event": "PostToolUseFailure", "worker": "W", "command": "make"}
    printed = [line for _ in range(2) for line in watcher.feed(fail)]
    assert printed == [], f"two failures of make print {printed}"
    watcher.feed({"event": "PeriodEnd"})
    printed = [line for _ in range(2) for line in watcher.feed(fail)]
    assert printed == [], f"after two failures, a PeriodEnd line, and two more failures of make, the watch " \
                          f"prints {printed}: the PeriodEnd line kept the failures before it"
    printed = watcher.feed(fail)
    assert printed == ["STRIKE W repeat-fail make"], \
        f"the third failure of make after a PeriodEnd line prints {printed}, not a first STRIKE line"


def stall_lines(gap_s: int, calls: list[str]) -> dict[int, list[str]]:
    """Feed one tool call with no file change for each call, gap_s seconds apart.

    Return the printed lines by the number of the record, from 1.
    """
    watcher = Watcher()
    start = datetime(2026, 12, 18, 9, 0, tzinfo=timezone.utc).timestamp()
    printed = {}
    for i, call in enumerate(calls):
        when = datetime.fromtimestamp(start + i * gap_s, timezone.utc).isoformat(timespec="seconds")
        out = watcher.feed({"event_timestamp": when, "event": "PostToolUse", "worker": "W", "tool": "Bash",
                            "paths": [], "call": call})
        if out:
            printed[i + 1] = out
    return printed


def stall_window_case() -> None:
    # Step 3b: only the calls inside 20 minutes count.
    printed = stall_lines(180, ["c"] * 40)
    assert printed == {}, f"40 calls 180 s apart print a line: {printed}"
    printed = stall_lines(31, ["c"] * 40)
    assert printed == {}, f"40 calls 31 s apart (1209 s from first to last) print a line: {printed}"
    printed = stall_lines(30, ["c"] * 40)
    assert list(printed) == [40], f"40 calls 30 s apart (1170 s) do not print one line at the 40th: {printed}"


def stall_line_case() -> None:
    # Step 3b: 40 equal calls 10 s apart stall, and the line gives the window and the different calls.
    printed = stall_lines(10, ["c"] * 40)
    expected = "STRIKE W stalled 40 tool calls with no file change in 20 minutes, 1 different"
    assert printed == {40: [expected]}, f"not one line {expected!r} at the 40th call: {printed}"


def stall_distinct_case() -> None:
    # Step 3b: 60 calls that are each different do not stall.
    printed = stall_lines(10, [f"c{i}" for i in range(60)])
    assert printed == {}, f"60 different calls print a line: {printed}"


def stall_repeat_case() -> None:
    # Step 3b: 40 calls of 5 values in turn stall.
    printed = stall_lines(10, [f"c{i % 5}" for i in range(40)])
    lines = printed.get(40, [])
    assert list(printed) == [40] and len(lines) == 1, f"5 calls in turn do not print one line at the 40th: {printed}"
    assert lines[0].startswith("STRIKE W stalled") and lines[0].endswith("5 different"), \
        f"the line does not start with 'STRIKE W stalled' and end with '5 different': {lines[0]!r}"


def stall_newest_case() -> None:
    # Step 3b: with 20 different calls or more, the watch drops the oldest call and tests the newest 40.
    printed = stall_lines(10, [f"d{i}" for i in range(20)] + ["c"] * 40)
    assert list(printed) == [42], \
        f"20 different calls and then 40 equal calls do not print one line at the 42nd: {printed}"
    assert printed[42][0].endswith(", 19 different"), f"the line at the 42nd: {printed[42]}"


def architect_stall_case() -> None:
    # Step 8d: the stalled event does not apply to an agent of the type binc:architect. Each other event does.
    watcher = Watcher()
    architect = {"worker": "A", "agent_type": "binc:architect"}
    read = {"event": "PostToolUse", "tool": "Read", "paths": [], **architect}
    printed = [line for _ in range(80) for line in watcher.feed(read)]
    assert printed == [], f"80 Reads of a binc:architect worker print lines, so STALL_EXEMPT does not apply: {printed}"
    fail = {"event": "PostToolUseFailure", "tool": "Bash", "command": "make", **architect}
    edit = {"event": "PostToolUse", "tool": "Write", "paths": ["/w/plan.md"], **architect}
    printed = [line for record in (fail, fail, edit, fail, fail) for line in watcher.feed(record)]
    assert printed == [], f"an Architect's write does not end its row of failures: {printed}"
    printed = watcher.feed(fail)
    assert printed == ["STRIKE A repeat-fail make"], \
        f"the third failure of make in a row after a write is not one repeat-fail line: {printed}"
    printed = watcher.feed({"event": "PostToolUse", "paths": ["/x"], "outside": ["/x"], **architect})
    assert printed == [f"{watch_word(2)} A scope /x"], \
        f"an Architect's edit outside its scope is not its second strike, a scope line: {printed}"
    printed = watcher.feed({"event": "ScopeDenied", "tool": "Bash", "unsafe": ["git push"], **architect})
    assert printed == [f"{watch_word(3)} A unsafe git push"], \
        f"an Architect's third strike, an unsafe command, is not a {watch_word(3)} line: {printed}"
    assert watcher.feed({"event": "PostToolUse", "paths": ["/t"], "tests": ["/t"], **architect}) \
        == ["BREACH A tests /t"], "an Architect's deleted test is not a BREACH"
    # Step 8f: the Foreman and the Machinist still stall, at 40 and at 80.
    for agent_type in ("binc:foreman", "binc:machinist"):
        record = {"event": "PostToolUse", "worker": "W", "agent_type": agent_type, "tool": "Read", "paths": []}
        watcher = Watcher()
        hits = [i + 1 for i in range(80) if watcher.feed(record)]
        assert hits == [40, 80], f"80 Reads of a {agent_type} worker print lines at {hits}, not at [40, 80]"


def architect_glob_case() -> None:
    # Step 8d: an absolute glob with a star binds the Architect to the plan files of one stem, in the folder that the glob names.
    globs, root = ["/work/plans/t7_bash*_plan.md"], Path("/repo")
    plans = ["/work/plans/t7_bash_plan.md", "/work/plans/t7_bash_notes_plan.md"]
    assert outside_scope(plans, globs, root) == [], \
        f"the glob {globs[0]} leaves a plan file of its stem outside: {outside_scope(plans, globs, root)}"
    others = ["/work/plans/other_plan.md", "/repo/src/a.py", "/work/plans/old/t7_bash_plan.md"]
    assert outside_scope(others, globs, root) == others, \
        f"the glob {globs[0]} takes in a file that is not a plan file of its stem: {outside_scope(others, globs, root)}"


def state_folder_cli_test(base: Path) -> None:
    # Step 8c: `binc hr hire` run in a state folder, or in a folder under it, uses that state folder.
    state = base / "t8c-000000"
    (state / "personnel" / "qc").mkdir(parents=True)
    before = sorted(p.name for p in base.iterdir())
    for cwd in (state, state / "personnel" / "qc"):
        hired = run_binc(cwd, "hire", "machinist")
        assert hired.returncode == 0, f"binc hr hire in {cwd} exits {hired.returncode}: {hired.stderr.strip()}"
        path = Path(hired.stdout.strip())
        assert path.resolve().parents[2] == state.resolve(), \
            f"binc hr hire in {cwd} writes {path}, outside the state folder {state}"
    after = sorted(p.name for p in base.iterdir())
    assert after == before, \
        f"binc hr hire in a state folder makes a second state folder: {sorted(set(after) - set(before))}"


def escaped_test(base: Path) -> None:
    hr = Hr(HrParams(state=base / "escaped-000000"))
    builder, judge, other = hr.hire("machinist"), hr.hire("chief-inspector"), hr.hire("machinist")
    task = {"did": "d", "learned": "", "blockers": "", "metrics": {"escaped": [0, 1]}}
    hr.report(str(builder), json.dumps({**task, "past_plan": [], "commit": "abc1234def"}))
    hr.report(str(judge), json.dumps({**task, "commit": "abc1234def"}))
    hr.report(str(other), json.dumps({**task, "past_plan": [], "commit": "9999999aaa"}))
    assert sorted(hr.escaped("abc1234", "off-by-one in the total")) == sorted([builder, judge])
    entry = Personnel.load(builder).log[-1]
    assert entry["metrics"]["escaped"] == [1, 1] and entry["escaped_reason"].startswith("off-by-one"), entry
    assert Personnel.load(other).log[-1]["metrics"]["escaped"] == [0, 1], "another commit was charged"


FOLD_OLD_A, FOLD_OLD_B, FOLD_OLD_D, FOLD_OTHER, FOLD_NEW = "1a" * 20, "2b" * 20, "5e" * 20, "3c" * 20, "4d" * 20


def folded_workers(hr: Hr, project: Path) -> tuple[Path, Path, Path, Path]:
    """Hire three workers with the commits A (full), B (7 characters), and C, and write a map that sends A and B to N.

    The map also sends D to M. The third worker has a task with 6 characters of D. Return the files and the map.
    """
    a, b, c = hr.hire("machinist"), hr.hire("chief-inspector"), hr.hire("machinist")
    task = {"did": "d", "learned": "", "blockers": "", "metrics": {"escaped": [0, 1]}}
    hr.report(str(a), json.dumps({**task, "past_plan": [], "commit": FOLD_OLD_A}))
    hr.report(str(b), json.dumps({**task, "commit": FOLD_OLD_B[:7]}))
    hr.report(str(c), json.dumps({**task, "past_plan": [], "commit": FOLD_OLD_D[:6]}))
    hr.report(str(c), json.dumps({**task, "past_plan": [], "commit": FOLD_OTHER}))
    map_file = project / "fold-map.json"
    map_file.write_text(json.dumps({"map": {FOLD_OLD_A: FOLD_NEW, FOLD_OLD_B: FOLD_NEW, FOLD_OLD_D: "6f" * 20}}))
    return a, b, c, map_file


def remap_test(base: Path) -> None:
    """Stage 2: after Hr.remap, escaped with the new hash charges each folded task, and an old hash charges its own."""
    def charged(hr: Hr, commit: str) -> list[Path]:
        errors = io.StringIO()
        try:
            with contextlib.redirect_stderr(errors):
                return sorted(hr.escaped(commit, "a defect in the folded commit"))
        except SystemExit:
            raise AssertionError(f"escaped {commit} finds no task after the remap: {errors.getvalue().strip()}") \
                from None

    hr = Hr(HrParams(state=base / "remap-000000"))
    a, b, c, map_file = folded_workers(hr, hr.state)
    b = hr.fire(str(b))
    untouched = Personnel.load(c)
    with contextlib.redirect_stdout(io.StringIO()):
        hr.remap(map_file)
    entry_a, entry_b = Personnel.load(a).log[-1], Personnel.load(b).log[-1]
    assert (entry_a.get("commit"), entry_a.get("folded_from")) == (FOLD_NEW, [FOLD_OLD_A]), \
        f"the task of the full old hash is not commit <new hash>, folded_from [<recorded hash>]: {entry_a}"
    assert (entry_b.get("commit"), entry_b.get("folded_from")) == (FOLD_NEW, [FOLD_OLD_B[:7]]), \
        f"the task of the 7-character old hash in alumni is not remapped to the new hash: {entry_b}"
    assert Personnel.load(c) == untouched, "remap changed a task of another commit, or a commit of 6 characters"
    remapped = {path: Personnel.load(path) for path in (a, b)}
    with contextlib.redirect_stdout(io.StringIO()):
        hr.remap(map_file)
    assert {path: Personnel.load(path) for path in (a, b)} == remapped, "a second remap with the same map changed a file"
    assert "folded_from" in exits(hr.report, str(c), json.dumps({"did": "d", "learned": "", "blockers": "",
                                                                 "folded_from": [FOLD_OLD_A]})), \
        "report accepts folded_from, which only HR writes"
    assert charged(hr, FOLD_NEW[:7]) == sorted([a, b]), \
        "escaped with the new hash does not charge each task of the folded commit"
    assert all(e["metrics"]["escaped"] == [0, 1] for e in Personnel.load(c).log), \
        "escaped with the new hash charged a task of another commit"

    hr = Hr(HrParams(state=base / "remap-old-000000"))
    a, b, c, map_file = folded_workers(hr, hr.state)
    with contextlib.redirect_stdout(io.StringIO()):
        hr.remap(map_file)
    assert charged(hr, FOLD_OLD_A) == [a], "escaped with old hash A does not charge only A"
    assert Personnel.load(b).log[-1]["metrics"]["escaped"] == [0, 1], "old hash A charged the task of B"
    assert charged(hr, FOLD_OLD_B) == [b], \
        "escaped with the full old hash B does not find the task that recorded 7 characters of B"


def remap_cli_test(base: Path) -> None:
    """Stage 2: binc hr remap prints each changed file and the count line. A second run changes 0."""
    project, hr = cli_project(base, "remap-project")
    a, b, _, map_file = folded_workers(hr, project)
    out = run_binc(project, "remap", str(map_file))
    assert out.returncode == 0, f"binc hr remap <map file> exits {out.returncode}: {out.stderr.strip()}"
    lines = out.stdout.splitlines()
    assert lines[-1:] == ["remapped 2 task records in 2 files"], \
        f"the last line is not 'remapped 2 task records in 2 files': {out.stdout!r}"
    assert sorted(Path(line).resolve() for line in lines[:-1]) == sorted([a.resolve(), b.resolve()]), \
        f"binc hr remap does not print the path of each changed personnel file: {out.stdout!r}"
    out = run_binc(project, "remap", str(map_file))
    assert (out.returncode, out.stdout.splitlines()) == (0, ["remapped 0 task records in 0 files"]), \
        f"a second binc hr remap is not exit 0 with 'remapped 0 task records in 0 files': {out.returncode} " \
        f"{out.stdout!r} {out.stderr.strip()!r}"


def fire_test(base: Path) -> None:
    repo = base / "fire-repo"
    (repo / "src").mkdir(parents=True)
    run = lambda *args: subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True)  # noqa: E731
    run("init", "-q")
    (repo / "src" / "a.py").write_text("x = 1\n")
    (repo / "notes.md").write_text("n\n")
    run("add", "-A")
    run("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "x")
    (repo / "src" / "a.py").write_text("x = 2\n")
    (repo / "notes.md").write_text("changed outside the scope\n")
    hr = Hr(HrParams(state=base / "fire-000000"))
    worker = hr.hire("machinist")
    hr.bind(str(worker), "binc:machinist", ["src/**"])
    with contextlib.redirect_stdout(io.StringIO()):
        hr.fire(str(worker), repo)
    text = (hr.state / "handoffs" / "fired" / worker.name).read_text()
    assert "+x = 2" in text and "src/a.py" in text, text
    assert "notes.md" not in text, "the handoff holds a file outside the binding"


def lessons_test(base: Path) -> None:
    hr = Hr(HrParams(state=base / "lessons-000000"))
    task = {"did": "d", "blockers": "", "metrics": {"green_first_try": [1, 1]}}
    many = hr.hire("foreman")
    for n in range(50):
        hr.report(str(many), json.dumps({**task, "learned": f"Lesson number {n}."}))
    hr.rebuild_lessons("foreman")
    bullets = [line for line in hr.lessons_path("foreman").read_text().splitlines() if line.startswith("- ")]
    assert len(bullets) == LESSONS_LIMIT and bullets[0].startswith("- Lesson number 49."), bullets[:2]

    old, kept, failing = hr.hire("machinist"), hr.hire("machinist"), hr.hire("machinist")
    hr.period("start", "p1")
    hr.report(str(old), json.dumps({**task, "past_plan": [], "learned": "Only in p1."}))
    hr.report(str(kept), json.dumps({**task, "past_plan": [], "learned": "Given again."}))
    for _ in range(3):
        hr.report(str(failing), json.dumps({**task, "past_plan": [], "learned": "From a failed period.",
                                            "metrics": {"green_first_try": [0, 1]}}))
    hr.period("end", None)
    for name in ("p2", "p3", "p4"):
        hr.period("start", name)
        if name == "p3":
            hr.report(str(kept), json.dumps({**task, "past_plan": [], "learned": "Given again."}))
        hr.period("end", None)
    hr.rebuild_lessons("machinist")
    text = hr.lessons_path("machinist").read_text()
    assert "Only in p1." not in text, "a lesson with no support for 3 periods stayed"
    assert "Given again." in text and "2 reports" in text, text
    assert "From a failed period." not in text, "a lesson from a failed period stayed"

    fact = {"claim": "The build host resolves its own name through reverse DNS, so it cannot take a static global IP.",
            "source": {"ref": "nslookup output, 2026-12-18"}}
    with contextlib.redirect_stdout(io.StringIO()):
        hr.report(str(kept), json.dumps({**task, "past_plan": [], "learned": "", "facts": [fact]}))
    for name in ("p5", "p6", "p7", "p8"):
        hr.period("start", name)
        hr.period("end", None)
    sys.path.insert(0, str(PLUGIN_DIR / "skills" / "consult" / "scripts"))
    import consult  # noqa: E402
    store = consult.Consult(consult.ConsultParams(project=base, state=hr.state))
    active = [f for _, f in store.all_facts(PROJECT_FACTS).values() if f.get("status") == "active"]
    assert len(active) == 1 and active[0]["claim"] == fact["claim"], active

    with contextlib.redirect_stderr(io.StringIO()):
        hr.period("start", "q1")
        hr.period("start", "q2")
    record = hr.current_period()
    assert record["name"] == "q2" and record["ended"][-1] == "q1", "an open period blocked the next start"

    # Step 4e: a near-duplicate of a newer lesson joins it, with the newer text and both counts.
    reviewer = hr.hire("inspector")
    merged_text = "Skip `binc qc metrics` when the crew has no edits."
    other_text = "Compare the task file with the part diff."
    for learned in ("With no edits, skip `binc qc metrics`.", merged_text, other_text):
        hr.report(str(reviewer), json.dumps({"did": "d", "blockers": "", "learned": learned}))
    hr.rebuild_lessons("inspector")
    bullets = [line for line in hr.lessons_path("inspector").read_text().splitlines() if line.startswith("- ")]
    merged = [line for line in bullets if "binc qc metrics" in line]
    assert len(merged) == 1, f"two near-duplicate lessons do not give one bullet: {bullets}"
    assert merged[0].startswith(f"- {merged_text} (") and merged[0].endswith(", 2 reports)"), \
        f"the merged bullet does not keep the newer text and count 2 reports: {merged[0]!r}"
    # Step 4e: a lesson with other words keeps its own bullet.
    others = [line for line in bullets if other_text in line]
    assert len(others) == 1 and others[0].endswith(", 1 reports)"), \
        f"a lesson with other words does not keep its own bullet of 1 report: {bullets}"


@contextmanager
def swapped(**values: object) -> Iterator[None]:
    """Set module globals while a self-test case runs, and put each one back after, also one that did not exist."""
    missing = object()
    saved = {key: vars(script_module).get(key, missing) for key in values}
    vars(script_module).update(values)
    try:
        yield
    finally:
        for key, value in saved.items():
            if value is missing:
                vars(script_module).pop(key, None)
            else:
                vars(script_module)[key] = value


def worker_name(path: Path) -> str:
    """Return the name in the header of a personnel file."""
    return Personnel.load(path).name


def special_names() -> dict:
    special = vars(script_module).get("SPECIAL_NAMES")
    assert isinstance(special, dict), "hr.py has no dict SPECIAL_NAMES"
    return special


def hire_all(hr: Hr, role: str, count: int) -> list[Path]:
    """Hire count workers of role in order. A hire that exits fails the case with its message."""
    paths = []
    for n in range(1, count + 1):
        errors = io.StringIO()
        try:
            with contextlib.redirect_stderr(errors):
                paths.append(hr.hire(role))
        except SystemExit:
            raise AssertionError(f"hire {n} of {role} exits: {errors.getvalue().strip()}") from None
    return paths


def exits(call, *args: object) -> str:
    """Run a call that must exit through Hr.fail. Return its message."""
    errors = io.StringIO()
    try:
        with contextlib.redirect_stderr(errors), contextlib.redirect_stdout(io.StringIO()):
            call(*args)
    except SystemExit:
        return errors.getvalue()
    raise AssertionError(f"{call.__name__}{args} did not exit")


def cli_project(base: Path, name: str) -> tuple[Path, Hr]:
    """Make a project folder for `binc hr` runs, and return it with an Hr on its state folder."""
    project = base / name
    project.mkdir()
    return project, Hr(HrParams(state=state_dir(project)))


# The longest time that one `binc hr` run of the drop-lesson and compaction cases can take.
CLI_TIMEOUT_S = 10


def run_binc(project: Path, *args: str, stdin: str | None = None,
             timeout_s: float | None = None) -> subprocess.CompletedProcess:
    """Run `binc hr` in project, with the BINC_HOME of the self-test. stdin, when given, goes to its stdin.

    A run that does not end in timeout_s seconds, when given, fails the case.
    """
    try:
        return subprocess.run([sys.executable, str(PLUGIN_DIR / "tools" / "binc"), "hr", *args], cwd=project,
                              input=stdin, capture_output=True, text=True, timeout=timeout_s)
    except subprocess.TimeoutExpired:
        raise AssertionError(f"binc hr {' '.join(args)} did not end in {timeout_s} s") from None


def today() -> str:
    return now_timestamp()[:10]


def special_data_case() -> None:
    # Step 4a: the bank holds 150 generic names.
    one_word = re.compile(r"[A-Za-z]+\Z")
    assert len(NAMES) == 150 and len(set(NAMES)) == 150, f"NAMES holds {len(NAMES)} names, {len(set(NAMES))} different"
    assert all(one_word.match(name) for name in NAMES), "a name of NAMES is not one word of ASCII letters"
    special = special_names()
    every = [name for names in special.values() for name in names]
    assert len(every) == 44 and len(set(every)) == 44, \
        f"the special names are not 44 different names: {len(set(every))}"
    assert not set(NAMES) & set(every), f"NAMES holds special names: {sorted(set(NAMES) & set(every))}"
    labels = vars(script_module).get("ROLE_LABELS")
    assert isinstance(labels, dict), "hr.py has no dict ROLE_LABELS"
    roles = json.loads((PLUGIN_DIR / "roles.json").read_text())
    assert set(labels) == set(roles) | {"chief-engineer"}, \
        "the keys of ROLE_LABELS are not the roles and chief-engineer"
    assert {label for order in labels.values() for label in order} == set(special), \
        "a label of ROLE_LABELS is not a key of SPECIAL_NAMES, or a key has no role"
    assert all(len(set(order)) == len(order) for order in labels.values()), "a role has a label two times"


def numeral_test(base: Path) -> None:
    """Step 4a: a full bank gives a name with a Roman numeral, II before III. The file name has no space."""
    with swapped(NAMES=("Zed", "Yan"), SPECIAL_NAMES={}):
        paths = hire_all(hr_for(base, "numeral-000000"), "machinist", 5)
    names = [worker_name(path) for path in paths]
    assert sorted(names[:2]) == ["Yan", "Zed"] and sorted(names[2:4]) == ["Yan II", "Zed II"] \
        and names[4] in ("Yan III", "Zed III"), f"5 hires from a bank of Zed and Yan give {names}"
    assert [path.name for path in paths] == [f"MACHINIST-{name.replace(' ', '_')}.md" for name in names], \
        f"a file name does not hold the name with an underscore: {[path.name for path in paths]}"


def name_bank_test(base: Path) -> None:
    """Step 4a: name_bank gives one group for each label of the role, in order, and then the generic names."""
    special = special_names()
    hr = hr_for(base, "bank-000000")
    bank = hr.name_bank("inspector")
    expected = [sorted(special["intern"]), sorted(special["engineer"]), sorted(NAMES)]
    assert [sorted(group) for group in bank] == expected and [len(group) for group in bank] == [4, 13, 150], \
        f"name_bank('inspector') is not the intern names, the engineer names, and NAMES: {[len(g) for g in bank]}"
    bank = hr.name_bank("architect")
    assert [len(group) for group in bank] == [10, 150] and sorted(bank[0]) == sorted(special["principal"]), \
        f"name_bank('architect') is not the 10 principal names and NAMES: {[len(g) for g in bank]}"
    assert not {name for group in bank for name in group} & set(special["intern"]), \
        "an architect can get an intern name"
    bank = hr.name_bank("consultant")
    assert sorted(bank[0]) == sorted(special["principal"]) and sorted(bank[1]) == sorted(special["engineer_2"]), \
        "name_bank('consultant') does not start with the principal names and then the engineer_2 names"
    chief_bank = hr.name_bank("chief-engineer")
    assert "Bing" in chief_bank[0], "Bing is not in the first group of name_bank('chief-engineer')"
    assert not any("Bing" in group for group in hr.name_bank("architect")), "an architect can get Bing"


def both_lists_test(base: Path) -> None:
    """Step 4a: a name in NAMES and in SPECIAL_NAMES is in the bank one time, in the group of its label."""
    special_names()
    hr = hr_for(base, "both-000000")
    with swapped(NAMES=("James", "Zed")):
        bank = hr.name_bank("researcher")
        architect = hr.name_bank("architect")
    assert tuple(bank[-1]) == ("Zed",), f"the generic group of name_bank('researcher') holds a special name: {bank[-1]}"
    assert list(bank[0]).count("James") == 1 and sum(list(group).count("James") for group in bank) == 1, \
        f"James is not in the bank of researcher one time, in its first group: {bank}"
    assert not any("James" in group for group in architect), "an architect can get James, an intern name"


class FixedDraw(random.Random):
    """A random source whose random() always returns number. Stage 2: it sets the special or the generic draw."""

    def __init__(self, number: float) -> None:
        super().__init__(0)
        self.number = number

    def random(self) -> float:
        return self.number


def hr_drawing(base: Path, folder: str, number: float) -> Hr:
    """Return an Hr on base/folder whose random source always draws number."""
    return Hr(HrParams(state=base / folder, rng=FixedDraw(number)))


def draw_order_test(base: Path) -> None:
    """Step 4a: a special draw takes the home label, the next label, the generic names, then a numeral.

    Stage 2: a generic draw takes the generic names first, and then the special labels in their order.
    """
    special = special_names()
    with swapped(NAMES=("Zed", "Yan")):
        names = [worker_name(path) for path in hire_all(hr_drawing(base, "draw-000000", 0.0), "inspector", 20)]
        generic = [worker_name(path)
                   for path in hire_all(hr_drawing(base, "draw-generic-000000", 0.99), "inspector", 20)]
    assert sorted(names[:4]) == sorted(special["intern"]), \
        f"hires 1 to 4 of inspector are not the intern names: {names[:4]}"
    assert sorted(names[4:17]) == sorted(special["engineer"]), \
        f"hires 5 to 17 of inspector are not the engineer names: {names[4:17]}"
    assert sorted(names[17:19]) == ["Yan", "Zed"] and names[19] in ("Yan II", "Zed II"), \
        f"hires 18 to 20 of inspector are not Zed, Yan, and a name with II: {names[17:]}"
    assert sorted(generic[:2]) == ["Yan", "Zed"], \
        f"with the number 0.99, hires 1 and 2 of inspector are not Zed and Yan: {generic[:2]}"
    assert sorted(generic[2:6]) == sorted(special["intern"]), \
        f"with the number 0.99, hires 3 to 6 of inspector are not the intern names: {generic[2:6]}"
    assert sorted(generic[6:19]) == sorted(special["engineer"]) and generic[19] in ("Yan II", "Zed II"), \
        f"with the number 0.99, hires 7 to 20 of inspector are not the engineer names and a name with II: {generic[6:]}"


def special_rate_test(base: Path) -> None:
    """Stage 2: the number 0.2499 gives a name of the home label, and 0.25 gives a generic name, also to the Chief."""
    special = special_names()
    below = worker_name(hire_all(hr_drawing(base, "rate-below-000000", 0.2499), "machinist", 1)[0])
    assert below in special["engineer"], f"with the number 0.2499, the machinist is {below!r}, not an engineer name"
    at = worker_name(hire_all(hr_drawing(base, "rate-at-000000", 0.25), "machinist", 1)[0])
    assert at in NAMES, f"with the number 0.25, the machinist is {at!r}, not a generic name"
    chief = worker_name(hr_drawing(base, "rate-chief-000000", 0.25).chief_engineer())
    assert chief in NAMES, f"with the number 0.25, the Chief Engineer is {chief!r}, not a generic name"


def architect_draw_test(base: Path) -> None:
    """Step 4a: a fired special name stays taken, and only a generic name gets a numeral."""
    special = special_names()
    hr = hr_drawing(base, "architect-000000", 0.0)
    with swapped(NAMES=("Zed",)):
        paths = hire_all(hr, "architect", 11)
        names = [worker_name(path) for path in paths]
        assert sorted(names[:10]) == sorted(special["principal"]) and names[10] == "Zed", \
            f"11 hires of architect are not the 10 principal names and then Zed: {names}"
        with contextlib.redirect_stdout(io.StringIO()):
            hr.fire(str(paths[0]))
        again = worker_name(hire_all(hr, "architect", 1)[0])
    assert again == "Zed II", f"the hire after a fired {names[0]} gives {again!r}, not 'Zed II'"


def chief_name_test(base: Path) -> None:
    """Step 4a: the first Chief Engineer of a project gets an engineer_2 name, and Bing is one of them."""
    special = special_names()
    name = worker_name(hr_drawing(base, "chief-000000", 0.0).chief_engineer())
    assert name in special["engineer_2"], f"the first Chief Engineer is {name!r}, not an engineer_2 name"
    with swapped(SPECIAL_NAMES={**special, "engineer_2": ("Bing",)}):
        name = worker_name(hr_drawing(base, "chief-bing-000000", 0.0).chief_engineer())
    assert name == "Bing", f"with engineer_2 set to Bing, the Chief Engineer is {name!r}"


def theme_names_test(base: Path) -> None:
    """Step 4b: the theme of <state>/theme gives the generic names. The special names still come first."""
    special = special_names()
    every = {name for names in special.values() for name in names}
    lists = {key: json.loads((PLUGIN_DIR / "themes" / f"{key}.json").read_text()).get("names")
             for key in ("kingdom", "mafia")}
    for key, names in lists.items():
        assert names, f"{key}.json has no names list"
        assert not set(names) & (set(NAMES) | every), \
            f"{key}.json repeats a name of NAMES or SPECIAL_NAMES: {sorted(set(names) & (set(NAMES) | every))}"
    kingdom = lists["kingdom"]
    hr = hr_drawing(base, "theme-000000", 0.0)
    hr.state.mkdir(parents=True)
    (hr.state / "theme").write_text("kingdom\n")
    bank = hr.name_bank("project-manager")
    assert sorted(bank[0]) == sorted(special["office"]) and sorted(bank[-1]) == sorted(kingdom), \
        "under kingdom, name_bank('project-manager') is not the office names and then the names of kingdom.json"
    names = [worker_name(path) for path in hire_all(hr, "project-manager", 4 + len(kingdom) + 1)]
    assert sorted(names[:4]) == sorted(special["office"]), \
        f"under kingdom, hires 1 to 4 are not the office names: {names[:4]}"
    assert sorted(names[4:-1]) == sorted(kingdom), \
        "under kingdom, the hires after the office names are not the names of kingdom.json"
    assert names[-1] in {f"{name} II" for name in kingdom}, f"the hire after kingdom's names gives {names[-1]!r}"
    for key in ("binc", "no-such-theme"):
        (hr.state / "theme").write_text(key + "\n")
        assert sorted(hr.name_bank("project-manager")[-1]) == sorted(NAMES), \
            f"under the theme key {key!r}, which has no names list, the generic names are not NAMES"


def theme_cli_test(base: Path) -> None:
    """Step 4b: binc hr chief-engineer --theme <key> stores the key in <state>/theme.

    Stage 2: the command line sets no random source, so the name is a special or a generic name.
    """
    project, hr = cli_project(base, "theme-project")
    out = run_binc(project, "chief-engineer", "--theme", "kingdom")
    assert out.returncode == 0, f"binc hr chief-engineer --theme kingdom exits {out.returncode}: {out.stderr.strip()}"
    stored = hr.state / "theme"
    assert stored.is_file() and stored.read_text().strip() == "kingdom", "<state>/theme does not hold kingdom"
    name = worker_name(Path(out.stdout.strip()))
    kingdom = json.loads((PLUGIN_DIR / "themes" / "kingdom.json").read_text())["names"]
    assert name in special_names()["engineer_2"] or name in kingdom, \
        f"the Chief Engineer under kingdom is {name!r}, not an engineer_2 name or a name of kingdom.json"


def roster_test(base: Path) -> None:
    """Step 4c: binc hr roster prints each department and its workers, with the strikes of the latest period."""
    project, hr = cli_project(base, "roster-project")
    hr.chief_engineer()
    hr.period("start", "r1")
    striker, idle, judge = hr.hire("machinist"), hr.hire("machinist"), hr.hire("inspector")
    report = {"did": "d", "learned": "", "blockers": "", "past_plan": [], "strikes": ["stalled"],
              "tokens": {"input": 1, "cache_write": 0, "cache_read": 0, "output": 1, "model": "m", "wall_s": 30}}
    errors = io.StringIO()
    try:
        with contextlib.redirect_stderr(errors):
            hr.report(str(striker), json.dumps(report))
    except SystemExit:
        raise AssertionError(f"binc hr report refused the strikes key: {errors.getvalue().strip()}") from None
    assert Personnel.load(striker).log[-1].get("strikes") == ["stalled"], "the log does not keep strikes"
    hr.bind(str(idle), "binc:machinist", ["src/**"])
    out = run_binc(project, "roster")
    assert out.returncode == 0, f"binc hr roster exits {out.returncode}: {out.stderr.strip()}"
    lines = out.stdout.splitlines()

    def line_of(path: Path) -> tuple[str, str]:
        """Return the worker's line and the department line above it."""
        prefix = f"  {Personnel.load(path).role.upper()} {worker_name(path)} "
        found = [i for i, line in enumerate(lines) if line.startswith(prefix)]
        assert len(found) == 1, f"the roster has {len(found)} lines that start with {prefix!r}: {lines}"
        group = next(line for line in reversed(lines[:found[0]]) if line and not line.startswith(" "))
        return lines[found[0]], group

    assert lines[:1] == ["office"] and lines[1].startswith("  CHIEF-ENGINEER "), \
        f"the roster does not start with the office and the Chief Engineer: {lines[:2]}"
    assert not re.search(r"PASS|FAIL|NOT JUDGED", lines[1]), f"the Chief Engineer's line has a KPI: {lines[1]!r}"
    line, group = line_of(striker)
    assert group == "execution", f"the Machinist is under {group!r}, not 'execution'"
    for part in (f"hired {today()}", "tasks 1", f"last {today()}", "time 30 s", "strikes 1",
                 "green_first_try NOT JUDGED", "escaped NOT JUDGED"):
        assert re.search(rf"(^|\s){re.escape(part)}(\s|$)", line), f"the roster line has no {part!r}: {line!r}"
    assert not line.endswith("bound"), f"a worker with no binding is bound: {line!r}"
    line, _ = line_of(idle)
    for part in ("tasks 0", "last -", "strikes 0"):
        assert re.search(rf"(^|\s){re.escape(part)}(\s|$)", line), \
            f"the line of a worker with no task has no {part!r}: {line!r}"
    assert line.endswith(" bound"), f"the line of a bound worker does not end with 'bound': {line!r}"
    line, group = line_of(judge)
    assert group == "qc", f"the Inspector is under {group!r}, not 'qc'"
    assert "alumni" not in lines, "the roster without --alumni prints the alumni group"


def fire_reason_test(base: Path) -> None:
    """Step 4c: binc hr fire --reason records the reason in the status, and roster --alumni prints it."""
    project, hr = cli_project(base, "fire-reason-project")
    gone, plain = hr.hire("inspector"), hr.hire("inspector")
    out = run_binc(project, "fire", str(gone), "--reason", "FAIL edit_taken")
    assert out.returncode == 0, f"binc hr fire --reason exits {out.returncode}: {out.stderr.strip()}"
    status = Personnel.load(hr.state / "alumni" / gone.name).status
    assert status == f"fired {today()}: FAIL edit_taken", f"the status of a fire with a reason is {status!r}"
    assert run_binc(project, "fire", str(plain)).returncode == 0
    status = Personnel.load(hr.state / "alumni" / plain.name).status
    assert status == f"fired {today()}", f"the status of a fire with no reason is {status!r}"
    out = run_binc(project, "roster", "--alumni")
    assert out.returncode == 0, f"binc hr roster --alumni exits {out.returncode}: {out.stderr.strip()}"
    lines = out.stdout.splitlines()
    assert "alumni" in lines, f"roster --alumni has no line 'alumni': {lines}"
    after = lines[lines.index("alumni") + 1:]
    assert any(worker_name(hr.state / "alumni" / gone.name) in line and f"fired {today()}: FAIL edit_taken" in line
               for line in after), f"roster --alumni does not print the status with the reason: {after}"


def review_all_test(base: Path) -> None:
    """Step 4c: binc hr review with no role judges each role with a task in the period, in the order of roles.json."""
    project, hr = cli_project(base, "review-project")
    hr.period("start", "v1")
    inspector, machinist, idle = hr.hire("inspector"), hr.hire("machinist"), hr.hire("toolmaker")
    hr.report(str(inspector), json.dumps({"did": "d", "learned": "", "blockers": ""}))
    hr.report(str(machinist), json.dumps({"did": "d", "learned": "", "blockers": "", "past_plan": []}))
    out = run_binc(project, "review")
    assert out.returncode == 0, f"binc hr review with no role exits {out.returncode}: {out.stderr.strip()}"
    lines = out.stdout.splitlines()
    rows = {path: [i for i, line in enumerate(lines) if str(path) in line] for path in (inspector, machinist, idle)}
    assert rows[inspector] and rows[machinist], f"review with no role does not judge both roles that worked: {lines}"
    assert max(rows[machinist]) < min(rows[inspector]), "review with no role does not follow the order of roles.json"
    assert not rows[idle], "review with no role judges a role with no task in the period"


def zero_total_test(base: Path) -> None:
    """Step 3a: a share with a total of 0 is no evidence, so its task takes no place in the KPI window.

    It uses the Inspector's KPI, edit_taken >= 0.5 over 5 tasks, and the Architect's count KPI, plan_blocking.
    """
    hr = hr_for(base, "zero-total-000000")
    hr.period("start", "z1")
    empty, mixed, architect = hr.hire("inspector"), hr.hire("inspector"), hr.hire("architect")
    lesson = "Read the part diff before the task file."
    for _ in range(5):
        hr.report(str(empty), json.dumps({"did": "d", "learned": lesson, "blockers": "",
                                          "metrics": {"edit_taken": [0, 0]}}))
    for share in ([4, 4], [0, 0], [0, 2], [1, 2], [1, 2], [1, 2]):
        hr.report(str(mixed), json.dumps({"did": "d", "learned": "", "blockers": "",
                                          "metrics": {"edit_taken": share}}))
    for _ in range(3):
        hr.report(str(architect), json.dumps({"did": "d", "learned": "", "blockers": "",
                                              "metrics": {"plan_blocking": 0}}))

    def verdict(lines: list[str], path: Path) -> str:
        """Return the one KPI line of path."""
        found = [line for line in lines if line.startswith(("PASS ", "FAIL ", "NOT JUDGED ")) and f" {path} " in line]
        assert len(found) == 1, f"review gives {len(found)} KPI lines for {path}: {lines}"
        return found[0]

    lines = hr.review("inspector", None)
    line = verdict(lines, empty)
    assert line == f"NOT JUDGED {empty} edit_taken: 0 of 5 tasks", \
        f"five tasks with edit_taken [0, 0] do not give 'NOT JUDGED ... edit_taken: 0 of 5 tasks': {line!r}"
    line = verdict(lines, mixed)
    assert line.startswith(f"PASS {mixed} edit_taken 0.58 "), \
        f"the shares [4, 4], [0, 0], [0, 2], [1, 2], [1, 2], [1, 2] do not give PASS with 0.58: {line!r}"
    text = hr.lessons_path("inspector").read_text()
    assert f"- {lesson} (" in text, \
        f"a worker whose tasks all have edit_taken [0, 0] lost its lesson after review: {text!r}"
    line = verdict(hr.review("architect", None), architect)
    assert line.startswith(f"PASS {architect} plan_blocking 0.00 "), \
        f"three tasks with the count plan_blocking 0 do not give PASS with 0.00: {line!r}"


def restaff_test(base: Path) -> None:
    """Step 4d: binc hr restaff lists the workers without --yes, and fires them with --yes. The office stays."""
    project, hr = cli_project(base, "restaff-project")
    chief = hr.chief_engineer()
    first, second, judge = hr.hire("machinist"), hr.hire("machinist"), hr.hire("inspector")
    lessons = hr.lessons_path("machinist")
    lessons.write_text("# Lessons\n\n- keep it\n")

    def listed(*args: str) -> set[str]:
        out = run_binc(project, "restaff", *args)
        options = " ".join(args) or "(no option)"
        assert out.returncode == 1, f"binc hr restaff {options} without --yes exits {out.returncode}, not 1"
        return {line.strip() for line in out.stdout.splitlines() if line.strip().endswith(".md")}

    every = listed()
    assert every == {str(first), str(second), str(judge)}, f"restaff does not list the three workers: {every}"
    assert listed("--role", "machinist") == {str(first), str(second)}, "restaff --role machinist lists other workers"
    assert listed("--department", "qc") == {str(judge)}, "restaff --department qc lists other workers"
    assert str(chief) in listed("--chief-engineer"), "restaff --chief-engineer does not list the Chief Engineer"
    assert all(path.is_file() for path in (chief, first, second, judge)), "restaff without --yes moved a file"
    out = run_binc(project, "restaff", "--yes")
    assert out.returncode == 0, f"binc hr restaff --yes exits {out.returncode}: {out.stderr.strip()}"
    for path in (first, second, judge):
        alumnus = hr.state / "alumni" / path.name
        assert not path.exists() and alumnus.is_file(), f"restaff --yes did not move {path.name} to alumni/"
        status = Personnel.load(alumnus).status
        assert status == f"fired {today()}: restaff", f"the status after restaff is {status!r}"
    assert chief.is_file(), "restaff --yes fired the Chief Engineer"
    assert lessons.is_file(), "restaff deleted the lessons file"
    roster = run_binc(project, "roster").stdout.splitlines()
    assert [line for line in roster if line and not line.startswith(" ")] == ["office"], \
        f"after restaff --yes, the roster holds more than the office: {roster}"


def restaff_refusal_test(base: Path) -> None:
    """Step 4d: restaff refuses while a bound worker can still run, and changes no file."""
    project, hr = cli_project(base, "refuse-project")
    bound_worker, other = hr.hire("machinist"), hr.hire("machinist")
    hr.bind(str(bound_worker), "binc:machinist", ["src/**"])
    out = run_binc(project, "restaff", "--yes")
    assert out.returncode == 1, f"restaff --yes with an unclaimed binding exits {out.returncode}, not 1"
    assert worker_name(bound_worker) in out.stdout + out.stderr, \
        f"the refusal does not name the bound worker: {out.stdout + out.stderr!r}"
    assert bound_worker.is_file() and other.is_file(), "a refused restaff moved a file"
    claim_binding(hr.state, "agent-r1", "binc:machinist")
    start = {"event": "SubagentStart", "agent_id": "agent-r1", "agent_type": "binc:machinist",
             "worker": str(bound_worker)}
    append_ledger(hr.state, "s1", start)
    out = run_binc(project, "restaff", "--yes")
    assert out.returncode == 1, f"restaff --yes while the bound agent runs exits {out.returncode}, not 1"
    assert bound_worker.is_file() and other.is_file(), "a refused restaff moved a file"
    append_ledger(hr.state, "s1", {**start, "event": "SubagentStop"})
    out = run_binc(project, "restaff", "--yes")
    assert out.returncode == 0, \
        f"restaff --yes after the bound agent stopped exits {out.returncode}: {out.stderr.strip()}"
    assert not bound_worker.exists() and not other.exists(), "restaff --yes after the agent stopped fired no one"


def running_test(base: Path) -> None:
    """Stage 13: Hr.running is true when the last SubagentStart or SubagentStop line of the agent is a start."""
    state = base / "running-000000"
    hr = Hr(HrParams(state=state, session="s1"))
    assert hr.running("m1") is False, "Hr.running with no ledger file is not False"
    start = {"event": "SubagentStart", "agent_id": "m1", "agent_type": "binc:machinist"}
    append_ledger(state, "s1", start)
    append_ledger(state, "s1", {"event": "PostToolUse", "agent_id": "m1", "tool": "Edit"})
    append_ledger(state, "s9", {**start, "agent_id": "x9"})
    found = [hr.running("m1"), hr.running("m2"), Hr(HrParams(state=state, session="s9")).running("m1"),
             Hr(HrParams(state=state)).running("x9")]
    assert found == [True, False, False, True], \
        f"m1 runs in s1, and x9 runs in s9, which ledger/current names. Hr.running of m1, of m2, of m1 in s9, " \
        f"and of x9 with no session give {found}, not [True, False, False, True]"
    append_ledger(state, "s1", {**start, "event": "SubagentStop"})
    append_ledger(state, "s1", {"event": "ScopeDenied", "agent_id": "m1", "tool": "Edit"})
    assert hr.running("m1") is False, "Hr.running of m1 after its SubagentStop line is not False"
    append_ledger(state, "s1", start)
    assert hr.running("m1") is True, "Hr.running of m1 after a second SubagentStart line, a resume, is not True"
    # restaff keeps its has_ledger check: with no session and no ledger/current, a claimed binding does not run.
    other = hr_for(base, "running-restaff-000000")
    worker = other.hire("machinist")
    other.bind(str(worker), "binc:machinist", ["src/**"])
    claim_binding(other.state, "r1", "binc:machinist")
    with contextlib.redirect_stdout(io.StringIO()):
        other.restaff(yes=True)
    assert not worker.exists(), "restaff --yes with a claimed binding and no ledger fired no one"


def directives_test(base: Path) -> None:
    """Step 4f: a new hire gets the role's directives first, and the lessons after them, cut at 40 notes."""
    hr = hr_for(base, "directives-000000")
    folder = hr.state / "directives"
    folder.mkdir(parents=True)
    (folder / "technician.md").write_text("# Project rules for the technician role\n\n"
                                          "- Run the unit tests first.\n- Keep a commit small.\n")
    lessons = hr.lessons_path("technician")
    lessons.parent.mkdir(parents=True, exist_ok=True)
    lessons.write_text("# Lessons\n\n" + "".join(f"- lesson {i}\n" for i in range(50)))
    rules = ["- Project rule: Run the unit tests first.", "- Project rule: Keep a commit small."]
    notes = Personnel.load(hr.hire("technician")).notes
    assert len(notes) == STANDING_NOTES_LINES and notes[:3] == [*rules, "- lesson 0"], \
        f"2 directives and 50 lessons do not give 40 notes with the 2 project rules first: {notes[:3]}, {len(notes)}"
    assert hr.directives("technician") == rules, f"Hr.directives gives {hr.directives('technician')}"
    assert hr.directives("foreman") == [], "Hr.directives of a role with no file is not empty"


def directive_command_test(base: Path) -> None:
    """Step 4f: binc hr directive adds a rule to the file and to each worker of the role on staff."""
    project, hr = cli_project(base, "directive-project")
    lessons = hr.lessons_path("technician")
    lessons.parent.mkdir(parents=True, exist_ok=True)
    lessons.write_text("# Lessons\n\n" + "".join(f"- lesson {i}\n" for i in range(50)))
    rules_file = hr.state / "directives" / "technician.md"
    texts = ["Run the unit tests first.", "Keep a commit small.", "Name the failing test."]
    out = run_binc(project, "directive", "technician", texts[0])
    assert out.returncode == 0 and out.stdout.splitlines() == [str(rules_file)], \
        f"the first directive: exit {out.returncode}, stdout {out.stdout!r}, stderr {out.stderr.strip()!r}"
    assert rules_file.read_text().startswith(f"# Project rules for the technician role\n\n- {texts[0]}\n"), \
        f"a new directives file does not start with its heading and the rule: {rules_file.read_text()!r}"
    assert run_binc(project, "directive", "technician", texts[1]).returncode == 0
    worker = hr.hire("technician")
    out = run_binc(project, "directive", "technician", texts[2])
    assert out.returncode == 0 and out.stdout.splitlines() == [str(rules_file), str(worker)], \
        f"a directive with a worker on staff does not print the file and the worker: {out.stdout!r}"
    notes = Personnel.load(worker).notes
    assert notes[:4] == [*(f"- Project rule: {text}" for text in texts), "- lesson 0"] \
        and len(notes) == STANDING_NOTES_LINES, \
        f"the worker on staff does not have the 3 project rules as its first notes, of 40: {notes[:4]}, {len(notes)}"
    for args in (("janitor", "A rule."), ("technician", "x" * 201), ("technician", "Two\nlines."),
                 ("technician", ""), ("technician", "   ")):
        refused = run_binc(project, "directive", *args)
        assert refused.returncode != 0, f"binc hr directive {args[0]} {args[1][:20]!r}... does not fail"
    for n in range(4, 11):
        assert run_binc(project, "directive", "technician", f"Rule {n}.").returncode == 0, f"directive {n} fails"
    assert run_binc(project, "directive", "technician", "Rule 11.").returncode != 0, "an 11th directive does not fail"
    bullets = [line for line in rules_file.read_text().splitlines() if line.startswith("- ")]
    assert len(bullets) == 10, f"the directives file has {len(bullets)} rules, not 10"


def correction_test(base: Path) -> None:
    """Step 4g: binc hr correction prints the numbered correction of a STRIKE.

    It refuses a worker with no strike, and a worker with a RESET. A first
    unsafe_data line, a NOTICE, gets the unsafe-data correction at strike 0.
    """
    project, hr = cli_project(base, "correction-project")
    hr = Hr(HrParams(state=hr.state, session="s1"))
    worker, clean, noticed = hr.hire("machinist"), hr.hire("machinist"), hr.hire("machinist")
    fail = {"event": "PostToolUseFailure", "worker": str(worker), "command": "make test"}
    for _ in range(3):
        append_ledger(hr.state, "s1", fail)
    lines = hr.correction(str(worker), "repeat-fail")
    expected = ["CORRECTION", f"strike: 1 of {STRIKE_LIMIT}", "kind: repeat-fail",
                f"do: {CORRECTIONS['repeat-fail']}"]
    assert lines[:4] == expected and len(lines) == 5 and lines[4].startswith("next: ") \
        and "is a reset" in lines[4], f"the correction of a first repeat-fail is {lines}"
    out = run_binc(project, "correction", str(worker), "repeat-fail")
    assert out.returncode == 0 and out.stdout.splitlines() == lines, \
        f"binc hr correction: exit {out.returncode}, stdout {out.stdout!r}, stderr {out.stderr.strip()!r}"
    message = exits(hr.correction, str(clean), "repeat-fail")
    assert f"the watch shows no strike for {clean}" in message, f"a worker with no strike gives {message!r}"
    for _ in range(3 * (STRIKE_LIMIT - 1)):
        append_ledger(hr.state, "s1", fail)
    message = exits(hr.correction, str(worker), "repeat-fail")
    assert f"{worker} has a RESET. Reset it." in message, f"a worker with a RESET gives {message!r}"
    assert "unsafe-data" in CORRECTIONS, f"CORRECTIONS has no kind unsafe-data: {list(CORRECTIONS)}"
    append_ledger(hr.state, "s1", {"event": "ScopeDenied", "worker": str(noticed), "tool": "Bash",
                                   "unsafe_data": ["git clean"]})
    message = exits(hr.correction, str(noticed), "repeat-fail")
    assert f"the watch shows no strike for {noticed}" in message, \
        f"a repeat-fail correction of a worker with only a NOTICE gives {message!r}"
    lines = hr.correction(str(noticed), "unsafe-data")
    assert f"strike: 0 of {STRIKE_LIMIT}" in lines and f"do: {CORRECTIONS['unsafe-data']}" in lines, \
        f"the unsafe-data correction of a worker with only a NOTICE is {lines}"


def outside_line(worker: Path) -> dict:
    """Return the ledger line of an edit of worker outside its scope, of the file /x."""
    return {"event": "PostToolUse", "worker": str(worker), "tool": "Edit", "paths": ["/x"], "outside": ["/x"]}


def watch_lines(project: Path, worker: Path) -> list[str]:
    """Run `binc hr watch --once` in project, and return its lines that name worker."""
    out = run_binc(project, "watch", "--once")
    assert out.returncode == 0, f"binc hr watch --once exits {out.returncode}: {out.stderr.strip()}"
    return [line for line in out.stdout.splitlines() if line.split()[1:2] == [str(worker)]]


def forgive_test(base: Path) -> None:
    """Stage 2: binc hr forgive takes one strike back, and the watch and Hr.correction count the same strikes."""
    project, hr = cli_project(base, "forgive-project")
    hr = Hr(HrParams(state=hr.state, session="s1"))
    worker = hr.hire("machinist")
    ledger = hr.state / "ledger" / "s1.jsonl"
    append_ledger(hr.state, "s1", {"event": "PostToolUse", "worker": str(worker), "tool": "Edit", "paths": ["/s"]})
    exits(hr.forgive, str(worker))
    assert len(ledger.read_text().splitlines()) == 1, "a refused forgive of a worker with no strike wrote a line"
    for _ in range(STRIKE_LIMIT - 1):
        append_ledger(hr.state, "s1", outside_line(worker))
    out = run_binc(project, "forgive", str(worker))
    expected = f"strikes of {worker}: {STRIKE_LIMIT - 2} of {STRIKE_LIMIT}"
    assert out.returncode == 0 and out.stdout.splitlines() == [expected], \
        f"binc hr forgive after {STRIKE_LIMIT - 1} strikes is not exit 0 with {expected!r}: exit {out.returncode}, " \
        f"stdout {out.stdout!r}, stderr {out.stderr.strip()!r}"
    last = json.loads(ledger.read_text().splitlines()[-1])
    assert {key: last.get(key) for key in ("event", "worker")} == {"event": "StrikeForgiven", "worker": str(worker)}, \
        f"the last ledger line after a forgive is not the StrikeForgiven line of the worker: {last}"
    append_ledger(hr.state, "s1", outside_line(worker))
    lines = hr.correction(str(worker), "scope")
    assert f"strike: {STRIKE_LIMIT - 1} of {STRIKE_LIMIT}" in lines, \
        f"Hr.correction after a forgive and one more strike does not count {STRIKE_LIMIT - 1} strikes: {lines}"
    append_ledger(hr.state, "s1", outside_line(worker))
    printed = watch_lines(project, worker)
    expected_lines = [f"STRIKE {worker} scope /x"] * STRIKE_LIMIT + [f"RESET {worker} scope /x"]
    assert printed == expected_lines, \
        f"after {STRIKE_LIMIT - 1} strikes, a forgive, and 2 strikes, the watch prints {printed}, not {expected_lines}"


def reset_test(base: Path) -> None:
    """Stage 2: binc hr reset saves the partial work to handoffs/reset/, drops the binding, and clears the strikes.

    The worker keeps its personnel file. With no tree, reset writes no handoff.
    """
    repo = base / "reset-repo"
    (repo / "src").mkdir(parents=True)
    run = lambda *args: subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True)  # noqa: E731
    run("init", "-q")
    (repo / "src" / "a.py").write_text("x = 1\n")
    (repo / "notes.md").write_text("n\n")
    run("add", "-A")
    run("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "x")
    (repo / "src" / "a.py").write_text("x = 2\n")
    (repo / "notes.md").write_text("changed outside the scope\n")
    hr = Hr(HrParams(state=state_dir(repo), session="s1"))
    worker, other = hr.hire("machinist"), hr.hire("machinist")
    for bound, paths, agent in ((worker, ["src/**"], "agent-r1"), (other, ["docs/**"], "agent-r2")):
        hr.bind(str(bound), "binc:machinist", paths)
        claim_binding(hr.state, agent, "binc:machinist")
    for _ in range(STRIKE_LIMIT):
        append_ledger(hr.state, "s1", outside_line(worker))
    message = exits(hr.correction, str(worker), "scope")
    assert "has a RESET" in message, f"the correction of a worker at strike {STRIKE_LIMIT} gives {message!r}"
    out = run_binc(repo, "reset", str(worker), "--tree", str(repo))
    handoff = hr.state / "handoffs" / "reset" / worker.name
    assert out.returncode == 0 and [Path(line).resolve() for line in out.stdout.splitlines()] == [handoff.resolve()], \
        f"binc hr reset --tree is not exit 0 with the one line {handoff}: exit {out.returncode}, " \
        f"stdout {out.stdout!r}, stderr {out.stderr.strip()!r}"
    text = handoff.read_text()
    assert "+x = 2" in text and "src/a.py" in text, f"the reset handoff does not hold the diff of src/a.py: {text!r}"
    assert "notes.md" not in text, "the reset handoff holds a file outside the binding"
    assert worker.is_file(), f"binc hr reset moved the personnel file {worker}"
    assert not (hr.state / "alumni" / worker.name).exists(), "binc hr reset wrote the worker to alumni/"
    assert not (hr.state / "handoffs" / "fired" / worker.name).exists(), "binc hr reset wrote to handoffs/fired/"
    assert not [b for b in load_bindings(hr.state) if b["worker"] == str(worker)], "the reset worker has a binding"
    assert [b["worker"] for b in load_bindings(hr.state)] == [str(other)], \
        f"binc hr reset changed the binding of another worker: {load_bindings(hr.state)}"
    append_ledger(hr.state, "s1", outside_line(worker))
    printed = watch_lines(repo, worker)
    expected = [f"STRIKE {worker} scope /x"] * (STRIKE_LIMIT - 1) + [f"RESET {worker} scope /x"]
    assert printed[:-1] == expected and printed[-1:] == [f"STRIKE {worker} scope /x"], \
        f"the watch does not print one STRIKE line of the worker after its reset: {printed}"
    with contextlib.redirect_stdout(io.StringIO()):
        hr.reset(str(other), None)
    assert not (hr.state / "handoffs" / "reset" / other.name).exists(), "a reset with no tree wrote a handoff"
    assert not load_bindings(hr.state), f"a reset with no tree kept a binding: {load_bindings(hr.state)}"
    records = [json.loads(line) for line in (hr.state / "ledger" / "s1.jsonl").read_text().splitlines()]
    assert any(r.get("event") == "WorkerReset" and r.get("worker") == str(other) for r in records), \
        "the ledger holds no WorkerReset line of a worker reset with no tree"


def reset_missing_test(base: Path) -> None:
    """Stage 2 QC: binc hr reset of a worker with no personnel file fails as binc hr bind does, and writes no line."""
    project, hr = cli_project(base, "reset-missing-project")
    hr = Hr(HrParams(state=hr.state, session="s1"))
    append_ledger(hr.state, "s1", {"event": "PeriodStart", "period": "p"})
    missing = str(hr.state / "personnel" / "execution" / "MACHINIST-Nobody.md")
    bind = run_binc(project, "bind", missing, "binc:machinist", "--paths", "src/**")
    reset = run_binc(project, "reset", missing)
    assert bind.returncode == 1 and "no personnel file" in bind.stderr, \
        f"binc hr bind of a worker with no file: exit {bind.returncode}, stderr {bind.stderr.strip()!r}"
    assert (reset.returncode, reset.stderr, reset.stdout) == (bind.returncode, bind.stderr, ""), \
        f"binc hr reset of a worker with no file is not exit {bind.returncode} with the bind error " \
        f"{bind.stderr.strip()!r}: exit {reset.returncode}, stdout {reset.stdout!r}, stderr {reset.stderr.strip()!r}"
    records = [json.loads(line) for line in (hr.state / "ledger" / "s1.jsonl").read_text().splitlines()]
    assert not [r for r in records if r.get("event") == "WorkerReset"], \
        f"a refused reset of a worker with no file wrote a WorkerReset line: {records}"


def reset_unbound_tree_test(base: Path) -> None:
    """Stage 2 QC: binc hr reset --tree of a worker with no binding prints one line, and goes on with the reset.

    The line says that no handoff was saved. A reset with no tree prints nothing.
    """
    repo = base / "reset-unbound-repo"
    (repo / "src").mkdir(parents=True)
    run = lambda *args: subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True)  # noqa: E731
    run("init", "-q")
    (repo / "src" / "a.py").write_text("x = 1\n")
    run("add", "-A")
    run("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "x")
    (repo / "src" / "a.py").write_text("x = 2\n")
    hr = Hr(HrParams(state=state_dir(repo), session="s1"))
    worker, other = hr.hire("machinist"), hr.hire("machinist")
    for _ in range(STRIKE_LIMIT - 1):
        append_ledger(hr.state, "s1", outside_line(worker))
    out = run_binc(repo, "reset", str(worker), "--tree", str(repo))
    expected = [f"no binding: no handoff saved for {worker}"]
    printed = out.stdout.splitlines() + out.stderr.splitlines()
    assert out.returncode == 0 and printed == expected, \
        f"binc hr reset --tree of a worker with no binding is not exit 0 with the one line {expected[0]!r}: " \
        f"exit {out.returncode}, stdout {out.stdout!r}, stderr {out.stderr!r}"
    assert not (hr.state / "handoffs" / "reset" / worker.name).exists(), \
        "binc hr reset --tree of a worker with no binding wrote a handoff"
    assert worker.is_file(), f"binc hr reset --tree of a worker with no binding moved {worker}"
    records = [json.loads(line) for line in (hr.state / "ledger" / "s1.jsonl").read_text().splitlines()]
    assert any(r.get("event") == "WorkerReset" and r.get("worker") == str(worker) for r in records), \
        "binc hr reset --tree of a worker with no binding wrote no WorkerReset line: it did not go on with the reset"
    append_ledger(hr.state, "s1", outside_line(worker))
    lines = watch_lines(repo, worker)
    assert lines[-1:] == [f"STRIKE {worker} scope /x"], \
        f"after a reset --tree with no binding, the next strike of the worker is not a first STRIKE: {lines}"
    out = run_binc(repo, "reset", str(other))
    assert out.returncode == 0 and out.stdout == "" and out.stderr == "", \
        f"binc hr reset with no tree of a worker with no binding prints: exit {out.returncode}, " \
        f"stdout {out.stdout!r}, stderr {out.stderr!r}"


def message_lines(kind: str, fields: dict) -> list[str]:
    """Return the lines of format_message(kind, fields)."""
    return format_message(kind, fields)


def parsed(text: str) -> tuple[str, dict]:
    """Return the type and the fields that parse_message reads from text."""
    return parse_message(text)


def message_table_case() -> None:
    # Step 9b: each type of MESSAGES has one row of policy.md, "Messages", whose Fields cell names its fields.
    rows = (PLUGIN_DIR / "policy.md").read_text().splitlines()
    for kind, fields in MESSAGES.items():
        found = [row for row in rows if row.startswith(f"| `{kind}` |")]
        assert len(found) == 1, f"policy.md has {len(found)} table rows that start with `{kind}`, not 1"
        cells = [cell.strip() for cell in found[0].split("|")]
        named = re.findall(r"`([a-z_]+)`", cells[3]) if len(cells) > 3 else []
        assert named == list(fields), \
            f"the Fields cell of the `{kind}` row of policy.md names {named}, but MESSAGES gives {list(fields)}"


def message_format_case() -> None:
    # Step 9b: format_message gives the type line, the fields of MESSAGES in order, then the other fields.
    lines = message_lines("DONE", {"path": "/tmp/x.md"})
    assert lines == ["DONE", "path: /tmp/x.md"], f"format_message('DONE', path /tmp/x.md) gives {lines}"
    lines = message_lines("HANDOFF", {"note": "two files", "path": "/s/fired/M.md", "from": "/s/alumni/M.md"})
    assert lines == ["HANDOFF", "from: /s/alumni/M.md", "path: /s/fired/M.md", "note: two files"], \
        f"format_message does not give from and path first, and then the other field: {lines}"
    for kind, fields, fault in (("DONEX", {"path": "/a"}, "an unknown type"),
                                ("done", {"path": "/a"}, "a type in small letters"),
                                ("DONE", {}, "no path"),
                                ("DONE", {"path": ""}, "an empty path"),
                                ("CONSULT", {"subject": "s"}, "no question"),
                                ("NOTE", {"text": "one\ntwo"}, "a value with a line break"),
                                ("DONE", {"path": "/a", "note": "one\ntwo"}, "another field with a line break")):
        try:
            out = format_message(kind, fields)
        except ValueError:
            continue
        raise AssertionError(f"format_message with {fault} raises no ValueError. It returns {out!r}")


def message_round_trip_case() -> None:
    # Step 9b: each type goes through format_message and parse_message, and gives the same fields.
    for kind, names in MESSAGES.items():
        fields = {name: f"/v/{kind}/{name}: one" for name in names}
        fields["extra_note"] = "another field"
        text = "\n".join(message_lines(kind, fields)) + "\n"
        got = parsed(text)
        assert got == (kind, fields), f"the {kind} message {text!r} parses as {got}"


def message_parse_case() -> None:
    # Step 9b: parse_message reads the message at the end of a worker's text, and refuses each fault.
    consult = ("I read the sandbox docs.\nThey give no version.\nCONSULT\nsubject: payments-api\n"
               "question: Which API version does the sandbox accept?\n")
    got = parsed(consult)
    assert got == ("CONSULT", {"subject": "payments-api", "question": "Which API version does the sandbox accept?"}), \
        f"a CONSULT message after two lines of other text parses as {got}"
    got = parsed("DONE\npath: /s/old.md\n\nThen one more test failed.\nFAILED\npath: /s/new.md\n\n\n")
    assert got == ("FAILED", {"path": "/s/new.md"}), \
        f"a text with a DONE and then a FAILED message, and empty lines at the end, parses as {got}"
    got = parsed("NOTE\ntext: keep: this\n")
    assert got == ("NOTE", {"text": "keep: this"}), f"a value with ': ' in it parses as {got}"
    for text, fault in (("I am done.\nAll tests pass.\n", "no type line"),
                        ("The build is DONE\npath: /s/r.md\n", "the type inside a line"),
                        ("DONE\npath: /s/r.md\nAll tests pass.\n", "a line that is not a field"),
                        ("DONE\npath: /s/r.md\nExtra-Key: x\n", "a key that is not small letters and underscores"),
                        ("DONE\npath: /s/r.md\n\nThanks.\n", "text after the message"),
                        ("CONSULT\nsubject: payments-api\n", "no question")):
        try:
            out = parse_message(text)
        except ValueError:
            continue
        raise AssertionError(f"parse_message of a text with {fault} raises no ValueError. It returns {out!r}")
    try:
        out = parse_message("DONE\n")
    except ValueError as error:
        assert "path" in str(error), f"the fault of a DONE with no path does not name path: {error}"
    else:
        raise AssertionError(f"parse_message of a DONE with no path raises no ValueError. It returns {out!r}")


def correction_message_test(base: Path) -> None:
    """Step 9b: the text of Hr.correction parses as a CORRECTION message with its four fields."""
    hr = Hr(HrParams(state=base / "correction-message-000000", session="s1"))
    worker = hr.hire("machinist")
    for _ in range(3):
        append_ledger(hr.state, "s1", {"event": "PostToolUseFailure", "worker": str(worker), "command": "make"})
    lines = hr.correction(str(worker), "stalled")
    got = parsed("\n".join(lines) + "\n")
    expected = ("CORRECTION", {"strike": f"1 of {STRIKE_LIMIT}", "kind": "stalled", "do": CORRECTIONS["stalled"]})
    kind, fields = got
    assert (kind, {key: value for key, value in fields.items() if key != "next"}) == expected \
        and list(fields) == ["strike", "kind", "do", "next"] and "is a reset" in fields["next"], \
        f"the text of Hr.correction parses as {got}"


def message_cli_test(base: Path) -> None:
    """Step 9b: binc hr message <TYPE> <key>=<value>... prints the message, outside a project too."""
    folder = base / "message-cli"
    folder.mkdir()
    before = sorted(p.name for p in base.iterdir())
    out = run_binc(folder, "message", "DONE", "path=/tmp/x.md")
    assert out.returncode == 0 and out.stdout.splitlines() == ["DONE", "path: /tmp/x.md"], \
        f"binc hr message DONE path=/tmp/x.md: exit {out.returncode}, stdout {out.stdout!r}, " \
        f"stderr {out.stderr.strip()!r}"
    out = run_binc(folder, "message", "HANDOFF", "path=/s/fired/M.md", "from=/s/alumni/M.md", "note=a=b: c")
    expected = ["HANDOFF", "from: /s/alumni/M.md", "path: /s/fired/M.md", "note: a=b: c"]
    assert out.returncode == 0 and out.stdout.splitlines() == expected, \
        f"binc hr message HANDOFF with path, from, and note: exit {out.returncode}, stdout {out.stdout!r}, " \
        f"stderr {out.stderr.strip()!r}"
    for args, fault in ((("BOGUS", "path=/a"), "an unknown type"), (("DONE",), "no path"),
                        (("DONE", "path="), "an empty path")):
        out = run_binc(folder, "message", *args)
        assert out.returncode == 1 and out.stderr.startswith("binc hr: "), \
            f"binc hr message with {fault} exits {out.returncode}, not 1 with a 'binc hr: ' line: " \
            f"{out.stderr.strip()!r}"
    out = run_binc(folder, "message", "DONE")
    assert "path" in out.stderr, f"binc hr message DONE does not name path: {out.stderr.strip()!r}"
    out = run_binc(folder, "message", "DONE", "path=/a", "path=/b")
    assert out.returncode == 1, f"binc hr message DONE with path twice exits {out.returncode}, not 1"
    after = sorted(p.name for p in base.iterdir())
    assert after == before and not list(folder.iterdir()), \
        f"binc hr message wrote files: {sorted(set(after) - set(before))}, {list(folder.iterdir())}"


def message_check_cli_test(base: Path) -> None:
    """Step 9b: binc hr message --check reads a file or stdin, and prints the type and the fields as JSON."""
    folder = base / "message-check"
    folder.mkdir()

    def checked(out: subprocess.CompletedProcess, what: str) -> object:
        assert out.returncode == 0, f"binc hr message --check of {what} exits {out.returncode}: {out.stderr.strip()}"
        try:
            return json.loads(out.stdout)
        except ValueError:
            raise AssertionError(f"binc hr message --check of {what} prints no JSON: {out.stdout!r}") from None

    report = folder / "report.md"
    report.write_text("Built the parser.\nDONE\npath: /s/handoffs/stage-9/M.md\n")
    got = checked(run_binc(folder, "message", "--check", str(report)), "a file")
    assert got == {"type": "DONE", "fields": {"path": "/s/handoffs/stage-9/M.md"}}, f"--check of a file: {got}"
    consult = "CONSULT\nsubject: payments-api\nquestion: Which version?\n"
    got = checked(run_binc(folder, "message", "--check", "-", stdin=consult), "stdin")
    assert got == {"type": "CONSULT", "fields": {"subject": "payments-api", "question": "Which version?"}}, \
        f"--check - of a CONSULT message: {got}"
    made = run_binc(folder, "message", "NOTE", "text=Use the scratch folder.")
    got = checked(run_binc(folder, "message", "--check", "-", stdin=made.stdout), "the output of binc hr message")
    assert got == {"type": "NOTE", "fields": {"text": "Use the scratch folder."}}, \
        f"the output of binc hr message NOTE does not check as the same NOTE: {got}"
    binary = folder / "binary.md"
    binary.write_bytes(b"DONE\npath: \xff\n")
    out = run_binc(folder, "message", "--check", str(binary))
    assert out.returncode == 1 and out.stderr.startswith("binc hr: "), \
        f"--check of a file that is not UTF-8 exits {out.returncode}: {out.stderr.strip()!r}"
    out = run_binc(folder, "message", "--check", "-", stdin="DONE\n")
    assert out.returncode == 1 and any("path" in line for line in (out.stdout + out.stderr).splitlines()), \
        f"--check of a DONE with no path: exit {out.returncode}, output {out.stdout + out.stderr!r}"
    out = run_binc(folder, "message", "--check", "-", stdin="All tests pass.\n")
    assert out.returncode == 1, f"--check of a text with no type line exits {out.returncode}, not 1"


def take_inbox_test(base: Path) -> None:
    """Step 9c: take_inbox returns the inbox text one time, and moves it to inbox/delivered/ after a time line."""
    hr = hr_for(base, "take-inbox-000000")
    worker = hr.hire("machinist")
    assert take_inbox(hr.state, str(worker)) == "", "take_inbox of a worker with no inbox does not return ''"
    inbox = hr.state / "inbox" / worker.name
    inbox.parent.mkdir(parents=True, exist_ok=True)
    for text in ("NOTE\ntext: first note\n", "NOTE\ntext: second note\n\nNOTE\ntext: third note\n"):
        inbox.write_text(text)
        got = take_inbox(hr.state, str(worker))
        assert got.strip() == text.strip(), f"take_inbox returns {got!r}, not the inbox text {text!r}"
        assert not inbox.exists(), "take_inbox leaves the inbox file"
        assert take_inbox(hr.state, str(worker)) == "", "a second take_inbox does not return ''"
    delivered = hr.state / "inbox" / "delivered" / worker.name
    lines = delivered.read_text().splitlines() if delivered.is_file() else []
    notes = [f"text: {word} note" for word in ("first", "second", "third")]
    marks = [lines.index(note) for note in notes if note in lines]
    assert len(marks) == 3 and marks == sorted(marks), \
        f"inbox/delivered/{worker.name} does not keep the three notes in order: {lines}"
    timed = [i for i, line in enumerate(lines) if re.search(r"\d:\d\d", line)]
    assert any(i < marks[0] for i in timed) and any(marks[0] < i < marks[1] for i in timed), \
        f"inbox/delivered/{worker.name} has no line with the time before each delivered text: {lines}"


def send_cli_test(base: Path) -> None:
    """Step 9c: binc hr send adds a message to the inbox of a bound worker, and prints the inbox path."""
    project, hr = cli_project(base, "send-project")
    worker, idle = hr.hire("machinist"), hr.hire("machinist")
    hr.bind(str(worker), "binc:machinist", ["src/**"])
    inbox = hr.state / "inbox" / worker.name
    out = run_binc(project, "send", str(worker), "-", stdin="NOTE\ntext: first note\n")
    assert out.returncode == 0, f"binc hr send <worker> - exits {out.returncode}: {out.stderr.strip()}"
    assert [Path(line).resolve() for line in out.stdout.splitlines()] == [inbox.resolve()], \
        f"binc hr send does not print the inbox path {inbox}: {out.stdout!r}"
    correction = "CORRECTION\nstrike: 1 of 2\nkind: stalled\ndo: Change a file.\nnext: Strike 2 is a firing."
    message = project / "message.md"
    message.write_text(correction + "\n")
    out = run_binc(project, "send", str(worker), str(message))
    assert out.returncode == 0, f"binc hr send <worker> <file> exits {out.returncode}: {out.stderr.strip()}"
    text = inbox.read_text() if inbox.is_file() else ""
    blocks = [block.strip() for block in re.split(r"\n\s*\n", text) if block.strip()]
    assert blocks == ["NOTE\ntext: first note", correction], \
        f"two sends do not give one inbox with both messages, an empty line between them: {text!r}"
    for args, stdin, fault in (((str(worker), "-"), "DONE\n", "a DONE with no path"),
                               ((str(worker), "-"), "Please stop.\n", "a text with no type line"),
                               ((str(idle), "-"), "NOTE\ntext: hello\n", "a worker with no binding"),
                               ((str(base / "MACHINIST-Nobody.md"), "-"), "NOTE\ntext: hello\n", "no such worker")):
        out = run_binc(project, "send", *args, stdin=stdin)
        assert out.returncode == 1, f"binc hr send with {fault} exits {out.returncode}, not 1: {out.stderr.strip()!r}"
    assert inbox.read_text() == text, "a refused send changed the inbox"
    assert not (hr.state / "inbox" / idle.name).exists(), "a send to a worker with no binding made an inbox"
    hr.fire(str(worker))
    out = run_binc(project, "send", str(worker), "-", stdin="NOTE\ntext: too late\n")
    assert out.returncode == 1, f"binc hr send to a fired worker exits {out.returncode}, not 1"
    assert inbox.read_text() == text, "a send to a fired worker changed its inbox"


def send_limit_test(base: Path) -> None:
    """Step 9c: binc hr send refuses a message that takes the inbox over INBOX_CHARS, 8000 characters."""
    project, hr = cli_project(base, "send-limit-project")
    full, big = hr.hire("machinist"), hr.hire("machinist")
    for worker, agent in ((full, "agent-l1"), (big, "agent-l2")):
        hr.bind(str(worker), "binc:machinist", ["src/**"])
        claim_binding(hr.state, agent, "binc:machinist")
    inbox = hr.state / "inbox" / full.name
    out = run_binc(project, "send", str(full), "-", stdin=f"NOTE\ntext: {'a' * 4500}\n")
    assert out.returncode == 0 and inbox.is_file(), \
        f"a send of 4512 characters to an empty inbox exits {out.returncode}: {out.stderr.strip()}"
    before = inbox.read_text()
    out = run_binc(project, "send", str(full), "-", stdin=f"NOTE\ntext: {'b' * 4500}\n")
    assert out.returncode == 1, f"a send that takes the inbox to about 9000 characters exits {out.returncode}, not 1"
    assert inbox.read_text() == before, "a refused send changed the inbox"
    out = run_binc(project, "send", str(big), "-", stdin=f"NOTE\ntext: {'c' * 8100}\n")
    assert out.returncode == 1, f"a send of 8112 characters to an empty inbox exits {out.returncode}, not 1"
    assert not (hr.state / "inbox" / big.name).exists(), "a refused send made an inbox"


def delivered_watch_case() -> None:
    # Step 9c: an InboxDelivered line with a worker prints one DELIVERED line, and it is no strike.
    watcher = Watcher()
    record = {"event": "InboxDelivered", "agent_id": "a1", "agent_type": "binc:machinist", "worker": "W", "chars": 42}
    printed = watcher.feed(record)
    assert printed == ["DELIVERED W inbox 42 characters"], \
        f"an InboxDelivered line of W with 42 characters prints {printed}"
    printed = watcher.feed({**record, "worker": None})
    assert printed == [], f"an InboxDelivered line with no worker prints {printed}"
    for _ in range(3):
        watcher.feed(record)
    fail = {"event": "PostToolUseFailure", "worker": "W", "command": "make"}
    printed = [line for _ in range(3) for line in watcher.feed(fail)]
    assert printed == ["STRIKE W repeat-fail make"], \
        f"after four DELIVERED lines, the first repeat-fail of W does not print one STRIKE line: {printed}"


def test_of_test_case() -> None:
    # Stage 3: the name of a file marks a test of a test. The test file of a script is no test of a test.
    is_test_of_test = script_module.is_test_of_test
    missed = [path for path in ("a/x_test_test.py", "test_test_x.py", "a/x.test.spec.ts") if not is_test_of_test(path)]
    assert not missed, f"is_test_of_test is false for these tests of a test: {missed}"
    tests = ("a/x_test.py", "scripts/freeze_tests_test.py", "scripts/qc_workflow_selftest.js", "src/contest_test.py")
    wrong = [path for path in tests if is_test_of_test(path)]
    assert not wrong, f"is_test_of_test is true for these tests of a script: {wrong}"


def marker_method_test() -> None:
    # Stage 1: `.test(` is a marker only when a quote starts its argument, so `/id-[0-9]+/.test(line)` is no marker.
    texts = {
        r"return new RegExp(`\\b${id}\\b`).test(text)": 0,
        "if (/id-[0-9]+/.test(line)) return": 0,
        'test("adds", () => {})': 1,
        'QUnit.test("adds", f)': 1,
        "Deno.test('adds', f)": 1,
        "def test_a():\n    assert x\n    assert y\n": 3,
    }
    wrong = {text: test_markers(text) for text, want in texts.items() if test_markers(text) != want}
    assert not wrong, f"test_markers counts these markers, and the table expects others: {wrong}"


def stage_function(name: str):  # noqa: ANN201
    """Return a function that Stage 10 adds to hr.py. A missing function fails the case with its name."""
    function = vars(script_module).get(name)
    assert callable(function), f"hr.py has no function {name}"
    return function


@contextmanager
def claude_config(folder: Path) -> Iterator[None]:
    """Set CLAUDE_CONFIG_DIR to folder while a case runs, and put the earlier value back after."""
    saved = os.environ.get("CLAUDE_CONFIG_DIR")
    os.environ["CLAUDE_CONFIG_DIR"] = str(folder)
    try:
        yield
    finally:
        if saved is None:
            os.environ.pop("CLAUDE_CONFIG_DIR", None)
        else:
            os.environ["CLAUDE_CONFIG_DIR"] = saved


def seeded(seed: int) -> tuple[int, int, int, int]:
    """Return the four token counts of a message with seed: seed, 3 seed, 5 seed, and 7 seed.

    Each message of a case gets another power of 2, so a sum shows which messages it holds.
    """
    return seed, 3 * seed, 5 * seed, 7 * seed


def model_line(when: str | None, message_id: str, model: str, numbers: tuple[int, ...]) -> str:
    """Return one transcript line of the model, with no timestamp when when is None."""
    record: dict = {"type": "assistant", "message": {
        "id": message_id, "model": model, "role": "assistant", "usage": dict(zip(TOKEN_KEYS.values(), numbers))}}
    if when is not None:
        record["timestamp"] = when
    return json.dumps(record) + "\n"


def run_of(model: str, *seeds: int) -> dict:
    """Return the run of a model whose counted messages have seeds."""
    return {**dict(zip(TOKEN_KEYS, seeded(sum(seeds)))), "model": model}


def by_model(runs: object) -> object:
    """Return runs in the order of their model, or runs as it is when it is no list of dicts."""
    if isinstance(runs, list) and all(isinstance(run, dict) for run in runs):
        return sorted(runs, key=lambda run: str(run.get("model")))
    return runs


def write_lines(path: Path, *lines: str) -> Path:
    """Append lines to the file at path, and make its folder. Return path."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a") as out:
        out.write("".join(lines))
    return path


def ledger_records(state: Path, session: str) -> list[dict]:
    path = state / "ledger" / f"{session}.jsonl"
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()] if path.is_file() else []


def usage_records(state: Path, session: str) -> list[dict]:
    return [line for line in ledger_records(state, session) if line.get("event") == "SessionUsage"]


def usage_line(chief: Path, until: str, *runs: dict) -> dict:
    """Return the SessionUsage line that a record of the runs until that time writes, with no event_timestamp."""
    return {"event": "SessionUsage", "worker": str(chief), "tokens": by_model(list(runs)), "until": until}


def normal(line: object) -> object:
    """Return a ledger line with no event_timestamp, and with its tokens in the order of their model."""
    if not isinstance(line, dict):
        return line
    kept = {key: value for key, value in line.items() if key != "event_timestamp"}
    return {**kept, "tokens": by_model(kept["tokens"])} if "tokens" in kept else kept


RUNS_DAY = "2026-06-01T10:00:"


def transcript_runs_test(base: Path) -> None:
    """Stage 10: transcript_runs counts each message of a main session once, for each model, in a time window."""
    transcript_runs = stage_function("transcript_runs")
    mixed = write_lines(base / "runs-mixed.jsonl",
                        model_line(f"{RUNS_DAY}01.000Z", "m1", "ma", seeded(1)),
                        transcript_line(f"{RUNS_DAY}01.200Z", None),
                        model_line(None, "m9", "ma", seeded(1024)),
                        model_line(f"{RUNS_DAY}02.000Z", "m1", "ma", seeded(2)),
                        model_line(f"{RUNS_DAY}03.000Z", "m2", "mb", seeded(4)),
                        model_line(f"{RUNS_DAY}03.500Z", "m0", "<synthetic>", (0, 0, 0, 0)),
                        model_line(f"{RUNS_DAY}04.000Z", "m3", "ma", seeded(8)),
                        transcript_line(f"{RUNS_DAY}06.000Z", None),
                        model_line(None, "m8", "mb", seeded(2048)))
    result = transcript_runs(mixed)
    runs, until = result
    assert by_model(runs) == [run_of("ma", 2, 8), run_of("mb", 4)], \
        f"a transcript gives no run of ma with the last line of m1 and with m3 {run_of('ma', 2, 8)}, and of mb " \
        f"with m2 {run_of('mb', 4)}, and no run of a model with only zero counts or of a line with no timestamp: " \
        f"{result}"
    assert until == f"{RUNS_DAY}04.000Z", \
        f"the second result is not the time text of m3, the latest message that counts, {RUNS_DAY}04.000Z: {result}"

    # p3 has a line at 00.500 and a later line at 01.500. Its time is that of its first line.
    window = write_lines(base / "runs-window.jsonl",
                         model_line(f"{RUNS_DAY}00.000Z", "p1", "m", seeded(1)),
                         model_line(f"{RUNS_DAY}00.001Z", "p2", "m", seeded(2)),
                         model_line(f"{RUNS_DAY}00.500Z", "p3", "m", seeded(4)),
                         model_line(f"{RUNS_DAY}01.500Z", "p3", "m", seeded(8)),
                         model_line(f"{RUNS_DAY}02.000Z", "p4", "m", seeded(16)),
                         model_line(f"{RUNS_DAY}02.001Z", "p5", "m", seeded(32)))
    windows = (
        (f"{RUNS_DAY}00.000Z", None, (2, 8, 16, 32), "02.001Z", "after the time of p1"),
        (f"{RUNS_DAY}00+00:00", None, (2, 8, 16, 32), "02.001Z", "after the time of p1, as a ledger writes it"),
        (f"{RUNS_DAY}01.000Z", None, (16, 32), "02.001Z", "after the first line of p3 and before its second line"),
        (f"{RUNS_DAY}00.000Z", f"{RUNS_DAY}02.000Z", (2, 8, 16), "02.000Z", "after p1 and until the time of p4"),
        (None, f"{RUNS_DAY}02+00:00", (1, 2, 8, 16), "02.000Z", "until the time of p4, as a ledger writes it"),
    )
    for after, until, seeds, latest, what in windows:
        result = transcript_runs(window, after=after, until=until)
        assert result == ([run_of("m", *seeds)], f"{RUNS_DAY}{latest}"), \
            f"transcript_runs {what} (after {after}, until {until}) does not give the messages with the seeds " \
            f"{seeds} and the time text {RUNS_DAY}{latest}: {result}"
    for path, after, what in ((window, f"{RUNS_DAY}02.001Z", "after the time of the last message"),
                              (base / "runs-missing.jsonl", None, "of a path that does not exist"),
                              (base, None, "of a folder")):
        result = transcript_runs(path, after=after)
        assert result == ([], None), f"transcript_runs {what} does not give ([], None): {result}"

    # n1 and n2 have usage and no message ID, so each line is a message of its own.
    lines = [json.loads(model_line(f"{RUNS_DAY}0{second}.000Z", "-", "m", seeded(seed)))
             for second, seed in ((1, 1), (2, 2))]
    for record in lines:
        del record["message"]["id"]
    no_id = write_lines(base / "runs-no-id.jsonl", *(json.dumps(record) + "\n" for record in lines))
    for after, seeds, what in ((None, (1, 2), "n1 and n2"), (f"{RUNS_DAY}01.500Z", (2,), "only n2")):
        result = transcript_runs(no_id, after=after)
        assert result == ([run_of("m", *seeds)], f"{RUNS_DAY}02.000Z"), \
            f"two lines with usage and no message ID, after {after}, do not count as two messages and give " \
            f"{what} {run_of('m', *seeds)} and the time text of n2 {RUNS_DAY}02.000Z: {result}"


USAGE_DAY = "2026-06-01T09:00:"


def session_usage_test(base: Path) -> None:
    """Stage 10: record_session_usage writes one SessionUsage line with the tokens since the line before it."""
    chief_engineer_file = stage_function("chief_engineer_file")
    office = base / "usage-pair-000000" / "personnel" / "office"
    office.mkdir(parents=True)
    for name in ("Zed", "Abe", "Mo"):
        (office / f"CHIEF-ENGINEER-{name}.md").write_text("x\n")
    found = chief_engineer_file(office.parents[1])
    assert found == office / "CHIEF-ENGINEER-Abe.md", \
        f"chief_engineer_file does not give the first file in name order, CHIEF-ENGINEER-Abe.md: {found}"
    empty = base / "usage-empty-000000"
    found = chief_engineer_file(empty)
    assert found is None and not empty.exists(), \
        f"chief_engineer_file of a state folder with no file gives {found}, or makes {empty}"

    record = stage_function("record_session_usage")
    config, state = base / "usage-config", base / "usage-000000"
    projects = config / "projects" / "x"
    first = write_lines(projects / "s1.jsonl",
                        model_line(f"{USAGE_DAY}00.000Z", "a1", "ma", seeded(1)),
                        transcript_line(f"{USAGE_DAY}05.000Z", None),
                        model_line(f"{USAGE_DAY}10.000Z", "a2", "mb", seeded(2)),
                        model_line(f"{USAGE_DAY}20.000Z", "a3", "ma", seeded(4)))
    with claude_config(config):
        line = record(state, "s1", first)
        chiefs = sorted(state.rglob("CHIEF-ENGINEER-*.md")) if state.exists() else []
        assert line is None and ledger_records(state, "s1") == [] and chiefs == [], \
            f"a project with no file of the Chief Engineer gets the line {line}, the ledger lines " \
            f"{ledger_records(state, 's1')}, or the files {chiefs}"

        chief = Hr(HrParams(state=state)).chief_engineer()
        expected = usage_line(chief, f"{USAGE_DAY}20.000Z", run_of("ma", 1, 4), run_of("mb", 2))
        line = record(state, "s1", first)
        written = usage_records(state, "s1")
        assert [normal(entry) for entry in written] == [expected] and normal(line) == expected, \
            f"the first record with no open period does not write and return one line {expected}: it returns " \
            f"{line}, and the ledger has {written}"

        line = record(state, "s1", first)
        assert line is None and len(usage_records(state, "s1")) == 1, \
            f"a second record with no new message returns {line}, and the ledger has {usage_records(state, 's1')}"
        # a3 gets a later line with a greater usage. It counted in the first line, so it does not count again.
        write_lines(first, model_line(f"{USAGE_DAY}25.000Z", "a3", "ma", seeded(64)),
                    model_line(f"{USAGE_DAY}30.000Z", "a4", "ma", seeded(8)),
                    transcript_line(f"{USAGE_DAY}35.000Z", None))
        expected = usage_line(chief, f"{USAGE_DAY}30.000Z", run_of("ma", 8))
        line = record(state, "s1", first)
        written = usage_records(state, "s1")
        assert normal(line) == expected and len(written) == 2 and normal(written[-1]) == expected, \
            f"after one new message a4, the next record is not {expected}: it returns {line}, and the ledger has " \
            f"{written}"

        # The open period starts at 09:00:10. The s1 line until 09:00:30 is of another session.
        (state / "period.json").write_text(json.dumps({
            "name": "p2", "start_timestamp": f"{USAGE_DAY}10+00:00", "end_timestamp": None, "ended": []}) + "\n")
        second = write_lines(projects / "s2.jsonl",
                             model_line(f"{USAGE_DAY}05.000Z", "b1", "m", seeded(1)),
                             model_line(f"{USAGE_DAY}10.000Z", "b2", "m", seeded(2)),
                             model_line(f"{USAGE_DAY}15.000Z", "b3", "m", seeded(4)),
                             model_line(f"{USAGE_DAY}40.000Z", "b4", "m", seeded(8)))
        expected = usage_line(chief, f"{USAGE_DAY}40.000Z", run_of("m", 4, 8))
        line = record(state, "s2", second)
        assert normal(line) == expected and [normal(entry) for entry in usage_records(state, "s2")] == [expected], \
            f"the first record of the session s2, with a period open since 09:00:10, does not hold only b3 and " \
            f"b4 {expected}: it returns {line}, and the ledger has {usage_records(state, 's2')}"

        (state / "period.json").write_text(json.dumps({
            "name": "p2", "start_timestamp": f"{USAGE_DAY}10+00:00", "end_timestamp": f"{USAGE_DAY}50+00:00",
            "ended": ["p2"]}) + "\n")
        third = write_lines(projects / "s3.jsonl", model_line(f"{USAGE_DAY}05.000Z", "c1", "m", seeded(1)),
                            model_line(f"{USAGE_DAY}15.000Z", "c2", "m", seeded(2)))
        expected = usage_line(chief, f"{USAGE_DAY}15.000Z", run_of("m", 1, 2))
        line = record(state, "s3", third)
        assert normal(line) == expected, \
            f"the first record of the session s3, with no open period, does not hold each message {expected}: " \
            f"{line}"

        find_transcript = stage_function("find_transcript")
        own = write_lines(projects / "s4.jsonl", model_line(f"{USAGE_DAY}45.000Z", "d1", "m", seeded(1)))
        write_lines(projects / "s4" / "subagents" / "agent-q1.jsonl",
                    model_line(f"{USAGE_DAY}46.000Z", "q1", "m", seeded(4096)))
        found = find_transcript("s4")
        assert found == own, f"find_transcript('s4') does not give {own}: {found}"
        expected = usage_line(chief, f"{USAGE_DAY}45.000Z", run_of("m", 1))
        line = record(state, "s4")
        assert normal(line) == expected, \
            f"a record of s4 with no transcript argument does not read {own} only, {expected}: {line}"
        found = find_transcript("s5")
        assert found is None, f"find_transcript of a session with no transcript gives {found}"
        for session, transcript in (("s5", None), ("s6", base / "usage-missing.jsonl")):
            line = record(state, session, transcript)
            assert line is None and ledger_records(state, session) == [], \
                f"a record of {session} with no transcript file returns {line}, and the ledger has " \
                f"{ledger_records(state, session)}"

        printed = Watcher().feed(usage_records(state, "s1")[-1])
        assert printed == [], f"Watcher().feed of a SessionUsage line prints {printed}"


PERIOD_DAY = "2026-06-01T08:00:"


def period_usage_test(base: Path) -> None:
    """Stage 10: `binc hr period start` and `period end` write a SessionUsage line before the period line."""
    project, hr = cli_project(base, "period-usage-project")
    chief = hr.chief_engineer()
    config = base / "period-usage-config"
    transcript = write_lines(config / "projects" / "x" / "s1.jsonl",
                             model_line(f"{PERIOD_DAY}00.000Z", "m1", "ma", seeded(1)),
                             transcript_line(f"{PERIOD_DAY}05.000Z", None),
                             model_line(f"{PERIOD_DAY}10.000Z", "m2", "mb", seeded(2)))
    with claude_config(config):
        out = run_binc(project, "--session", "s1", "period", "start", "p1", timeout_s=CLI_TIMEOUT_S)
        assert out.returncode == 0, f"binc hr --session s1 period start p1 exits {out.returncode}: {out.stderr}"
        lines = ledger_records(hr.state, "s1")
        expected = usage_line(chief, f"{PERIOD_DAY}10.000Z", run_of("ma", 1), run_of("mb", 2))
        assert [line.get("event") for line in lines] == ["SessionUsage", "PeriodStart"] \
            and normal(lines[0]) == expected, \
            f"binc hr --session s1 period start p1 does not write the line {expected}, and then the PeriodStart " \
            f"line: {lines}"

        write_lines(transcript, model_line(f"{PERIOD_DAY}20.000Z", "m3", "ma", seeded(4)))
        out = run_binc(project, "--session", "s1", "period", "end", timeout_s=CLI_TIMEOUT_S)
        assert out.returncode == 0, f"binc hr --session s1 period end exits {out.returncode}: {out.stderr}"
        lines = ledger_records(hr.state, "s1")
        expected = usage_line(chief, f"{PERIOD_DAY}20.000Z", run_of("ma", 4))
        assert [line.get("event") for line in lines[2:]] == ["SessionUsage", "PeriodEnd"] \
            and normal(lines[2]) == expected, \
            f"after one new message m3, binc hr --session s1 period end does not write the line {expected}, and " \
            f"then the PeriodEnd line: {lines[2:]}"

        # With no --session, the period line and the record go to the session of ledger/current, s1.
        write_lines(transcript, model_line(f"{PERIOD_DAY}30.000Z", "m4", "mb", seeded(8)))
        for args in (("period", "start", "p3"), ("period", "end")):
            out = run_binc(project, *args, timeout_s=CLI_TIMEOUT_S)
            assert out.returncode == 0, f"binc hr {' '.join(args)} exits {out.returncode}: {out.stderr}"
        lines = ledger_records(hr.state, "s1")
        expected = usage_line(chief, f"{PERIOD_DAY}30.000Z", run_of("mb", 8))
        assert [line.get("event") for line in lines[4:]] == ["SessionUsage", "PeriodStart", "PeriodEnd"] \
            and normal(lines[4]) == expected, \
            f"after one new message m4, binc hr period start p3 and period end with no --session do not write " \
            f"the line {expected}, the PeriodStart line, and the PeriodEnd line to the ledger of s1: {lines[4:]}"

        for args in (("period", "start", "p2"), ("period", "end")):
            out = run_binc(project, "--session", "s2", *args, timeout_s=CLI_TIMEOUT_S)
            assert out.returncode == 0, \
                f"binc hr --session s2 {' '.join(args)} with no transcript exits {out.returncode}: {out.stderr}"
        events = [line.get("event") for line in ledger_records(hr.state, "s2")]
        assert events == ["PeriodStart", "PeriodEnd"], \
            f"binc hr period start and end of the session s2, which has no transcript, write {events}"


def ledger_partial_test(base: Path) -> None:
    """Stage 11: read_ledger skips a last line with no newline at its end, because a hook can be in its write."""
    hr = Hr(HrParams(state=base / "ledger-partial-000000", session="s1"))
    path = hr.state / "ledger" / "s1.jsonl"
    path.parent.mkdir(parents=True)
    whole = [stop_line(ledger_future(1), "w1", "agent-1", usage((1, 2, 3, 4), "m")),
             stop_line(ledger_future(2), "w2", "agent-2", None)]
    last = {"event_timestamp": ledger_future(3), "event": "SessionUsage", "worker": "w0",
            "tokens": [usage((5, 6, 7, 8), "m")], "until": ledger_future(3)}
    text, last_text = "".join(json.dumps(line) + "\n" for line in whole), json.dumps(last)
    for content, expected, what in (
            (text + last_text[:40], whole, "two whole lines and a part of a third line with no newline"),
            (text + last_text, whole, "two whole lines and a third line with no newline"),
            (last_text[:40], [], "only a part of a line"),
            (text + last_text + "\n", [*whole, last], "three lines that each end with a newline"),
            (text + "\n" + last_text + "\n", [*whole, last], "an empty line between whole lines")):
        path.write_text(content)
        try:
            got = hr.read_ledger()
        except ValueError as error:
            raise AssertionError(f"a ledger of {what}: read_ledger raises {type(error).__name__}: {error}") from None
        assert got == expected, f"a ledger of {what}: read_ledger returns {got}, not {expected}"


def period_next_test(base: Path) -> None:
    """Stage 12: `binc hr period end` prints the payroll command last. A start that ends a period does not print it."""
    project, _ = cli_project(base, "period-next-project")

    def run(*args: str) -> subprocess.CompletedProcess:
        out = run_binc(project, "--session", "s1", *args, timeout_s=CLI_TIMEOUT_S)
        assert out.returncode == 0, f"binc hr --session s1 {' '.join(args)} exits {out.returncode}: {out.stderr}"
        return out

    def no_next(out: subprocess.CompletedProcess, what: str) -> None:
        lines = [line for line in (out.stdout + out.stderr).splitlines() if line.startswith("next:")]
        assert not lines, f"binc hr --session s1 {what} prints {lines}"

    for name, start, command in (("p1", None, "binc finance payroll --period p1"),
                                 ("p2", "p1", "binc finance payroll --period p2"),
                                 ("plan two", None, "binc finance payroll --period 'plan two'")):
        if start is not None:
            run("period", "start", start)
            no_next(run("period", "start", name), f"period start {name}, while {start} is open")
        else:
            no_next(run("period", "start", name), f"period start {name}, with no open period")
        lines = run("period", "end").stdout.splitlines()
        compacted = [number for number, line in enumerate(lines) if COMPACTED_LINE.fullmatch(line)]
        assert lines[-1:] == [f"next: {command}"] and compacted and compacted[-1] < len(lines) - 1, \
            f"binc hr --session s1 period end of {name!r} does not print the compacted line and then, as its last " \
            f"line, 'next: {command}': {lines}"


def transcript_partial_test(base: Path) -> None:
    """Stage 12: transcript_runs and record_session_usage skip a transcript line that json cannot read.

    The Stop hook reads the transcript while Claude Code writes its last line.
    """
    transcript_runs = stage_function("transcript_runs")
    whole = [model_line(f"{RUNS_DAY}01.000Z", "k1", "m", seeded(1)),
             model_line(f"{RUNS_DAY}02.000Z", "k2", "m", seeded(2))]
    cut = model_line(f"{RUNS_DAY}03.000Z", "k3", "m", seeded(4))
    for name, lines, what in (("end", [*whole, cut[:40]], "a part of a last line, with no newline"),
                              ("middle", [whole[0], cut[:40] + "\n", whole[1]], "a part of a line in the middle")):
        path = write_lines(base / f"partial-{name}.jsonl", *lines)
        try:
            result = transcript_runs(path)
        except ValueError as error:
            raise AssertionError(f"transcript_runs of a transcript with {what} raises {type(error).__name__}: "
                                 f"{error}") from None
        assert result == ([run_of("m", 1, 2)], f"{RUNS_DAY}02.000Z"), \
            f"transcript_runs of a transcript with {what} does not give k1 and k2 {run_of('m', 1, 2)} and the time " \
            f"text of k2: {result}"

    path = base / "partial-bytes.jsonl"
    path.write_bytes((whole[0] + whole[1]).encode() + "é".encode()[:1])
    try:
        result = transcript_runs(path)
    except ValueError as error:
        raise AssertionError(f"transcript_runs of a transcript with a part of a character at the end raises "
                             f"{type(error).__name__}: {error}") from None
    assert result == ([run_of("m", 1, 2)], f"{RUNS_DAY}02.000Z"), \
        f"transcript_runs of a transcript with a part of a character at the end does not give k1 and k2: {result}"

    record = stage_function("record_session_usage")
    state = base / "partial-usage-000000"
    chief = Hr(HrParams(state=state)).chief_engineer()
    path = write_lines(base / "partial-usage.jsonl", *whole, cut[:40])
    try:
        line = record(state, "s1", path)
    except ValueError as error:
        raise AssertionError(f"record_session_usage of a transcript with a part of a last line raises "
                             f"{type(error).__name__}: {error}") from None
    expected = usage_line(chief, f"{RUNS_DAY}02.000Z", run_of("m", 1, 2))
    assert normal(line) == expected, \
        f"record_session_usage of a transcript with a part of a last line does not give k1 and k2 {expected}: {line}"
    write_lines(path, cut[40:])
    line = record(state, "s1", path)
    expected = usage_line(chief, f"{RUNS_DAY}03.000Z", run_of("m", 4))
    assert normal(line) == expected, \
        f"after the last line of k3 is whole, the next record_session_usage does not give only k3 {expected}: {line}"


if __name__ == "__main__":
    selftest()
