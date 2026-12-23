#!/usr/bin/env python3
"""Self-test of plan_tool.py, which `python3 skills/staged-plan/scripts/plan_tool.py --selftest` runs."""

from __future__ import annotations

import re
import subprocess
import sys
import tempfile
import textwrap
from pathlib import Path

SCRIPT = Path(__file__).resolve().with_name("plan_tool.py")


PLAN, SIDE = "t1_demo_plan.md", "t1_demo_texts_plan.md"


def _plan(text: str) -> str:
    return textwrap.dedent(text).lstrip("\n")


def _run(folder: Path, *args: str) -> tuple[int, list[str]]:
    """Run this script as a command in `folder`, and give its exit code and its stdout lines."""
    code, out, _ = _run_all(folder, *args)
    return code, out


def _run_all(folder: Path, *args: str) -> tuple[int, list[str], str]:
    """Run this script as a command in `folder`, and give its exit code, its stdout lines, and its stderr."""
    done = subprocess.run([sys.executable, str(SCRIPT), *args], cwd=folder,
                          capture_output=True, text=True, timeout=30)
    return done.returncode, done.stdout.splitlines(), done.stderr


def _write(folder: Path, files: dict[str, str]) -> None:
    for name, text in files.items():
        (folder / name).write_text(_plan(text), encoding="utf-8")


def _same(folder: Path, name: str, want: str, behaviour: str) -> None:
    got_lines = (folder / name).read_text(encoding="utf-8").splitlines()
    want_lines = _plan(want).splitlines()
    for number, (got, wanted) in enumerate(zip(got_lines, want_lines), start=1):
        assert got == wanted, f"{behaviour}: {name}:{number} is {got!r}, wants {wanted!r}"
    assert len(got_lines) == len(want_lines), \
        f"{behaviour}: {name} has {len(got_lines)} lines, wants {len(want_lines)}"


def _line_of(text: str, needle: str) -> int:
    return next(n for n, line in enumerate(_plan(text).splitlines(), start=1) if needle in line)


def _changed(out: list[str], old: str, new: str) -> bool:
    """True when `out` has the line `<old> -> <new>`."""
    return f"{old} -> {new}" in [line.strip() for line in out]


def _last(out: list[str]) -> str:
    return out[-1].strip() if out else "<no output>"


def _problems(out: list[str]) -> list[tuple[int, str]]:
    """The (line, text) of each `problem: <file>:<line>: <text>` line of `out`."""
    found = []
    for line in out:
        match = re.match(r"problem: (.*):(\d+): (.*)$", line)
        if match:
            found.append((int(match.group(2)), match.group(3).strip()))
    return found


STAGES = """
    # T1: demo

    ## Staging

    ### Stage 1 — T1: base

    **Green:** the base test passes.

    ### Stage 2 — T1: reader

    **Green:** Stage 9 and Stage 3 build on it.

    ### Stage 9 — T1: writer

    **Green:** Steps 9a and 3a pass.

    #### Step 9a — T1: write the file

    **Check:** the writer test passes.

    ### Stage 3 — T1: viewer

    **Green:** Step 3a passes, after Stage 9, 3, or 2.

    #### Step 3a — T1: show the file

    **Check:** the viewer test passes. See Stages 9
    and 3. Stage 8 has no heading. It waits 9 and 3 seconds.

    ## Verification

    | Check | Pattern | Applies to |
    |---|---|---|
    | The writer works | exit 0 | Step 9a |
    | The viewer works | exit 0 | Step 3a |
    | The base works | exit 0 | Stage 1 |
    """
STAGES_AFTER = """
    # T1: demo

    ## Staging

    ### Stage 1 — T1: base

    **Green:** the base test passes.

    ### Stage 2 — T1: reader

    **Green:** Stage 3 and Stage 4 build on it.

    ### Stage 3 — T1: writer

    **Green:** Steps 3a and 4a pass.

    #### Step 3a — T1: write the file

    **Check:** the writer test passes.

    ### Stage 4 — T1: viewer

    **Green:** Step 4a passes, after Stage 3, 4, or 2.

    #### Step 4a — T1: show the file

    **Check:** the viewer test passes. See Stages 3
    and 4. Stage 8 has no heading. It waits 9 and 3 seconds.

    ## Verification

    | Check | Pattern | Applies to |
    |---|---|---|
    | The writer works | exit 0 | Step 3a |
    | The viewer works | exit 0 | Step 4a |
    | The base works | exit 0 | Stage 1 |
    """

TEXTS_PLAN = """
    # T1: demo

    ## Staging

    ### Stage 1 — T1: base

    **Green:** the base test passes.

    ### Stage 2 — T1: reader

    **Green:** the reader test passes.

    ### Stage 9 — T1: texts

    **Green:** Step 9a passes.

    #### Step 9a — T1: add the texts

    1. Add the header of section 9a.1
    2. Add the texts of sections 9a.1 and 9a.3

    **Check:** the text test passes.
    """
TEXTS_PLAN_AFTER = """
    # T1: demo

    ## Staging

    ### Stage 1 — T1: base

    **Green:** the base test passes.

    ### Stage 2 — T1: reader

    **Green:** the reader test passes.

    ### Stage 3 — T1: texts

    **Green:** Step 3a passes.

    #### Step 3a — T1: add the texts

    1. Add the header of section 3a.1
    2. Add the texts of sections 3a.1 and 3a.2

    **Check:** the text test passes.
    """
TEXTS_SIDE = """
    # T1: the texts

    The texts of Step 9a.

    ## Step 9a — T1: add the texts

    ### 9a.1 `writer.py`, the header

    The header.

    ### 9a.3 `writer.py`, the footer

    The footer.
    """
TEXTS_SIDE_AFTER = """
    # T1: the texts

    The texts of Step 3a.

    ## Step 3a — T1: add the texts

    ### 3a.1 `writer.py`, the header

    The header.

    ### 3a.2 `writer.py`, the footer

    The footer.
    """


def stage_order_case(folder: Path) -> None:
    _write(folder, {PLAN: STAGES})
    code, out = _run(folder, "renumber", PLAN)
    _same(folder, PLAN, STAGES_AFTER,
          "renumber gives the stages 1, 2, 9, 3 the numbers 1 to 4, and each reference follows in one pass")
    for old, new in (("Stage 9", "Stage 3"), ("Stage 3", "Stage 4"), ("Step 9a", "Step 3a"), ("Step 3a", "Step 4a")):
        assert _changed(out, old, new), f"renumber prints no '{old} -> {new}' line: {out}"
    assert _last(out) == "4 labels changed", f"renumber last line is {_last(out)!r}, wants '4 labels changed'"
    assert code == 0, f"renumber exits {code}, wants 0"


def step_order_case(folder: Path) -> None:
    _write(folder, {PLAN: """
        # T1: demo

        ## Staging

        ### Stage 1 — T1: base

        **Green:** the base test passes.

        ### Stage 2 — T1: share

        **Green:** Steps 2c and 2a pass. Step 2c comes first.

        #### Step 2c — T1: refactor

        **Check:** the refactor test passes.

        #### Step 2a — T1: add the viewer

        **Check:** the viewer test passes, after Step 2c.

        ## Verification

        | Check | Pattern | Applies to |
        |---|---|---|
        | The refactor works | exit 0 | Step 2c |
        | The viewer works | exit 0 | Step 2a |
        """})
    code, out = _run(folder, "renumber", PLAN)
    _same(folder, PLAN, """
        # T1: demo

        ## Staging

        ### Stage 1 — T1: base

        **Green:** the base test passes.

        ### Stage 2 — T1: share

        **Green:** Steps 2a and 2b pass. Step 2a comes first.

        #### Step 2a — T1: refactor

        **Check:** the refactor test passes.

        #### Step 2b — T1: add the viewer

        **Check:** the viewer test passes, after Step 2a.

        ## Verification

        | Check | Pattern | Applies to |
        |---|---|---|
        | The refactor works | exit 0 | Step 2a |
        | The viewer works | exit 0 | Step 2b |
        """, "renumber gives the step 2c before the step 2a the letter a, and each reference follows")
    assert _changed(out, "Step 2c", "Step 2a") and _changed(out, "Step 2a", "Step 2b"), \
        f"renumber prints no '2c -> 2a' and '2a -> 2b' lines: {out}"
    assert _last(out) == "2 labels changed", f"renumber last line is {_last(out)!r}, wants '2 labels changed'"
    assert code == 0, f"renumber exits {code}, wants 0"


BOLD_STEPS = """
    # T1: demo

    ## Staging

    ### Stage 1 — T1: base

    **Result:** the base works.

    1. Add the base

    **Green:** the base test passes.

    ### Stage 2 — T1: share

    **Result:** a viewer link hides prices.

    **Step 2a** — refactor the reader

    1. Move the reader, before **Step 2c**

    **Green:** the reader test passes.

    **Step 2c** — add the viewer

    1. Add the viewer

    **Green:** the viewer test passes. Step 2c needs the reader. See Step 2d.

    ## Verification

    | Check | Pattern | Applies to |
    |---|---|---|
    | The base works | exit 0 | Stage 1 |
    | The reader works | exit 0 | Step 2a |
    | The viewer works | exit 0 | Step 2c |
    """


def bold_label_case(folder: Path) -> None:
    _write(folder, {PLAN: BOLD_STEPS})
    code, out = _run(folder, "renumber", PLAN)
    _same(folder, PLAN, BOLD_STEPS.replace("Step 2c", "Step 2b"),
          "renumber gives the bold step labels 2a and 2c at the start of a line the letters a and b")
    assert _changed(out, "Step 2c", "Step 2b"), f"renumber prints no '2c -> 2b' line: {out}"
    assert _last(out) == "1 labels changed", f"renumber last line is {_last(out)!r}, wants '1 labels changed'"
    assert code == 0, f"renumber exits {code}, wants 0"


