#!/usr/bin/env python3
"""Give the stages, the steps, and the questions of a plan their numbers again, check a plan, draw its execution tree,
and print the Green check of a stage as a shell script.

Usage: plan_tool.py renumber <plan> [--dry-run] | plan_tool.py check <plan> | plan_tool.py tree <plan> [--dry-run]
       | plan_tool.py green <plan> <stage> | plan_tool.py --selftest
"""

from __future__ import annotations

import argparse
import bisect
import itertools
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
GREEN_LINE = re.compile(r"\s*\*\*Green:\*\*")
# A command in code font, and then nothing, `passes`, `exits 0`, `prints <N>`, `prints <N> or more`, or `prints` and a
# text in code font.
CLAUSE = re.compile(r"(?P<fence>`+)(?P<command>.+?)(?P=fence)(?:\s+(?:passes|exits 0|prints (?P<count>\d+)"
                    r"(?P<more> or more)?|prints (?P<mark>`+)(?P<text>.+?)(?P=mark)))?(?![\w`])")
CLAUSE_GAP = re.compile(r"(?:[\s,.]|and(?!\w))*")
PLACEHOLDER = re.compile(r"<[A-Za-z][\w-]*(?: [\w-]+)?>")
CODE_FONT = re.compile(r"(`+)(?:(?!\n[ \t]*\n).)+?\1", re.DOTALL)
MARKER = re.compile(r"\[default[^\]\n]*\]?")
GOOD_MARKER = re.compile(r"\[default; other: [^\]]+\]")
APPROVED = re.compile(r"\[approved[^\]\n]*\]?")
GOOD_APPROVED = re.compile(r'\[approved: "[^\]]+"\]')
# One of the four lines of a stage summary. It starts in the first column.
STAGE_LINE = re.compile(r"- \*\*(?P<name>Depends on|Tiger team|Touches|Sync):\*\* (?P<value>.*?)\s*$")
TREE_HEAD = "**Execution tree:**"
TREE_FAULT = "the execution tree is not the tree of the stages. Run plan_tool.py tree"
FENCE_OPEN = re.compile(r"\s*(`{3,}|~{3,})")
TEAM_NAMES = re.compile(r"\s*,\s*(?:and\s+)?|\s+and\s+")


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
        dry_run: `renumber` and `tree` print their changes, and write no file.
        stage: The label of the stage whose Green check `green` prints.
    """

    plan: Path
    dry_run: bool = False
    stage: str = ""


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
        # The tree is the one fence that renumber writes, so a reference in a row of it is not skipped.
        fence = self._tree_fence() if self._has_teams() else None
        tree_rows = set(range(fence[0] + 1, fence[1])) if fence else set()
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
                      if not (path == self.params.plan and number in tree_rows)
                      and any(self._references(self.lines[path][number]))]
            text = self.texts[path]
            for start, end, label in sorted(edits, reverse=True):
                text = text[:start] + label + text[end:]
            if text != self.texts[path] and not self.params.dry_run:
                path.write_text(text, encoding="utf-8")
        if fence and not self.params.dry_run:
            # The headings have their new labels only in the files, so read them again.
            self._load()
            faults, rows = self._teams()
            fence = self._tree_fence()
            if not faults and fence:
                self._write_tree(rows, fence)
        return out + notes + [f"{len(out)} labels changed"]

    def tree(self) -> list[str]:
        """Draw the execution tree from the four lines of each stage, write it in its fence, and return its rows.

        Raises:
            ValueError: a stage line has a fault, the plan has no Tiger team line, or Staging has no execution tree.
                No file changes.
        """
        self._load()
        if not self._has_teams():
            raise ValueError("the plan has no Tiger team line. No file changed")
        fence = self._tree_fence()
        if not fence:
            raise ValueError("Staging has no execution tree. No file changed")
        faults, rows = self._teams()
        if faults:
            raise ValueError(f"the stage lines have {len(faults)} problems. Run plan_tool.py check. No file changed")
        if not self.params.dry_run:
            self._write_tree(rows, fence)
        return rows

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
        # An older plan has no Depends on line, and still passes.
        if self._has_teams() or any("Depends on" in lines for lines in self.stage_lines.values()):
            faults, rows = self._teams()
            problems += faults
            fence = self._tree_fence()
            if self._has_teams() and not fence:
                first = next(lines["Tiger team"][1] for lines in self.stage_lines.values() if "Tiger team" in lines)
                problems.append((self.params.plan, first, "Staging has no execution tree"))
            elif self._has_teams() and not faults:
                have = [line.rstrip() for line in self.lines[self.params.plan][fence[0] + 1:fence[1]]]
                problems += [(self.params.plan, fence[0] + 2 + index if index < len(have) else fence[1] + 1, TREE_FAULT)
                             for index, (want, got) in enumerate(itertools.zip_longest(rows, have)) if want != got]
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
                for marker in APPROVED.finditer(plain):
                    text = line[marker.start():marker.end()]
                    if not GOOD_APPROVED.fullmatch(marker.group()) or line.strip() != text:
                        problems.append((path, number + 1,
                                         f'an approved marker that is not [approved: "<words>"] alone on a line: {text}'))
        problems.sort(key=lambda problem: (self.paths.index(problem[0]), problem[1]))
        out = [f"problem: {path}:{line}: {text}" for path, line, text in problems]
        questions = sum(1 for h in self.headings if h.kind == "question")
        return out + [f"defaults: {defaults}", f"questions: {questions}", f"{len(problems)} problems"], len(problems)

    def green(self) -> list[str]:
        """Return the lines of a shell script that exits 0 only when each Green check of the stage passes.

        The stage runs to the next heading of level 1 to 3. Its Green texts, its lettered steps included, come in file
        order. A Green text runs from its label to the next empty line or heading.

        A text check gives two lines: `green_out=$(<command>)`, and then a grep of `$green_out`. So `set -e` stops the
        script when the command fails, also when it prints the text. A count check reads only the output, because
        `grep -c` exits 1 when it prints 0.

        Raises:
            ValueError: the stage does not exist, it has no Green line, a text is not a clause, or a command holds a
                placeholder.
        """
        self._load()
        path, stage = self.params.plan, self.params.stage
        found, inside, reading = False, False, False
        texts: list[tuple[int, str]] = []
        for number, line in enumerate(self.lines[path]):
            if number in self.fenced[path]:
                reading = False
                continue
            heading = STAGE_HEADING.match(line)
            if heading or re.match(r"#{1,3} ", line):
                inside = heading is not None and heading["label"] == stage
                found = found or inside
            if GREEN_LINE.match(line) and inside:
                texts.append((number + 1, line))
                reading = True
            elif reading and line.strip() and not line.startswith("#"):
                texts[-1] = (texts[-1][0], texts[-1][1] + line)
            else:
                reading = False
        if not found:
            raise ValueError(f"Stage {stage} is not in {path}")
        if not texts:
            raise ValueError(f"Stage {stage} has no Green line in {path}")
        script = ["set -e"]
        for line, text in texts:
            # A line end becomes one space, in code font and outside it.
            text = re.sub(r"\s*\n\s*", " ", text).strip()
            text = text[GREEN_LINE.match(text).end():]
            place = CLAUSE_GAP.match(text).end()
            clauses = 0
            while place < len(text) or not clauses:
                clause = CLAUSE.match(text, place)
                if not clause:
                    rest = text[place:]
                    rest = rest[:rest.find("`", 1)] if "`" in rest[1:] else rest
                    raise ValueError(f"{path}:{line}: cannot turn the text '{rest.strip()}' into a command")
                command = clause["command"]
                placeholder = PLACEHOLDER.search(command)
                if placeholder:
                    raise ValueError(f"{path}:{line}: the command `{command}` holds the placeholder "
                                     f"{placeholder.group()}")
                if clause["text"] is not None:
                    printed = clause["text"].replace("'", "'\\''")
                    script += [f"green_out=$({command})", f"printf '%s\\n' \"$green_out\" | grep -qF -- '{printed}'"]
                elif clause["count"] is not None:
                    script.append(f'test "$({command})" -{"ge" if clause["more"] else "eq"} {clause["count"]}')
                else:
                    script.append(command)
                clauses += 1
                place = CLAUSE_GAP.match(text, clause.end()).end()
        return script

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
        # The four lines of each stage: the name of a line gives its value and its line number.
        self.stage_lines: dict[str, dict[str, tuple[str, int]]] = {}
        self.titles: dict[str, str] = {}
        self.tree_head: int | None = None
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
                self.stage_lines[stage] = {}
                self.titles[stage] = line[heading.end():].strip().lstrip("—–-").strip()
                continue
            item = STAGE_LINE.match(line)
            if item and stage:
                self.stage_lines[stage].setdefault(item["name"], (item["value"], number + 1))
            if part == "Staging" and stage is None and line.strip() == TREE_HEAD and self.tree_head is None:
                self.tree_head = number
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

    def _has_teams(self) -> bool:
        return any("Tiger team" in lines for lines in self.stage_lines.values())

    def _teams(self) -> tuple[list[tuple[Path, int, str]], list[str]]:
        """Return the faults of the four stage lines, and the rows of the execution tree that the lines draw.

        The rows are the tree of the stages only when there is no fault.
        """
        path = self.params.plan
        faults: list[tuple[Path, int, str]] = []
        # The markers of a row in a group need the count of its tiger teams, which is known only at its sync stage.
        # So such a row starts with the index of its group, and the column of its stage, or `\` or `/`.
        rows: list[list] = []
        # Each open tiger team gives the line of its first Tiger team line. A group gives the line of its first stage,
        # and its tiger teams in column order. Each stage of the open group gives its tiger team and its paths.
        open_teams: dict[str, int] = {}
        groups: list[tuple[int, list[str]]] = []
        group_stages: list[tuple[str, str, list[str]]] = []
        team_of: dict[str, str] = {}
        earlier: set[str] = set()
        for heading in (h for h in self.headings if h.kind == "stage"):
            label, lines = heading.label, self.stage_lines[heading.label]
            team, sync = lines.get("Tiger team"), lines.get("Sync")
            depends = lines.get("Depends on")
            if not depends:
                faults.append((path, heading.line, f"Stage {label} has no Depends on line"))
            needs = [item[0] for kind, items in self._references(depends[0] if depends else "") if kind == "stage"
                     for item in items]
            for other in needs:
                if other not in earlier:
                    faults.append((path, depends[1],
                                   f"Stage {label} depends on Stage {other}, which is not an earlier stage"))
                elif team and team_of.get(other, team[0]) != team[0] and team_of[other] in open_teams:
                    faults.append((path, depends[1], f"Stage {label} depends on Stage {other} of the tiger team "
                                                     f"{team_of[other]}, which runs at the same time"))
                elif team and team_of.get(other) == team[0] and team[0] in open_teams:
                    faults.append((path, depends[1], f"Stage {label} depends on Stage {other} of its own tiger team "
                                                     f"{team[0]}, which builds in number order"))
            if team:
                name, touches = team[0], lines.get("Touches")
                if not touches:
                    faults.append((path, heading.line, f"Stage {label} is in a tiger team and has no Touches line"))
                if name not in open_teams:
                    if not open_teams:
                        groups.append((heading.line, []))
                        group_stages = []
                        rows.append([(len(groups) - 1, "\\")])
                    open_teams[name] = team[1]
                    groups[-1][1].append(name)
                paths = re.findall(r"`([^`]+)`", touches[0]) if touches else []
                for other, other_team, other_paths in group_stages:
                    both = next((mine for mine in paths for theirs in other_paths if self._overlap(mine, theirs)), None)
                    if both and other_team != name:
                        faults.append((path, touches[1], f"Stage {other} and Stage {label} run at the same time, "
                                                         f"and both touch {both}"))
                group_stages.append((label, name, paths))
                team_of[label] = name
                rows.append([(len(groups) - 1, groups[-1][1].index(name)), label, name, self.titles[label]])
            elif sync:
                names = [name for name in TEAM_NAMES.split(sync[0]) if name]
                faults += [(path, sync[1], f"Stage {label} syncs the tiger team {name}, which is not open")
                           for name in names if name not in open_teams]
                faults += [(path, sync[1], f"Stage {label} does not sync the open tiger team {name}")
                           for name in open_teams if name not in names]
                if open_teams:
                    rows.append([(len(groups) - 1, "/")])
                for name in names:
                    open_teams.pop(name, None)
                rows.append(["*", label, "sync", self.titles[label]])
            else:
                faults += [(path, heading.line,
                            f"Stage {label} is on the main line while the tiger team {name} is open")
                           for name in open_teams]
                rows.append(["*", label, "", self.titles[label]])
            earlier.add(label)
        faults += [(path, line, f"the tiger team {name} has no sync stage") for name, line in open_teams.items()]
        faults += [(path, line, f"the group of the tiger team {teams[0]} has {len(teams)} tiger teams. "
                                "A group has 2 or 3 tiger teams")
                   for line, teams in groups if not 2 <= len(teams) <= 3]
        for row in rows:
            if isinstance(row[0], tuple):
                group, column = row[0]
                count = len(groups[group][1])
                row[0] = (" ".join("*" if index == column else "|" for index in range(count))
                          if isinstance(column, int) else "|" + column + f" {column}" * (count - 2))
        widths = [max((len(row[column]) for row in rows if len(row) == 4), default=0) for column in range(3)]
        drawn = []
        for row in rows:
            if len(row) == 4:
                row = [row[0].ljust(widths[0]), row[1].rjust(widths[1]), row[2].ljust(widths[2]), row[3]]
            text = "  ".join(row).rstrip()
            drawn.append(text if len(text) <= 80 else text[:77] + "...")
        return faults, drawn

    def _overlap(self, one: str, other: str) -> bool:
        """True when two paths are equal, or when one ends with `/**` and the other is in its folder."""
        return one == other or any(glob.endswith("/**") and (path + "/").startswith(glob[:-2])
                                   for glob, path in ((one, other), (other, one)))

    def _tree_fence(self) -> tuple[int, int] | None:
        """The index of the opening and the closing line of the fence after the execution tree line, or None."""
        if self.tree_head is None:
            return None
        lines, fenced = self.lines[self.params.plan], self.fenced[self.params.plan]
        opening = next((number for number in range(self.tree_head + 1, len(lines)) if lines[number].strip()), None)
        if opening not in fenced:
            return None
        mark, close = FENCE_OPEN.match(lines[opening]).group(1), opening + 1
        while close in fenced and not self._closes(mark, lines[close]):
            close += 1
        return opening, close

    def _write_tree(self, rows: list[str], fence: tuple[int, int]) -> None:
        lines = self.lines[self.params.plan]
        text = "".join(lines[:fence[0] + 1] + [row + "\n" for row in rows] + lines[fence[1]:])
        if text != self.texts[self.params.plan]:
            self.params.plan.write_text(text, encoding="utf-8")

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
                if self._closes(fence, line):
                    fence = None
                continue
            opening = FENCE_OPEN.match(line)
            if opening:
                fence = opening.group(1)
                fenced.add(number)
        return fenced

    def _closes(self, mark: str, line: str) -> bool:
        """True when the line closes a fence that opens with `mark`: the same character, at that length or longer."""
        return re.fullmatch(rf"\s*{re.escape(mark[0])}{{{len(mark)},}}\s*", line) is not None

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
    tree = commands.add_parser("tree", help="Draw the execution tree from the stage lines, and write it in Staging.")
    tree.add_argument("plan", type=Path, help="The plan file.")
    tree.add_argument("--dry-run", action="store_true", help="Print the tree, and write no file.")
    green = commands.add_parser("green", help="Print the Green check of a stage as a shell script.")
    green.add_argument("plan", type=Path, help="The plan file.")
    green.add_argument("stage", help="The label of the stage, such as 5.")
    args = parser.parse_args()
    if args.selftest:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import plan_tool_test
        plan_tool_test.selftest()
        return
    if args.command is None:
        parser.error("give a command, or --selftest")
    try:
        tool = PlanTool(PlanToolParams(plan=args.plan, dry_run=getattr(args, "dry_run", False),
                                       stage=getattr(args, "stage", "")))
        if args.command == "renumber":
            out, problems = tool.renumber(), 0
        elif args.command == "tree":
            out, problems = tool.tree(), 0
        elif args.command == "green":
            out, problems = tool.green(), 0
        else:
            out, problems = tool.check()
    except (OSError, ValueError) as error:
        sys.exit(f"plan_tool: {error}")
    print("\n".join(out))
    if problems:
        sys.exit(1)


if __name__ == "__main__":
    main()
