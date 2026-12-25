---
name: debugging
description: "Find the root cause of a bug with a debug plan driven by hypotheses. First build a fast feedback loop that fails on the bug, and shrink the reproduction. Then rank 3 to 5 hypotheses, collect evidence with sources, change one variable per experiment, bisect, and prove the root cause before any fix. Ends with a fix that a test covers. Use when the user reports a bug, a crash, a regression, a failure, a flaky test, or a wrong result. Trigger words: bug, debug, troubleshoot, root cause, crash, regression, flaky, failure, why does."
argument-hint: "<symptom> [ticket ID] [files to read first]"
metadata:
  version: "1.0.0"
---

# Debugging

Find the cause before you change the code. A fix for a cause that the
evidence does not show moves the bug, or hides it.

## Files

| File | Use |
|---|---|
| `templates/debug-plan.md` | The debug plan skeleton, with seven sections from the symptom to the fix handoff. Its comments say how to fill each one |
| `references/feedback-loop.md` | How to build a feedback loop and make it better. Also what to do for a flaky bug |

Copy the template to `<id>_<topic>_debug_plan.md`, in the
current working directory, and keep it up to date as you work. A new
session can continue from it.

## The rules

1. **Build a feedback loop before you change anything.** A feedback loop
   is one command that fails on this bug, and that can pass after the
   fix. It checks the exact symptom. It gives the same verdict on each
   run, or a known failure rate. It runs in seconds, with no person,
   except for a step that no script can do.
   Write the command, the failure rate, the time of one run, and the
   environment first. `references/feedback-loop.md` tells how to build
   the loop.
2. **Without a loop, stop and ask.** Say what you tried. Ask the user for
   access to the environment that fails, for a captured log or request,
   or for permission to add temporary instrumentation. Write no
   hypothesis before the loop fails.
3. **Shrink the reproduction.** Cut one input, caller, setting, or step
   at a time, and run the loop after each cut. Stop when the failure
   needs each part that stays. The small reproduction becomes
   the regression test.
4. **Rank 3 to 5 hypotheses before the first experiment.** Each one has
   a prediction that an experiment can prove false. Show the ranked list
   to the user, and continue. Do not wait for an answer.
5. **Instrument before you change code.** Each probe checks one
   prediction. Give each debug log the tag of the investigation, such as
   `[DEBUG-a4f2]`. Before the fix handoff, delete the probes, and check
   that a search for the tag finds nothing.
6. **Change one variable per experiment.** Log each result in the
   evidence log, with its source. The log is append-only.
7. **Bisect when a known-good version exists.**
8. **Revert what a disproved hypothesis changed.** Probes, edits, and
   settings that it motivated go back before the next experiment.
9. **Do not fix until the evidence supports the root cause.** Cite the
   evidence lines and the experiments in the root cause. Say what the
   evidence does not show yet.
10. **A guard handles only a valid state.** When the state is invalid,
    fix the code that makes it, at every site, not the code that meets
    it.
11. **After two failed fixes, test the premise.** Find the belief that
    both fixes shared, and run an experiment on it before a third fix.

## The fix

The debug plan ends with a fix handoff: one stage with a **Result:** line,
its steps, and a **Green:** line. The Green line is always "the
reproduction no longer fails, and a regression test covers it", with the
exact command. The regression test must fail before the fix, for the
reason that the root cause names.

Ask the user before you build the fix. When the `staged-plan` skill is
installed, the fix handoff follows its stage format.