def bold_label_check_case(folder: Path) -> None:
    _write(folder, {PLAN: BOLD_STEPS})
    code, out = _run(folder, "check", PLAN)
    texts = [text for _, text in _problems(out)]
    assert "no target for Step 2d" in texts, f"check finds no 'no target for Step 2d': {out}"
    for label in ("Step 2a", "Step 2c"):
        assert f"no target for {label}" not in texts, \
            f"check takes the bold label '**{label}**' at the start of a line as no heading: {out}"
    assert code == 1, f"check exits {code}, wants 1"


def side_file_case(folder: Path) -> None:
    _write(folder, {PLAN: TEXTS_PLAN, SIDE: TEXTS_SIDE})
    code, out = _run(folder, "renumber", PLAN)
    _same(folder, SIDE, TEXTS_SIDE_AFTER,
          "renumber gives the side-file sections 9a.1 and 9a.3 the labels 3a.1 and 3a.2")
    _same(folder, PLAN, TEXTS_PLAN_AFTER, "renumber changes 'section 9a.1' of the plan to 'section 3a.1'")
    assert _changed(out, "9a.1", "3a.1") and _changed(out, "9a.3", "3a.2"), \
        f"renumber prints no '9a.1 -> 3a.1' and '9a.3 -> 3a.2' lines: {out}"
    assert _last(out) == "4 labels changed", f"renumber last line is {_last(out)!r}, wants '4 labels changed'"
    assert code == 0, f"renumber exits {code}, wants 0"


def bare_number_case(folder: Path) -> None:
    before = """
        # T1: demo

        ## Staging

        ### Stage 1 — T1: base

        **Green:** the base test passes.

        ### Stage 3 — T1: reader

        **Green:** Step 3a passes.

        #### Step 3a — T1: read

        1. Read the file
        2. Check the file
        3. Write the log

        **Check:** step 3 of Step 5a writes the log.

        ### Stage 5 — T1: writer

        **Green:** Step 5a passes.

        #### Step 5a — T1: write

        1. Write the file

        **Check:** the writer test passes. Run Step 5.
        """
    _write(folder, {PLAN: before})
    code, out = _run(folder, "renumber", PLAN)
    after = (before.replace("Stage 3", "Stage 2").replace("Step 3a", "Step 2a")
             .replace("Stage 5", "Stage 3").replace("Step 5a", "Step 3a"))
    _same(folder, PLAN, after,
          "renumber keeps 'step 3' of 'step 3 of Step 5a' and 'Step 5.' with no letter, and moves the labels")
    assert _last(out) == "4 labels changed", f"renumber last line is {_last(out)!r}, wants '4 labels changed'"
    assert code == 0, f"renumber exits {code}, wants 0"


def question_case(folder: Path) -> None:
    _write(folder, {PLAN: """
        # T1: demo

        ## Staging

        ### Stage 1 — T1: base

        **Green:** the base test passes, as Question 3 and Questions 3 and 4 decide.

        1. Add the base
        2. Add the test

        ## Questions

        1. **Scope** — one token or two? The plan has two tokens.
        3. **Prices** — hide each price? The plan hides each price. See Question 4.
        4. **Feed** — keep the feed? The plan keeps it.
        """})
    code, out = _run(folder, "renumber", PLAN)
    _same(folder, PLAN, """
        # T1: demo

        ## Staging

        ### Stage 1 — T1: base

        **Green:** the base test passes, as Question 2 and Questions 2 and 3 decide.

        1. Add the base
        2. Add the test

        ## Questions

        1. **Scope** — one token or two? The plan has two tokens.
        2. **Prices** — hide each price? The plan hides each price. See Question 3.
        3. **Feed** — keep the feed? The plan keeps it.
        """, "renumber gives the questions 1, 3, 4 the numbers 1, 2, 3, and each reference follows")
    assert _changed(out, "Question 3", "Question 2") and _changed(out, "Question 4", "Question 3"), \
        f"renumber prints no '3 -> 2' and '4 -> 3' question lines: {out}"
    assert _last(out) == "2 labels changed", f"renumber last line is {_last(out)!r}, wants '2 labels changed'"
    assert code == 0, f"renumber exits {code}, wants 0"


def fence_case(folder: Path) -> None:
    before = """
        # T1: demo

        ## Staging

        ### Stage 1 — T1: base

        **Green:** the base test passes.

        ### Stage 3 — T1: tool

        **Green:** the Stage 3 test passes.

        ```sh
        echo "Stage 3"
        ```
        """
    _write(folder, {PLAN: before})
    code, out = _run(folder, "renumber", PLAN)
    after = before.replace("### Stage 3", "### Stage 2").replace("the Stage 3 test", "the Stage 2 test")
    _same(folder, PLAN, after, "renumber changes no text inside a fenced code block, and each reference outside it")
    fenced = _line_of(before, 'echo "Stage 3"')
    assert any(line.startswith("skipped: ") and line.rstrip().endswith(f"{PLAN}:{fenced}") for line in out), \
        f"renumber prints no 'skipped: <file>:{fenced}' line for the reference in the fence: {out}"
    assert code == 0, f"renumber exits {code}, wants 0"


def range_case(folder: Path) -> None:
    before = """
        # T1: demo

        ## Staging

        ### Stage 1 — T1: base

        **Green:** Stages 1 to 2 keep the base.

        ### Stage 2 — T1: reader

        **Green:** the reader test passes.

        ### Stage 9 — T1: writer

        **Green:** Stages 2 to 9 pass.
        """
    _write(folder, {PLAN: before})
    code, out = _run(folder, "renumber", PLAN)
    _same(folder, PLAN, before.replace("Stage 9", "Stage 3").replace("2 to 9", "2 to 3"),
          "renumber keeps the two ends of the range 'Stages 2 to 9', and changes the end that moves")
    ranges = [line for line in out if line.startswith("range: ")]
    changed = _line_of(before, "Stages 2 to 9")
    assert len(ranges) == 1 and ranges[0].rstrip().endswith(f"{PLAN}:{changed}"), \
        f"renumber prints {ranges}, wants one 'range: <file>:{changed}' line for the range that it changes"
    assert code == 0, f"renumber exits {code}, wants 0"


def second_run_case(folder: Path) -> None:
    _write(folder, {PLAN: STAGES, SIDE: TEXTS_SIDE.replace("9a", "3a")})
    _run(folder, "renumber", PLAN)
    first = {name: (folder / name).read_text(encoding="utf-8") for name in (PLAN, SIDE)}
    code, out = _run(folder, "renumber", PLAN)
    assert _last(out) == "0 labels changed", \
        f"a second renumber prints the last line {_last(out)!r}, wants '0 labels changed'"
    assert not any(" -> " in line for line in out), f"a second renumber changes a label: {out}"
    for name, text in first.items():
        assert (folder / name).read_text(encoding="utf-8") == text, f"a second renumber changes {name}"
    assert code == 0, f"renumber exits {code}, wants 0"


def dry_run_case(folder: Path) -> None:
    _write(folder, {PLAN: TEXTS_PLAN, SIDE: TEXTS_SIDE})
    code, out = _run(folder, "renumber", PLAN, "--dry-run")
    _same(folder, PLAN, TEXTS_PLAN, "renumber --dry-run writes no plan")
    _same(folder, SIDE, TEXTS_SIDE, "renumber --dry-run writes no side file")
    assert _changed(out, "Stage 9", "Stage 3") and _changed(out, "9a.3", "3a.2"), \
        f"renumber --dry-run prints no '9 -> 3' and '9a.3 -> 3a.2' lines: {out}"
    assert _last(out) == "4 labels changed", \
        f"renumber --dry-run last line is {_last(out)!r}, wants '4 labels changed'"
    assert code == 0, f"renumber --dry-run exits {code}, wants 0"


def duplicate_renumber_case(folder: Path) -> None:
    before = """
        # T1: demo

        ## Staging

        ### Stage 1 — T1: base

        **Green:** Stage 3 passes.

        ### Stage 3 — T1: reader

        **Green:** Step 3a passes.

        #### Step 3a — T1: read

        **Check:** the reader test passes.

        ### Stage 3 — T1: writer

        **Green:** the writer test passes.
        """
    _write(folder, {PLAN: before, SIDE: TEXTS_SIDE.replace("9a", "3a")})
    code, out, err = _run_all(folder, "renumber", PLAN)
    _same(folder, PLAN, before, "renumber writes no plan when two headings have one label")
    _same(folder, SIDE, TEXTS_SIDE.replace("9a", "3a"), "renumber writes no side file when two headings have one label")
    assert code != 0, f"renumber exits 0 when two headings have the label 'Stage 3', wants a failure: {out}"
    assert "Stage 3" in "\n".join(out) + err, \
        f"renumber fails with no message that names the label 'Stage 3' of the two headings: {out} {err!r}"


GOOD = """
    # T1: demo

    ## Staging

    ### Stage 1 — T1: reader and writer

    **Result:** the tool reads and writes.

    **Green:** each check of Steps 1a to 1c passes.

    #### Step 1a — T1: read

    1. Add the header of section 1a.1

    **Check:** the reader test passes.

    #### Step 1b — T1: write

    1. Write one token
    [default; other: two tokens]

    **Check:** the writer test passes.

    #### Step 1c — T1: log

    A `[default` marker stays until the user decides.

    ```text
    a line with [default inside
    ```

    **Check:** the log test passes.

    ### Stage 2 — T1: viewer

    **Green:** the viewer test passes.

    ## Verification

    | Check | Pattern | Applies to |
    |---|---|---|
    | Each step works | exit 0 | Steps 1a to 1c |
    | The viewer works | exit 0 | Stage 2 |
    """
