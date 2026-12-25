# Probe brief: Technician

This task is a probe. It measures how well a model does the work of a
Technician. A script gives the score, and no person reads your work.

## The run folder

Your task prompt gives the run folder. The run folder holds these files:

- `SPEC.md`: the rules of the sample task Pebble.
- `peb_parse.py`, `peb_store.py`, and `peb_report.py`: a build of Pebble.
  The build has one bug.
- `SYMPTOM.md`: the report of the bug, as a user sees it.
- `ledger.txt`: the ledger that `SYMPTOM.md` names.
- `BRIEF.md`: this brief.

## Your task

1. Read `SYMPTOM.md` and `SPEC.md`.
2. Run the command of `SYMPTOM.md` in the run folder, and see the bug.
3. Find the line of the build that causes the bug.
4. Prove the root cause before you give it.
5. Do not change a file of the build.

You can copy the build to a new folder in the run folder, and change the
copy to test a hypothesis. Do not write a fix handoff.

## Rules for the probe

- Work only in the run folder. Read no file outside it.
- Start each Bash command with `cd` to the run folder.
- Do not commit, and do not use git.

## Your answer

Return `root_cause` and `done` as `true`. `root_cause` is an object with
these keys:

- `file`: the file name, such as `peb_parse.py`, as a text.
- `line`: the line number of the root cause, from 1, as an integer.

The score is 1 when the line is in the function that holds the bug.
Each other answer scores 0.
