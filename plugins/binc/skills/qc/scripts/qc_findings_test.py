#!/usr/bin/env python3
"""Self-test of qc_findings.py, which `binc qc findings --selftest` runs."""

from __future__ import annotations

import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts"))
from test_support import CASE_TIMEOUT, case_refusal, case_show  # noqa: E402

# The script under test. Each run reads this name, so a caller can point it at another build.
SCRIPT = Path(__file__).resolve().with_name("qc_findings.py")


# Self-test. Each case writes its journals and its findings files in a temporary folder, and runs qc_findings.py as a
# command, so the cases do not depend on how the code is split.

CASE_FINDINGS_LABEL = "Chief Inspector: findings"
CASE_COLUMNS = ["Open", "Partly patched", "Patched", "Total"]


def case_tool(folder: Path, *args: str) -> subprocess.CompletedProcess:
    """Run the script with args, in folder."""
    return subprocess.run([sys.executable, str(SCRIPT), *args], cwd=folder, capture_output=True, text=True,
                          timeout=CASE_TIMEOUT)


def case_said(result: subprocess.CompletedProcess, text: str) -> bool:
    """Return True when a stdout line is text, with or without the prefix qc_findings: ."""
    return any(line in (text, f"qc_findings: {text}") for line in result.stdout.splitlines())


def case_refused(result: subprocess.CompletedProcess, what: str, pattern: str) -> None:
    """Assert that the run exits 1 with a qc_findings: line on stderr that pattern finds, and no traceback."""
    refusals = case_refusal(result, "qc_findings", pattern, what)
    assert any(re.search(pattern, line) for line in result.stderr.splitlines() if line in refusals), \
        f"{what}: the refusal line that {pattern!r} finds is not on stderr: {case_show(result)}"


def case_finding(n: int, severity: str, *, branch: str | None = None, drop: tuple[str, ...] = ()) -> dict:
    """Return kept finding n of the findings call, without the keys in drop. Each text of it holds n."""
    finding = {"title": f"Title of finding {n}", "severity": severity, "kind": "defect", "file": f"src/module{n}.py",
               "line": 10 + n,
               "evidence": {"command": f"python3 probe{n}.py", "output": f"probe {n} prints a wrong total",
                            "source": f"src/caller{n}.py:{40 + n}"},
               "fix": f"Fix the total of module {n}.", "reviewers": [f"Part 1: Line Inspector {n}"],
               "check": "reproduced", "check_note": f"The probe of finding {n} failed as reported."}
    if branch is not None:
        finding["branch"] = branch
    for key in drop:
        del finding[key]
    return finding


def case_started(agent: str, label: str, phase: str) -> dict:
    return {"type": "started", "key": f"v2:{agent}", "agentId": agent, "label": label, "phase": phase}


def case_result(agent: str, result: dict) -> dict:
    return {"type": "result", "key": f"v2:{agent}", "agentId": agent, "result": result, "toolsUsed": []}


def case_journal(run: Path, records: list[dict]) -> Path:
    """Make the run folder with a journal.jsonl of records, one JSON object on each line, and return the folder."""
    run.mkdir(parents=True)
    (run / "journal.jsonl").write_text("".join(json.dumps(record) + "\n" for record in records))
    return run


def case_review_journal(findings: list[dict], *, with_findings_call: bool = True,
                        findings_result: bool = True) -> list[dict]:
    """Return the records of a review shift whose second findings call returns findings.

    The first findings call returns no finding. Two verifying calls return a kept finding each, and one rejected
    finding in all. The verifying call of the Labellers is a retry: its first attempt rejects a finding, and its
    last attempt rejects none. Each Reviewer result has a rejected item, which is not a rejected finding. The last
    record is the result of a Reviewer with two findings. Without findings_result, the findings calls start and
    return nothing.
    """
    reviewer = {"findings": [case_finding(8, "blocker"), case_finding(9, "nit")],
                "rejected": [{"title": "Title of a Reviewer item", "why": "A Reviewer rejects nothing."}], "report": {}}
    labellers = "Part 1: Chief Inspector: Labellers"
    records = [
        {"type": "launched", "inputSha256": "0" * 64},
        case_started("r1", "Part 1: Line Inspector 1", "Inspect"),
        case_started("r2", "Part 1: Labellers 1", "Inspect"),
        case_result("r1", reviewer),
        case_started("v1", "Part 1: Chief Inspector: Line Inspectors", "Judge"),
        case_started("v0", labellers, "Judge"),
        case_result("v0", {"findings": [case_finding(7, "should-fix")],
                           "rejected": [{"title": "Title of a retried finding", "why": "The first attempt rejects it."}],
                           "report": {}}),
        case_started("v2", labellers, "Judge"),
        case_result("v1", {"findings": [case_finding(6, "blocker")],
                           "rejected": [{"title": "Title of the rejected finding", "why": "The caller checks it."}],
                           "report": {}}),
        case_result("v2", {"findings": [case_finding(7, "should-fix")], "rejected": [], "report": {}}),
    ]
    if with_findings_call:
        first, second = case_started("c1", CASE_FINDINGS_LABEL, "Merge"), case_started("c2", CASE_FINDINGS_LABEL, "Merge")
        records += [first, case_result("c1", {"findings": [], "report": {}}), second,
                    case_result("c2", {"findings": findings, "report": {}})] if findings_result else [first, second]
    records.append(case_result("r2", reviewer))
    return records