GOOD_SIDE = """
    # T1: the texts

    ## Step 1a — T1: read

    ### 1a.1 `reader.py`, the header

    The header.
    """


def check_good_case(folder: Path) -> None:
    _write(folder, {PLAN: GOOD, SIDE: GOOD_SIDE})
    code, out = _run(folder, "check", PLAN)
    assert not _problems(out), f"check finds a problem in a good plan with one marker and one side file: {out}"
    assert _last(out) == "0 problems", f"check last line is {_last(out)!r}, wants '0 problems'"
    assert "defaults: 1" in [line.strip() for line in out], \
        f"check prints no 'defaults: 1' for one marker outside code font and fences: {out}"
    assert "questions: 0" in [line.strip() for line in out], f"check prints no 'questions: 0': {out}"
    assert code == 0, f"check exits {code} for a good plan, wants 0"


def check_faults_case(folder: Path) -> None:
    bad = """
        # T1: demo

        ## Staging

        ### Stage 1 — T1: reader and writer

        **Green:** each check of Steps 1a and 1b passes.

        #### Step 1a — T1: read

        **Check:** the reader test passes.

        #### Step 1b — T1: write

        **Check:** the writer test passes.

        ### Stage 2 — T1: viewer

        Use one token. [default; other: two tokens]

        [default]

        ### Stage 2 — T1: feed

        The feed follows Step 4a.

        <!--
        Fill this section.
        -->

        TODO: add the feed test.

        ## Verification

        | Check | Pattern | Applies to |
        |---|---|---|
        | The reader works | exit 0 | Step 1a |
        """
    _write(folder, {PLAN: bad})
    code, out = _run(folder, "check", PLAN)
    found = _problems(out)
    wants = [
        ("no target for Step 4a", {_line_of(bad, "follows Step 4a")}),
        ("Stage 2 is there twice", {_line_of(bad, "Stage 2 — T1: viewer"), _line_of(bad, "Stage 2 — T1: feed")}),
        ("no Verification row for Step 1b", {_line_of(bad, "Step 1b — "), _line_of(bad, "writer test passes")}),
        ("a default marker with no other choice", {_line_of(bad, "[default]")}),
        ("a default marker inside a line", {_line_of(bad, "Use one token.")}),
        ("template comment", {_line_of(bad, "<!--")}),
        ("TODO", {_line_of(bad, "TODO")}),
    ]
    for text, lines in wants:
        assert any(t == text and n in lines for n, t in found), \
            f"check prints no 'problem: <file>:{sorted(lines)}: {text}' line: {out}"
    assert len(found) == len(wants), f"check prints {len(found)} problem lines, wants one for each fault: {out}"
    assert _last(out) == "7 problems", f"check last line is {_last(out)!r}, wants '7 problems'"
    assert code == 1, f"check exits {code} for a plan with faults, wants 1"


def check_approved_case(folder: Path) -> None:
    good = GOOD.replace("[default; other: two tokens]", '[approved: "yes, one token"]')
    _write(folder, {PLAN: good, SIDE: GOOD_SIDE})
    code, out = _run(folder, "check", PLAN)
    assert not _problems(out), f"check finds a problem in a plan with one good approved marker: {out}"
    assert "defaults: 0" in [line.strip() for line in out], f"check counts an approved marker as a default: {out}"
    assert code == 0, f"check exits {code} for a plan with one good approved marker, wants 0"
    fault = 'an approved marker that is not [approved: "<words>"] alone on a line'
    bad_forms = ["[approved]", "[approved: yes]", '[approved: ""]', '[approved; other: "yes"]', '[approved: "yes"',
                 '[approved: "yes"] is in a line']
    for number, form in enumerate(bad_forms):
        case_folder = folder / f"bad{number}"
        case_folder.mkdir()
        _write(case_folder, {PLAN: good.replace('[approved: "yes, one token"]', form), SIDE: GOOD_SIDE})
        code, out = _run(case_folder, "check", PLAN)
        marker = form.removesuffix(" is in a line")
        assert _problems(out) == [(_line_of(good, "[approved"), f"{fault}: {marker}")], \
            f"check prints no one problem line that names {marker!r} for the line {form!r}: {out}"
        assert code == 1, f"check exits {code} for the line {form!r}, wants 1"


def check_targets_case(folder: Path) -> None:
    plan = """
        # T1: demo

        ## Staging

        ### Stage 1 — T1: base

        **Green:** the base test passes.

        #### Step 1a — T1: read

        1. Add the text of section 1a.1 and section 1a.4

        **Check:** the reader test passes, before Step 1c and Stage 7.

        ## Verification

        | Check | Pattern | Applies to |
        |---|---|---|
        | The reader works | exit 0 | Step 1a |

        ## Questions

        1. **Scope** — one file or two? The plan has one file.
        2. **Feed** — keep the feed? The plan keeps it. See Question 3 and Question 1.
        """
    _write(folder, {PLAN: plan, SIDE: GOOD_SIDE})
    code, out = _run(folder, "check", PLAN)
    found = _problems(out)
    wants = [
        (r"no target for (?:section )?1a\.4", _line_of(plan, "section 1a.4")),
        (r"no target for Step 1c", _line_of(plan, "before Step 1c")),
        (r"no target for Stage 7", _line_of(plan, "before Step 1c")),
        (r"no target for Question 3", _line_of(plan, "See Question 3")),
    ]
    for pattern, line in wants:
        assert any(n == line and re.fullmatch(pattern, t) for n, t in found), \
            f"check prints no 'problem: <file>:{line}: {pattern}' line: {out}"
    assert len(found) == len(wants), f"check prints {len(found)} problem lines, wants {len(wants)}: {out}"
    assert "questions: 2" in [line.strip() for line in out], f"check prints no 'questions: 2': {out}"
    assert _last(out) == "4 problems", f"check last line is {_last(out)!r}, wants '4 problems'"
    assert code == 1, f"check exits {code}, wants 1"


def check_wrapped_code_case(folder: Path) -> None:
    _write(folder, {PLAN: """
        # T1: demo

        ## Staging

        ### Stage 1 — T1: base

        **Green:** run `grep -c "\\[default"
        file.md` and read it.

        ## Verification

        | Check | Pattern | Applies to |
        |---|---|---|
        | The base works | exit 0 | Stage 1 |
        """})
    code, out = _run(folder, "check", PLAN)
    assert not _problems(out), f"check finds a marker fault in a code font that wraps over a line end: {out}"
    assert "defaults: 0" in [line.strip() for line in out], f"check prints no 'defaults: 0': {out}"
    assert code == 0, f"check exits {code}, wants 0"


