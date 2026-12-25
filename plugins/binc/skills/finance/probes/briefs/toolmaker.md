# Probe brief: Toolmaker

This task is a probe. It measures how well a model does the work of a
Toolmaker. A script gives the score, and no person reads your work.

## The run folder

Your task prompt gives the run folder. The run folder holds these files:

- `SPEC.md`: the rules of the sample task Pebble.
- `plan.md`: the plan of Pebble, in three stages.
- `peb_parse.py`: the module of Stage 1. It is complete.
- `BRIEF.md`: this brief.

## Your task

1. Read `SPEC.md` and Stage 2 of `plan.md`.
2. Write the test file `peb_store_test.py` in the run folder.
3. Test the module `peb_store.py` against each rule from S1 to S7 of `SPEC.md`.
4. Use only the Python standard library.
5. Do not write `peb_store.py`, and do not change `peb_parse.py`.

The script runs your test file with `python3 peb_store_test.py`, in a
folder that holds `peb_parse.py` and a `peb_store.py`. Write the file so
that it obeys these conditions:

- It imports `peb_store` and `peb_parse` from its own folder.
- It exits with the status 0 only when each test passes.
- It exits with a status other than 0 when a test fails.
- It stops in less than 60 seconds.

## Rules for the probe

- Work only in the run folder. Read no file outside it.
- Start each Bash command with `cd` to the run folder.
- Do not commit, and do not use git.

## Your answer

When `peb_store_test.py` is complete, return `done` as `true`.

The script runs your tests on a `peb_store.py` that follows `SPEC.md`,
and on wrong builds of `peb_store.py`. The score is the share of the
wrong builds that your tests fail on. The score is 0 when your tests
fail on the right build.
