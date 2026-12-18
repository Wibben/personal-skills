#!/usr/bin/env python3
"""Measure the complexity of each function that a change touches, before and after.

Compares a base commit with the working tree. With --edits, it applies proposed
edits to an in-memory copy first, so a change can be measured before anyone
applies it. Prints JSON. It never writes to the working tree.

Usage: qc_metrics.py [--base REF] [--edits FILE|-] [--repo DIR]
"""

from __future__ import annotations

import argparse
import csv
import difflib
import io
import json
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

# The same lizard version on every machine keeps numbers comparable between runs.
LIZARD_VERSION = "1.26.1"
# McCabe's limit for cyclomatic complexity, and SonarSource's defaults for
# cognitive complexity and parameter count.
LIMITS = {"ccn": 10, "cognitive": 15, "params": 7}
METRICS = ("nloc", "ccn", "cognitive", "nesting", "params")
SOURCE_SUFFIXES = {
    ".c", ".h", ".cc", ".cpp", ".cxx", ".hh", ".hpp", ".hxx", ".m", ".py", ".js",
    ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".vue", ".go", ".rs", ".java", ".kt",
    ".swift", ".rb", ".php", ".lua", ".cs", ".scala", ".dart", ".zig",
}


@dataclass
class QcMetricsParams:
    """Inputs of QcMetrics.

    Attributes:
        base: Commit to compare the working tree with.
        edits: JSON file of proposed edits, or "-" to read them from stdin.
        repo: Root of the git repository.
    """

    base: str = "HEAD"
    edits: str | None = None
    repo: Path = field(default_factory=Path.cwd)