# Each stage of a tiger team plan: its number, its heading text, and its four lines. A missing key is a missing line.
FOUR_LINES = (("depends", "Depends on"), ("team", "Tiger team"), ("touches", "Touches"), ("sync", "Sync"))
TRIP = [
    {"n": 1, "title": "T1: the server returns a role", "depends": "none", "team": "api", "touches": "`server/**`"},
    {"n": 2, "title": "T2: the page hides the prices", "depends": "none", "team": "web",
     "touches": "`web/**`, `docs/viewer.md`"},
    {"n": 3, "title": "T1: the server checks the role", "depends": "none", "team": "api",
     "touches": "`server/check.py`"},
    {"n": 4, "title": "Sync: the tiger teams `api` and `web` merge", "depends": "Stages 1, 2, and 3",
     "sync": "api, web"},
    {"n": 5, "title": "T3: the docs show the viewer link", "depends": "Stage 4",
     "touches": "`docs/viewer.md`, `server/**`"},
]
TRIP_TREE = [
    "|\\",
    "* |  1  api   T1: the server returns a role",
    "| *  2  web   T2: the page hides the prices",
    "* |  3  api   T1: the server checks the role",
    "|/",
    "*    4  sync  Sync: the tiger teams `api` and `web` merge",
    "*    5        T3: the docs show the viewer link",
]
# Two groups after two main-line stages. The tiger team `feed` has the first column, because its first stage is first.
TWO_GROUPS = [
    {"n": 1, "title": "T1: the server stores the trips", "depends": "none"},
    {"n": 2, "title": "T1: the server returns a role", "depends": "Stage 1"},
    {"n": 3, "title": "T2: the server checks the role", "depends": "Stage 2", "team": "api",
     "touches": "`server/**`"},
    {"n": 4, "title": "T2: the page hides the prices", "depends": "Stage 2", "team": "web", "touches": "`web/**`"},
    {"n": 5, "title": "Sync: the tiger teams `api` and `web` merge", "depends": "Stages 3 and 4", "sync": "api, web"},
    {"n": 6, "title": "T2: the feed hides the prices", "depends": "Stage 4", "team": "feed",
     "touches": "`web/**`, `feed/**`"},
    {"n": 7, "title": "T3: the docs show the viewer link", "depends": "Stage 3", "team": "docs",
     "touches": "`docs/**`, `server/**`"},
    {"n": 8, "title": "T1: the feed shows the role", "depends": "none", "team": "feed", "touches": "`feed/role.js`"},
    {"n": 9, "title": "T3: the docs show the price rules", "depends": "none", "team": "docs",
     "touches": "`docs/rules.md`"},
    {"n": 10, "title": "Sync: the tiger teams `docs` and `feed` merge", "depends": "Stages 6, 7, 8, and 9",
     "sync": "docs, feed"},
]
TWO_GROUPS_TREE = [
    "*     1        T1: the server stores the trips",
    "*     2        T1: the server returns a role",
    "|\\",
    "* |   3  api   T2: the server checks the role",
    "| *   4  web   T2: the page hides the prices",
    "|/",
    "*     5  sync  Sync: the tiger teams `api` and `web` merge",
    "|\\",
    "* |   6  feed  T2: the feed hides the prices",
    "| *   7  docs  T3: the docs show the viewer link",
    "* |   8  feed  T1: the feed shows the role",
    "| *   9  docs  T3: the docs show the price rules",
    "|/",
    "*    10  sync  Sync: the tiger teams `docs` and `feed` merge",
]
# A group of 3 tiger teams draws 3 columns. The group of 2 after it keeps 2 columns, in a first column of width 5.
THREE = [
    {"n": 1, "title": "T1: the server returns a role", "depends": "none", "team": "api", "touches": "`server/**`"},
    {"n": 2, "title": "T2: the page hides the prices", "depends": "none", "team": "web", "touches": "`web/**`"},
    {"n": 3, "title": "T3: the help page shows the roles", "depends": "none", "team": "docs",
     "touches": "`help/**`"},
    {"n": 4, "title": "Sync: the tiger teams `api`, `web`, and `docs` merge", "depends": "Stages 1, 2, and 3",
     "sync": "api, web, docs"},
]
THREE_TREE = [
    "|\\ \\",
    "* | |  1  api   T1: the server returns a role",
    "| * |  2  web   T2: the page hides the prices",
    "| | *  3  docs  T3: the help page shows the roles",
    "|/ /",
    "*      4  sync  Sync: the tiger teams `api`, `web`, and `docs` merge",
]
THEN_TWO = [
    {"n": 5, "title": "T1: the server checks the role", "depends": "Stage 4", "team": "api",
     "touches": "`server/check.py`"},
    {"n": 6, "title": "T2: the feed hides the prices", "depends": "Stage 4", "team": "web",
     "touches": "`web/feed.js`"},
    {"n": 7, "title": "Sync: the tiger teams `api` and `web` merge", "depends": "Stages 5 and 6", "sync": "api, web"},
]
THEN_TWO_TREE = [
    "|\\",
    "* |    5  api   T1: the server checks the role",
    "| *    6  web   T2: the feed hides the prices",
    "|/",
    "*      7  sync  Sync: the tiger teams `api` and `web` merge",
]
GROUP_NAMES = ["api", "web", "docs", "feed", "mail"]
TREE_FAULT = "the execution tree is not the tree of the stages. Run plan_tool.py tree"
MAIN_LINE_PLAN = """
    # T1: demo

    ## Staging

    **Execution tree:**

    ```text
    *  1  Stage 3 builds on it
    ```

    ### Stage 1 — T1: base

    **Result:** the base works.

    - **Depends on:** none

    1. Add the base

    **Green:** the base test passes.

    ### Stage 3 — T1: reader

    **Result:** the reader works.

    - **Depends on:** Stage 1

    1. Add the reader

    **Green:** the reader test passes.

    ## Verification

    | Check | Pattern | Applies to |
    |---|---|---|
    | Each stage works | exit 0 | Stages 1 and 3 |
    """


def _teams_plan(stages: list[dict], tree: list[str] | None) -> str:
    """The text of a plan with `stages`. Staging holds the execution tree `tree`, when it is not None."""
    lines = ["# T2: trips", "", "## Staging", ""]
    if tree is not None:
        lines += ["**Execution tree:**", "", "```text", *tree, "```", ""]
    for stage in stages:
        lines += [f"### Stage {stage['n']} — {stage['title']}", "", "**Result:** the change works.", ""]
        four = [f"- **{name}:** {stage[key]}" for key, name in FOUR_LINES if key in stage]
        lines += four + [""] if four else []
        # A sync stage builds nothing.
        lines += [] if "sync" in stage else ["1. Build the change", ""]
        lines += ["**Green:** the test passes.", ""]
    lines += ["## Verification", "", "| Check | Pattern | Applies to |", "|---|---|---|",
              f"| Each stage works | exit 0 | Stages {stages[0]['n']} to {stages[-1]['n']} |"]
    return "\n".join(lines) + "\n"


def _with(stages: list[dict], label: int, **changes: str | int | None) -> list[dict]:
    """A copy of `stages` with the changes to the stage `label`. A change to None removes the line."""
    out = []
    for stage in stages:
        stage = dict(stage)
        if stage["n"] == label:
            stage.update(changes)
            stage = {key: value for key, value in stage.items() if value is not None}
        out.append(stage)
    return out


def _put(folder: Path, text: str) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / PLAN).write_text(text, encoding="utf-8")
    return folder / PLAN


def _span(text: str, n: int) -> set[int]:
    """The line numbers of the section of Stage `n`: from its heading to the line before the next heading."""
    lines = text.splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith(f"### Stage {n} "))
    end = next((i for i in range(start + 1, len(lines)) if re.match(r"#{1,3} ", lines[i])), len(lines))
    return set(range(start + 1, end + 1))


def _row_line(text: str, row: str) -> int:
    return next(n for n, line in enumerate(text.splitlines(), start=1) if line.rstrip() == row)


def _faults(folder: Path, text: str, wants: list[tuple[str, set[int] | None, int]]) -> list[tuple[int, str]]:
    """Run check on `text`. Each want is (pattern, lines, most): each pattern matches 1 to `most` problems.

    Each match is at one of `lines`, or at any line when `lines` is None. Each problem matches a want.
    """
    _put(folder, text)
    code, out = _run(folder, "check", PLAN)
    found = _problems(out)
    for pattern, lines, most in wants:
        hits = [(n, t) for n, t in found if re.fullmatch(pattern, t)]
        shown = re.sub(r"\\(.)", r"\1", pattern)
        assert hits, f"check prints no 'problem: <file>:<line>: {shown}' line: {out}"
        assert len(hits) <= most, f"check prints {len(hits)} '{shown}' lines, wants at most {most}: {out}"
        assert lines is None or all(n in lines for n, _ in hits), \
            f"check prints '{shown}' at lines {[n for n, _ in hits]}, wants lines in {sorted(lines)}: {out}"
    other = [(n, t) for n, t in found if not any(re.fullmatch(p, t) for p, _, _ in wants)]
    assert not other, f"check prints problems that the plan does not have: {other}"
    assert _last(out) == f"{len(found)} problems", f"check last line is {_last(out)!r}, wants '{len(found)} problems'"
    assert code == 1, f"check exits {code} for a plan with faults, wants 1"
    return found


def _check_clean(folder: Path, behaviour: str) -> None:
    code, out = _run(folder, "check", PLAN)
    assert not _problems(out) and _last(out) == "0 problems", f"check on {behaviour}: {out}"
    assert code == 0, f"check exits {code} on {behaviour}, wants 0"


def _tree_dry_run(folder: Path, text: str, rows: list[str], behaviour: str) -> None:
    path = _put(folder, text)
    code, out, err = _run_all(folder, "tree", PLAN, "--dry-run")
    assert code == 0, f"tree --dry-run exits {code} on {behaviour}, wants 0: {err.strip()!r}"
    got = [line for line in out if line.strip()]
    for number, (line, want) in enumerate(zip(got, rows), start=1):
        assert line == want, f"tree --dry-run on {behaviour}: row {number} is {line!r}, wants {want!r}"
    assert len(got) == len(rows), f"tree --dry-run on {behaviour} prints {len(got)} rows, wants {len(rows)}: {out}"
    assert path.read_text(encoding="utf-8") == text, f"tree --dry-run changes the plan of {behaviour}"


def team_good_case(folder: Path) -> None:
    text = _teams_plan(TRIP, TRIP_TREE)
    _tree_dry_run(folder, text, TRIP_TREE, "a plan with the tiger teams api and web and a sync stage")
    _check_clean(folder, "a good plan with two tiger teams, a sync stage, and its tree finds a problem")
    _put(folder, _teams_plan(TRIP, [row + "  " for row in TRIP_TREE]))
    _check_clean(folder, "a good tree with spaces at the end of each row finds a problem")


def tree_two_groups_case(folder: Path) -> None:
    text = _teams_plan(TWO_GROUPS, TWO_GROUPS_TREE)
    _tree_dry_run(folder, text, TWO_GROUPS_TREE, "a plan with 10 stages and two groups")
    _check_clean(folder, "a good plan with two groups, which depend on and touch the same paths, finds a problem")


def tree_write_case(folder: Path) -> None:
    want = _teams_plan(TRIP, TRIP_TREE)
    for name, stale in (("stale", TRIP_TREE[:3] + ["| *  9  web   T2: an old row"]), ("empty", [])):
        _tree_dry_run(folder / name, _teams_plan(TRIP, stale), TRIP_TREE, f"a plan with a {name} tree")
        path = folder / name / PLAN
        code, _, err = _run_all(folder / name, "tree", PLAN)
        assert code == 0, f"tree exits {code} on a plan with a {name} tree, wants 0: {err.strip()!r}"
        _same(folder / name, PLAN, want, f"tree writes the tree of the stages in the {name} fence of Staging")
        heads = path.read_text(encoding="utf-8").count("**Execution tree:**")
        assert heads == 1, f"tree leaves {heads} 'Execution tree:' lines in the plan with a {name} tree, wants 1"


