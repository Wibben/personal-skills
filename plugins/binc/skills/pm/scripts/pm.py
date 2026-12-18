#!/usr/bin/env python3
"""binc Project Management: vet a draft ticket comment before it goes out.

A comment passes when it has at most 5 lines, and the ste-lint.py and
style-check.py checks of the asd-ste100 skill pass on it.

Usage: binc pm vet <file> --ste <asd-ste100 folder> | binc pm --selftest
"""

from __future__ import annotations

import argparse
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

MAX_LINES = 5
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts"))
from binc_state import find_skill  # noqa: E402

# binc requires the asd-ste100 skill. find_skill looks in binc's repository, then where Claude Code installs skills.
REPO_STE = find_skill("asd-ste100") or Path(__file__).resolve().parents[5] / "skills" / "asd-ste100"


@dataclass
class VetParams:
    """Inputs of Vet.

    Attributes:
        ste: The asd-ste100 skill folder, which holds scripts/ste-lint.py and scripts/style-check.py.
    """

    ste: Path = field(default_factory=lambda: REPO_STE)


class Vet:
    def __init__(self, params: VetParams | None = None) -> None:
        self.params = params if params is not None else VetParams()

    def run(self, draft: Path) -> list[str]:
        """Return the problems of a draft comment. An empty list means it can go out."""
        lines = draft.read_text().strip().splitlines()
        problems = []
        if len(lines) > MAX_LINES:
            problems.append(f"{len(lines)} lines: a comment has at most {MAX_LINES}")
        for script in ("ste-lint.py", "style-check.py"):
            path = self.params.ste / "scripts" / script
            if not path.is_file():
                problems.append(f"no {path}: give the asd-ste100 folder with --ste")
                continue
            # These checks belong to another skill, so they run as their own programs.
            result = subprocess.run([sys.executable, "-I", str(path), str(draft)],
                                    capture_output=True, text=True)
            if result.returncode != 0:
                problems.append(f"{script} failed:\n{result.stdout.strip()}")
        return problems


def selftest() -> None:
    vet = Vet()
    with tempfile.TemporaryDirectory() as temp:
        draft = Path(temp) / "comment.md"
        five = ["Stage 2 is done and its Green check passes.",
                "The commit is 2f09e5a.",
                "The share endpoint test covers viewer links.",
                "The ticket moves to In Review.",
                "Next: Stage 3 adds the calendar feed."]
        draft.write_text("\n".join(five) + "\n")
        assert vet.run(draft) == [], vet.run(draft)
        draft.write_text("\n".join(five + ["The QC shift starts now."]) + "\n")
        problems = vet.run(draft)
        assert len(problems) == 1 and problems[0].startswith("6 lines"), problems
        draft.write_text("Stage 2 is done; its Green check passes.\n")
        assert any(p.startswith("ste-lint.py failed") for p in vet.run(draft)), "a semicolon passed"
    print("pm: selftest passed")


def main() -> None:
    parser = argparse.ArgumentParser(prog="binc pm", description=__doc__.split("\n\n")[0])
    parser.add_argument("--selftest", action="store_true", help="Run the self-test and exit.")
    commands = parser.add_subparsers(dest="command", metavar="command")
    vet = commands.add_parser("vet", help="Check a draft comment. Exits 1 on any problem.",
                              argument_default=argparse.SUPPRESS)
    vet.add_argument("file", type=Path, help="The draft comment, as a text file.")
    vet.add_argument("--ste", type=Path, help="The asd-ste100 skill folder. Default: the one in binc's repository.")
    args = parser.parse_args()
    if args.selftest:
        selftest()
        return
    if args.command is None:
        parser.error("give a command, or --selftest")
    options = vars(args)
    draft = options.pop("file")
    options.pop("command")
    options.pop("selftest")
    problems = Vet(VetParams(**options)).run(draft)
    for problem in problems:
        print(f"problem: {problem}", file=sys.stderr)
    if problems:
        sys.exit(1)
    print(f"{draft}: ready to post")


if __name__ == "__main__":
    main()
