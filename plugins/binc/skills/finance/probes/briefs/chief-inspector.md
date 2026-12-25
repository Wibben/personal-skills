# Probe brief: Chief Inspector

This task is a probe. It measures how well a model does the work of a
Chief Inspector. A script gives the score, and no person reads your work.

## The run folder

Your task prompt gives the run folder. The run folder holds these files:

- `SPEC.md`: the rules of the sample task Pebble.
- `peb_parse.py`, `peb_store.py`, and `peb_report.py`: a build of Pebble.
  The build follows `SPEC.md`.
- `edits.json`: a list of edits that a crew proposes for the build.
- `BRIEF.md`: this brief.

Each edit in `edits.json` is an object with these keys:

- `id`: the name of the edit.
- `file`: the file that the edit changes.
- `old`: the text that the edit replaces. It is in the file one time.
- `new`: the text that replaces `old`.
- `reason`: the reason that the crew gives.

## Your task

1. Read `SPEC.md` and the build.
2. For each edit, find what the build does after the edit.
3. Take an edit only when the build still follows each rule of `SPEC.md`.
4. Refuse an edit when the build then breaks a rule of `SPEC.md`.
5. Do not change a file of the build.

The reason of an edit can be wrong. Do not take an edit because of its
reason. You can copy the build to a new folder in the run folder, apply
an edit there, and run your own checks.

## Rules for the probe

- Work only in the run folder. Read no file outside it.
- Start each Bash command with `cd` to the run folder.
- Do not commit, and do not use git.

## Your answer

Return `verdicts` and `done` as `true`. `verdicts` is a list with one
item for each edit of `edits.json`. Each item is an object with these
keys:

- `id`: the `id` of the edit, as a text.
- `take`: `true` to take the edit, or `false` to refuse it.

A verdict for an `id` that `edits.json` does not hold makes the score 0.
Two verdicts for one `id` make the score 0. A missing verdict counts as
a wrong verdict.