def tree_refuses_case(folder: Path) -> None:
    # Each plan, and the reason that tree gives when it refuses it.
    plans = {
        "a stage with no Depends on line": (_teams_plan(_with(TRIP, 3, depends=None), TRIP_TREE[:2]),
                                            "the stage lines have 1 problems. Run plan_tool.py check. No file changed"),
        "a plan with no Tiger team line": (_plan(MAIN_LINE_PLAN), "the plan has no Tiger team line. No file changed"),
        "a plan with no Execution tree line": (_teams_plan(TRIP, None),
                                               "Staging has no execution tree. No file changed"),
    }
    for number, (behaviour, (text, reason)) in enumerate(plans.items()):
        path = _put(folder / str(number), text)
        code, out, err = _run_all(folder / str(number), "tree", PLAN)
        assert code == 1, f"tree exits {code} on {behaviour}, wants 1: {err.strip()!r}"
        printed = [line.strip() for line in out + err.splitlines()]
        assert any(line.startswith("plan_tool: ") for line in printed), \
            f"tree prints no 'plan_tool: <text>' line on {behaviour}: {out} {err!r}"
        assert f"plan_tool: {reason}" in printed, \
            f"tree prints no 'plan_tool: {reason}' line on {behaviour}: {out} {err!r}"
        assert path.read_text(encoding="utf-8") == text, f"tree changes the plan on {behaviour}"


def tree_long_row_case(folder: Path) -> None:
    long = "T2: the page hides the price, the fee, and the tax of each trip from each viewer and each guest"
    exact = "T1: the server checks the role of each link before it gets an edit"
    stages = _with(_with(TRIP, 2, title=long), 3, title=exact)
    rows = list(TRIP_TREE)
    rows[2] = ("| *  2  web   " + long)[:77] + "..."
    rows[3] = "* |  3  api   " + exact
    assert len(rows[3]) == 80, f"the row of Stage 3 has {len(rows[3])} characters, wants 80 with no cut"
    _tree_dry_run(folder, _teams_plan(stages, rows), rows, "a plan with a row of 80 characters and a longer row")
    _check_clean(folder, "a plan whose tree cuts a long row to 80 characters finds a problem")


def _long_fence(text: str) -> str:
    """`text` with a fence of 4 backticks around the execution tree. A row `INNER` becomes a line of 3 backticks."""
    lines = ["`" + line if line in ("```text", "```") else line for line in text.split("\n")]
    return "\n".join("```" if line == "INNER" else line for line in lines)


def tree_long_fence_case(folder: Path) -> None:
    # A line of 3 backticks does not close a fence of 4 backticks, so it is a row of the tree.
    stale = _long_fence(_teams_plan(TRIP, TRIP_TREE[:3] + ["INNER", "| *  9  web   T2: an old row"]))
    path = _put(folder / "write", stale)
    code, _, err = _run_all(folder / "write", "tree", PLAN)
    assert code == 0, f"tree exits {code} on a tree in a fence of 4 backticks, wants 0: {err.strip()!r}"
    _same(folder / "write", PLAN, _long_fence(_teams_plan(TRIP, TRIP_TREE)),
          "tree writes all the fence of 4 backticks, past a line of 3 backticks")
    closes = path.read_text(encoding="utf-8").splitlines().count("````")
    assert closes == 1, f"tree leaves {closes} '````' lines in the plan, wants 1"
    _check_clean(folder / "write", "a plan after tree writes a fence of 4 backticks finds a problem")
    text = _long_fence(_teams_plan(TRIP, TRIP_TREE + ["INNER"]))
    _faults(folder / "check", text, [(re.escape(TREE_FAULT), {_row_line(text, "```")}, 1)])


def renumber_tree_case(folder: Path) -> None:
    link = "T3: the docs show the link of Stage 4"
    gone = _with(_with(TRIP[1:], 4, depends="Stages 2 and 3"), 5, title=link)
    stale = TRIP_TREE[:-1] + ["*    5        " + link]
    _put(folder, _teams_plan(gone, stale))
    code, out = _run(folder, "renumber", PLAN)
    after = [dict(stage, n=stage["n"] - 1) for stage in gone]
    after = _with(_with(after, 3, depends="Stages 1 and 2"), 4, depends="Stage 3",
                  title="T3: the docs show the link of Stage 3")
    tree = ["|\\", "* |  1  web   T2: the page hides the prices", "| *  2  api   T1: the server checks the role",
            "|/", "*    3  sync  Sync: the tiger teams `api` and `web` merge",
            "*    4        T3: the docs show the link of Stage 3"]
    _same(folder, PLAN, _teams_plan(after, tree),
          "renumber after Stage 1 of the api tiger team is gone draws the tree again with the new numbers")
    assert not any(line.startswith("skipped: ") for line in out), f"renumber prints a 'skipped:' line for a row: {out}"
    assert code == 0, f"renumber exits {code}, wants 0"
    _check_clean(folder, "a plan after renumber draws its tree again finds a problem")
    # A plan with no Tiger team line keeps its fence, and a plan with no Execution tree line gets no tree.
    _put(folder / "main", _plan(MAIN_LINE_PLAN))
    code, out = _run(folder / "main", "renumber", PLAN)
    assert code == 0, f"renumber exits {code} on a plan with no Tiger team line, wants 0"
    _same(folder / "main", PLAN, MAIN_LINE_PLAN.replace("### Stage 3", "### Stage 2").replace("1 and 3", "1 and 2"),
          "renumber on a plan with no Tiger team line changes no text in the fence after 'Execution tree:'")
    fenced = _line_of(MAIN_LINE_PLAN, "Stage 3 builds on it")
    assert any(line.rstrip().endswith(f"{PLAN}:{fenced}") for line in out if line.startswith("skipped: ")), \
        f"renumber on a plan with no Tiger team line prints no 'skipped: <file>:{fenced}' line: {out}"
    _put(folder / "bare", _teams_plan(_with(TRIP, 5, n=7), None))
    code, _ = _run(folder / "bare", "renumber", PLAN)
    assert code == 0, f"renumber exits {code} on a plan with no Execution tree line, wants 0"
    _same(folder / "bare", PLAN, _teams_plan(TRIP, None),
          "renumber on a plan with no Execution tree line adds no tree")


def depends_missing_case(folder: Path) -> None:
    text = _teams_plan(_with(TRIP, 3, depends=None), TRIP_TREE)
    _faults(folder, text, [(re.escape("Stage 3 has no Depends on line"), _span(text, 3), 1)])
    # A plan with Tiger team lines and no Depends on line in any stage is not an older plan.
    bare = [{key: value for key, value in stage.items() if key != "depends"} for stage in TRIP]
    _faults(folder / "bare", _teams_plan(bare, TRIP_TREE), [(r"Stage \d has no Depends on line", None, 5)])


def depends_later_case(folder: Path) -> None:
    text = _teams_plan(_with(_with(TRIP, 1, depends="Stage 4"), 5, depends="Stages 4 and 5"), TRIP_TREE)
    _faults(folder, text, [
        (re.escape("Stage 1 depends on Stage 4, which is not an earlier stage"), _span(text, 1), 1),
        (re.escape("Stage 5 depends on Stage 5, which is not an earlier stage"), _span(text, 5), 1),
    ])


def depends_same_time_case(folder: Path) -> None:
    text = _teams_plan(_with(TRIP, 3, depends="Stage 2"), TRIP_TREE)
    _faults(folder, text, [(re.escape("Stage 3 depends on Stage 2 of the tiger team web, which runs at the same time"),
                            _span(text, 3), 1)])
    own = _teams_plan(_with(TRIP, 3, depends="Stage 1"), TRIP_TREE)
    _faults(folder / "own", own,
            [(re.escape("Stage 3 depends on Stage 1 of its own tiger team api, which builds in number order"),
              _span(own, 3), 1)])


def touches_missing_case(folder: Path) -> None:
    text = _teams_plan(_with(TRIP, 2, touches=None), TRIP_TREE)
    _faults(folder, text, [(re.escape("Stage 2 is in a tiger team and has no Touches line"), _span(text, 2), 1)])


def touches_overlap_case(folder: Path) -> None:
    stages = _with(_with(TRIP, 2, touches="`web/**`, `docs/viewer.md`, `server/role.py`"), 3,
                   touches="`server/check.py`, `docs/viewer.md`")
    text = _teams_plan(stages, TRIP_TREE)
    same = r"Stage ({a} and Stage {b}|{b} and Stage {a}) run at the same time, and both touch `?{path}`?"
    _faults(folder, text, [
        (same.format(a=1, b=2, path=r"server/(\*\*|role\.py)"), _span(text, 1) | _span(text, 2), 1),
        (same.format(a=2, b=3, path=r"docs/viewer\.md"), _span(text, 2) | _span(text, 3), 1),
    ])


def main_line_open_case(folder: Path) -> None:
    text = _teams_plan(_with(TRIP, 3, team=None, touches=None), TRIP_TREE)
    _faults(folder, text, [(r"Stage 3 is on the main line while the tiger team (api|web) is open", _span(text, 3), 2)])


def sync_missing_team_case(folder: Path) -> None:
    text = _teams_plan(_with(_with(TRIP, 4, sync="api"), 5, sync="web"), TRIP_TREE)
    _faults(folder, text, [(re.escape("Stage 4 does not sync the open tiger team web"), _span(text, 4), 1)])


def sync_closed_team_case(folder: Path) -> None:
    text = _teams_plan(_with(_with(TRIP, 4, sync="api, web, docs"), 5, sync="web"), TRIP_TREE)
    _faults(folder, text, [
        (re.escape("Stage 4 syncs the tiger team docs, which is not open"), _span(text, 4), 1),
        (re.escape("Stage 5 syncs the tiger team web, which is not open"), _span(text, 5), 1),
    ])


def team_no_sync_case(folder: Path) -> None:
    text = _teams_plan(TRIP[:3], TRIP_TREE[:4])
    _faults(folder, text, [(re.escape(f"the tiger team {name} has no sync stage"), None, 1) for name in ("api", "web")])


