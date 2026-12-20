#!/usr/bin/env python3
"""Give the stages, the steps, and the questions of a plan their numbers again, and check a plan.

Usage: plan_tool.py renumber <plan> [--dry-run] | plan_tool.py check <plan> | plan_tool.py --selftest
"""

from __future__ import annotations

import argparse
import bisect
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator, NamedTuple


# The word before a label gives its kind. A section of a side file has no word in its own label.
KIND_WORDS = {"stage": "Stages?", "step": "Steps?", "question": "Questions?", "section": "sections?"}
SHOWN_WORDS = {"stage": "Stage ", "step": "Step ", "question": "Question ", "section": ""}
LABEL_FORMS = {"stage": r"\d+", "step": r"\d+[a-z]", "question": r"\d+", "section": r"\d+[a-z]\.\d+"}
LABEL_END = r"(?!\w|\.\d)"
SEPARATOR = r"(?:\s*,\s*(?:(?:and|or)\s+)?|\s+(?:and|or|to)\s+)"
REFERENCES = {kind: re.compile(rf"(?<![\w-]){KIND_WORDS[kind]}\s+"
                               rf"(?P<list>{form}{LABEL_END}(?:{SEPARATOR}{form}{LABEL_END})*)")
              for kind, form in LABEL_FORMS.items()}
LIST_ITEMS = {kind: re.compile(rf"(?P<separator>{SEPARATOR})?(?P<label>{form}){LABEL_END}")
              for kind, form in LABEL_FORMS.items()}
STAGE_HEADING = re.compile(r"### Stage (?P<label>\d+)(?!\S)")
# The step heading of a plan, or the bold step label of the template at the start of a line.
STEP_HEADING = re.compile(r"(?:#### Step |\*\*Step )(?P<label>\d+[a-z])(?![\w.])")
QUESTION_ITEM = re.compile(r"(?P<label>\d+)\. ")
SIDE_STEP_HEADING = re.compile(r"## Step (?P<label>\d+[a-z])(?![\w.])")
SECTION_HEADING = re.compile(r"### (?P<label>\d+[a-z]\.\d+)(?!\S)")
CHECK_LINE = re.compile(r"\s*\*\*(?:Check|Green):\*\*")
CODE_FONT = re.compile(r"(`+)(?:(?!\n[ \t]*\n).)+?\1", re.DOTALL)
MARKER = re.compile(r"\[default[^\]\n]*\]?")
GOOD_MARKER = re.compile(r"\[default; other: [^\]]+\]")


class Heading(NamedTuple):
    """A heading that gives a label: a stage, a step, a question, or a section of a side file."""

    kind: str
    label: str
    path: Path
    line: int
    start: int
    end: int
    parent: str | None = None
    place: int = 0


@dataclass
class PlanToolParams:
    """Inputs of PlanTool.

    Attributes:
        plan: The plan file. Its side files are the files `<plan stem>_*_plan.md` in its folder.
        dry_run: `renumber` prints its changes, and writes no file.
    """

    plan: Path
    dry_run: bool = False


