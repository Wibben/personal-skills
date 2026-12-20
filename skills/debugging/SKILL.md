---
name: debugging
description: "Find the root cause of a bug with a debug plan driven by hypotheses. Reproduce, collect evidence with sources, change one variable per experiment, bisect, and prove the root cause before any fix. Ends with a fix that a test covers. Use when the user reports a bug, a crash, a regression, a failure, a flaky test, or a wrong result. Trigger words: bug, debug, troubleshoot, root cause, crash, regression, flaky, failure, why does."
argument-hint: "<symptom> [ticket ID] [files to read first]"
---

# Debugging

Find the cause before you change the code. A fix for a cause that the
evidence does not show moves the bug, or hides it.

## Files

| File | Use |
|---|---|
| `templates/debug-plan.md` | The debug plan skeleton, with seven sections from the symptom to the fix handoff. Its comments say how to fill each one |

Copy the template to `<id>_<topic>_debug_plan.md`, in the
current working directory, and keep it up to date as you work. A new
session can continue from it.

## The rules

1. **Reproduce before you change anything.** Write the command, the
   failure rate, and the environment first. A fix for a bug that you cannot
   reproduce has no check.
2. **Instrument before you change code.** Add logs or probes to see what
   happens. Delete them before the fix.
3. **Change one variable per experiment.** Log each result in the
   evidence log, with its source. The log is append-only.
4. **Bisect when a known-good version exists.**
5. **Revert what a disproved hypothesis changed.** Probes, edits, and
   settings that it motivated go back before the next experiment.
6. **Do not fix until the evidence supports the root cause.** Cite the
   evidence lines and the experiments in the root cause. Say what the
   evidence does not show yet.
7. **A guard handles only a valid state.** When the state is invalid, fix
   the code that makes it, at every site, not the code that meets it.
8. **After two failed fixes, test the premise.** Find the belief that both
   fixes shared, and run an experiment on it before a third fix.

## The fix

The debug plan ends with a fix handoff: one stage with a **Result:** line,
its steps, and a **Green:** line. The Green line is always "the
reproduction no longer fails, and a regression test covers it", with the
exact command. The regression test must fail before the fix, for the
reason that the root cause names.

Ask the user before you build the fix. When the `staged-plan` skill is
installed, the fix handoff follows its stage format.
