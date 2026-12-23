#!/usr/bin/env python3
"""Self-test of binc_cleanup.py, which `binc cleanup --selftest` runs."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills" / "qc" / "scripts"))
from test_support import CASE_TIMEOUT, case_git, case_commit, case_refusal, case_show, case_tool_env  # noqa: E402
from qc_cleanup_test import case_init, case_shift_root, case_state_folder, case_worktrees  # noqa: E402

# Each case makes its own git repository and its own BINC_HOME in a temporary folder, and runs binc_cleanup.py as a
# command in the repository, so the cases do not depend on how the code is split. No case reads or changes the
# project repository or a real state folder.

SCRIPT = Path(__file__).resolve().with_name("binc_cleanup.py")
# Days since the last change of an old item. Each case runs the report with --days 7.
OLD = 40
# The kinds that QcCleanup.sweep prints itself. The report prints no binc cleanup: line for them.
SWEEP_KINDS = ("worktree", "recorded branch", "scratch folder")


def case_time(days: float) -> float:
    return time.time() - days * 86400


def case_stamp(days: float) -> str:
    """Return the time of days ago as the ISO 8601 text that binc writes in period.json and bindings.json."""
    return datetime.fromtimestamp(case_time(days), timezone.utc).isoformat(timespec="seconds")


def case_age(path: Path, days: float) -> Path:
    """Set the modification time of path, and of each path under a folder, to days ago, and return path."""
    stamp = case_time(days)
    for each in [path, *(path.rglob("*") if path.is_dir() else [])]:
        os.utime(each, (stamp, stamp), follow_symlinks=False)
    return path


def case_file(path: Path, days: float = 0) -> Path:
    """Write a file, with its folders, and give it the modification time of days ago."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"{path.name}\n")
    return case_age(path, days)


def case_repo(folder: Path) -> tuple[Path, Path]:
    """Make the repository <folder>/work with one commit on main, and return it and its state folder."""
    repo = case_init(folder / "work")
    case_commit(repo, "Start", {"README.md": "start\n"})
    state = case_state_folder(folder, repo)
    state.mkdir(parents=True)
    return repo, state


def case_period(state: Path, name: str, start_days: float, ended: list[str], open_period: bool = True) -> None:
    """Write period.json: the period name started start_days ago, and is open or ended 1 day later."""
    end = None if open_period else case_stamp(start_days - 1)
    (state / "period.json").write_text(json.dumps({"name": name, "start_timestamp": case_stamp(start_days),
                                                   "end_timestamp": end, "ended": ended}))


def case_report(folder: Path, repo: Path, *args: str) -> subprocess.CompletedProcess:
    """Run binc_cleanup.py --days 7 with args in repo, with the BINC_HOME of the case."""
    return subprocess.run([sys.executable, str(SCRIPT), "--days", "7", *args], cwd=repo, env=case_tool_env(folder),
                          capture_output=True, text=True, timeout=CASE_TIMEOUT)


def case_list(result: subprocess.CompletedProcess, state: Path, what: str) -> dict:
    """Assert that the report exits 0 and writes cleanup-list.json with a list of items, and return its content."""
    path = state / "cleanup-list.json"
    assert result.returncode == 0 and path.is_file(), \
        f"{what}: binc cleanup --days 7 does not exit 0 and write {path}: {case_show(result)}"
    data = json.loads(path.read_text())
    assert isinstance(data.get("items"), list), f"{what}: {path} has no list of items: {data}"
    return data


def case_items(data: dict, repo: Path) -> set[tuple[str, str]]:
    """Return each item of the list as its kind and its path. A file path is absolute, and a ref has no refs/heads/."""
    items = set()
    for item in data["items"]:
        kind, path = item["kind"], item["path"]
        items.add((kind, path.removeprefix("refs/heads/") if kind in ("branch", "recorded branch")
                   else str((repo / path).resolve())))
    return items