class PlanTool:
    def __init__(self, params: PlanToolParams) -> None:
        self.params = params

    def renumber(self) -> list[str]:
        """Give each label its new number in each heading and each reference, and return the output lines.

        Raises:
            ValueError: two headings have one label. No file changes.
        """
        self._load()
        twice = self._duplicates()
        if twice:
            heading = twice[0]
            raise ValueError(f"{self._shown(heading.kind, heading.label)} is there twice, "
                             f"at {heading.path}:{heading.line}. No file changed")
        new = self._new_labels()
        out = [f"{self._shown(h.kind, h.label)} -> {self._shown(h.kind, new[h.kind, h.label])}"
               for h in self.headings if new[h.kind, h.label] != h.label]
        notes = []
        for path in self.paths:
            edits = [(h.start, h.end, new[h.kind, h.label]) for h in self.headings
                     if h.path == path and h.kind in ("question", "section")]
            for kind, items in self._references(self.masked[path]):
                previous = None
                for label, start, end, after_to in items:
                    moved = new.get((kind, label), label) != label
                    if moved:
                        edits.append((start, end, new[kind, label]))
                    if after_to and previous and (previous[1] or moved):
                        notes.append(f"range: {path}:{self._line_of(path, previous[0])}")
                    previous = (start, moved)
            notes += [f"skipped: {path}:{number + 1}" for number in sorted(self.fenced[path])
                      if any(self._references(self.lines[path][number]))]
            text = self.texts[path]
            for start, end, label in sorted(edits, reverse=True):
                text = text[:start] + label + text[end:]
            if text != self.texts[path] and not self.params.dry_run:
                path.write_text(text, encoding="utf-8")
        return out + notes + [f"{len(out)} labels changed"]

    def check(self) -> tuple[list[str], int]:
        """Return the output lines of the check, and the number of problems."""
        self._load()
        problems = [(h.path, h.line, f"{self._shown(h.kind, h.label)} is there twice") for h in self._duplicates()]
        labels = {(h.kind, h.label) for h in self.headings}
        for path in self.paths:
            for kind, items in self._references(self.masked[path]):
                problems += [(path, self._line_of(path, start), f"no target for {self._shown(kind, label)}")
                             for label, start, _, _ in items if (kind, label) not in labels]
        problems += [(self.params.plan, line, f"no Verification row for {self._shown(*key)}")
                     for key, line in self.checked.items() if key not in self.covered]
        defaults = 0
        for path in self.paths:
            # Code font, also over a line end, becomes NUL characters of the same length, so a marker there does not count.
            plain_lines = CODE_FONT.sub(lambda code: re.sub(r"[^\n]", "\0", code.group()), self.masked[path]).split("\n")
            for number, line in enumerate(self.lines[path]):
                if number in self.fenced[path]:
                    continue
                if line.lstrip().startswith("<!--"):
                    problems.append((path, number + 1, "template comment"))
                plain = plain_lines[number]
                if re.search(r"\bTODO\b", plain):
                    problems.append((path, number + 1, "TODO"))
                for marker in MARKER.finditer(plain):
                    defaults += 1
                    if not GOOD_MARKER.fullmatch(marker.group()):
                        problems.append((path, number + 1, "a default marker with no other choice"))
                    if line.strip() != line[marker.start():marker.end()]:
                        problems.append((path, number + 1, "a default marker inside a line"))
        problems.sort(key=lambda problem: (self.paths.index(problem[0]), problem[1]))
        out = [f"problem: {path}:{line}: {text}" for path, line, text in problems]
        questions = sum(1 for h in self.headings if h.kind == "question")
        return out + [f"defaults: {defaults}", f"questions: {questions}", f"{len(problems)} problems"], len(problems)

    def _load(self) -> None:
        """Read the plan and its side files, and each heading, check line, and Verification row."""
        plan = self.params.plan
        stem = plan.name[:-len("_plan.md")] if plan.name.endswith("_plan.md") else plan.stem
        self.paths = [plan] + sorted(path for path in plan.parent.glob(f"{stem}_*_plan.md") if path != plan)
        self.texts = {path: path.read_text(encoding="utf-8") for path in self.paths}
        self.lines = {path: text.splitlines(keepends=True) for path, text in self.texts.items()}
        self.fenced = {path: self._fenced(lines) for path, lines in self.lines.items()}
        self.starts = {path: self._line_starts(lines) for path, lines in self.lines.items()}
        # Each fenced line becomes NUL characters of the same length, so a reference never matches in a fence.
        self.masked = {path: "".join(re.sub(r"[^\n]", "\0", line) if number in self.fenced[path] else line
                                     for number, line in enumerate(lines))
                       for path, lines in self.lines.items()}
        self.headings: list[Heading] = []
        self.checked: dict[tuple[str, str], int] = {}
        self.covered: set[tuple[str, str]] = set()
        self._read_plan()
        for path in self.paths[1:]:
            self._read_side_file(path)

    def _read_plan(self) -> None:
        """Read the stage, step, and question headings, the check lines, and the Verification rows of the plan."""
        path = self.params.plan
        part, stage, step = "", None, None
        for number, line in enumerate(self.lines[path]):
            if number in self.fenced[path]:
                continue
            if re.match(r"#{1,2} ", line):
                part, stage, step = line.lstrip("#").strip(), None, None
                continue
            heading = STAGE_HEADING.match(line)
            if heading:
                stage, step = heading["label"], None
                self._add("stage", heading, path, number)
                continue
            heading = STEP_HEADING.match(line)
            if heading:
                step = heading["label"]
                self._add("step", heading, path, number, parent=stage)
            heading = QUESTION_ITEM.match(line)
            if heading and part == "Questions":
                self._add("question", heading, path, number)
            unit = ("step", step) if step else ("stage", stage) if stage else None
            if unit and CHECK_LINE.match(line):
                self.checked.setdefault(unit, number + 1)
            if part == "Verification" and line.lstrip().startswith("|"):
                cells = re.split(r"(?<!\\)\|", line.strip())
                self._cover(cells[-2] if len(cells) > 2 else "")
        # A stage with a lettered step needs no row for its own Green line.
        parents = {h.parent for h in self.headings if h.kind == "step"}
        self.checked = {key: line for key, line in self.checked.items() if key[0] == "step" or key[1] not in parents}

    def _read_side_file(self, path: Path) -> None:
        """Read the section headings of a side file, each under its `## Step` heading."""
        step, place = None, 0
        for number, line in enumerate(self.lines[path]):
            if number in self.fenced[path]:
                continue
            heading = SIDE_STEP_HEADING.match(line)
            if heading:
                step, place = heading["label"], 0
            elif re.match(r"#{1,2} ", line):
                step = None
            heading = SECTION_HEADING.match(line)
            if heading:
                place += 1
                self._add("section", heading, path, number, parent=step, place=place)

    def _add(self, kind: str, heading: re.Match, path: Path, number: int, parent: str | None = None,
             place: int = 0) -> None:
        start = self.starts[path][number]
        self.headings.append(Heading(kind, heading["label"], path, number + 1, start + heading.start("label"),
                                     start + heading.end("label"), parent, place))

    def _cover(self, cell: str) -> None:
        """Add each label that a cell of the Verification table names. A range names each label between its ends."""
        for kind, items in self._references(cell):
            order = [h.label for h in self.headings if h.kind == kind]
            previous = None
            for label, _, _, after_to in items:
                self.covered.add((kind, label))
                if after_to and previous in order and label in order:
                    self.covered.update((kind, between) for between in
                                        order[order.index(previous):order.index(label) + 1])
                previous = label

    def _new_labels(self) -> dict[tuple[str, str], str]:
        """Map each (kind, old label) of a heading to its new label."""
        new = {}
        stages = [h for h in self.headings if h.kind == "stage"]
        new.update((("stage", h.label), str(number)) for number, h in enumerate(stages, start=1))
        letters: dict[str, int] = {}
        for h in self.headings:
            if h.kind == "step":
                if h.parent is None:
                    new["step", h.label] = h.label
                    continue
                letters[h.parent] = letters.get(h.parent, 0) + 1
                new["step", h.label] = new["stage", h.parent] + chr(ord("a") + letters[h.parent] - 1)
        questions = [h for h in self.headings if h.kind == "question"]
        new.update((("question", h.label), str(number)) for number, h in enumerate(questions, start=1))
        for h in self.headings:
            if h.kind == "section":
                new["section", h.label] = (f"{new.get(('step', h.parent), h.parent)}.{h.place}"
                                           if h.parent else h.label)
        return new

    def _duplicates(self) -> list[Heading]:
        """Each heading whose label an earlier heading of the same kind already has."""
        seen, twice = set(), []
        for h in self.headings:
            if (h.kind, h.label) in seen:
                twice.append(h)
            seen.add((h.kind, h.label))
        return twice

    def _references(self, text: str) -> Iterator[tuple[str, list[tuple[str, int, int, bool]]]]:
        """Yield the kind and the items of each reference: a word and its list of labels.

        Each item is (label, start, end, after_to). `after_to` is true for the second end of a range.
        """
        for kind, pattern in REFERENCES.items():
            for match in pattern.finditer(text):
                base = match.start("list")
                yield kind, [(item["label"], base + item.start("label"), base + item.end("label"),
                              "to" in (item["separator"] or "").split())
                             for item in LIST_ITEMS[kind].finditer(match["list"])]

    def _line_of(self, path: Path, offset: int) -> int:
        return bisect.bisect_right(self.starts[path], offset)

    def _shown(self, kind: str, label: str) -> str:
        return SHOWN_WORDS[kind] + label

    def _fenced(self, lines: list[str]) -> set[int]:
        """The index of each line of a fenced code block, the two fence lines included."""
        fenced, fence = set(), None
        for number, line in enumerate(lines):
            if fence:
                fenced.add(number)
                if re.fullmatch(rf"\s*{re.escape(fence[0])}{{{len(fence)},}}\s*", line):
                    fence = None
                continue
            opening = re.match(r"\s*(`{3,}|~{3,})", line)
            if opening:
                fence = opening.group(1)
                fenced.add(number)
        return fenced

    def _line_starts(self, lines: list[str]) -> list[int]:
        starts, offset = [], 0
        for line in lines:
            starts.append(offset)
            offset += len(line)
        return starts


