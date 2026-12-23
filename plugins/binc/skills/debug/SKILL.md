---
name: debug
description: "binc Debug department. Investigates a bug from a debug plan that follows hypotheses: reproduce, collect evidence, test one variable at a time, and prove the root cause. It ends with a fix handoff that /binc:execute builds. Use when the Client reports a bug, a failure, or a flaky test, or types /binc:debug. Trigger words: a bug, a crash, a regression, an error, a failure, or a flaky test to troubleshoot or root-cause."
argument-hint: "<symptom> [ticket ID] [files to read first]"
---

# binc Debug

Debug finds the root cause of a bug in the lab, and hands a fix to
Execution. Follow the company policy in [`policy.md`](../../policy.md).

When the Chief Engineer runs, it starts the Technician as a worker. When
`/binc:debug` runs alone, the main session is the Chief Engineer.

## Roles

| Role | Who | Job |
|---|---|---|
| **Client** | The user | Reports the symptom, answers questions, and approves the fix |
| **Chief Engineer** | The main session | Staffs the Technician, starts Researchers, and reports to the Client |
| **Technician** | `binc:technician`, a live worker | Keeps the debug plan, runs the experiments, and proves the root cause |
| **Researchers** | `binc:researcher`, one worker per question | Answer one question from the code and the docs, with a source for every fact |

## Files

The investigation follows the `debugging` skill, which binc requires. Its
`templates/debug-plan.md` is the debug plan skeleton, and its rules are
the rules of the lab.

The debug plan follows hypotheses, not stages. It works from a cold
start, so a new session can continue the investigation.

## Workflow

1. **Brief.** The Client gives the symptom and, optionally, a ticket ID
   and the files to read first. If the expected and observed behaviour are
   not clear, ask.
2. **Staff.** Take the models from the project's `finance.json`, as
   `/binc:finance` describes. Keep the Technician of the last
   investigation while its record is clean. Otherwise, run
   `binc hr hire technician`. If no period is open, run
   `binc hr period start <id>-debug`.
3. **Bind and start.** The Technician runs bound, as `/binc:hr` describes.
   Bind it to the debug plan file and to the paths that it may instrument:
   ```sh
   binc hr bind <worker> binc:technician --paths '<out folder>/<id>_<topic>_debug_plan.md' '<state>/scratch/<id>-debug/**' <glob>...
   ```
   `<out folder>` is the absolute path of `binc-out/` in the current
   working directory, as "Files for the Client" in `policy.md` describes.
   `<state>` is the output of `binc state`. Start the Technician with the
   brief, the plan path, the path of its scratch folder
   `<state>/scratch/<id>-debug/`, and its personnel file. Run `binc hr bound <worker>`. When the Technician reports, run
   `binc hr watch --once`, and act on each new line as `/binc:hr`
   describes.
4. **Investigate.** The Technician copies the `debugging` template to
   `<id>_<topic>_debug_plan.md` in `<out folder>`, and keeps it up to
   date. It builds a feedback loop that fails on the symptom, ranks 3 to
   5 hypotheses, logs the evidence, and tests one hypothesis at a time.
   - When the Technician needs a question answered from the code or the
     docs, it ends its turn with `RESEARCH: <question>`. The Chief Engineer
     starts one Researcher, as the Design skill describes in "Research
     mid-stage", and sends the answer to the Technician.
   - When the Technician needs a fact about a subject that has a
     Consultant, it ends its turn with a consult request. Ask the
     Consultant, as `/binc:consult` describes, and send the answer to the
     Technician. The Technician logs the answer in the evidence log, with
     the fact IDs as its source.
   - When the Technician needs a path outside its binding, it reports it
     as a blocker. Bind it again with the new path, and start it again
     with the debug plan.
5. **Root cause.** The Technician writes the root cause only when the
   evidence supports it. It deletes its instrumentation, and writes the
   fix handoff. The fix handoff is one normal plan stage. Its **Green:**
   line is "the reproduction no longer fails, and a regression test covers
   it".
   Then find the commit that brought the defect in: the bisect result,
   `git log -S`, or `git blame`. Run `binc hr escaped <commit> --reason
   <root cause>`. When binc made that commit, HR charges the defect to
   each worker of that stage. When binc did not make it, the command exits
   1, and there is nothing to charge.
6. **Report** to the Client: the root cause, the evidence lines that
   support it, and the fix handoff. When the brief names a ticket, run
   `/binc:pm` at the root-cause milestone.
7. **Fix.** When the Client approves, run `/binc:execute` on the debug
   plan's fix handoff.
8. **Record.** Run `binc hr report` for the Technician, as `/binc:hr`
   describes. Its `root_cause_held` metric is `[1, 1]` when the fix stage's
   **Green:** check passes, and `[0, 1]` when it fails. So record it after
   step 7. Then run `binc hr period end` and `binc hr review technician`.

The debug plan is a local working file, like every plan. When the fix is
in, move what must survive into the commit message or the project's docs.
Then ask the Client before you delete the debug plan.

## Run alone

`/binc:debug <symptom> [ticket ID] [files]` runs steps 1 to 8. Its first
output is the debug plan's Symptom and Reproduction sections.

With `--instance <name>`, do "Your instance" of `/binc:chief-engineer`
before any `binc` command.
