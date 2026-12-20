#!/usr/bin/env python3
"""Print a structure report of a change, for the Surveyor of a QC shift.

The report gives each changed file with its lines at the base and at HEAD,
the new files, each new function with the existing functions that have its
name or its first and last word, and each import or include line that the
change adds.

Usage: qc_survey.py --base REF [--repo DIR] | qc_survey.py --selftest
"""

from __future__ import annotations

import argparse
import csv
import io
import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from qc_metrics import SOURCE_SUFFIXES, QcMetrics, QcMetricsParams  # noqa: E402

IMPORT_LINE = re.compile(r"^\s*(?:import\s|from\s+\S+\s+import\s|#\s*include\s)")
# One word of a camelCase or snake_case name: an acronym, a word with its capital, or a number.
WORD = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+")
# Files per lizard call, so that the command line of a large repository stays under the system limit.
LIZARD_FILES = 500


def twins(name: str, existing: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """Return each (file, function) of existing whose function has the name, or its first and last word."""
    own = words(name)
    found = []
    for file, function in existing:
        other = words(function)
        if function == name or (own and other and (own[0], own[-1]) == (other[0], other[-1])):
            found.append((file, function))
    return found


def words(name: str) -> list[str]:
    """Return the lower-case words of a name. A qualified name, such as Class::method, gives its last part."""
    return [word.lower() for word in WORD.findall(re.split(r"::|\.", name)[-1])]


def added_imports(before: str, after: str) -> list[str]:
    """Return each import or include line of after that before does not hold, in the order of after."""
    old = {line.strip() for line in before.splitlines()}
    return [line.strip() for line in after.splitlines() if IMPORT_LINE.match(line) and line.strip() not in old]


@dataclass
class QcSurveyParams:
    """Inputs of QcSurvey.

    Attributes:
        base: Commit to compare the working tree with.
        repo: Root of the git repository.
    """

    base: str = "HEAD"
    repo: Path = field(default_factory=Path.cwd)


class QcSurvey:
    def __init__(self, params: QcSurveyParams | None = None) -> None:
        self.params = params if params is not None else QcSurveyParams()

    def run(self) -> str:
        """Return the structure report as Markdown."""
        metrics = QcMetrics(QcMetricsParams(base=self.params.base, repo=self.params.repo))
        report = metrics.run()
        # lizard calls a function with no name "(anonymous)", which has no namesake to find.
        added = [(entry["file"], entry["function"]) for entry in report["functions"]
                 if entry["status"] == "added" and entry["function"] != "(anonymous)"]
        existing = sorted(set(self.tree_functions(metrics)) - set(added))
        sizes = [(entry["file"], entry["before"]["lines"], entry["after"]["lines"]) for entry in report["files"]]
        new_files = [f"- {path}" for path, before, after in sizes if not before and after]
        functions = [f"- `{name}` in {path}: "
                     + (", ".join(f"`{function}` in {file}" for file, function in twins(name, existing)) or "none")
                     for path, name in added]
        imports = [f"- {path}: `{line}`" for path in sorted(metrics.before)
                   for line in added_imports(metrics.before[path], metrics.after[path])]
        lines = [f"# Survey of {self.params.base}..HEAD", "", "## Changed files", "",
                 "| File | Lines at the base | Lines at HEAD |", "|---|---|---|",
                 *(f"| {path} | {before} | {after} |" for path, before, after in sizes), "",
                 "## New files", "", *(new_files or ["None."]), "",
                 "## New functions, with their namesakes and twins", "", *(functions or ["None."]), "",
                 "## New import and include lines", "", *(imports or ["None."])]
        return "\n".join(lines) + "\n"

    def tree_functions(self, metrics: QcMetrics) -> list[tuple[str, str]]:
        """Return (file, function) for each function in the tracked source files of the working tree."""
        files = [path for path in metrics.git("ls-files").splitlines()
                 if Path(path).suffix.lower() in SOURCE_SUFFIXES and (self.params.repo / path).is_file()]
        found = []
        for start in range(0, len(files), LIZARD_FILES):
            result = subprocess.run(metrics.lizard_command() + ["--csv", *files[start:start + LIZARD_FILES]],
                                    cwd=self.params.repo, capture_output=True, text=True, check=True)
            found += [(Path(row[6]).as_posix(), row[7])
                      for row in csv.reader(io.StringIO(result.stdout)) if len(row) >= 8]
        return found


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0],
                                     argument_default=argparse.SUPPRESS)
    parser.add_argument("--base", help="Commit to compare the working tree with. Default: HEAD.")
    parser.add_argument("--repo", type=Path, help="Root of the git repository. Default: the current folder.")
    parser.add_argument("--selftest", action="store_true", help="Run the self-test, and survey nothing.")
    args = vars(parser.parse_args())
    if args.pop("selftest", False):
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import qc_survey_test
        qc_survey_test.selftest()
        return
    try:
        print(QcSurvey(QcSurveyParams(**args)).run(), end="")
    except subprocess.CalledProcessError as error:
        sys.exit(f"qc_survey: {' '.join(error.cmd)} failed: {error.stderr.strip()}")


if __name__ == "__main__":
    main()
