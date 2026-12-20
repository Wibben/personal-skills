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


CASES = [
    stage_order_case, step_order_case, bold_label_case, bold_label_check_case, side_file_case, bare_number_case,
    question_case, fence_case, range_case, second_run_case, dry_run_case, duplicate_renumber_case,
    check_good_case, check_faults_case, check_targets_case, check_wrapped_code_case,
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
