#!/usr/bin/env python3
"""Self-test of qc_record.py, which `binc qc record --selftest` runs."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

# Each case makes its own git project and its own BINC_HOME in a temporary folder, hires its workers with
# hr.py hire, and runs qc_record.py as a command in the project. No case reads or changes the project repository
# or a real state folder.

CASE_SCRIPT = Path(__file__).resolve().with_name("qc_record.py")
CASE_HR = Path(__file__).resolve().parents[2] / "hr" / "scripts" / "hr.py"
# Seconds for one run of a tool. A wrong build can loop forever.
CASE_TIMEOUT = 60
CASE_MODEL = "claude-case-model"
CASE_START = datetime(2026, 1, 1, tzinfo=timezone.utc)
# The limit of a did, learned, or blockers text in a record: hr.REPORT_CHARS.
CASE_REPORT_CHARS = 300
CASE_CLAIM = "The case project builds with the make target case-build."


def case_env(**extra: str) -> dict[str, str]:
    """Return an environment with no GIT_ variable, no BINC_SESSION, and no global git config, plus extra."""
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_") and key != "BINC_SESSION"}
    env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", **extra)
    return env


def case_tool_env(folder: Path) -> dict[str, str]:
    """Return the environment of each tool run of a case: the BINC_HOME <folder>/binc-home, and no outer repository."""
    return case_env(GIT_CEILING_DIRECTORIES=str(folder.parent), BINC_HOME=str(folder / "binc-home"))


def case_git(tree: Path, *args: str) -> str:
    """Run git in tree, and return its stripped stdout."""
    return subprocess.run(["git", "-C", str(tree), *args], env=case_env(), capture_output=True, text=True,
                          check=True).stdout.strip()


def case_project(folder: Path) -> tuple[Path, str]:
    """Make the git project <folder>/project with one commit, and return its path and the full hash of HEAD."""
    project = folder / "project"
    project.mkdir()
    case_git(project, "init", "-q")
    case_git(project, "config", "user.name", "QC Record Tester")
    case_git(project, "config", "user.email", "qc-record@example.com")
    (project / "README.md").write_text("start\n")
    case_git(project, "add", "-A")
    case_git(project, "commit", "-q", "-m", "Base")
    return project, case_git(project, "rev-parse", "HEAD")


def case_show(result: subprocess.CompletedProcess) -> str:
    return f"exit {result.returncode}, stdout {result.stdout!r}, stderr {result.stderr!r}"


def case_hire(folder: Path, project: Path, role: str) -> str:
    """Hire a worker of role with hr.py hire in project, and return the path of its personnel file."""
    result = subprocess.run([sys.executable, str(CASE_HR), "hire", role], cwd=project, capture_output=True,
                            text=True, timeout=CASE_TIMEOUT, env=case_tool_env(folder))
    assert result.returncode == 0, f"hr.py hire {role} fails: {case_show(result)}"
    path = Path(result.stdout.strip().splitlines()[-1])
    assert path.is_file(), f"hr.py hire {role} prints {path}, which is not a file"
    return str(path)


def case_records(worker: str) -> list[dict]:
    """Return the task records of the log file of worker."""
    log = Path(worker).with_suffix(".log.jsonl")
    return [json.loads(line) for line in log.read_text().splitlines() if line.strip()] if log.is_file() else []


def case_run_folder(folder: Path, seeds: dict[str, int]) -> Path:
    """Write the run folder <folder>/run with journal.jsonl and one agent transcript for each label.

    The agent of the label with seed k uses k input, 2k cache_write, 3k cache_read, and 5k output tokens, and runs
    k seconds. Each seed is a power of 2, so a sum of tokens names the labels that it holds.
    """
    run = folder / "run"
    run.mkdir()
    journal = []
    for number, (label, seed) in enumerate(seeds.items(), 1):
        agent = f"case{number}"
        journal.append({"type": "started", "agentId": agent, "label": label})
        usage = {"input_tokens": seed, "cache_creation_input_tokens": 2 * seed, "cache_read_input_tokens": 3 * seed,
                 "output_tokens": 5 * seed}
        message = {"id": f"msg-{agent}", "model": CASE_MODEL, "usage": usage}
        # Each content block of a message repeats its usage, and the usage counts once.
        lines = [{"timestamp": (CASE_START + timedelta(seconds=offset)).isoformat().replace("+00:00", "Z"),
                  "message": message} for offset in (0, seed)]
        (run / f"agent-{agent}.jsonl").write_text("".join(json.dumps(line) + "\n" for line in lines))
        journal.append({"type": "finished", "agentId": agent, "label": label})
    (run / "journal.jsonl").write_text("".join(json.dumps(line) + "\n" for line in journal))
    return run


def case_tokens(seeds: dict[str, int], *labels: str) -> dict:
    """Return the tokens of a record that sums the agents of labels."""
    total = sum(seeds[label] for label in labels)
    return {"input": total, "cache_write": 2 * total, "cache_read": 3 * total, "output": 5 * total,
            "model": CASE_MODEL, "wall_s": total}


def case_report(text: str, **extra: object) -> dict:
    """Return the report of an entry, with a did, a learned, and a blockers text that start with text."""
    return {"did": f"{text} did", "learned": f"{text} learned", "blockers": f"{text} blockers", **extra}


def case_run(folder: Path, project: Path, result: dict, run: Path, *args: str) -> subprocess.CompletedProcess:
    """Write the task output <folder>/task-output.json of result, and run qc_record.py on it in project."""
    assert CASE_SCRIPT.is_file(), f"{CASE_SCRIPT} does not exist, so the command `qc record` is missing"
    output = folder / "task-output.json"
    output.write_text(json.dumps({"result": result}))
    return subprocess.run([sys.executable, str(CASE_SCRIPT), str(output), str(run), *args], cwd=project,
                          capture_output=True, text=True, timeout=CASE_TIMEOUT, env=case_tool_env(folder))


def case_only(worker: str, did: str | None = None) -> dict:
    """Return the one record of worker, or with did, the one record of worker whose did is did."""
    records = [record for record in case_records(worker) if did is None or record.get("did") == did]
    what = "record" if did is None else f"record with the did {did!r}"
    assert len(records) == 1, f"{Path(worker).name} has {len(records)} of the {what}, expected 1: " \
                              f"{case_records(worker)}"
    return records[0]


def case_counts(entries: list[dict], workers: list[str]) -> None:
    """Assert that each worker has one task record for each entry of worker_reports that names it."""
    for worker in workers:
        expected = sum(entry["worker"] == worker for entry in entries)
        found = len(case_records(worker))
        assert found == expected, f"{Path(worker).name} has {found} task records, expected {expected}, one for " \
                                  "each entry of worker_reports"


def case_record(record: dict, what: str, **expected: object) -> None:
    """Assert that record has each expected value. The value None also matches a missing key."""
    wrong = {key: record.get(key) for key, value in expected.items() if record.get(key) != value}
    assert not wrong, f"{what}: the record has {wrong}, expected " \
                      f"{ {key: expected[key] for key in wrong} }. Record: {record}"


def case_summary(result: subprocess.CompletedProcess, recorded: int, total: int, not_run: list[str]) -> None:
    """Assert the line of the recorded count, then the line of the not-run count with each file of not_run."""
    lines = result.stdout.splitlines()
    done = f"qc_record: recorded {recorded} of {total} reports"
    assert done in lines, f"stdout has no line {done!r}: {case_show(result)}"
    after = lines[lines.index(done) + 1:]
    pattern = re.compile(rf"qc_record: not run: {len(not_run)}\b")
    index = next((k for k, line in enumerate(after) if pattern.match(line)), None)
    assert index is not None, \
        f"stdout has no line 'qc_record: not run: {len(not_run)}' after {done!r}: {case_show(result)}"
    tail = "\n".join(after[index:])
    missing = [path for path in not_run if path not in tail]
    assert not missing, f"the not-run lines do not name {missing}: {case_show(result)}"


def case_refused(result: subprocess.CompletedProcess, what: str) -> None:
    """Assert that the run exits 1 with a line qc_record: ... and no traceback."""
    lines = (result.stdout + result.stderr).splitlines()
    assert result.returncode == 1 and any(line.startswith("qc_record: ") for line in lines) \
        and "Traceback" not in result.stderr, \
        f"{what}: qc_record.py does not exit 1 with a line 'qc_record: ...' and no traceback: {case_show(result)}"


def stage_test(folder: Path) -> None:
    project, commit = case_project(folder)
    calibrator, pipefitter, labeller, idle = (case_hire(folder, project, "inspector") for _ in range(4))
    chief = case_hire(folder, project, "chief-inspector")
    seeds = {"Calibrators 1": 1, "Pipefitters 1": 2, "Chief Inspector: Calibrators": 4,
             "Chief Inspector: Pipefitters": 8, "Chief Inspector: merge": 16, "Chief Inspector: Green": 32}
    run = case_run_folder(folder, seeds)
    long_learned = "Calibrators 1 learned " + "x" * (CASE_REPORT_CHARS + 50)
    fact = {"claim": CASE_CLAIM, "source": {"ref": "Makefile"}}
    entries = [
        {"role": "inspector", "worker": calibrator, "label": "Calibrators 1",
         "report": case_report("Calibrators 1", learned=long_learned, facts=[fact]),
         "metrics": {"edit_taken": [1, 2]}},
        {"role": "inspector", "worker": pipefitter, "label": "Pipefitters 1", "report": case_report("Pipefitters 1"),
         "metrics": {"edit_taken": [0, 1]}},
        # Labellers 1 has no agent in the run folder, so its record takes no tokens from the run.
        {"role": "inspector", "worker": labeller, "label": "Labellers 1", "report": case_report("Labellers 1"),
         "metrics": {"edit_taken": [0, 0]}},
        {"role": "chief-inspector", "worker": chief, "label": "Chief Inspector", "report": case_report("Chief"),
         "applied": 2},
    ]
    # The list applied of the result has 3 items and the entry says 2, so the count comes from the entry.
    result = {"crews": [{"crew": "Calibrators", "judged": 2, "taken": 1}],
              "applied": [{"file": "a.py"}, {"file": "b.py"}, {"file": "c.py"}], "not_applied": [],
              "green": {"passed": True, "output": "ok"}, "worker_reports": entries, "workers_not_run": [idle]}
    outcome = case_run(folder, project, result, run, "--commit", commit)
    assert outcome.returncode == 0, f"a stage run with no parts does not exit 0: {case_show(outcome)}"
    case_counts(entries, [calibrator, pipefitter, labeller, chief, idle])
    case_summary(outcome, 4, 4, [idle])
    case_record(case_only(calibrator), "Calibrators 1", did="Calibrators 1 did",
                learned=long_learned[:CASE_REPORT_CHARS], blockers="Calibrators 1 blockers",
                metrics={"edit_taken": [1, 2]}, commit=commit, tokens=case_tokens(seeds, "Calibrators 1"))
    case_record(case_only(pipefitter), "Pipefitters 1", did="Pipefitters 1 did", metrics={"edit_taken": [0, 1]},
                commit=commit, tokens=case_tokens(seeds, "Pipefitters 1"))
    case_record(case_only(labeller), "Labellers 1, with no agent in the run", did="Labellers 1 did",
                metrics={"edit_taken": [0, 0]}, commit=commit, tokens=None)
    case_record(case_only(chief), "the Chief Inspector", did="Chief did", learned="Chief learned",
                metrics={"qc_revert": [0, 2], "escaped": [0, 1]}, commit=commit,
                tokens=case_tokens(seeds, "Chief Inspector: Calibrators", "Chief Inspector: Pipefitters",
                                   "Chief Inspector: merge", "Chief Inspector: Green"))
    stored = [path for path in (folder / "binc-home").rglob("*") if path.is_file() and CASE_CLAIM in path.read_text()]
    assert stored, f"no file under BINC_HOME holds the fact of Calibrators 1 {CASE_CLAIM!r}: {case_show(outcome)}"


def case_parts_run(folder: Path, green: bool) -> tuple[Path, str, dict[str, int], dict[str, str], list[dict], Path]:
    """Make a project, the workers, and the entries of a stage run with two parts.

    With green, the run folder also holds the Green call of the run, with the label Chief Inspector: Green.

    Returns:
        The project, the HEAD hash, the seeds, the workers by key, the entries, and the run folder.
    """
    project, commit = case_project(folder)
    workers = {"one": case_hire(folder, project, "inspector"), "two": case_hire(folder, project, "inspector"),
               "chief": case_hire(folder, project, "chief-inspector")}
    seeds = {"Part 1: Calibrators 1": 1, "Part 2: Calibrators 1": 2, "Part 1: Chief Inspector: Calibrators": 4,
             "Part 2: Chief Inspector: Calibrators": 8, "Part 1: Chief Inspector: merge": 16,
             "Part 2: Chief Inspector: merge": 32}
    if green:
        seeds["Chief Inspector: Green"] = 64
    run = case_run_folder(folder, seeds)
    entries = [
        {"role": "inspector", "worker": workers["one"], "label": "Calibrators 1", "part": 1,
         "report": case_report("Part 1 Calibrators 1"), "metrics": {"edit_taken": [1, 1]}},
        {"role": "chief-inspector", "worker": workers["chief"], "label": "Chief Inspector", "part": 1,
         "report": case_report("Part 1 Chief"), "applied": 2},
        {"role": "inspector", "worker": workers["two"], "label": "Calibrators 1", "part": 2,
         "report": case_report("Part 2 Calibrators 1"), "metrics": {"edit_taken": [0, 2]}},
        {"role": "chief-inspector", "worker": workers["chief"], "label": "Chief Inspector", "part": 2,
         "report": case_report("Part 2 Chief"), "applied": 1},
    ]
    return project, commit, seeds, workers, entries, run


def case_parts_result(entries: list[dict], green: bool) -> dict:
    """Return the result of a stage run with two parts, with a passed Green when green is true."""
    shifts = [{"diffFile": f"/parts/0{number}/change.diff", "crews": [], "applied": [], "not_applied": []}
              for number in (1, 2)]
    return {"shifts": shifts, **({"green": {"passed": True, "output": "ok"}} if green else {}),
            "worker_reports": entries, "workers_not_run": []}


def parts_test(folder: Path) -> None:
    project, commit, seeds, workers, entries, run = case_parts_run(folder, green=False)
    # One count for two Chief Inspector entries: part 1 takes it, and part 2 takes 0.
    outcome = case_run(folder, project, case_parts_result(entries, green=False), run, "--commit", commit,
                       "--reverted", "3")
    assert outcome.returncode == 0, f"a stage run with two parts does not exit 0: {case_show(outcome)}"
    case_counts(entries, list(workers.values()))
    case_summary(outcome, 4, 4, [])
    case_record(case_only(workers["one"]), "Part 1: Calibrators 1", did="Part 1 Calibrators 1 did",
                metrics={"edit_taken": [1, 1]}, commit=commit, tokens=case_tokens(seeds, "Part 1: Calibrators 1"))
    case_record(case_only(workers["two"]), "Part 2: Calibrators 1", did="Part 2 Calibrators 1 did",
                metrics={"edit_taken": [0, 2]}, commit=commit, tokens=case_tokens(seeds, "Part 2: Calibrators 1"))
    case_record(case_only(workers["chief"], "Part 1 Chief did"), "the Chief Inspector of part 1",
                metrics={"qc_revert": [3, 2], "escaped": [0, 1]}, commit=commit,
                tokens=case_tokens(seeds, "Part 1: Chief Inspector: Calibrators", "Part 1: Chief Inspector: merge"))
    case_record(case_only(workers["chief"], "Part 2 Chief did"), "the Chief Inspector of part 2",
                metrics={"qc_revert": [0, 1], "escaped": [0, 1]}, commit=commit,
                tokens=case_tokens(seeds, "Part 2: Chief Inspector: Calibrators", "Part 2: Chief Inspector: merge"))


def green_token_test(folder: Path) -> None:
    project, commit, seeds, workers, entries, run = case_parts_run(folder, green=True)
    outcome = case_run(folder, project, case_parts_result(entries, green=True), run, "--commit", commit)
    assert outcome.returncode == 0, f"a stage run with two parts and a Green call does not exit 0: " \
                                    f"{case_show(outcome)}"
    case_summary(outcome, 4, 4, [])
    # The run has one Green call for all parts. Its tokens count once, in part 1.
    case_record(case_only(workers["chief"], "Part 1 Chief did"), "the Chief Inspector of part 1",
                tokens=case_tokens(seeds, "Part 1: Chief Inspector: Calibrators", "Part 1: Chief Inspector: merge",
                                   "Chief Inspector: Green"))
    case_record(case_only(workers["chief"], "Part 2 Chief did"), "the Chief Inspector of part 2",
                tokens=case_tokens(seeds, "Part 2: Chief Inspector: Calibrators", "Part 2: Chief Inspector: merge"))


def green_failed_test(folder: Path) -> None:
    project, commit = case_project(folder)
    inspector, chief = case_hire(folder, project, "inspector"), case_hire(folder, project, "chief-inspector")
    seeds = {"Calibrators 1": 1, "Chief Inspector: Green": 2}
    run = case_run_folder(folder, seeds)
    entries = [
        {"role": "inspector", "worker": inspector, "label": "Calibrators 1", "report": case_report("Calibrators 1"),
         "metrics": {}},
        {"role": "chief-inspector", "worker": chief, "label": "Chief Inspector", "report": case_report("Chief"),
         "applied": 0},
    ]
    result = {"crews": [], "applied": [], "not_applied": [], "green": {"passed": False, "output": "1 test failed"},
              "worker_reports": entries, "workers_not_run": []}
    outcome = case_run(folder, project, result, run, "--commit", commit)
    assert outcome.returncode == 0, f"a stage run whose Green failed does not exit 0: {case_show(outcome)}"
    case_counts(entries, [inspector, chief])
    case_summary(outcome, 2, 2, [])
    case_record(case_only(inspector), "Calibrators 1 of a run whose Green failed", metrics={}, commit=None,
                tokens=case_tokens(seeds, "Calibrators 1"))
    record = case_only(chief)
    case_record(record, "the Chief Inspector of a run whose Green failed", commit=None,
                tokens=case_tokens(seeds, "Chief Inspector: Green"))
    metrics = record.get("metrics") or {}
    assert "escaped" not in metrics and metrics.get("qc_revert") == [0, 0], \
        f"the Chief Inspector of a run whose Green failed has the metrics {metrics}, expected qc_revert [0, 0] " \
        "and no escaped"


def review_test(folder: Path) -> None:
    project, _ = case_project(folder)
    one, two = case_hire(folder, project, "inspector"), case_hire(folder, project, "inspector")
    chief = case_hire(folder, project, "chief-inspector")
    seeds = {"Part 1: Calibrators 1": 1, "Part 2: Calibrators 1": 2, "Part 1: Chief Inspector: Calibrators": 4,
             "Part 2: Chief Inspector: Calibrators": 8, "Chief Inspector: findings": 16}
    run = case_run_folder(folder, seeds)
    # A review shift with parts: each Inspector has a part, and the one Chief Inspector entry has none.
    entries = [
        {"role": "inspector", "worker": one, "label": "Calibrators 1", "part": 1,
         "report": case_report("Part 1 Calibrators 1"), "metrics": {"edit_taken": [2, 3]}},
        {"role": "inspector", "worker": two, "label": "Calibrators 1", "part": 2,
         "report": case_report("Part 2 Calibrators 1"), "metrics": {"edit_taken": [1, 1]}},
        {"role": "chief-inspector", "worker": chief, "label": "Chief Inspector", "report": case_report("Chief"),
         "applied": 0},
    ]
    result = {"findings": 3, "rejected": 1, "fact_conflicts": [], "missing_inspectors": [],
              "worker_reports": entries, "workers_not_run": []}
    outcome = case_run(folder, project, result, run)
    assert outcome.returncode == 0, f"a review run does not exit 0: {case_show(outcome)}"
    case_counts(entries, [one, two, chief])
    case_summary(outcome, 3, 3, [])
    case_record(case_only(one), "Part 1: Calibrators 1 of a review", metrics={"edit_taken": [2, 3]}, commit=None,
                tokens=case_tokens(seeds, "Part 1: Calibrators 1"))
    case_record(case_only(two), "Part 2: Calibrators 1 of a review", metrics={"edit_taken": [1, 1]}, commit=None,
                tokens=case_tokens(seeds, "Part 2: Calibrators 1"))
    case_record(case_only(chief), "the Chief Inspector of a review", did="Chief did", metrics={}, commit=None,
                tokens=case_tokens(seeds, "Part 1: Chief Inspector: Calibrators",
                                   "Part 2: Chief Inspector: Calibrators", "Chief Inspector: findings"))


def reverted_extra_test(folder: Path) -> None:
    project, commit = case_project(folder)
    inspector, chief = case_hire(folder, project, "inspector"), case_hire(folder, project, "chief-inspector")
    run = case_run_folder(folder, {"Calibrators 1": 1, "Chief Inspector: merge": 2})
    entries = [
        {"role": "inspector", "worker": inspector, "label": "Calibrators 1", "report": case_report("Calibrators 1"),
         "metrics": {"edit_taken": [1, 1]}},
        {"role": "chief-inspector", "worker": chief, "label": "Chief Inspector", "report": case_report("Chief"),
         "applied": 1},
    ]
    result = {"crews": [], "applied": [{"file": "a.py"}], "not_applied": [], "worker_reports": entries,
              "workers_not_run": []}
    outcome = case_run(folder, project, result, run, "--commit", commit, "--reverted", "1", "2")
    case_refused(outcome, "two --reverted counts for one Chief Inspector entry")
    logs = sorted((folder / "binc-home").rglob("*.log.jsonl"))
    records = [line for log in logs for line in log.read_text().splitlines() if line]
    assert not records, f"a refused run with two --reverted counts for one Chief Inspector entry recorded " \
                        f"{records}: {case_show(outcome)}"


def refused_report_test(folder: Path) -> None:
    project, commit = case_project(folder)
    first, refused = case_hire(folder, project, "inspector"), case_hire(folder, project, "inspector")
    chief = case_hire(folder, project, "chief-inspector")
    seeds = {"Calibrators 1": 1, "Calibrators 2": 2, "Chief Inspector: merge": 4}
    run = case_run_folder(folder, seeds)
    # hr refuses the report of Calibrators 2, because its one fact is not an object.
    entries = [
        {"role": "inspector", "worker": first, "label": "Calibrators 1", "report": case_report("Calibrators 1"),
         "metrics": {"edit_taken": [1, 1]}},
        {"role": "inspector", "worker": refused, "label": "Calibrators 2",
         "report": case_report("Calibrators 2", facts=["a fact that is not an object"]),
         "metrics": {"edit_taken": [0, 1]}},
        {"role": "chief-inspector", "worker": chief, "label": "Chief Inspector", "report": case_report("Chief"),
         "applied": 1},
    ]
    result = {"crews": [], "applied": [{"file": "a.py"}], "not_applied": [], "worker_reports": entries,
              "workers_not_run": []}
    outcome = case_run(folder, project, result, run, "--commit", commit)
    assert outcome.returncode == 1 and "Traceback" not in outcome.stderr, \
        f"a run with one refused report does not exit 1 with no traceback: {case_show(outcome)}"
    assert not case_records(refused), f"the refused report of Calibrators 2 has records {case_records(refused)}"
    case_record(case_only(first), "Calibrators 1, before the refused report", did="Calibrators 1 did",
                commit=commit, tokens=case_tokens(seeds, "Calibrators 1"))
    case_record(case_only(chief), "the Chief Inspector, after the refused report", did="Chief did",
                metrics={"qc_revert": [0, 1], "escaped": [0, 1]}, commit=commit,
                tokens=case_tokens(seeds, "Chief Inspector: merge"))
    case_summary(outcome, 2, 3, [])


def selftest() -> None:
    failed: list[str] = []
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp).resolve()
        for case in (stage_test, parts_test, green_token_test, green_failed_test, review_test, reverted_extra_test,
                     refused_report_test):
            folder = root / case.__name__
            folder.mkdir()
            try:
                case(folder)
            except (Exception, SystemExit) as error:  # noqa: BLE001  # report each failing case, then fail once
                failed.append(case.__name__)
                detail = str(error) if isinstance(error, AssertionError) else f"{type(error).__name__}: {error}"
                print(f"qc_record: FAIL {case.__name__}: {detail}", file=sys.stderr)
    if failed:
        sys.exit(f"qc_record: selftest failed: {', '.join(failed)}")
    print("qc_record: selftest passed")


if __name__ == "__main__":
    selftest()
