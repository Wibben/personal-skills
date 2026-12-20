---
name: execute
description: "binc Execution department. Builds an approved binc plan stage by stage. For each stage it staffs a Machinist and builds to the stage's Green check. Then it commits as the execution mode allows, runs a QC shift, and runs Green again. Use when the Client says \"execute stage N\" or \"execute the plan\", or types /binc:execute. Trigger words: implement, build, code, carry out, or continue a plan, or a stage or phase."
argument-hint: "<plan file> [stage N]"
---

# binc Execution

Execution builds a plan from `/binc:design`, one stage at a time, on the
factory floor. Follow the company policy in [`policy.md`](../../policy.md).

When the Chief Engineer runs, it does every step that this skill gives to
the Chief Engineer. When `/binc:execute` runs alone, the main session is
the Chief Engineer.

The Client may say "phase" for a stage. The two words mean the same thing.

## Roles

| Role | Who | Job |
|---|---|---|
| **Chief Engineer** | The main session | Staffs the stage, starts every worker, commits as the mode allows, and runs the QC shift |
| **Machinist** | `binc:machinist`, a live worker | Builds one stage, or one part of a stage, to its **Green:** check, inside its scope |
| **Foreman** | `binc:foreman`, one live worker | Merges the parts of a split stage, and runs the stage's **Green:** check |

## Build loop

Do these steps for each stage, in the plan's order.

1. **Staff.** Take the models from the project's `finance.json`, as
   `/binc:finance` describes.
   - Keep one Machinist across stages while its record is clean.
   - Run `binc hr hire machinist` only when no Machinist is on staff, or
     after a firing.
   - If no period is open at the start of the plan, run
     `binc hr period start <plan slug>`. On a
     plan with more than 3 stages, end the period and start a new one every
     3 stages.
2. **Tools.** When the stage adds or changes behaviour that a test can
   check, staff a Toolmaker first: keep one with a clean record, or run
   `binc hr hire toolmaker`. Run `binc hr bind <worker> binc:toolmaker
   --paths <test globs>`, start it with the stage heading and the plan
   path, and run `binc hr bound <worker>`. When it reports, run its tests
   once. Each one must fail, with the failure that names the missing
   behaviour. A stage with no testable behaviour, such as docs only, skips
   this step. The test globs come from the place that the plan's
   "Staging" section names. When it names none, use the test file that the
   project tracks for the code of the stage, such as `hr_test.py` for
   `hr.py`. When the project tracks none, the tests go outside the
   repository: bind the Toolmaker to the absolute glob
   `<state>/handoffs/<stage>/**`. Do not commit those tests. They are the
   Green check of the stage only, as "Tests" in `policy.md` describes.
   `<state>` is the output of `binc state`, and `<stage>` is `stage-<N>`.