def case_line(result: subprocess.CompletedProcess, kind: str, path: str) -> str:
    """Return the stdout line binc cleanup: would remove <kind> <path>: <reason>, or an empty text."""
    prefix = f"binc cleanup: would remove {kind} {path}: "
    return next((line for line in result.stdout.splitlines() if line.startswith(prefix) and line != prefix), "")


def report_kinds_test(folder: Path) -> None:
    repo, state = case_repo(folder)
    shift = case_shift_root(repo)
    case_git(repo, "worktree", "add", "-q", "--detach", str(shift / "old" / "wt"))
    case_age(shift / "old", OLD)
    case_file(shift / "new" / "notes.md")
    case_git(repo, "branch", "binc/x/done")
    case_git(repo, "branch", "binc/r/done")
    (state / "made.json").write_text(json.dumps({"worktrees": [{"path": str(folder / "gone"),
                                                                "branch": "refs/heads/binc/r/done"}]}))
    case_file(state / "scratch" / "stage-1" / "notes.md")
    case_age(case_file(state / "handoffs" / "stage-1" / "report.md").parent, OLD)
    case_file(state / "handoffs" / "fired" / "OLD.md", OLD)
    case_file(state / "handoffs" / "fired" / "NEW.md")
    workers = [case_file(state / "personnel" / "execution" / f"{name}.md") for name in ("OLD", "NEW")]
    (state / "bindings.json").write_text(json.dumps([case_binding(worker, repo, None, days)
                                                     for worker, days in zip(workers, (OLD, 0))]))
    case_period(state, "x", OLD + 10, ["x"], open_period=False)
    case_file(repo / "binc-out" / "x_plan.md", OLD)
    case_file(repo / "binc-out" / "x_notes.md")

    result = case_report(folder, repo)
    data = case_list(result, state, "report_kinds_test")
    expected = {("shift folder", str(shift / "old")), ("worktree", str(shift / "old" / "wt")),
                ("branch", "binc/x/done"), ("recorded branch", "binc/r/done"),
                ("scratch folder", str(state / "scratch" / "stage-1")),
                ("handoff", str(state / "handoffs" / "stage-1")), ("handoff", str(state / "handoffs" / "fired" / "OLD.md")),
                ("binding", str(workers[0])), ("binc-out file", str(repo / "binc-out" / "x_plan.md"))}
    listed = case_items(data, repo)
    assert listed == expected, \
        f"the report does not list exactly the old items: it lists {sorted(listed - expected)} that are not old, " \
        f"and leaves out {sorted(expected - listed)}: {case_show(result)}"
    missing = [(item["kind"], item["path"]) for item in data["items"]
               if item["kind"] not in SWEEP_KINDS and not case_line(result, item["kind"], item["path"])]
    assert not missing, f"the report prints no line 'binc cleanup: would remove <kind> <path>: <reason>' for " \
                        f"{missing}: {case_show(result)}"
    last = re.fullmatch(r"binc cleanup: report of (\d+) items\. The list is in (.+)", result.stdout.splitlines()[-1])
    assert last and int(last.group(1)) == len(data["items"]) \
        and Path(last.group(2)).resolve() == (state / "cleanup-list.json").resolve(), \
        f"the last line of the report is not 'binc cleanup: report of {len(data['items'])} items. The list is in " \
        f"{state / 'cleanup-list.json'}': {case_show(result)}"


def report_period_test(folder: Path) -> None:
    repo, state = case_repo(folder)
    case_period(state, "p", 30, [])
    for days in (10, OLD):
        case_age(case_file(state / "handoffs" / f"stage-{days}" / "report.md").parent, days)

    result = case_report(folder, repo)
    listed = case_items(case_list(result, state, "report_period_test"), repo)
    expected = {("handoff", str(state / "handoffs" / f"stage-{OLD}"))}
    assert listed == expected, \
        f"with a period open for 30 days, the report does not list only the item that changed {OLD} days ago, and " \
        f"not the item that changed 10 days ago: it lists {sorted(listed)}: {case_show(result)}"