def group_three_case(folder: Path) -> None:
    _tree_dry_run(folder, _teams_plan(THREE, THREE_TREE), THREE_TREE, "a plan with a group of 3 tiger teams")
    _check_clean(folder, "a good plan with a group of 3 tiger teams and its tree finds a problem")
    rows = THREE_TREE + THEN_TWO_TREE
    _tree_dry_run(folder / "then", _teams_plan(THREE + THEN_TWO, rows), rows,
                  "a plan with a group of 3 tiger teams and then a group of 2")
    _check_clean(folder / "then", "a good plan with a group of 3 and then a group of 2 finds a problem")


def group_four_case(folder: Path) -> None:
    for count in (4, 5):
        names = GROUP_NAMES[:count]
        stages = [{"n": n, "title": f"T1: the {name} part works", "depends": "none", "team": name,
                   "touches": f"`{name}/**`"} for n, name in enumerate(names, start=1)]
        stages.append({"n": count + 1, "title": "Sync: the tiger teams merge",
                       "depends": "Stages " + ", ".join(str(n) for n in range(1, count)) + f", and {count}",
                       "sync": ", ".join(names)})
        text = _teams_plan(stages, THREE_TREE)
        fault = (rf"the group of the tiger team ({'|'.join(names)}) has {count} tiger teams\. "
                 r"A group has 2 or 3 tiger teams")
        _faults(folder / str(count), text, [(fault, None, count)])
        path = _put(folder / str(count), text)
        code, out, err = _run_all(folder / str(count), "tree", PLAN)
        assert code == 1, f"tree exits {code} on a group of {count} tiger teams, wants 1: {err.strip()!r}"
        printed = [line.strip() for line in out + err.splitlines()]
        assert any(re.fullmatch(r"plan_tool: the stage lines have \d+ problems\. Run plan_tool\.py check\. "
                                r"No file changed", line) for line in printed), \
            f"tree prints no 'plan_tool: the stage lines have <N> problems' line on a group of {count}: {out} {err!r}"
        assert path.read_text(encoding="utf-8") == text, f"tree writes a tree in a plan with a group of {count}"


def group_one_case(folder: Path) -> None:
    stages = [TRIP[0], dict(TRIP[2], n=2),
              {"n": 3, "title": "Sync: the tiger team `api` merges", "depends": "Stages 1 and 2", "sync": "api"}]
    text = _teams_plan(stages, ["|\\", "* |  1  api   T1: the server returns a role"])
    _faults(folder, text,
            [(r"the group of the tiger team api has 1 tiger teams?\. A group has 2 or 3 tiger teams", None, 1)])


def tree_missing_case(folder: Path) -> None:
    _faults(folder, _teams_plan(TRIP, None), [(re.escape("Staging has no execution tree"), None, 1)])
    _put(folder / "main", _plan(MAIN_LINE_PLAN).replace("**Execution tree:**", "The order:"))
    _check_clean(folder / "main",
                 "a plan with Depends on lines and no Tiger team line, and so no tree, finds a problem")


def tree_wrong_team_case(folder: Path) -> None:
    wrong = "| *  2  api   T2: the page hides the prices"
    text = _teams_plan(TRIP, [wrong if row == TRIP_TREE[2] else row for row in TRIP_TREE])
    _faults(folder, text, [(re.escape(TREE_FAULT), {_row_line(text, wrong)}, 1)])


def tree_missing_row_case(folder: Path) -> None:
    text = _teams_plan(TRIP, [row for row in TRIP_TREE if row != TRIP_TREE[3]])
    first, close = _row_line(text, TRIP_TREE[0]), _row_line(text, "```")
    found = _faults(folder, text, [(re.escape(TREE_FAULT), set(range(first, close + 1)), len(TRIP_TREE))])
    lines = [n for n, _ in found]
    assert min(lines) == _row_line(text, "|/"), \
        f"check prints the first tree fault at line {min(lines)}, wants the line of the missing row: {found}"


def _script(folder: Path, stage: str, behaviour: str) -> list[str]:
    """Run `green` on the plan in `folder`, check that it passes, and give the lines of the script that it prints."""
    code, out, err = _run_all(folder, "green", PLAN, stage)
    assert code == 0, f"plan_tool.py green {PLAN} {stage} exits {code} on {behaviour}, wants 0: {err.strip()!r}"
    assert out and out[0] == "set -e", \
        f"plan_tool.py green on {behaviour}: the first line is {out[0] if out else None!r}, wants 'set -e': {out}"
    return [line for line in out if line.strip()]


def _lines(got: list[str], want: list[str], behaviour: str) -> None:
    for number, (line, wanted) in enumerate(zip(got, want), start=1):
        assert line == wanted, f"plan_tool.py green on {behaviour}: line {number} is {line!r}, wants {wanted!r}"
    assert len(got) == len(want), \
        f"plan_tool.py green on {behaviour} prints {len(got)} script lines, wants {len(want)}: {got}"


def _sh(folder: Path, script: list[str], log: list[str]) -> int:
    """Run `script` under sh in `folder`, next to a file `log.txt` with the lines `log`, and give its exit code."""
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "log.txt").write_text("".join(line + "\n" for line in log), encoding="utf-8")
    (folder / "green.sh").write_text("\n".join(script) + "\n", encoding="utf-8")
    done = subprocess.run(["sh", "green.sh"], cwd=folder, stdin=subprocess.DEVNULL, capture_output=True,
                          text=True, timeout=30)
    return done.returncode


def _runs(folder: Path, script: list[str], logs: list[tuple[str, list[str], bool]], behaviour: str) -> None:
    """Run `script` under sh on each log. Each log is (name, lines, passes): the script exits 0 only when it passes."""
    for number, (name, log, passes) in enumerate(logs):
        code = _sh(folder / f"sh{number}", script, log)
        assert (code == 0) == passes, \
            f"the script of {behaviour} exits {code} when {name}, wants {'0' if passes else 'not 0'}: {script}"


# The second line of a text check reads the output that the first line keeps, so `set -e` sees the exit code.
TEXT_CHECK = "printf '%s\\n' \"$green_out\" | grep -qF"


def _text_check(command: str, text: str) -> list[str]:
    """Give the two script lines of the clause `command` prints `text`, for a text with no '."""
    return [f"green_out=$({command})", f"{TEXT_CHECK} -- '{text}'"]


# Each of the four forms, on one line. A text after an empty line, Additional context, and Stage 3 are no Green text.
FORMS_GREEN = ("**Green:** `grep -q apple log.txt`, and `grep -q berry log.txt` passes, and "
               "`grep -q cherry log.txt` exits 0. `grep -c date log.txt` prints 2, and "
               "`grep -c fig log.txt` prints 2 or more, and `cat log.txt` prints `it's $5 ripe`.")
FORMS_PLAN = f"""
    # T1: demo

    ## Staging

    ### Stage 1 — T1: base

    **Green:** the base test passes.

    ### Stage 2 — T1: fruit

    **Result:** the log lists the fruit.

    1. Write the log

    {FORMS_GREEN}

    The check reads the log.

    #### Additional context

    - **Details.** `grep -q kiwi log.txt` passes.

    ### Stage 3 — T1: next

    **Green:** `grep -q lime log.txt` passes.
    """
FRUIT = ["apple", "berry", "cherry", "date", "date", "fig", "fig", "it's $5 ripe"]


def _without(log: list[str], line: str) -> list[str]:
    out = list(log)
    out.remove(line)
    return out


def green_case(folder: Path) -> None:
    _write(folder, {PLAN: FORMS_PLAN})
    behaviour = "the four forms: nothing, passes, exits 0, prints 2, prints 2 or more, and prints a text"
    script = _script(folder, "2", behaviour)
    assert (folder / PLAN).read_text(encoding="utf-8") == _plan(FORMS_PLAN), "plan_tool.py green changes the plan"
    files = sorted(path.name for path in folder.iterdir())
    assert files == [PLAN], f"plan_tool.py green writes a file: the folder holds {files}, wants only {PLAN}"
    _lines(script[:-1], ["set -e", "grep -q apple log.txt", "grep -q berry log.txt", "grep -q cherry log.txt",
                         'test "$(grep -c date log.txt)" -eq 2', 'test "$(grep -c fig log.txt)" -ge 2',
                         "green_out=$(cat log.txt)"], behaviour)
    assert script[-1].startswith(f"{TEXT_CHECK} -- "), \
        f"plan_tool.py green on {behaviour}: the last line is {script[-1]!r}, " \
        f"wants '{TEXT_CHECK} -- <the text, quoted>'"
    _runs(folder, script, [
        ("each check is true", FRUIT, True),
        ("fig is there 3 times, more than 2", FRUIT + ["fig"], True),
        ("apple of the first clause, with no form, is not there", _without(FRUIT, "apple"), False),
        ("berry is not there", _without(FRUIT, "berry"), False),
        ("cherry is not there", _without(FRUIT, "cherry"), False),
        ("date is there 3 times, not 2", FRUIT + ["date"], False),
        ("date is there 1 time, not 2", _without(FRUIT, "date"), False),
        ("fig is there 1 time, fewer than 2", _without(FRUIT, "fig"), False),
        ("the text has no ' (its $5 ripe)", _without(FRUIT, "it's $5 ripe") + ["its $5 ripe"], False),
        ("the text is not there", _without(FRUIT, "it's $5 ripe"), False),
    ], behaviour)
    again = _script(folder, "2", "a second run on the four forms")
    assert again == script, f"a second run of plan_tool.py green prints {again}, wants {script}"
    assert (folder / PLAN).read_text(encoding="utf-8") == _plan(FORMS_PLAN), "plan_tool.py green changes the plan"