class QcMetrics:
    def __init__(self, params: QcMetricsParams | None = None) -> None:
        self.params = params if params is not None else QcMetricsParams()
        self.before: dict[str, str] = {}
        self.after: dict[str, str] = {}
        self.edit_results: list[dict] = []

    def run(self) -> dict:
        """Measure the touched functions and return the report."""
        for path in self.changed_files():
            self.before[path] = self.base_text(path)
            self.after[path] = self.tree_text(path)
        if self.params.edits is not None:
            self.apply_edits(self.load_edits())
        lizard = self.lizard_command()
        version = subprocess.run(lizard + ["--version"], capture_output=True, text=True, check=True)
        before_functions, after_functions = self.measure(lizard)
        functions = self.compare(before_functions, after_functions)
        report = {
            "base": self.params.base,
            "tool": f"lizard {version.stdout.strip()}",
            "limits": LIMITS,
            "functions": functions,
            "totals": self.totals(functions),
            "over_limit": {side: sum(1 for entry in functions if self.over_limit(entry[side]))
                           for side in ("before", "after")},
        }
        if self.params.edits is not None:
            report["edits"] = self.edit_results
        return report

    def git(self, *args: str) -> str:
        result = subprocess.run(["git", "-C", str(self.params.repo), *args],
                                capture_output=True, text=True, check=True)
        return result.stdout

    def changed_files(self) -> list[str]:
        """Return the source files that differ from the base, including untracked ones."""
        tracked = self.git("diff", "--name-only", self.params.base, "--").splitlines()
        untracked = self.git("ls-files", "--others", "--exclude-standard").splitlines()
        return sorted(path for path in set(tracked + untracked)
                      if Path(path).suffix.lower() in SOURCE_SUFFIXES)

    def base_text(self, path: str) -> str:
        result = subprocess.run(["git", "-C", str(self.params.repo), "show", f"{self.params.base}:{path}"],
                                capture_output=True, text=True, errors="replace")
        return result.stdout if result.returncode == 0 else ""

    def tree_text(self, path: str) -> str:
        file = self.params.repo / path
        return file.read_text(errors="replace") if file.is_file() else ""

    def load_edits(self) -> list[dict]:
        if self.params.edits == "-":
            data = json.load(sys.stdin)
        else:
            with open(self.params.edits) as handle:
                data = json.load(handle)
        return data["changes"] if isinstance(data, dict) else data

    def apply_edits(self, edits: list[dict]) -> None:
        """Apply each edit to the in-memory copy, in order, and record whether it applied."""
        for edit in edits:
            path, old, new = edit["file"], edit["old_text"], edit["new_text"]
            if path not in self.after:
                self.before[path] = self.base_text(path)
                self.after[path] = self.tree_text(path)
            text = self.after[path]
            count = text.count(old) if old else (0 if text else 1)
            if count != 1:
                self.edit_results.append({"file": path, "applied": False,
                                          "reason": f"old text found {count} times"})
                continue
            self.after[path] = text.replace(old, new, 1) if old else new
            self.edit_results.append({"file": path, "applied": True})

    def lizard_command(self) -> list[str]:
        if shutil.which("uvx"):
            return ["uvx", f"lizard=={LIZARD_VERSION}"]
        if shutil.which("lizard"):
            return ["lizard"]
        sys.exit("qc_metrics: lizard not found. Install uv (preferred) or lizard.")

    def measure(self, lizard: list[str]) -> tuple[dict, dict]:
        """Run lizard on both versions of each file and return the functions of each side."""
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for side, texts in (("before", self.before), ("after", self.after)):
                for path, text in texts.items():
                    if text:
                        target = root / side / path
                        target.parent.mkdir(parents=True, exist_ok=True)
                        target.write_text(text)
            if not any(root.iterdir()):
                return {}, {}
            result = subprocess.run(lizard + ["--csv", "-Ecognitive", "-ENS", "."], cwd=root,
                                    capture_output=True, text=True, check=True)
        sides: dict[str, dict] = {"before": {}, "after": {}}
        for row in csv.reader(io.StringIO(result.stdout)):
            if len(row) < 13:
                continue
            side, _, path = Path(row[6]).as_posix().removeprefix("./").partition("/")
            function = {"name": row[7], "start": int(row[9]), "end": int(row[10]),
                        "nloc": int(row[0]), "ccn": int(row[1]), "params": int(row[3]),
                        "cognitive": int(row[11]), "nesting": int(row[12])}
            sides[side].setdefault(path, []).append(function)
        return sides["before"], sides["after"]

    def compare(self, before_functions: dict, after_functions: dict) -> list[dict]:
        """Pair the functions that the change touched, by file and name."""
        entries = []
        for path in sorted(self.before):
            old_lines = self.before[path].splitlines()
            new_lines = self.after[path].splitlines()
            old_changed, new_changed = set(), set()
            matcher = difflib.SequenceMatcher(None, old_lines, new_lines, autojunk=False)
            for tag, i1, i2, j1, j2 in matcher.get_opcodes():
                if tag != "equal":
                    # A pure insert or delete has an empty range: mark the line next to it.
                    old_changed.update(range(i1 + 1, max(i2, i1 + 1) + 1))
                    new_changed.update(range(j1 + 1, max(j2, j1 + 1) + 1))
            old = before_functions.get(path, [])
            new = after_functions.get(path, [])
            touched = ({f["name"] for f in old if old_changed & set(range(f["start"], f["end"] + 1))}
                       | {f["name"] for f in new if new_changed & set(range(f["start"], f["end"] + 1))})
            for name in sorted(touched):
                old_named = [f for f in old if f["name"] == name]
                new_named = [f for f in new if f["name"] == name]
                for index in range(max(len(old_named), len(new_named))):
                    first = old_named[index] if index < len(old_named) else None
                    second = new_named[index] if index < len(new_named) else None
                    if first == second or (first and second and self.values(first) == self.values(second)
                                           and first["end"] - first["start"] == second["end"] - second["start"]
                                           and not self.touches(first, old_changed)
                                           and not self.touches(second, new_changed)):
                        continue
                    status = "changed" if first and second else ("added" if second else "removed")
                    entries.append({"file": path, "function": name, "status": status,
                                    "before": self.values(first), "after": self.values(second)})
        return entries

    def touches(self, function: dict, changed: set) -> bool:
        return bool(changed & set(range(function["start"], function["end"] + 1)))

    def values(self, function: dict | None) -> dict | None:
        return {metric: function[metric] for metric in METRICS} if function else None

    def totals(self, functions: list[dict]) -> dict:
        sums = {side: {metric: sum(entry[side][metric] for entry in functions if entry[side])
                       for metric in ("nloc", "ccn", "cognitive")}
                for side in ("before", "after")}
        sums["delta"] = {metric: sums["after"][metric] - sums["before"][metric] for metric in sums["after"]}
        return sums

    def over_limit(self, values: dict | None) -> bool:
        return bool(values) and any(values[metric] > limit for metric, limit in LIMITS.items())


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0],
                                     argument_default=argparse.SUPPRESS)
    parser.add_argument("--base", help="Commit to compare the working tree with. Default: HEAD.")
    parser.add_argument("--edits", help='JSON file of proposed edits ({"file", "old_text", "new_text"} '
                                        'objects), or "-" for stdin.')
    parser.add_argument("--repo", type=Path, help="Root of the git repository. Default: the current folder.")
    args = parser.parse_args()
    try:
        report = QcMetrics(QcMetricsParams(**vars(args))).run()
    except subprocess.CalledProcessError as error:
        sys.exit(f"qc_metrics: {' '.join(error.cmd)} failed: {error.stderr.strip()}")
    except (json.JSONDecodeError, KeyError, TypeError) as error:
        sys.exit(f"qc_metrics: the edits are not a list of file, old_text, new_text objects: {error}")
    json.dump(report, sys.stdout, indent=1)
    print()


if __name__ == "__main__":
    main()