def report_worktree_test(folder: Path) -> None:
    repo, state = case_repo(folder)
    shift = case_shift_root(repo)
    for name in ("clean", "changed"):
        case_git(repo, "worktree", "add", "-q", "--detach", str(shift / name / "wt"))
    (shift / "changed" / "wt" / "draft.txt").write_text("a change that the main worktree does not hold\n")
    for name in ("clean", "changed"):
        case_age(shift / name, OLD)

    result = case_report(folder, repo)
    listed = case_items(case_list(result, state, "report_worktree_test"), repo)
    expected = {("shift folder", str(shift / "clean")), ("worktree", str(shift / "clean" / "wt"))}
    assert listed == expected, \
        f"the report does not list exactly the shift folder with a clean worktree and that worktree, and not the " \
        f"shift folder whose worktree has a change: it lists {sorted(listed)}: {case_show(result)}"


def report_branch_test(folder: Path) -> None:
    repo, state = case_repo(folder)
    for name in ("binc/x/z", "add-colour-scheme"):
        case_git(repo, "branch", name)
    extra = case_git(repo, "commit-tree", "HEAD^{tree}", "-p", "HEAD", "-m", "A commit that HEAD does not hold")
    case_git(repo, "branch", "binc/x/y", extra)

    result = case_report(folder, repo)
    listed = case_items(case_list(result, state, "report_branch_test"), repo)
    assert listed == {("branch", "binc/x/z")}, \
        f"the report does not list only the branch binc/x/z, and not binc/x/y with a commit that HEAD does not hold, " \
        f"or the Client's branch add-colour-scheme: it lists {sorted(listed)}: {case_show(result)}"


def report_out_test(folder: Path) -> None:
    repo, state = case_repo(folder)
    case_period(state, "x-2", 30, ["x", "y"])
    for name in ("x_plan.md", "y_plan.md"):
        case_file(repo / "binc-out" / name, OLD)

    result = case_report(folder, repo)
    listed = case_items(case_list(result, state, "report_out_test"), repo)
    expected = {("binc-out file", str(repo / "binc-out" / "y_plan.md"))}
    assert listed == expected, \
        f"with the open period x-2, the report does not list only y_plan.md, and not x_plan.md: it lists " \
        f"{sorted(listed)}: {case_show(result)}"


def report_only_test(folder: Path) -> None:
    repo, state = case_repo(folder)
    shift = case_shift_root(repo)
    case_git(repo, "worktree", "add", "-q", "--detach", str(shift / "old" / "wt"))
    case_age(shift / "old", OLD)
    case_git(repo, "branch", "binc/x/done")
    case_file(state / "scratch" / "stage-1" / "notes.md")
    case_file(state / "handoffs" / "fired" / "OLD.md", OLD)
    case_file(state / "ledger" / "old.jsonl", OLD)
    case_period(state, "x", OLD + 10, ["x"], open_period=False)
    case_file(repo / "binc-out" / "x_plan.md", OLD)
    git_dir = repo / ".git"

    def snapshot() -> tuple:
        # git may write its own files under .git when it reads a worktree (assumed), but the shift folders are in .git/binc.
        files = {str(path): (path.read_bytes() if path.is_file() else None) for path in folder.rglob("*")
                 if path.name not in ("cleanup-list.json", ".lock")
                 and (not path.is_relative_to(git_dir) or path.is_relative_to(git_dir / "binc"))}
        return files, case_git(repo, "for-each-ref"), case_git(repo, "worktree", "list", "--porcelain")

    before = snapshot()
    result = case_report(folder, repo, "--ledgers")
    data = case_list(result, state, "report_only_test")
    after = snapshot()
    changed = sorted(path for path in before[0].keys() | after[0].keys() if before[0].get(path) != after[0].get(path))
    assert data["items"] and after == before, \
        f"the report lists no item, or changes a file but cleanup-list.json, a ref, or a worktree: the changed " \
        f"files are {changed}: {case_show(result)}"