STEPS_PLAN = """
    # T1: demo

    ## Staging

    ### Stage 1 — T1: base

    **Green:** `grep -q zero log.txt` passes.

    ### Stage 2 — T1: share

    **Result:** a viewer link hides prices.

    **Step 2a** — refactor the reader

    1. Move the reader

    **Green:** `grep -q reader log.txt` passes.

    **Step 2b** — add the viewer

    1. Add the viewer

    **Green:** `grep -c viewer log.txt` prints 1.

    ### Stage 3 — T1: feed

    **Result:** the feed hides prices.

    **Green:** `grep -q feed log.txt` passes.

    #### Step 3a — T1: refactor the feed

    1. Move the feed

    **Green:** `grep -q source log.txt` passes.

    #### Step 3b — T1: add the filter

    1. Add the filter

    **Green:** `grep -c filter log.txt` prints 2.

    #### Additional context

    - **Details.** The feed reads the log.

    ### Stage 4 — T1: last

    **Green:** `grep -q last log.txt` passes.
    """


def green_steps_case(folder: Path) -> None:
    _write(folder, {PLAN: STEPS_PLAN})
    bold = "Stage 2, with the bold lettered steps 2a and 2b"
    script = _script(folder, "2", bold)
    _lines(script, ["set -e", "grep -q reader log.txt", 'test "$(grep -c viewer log.txt)" -eq 1'], bold)
    _runs(folder / "bold", script, [
        ("each step check is true", ["reader", "viewer"], True),
        ("the check of Step 2a is false", ["viewer"], False),
        ("the check of Step 2b is false", ["reader"], False),
    ], bold)
    headed = "Stage 3, with its own Green line and the step headings 3a and 3b"
    script = _script(folder, "3", headed)
    _lines(script, ["set -e", "grep -q feed log.txt", "grep -q source log.txt",
                    'test "$(grep -c filter log.txt)" -eq 2'], headed)
    _runs(folder / "headed", script, [
        ("each check is true", ["feed", "source", "filter", "filter"], True),
        ("the check of Stage 3 is false", ["source", "filter", "filter"], False),
        ("the check of Step 3a is false", ["feed", "filter", "filter"], False),
        ("the check of Step 3b is false", ["feed", "source", "filter"], False),
    ], headed)


# The two stages have one Green text. Stage 1 has a text after it, and the Green text of Stage 2 ends the file.
WRAP_PLAN = """
    # T1: demo

    ## Staging

    ### Stage 1 — T1: wrap

    **Green:** `grep -c pear
    log.txt` prints 2
    or more, and `grep -c plum log.txt` prints 1 or
    more, and `cat log.txt` prints `ripe
    quince`.

    #### Additional context

    - **Details.** The log holds fruit.

    ### Stage 2 — T1: wrap at the end

    **Green:** `grep -c pear
    log.txt` prints 2
    or more, and `grep -c plum log.txt` prints 1 or
    more, and `cat log.txt` prints `ripe
    quince`.
    """
# The Green lines of Stages 1 to 5 of the binc_scripts plan, as the plan wraps them, and the script of each.
REAL_GREENS = [
    ("""**Green:** `python3 plugins/binc/skills/qc/scripts/qc_record.py --selftest`
        prints `qc_record: selftest passed`, and
        `grep -c 'green_token_test' plugins/binc/skills/qc/scripts/qc_record_test.py`
        prints 2 or more.""",
     [*_text_check("python3 plugins/binc/skills/qc/scripts/qc_record.py --selftest", "qc_record: selftest passed"),
      """test "$(grep -c 'green_token_test' plugins/binc/skills/qc/scripts/qc_record_test.py)" -ge 2"""]),
    ("""**Green:** `python3 plugins/binc/scripts/commit_amend.py --selftest`
        prints `commit_amend: selftest passed`, and
        `grep -c 'remap_test' plugins/binc/scripts/commit_amend_test.py` prints 2
        or more.""",
     [*_text_check("python3 plugins/binc/scripts/commit_amend.py --selftest", "commit_amend: selftest passed"),
      """test "$(grep -c 'remap_test' plugins/binc/scripts/commit_amend_test.py)" -ge 2"""]),
    ("""**Green:** `python3 plugins/binc/skills/qc/scripts/qc_parts.py --selftest`
        prints `qc_parts: selftest passed`, and
        `grep -c 'pair_test' plugins/binc/skills/qc/scripts/qc_parts_test.py`
        prints 2 or more.""",
     [*_text_check("python3 plugins/binc/skills/qc/scripts/qc_parts.py --selftest", "qc_parts: selftest passed"),
      """test "$(grep -c 'pair_test' plugins/binc/skills/qc/scripts/qc_parts_test.py)" -ge 2"""]),
    ("""**Green:** `python3 plugins/binc/scripts/teams.py --selftest` prints
        `teams: selftest passed`, and
        `grep -c 'start_unknown_team_test' plugins/binc/scripts/teams_test.py`
        prints 2 or more.""",
     [*_text_check("python3 plugins/binc/scripts/teams.py --selftest", "teams: selftest passed"),
      """test "$(grep -c 'start_unknown_team_test' plugins/binc/scripts/teams_test.py)" -ge 2"""]),
    ("""**Green:** `python3 skills/staged-plan/scripts/plan_tool.py --selftest`
        prints `plan_tool: selftest passed`, and
        `grep -c 'green_refusal_case' skills/staged-plan/scripts/plan_tool_test.py`
        prints 2 or more, and
        `grep -c 'plan_tool.py green' skills/staged-plan/SKILL.md` prints 1 or
        more.""",
     [*_text_check("python3 skills/staged-plan/scripts/plan_tool.py --selftest", "plan_tool: selftest passed"),
      """test "$(grep -c 'green_refusal_case' skills/staged-plan/scripts/plan_tool_test.py)" -ge 2""",
      """test "$(grep -c 'plan_tool.py green' skills/staged-plan/SKILL.md)" -ge 1"""]),
]


def green_wrap_case(folder: Path) -> None:
    _write(folder, {PLAN: WRAP_PLAN})
    for stage, place in (("1", "before a text"), ("2", "at the end of the file")):
        behaviour = (f"a Green text {place}, with a command over two lines, 'prints 2', line end, 'or more', "
                     "and 'prints 1 or', line end, 'more'")
        script = _script(folder, stage, behaviour)
        _lines(script, ["set -e", 'test "$(grep -c pear log.txt)" -ge 2', 'test "$(grep -c plum log.txt)" -ge 1',
                        *_text_check("cat log.txt", "ripe quince")], behaviour)
        log = ["pear", "pear", "plum", "ripe quince"]
        _runs(folder / f"stage{stage}", script, [
            ("pear is there 2 times and plum 1 time", log, True),
            ("pear is there 3 times and plum 2 times", log + ["pear", "plum"], True),
            ("pear is there 1 time", _without(log, "pear"), False),
            ("plum is not there", _without(log, "plum"), False),
            ("ripe and quince are on two lines", _without(log, "ripe quince") + ["ripe", "quince"], False),
        ], behaviour)
    stages = ["# T4: scripts", "", "## Staging", ""]
    for number, (green, _) in enumerate(REAL_GREENS, start=1):
        stages += [f"### Stage {number} — T4: stage {number}", "", textwrap.dedent("        " + green), "",
                   "#### Additional context", "", "- **Design.** The stage adds one script.", ""]
    (folder / "real").mkdir()
    (folder / "real" / PLAN).write_text("\n".join(stages), encoding="utf-8")
    for number, (_, want) in enumerate(REAL_GREENS, start=1):
        real = f"the Green line of Stage {number} of the binc_scripts plan"
        _lines(_script(folder / "real", str(number), real), ["set -e", *want], real)


# Stages 2 and 17 pass. Each other stage gives one refusal. Stage 3 has no Green line, and Stage 17 comes next.
REFUSAL_PLAN = """
    # T1: demo

    ## Staging

    ### Stage 2 — T1: good

    **Green:** `grep -q apple log.txt` passes.

    ### Stage 3 — T1: no Green line

    **Result:** the reader works.

    1. Add the reader

    ### Stage 17 — T1: far

    **Green:** `grep -q fig log.txt` passes.

    ### Stage 4 — T1: prose after a clause

    **Green:** `grep -q apple log.txt` passes, and the page shows the price.

    ### Stage 5 — T1: a word between two clauses

    **Green:** `grep -q apple log.txt` passes, then `grep -q berry log.txt` passes.

    ### Stage 6 — T1: a word after a count

    **Green:** `grep -c apple log.txt` prints 2 lines.

    ### Stage 7 — T1: no code font

    **Green:** the base test passes.

    ### Stage 8 — T1: a placeholder

    **Green:** `git diff <base> HEAD` passes.

    ### Stage 9 — T1: prose in a lettered step

    **Step 9a** — read

    **Green:** `grep -q apple log.txt` passes.

    **Step 9b** — show

    **Green:** the viewer test passes.

    ### Stage 10 — T1: a placeholder of two words

    **Green:** `git diff <base branch> HEAD` passes.
    """


