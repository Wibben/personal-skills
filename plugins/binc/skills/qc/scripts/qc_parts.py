#!/usr/bin/env python3
"""Split the diff of a QC shift into parts: write the diff and the scope of each part, and print the parts list.

Usage: qc_parts.py --base REF --scope-head FILE --out DIR [--repo DIR] | --selftest
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

PLUGIN_DIR = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(PLUGIN_DIR / "skills" / "hr" / "scripts"))
import hr  # noqa: E402

# The limits of a part in workflow.js, which refuses a larger part. Change both files together.
MAX_DIFF_LINES = 400
PART_SLACK_LINES = 100
# The ends of the name of a test file, without which the name is the name of its code file.
TEST_SUFFIXES = ("_test", ".test", ".spec")


@dataclass
class QcPartsParams:
    """Inputs of QcParts.

    Attributes:
        base: The commit before the first commit of the change. Each part holds files of the diff from it to HEAD.
        scope_head: File with the start of the scope of each part: the scope of the shift, without commit messages.
        out: Shift folder. The parts go in its subfolder parts.
        repo: Root of the git repository.
    """

    base: str
    scope_head: Path
    out: Path
    repo: Path = field(default_factory=Path.cwd)


class QcPartsError(Exception):
    """A refusal of QcParts. Its text is the reason, without the qc_parts: prefix."""


class QcParts:
    def __init__(self, params: QcPartsParams | None = None) -> None:
        self.params = params if params is not None else QcPartsParams()

    def run(self) -> list[dict]:
        """Replace the folder parts of the shift folder with one folder for each part of the diff.

        Each part folder holds change.diff and scope.md.

        Returns:
            The parts list of the QC workflow: diffFile, scopeFile, diffLines, and diffFiles of each part.

        Raises:
            QcPartsError: The base is not a commit, the diff is empty, or the scope head cannot be read.
        """
        base, repo = self.params.base, str(self.params.repo)
        # git diff also takes a tree, so only rev-parse tells a commit from another object.
        if subprocess.run(["git", "-C", repo, "rev-parse", "--verify", "--quiet", f"{base}^{{commit}}"],
                          capture_output=True).returncode != 0:
            raise QcPartsError(f"the base {base} is not a commit in {repo}")
        lines: dict[str, int] = {}
        for entry in self.git("diff", "--numstat", "--no-renames", "-z", base, "HEAD").split("\0"):
            if entry:
                added, deleted, path = entry.split("\t", 2)
                # git gives - in place of the counts of a binary file.
                lines[path] = 0 if added == "-" else int(added) + int(deleted)
        if not lines:
            raise QcPartsError(f"the diff from {base} to HEAD is empty")
        try:
            head = self.params.scope_head.read_text().rstrip("\n")
        except (OSError, UnicodeDecodeError) as error:
            raise QcPartsError(f"cannot read the scope head: {error}") from error
        log = self.git("log", "--format=%h %s%n%n%b", f"{base}..HEAD").strip()
        folders = self.params.out.resolve() / "parts"
        if folders.exists():
            shutil.rmtree(folders)
        parts = []
        for number, files in enumerate(self.split(lines), 1):
            folder = folders / f"{number:02d}"
            folder.mkdir(parents=True)
            diff, scope = folder / "change.diff", folder / "scope.md"
            # The diff goes to the file as bytes, because a changed file can have text that is not UTF-8.
            with diff.open("wb") as stream:
                subprocess.run(["git", "-C", repo, "--literal-pathspecs", "diff", "--no-renames", base, "HEAD", "--",
                                *files], stdout=stream, stderr=subprocess.PIPE, text=True, check=True)
            bullets = "".join(f"- `{name}`\n" for name in files)
            scope.write_text(f"{head}\n\n## Commit messages\n\n{log}\n\n## This part\n\n{bullets}")
            parts.append({"diffFile": str(diff), "scopeFile": str(scope),
                          "diffLines": sum(lines[name] for name in files), "diffFiles": len(files)})
        return parts

    def git(self, *args: str) -> str:
        """Run git in the repository, and return its stdout. A failure raises CalledProcessError."""
        return subprocess.run(["git", "-C", str(self.params.repo), *args], capture_output=True, text=True,
                              check=True).stdout

    def split(self, lines: dict[str, int]) -> list[list[str]]:
        """Return the files of each part, from the changed lines of each file in the order of the diff.

        A unit is one file, or a code file with its test file. A pair of more than MAX_DIFF_LINES +
        PART_SLACK_LINES lines is two units. A unit joins the last part when the part then holds at most
        MAX_DIFF_LINES lines. Otherwise it starts a new part.
        """
        partner: dict[str, str] = {}
        for path in lines:
            code = self.code_file(path, lines) if hr.is_test_file(path) else None
            if code and code not in partner and path not in partner:
                partner[code], partner[path] = path, code
        units: list[list[str]] = []
        placed: set[str] = set()
        for path in lines:
            if path in placed:
                continue
            unit = [path, partner[path]] if path in partner else [path]
            placed.update(unit)
            if sum(lines[name] for name in unit) > MAX_DIFF_LINES + PART_SLACK_LINES:
                units += [[name] for name in unit]
            else:
                units.append(unit)
        parts: list[list[str]] = []
        for unit in units:
            if parts and sum(lines[name] for name in parts[-1] + unit) <= MAX_DIFF_LINES:
                parts[-1] += unit
            else:
                parts.append(unit)
        return parts

    def code_file(self, path: str, lines: dict[str, int]) -> str | None:
        """Return the changed file that test file path tests: the file in its folder with its name without the affix.

        The affix is test_ at the start of the name, or one of TEST_SUFFIXES before the extension.
        """
        test = PurePosixPath(path)
        names = [test.name.removeprefix("test_")] + [test.stem.removesuffix(suffix) + test.suffix
                                                     for suffix in TEST_SUFFIXES]
        codes = [str(test.with_name(name)) for name in names if name not in ("", test.name)]
        return next((code for code in codes if code in lines), None)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0], argument_default=argparse.SUPPRESS)
    parser.add_argument("--selftest", action="store_true", help="Run the self-test, and write no part.")
    parser.add_argument("--base", help="The commit before the first commit of the change.")
    parser.add_argument("--scope-head", type=Path,
                        help="File with the start of each scope.md: the scope of the shift, without commit messages.")
    parser.add_argument("--out", type=Path, help="Shift folder. The parts go in its subfolder parts.")
    parser.add_argument("--repo", type=Path, help="Root of the git repository. Default: the current folder.")
    args = vars(parser.parse_args())
    if args.pop("selftest", False):
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import qc_parts_test
        qc_parts_test.selftest()
        return
    if not {"base", "scope_head", "out"} <= args.keys():
        parser.error("give --base, --scope-head, and --out, or --selftest")
    try:
        parts = QcParts(QcPartsParams(**args)).run()
    except QcPartsError as error:
        sys.exit(f"qc_parts: {error}")
    except subprocess.CalledProcessError as error:
        sys.exit(f"qc_parts: {' '.join(error.cmd)} failed: {error.stderr.strip()}")
    print(json.dumps(parts, indent=2))


if __name__ == "__main__":
    main()
