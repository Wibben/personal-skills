#!/usr/bin/env python3
"""Self-test of inventory.py, which `python3 skills/config-cleanup/scripts/inventory.py --selftest` runs."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

SCRIPT = Path(__file__).resolve().with_name("inventory.py")
DAY_S = 24 * 3600


def _run(folder: Path, *args: str) -> list[str]:
    """Run inventory.py on the fake Claude folder in `folder`, and give its stdout lines."""
    env = dict(os.environ, HOME=str(folder))
    done = subprocess.run([sys.executable, str(SCRIPT), "--claude-dir", str(folder / "claude"),
                           "--config", str(folder / "claude.json"), *args],
                          cwd=folder, env=env, capture_output=True, text=True, timeout=10)
    assert done.returncode == 0, f"inventory.py {' '.join(args)} exited {done.returncode}: {done.stderr.strip()}"
    return done.stdout.splitlines()


def _report(folder: Path) -> dict:
    return json.loads("\n".join(_run(folder, "--json")))


def _write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")


def _write_file(path: Path, size: int, age_days: float) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"\0" * size)
    _set_age(path, age_days)


def _set_age(path: Path, age_days: float) -> None:
    stamp = time.time() - age_days * DAY_S
    os.utime(path, (stamp, stamp))


def _paths(items: list[str]) -> set[Path]:
    """Give the resolved path of each report item, which inventory.py prints as an absolute path."""
    return {Path(item).resolve() for item in items}


def _section(out: list[str], title: str) -> list[str]:
    """Give the lines of the printed section whose heading holds `title`."""
    starts = [n for n, line in enumerate(out) if line.startswith("#") and title in line]
    assert starts, f"the printed report has no section {title!r}"
    lines = []
    for line in out[starts[0] + 1:]:
        if line.startswith("## "):
            break
        lines.append(line)
    return lines


def _perm_items(report: dict, why_start: str) -> list[tuple[str, str, str]]:
    """Give (list, rule, why) of each `perms` item whose `why` starts with `why_start`, sorted."""
    return sorted((str(item.get("list")), item["rule"], item["why"])
                  for item in report["perms"] if item["why"].startswith(why_start))


def report_hooks_test(folder: Path) -> None:
    claude = folder / "claude"
    for name in ("guard.py", "notify.sh", "orphan.sh"):
        _write_file(claude / "hooks" / name, 10, 0)
    _write_json(claude / "settings.json", {
        "hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [
            {"type": "command", "command": "python3 ~/.claude/hooks/guard.py"}]}]},
        "permissions": {"allow": []}})
    _write_json(claude / "settings.local.json", {
        "hooks": {"Stop": [{"hooks": [{"type": "command", "command": "bash $HOME/.claude/hooks/notify.sh"}]}]}})
    report = _report(folder)
    assert "hooks" in report, "the JSON report has no key 'hooks' for hook scripts that no setting names"
    found = sorted(path.name for path in _paths(report["hooks"]))
    assert found == ["orphan.sh"], \
        f"hooks lists {found}, wants ['orphan.sh']: settings.json names guard.py, settings.local.json names notify.sh"
    out = _run(folder)
    section = _section(out, "Hook scripts that no setting names")
    assert any("orphan.sh" in line for line in section), "the hook section does not print orphan.sh"
    commands = [line for line in out if line.startswith("!") and "orphan.sh" in line]
    assert not commands, f"a ! command holds the hook script orphan.sh: {commands[0]}"


def report_duplicate_test(folder: Path) -> None:
    claude = folder / "claude"
    _write_json(claude / "settings.json", {"permissions": {
        "allow": ["Bash(cat /etc/hosts)", "Bash(npm test)"],
        "ask": ["Bash(npm test)", "WebFetch", "Bash(npm test)"],
        "deny": ["Read(./.env)", "WebSearch", "Read(./.env)"]}})
    report = _report(folder)
    duplicates = _perm_items(report, "duplicate")
    want = [("ask", "Bash(npm test)", "duplicate"), ("deny", "Read(./.env)", "duplicate")]
    assert duplicates == want, f"duplicate perms items are {duplicates}, wants {want}"
    one_off = _perm_items(report, "exact command")
    want = [("allow", "Bash(cat /etc/hosts)", "exact command with a literal path")]
    assert one_off == want, f"one-off perms items are {one_off}, wants {want}"
    section = _section(_run(folder), "Permission rules: one-off, duplicate, or covered")
    assert any("Read(./.env)" in line and "duplicate" in line for line in section), \
        "the permission section does not print the duplicate Read(./.env)"


def report_covered_test(folder: Path) -> None:
    claude = folder / "claude"
    _write_json(claude / "settings.json", {"permissions": {
        "allow": ["Read(*)", "Read(./notes.md)", "mcp__slack__*"],
        "ask": ["Bash(git log:*)", "Bash(git log --oneline)", "Bash(npm * --verbose)",
                "Bash(npm test --verbose)", "Bash(npm ci --verbose --dry)", "Bash(git:* push)",
                "Bash(git -C repo push)"],
        "deny": ["Bash", "Bash(git status)", "mcp__github__*", "mcp__github__create_issue",
                 "mcp__slack__post"]}})
    report = _report(folder)
    covered = _perm_items(report, "covered by")
    want = sorted([
        ("allow", "Read(./notes.md)", "covered by Read(*)"),
        ("ask", "Bash(git log --oneline)", "covered by Bash(git log:*)"),
        ("ask", "Bash(npm test --verbose)", "covered by Bash(npm * --verbose)"),
        ("deny", "Bash(git status)", "covered by Bash"),
        ("deny", "mcp__github__create_issue", "covered by mcp__github__*"),
    ])
    assert covered == want, f"covered perms items are {covered}, wants {want}"


def report_caches_test(folder: Path) -> None:
    claude = folder / "claude"
    (claude / "skills" / ".trash").mkdir(parents=True)
    _write_file(claude / "cache" / "old-big.bin", 1_000_000, 40)
    _write_file(claude / "debug" / "old-session" / "a.log", 600_000, 40)
    _write_file(claude / "debug" / "old-session" / "b.log", 600_000, 40)
    _write_file(claude / "cache" / "old-small.bin", 999_999, 40)
    _write_file(claude / "cache" / "new-big.bin", 2_000_000, 20)
    _write_file(claude / "debug" / "mixed-session" / "a.log", 1_200_000, 40)
    _write_file(claude / "debug" / "mixed-session" / "b.log", 10, 1)
    _set_age(claude / "debug" / "mixed-session", 40)
    _write_file(claude / "file-history" / "old-big.bin", 2_000_000, 40)
    report = _report(folder)
    assert "caches" in report, "the JSON report has no key 'caches' for large cache entries older than 30 days"
    found = sorted(str(path.relative_to(claude.resolve())) for path in _paths(report["caches"]))
    want = ["cache/old-big.bin", "debug/old-session"]
    assert found == want, f"caches lists {found}, wants {want}"
    out = _run(folder)
    section = _section(out, "Large cache entries older than 30 days")
    commands = [line for line in section if line.startswith("!")]
    assert any(all(entry in line for entry in want) for line in commands), \
        f"the cache section has no ! command with both entries: {commands}"
    mixed = [line for line in out if line.startswith("!") and "/skills/.trash" in line and "old-big.bin" in line]
    assert not mixed, f"one ! command holds a cache entry and the trash folder of the delete list: {mixed[0]}"


def _today() -> set[str]:
    """Give the local and the UTC date in ISO form, as a log line can hold either."""
    return {time.strftime("%Y-%m-%d"), time.strftime("%Y-%m-%d", time.gmtime())}


def _record(folder: Path, report: dict) -> list[str]:
    """Save `report` as the JSON report before the cleanup, run --record on it, and give the log lines."""
    saved = folder / "report.json"
    _write_json(saved, report)
    dates = _today()
    _run(folder, "--record", str(saved))
    dates |= _today()
    log = folder / "claude" / "cleanup-log.md"
    assert log.is_file(), "--record wrote no cleanup-log.md in the Claude folder"
    lines = log.read_text(encoding="utf-8").splitlines()
    items = ([item["path"] for item in report["delete"]] + report["caches"] + report["config"]
             + [item["rule"] for item in report["perms"]])
    for line in lines:
        if not line.startswith("#") and any(item in line for item in items):
            assert any(date in line for date in dates), f"the log line has no date of today {sorted(dates)}: {line}"
    return lines


def _snapshots(claude: Path, count: int) -> list[str]:
    """Write `count` shell snapshots, oldest first, and give the paths that the report lists to delete."""
    for n in range(count):
        _write_file(claude / "shell-snapshots" / f"snap-{n}.sh", 10, count - n)
    return [str(claude / "shell-snapshots" / f"snap-{n}.sh") for n in range(count - 1)]


def _with(lines: list[str], text: str) -> list[str]:
    return [line for line in lines if text in line]


def record_files_test(folder: Path) -> None:
    claude = folder / "claude"
    gone_snapshot, kept_snapshot = _snapshots(claude, 3)
    _write_file(claude / "cache" / "gone.bin", 1_000_000, 40)
    _write_file(claude / "cache" / "kept.bin", 1_000_000, 40)
    gone_project, kept_project = str(folder / "gone-project"), str(folder / "kept-project")
    _write_json(folder / "claude.json", {"projects": {gone_project: {}, kept_project: {}}})
    report = _report(folder)
    gone_cache, kept_cache = (str(claude / "cache" / name) for name in ("gone.bin", "kept.bin"))
    assert sorted(report["caches"]) == [gone_cache, kept_cache], f"caches lists {report['caches']}"
    Path(gone_snapshot).unlink()
    Path(gone_cache).unlink()
    _write_json(folder / "claude.json", {"projects": {kept_project: {}}})
    lines = _record(folder, report)
    for gone in (gone_snapshot, gone_cache, gone_project):
        assert len(_with(lines, gone)) == 1, f"the log has {len(_with(lines, gone))} lines with the gone item {gone}, wants 1: {lines}"
    for kept in (kept_snapshot, kept_cache, kept_project):
        assert not _with(lines, kept), f"the log has a line for {kept}, which is still there: {_with(lines, kept)[0]}"


def record_perms_test(folder: Path) -> None:
    claude = folder / "claude"
    rule = "Bash(git log --oneline)"
    _write_json(claude / "settings.json", {"permissions": {"ask": ["Bash(git log:*)", rule]}})
    _write_json(claude / "settings.local.json", {"permissions": {"allow": [rule], "ask": ["Bash(git log:*)", rule]}})
    report = _report(folder)
    listed = sorted((item["file"], item["list"]) for item in report["perms"] if item["rule"] == rule)
    want = [("settings.json", "ask"), ("settings.local.json", "allow"), ("settings.local.json", "ask")]
    assert listed == want, f"perms lists {rule} for {listed}, wants {want}"
    _write_json(claude / "settings.json", {"permissions": {"ask": [rule]}})
    _write_json(claude / "settings.local.json", {"permissions": {"allow": [rule], "ask": ["Bash(git log:*)"]}})
    lines = _with(_record(folder, report), rule)
    assert len(lines) == 1, \
        f"the log has {len(lines)} lines with {rule}, wants 1: only the ask rule of settings.local.json is gone: {lines}"
    for text in ("settings.local.json", "permissions.ask", f"Undo: add `{rule}`"):
        assert text in lines[0], f"the log line of the gone rule has no {text!r} for its file and undo note: {lines[0]}"


def record_append_test(folder: Path) -> None:
    claude = folder / "claude"
    first, second, third = _snapshots(claude, 4)
    report = _report(folder)
    Path(first).unlink()
    before = _record(folder, report)
    assert len(_with(before, first)) == 1, f"the first run logs {len(_with(before, first))} lines with {first}, wants 1"
    report = _report(folder)
    Path(second).unlink()
    after = _record(folder, report)
    assert after[:len(before)] == before, f"the second run changed the earlier lines {before}: the log is now {after}"
    new = after[len(before):]
    assert len(_with(new, second)) == 1 and not _with(new, first), \
        f"the second run appended {new}, wants one line with {second} only"
    assert not _with(after, third), f"the log has a line for {third}, which is still there"


CASES = [report_hooks_test, report_duplicate_test, report_covered_test, report_caches_test,
         record_files_test, record_perms_test, record_append_test]


def selftest() -> None:
    failed = []
    for case in CASES:
        with tempfile.TemporaryDirectory() as folder:
            try:
                case(Path(folder))
            except (AssertionError, OSError, subprocess.SubprocessError, ValueError, KeyError) as error:
                failed.append(case.__name__)
                print(f"FAIL {case.__name__}: {type(error).__name__}: {error}")
    if failed:
        sys.exit(f"inventory: selftest failed: {len(failed)} of {len(CASES)} cases: {', '.join(failed)}")
    print("inventory: selftest passed")


if __name__ == "__main__":
    selftest()