def case_file(path: Path, findings: list[dict], rejected: list[dict] | None = None) -> Path:
    """Write a findings file with an indent of 2 and a final newline, and return its path."""
    data = {"findings": findings, "rejected": rejected if rejected is not None else []}
    path.write_text(json.dumps(data, indent=2) + "\n")
    return path


def case_stored(n: int, severity: str, status: str, **extra: object) -> dict:
    """Return finding n of a findings file, with the ID Fn and status."""
    return {**case_finding(n, severity, **extra), "id": f"F{n}", "status": status}


def case_table(stdout: str) -> dict[str, list[str]]:
    """Return the cells of each Markdown table row, keyed by the text of its first cell."""
    rows = {}
    for line in stdout.splitlines():
        line = line.strip()
        if len(line) > 1 and line.startswith("|") and line.endswith("|"):
            cells = [cell.strip() for cell in line[1:-1].split("|")]
            rows[cells[0]] = cells[1:]
    return rows


def case_sections(stdout: str) -> dict[str, str]:
    """Return the text under each ### heading, keyed by the text before its first colon."""
    lines = stdout.splitlines()
    sections = {}
    for k, line in enumerate(lines):
        if line.startswith("### "):
            end = next((j for j in range(k + 1, len(lines)) if lines[j].startswith("#")), len(lines))
            sections[line[4:].split(":", 1)[0].strip()] = "\n".join(lines[k + 1:end])
    return sections


# The cases.

def new_case(folder: Path) -> None:
    blockers = [case_finding(2, "blocker"), case_finding(4, "blocker", branch="feat-a")]
    findings = [case_finding(1, "nit"), blockers[0], case_finding(3, "should-fix"), blockers[1]]
    run = case_journal(folder / "run", case_review_journal(findings))
    path = folder / "findings.json"
    result = case_tool(folder, "new", str(run), str(path))
    assert result.returncode == 0 and path.is_file(), \
        f"new of a run folder with a findings call does not exit 0 and write the file: {case_show(result)}"
    text = path.read_text()
    data = json.loads(text)
    assert text == json.dumps(data, indent=2) + "\n", "the findings file does not have an indent of 2 and a final newline"
    expected = [{**source, "id": f"F{k}", "status": "open"}
                for k, source in enumerate([blockers[0], blockers[1], findings[2], findings[0]], 1)]
    found = data.get("findings")
    assert found == expected, \
        "the findings of the file are not those of the last result of the findings call, sorted blocker, blocker, " \
        f"should-fix, nit with the two blockers in their order, with the IDs F1 to F4 and the status open: {found}"
    rejected = [(item.get("title"), item.get("why")) for item in data.get("rejected", [])]
    assert rejected == [("Title of the rejected finding", "The caller checks it.")], \
        "the rejected findings of the file are not the one rejected finding of the last result of each verifying " \
        f"label, without the rejected items of a Reviewer or of an earlier attempt: {rejected}"
    assert case_said(result, "4 findings, 1 rejected"), f"new does not print '4 findings, 1 rejected': {case_show(result)}"

    # A second new must not put a status back to open.
    data["findings"][0]["status"] = "patched"
    path.write_text(json.dumps(data, indent=2) + "\n")
    before = path.read_bytes()
    case_refused(case_tool(folder, "new", str(run), str(path)), "a second new to a file that exists",
                 r"findings\.json exists, and new never writes over a findings file")
    assert path.read_bytes() == before, "a second new to a file that exists changed the file"

    empty = folder / "no-journal"
    empty.mkdir()
    no_label = case_journal(folder / "no-label", case_review_journal(findings, with_findings_call=False))
    no_result = case_journal(folder / "no-result", case_review_journal(findings, findings_result=False))
    major = case_journal(folder / "major", case_review_journal(
        [findings[0], findings[1], {**case_finding(3, "should-fix"), "severity": "major"}]))
    no_label_result = rf"has no result of the label '{re.escape(CASE_FINDINGS_LABEL)}'"
    attempts = [(empty, "a run folder with no journal.jsonl", r"no journal\.jsonl in .*/no-journal"),
                (no_label, f"a journal with no label '{CASE_FINDINGS_LABEL}'", no_label_result),
                (no_result, f"a journal with no result of the label '{CASE_FINDINGS_LABEL}'", no_label_result),
                (major, "a journal with a finding of the severity major",
                 r"finding 3 of the result of .* has the unknown severity major")]
    for key in ("title", "severity", "kind", "file", "fix"):
        attempts.append((case_journal(folder / f"no-{key}", case_review_journal(
            [findings[0], case_finding(2, "blocker", drop=(key,))])), f"a journal with a finding without {key}",
            rf"finding 2 of the result of .* has no {key}$"))
    for run, what, pattern in attempts:
        out = folder / f"{run.name}.json"
        case_refused(case_tool(folder, "new", str(run), str(out)), f"new of {what}", pattern)
        assert not out.exists(), f"new of {what} wrote the findings file"


