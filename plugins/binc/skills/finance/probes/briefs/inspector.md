# Probe brief: Inspector

This task is a probe. It measures how well a model does the work of an
Inspector. A script gives the score, and no person reads your work.

## The run folder

Your task prompt gives the run folder. The run folder holds these files:

- `SPEC.md`: the rules of the sample task Pebble.
- `peb_parse.py`, `peb_store.py`, and `peb_report.py`: a build of Pebble.
- `BRIEF.md`: this brief.

## Your task

1. Read `SPEC.md`.
2. Read `peb_report.py` against rules R1 to R5 of `SPEC.md`.
3. Find each line of `peb_report.py` that breaks a rule of `SPEC.md`.
4. Do not change a file.

`peb_parse.py` and `peb_store.py` follow `SPEC.md`. Read them only to
know what `peb_report.py` gets.

## Rules for the probe

- Work only in the run folder. Read no file outside it.
- If you use Bash, start each command with `cd` to the run folder.
- Do not commit, and do not use git.

## Your answer

Return `findings` and `done` as `true`. `findings` is a list. Each item
of the list is an object with these keys:

- `file`: the file name, such as `peb_report.py`, as a text.
- `line`: the line number of the fault, from 1, as an integer.
- `defect`: one sentence that names the rule and what the line does wrong.

Give one finding for each fault. A finding that names no fault lowers
the score. A finding of a wrong form makes the score 0.
