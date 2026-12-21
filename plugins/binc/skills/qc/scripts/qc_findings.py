#!/usr/bin/env python3
"""Keep the findings file of a review shift: write it from the run folder, print its report, and set a status.

Usage: qc_findings.py new RUN_FOLDER FILE | report FILE | set FILE ID STATUS | --selftest
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from pathlib import Path

PLUGIN_DIR = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(PLUGIN_DIR / "scripts"))
from binc_state import write_whole  # noqa: E402

# The order of the severities is the order of the IDs. FINDING_SEVERITIES in workflow.js holds the same list.
# FINDINGS_LABEL and VERIFYING_LABEL copy the labels of workflow.js: "Chief Inspector: findings" and
# the text "Chief Inspector: " in the labels of the verifying calls. A rename there must change them here.
SEVERITIES = ("blocker", "should-fix", "nit")
# Each status, in the order of the columns of the report, with its column name.
STATUSES = {"open": "Open", "partly-patched": "Partly patched", "patched": "Patched"}
REQUIRED = ("title", "severity", "kind", "file", "fix")
FINDINGS_LABEL = "Chief Inspector: findings"
VERIFYING_LABEL = "Chief Inspector: "


@dataclass
class QcFindingsParams:
    """Inputs of QcFindings.

    Attributes:
        command: new, report, or set.
        file: The findings file.
        run_folder: The workflow run folder of the review shift, with journal.jsonl. Only new reads it.
        finding_id: The ID of the finding whose status set changes.
        status: The new status of set.
    """

    command: str
    file: Path
    run_folder: Path | None = None
    finding_id: str | None = None
    status: str | None = None


class QcFindingsError(Exception):
    """A refusal of QcFindings. Its text is the reason, without the qc_findings: prefix."""


class QcFindings:
    def __init__(self, params: QcFindingsParams) -> None:
        self.params = params

    def run(self) -> None:
        """Run the command of the params. A refusal raises QcFindingsError, and changes no file."""
        {"new": self.new, "report": self.report, "set": self.set_status}[self.params.command]()

    def checked(self, findings: object, keys: tuple[str, ...], source: str) -> list[dict]:
        """Return findings when it is a list of objects, each with keys and a known severity."""
        if not isinstance(findings, list) or not all(isinstance(finding, dict) for finding in findings):
            raise QcFindingsError(f"the findings of {source} are not a list of objects")
        for n, finding in enumerate(findings, 1):
            missing = [key for key in keys if key not in finding]
            if missing:
                raise QcFindingsError(f"finding {n} of {source} has no {missing[0]}")
            if finding["severity"] not in SEVERITIES:
                raise QcFindingsError(f"finding {n} of {source} has the unknown severity {finding['severity']}: "
                                      f"use {', '.join(SEVERITIES)}")
        return findings

    def write(self, data: dict) -> None:
        try:
            write_whole(self.params.file, json.dumps(data, indent=2) + "\n")
        except OSError as error:
            raise QcFindingsError(f"cannot write {self.params.file}: {error.strerror}") from error

    def new(self) -> None:
        """Write the findings file from the journal of the run folder, and print the counts.

        The findings are the last result of the findings call, sorted by severity, with the IDs F1, F2, and so on,
        and the status open. The rejected findings are those of each verifying call, in the order of the journal.
        """
        path, journal = self.params.file, self.params.run_folder / "journal.jsonl"
        if path.exists():
            raise QcFindingsError(f"{path} exists, and new never writes over a findings file")
        if not journal.is_file():
            raise QcFindingsError(f"no journal.jsonl in {self.params.run_folder}")
        # A retry gives one label two agentId values, and the last result of a label wins.
        labels: dict[str, str] = {}
        results: dict[str, object] = {}
        try:
            journal_lines = journal.read_text().splitlines()
        except (OSError, ValueError) as error:
            raise QcFindingsError(f"cannot read {journal}: {error}") from error
        for n, line in enumerate(journal_lines, 1):
            try:
                record = json.loads(line)
            except ValueError as error:
                raise QcFindingsError(f"line {n} of {journal} is not JSON: {error}") from error
            if record.get("type") == "started":
                labels[record["agentId"]] = record["label"]
            elif record.get("type") == "result" and record.get("agentId") in labels:
                results[labels[record["agentId"]]] = record.get("result")
        result = results.get(FINDINGS_LABEL)
        if not isinstance(result, dict):
            raise QcFindingsError(f"{journal} has no result of the label '{FINDINGS_LABEL}'")
        findings = self.checked(result.get("findings"), REQUIRED, f"the result of '{FINDINGS_LABEL}'")
        rejected = [item for label, verified in results.items()
                    if label != FINDINGS_LABEL and VERIFYING_LABEL in label and isinstance(verified, dict)
                    for item in verified.get("rejected", [])]
        ordered = sorted(findings, key=lambda finding: SEVERITIES.index(finding["severity"]))
        self.write({"findings": [{**finding, "id": f"F{n}", "status": "open"} for n, finding in enumerate(ordered, 1)],
                    "rejected": rejected})
        print(f"qc_findings: {len(findings)} findings, {len(rejected)} rejected")

    def load(self) -> dict:
        """Return the findings file. Raise QcFindingsError when its findings are not a list of complete findings
        with different IDs, and a known severity and status each."""
        path = self.params.file
        try:
            data = json.loads(path.read_text())
        except (OSError, ValueError) as error:
            raise QcFindingsError(f"cannot read {path}: {error}") from error
        findings = self.checked(data.get("findings") if isinstance(data, dict) else None,
                                ("id", "status", *REQUIRED), str(path))
        ids = [finding["id"] for finding in findings]
        twice = [id_ for id_ in ids if ids.count(id_) > 1]
        if twice:
            raise QcFindingsError(f"{path} has the ID {twice[0]} more than once")
        for finding in findings:
            if finding["status"] not in STATUSES:
                raise QcFindingsError(f"{finding['id']} of {path} has the unknown status {finding['status']}: "
                                      f"use {', '.join(STATUSES)}")
        return data

    def report(self) -> None:
        """Print the report of the findings file: a table of the counts, each finding, and the rejected findings."""
        data = self.load()
        findings = data["findings"]
        lines = ["# Review findings", "", f"| Severity | {' | '.join(STATUSES.values())} | Total |",
                 f"|---|{'---|' * len(STATUSES)}---|"]
        for severity in (*SEVERITIES, "Total"):
            row = [finding for finding in findings if severity in (finding["severity"], "Total")]
            counts = [sum(finding["status"] == status for finding in row) for status in STATUSES]
            lines.append(f"| {severity} | {' | '.join(map(str, counts))} | {len(row)} |")
        for finding in findings:
            evidence = finding.get("evidence") or {}
            place = f"{finding['file']}:{finding['line']}" if "line" in finding else finding["file"]
            check = ". ".join(text for text in (finding.get("check"), finding.get("check_note")) if text)
            before = [("Status", finding["status"]), ("Kind", finding["kind"]), ("Branch", finding.get("branch")),
                      ("Place", place), ("Command", evidence.get("command")), ("Source", evidence.get("source"))]
            after = [("Check", check), ("Fix", finding["fix"]), ("Reviewers", ", ".join(finding.get("reviewers", [])))]
            lines += ["", f"### {finding['id']}: {finding['severity']}: {finding['title']}", ""]
            lines += [f"- {name}: {value}" for name, value in before if value]
            if evidence.get("output"):
                lines += ["- Output:", "", "  ```text", *(f"  {line}" for line in evidence["output"].splitlines()),
                          "  ```", ""]
            lines += [f"- {name}: {value}" for name, value in after if value]
        lines += ["", "## Rejected", ""]
        lines += [f"- {item['title']}: {item['why']}" for item in data["rejected"]] or ["None."]
        print("\n".join(lines))

    def set_status(self) -> None:
        """Change the status of one finding, write the file, and print the old and the new status."""
        data = self.load()
        path, finding_id, status = self.params.file, self.params.finding_id, self.params.status
        by_id = {finding["id"]: finding for finding in data["findings"]}
        if finding_id not in by_id:
            raise QcFindingsError(f"{path} has no finding {finding_id}. Its IDs: {', '.join(by_id) or 'none'}")
        if status not in STATUSES:
            raise QcFindingsError(f"unknown status {status}: use {', '.join(STATUSES)}")
        old = by_id[finding_id]["status"]
        by_id[finding_id]["status"] = status
        self.write(data)
        print(f"qc_findings: {finding_id}: {old} -> {status}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0], argument_default=argparse.SUPPRESS)
    parser.add_argument("--selftest", action="store_true", help="Run the self-test, and change no file.")
    commands = parser.add_subparsers(dest="command", metavar="{new,report,set}")
    new = commands.add_parser("new", help="Write the findings file from the run folder of a review shift.")
    new.add_argument("run_folder", type=Path, help="The workflow run folder of the shift, with journal.jsonl.")
    new.add_argument("file", type=Path, help="The findings file. It must not exist.")
    report = commands.add_parser("report", help="Print the report of the findings file, with each count.")
    report.add_argument("file", type=Path, help="The findings file.")
    status = commands.add_parser("set", help="Change the status of one finding.")
    status.add_argument("file", type=Path, help="The findings file.")
    status.add_argument("finding_id", metavar="id", help="The ID of the finding, such as F1.")
    status.add_argument("status", help=f"The new status: {', '.join(STATUSES)}.")
    args = vars(parser.parse_args())
    if args.pop("selftest", False):
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import qc_findings_test
        qc_findings_test.selftest()
        return
    if args.get("command") is None:
        parser.error("give new, report, or set, or --selftest")
    try:
        QcFindings(QcFindingsParams(**args)).run()
    except QcFindingsError as error:
        sys.exit(f"qc_findings: {error}")


if __name__ == "__main__":
    main()