def main() -> None:
    parser = argparse.ArgumentParser(prog="plan_tool.py", description=__doc__.split("\n\n")[0])
    parser.add_argument("--selftest", action="store_true", help="Run the self-test and exit.")
    commands = parser.add_subparsers(dest="command", metavar="command")
    renumber = commands.add_parser("renumber", help="Give each stage, step, question, and section its number again.")
    renumber.add_argument("plan", type=Path, help="The plan file.")
    renumber.add_argument("--dry-run", action="store_true", help="Print the changes, and write no file.")
    check = commands.add_parser("check", help="Print each mechanical fault of a plan. Exits 1 on any fault.")
    check.add_argument("plan", type=Path, help="The plan file.")
    args = parser.parse_args()
    if args.selftest:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import plan_tool_test
        plan_tool_test.selftest()
        return
    if args.command is None:
        parser.error("give a command, or --selftest")
    try:
        tool = PlanTool(PlanToolParams(plan=args.plan, dry_run=getattr(args, "dry_run", False)))
        if args.command == "renumber":
            out, problems = tool.renumber(), 0
        else:
            out, problems = tool.check()
    except (OSError, ValueError) as error:
        sys.exit(f"plan_tool: {error}")
    print("\n".join(out))
    if problems:
        sys.exit(1)


if __name__ == "__main__":
    main()
