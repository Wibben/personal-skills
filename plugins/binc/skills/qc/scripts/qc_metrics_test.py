#!/usr/bin/env python3
"""Self-test of qc_metrics.py, which `binc qc metrics --selftest` runs."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from qc_metrics import QcMetricsParams, QcMetrics  # noqa: E402


# A stand-in for lizard: it prints a version, and no function rows.
STUB_LIZARD = [sys.executable, "-c", "print('stub')"]


def scratch_repo(root: Path, base: dict[str, str], tree: dict[str, str | None]) -> Path:
    """Commit the base files in a new repository, then write the tree files. None deletes a file."""
    root.mkdir(parents=True)
    for path, text in base.items():
        (root / path).write_text(text)
    for args in (["init", "-q"], ["add", "-A"],
                 ["-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false",
                  "commit", "-q", "--no-verify", "-m", "base"]):
        subprocess.run(["git", "-C", str(root), *args], capture_output=True, check=True)
    for path, text in tree.items():
        if text is None:
            (root / path).unlink()
        else:
            (root / path).write_text(text)
    return root


def measured(root: Path, edits: Path | None = None) -> dict:
    metrics = QcMetrics(QcMetricsParams(base="HEAD", edits=None if edits is None else str(edits), repo=root))
    metrics.lizard_command = lambda: STUB_LIZARD
    return metrics.run()


def file_entry(report: dict, path: str) -> dict:
    assert "files" in report, f"the report has no files list: {sorted(report)}"
    entries = [entry for entry in report["files"] if entry.get("file") == path]
    assert len(entries) == 1, f"the files list has {len(entries)} entries for {path}: {report['files']}"
    return entries[0]


def sides(entry: dict, metric: str) -> tuple:
    """Return the before and after value of a metric of a files entry."""
    return entry["before"][metric], entry["after"][metric]


def total(report: dict, metric: str) -> tuple:
    return report["totals"]["before"].get(metric), report["totals"]["after"].get(metric)


def diff_lines_edits_test(temp: Path) -> None:
    old = [f"value_{number} = {number}" for number in range(1, 11)]
    new = old[:2] + ["value_3 = 30", "value_4 = 40"] + old[4:] + [f"value_{n} = {n}" for n in (11, 12, 13)]
    old_text, new_text = "\n".join(old) + "\n", "\n".join(new) + "\n"
    root = scratch_repo(temp / "edits", {"a.py": old_text}, {})
    edits = temp / "edits.json"
    edits.write_text(json.dumps([{"file": "a.py", "old_text": old_text, "new_text": new_text}]))
    report = measured(root, edits)
    assert report["edits"] == [{"file": "a.py", "applied": True}], report["edits"]
    assert report.get("diff_lines") == 7, \
        f"10 lines with 2 replaced and 3 added by --edits do not give a diff_lines of 7: {report.get('diff_lines')}"
    assert "diff_lines" not in report["totals"]["after"], "diff_lines is in totals"
    assert sides(file_entry(report, "a.py"), "lines") == (10, 13), \
        f"the files entry does not count the text with the edits applied: {file_entry(report, 'a.py')}"


def prose_test(temp: Path) -> None:
    old = ["def f():", "    # one", "    # two", "    return 1"]
    new = old[:3] + ["    # three", "    # four", "    # five", "    # six"] + old[3:]
    root = scratch_repo(temp / "prose", {"a.py": "\n".join(old) + "\n"}, {"a.py": "\n".join(new) + "\n"})
    report = measured(root)
    entry = file_entry(report, "a.py")
    assert sides(entry, "lines") == (4, 8) and sides(entry, "prose") == (2, 6), \
        f"the files entry of a.py does not have lines 4 and 8 and prose 2 and 6: {entry}"
    counts = {metric: total(report, metric) for metric in ("lines", "prose", "prose_over_limit")}
    assert counts == {"lines": (4, 8), "prose": (2, 6), "prose_over_limit": (0, 1)}, \
        f"the totals do not have lines 4 and 8, prose 2 and 6, and prose_over_limit 0 and 1: {counts}"
    assert report.get("diff_lines") == 4, f"4 added lines do not give a diff_lines of 4: {report.get('diff_lines')}"


def non_source_test(temp: Path) -> None:
    base = {"README.md": "Title\n\nOne.\n", "config.yml": "key: 1\n", "Makefile": "all:\n\techo hi\n",
            "same.md": "Same.\n"}
    tree = {"README.md": "Title\n\nOne.\nTwo.\n",
            "config.yml": "key:\n" + "  # note\n" * 6 + "  value: 1\n" + "  # more\n" * 6 + "  other: 2\n",
            "Makefile": "# note\n" * 11 + "all:\n\techo hi\n"}
    report = measured(scratch_repo(temp / "other", base, tree))
    names = sorted(entry.get("file") for entry in report.get("files", []))
    assert names == ["Makefile", "README.md", "config.yml"], \
        f"the files list does not hold each changed file that lizard does not read, and only those: {names}"
    found = {path: (sides(file_entry(report, path), "lines"), sides(file_entry(report, path), "prose"))
             for path in names}
    assert found == {"README.md": ((3, 4), (2, 3)), "config.yml": ((1, 15), (0, 12)),
                     "Makefile": ((2, 13), (0, 11))}, f"the lines and prose of the files are wrong: {found}"
    assert total(report, "prose_over_limit") == (0, 3), \
        f"prose_over_limit does not count the blocks over a limit of all files: {total(report, 'prose_over_limit')}"


def diff_lines_files_test(temp: Path) -> None:
    root = scratch_repo(temp / "added", {"old.py": "a = 1\nb = 2\n", "keep.py": "k = 1\n"},
                        {"old.py": None, "new.py": "x = 1\ny = 2\nz = 3\n"})
    report = measured(root)
    assert report.get("diff_lines") == 5, \
        f"a deleted file of 2 lines and a new file of 3 lines do not give a diff_lines of 5: {report.get('diff_lines')}"


def selftest() -> None:
    failed: list[str] = []
    with tempfile.TemporaryDirectory() as temp:
        for case in (diff_lines_edits_test, prose_test, non_source_test, diff_lines_files_test):
            try:
                case(Path(temp))
            except (Exception, SystemExit) as error:  # noqa: BLE001  # report each failing case, then fail once
                failed.append(case.__name__)
                detail = str(error) if isinstance(error, AssertionError) else f"{type(error).__name__}: {error}"
                print(f"qc_metrics: FAIL {case.__name__}: {detail}", file=sys.stderr)
    if failed:
        sys.exit(f"qc_metrics: selftest failed: {', '.join(failed)}")
    print("qc_metrics: selftest passed")


if __name__ == "__main__":
    selftest()