def report_ledgers_test(folder: Path) -> None:
    repo, state = case_repo(folder)
    ledger = state / "ledger"
    ledger.mkdir()
    (ledger / "old.jsonl").write_text(json.dumps(
        {"event_timestamp": case_stamp(OLD), "event": "PeriodStart", "period": "q4-audit"}) + "\n")
    case_age(ledger / "old.jsonl", OLD)
    case_file(ledger / "new.jsonl")
    case_file(ledger / "cur.jsonl", OLD)
    (ledger / "current").write_text("cur\n")

    result = case_report(folder, repo)
    data = case_list(result, state, "report_ledgers_test")
    ledgers = {item for item in case_items(data, repo) if item[0] == "ledger"}
    assert data.get("ledgers") is False and not ledgers, \
        f"with no option, the list does not hold \"ledgers\": false and no ledger item: {data}: {case_show(result)}"

    result = case_report(folder, repo, "--ledgers")
    data = case_list(result, state, "report_ledgers_test --ledgers")
    ledgers = {item for item in case_items(data, repo) if item[0] == "ledger"}
    assert data.get("ledgers") is True and ledgers == {("ledger", str(ledger / "old.jsonl"))}, \
        f"with --ledgers, the list does not hold \"ledgers\": true and only the ledger item old.jsonl, and not " \
        f"new.jsonl or cur.jsonl of ledger/current: {data}: {case_show(result)}"
    path = next(item["path"] for item in data["items"] if item["kind"] == "ledger")
    line = case_line(result, "ledger", path)
    assert "q4-audit" in line and "binc finance payroll" in line, \
        f"the line of old.jsonl does not name its period q4-audit and binc finance payroll: {case_show(result)}"


def case_apply(folder: Path, repo: Path) -> subprocess.CompletedProcess:
    """Run binc_cleanup.py --apply in repo, with the BINC_HOME of the case."""
    return subprocess.run([sys.executable, str(SCRIPT), "--apply"], cwd=repo, env=case_tool_env(folder),
                          capture_output=True, text=True, timeout=CASE_TIMEOUT)