def report_case(folder: Path) -> None:
    findings = [case_stored(1, "blocker", "patched", branch="feat-a"), case_stored(2, "blocker", "open"),
                case_stored(3, "should-fix", "partly-patched"), case_stored(4, "nit", "open"),
                case_stored(5, "nit", "open"), case_stored(6, "nit", "open", drop=("line", "check_note"))]
    rejected = [{"title": "Title of the rejected finding", "why": "The caller checks it."}]
    path = case_file(folder / "findings.json", findings, rejected)
    result = case_tool(folder, "report", str(path))
    assert result.returncode == 0, f"report of a valid file does not exit 0: {case_show(result)}"
    lines = [line.strip() for line in result.stdout.splitlines()]
    assert "# Review findings" in lines, f"the report has no heading '# Review findings': {result.stdout!r}"

    rows = case_table(result.stdout)
    assert rows.get("Severity") == CASE_COLUMNS, \
        f"the table does not have the columns Severity, {', '.join(CASE_COLUMNS)}: {rows.get('Severity')}"
    expected = {"blocker": ["1", "0", "1", "2"], "should-fix": ["0", "1", "0", "1"], "nit": ["3", "0", "0", "3"],
                "Total": ["4", "1", "1", "6"]}
    for name, cells in expected.items():
        assert rows.get(name) == cells, f"the row {name} is not | {name} | {' | '.join(cells)} |: {rows.get(name)}"

    headings = [line for line in lines if line.startswith("### ")]
    sections = case_sections(result.stdout)
    titles = [f"### {finding['id']}: {finding['severity']}: {finding['title']}" for finding in findings]
    assert headings == titles, f"the ### headings are not {titles}, one for each ID in the order of the IDs: {headings}"
    for finding in findings:
        text = sections[finding["id"]]
        place = f"{finding['file']}:{finding['line']}" if "line" in finding else finding["file"]
        shown = [place, finding["kind"], finding["fix"], finding["check"], *finding["reviewers"],
                 *(value for value in finding["evidence"].values() if value)]
        shown += [finding["check_note"]] if "check_note" in finding else []
        shown += [finding["branch"]] if "branch" in finding else []
        missing = [value for value in shown if value not in text]
        assert not missing and finding["status"].replace("-", " ") in text.lower().replace("-", " "), \
            f"the section of {finding['id']} does not show its status {finding['status']} and {missing}: {text!r}"
        if "branch" not in finding:
            assert "branch" not in text.lower() and "None" not in text and "null" not in text, \
                f"the section of {finding['id']}, a finding with no branch, names a branch or an empty value: {text!r}"

    assert "## Rejected" in lines and lines.index("## Rejected") > max(lines.index(line) for line in headings), \
        f"the report does not end with the section '## Rejected': {result.stdout!r}"
    tail = "\n".join(lines[lines.index("## Rejected"):])
    assert all(text in tail for text in rejected[0].values()), \
        f"the section '## Rejected' does not hold the title and the reason of the rejected finding: {tail!r}"

    changed = case_tool(folder, "set", str(path), "F4", "patched")
    assert changed.returncode == 0, f"set of F4 to patched does not exit 0: {case_show(changed)}"
    result = case_tool(folder, "report", str(path))
    rows = case_table(result.stdout)
    assert result.returncode == 0 and rows.get("Total") == ["3", "1", "2", "6"] \
        and rows.get("nit") == ["2", "0", "1", "3"], \
        f"after set of one nit to patched, the rows nit and Total are not | nit | 2 | 0 | 1 | 3 | and " \
        f"| Total | 3 | 1 | 2 | 6 |: {rows}"

    none = case_tool(folder, "report", str(case_file(folder / "no-rejected.json", findings[:2])))
    lines = [line.strip() for line in none.stdout.splitlines()]
    assert none.returncode == 0 and "## Rejected" in lines and "None." in lines[lines.index("## Rejected") + 1:], \
        f"the report of a file with no rejected finding does not have 'None.' under '## Rejected': {case_show(none)}"