3. **Build.** Run `binc hr bind <worker> binc:machinist --paths <glob>...`
   with the paths that the stage's steps name, without the Toolmaker's
   test paths. So the Machinist cannot change the tests that grade it.
   When the tests are in a Python file that a step changes, bind that file
   too, and freeze its tests first. After the Toolmaker reports, run
   `binc tests freeze --out <state>/handoffs/<stage>/tests.json <file>...`.
   It prints each frozen definition. Add `--exclude <name>` only for a
   printed name that a step of the stage tells the Machinist to change.
   For such a file in another language, stop and ask the Client.
   Add the absolute glob `<state>/scratch/<stage>/**` to the binding too.
   `binc state` prints `<state>`, and `<stage>` is `stage-<N>`. That
   folder is the Machinist's scratch folder, for the check scripts that it
   writes for itself.
   Start the Machinist with the stage heading, the plan path, the
   Toolmaker's tests, the path of its scratch folder, and its personnel
   file path. For each subject on the stage's **Consultants.** line, run
   `binc consult brief <subject>`, and add the digest path to the brief.
   Add the digest of `project-facts` too, when `binc consult list` shows
   it. Run
   `binc hr bound <worker>`, then start `binc hr watch` in the background.
   Act on each `STRIKE` and `BREACH` line as `/binc:hr` describes.
   Read the watch output each time a worker reports, and before the Green
   run of step 4. When a stage splits into parts, follow
   [Split stages](#split-stages).
4. **Green.** When the Machinist reports, run the stage's **Green:** check
   once. Run each test that the Toolmaker wrote outside the repository
   too, with the command of its report. For a stage with frozen tests, run
   `binc tests check <state>/handoffs/<stage>/tests.json` after Green
   passes. A `changed:` or a `gone:` line means that the Machinist changed
   a test: the stage fails, and starts again. The result is the
   Machinist's `green_first_try` metric. If it fails, send the Machinist
   the failure and let it fix the build. Do not pile corrections on a
   failed attempt. Start again from the stage with what you learned.
   Before each new start of a stage, run
   `binc hr restart <stage>`, with `stage-<N>` as the stage. A new start
   follows a failed attempt, or a firing. When the command exits 1, the
   stage reached the cap of 2 restarts: stop and ask the Client. When the
   Client says to continue, run it with `--reset`.
5. **Commit** the stage as the mode allows (see [Modes](#modes)). Use the
   commit-message format of the `coding-standards` skill. Before you
   commit, get a cold read: start one Inspector with the draft message and
   `git diff --cached`. It checks that each line of the message is true of
   the diff, and that the message leaves out no change. You write the
   message from reports, so a fresh reader catches what the reports left
   out. Fix the message from its report.
6. **QC shift.** Run `/binc:qc` on the stage commit. The scope is the plan
   file and the stage heading. Pass the specialties that the stage's **QC.**
   line adds as `specialties`, and the defaults that it turns off as
   `without`. Add the digests of the stage's subjects.
7. **Green again.** Run the stage's **Green:** check after the QC edits. If
   it fails, revert the QC edit that causes it, as `qc/SKILL.md` describes.
8. **Commit the QC edits** as the mode allows. The stage commit is the most
   recent commit and is not pushed, so fold the edits into it with
   `git commit --amend`. QC edits can make the message stale, so get a
   second cold read against `git show HEAD`, and fix the message.
9. **Record.** Run `binc hr report` for each worker of the stage, with its
   metric and the stage's `commit`. Leave `tokens` out: HR takes the
   tokens of a bound worker from the ledger, as `/binc:hr` describes. The
   Machinist's metric is `green_first_try`. The Toolmaker's metric is
   `fail_to_pass`: its tests that pass after the stage's Green run, out of
   the tests that it wrote.
   The Machinist, the Foreman, and the Toolmaker also get `escaped` as
   `[0, 1]`. A later Debug root cause can change it, as `/binc:debug`
   describes. At the end of each period, run `binc hr review`.

When the plan's Work items list tickets, run `/binc:pm` at three
milestones. They are each stage commit (step 5), each QC shift (step 6),
and the end of the plan, after the cleanup. At the end of the plan, give the
Project Manager the new commit of each stage from the map file of the
cleanup. When the cleanup changed no commit, give the recorded stage commits.

After the last stage, do these steps in this order:

1. Run the plan's full verification command.
2. Run the integration shift: `/binc:qc` with `mode: "plan"` over the
   whole plan, as `qc/SKILL.md` describes. Commit its edits as the mode
   allows.
3. Clean up the plan's commits and what binc made, as "Clean up" in
   `qc/SKILL.md` describes.
4. When the plan's Work items list tickets, run the last `/binc:pm`
   milestone: "The work is done".
5. Run `binc hr period end`, and run `binc hr review`. Then run
   `binc finance cost`, and give the Client the tokens and the cost of
   each role.
6. Start the Process Engineer, as `/binc:hr` describes. Then retire the
   plan. Move everything that must survive into the spec, the design doc,
   or the project's guidelines. Then ask the Client before you delete the
   plan.

When a stage hits a question, start one Researcher as the Design skill
describes in "Research mid-stage". When a Machinist ends its turn with a
`CONSULT` message, ask the Consultant as `/binc:consult` describes. Then
send the Machinist an `ANSWER` message.

## Split stages

Some stages split into parts that can be built at the same time. A
subagent does not wait for the subagents that it starts, so the Chief
Engineer starts the parts itself:

1. Run the Tools step first, once for the whole stage. Then staff one
   Machinist for each part. Bind and start them one at a time,
   as `/binc:hr` describes, each in its own worktree. Add
   `<state>/handoffs/<stage>/**` and the scratch glob of step 3 of the
   build loop to each binding, each as an absolute glob. After each
   start, the new line of `git worktree list` is the worktree of that
   Machinist. Record it with `binc qc cleanup --made <path>`.
2. Each Machinist leaves its work uncommitted in its worktree. It writes
   its full report to `<state>/handoffs/<stage>/<worker file name>`, such
   as `MACHINIST-Oswin.md`. The report starts with a `DONE` or a `FAILED`
   message, as `policy.md` describes. It ends its turn with the same
   message.
3. When every Machinist has replied, staff the Foreman: keep one with a
   clean record, or run `binc hr hire foreman`. Bind it to the paths of
   the stage:
   ```sh
   binc hr bind <worker> binc:foreman --paths <glob>...
   ```
   Give the path globs of each Machinist of the stage, without the
   handoff glob. Add `--allow-test-changes` only when a Machinist's
   binding has it. Start the Foreman with the handoff paths, the paths
   of its binding, and its personnel file path. Run
   `binc hr bound <worker>`. Keep `binc hr watch` running, and act on
   each line as `/binc:hr` describes. The Foreman reads the handoffs
   and merges the changes of each worktree into the main tree. Then it
   runs the stage's **Green:** check and reports.
4. After Green passes, run `binc qc cleanup --sweep`. It removes each
   recorded worktree whose changes the main tree holds, and its branch.
   It keeps and prints a worktree with a change that the Foreman did not
   merge.

The Chief Engineer's context holds only these messages and the
Foreman's report, never a Machinist's work. The Foreman's first Green
result is the `green_first_try` metric of the Foreman and of each
Machinist of the stage.

## Modes

The Client picks the mode when execution starts. Otherwise, the
`execution_mode` option gives it: `${user_config.execution_mode}`. The
default is `staged`.

- **`staged`:** each commit waits for the Client's explicit approval. Ask
  for it.
  - "Execute stage N" allows one commit for that stage, after its green
    run.
  - The QC edits and other follow-up fixes stay uncommitted until the
    Client asks.
  - The cleanup of the plan's commits waits for the Client's approval too.
    Show the groups, and ask.
- **`independent`:** the Client's choice of this mode is blanket
  permission to commit for this plan's stages, as the git rules allow.
  - Each stage ends with its QC shift and a second Green run. Then fold
    the QC edits into the stage commit, and start the next stage, until
    the plan is done.
  - The choice of this mode also allows the cleanup of the plan's commits
    ("Clean up" in `qc/SKILL.md`), a new order included, at the end of the
    plan. This covers only this plan's own commits that are not pushed. A
    cleanup of other commits waits for the Client.
  - Never push. Permission to commit never includes permission to push.

In `independent` mode, pause and ask the Client in five cases:

1. Green fails after QC, and reverting the QC edits does not fix it.
2. A stage hits a "stop and ask" assumption.
3. HR reaches the firing limit: 3 workers of one role fired in one task.
4. A ticket needs to be created or closed.
5. A stage reaches the restart cap.

## Keep the context clean

- Before a compaction, give it a focus
  (`/compact keep stage 3 and the open failure, drop the exploration`).
- A new stage can start in a new session. The plan is written to run from
  a cold start, so a long stage does not carry the context of the previous
  one.

## Run alone

`/binc:execute <plan file> [stage N]` builds the stage, or the next stage
that has no commit. Its first output is the stage's **Result:** line and
the Machinist that builds it.

With `--instance <name>`, do "Your instance" of `/binc:chief-engineer`
before any `binc` command.
