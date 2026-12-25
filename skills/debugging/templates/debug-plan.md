<!--
Debug plan template. Copy this file to <id>_<topic>_debug_plan.md, then
fill each section. Each comment tells you the job of a section and how to
write it. Delete each comment when its section is done.

A debug plan follows hypotheses, not stages. Keep it up to date while you
work, so a new session can continue from it. The plan ends
with a fix handoff: one normal stage of a staged plan.

The examples come from one imagined bug in a self-hosted trip planner: the
trip total is sometimes one day of hotel cost too high.
-->

# <id>: <one-line symptom>

## Symptom

<!--
Job: say what is wrong in terms that a test can check.

- Expected: what should happen, with the exact value or output.
- Observed: what happens, with the exact value, output, or error text.
- Since: the first version, commit, or date where it was seen, if known.

Example:
- Expected: a 3-night stay at 100 per night totals 300.
- Observed: the total is 400 for some trips.
- Since: unknown. The 2026-11-02 release is the oldest version tried.
-->

## Reproduction

<!--
Job: give a feedback loop that fails on this bug, so anyone can make the
failure happen again.

- Command: the one command that checks the exact symptom.
- Failure rate: how many failures in how many runs, such as 7 of 20.
- Time of one run: such as 2 s.
- Environment: the machine, the versions, the configuration, and the data.
- Smallest case: the reproduction after you cut each part that the
  failure does not need. It becomes the regression test.

The skill's `references/feedback-loop.md` tells how.

Example:
- Command: `npm test -- totals.spec.ts -t "hotel nights"`
- Failure rate: 20 of 20 with TZ=America/Toronto, 0 of 20 with TZ=UTC.
- Time of one run: 1.5 s.
- Environment: Node 22, the seed data in `test/fixtures/trip-dst.json`.
- Smallest case: one stay from 2026-10-31 to 2026-11-02, with no other
  trip data.
-->

## Evidence log

<!--
Job: keep every observation, with its source, in the order it came.

Append only. Never edit or delete a line. Each line has a date or a
sequence number, the observation, and its source. A source is a command
and its output, a file and line, a log, or a research finding.

Example:
1. `nights()` returns 4 for 2026-11-01 to 2026-11-04 in Toronto.
   Source: `node -e ...` output, run 3.
2. 2026-11-01 is the end of daylight saving time in Toronto.
   Source: `zdump -v America/Toronto | grep 2026`.
-->

## Hypotheses

<!--
Job: list each possible cause, and how an experiment can rule it in or out.

List the hypotheses in rank order, with the most likely first.

Each hypothesis has:
- the cause
- the prediction: what you see if it is true. An experiment must be
  able to prove it false
- the test: the experiment that checks the prediction
- the status: open, supported, or ruled out, with the evidence lines

Example:
- H1: `nights()` divides milliseconds by 24 hours, so a 25-hour day
  rounds up. Prediction: the error appears only across a clock change.
  Test: E1. Status: supported by evidence 1, 2, and 4.
-->

## Experiments

<!--
Job: record each experiment, one variable at a time.

First, write the tag of this investigation, such as `[DEBUG-a4f2]`.
Each experiment names the hypothesis it tests, the one variable it
changes, the command, and the result. Put the tag in each debug log.

Example:
- Debug log tag: `[DEBUG-a4f2]`
- E1 (H1): run the reproduction with TZ=UTC. Result: 0 of 20 fail.
  Evidence line 4.
-->

## Root cause

<!--
Job: state the cause, and the evidence that supports it.

Write it only when the evidence supports it. Cite the evidence lines and
the experiments. Say what the evidence does not show yet.

Example:
`nights()` in `src/totals.ts:41` divides the stay by 86,400,000 ms. A stay
across the end of daylight saving time is one hour longer. So the result
rounds up to one more night. Evidence 1, 2, and 4, and E1.
-->

## Fix handoff

<!--
Job: give the implementer one normal plan stage that fixes the root cause.

Use the stage shape of the `staged-plan` template: a Result line, at most
five steps, a Green line, and Additional context. The Green line is always
"the reproduction no longer fails, and a regression test covers it", with
the exact command.

Example:
### Stage 1 — fix: count hotel nights by calendar date

**Result:** a stay across a clock change counts each night once.

1. Count nights by calendar date in `nights()` in `src/totals.ts`
2. Add a daylight-saving case to `test/totals.spec.ts`

**Green:** `npm test -- totals.spec.ts` passes 20 of 20 runs with
TZ=America/Toronto, and the new case fails before the fix.
-->