def set_case(folder: Path) -> None:
    findings = [case_stored(1, "blocker", "open"), case_stored(2, "should-fix", "open"), case_stored(3, "nit", "open")]
    rejected = [{"title": "Title of the rejected finding", "why": "The caller checks it."}]
    path = case_file(folder / "findings.json", findings, rejected)
    expected = json.loads(path.read_text())
    for id_, old, new in (("F2", "open", "patched"), ("F3", "open", "partly-patched"),
                          ("F3", "partly-patched", "patched")):
        result = case_tool(folder, "set", str(path), id_, new)
        line = f"{id_}: {old} -> {new}"
        assert result.returncode == 0 and case_said(result, line), \
            f"set of {id_} to {new} does not exit 0 and print '{line}': {case_show(result)}"
        expected["findings"][int(id_[1:]) - 1]["status"] = new
        text = path.read_text()
        assert json.loads(text) == expected, \
            f"after set of {id_} to {new}, the file differs from the old file in more than that status: {text}"
        assert text == json.dumps(json.loads(text), indent=2) + "\n", \
            "set wrote the file without an indent of 2 and a final newline"

    before = path.read_bytes()
    result = case_tool(folder, "set", str(path), "F9", "patched")
    case_refused(result, "set of the unknown ID F9", r"has no finding F9")
    # A temporary path can hold a text such as F1, so the check leaves the folder out.
    message = result.stderr.replace(str(folder), "<folder>")
    assert all(re.search(rf"(?<![A-Za-z0-9]){id_}(?![0-9])", message) for id_ in ("F1", "F2", "F3")), \
        f"the refusal of the unknown ID F9 does not name the IDs F1, F2, and F3 of the file: {case_show(result)}"
    case_refused(case_tool(folder, "set", str(path), "F1", "done"), "set to the unknown status done",
                 r"unknown status done")
    assert path.read_bytes() == before, "a refused set changed the file"


def invalid_case(folder: Path) -> None:
    valid = [case_stored(1, "blocker", "open"), case_stored(2, "nit", "open")]
    result = case_tool(folder, "report", str(case_file(folder / "valid.json", valid)))
    assert result.returncode == 0 and case_table(result.stdout), \
        f"report of a valid file does not exit 0 with a table: {case_show(result)}"
    # Each file has one fault, and the set names a finding that has none of it, when the file has one.
    bad = [("the ID F1 two times", [valid[0], {**valid[1], "id": "F1"}], "F1", r"has the ID F1 more than once"),
           ("the status done", [{**valid[0], "status": "done"}, valid[1]], "F2",
            r"F1 of .* has the unknown status done"),
           ("the severity major", [valid[0], {**valid[1], "severity": "major"}], "F1",
            r"finding 2 of .* has the unknown severity major"),
           ("findings that are not a list", {"F1": valid[0], "F2": valid[1]}, "F1",
            r"the findings of .* are not a list of objects")]
    for n, (what, findings, target, pattern) in enumerate(bad, 1):
        path = folder / f"bad-{n}.json"
        path.write_text(json.dumps({"findings": findings, "rejected": []}, indent=2) + "\n")
        result = case_tool(folder, "report", str(path))
        case_refused(result, f"report of a file with {what}", pattern)
        assert not any(line.lstrip().startswith("|") for line in result.stdout.splitlines()), \
            f"report of a file with {what} printed a table: {case_show(result)}"
        before = path.read_bytes()
        case_refused(case_tool(folder, "set", str(path), target, "patched"), f"set in a file with {what}", pattern)
        assert path.read_bytes() == before, f"a refused set in a file with {what} changed the file"


def selftest() -> None:
    failed: list[str] = []
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp).resolve()
        for case in (new_case, report_case, set_case, invalid_case):
            folder = root / case.__name__
            folder.mkdir()
            try:
                case(folder)
            except (Exception, SystemExit) as error:  # noqa: BLE001  # report each failing case, then fail once
                failed.append(case.__name__)
                detail = str(error) if isinstance(error, AssertionError) else f"{type(error).__name__}: {error}"
                print(f"qc_findings: FAIL {case.__name__}: {detail}", file=sys.stderr)
    if failed:
        sys.exit(f"qc_findings: selftest failed: {', '.join(failed)}")
    print("qc_findings: selftest passed")


if __name__ == "__main__":
    selftest()
