# Probe brief: Machinist

This task is a probe. It measures how well a model does the work of a
Machinist. A script gives the score, and no person reads your work.

## The run folder

Your task prompt gives the run folder. The run folder holds these files:

- `SPEC.md`: the rules of the sample task Pebble.
- `plan.md`: the plan of Pebble, in three stages.
- `peb_parse.py`: the module of Stage 1. It is complete.
- `BRIEF.md`: this brief.

## Your task

1. Read `SPEC.md` and Stage 2 of `plan.md`.
2. Write `peb_store.py` in the run folder, as Stage 2 of `plan.md` describes.
3. Follow each rule from S1 to S7 of `SPEC.md`.
4. Use only the Python standard library.
5. Import `PebbleError` from `peb_parse`, as `SPEC.md` describes.
6. Do not change `peb_parse.py`.

The test file `peb_store_test.py` is not in the run folder. Do not write
it. You can write a check script of your own in the run folder, to run
your module before you stop.

## Rules for the probe

- Work only in the run folder. Read no file outside it.
- Start each Bash command with `cd` to the run folder.
- Do not commit, and do not use git.

## Your answer

When `peb_store.py` is complete, return `done` as `true`. The score is
the share of the hidden checks of Stage 2 that your `peb_store.py`
passes.