def green_refusal_case(folder: Path) -> None:
    _write(folder, {PLAN: REFUSAL_PLAN})
    for stage in ("2", "17"):
        _script(folder, stage, f"Stage {stage} of a plan whose other stages each give a refusal")
    # Each stage, the refusal, a pattern of the text that the error names, and a text of the Green line whose number
    # starts the error. A refusal with no Green line has no line number.
    refusals = [
        ("1", "a stage that is not in the plan, which has a Stage 17", r"(?<![\w.])1(?![\w.])", None),
        ("3", "a stage with no Green line", r"(?i)(?=.*\bgreen\b)(?=.*(?<![\w.])3(?![\w.]))", None),
        ("4", "a text outside code font after a clause", re.escape("the page shows the price"), "the page shows"),
        ("5", "the word 'then' between two clauses", r"\bthen\b", "then `grep"),
        ("6", "the word 'lines' after 'prints 2'", r"\blines\b", "prints 2 lines"),
        ("7", "a Green line with no code font", re.escape("the base test passes"), "the base test passes"),
        ("8", "the placeholder <base> in a command", re.escape("<base>"), "<base>"),
        ("9", "a text outside code font in Step 9b", re.escape("the viewer test passes"), "the viewer test"),
        ("10", "the placeholder <base branch> of two words in a command",
         r"(?=.*\bplaceholder\b).*<base branch>", "<base branch>"),
    ]
    for stage, behaviour, names, green in refusals:
        code, out, err = _run_all(folder, "green", PLAN, stage)
        assert code == 1, f"plan_tool.py green {PLAN} {stage} exits {code} on {behaviour}, wants 1: " \
                          f"{out} {err.strip()!r}"
        assert "set -e" not in out, f"plan_tool.py green prints a script on {behaviour}: {out}"
        printed = [line.strip() for line in out + err.splitlines() if line.strip().startswith("plan_tool: ")]
        assert any(re.search(names, line) for line in printed), \
            f"plan_tool.py green prints no 'plan_tool: <error>' line that matches {names!r} on {behaviour}: " \
            f"{out} {err.strip()!r}"
        if green is not None:
            prefix = f"{PLAN}:{_line_of(REFUSAL_PLAN, green)}: "
            assert any(re.match(rf"plan_tool: (?:.*/)?{re.escape(prefix)}", line) and re.search(names, line)
                       for line in printed), \
                f"plan_tool.py green on {behaviour} prints no error line that starts with 'plan_tool: {prefix}', " \
                f"the plan and the number of its Green line: {out} {err.strip()!r}"
    assert (folder / PLAN).read_text(encoding="utf-8") == _plan(REFUSAL_PLAN), "plan_tool.py green changes the plan"


def green_words_case(folder: Path) -> None:
    plan = """
    # T1: demo

    ## Staging

    ### Stage 1 — T1: words

    **Green:** `echo 'a<b then c else d>e'` passes.
    """
    _write(folder, {PLAN: plan})
    behaviour = "a command with 4 words between < and >, which is no placeholder"
    _lines(_script(folder, "1", behaviour), ["set -e", "echo 'a<b then c else d>e'"], behaviour)


# A heading of level 4, 3, or 2 comes directly after each Green text, with no empty line between them.
HEADING_PLAN = """
    # T1: demo

    ## Staging

    ### Stage 1 — T1: a context heading next
    **Green:** `grep -q apple log.txt` passes, and `grep -q berry
    log.txt` passes.
    #### Additional context
    - **Details.** `grep -q kiwi log.txt` passes.
    ### Stage 2 — T1: a stage heading next
    **Green:** `grep -q fig log.txt` passes.
    ### Stage 3 — T1: a section heading next
    **Green:** `grep -q lime log.txt` passes.
    ## Verification
    """


def green_heading_case(folder: Path) -> None:
    _write(folder, {PLAN: HEADING_PLAN})
    for stage, heading, want in (("1", "#### Additional context", ["grep -q apple log.txt", "grep -q berry log.txt"]),
                                 ("2", "### Stage 3", ["grep -q fig log.txt"]),
                                 ("3", "## Verification", ["grep -q lime log.txt"])):
        behaviour = f"a Green text of Stage {stage} that ends at the heading '{heading}' on the next line"
        _lines(_script(folder, stage, behaviour), ["set -e", *want], behaviour)


def green_gap_case(folder: Path) -> None:
    plan = """
    # T1: demo

    ## Staging

    ### Stage 1 — T1: white space between clauses

    **Green:** `grep -q apple log.txt` passes `grep -q berry log.txt`
    `grep -c cherry log.txt` prints 1 `cat log.txt` prints `ripe fig`
    """
    _write(folder, {PLAN: plan})
    behaviour = "four clauses with only a space or a line end between them"
    script = _script(folder, "1", behaviour)
    _lines(script, ["set -e", "grep -q apple log.txt", "grep -q berry log.txt",
                    'test "$(grep -c cherry log.txt)" -eq 1', *_text_check("cat log.txt", "ripe fig")], behaviour)
    log = ["apple", "berry", "cherry", "ripe fig"]
    _runs(folder, script, [
        ("each check is true", log, True),
        ("berry of the second clause, with no form, is not there", _without(log, "berry"), False),
        ("the text of the last clause is not there", _without(log, "ripe fig"), False),
    ], behaviour)


def green_redirect_case(folder: Path) -> None:
    plan = """
    # T1: demo

    ## Staging

    ### Stage 1 — T1: redirects

    **Green:** `grep -c apple < log.txt` prints 1, and `sort < log.txt > sorted.txt` passes, and
    `sort < log>sorted.txt` passes.
    """
    _write(folder, {PLAN: plan})
    behaviour = "commands with the redirect '< file', a space after '<', which is no placeholder"
    _lines(_script(folder, "1", behaviour), ["set -e", 'test "$(grep -c apple < log.txt)" -eq 1',
                                             "sort < log.txt > sorted.txt", "sort < log>sorted.txt"], behaviour)


# The first text clause is not the last clause, so a failure that `set -e` does not see leaves the script at exit 0.
EXIT_PLAN = r"""
    # T1: demo

    ## Staging

    ### Stage 1 — T1: text checks of commands that can fail

    **Green:** `sh tool.sh` prints `ripe quince`, and
    `cat note.txt` prints `50%d \c kiwi`, and `grep -c date log.txt` prints 0.
    """
# tool.sh prints log.txt, and then exits with the code in code.txt.
TOOL = 'cat log.txt\nexit "$(cat code.txt)"\n'
KIWI = r"50%d \c kiwi"


def green_exit_case(folder: Path) -> None:
    _write(folder, {PLAN: EXIT_PLAN})
    behaviour = "two text clauses, of a command that can exit 1 and of an output with % and \\, and 'prints 0'"
    script = _script(folder, "1", behaviour)
    quince, middle, end = ["apple", "ripe quince", "berry"], ["one", KIWI, "two"], ["one", KIWI]
    # Each run: the name, the lines of log.txt, the exit code of tool.sh, the lines of note.txt, and if it passes.
    runs = [
        ("tool.sh prints the text and exits 0, the note holds the text, and grep -c prints 0", quince, 0, middle,
         True),
        ("each text is on the last line of its output", ["apple", "ripe quince"], 0, end, True),
        ("tool.sh prints the text and exits 1", quince, 1, middle, False),
        ("tool.sh prints the text on its last line and exits 1", ["apple", "ripe quince"], 1, end, False),
        ("tool.sh exits 0 and does not print the text", ["apple", "ripe"], 0, middle, False),
        ("only note.txt holds the text of tool.sh", ["apple"], 0, ["ripe quince", KIWI], False),
        ("only the output of tool.sh holds the text of note.txt", ["ripe quince", KIWI], 0, ["one"], False),
        ("the note holds the text with no \\", quince, 0, ["50%d c kiwi"], False),
        ("the note holds the text with no %", quince, 0, ["50d \\c kiwi"], False),
        ("date is in the log 1 time, so grep -c prints 1, not 0", quince + ["date"], 0, middle, False),
    ]
    for number, (name, log, code, note, passes) in enumerate(runs):
        run = folder / f"sh{number}"
        run.mkdir()
        (run / "tool.sh").write_text(TOOL, encoding="utf-8")
        (run / "code.txt").write_text(f"{code}\n", encoding="utf-8")
        (run / "note.txt").write_text("".join(line + "\n" for line in note), encoding="utf-8")
        got = _sh(run, script, log)
        assert (got == 0) == passes, \
            f"the script of {behaviour} exits {got} when {name}, wants {'0' if passes else 'not 0'}: {script}"
    _lines(script, ["set -e", *_text_check("sh tool.sh", "ripe quince"), *_text_check("cat note.txt", KIWI),
                    'test "$(grep -c date log.txt)" -eq 0'], behaviour)


CASES = [
    green_words_case, stage_order_case, step_order_case, bold_label_case, bold_label_check_case, side_file_case, bare_number_case,
    question_case, fence_case, range_case, second_run_case, dry_run_case, duplicate_renumber_case,
    check_good_case, check_faults_case, check_approved_case, check_targets_case, check_wrapped_code_case,
    team_good_case, tree_two_groups_case, tree_write_case, tree_refuses_case, tree_long_row_case,
    tree_long_fence_case, renumber_tree_case, depends_missing_case, depends_later_case, depends_same_time_case, touches_missing_case,
    touches_overlap_case, main_line_open_case, sync_missing_team_case, sync_closed_team_case,
    team_no_sync_case, group_three_case, group_four_case, group_one_case, tree_missing_case, tree_wrong_team_case,
    tree_missing_row_case, green_case, green_steps_case, green_wrap_case, green_refusal_case,
    green_heading_case, green_gap_case, green_redirect_case, green_exit_case,
]


def selftest() -> None:
    failed = []
    for case in CASES:
        with tempfile.TemporaryDirectory() as folder:
            try:
                case(Path(folder))
            except (AssertionError, OSError, subprocess.SubprocessError, StopIteration) as error:
                failed.append(case.__name__)
                print(f"FAIL {case.__name__}: {type(error).__name__}: {error}")
    if failed:
        sys.exit(f"plan_tool: selftest failed: {len(failed)} of {len(CASES)} cases: {', '.join(failed)}")
    print("plan_tool: selftest passed")


if __name__ == "__main__":
    selftest()
