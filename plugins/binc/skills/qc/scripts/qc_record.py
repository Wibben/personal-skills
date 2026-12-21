#!/usr/bin/env python3
"""Record with HR the report of each worker of a QC workflow run, with its metrics, its tokens, and its commit.

Usage: qc_record.py <task output> <run folder> [--commit HASH] [--reverted N...] | --selftest
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path

PLUGIN_DIR = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(PLUGIN_DIR / "scripts"))
sys.path.insert(0, str(PLUGIN_DIR / "skills" / "hr" / "scripts"))
import hr  # noqa: E402
from binc_state import state_dir  # noqa: E402


@dataclass
class QcRecordParams:
    """Inputs of QcRecord.

    Attributes:
        output: Output file of the QC Workflow task: a JSON object whose result value is the result of the workflow.
        run: Folder of the workflow run: subagents/workflows/<run ID>/ in the transcript folder of the session.
        commit: Commit that each report names. A run whose Green failed names no commit.
        reverted: Count of the reverted edits of each Chief Inspector entry, in the order of worker_reports. Each
            count that is not given is 0.
    """

    output: Path
    run: Path
    commit: str | None = None
    reverted: list[int] = field(default_factory=list)


class QcRecordError(Exception):
    """A refusal of QcRecord. Its text is the reason, without the qc_record: prefix."""


class QcRecord:
    def __init__(self, params: QcRecordParams | None = None) -> None:
        self.params = params if params is not None else QcRecordParams()

    def run(self) -> int:
        """Record the report of each entry of worker_reports with HR, then print the counts.

        A report that HR refuses records nothing, and the next entries still record. More reverted counts than
        Chief Inspector entries raise QcRecordError before the first report.

        Returns:
            The count of the refused reports.
        """
        try:
            result = json.loads(self.params.output.read_text())["result"]
            entries = result["worker_reports"]
        except (OSError, ValueError, KeyError, TypeError) as error:
            raise QcRecordError(f"cannot read the worker_reports of the result in {self.params.output}: "
                                f"{type(error).__name__}: {error}") from error
        chiefs = sum(entry["role"] == "chief-inspector" for entry in entries)
        if len(self.params.reverted) > chiefs:
            raise QcRecordError(f"{len(self.params.reverted)} --reverted counts for {chiefs} Chief Inspector "
                                "entries. Nothing is recorded")
        # A review shift has neither key, and its Chief Inspector gets no metrics.
        stage = "shifts" in result or "applied" in result
        green_failed = result.get("green", {}).get("passed") is False
        staff = hr.Hr(hr.HrParams(state=state_dir(".")))
        tokens = staff.tokens(self.params.run)
        reverted = iter(self.params.reverted)
        refused = 0
        for entry in entries:
            own = entry.get("report") or {}
            report = {key: (own.get(key) or "")[:hr.REPORT_CHARS] for key in ("did", "learned", "blockers")}
            report["facts"] = own.get("facts") or []
            report["metrics"] = entry.get("metrics") or {}
            if entry["role"] == "chief-inspector":
                count = next(reverted, 0)
                report["metrics"] = {}
                if stage:
                    report["metrics"]["qc_revert"] = [count, entry.get("applied", 0)]
                    if not green_failed:
                        report["metrics"]["escaped"] = [0, 1]
            if self.params.commit and not green_failed:
                report["commit"] = self.params.commit
            labels = self.labels(entry, tokens)
            if labels:
                report["tokens"] = hr.sum_usage([tokens[label] for label in labels])
            try:
                staff.report(entry["worker"], json.dumps(report))
            except SystemExit:
                refused += 1
                print(f"qc_record: the report of {entry['worker']} was refused", file=sys.stderr)
        print(f"qc_record: recorded {len(entries) - refused} of {len(entries)} reports")
        not_run = result.get("workers_not_run") or []
        print("\n  ".join([f"qc_record: not run: {len(not_run)}", *not_run]))
        return refused

    def labels(self, entry: dict, tokens: dict) -> list[str]:
        """Return the agent labels of tokens that belong to entry.

        The Chief Inspector of part 1 also takes the labels with no part prefix, such as the one Green call of a run.
        """
        part = entry.get("part")
        if entry["role"] != "chief-inspector":
            label = entry["label"] if part is None else f"Part {part}: {entry['label']}"
            return [label] if label in tokens else []
        if part is None:
            return [label for label in tokens if "Chief Inspector" in label]
        return [label for label in tokens if label.startswith(f"Part {part}: Chief Inspector")
                or (part == 1 and label.startswith("Chief Inspector"))]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0], argument_default=argparse.SUPPRESS)
    parser.add_argument("--selftest", action="store_true", help="Run the self-test, and record nothing.")
    # Python 3.9 gives an optional positional with the default SUPPRESS the value "==SUPPRESS==", so it is None.
    parser.add_argument("output", type=Path, nargs="?", default=None,
                        help="Output file of the QC Workflow task: a JSON object with the key result.")
    parser.add_argument("run", type=Path, nargs="?", default=None,
                        help="Folder of the workflow run: subagents/workflows/<run ID>/ in the transcript folder.")
    parser.add_argument("--commit", help="Commit that each report names, unless the Green of the run failed.")
    parser.add_argument("--reverted", type=int, nargs="+", metavar="N",
                        help="Count of the reverted edits of each Chief Inspector entry, in order. Default: 0.")
    args = vars(parser.parse_args())
    if args.pop("selftest", False):
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import qc_record_test
        qc_record_test.selftest()
        return
    if args["output"] is None or args["run"] is None:
        parser.error("give <task output> <run folder>, or --selftest")
    try:
        refused = QcRecord(QcRecordParams(**args)).run()
    except QcRecordError as error:
        sys.exit(f"qc_record: {error}")
    sys.exit(1 if refused else 0)


if __name__ == "__main__":
    main()