def case_ledger(path: Path, *records: dict) -> Path:
    """Write the ledger file path with one JSON line for each record."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(record) + "\n" for record in records))
    return path


def case_binding(worker: Path, tree: Path, agent_id: str | None, days: float) -> dict:
    """Return a bindings.json entry of worker, bound days ago."""
    return {"worker": str(worker), "agent_type": "toolmaker", "paths": [], "allow_test_changes": False,
            "tree": str(tree), "agent_id": agent_id, "bound_timestamp": case_stamp(days)}


def case_removed_line(item: dict) -> str:
    """Return the line that --apply prints when it removes a list item. The sweep prints the line of its own items."""
    kind, path = item["kind"], item["path"]
    if kind == "recorded branch":
        return f"qc_cleanup: removed branch {path.removeprefix('refs/heads/')}"
    return f"{'qc_cleanup' if kind in SWEEP_KINDS else 'binc cleanup'}: removed {kind} {path}"


def apply_old_test(folder: Path) -> None:
    repo, state = case_repo(folder)
    shift = case_shift_root(repo)
    case_git(repo, "worktree", "add", "-q", "--detach", str(shift / "old" / "wt"))
    case_age(shift / "old", OLD)
    case_file(shift / "new" / "notes.md")
    case_git(repo, "branch", "binc/x/done")
    case_git(repo, "branch", "binc/r/done")
    (state / "made.json").write_text(json.dumps({"worktrees": [{"path": str(folder / "gone"),
                                                                "branch": "refs/heads/binc/r/done"}]}))
    case_file(state / "scratch" / "stage-1" / "notes.md")
    case_age(case_file(state / "handoffs" / "stage-1" / "report.md").parent, OLD)
    case_file(state / "handoffs" / "fired" / "OLD.md", OLD)
    case_file(state / "handoffs" / "fired" / "NEW.md")
    workers = [case_file(state / "personnel" / "execution" / f"{name}.md") for name in ("OLD", "NEW")]
    # The new binding is claimed by an agent that stopped, so no agent runs.
    (state / "bindings.json").write_text(json.dumps([case_binding(workers[0], repo, None, OLD),
                                                     case_binding(workers[1], repo, "agent-new", 0)]))
    ledger = state / "ledger"
    case_age(case_ledger(ledger / "old.jsonl", {"event_timestamp": case_stamp(OLD), "event": "PeriodStart",
                                                "period": "x"}), OLD)
    case_ledger(ledger / "new.jsonl", {"event_timestamp": case_stamp(0), "event": "PeriodStart", "period": "y"})
    case_age(case_ledger(ledger / "cur.jsonl",
                         *({"event_timestamp": case_stamp(0), "event": event, "agent_id": "agent-new"}
                           for event in ("SubagentStart", "SubagentStop"))), OLD)
    (ledger / "current").write_text("cur\n")
    case_period(state, "x", OLD + 10, ["x"], open_period=False)
    case_file(repo / "binc-out" / "x_plan.md", OLD)
    case_file(repo / "binc-out" / "x_notes.md")
    data = case_list(case_report(folder, repo, "--ledgers"), state, "apply_old_test")
    expected = {("shift folder", str(shift / "old")), ("worktree", str(shift / "old" / "wt")),
                ("branch", "binc/x/done"), ("recorded branch", "binc/r/done"),
                ("scratch folder", str(state / "scratch" / "stage-1")),
                ("handoff", str(state / "handoffs" / "stage-1")), ("handoff", str(state / "handoffs" / "fired" / "OLD.md")),
                ("binding", str(workers[0])), ("ledger", str(ledger / "old.jsonl")),
                ("binc-out file", str(repo / "binc-out" / "x_plan.md"))}
    assert case_items(data, repo) == expected, f"apply_old_test: the fixture report does not list each kind: {data}"

    result = case_apply(folder, repo)
    lines = result.stdout.splitlines()
    missing = [line for line in map(case_removed_line, data["items"]) if line not in lines]
    assert result.returncode == 0 and not missing, \
        f"binc cleanup --apply does not exit 0 and print a removed line for each list item: it misses {missing}: " \
        f"{case_show(result)}"
    count = f"binc cleanup: removed {len(data['items'])} items, kept 0"
    assert lines[-1] == count and not (state / "cleanup-list.json").exists(), \
        f"binc cleanup --apply does not end with '{count}', or leaves cleanup-list.json: {case_show(result)}"
    paths = [shift / "old", state / "scratch" / "stage-1", state / "handoffs" / "stage-1",
             state / "handoffs" / "fired" / "OLD.md", ledger / "old.jsonl", repo / "binc-out" / "x_plan.md"]
    left = [str(path) for path in paths if path.exists() or path.is_symlink()]
    refs = case_git(repo, "for-each-ref", "--format=%(refname)", "refs/heads/binc/").split()
    bound = [binding["worker"] for binding in json.loads((state / "bindings.json").read_text())]
    assert not left and not refs and str(shift / "old" / "wt") not in case_worktrees(repo) \
        and bound == [str(workers[1])], \
        f"binc cleanup --apply does not remove each list item: the files {left}, the branches {refs}, the worktrees " \
        f"{case_worktrees(repo)}, and the bindings {bound} are left: {case_show(result)}"
    kept = [shift / "new", state / "handoffs" / "fired" / "NEW.md", ledger / "new.jsonl", ledger / "cur.jsonl",
            ledger / "current", repo / "binc-out" / "x_notes.md", *workers]
    gone = [str(path) for path in kept if not path.exists()]
    assert not gone, f"binc cleanup --apply removes {gone}, which the list does not hold: {case_show(result)}"


def apply_changed_test(folder: Path) -> None:
    repo, state = case_repo(folder)
    handoff = case_age(case_file(state / "handoffs" / "stage-1" / "report.md").parent, OLD)
    forged = case_file(folder / "precious" / "keep.md", OLD)
    unlisted = case_file(state / "handoffs" / "stage-2" / "report.md").parent
    data = case_list(case_report(folder, repo), state, "apply_changed_test")
    assert case_items(data, repo) == {("handoff", str(handoff))}, \
        f"apply_changed_test: the fixture report does not list only {handoff}: {data}"
    # A file in the handoff after the report makes it new. The forged item is a path that no report holds. The
    # unlisted handoff becomes old after the report, so the new report holds it, but the list does not.
    case_file(handoff / "late.md")
    case_age(unlisted, OLD)
    data["items"].append({"kind": "handoff", "path": str(forged)})
    (state / "cleanup-list.json").write_text(json.dumps(data))

    result = case_apply(folder, repo)
    lines = result.stdout.splitlines()
    expected = [f"binc cleanup: kept handoff {path}: the report does not hold it now" for path in (handoff, forged)]
    missing = [line for line in expected if line not in lines]
    assert not missing and (handoff / "late.md").is_file() and forged.is_file(), \
        f"binc cleanup --apply does not keep the handoff that changed after the report and the forged path, with the " \
        f"lines {missing}: {case_show(result)}"
    assert (unlisted / "report.md").is_file(), \
        f"binc cleanup --apply removes {unlisted}, which became old after the report and is not in the list: " \
        f"{case_show(result)}"


def apply_sweep_test(folder: Path) -> None:
    repo, state = case_repo(folder)
    worktree = case_shift_root(repo) / "new" / "wt"
    case_git(repo, "worktree", "add", "-q", "--detach", str(worktree))
    listed, late = state / "scratch" / "stage-1", state / "scratch" / "stage-2"
    case_file(listed / "notes.md")
    data = case_list(case_report(folder, repo), state, "apply_sweep_test")
    assert case_items(data, repo) == {("worktree", str(worktree)), ("scratch folder", str(listed))}, \
        f"apply_sweep_test: the fixture report does not list only the worktree and {listed}: {data}"
    case_file(late / "notes.md")

    result = case_apply(folder, repo)
    assert result.returncode == 0 and not worktree.exists() and str(worktree) not in case_worktrees(repo) \
        and not listed.exists(), \
        f"binc cleanup --apply does not exit 0 and remove the listed worktree and scratch folder: {case_show(result)}"
    assert (late / "notes.md").is_file(), \
        f"binc cleanup --apply removes the scratch folder {late}, which came after the report: {case_show(result)}"


def apply_running_test(folder: Path) -> None:
    repo, state = case_repo(folder)
    handoff = case_age(case_file(state / "handoffs" / "stage-1" / "report.md").parent, OLD)
    scratch = case_file(state / "scratch" / "stage-1" / "notes.md").parent
    worker = case_file(state / "personnel" / "execution" / "TOOLMAKER-Run.md")
    # The binding is new, so the list does not hold it, and its agent started and did not stop.
    (state / "bindings.json").write_text(json.dumps([case_binding(worker, repo, "agent-run", 0)]))
    case_ledger(state / "ledger" / "s1.jsonl", {"event_timestamp": case_stamp(0), "event": "SubagentStart",
                                                "agent_id": "agent-run"})
    (state / "ledger" / "current").write_text("s1\n")
    data = case_list(case_report(folder, repo), state, "apply_running_test")
    assert case_items(data, repo) == {("handoff", str(handoff)), ("scratch folder", str(scratch))}, \
        f"apply_running_test: the fixture report does not list only {handoff} and {scratch}: {data}"
    bindings = (state / "bindings.json").read_text()

    result = case_apply(folder, repo)
    case_refusal(result, "binc cleanup", re.escape(str(worker)), "binc cleanup --apply while a bound worker runs")
    assert (handoff / "report.md").is_file() and (scratch / "notes.md").is_file() \
        and (state / "bindings.json").read_text() == bindings, \
        f"binc cleanup --apply removes an item while a bound worker runs: {case_show(result)}"


def apply_bad_list_test(folder: Path) -> None:
    repo, state = case_repo(folder)
    handoff = case_age(case_file(state / "handoffs" / "stage-1" / "report.md").parent, OLD)
    listed = state / "cleanup-list.json"
    data = case_list(case_report(folder, repo), state, "apply_bad_list_test")
    assert case_items(data, repo) == {("handoff", str(handoff))}, \
        f"apply_bad_list_test: the fixture report does not list only {handoff}: {data}"
    for what, text in (("not valid JSON", '{"days": 7, "items": ['),
                       ("no items list", json.dumps({"days": 7, "ledgers": False}))):
        listed.write_text(text)
        result = case_apply(folder, repo)
        case_refusal(result, "binc cleanup", re.escape(str(listed)), f"binc cleanup --apply with a list of {what}")
        assert (handoff / "report.md").is_file(), \
            f"binc cleanup --apply with a list of {what} removes {handoff}: {case_show(result)}"


def apply_kept_shift_test(folder: Path) -> None:
    repo, state = case_repo(folder)
    shift = case_shift_root(repo) / "old"
    worktree = shift / "wt"
    case_git(repo, "worktree", "add", "-q", "--detach", str(worktree))
    # A dry run of the sweep lists the locked worktree, but git worktree remove refuses it, so the sweep keeps it.
    case_git(repo, "worktree", "lock", str(worktree))
    case_age(shift, OLD)
    data = case_list(case_report(folder, repo), state, "apply_kept_shift_test")
    assert case_items(data, repo) == {("shift folder", str(shift)), ("worktree", str(worktree))}, \
        f"apply_kept_shift_test: the fixture report does not list only {shift} and its worktree: {data}"
    path = next(item["path"] for item in data["items"] if item["kind"] == "shift folder")

    result = case_apply(folder, repo)
    line = f"binc cleanup: kept shift folder {path}: a worktree in it stays"
    assert line in result.stdout.splitlines() and (worktree / "README.md").is_file() \
        and str(worktree) in case_worktrees(repo), \
        f"binc cleanup --apply does not keep the shift folder whose worktree the sweep keeps, with the line " \
        f"'{line}': {case_show(result)}"


def apply_prunable_test(folder: Path) -> None:
    repo, state = case_repo(folder)
    shift = case_shift_root(repo) / "old"
    worktree = shift / "wt"
    case_git(repo, "worktree", "add", "-q", "--detach", str(worktree))
    # The worktree folder is gone, so git marks its entry prunable, and the report does not count it.
    (worktree / "README.md").unlink()
    (worktree / ".git").unlink()
    worktree.rmdir()
    case_age(shift, OLD)
    data = case_list(case_report(folder, repo), state, "apply_prunable_test")
    assert case_items(data, repo) == {("shift folder", str(shift))}, \
        f"apply_prunable_test: the fixture report does not list only {shift}: {data}"

    result = case_apply(folder, repo)
    assert result.returncode == 0 and not shift.exists(), \
        f"binc cleanup --apply does not remove the shift folder whose worktree folder is gone: {case_show(result)}"


def selftest() -> None:
    failed: list[str] = []
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp).resolve()
        for case in (report_kinds_test, report_period_test, report_worktree_test, report_branch_test,
                     report_out_test, report_only_test, report_ledgers_test,
                     apply_old_test, apply_changed_test, apply_sweep_test, apply_running_test,
                     apply_bad_list_test, apply_kept_shift_test, apply_prunable_test):
            folder = root / case.__name__
            folder.mkdir()
            try:
                case(folder)
            except (Exception, SystemExit) as error:  # noqa: BLE001  # report each failing case, then fail once
                failed.append(case.__name__)
                detail = str(error) if isinstance(error, AssertionError) else f"{type(error).__name__}: {error}"
                print(f"binc_cleanup: FAIL {case.__name__}: {detail}", file=sys.stderr)
    if failed:
        sys.exit(f"binc_cleanup: selftest failed: {', '.join(failed)}")
    print("binc_cleanup: selftest passed")


if __name__ == "__main__":
    selftest()
