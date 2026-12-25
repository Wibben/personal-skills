---
name: execute
description: "binc Execution department. Builds an approved binc plan stage by stage. For each stage it staffs a Machinist and builds the stage. Then it commits as the execution mode allows, runs a QC shift with the stage's Green check, and runs Green again. Use when the Client says \"execute stage N\" or \"execute the plan\", or types /binc:execute. Trigger words: implement, build, code, carry out, or continue a plan, or a stage or phase."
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

Do these steps for each stage. The stages run in number order, or as
tiger teams, as [Tiger teams](#tiger-teams) describes.

1. **Staff.** Take the models from `finance.json`, and staff one
   Machinist, as `/binc:finance` and "Hire" in `/binc:hr` describe. If no
   period is open at the start of the plan, run
   `binc hr period start <plan slug>`. On a plan with more than 3 stages,
   end the period and start a new one every 3 stages.
   - Before the first worker of the stage starts, `git status --porcelain`
     must show nothing. If it shows a change, stop and ask the Client.
     Step 1 of "Run a shift" in `qc/SKILL.md` gives the rule on overlap.
2. **Tools.** When the stage adds or changes behaviour that a test can
   check, staff a Toolmaker first. When `git worktree list` shows the ahead
   worktree of this stage, land its tests in place of a new Toolmaker
   run, as
   [The Toolmaker one stage ahead](#the-toolmaker-one-stage-ahead)
   describes. Run `binc hr bind <worker> binc:toolmaker
   --paths <test globs> <state>/scratch/<stage>-tools/**`, with the last
   glob as an absolute glob. That folder is the Toolmaker's scratch
   folder, for the wrong builds that it tries its tests on. Never add it
   to a Machinist's binding or brief. Start the Toolmaker with the stage
   heading, the plan path, and the path of its scratch folder. When it
   reports, run its tests
   once. Each one must fail, with the failure that names the missing
   behaviour. When its report names a gap, such as a case that no test
   can reach or a case that the plan does not decide, act on it before
   the build. Put the seam that a test needs in the Machinist's brief, or
   ask the Client. Resume the Toolmaker with each decision, so that a
   test checks it and fails before the build. A stage with no testable behaviour, such as docs only, skips
   this step. The test globs come from the place that the plan's
   "Staging" section names. When it names none, use the test file that the
   project tracks for the code of the stage, such as `hr_test.py` for
   `hr.py`. When the project tracks none, the tests go outside the
   repository: bind the Toolmaker to the absolute glob
   `<state>/handoffs/<stage>/**`, as "Tests" in `policy.md` describes.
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
   it. Start and watch each worker of the stage, as "Bind and start a
   live worker" and "Watch" in `/binc:hr` describe. Run the watch also
   before the commit of step 4. When a stage splits into parts, follow
   [Split stages](#split-stages).
4. **Commit.** When the Machinist reports, do these steps in order:
   - For a stage with frozen tests, run
     `binc tests check <state>/handoffs/<stage>/tests.json`. A `changed:`
     or a `gone:` line means that the Machinist changed a test: the stage
     fails, and starts again.
   - A Machinist report with no `past_plan` list is not complete: ask the
     Machinist for the list. Send each item that guards data or a rule
     of the Client to the Toolmaker of the stage. The Toolmaker writes
     one test for each such item, and the test passes on the build. The
     stage commit holds these tests. Each other item gets no test. For
     a split stage, do this step after the Foreman reports.
   - Stage the change with `git add -A`. `git diff --cached --name-only`
     must show only paths of the Machinist's and the Toolmaker's
     bindings. Take each other path out of the tree first. So the tree is
     clean for the QC shift.
   - Commit the stage as the mode allows (see [Modes](#modes)). The
     commit comes before the Green check, so that QC reviews the commit
     while Green runs. Use the commit-message format of the
     `coding-standards` skill. Write the draft from the output of
     `git diff --cached --stat` and `git diff --cached`, not from the
     reports or the plan. Each claim of the message names a change that
     a hunk shows. Each changed file, tests and refactors included,
     falls under one bullet of the message. Before
     you commit, get a cold read. Write the draft message and the output
     of `git diff --cached` to two files in `<state>/handoffs/<stage>/`.
     Start one Inspector with the two paths and the tree of the stage,
     because an Inspector has no shell. The main tree can be at another
     commit. Fix
     the message from its report. Then run
     `binc message check <file>` on the file of the draft message, and fix
     each `long:` line, unless the project rules give another commit
     format.
   - When the next stage qualifies, start its Toolmaker in the ahead
     worktree now. Follow
     [The Toolmaker one stage ahead](#the-toolmaker-one-stage-ahead).
5. **QC shift with Green.**
   - Make the shift folder with `mkdir -p "$qc"`, as "Run a shift" in
     `qc/SKILL.md` does. Write the Green script with
     `python3 <skillDir>/scripts/plan_tool.py green <plan file> <N> > "$qc/green.sh"`.
     `<skillDir>` is the `staged-plan` skill's folder. Add the command of
     each test that the Toolmaker wrote outside the repository. So the
     script exits 0 only when Green passes. When `green` refuses the line,
     write the script by hand.
   - Run `/binc:qc` on the stage commit, as "A stage shift" in
     `qc/SKILL.md` describes. Give `green` as `sh` and the absolute path
     of the Green script. The scope is the plan file and the stage
     heading. Pass the specialties that the stage's **QC.** line adds as
     `specialties`, and the defaults that it turns off as `without`. A
     stage cannot turn off `readability`. When the stage has no **QC.**
     line, size the shift as step 5 of `qc/SKILL.md` describes. Add the
     digests of the stage's subjects.
   - **A fault of the Green call.** Read `green.output` first. An output
     that starts with `REFUSED`, or that is
     `The Green call returned nothing.`, comes from the Green call and
     not from the build. It is not a build failure. Stop and ask the
     Client. Record no `green_first_try` metric. Do not send the output
     to the Machinist, and do not start the stage again. Do not run the
     shift again before the Client answers.
   - **Green fails.** In each other case, `green.passed` of the first
     shift of the stage is the Machinist's `green_first_try` metric.
     When it is false, the shift judged and applied nothing. Send the
     Machinist `green.output`, and let it fix the build. This is not a
     new start: do not run `binc hr restart`, and keep the stage commit.
     Stage the fix with the check of step 4, and fold it into the stage
     commit with `binc commit amend`. Both modes allow this amend. Then
     do this step again with a new workflow run. Do not resume the
     failed run, because its review read the old change.
   - **A new start of the stage.** It follows a failed attempt that a fix
     does not save, a reset, or a firing. A fix does not save an attempt
     when Green fails again after the fix. Do not pile corrections on
     such an attempt. Start again from the stage with what you learned.
     Do these steps in order:
     - Run `binc hr restart <stage>`, with `stage-<N>` as the stage.
       When the command exits 1, the stage reached the cap of 2
       restarts: stop and ask the Client. When the Client says to
       continue, run it with `--reset`.
     - When the stage commit exists, take it back with
       `git reset --soft HEAD~1`. Then run `git add -A`, so that the
       index holds the whole stage.
     - Save the change with
       `git diff --cached HEAD > <state>/handoffs/<stage>/attempt.diff`.
       On a `RESET` line, run `binc hr reset` now, and on a firing, run
       `binc hr fire`, each with `--tree`. So the handoff holds the whole
       stage.
     - Discard the change with `git restore --staged --worktree -- .`.
       Then `git status --porcelain` shows nothing, so the check of
       step 1 holds. The new agent builds from a clean tree, and reads
       the handoff.
   - For a split stage, the Foreman already ran Green. Start the shift
     without `green`.
6. **Green again.** Step 7 of `qc/SKILL.md` runs the Green script on the
   QC edits. Skip the run when the shift applied no edit and the tree
   check changed no file. If it fails, revert the QC edit that causes it,
   as `qc/SKILL.md` describes.
7. **Commit the QC edits.** Both modes allow this amend. The stage commit
   is the most recent commit and is not pushed, so fold the edits into it
   with `binc commit amend --all`. QC edits can make the message stale,
   so get a second cold read. Write the output of `git show HEAD` to a file in
   `<state>/handoffs/<stage>/`, give the Inspector its path, and fix the
   message. When the cold read changes the message, amend it with
   `binc commit amend --message <file>`, run
   `git log -1 --format=%B | binc message check -`, and fix each `long:`
   line with one more amend.
8. **Record.** Run `binc hr report` for each worker of the stage, with its
   metric and the stage's `commit`. When step 7 has an amend to make,
   record after it, so that `commit` is the hash that the stage keeps.
   Record the QC workers of the shift now too, as step 9 of `qc/SKILL.md`
   describes. Leave `tokens` out: HR takes the
   tokens of a bound worker from the ledger, as `/binc:hr` describes.
   The Machinist's metric is `green_first_try`. The Toolmaker's metric is
   `fail_to_pass`: each of its tests that fails before the build and
   passes after the stage's Green run, out of the tests that it wrote.
   The Machinist's record carries its `past_plan` list, and a test of a
   `past_plan` item does not count in `fail_to_pass`.
   The Machinist, the Foreman, and the Toolmaker also get `escaped` as
   `[0, 1]`. A later Debug root cause can change it, as `/binc:debug`
   describes. At the end of each period, run `binc hr review`. In
   `staged` mode, stop here: report the stage to the Client, and do not
   start the next stage before the Client asks.

When the plan's Work items list tickets, run `/binc:pm` at three
milestones. They are each stage commit (step 4), each QC shift (step 5),
and the end of the plan, after the cleanup. At the end of the plan, give the
Project Manager the new commit of each stage from the map file of the
cleanup. When the cleanup changed no commit, give the recorded stage commits.

After the last stage, do these steps in this order. A quick change drops
some of them, as [A quick change](#a-quick-change) describes.

1. Run the plan's full verification command.
2. Run the integration shift: `/binc:qc` with `mode: "plan"` over the
   whole plan, as `qc/SKILL.md` describes. Commit its edits as the mode
   allows.
3. Clean up the plan's commits and what binc made, as "Clean up" in
   `qc/SKILL.md` describes.
4. When the plan's Work items list tickets, run the last `/binc:pm`
   milestone: "The work is done".
5. Run `binc hr period end`, and run `binc hr review`. Then run
   `binc finance payroll`, and show its output to the Client in a code
   block, with no line changed. For a plan with more than one period,
   give `--period` once for each period.
6. Start the Process Engineer, as `/binc:hr` describes. Then retire the
   plan. Move everything that must survive into the spec, the design doc,
   or the project's guidelines. Then ask the Client before you delete the
   plan.

When a stage hits a question, start one Researcher as the Design skill
describes in "Research mid-stage". When a Machinist ends its turn with a
`CONSULT` message, ask the Consultant as `/binc:consult` describes. Then
send the Machinist an `ANSWER` message.

## Split stages

Some stages split into parts that several Machinists build at the same
time, each in its own worktree. For a stage that splits, read
[`references/split-stages.md`](references/split-stages.md), and do its
steps.

## The Toolmaker one stage ahead

The Toolmaker of stage N+1 can write its tests while the QC shift of
stage N runs. It works in an ahead worktree, so the main tree stays clean
for the QC shift. binc keeps no mark in the plan file. The ahead worktree
shows that tests wait, and uncommitted tests in the main tree show that
they landed.

1. **When.** Stage N+1 qualifies when each of these is true. A quick
   change has one stage, so it never qualifies.
   - The mode is `independent`, and the instance is the primary
     instance. In `staged` mode, the build loop stays serial.
   - Stage N and stage N+1 are on the main line, and stage N+1 is no
     sync stage.
   - Stage N+1 has behaviour that a test can check.
2. **Start.** Do these steps after the commit of step 4 of stage N, and
   before the QC shift of step 5:
   1. Run `binc ahead start <plan file> <N+1>` in the main tree. The last
      line of its output is the path of the ahead worktree. The worktree
      holds the build of stage N, so each test fails for the reason that
      stage N+1 is missing. When the command refuses, it prints
      `ahead: <reason>` and exits 1. Then stage N+1 does step 2 of the
      build loop with no ahead worktree.
   2. Bind the Toolmaker with `--tree <worktree>`, the test globs of
      stage N+1, and the absolute scratch glob
      `<state>/scratch/stage-<N+1>-tools/**`. Step 2 of the build loop
      gives the form of the command and the test globs.
   3. Start the Toolmaker in the background with the heading of stage
      N+1, the plan path, the path of its scratch folder, and the
      worktree. The brief tells it to start each Bash command with
      `cd <worktree>`.
   4. Run `binc hr bound <worker>`. Then start the QC shift.
3. **While it runs.** A fix that Green needs does not wait. Work of
   stage N that needs the Toolmaker waits for its report. That work is
   the missing work of the QC shift, and a new start of the stage. A new
   start of stage N keeps the ahead worktree of stage N+1. It starts no
   second one after the new commit.
4. **Land.** In step 2 of stage N+1, after the check of step 1, do these
   steps in order:
   1. Wait for the report of the ahead Toolmaker.
   2. Run
      `binc ahead land --out <state>/handoffs/stage-<N+1>/ahead <plan file> <N+1>`
      in the main tree. It prints one line for each file that the
      Toolmaker changed: `landed: <path>`, `merged: <path>`, or
      `conflict: <path>`. The last line gives the counts. For a
      conflict, it leaves that path of the main tree as it is, and copies
      the Toolmaker's file to the same path in the `--out` folder. It
      still lands and merges the other files. It never
      deletes a file of the main tree. It removes the ahead worktree, and
      exits 1 when a conflict exists.
   3. Bind the Toolmaker again to the test globs of stage N+1 in the
      main tree, with no `--tree`: `land` removed the tree of its
      binding.
   4. Run each test once, as step 2 describes. Each one must fail, with
      the failure that names the missing behaviour.
5. **Revise.** A mismatch is a `conflict:` line, a test that passes, or
   a test that fails for another reason. It shows that the QC edits or a
   fix of stage N changed what the test relies on. The Toolmaker has the
   binding of part 4. Resume it with `SendMessage`, with the lines of
   `land`, the `--out` folder, and the output of the tests. After a
   restart of the session, start a new Toolmaker agent with the brief of
   step 2 and the same inputs. Then check the tests again.
6. **A cold start.** At the start of a stage in a new session,
   `git worktree list` can show the ahead worktree of that stage. No
   Toolmaker runs there, so land it with no wait. The Toolmaker then
   writes each test that is missing, in step 2. An ahead worktree of
   another stage stays.
7. **Limits.**
   - A tiger team stage keeps the Tools step of the build loop.
   - A split stage changes nothing. The Toolmaker starts at the stage
     commit, and its tests land before the parts of the next stage
     start. The sweep of a split stage runs before the stage commit, so
     it finds no ahead worktree.
   - For tests outside the repository, the Toolmaker's test glob is
     `<state>/handoffs/stage-<N+1>/**`, and `land` has no file to move.
   - When the ahead run ends before step 8 of stage N, the record of
     stage N holds its tokens. Each run still counts once in the totals
     of the worker.

## Tiger teams

A plan can put independent stages in tiger teams, as the `staged-plan`
skill describes. When the mode is `independent`, the instance is the
primary instance, and the plan has a `**Tiger team:**` line, read
[`references/tiger-teams.md`](references/tiger-teams.md), and do its steps.
In each other case, build the stages in number order. Then a sync stage
is only its **Green:** check.

## A quick change

A plan with the line `**Path:** quick` under its title is a quick change.
The Chief Engineer sends a small change down this path, as "Routing" in
`/binc:chief-engineer` describes.

The [build loop](#build-loop) does not change. The Toolmaker's test fails
first, the Machinist builds, and the cold read comes before the commit.
The QC shift runs with the Green check, at the size that step 5 of
`qc/SKILL.md` gives. A quick change gets the same crews as each other
change of its size. Green runs again, the second cold read follows an
amend, and HR records each worker.

After the stage, the list of "After the last stage" drops three things.
The stage shift reviewed the same diff, and one commit has nothing to
fold:

- Step 2, the integration shift.
- The fold of the commits in step 3. Do only step 8 of "Clean up" in
  `qc/SKILL.md`: the sweep of what binc made.
- The start of the Process Engineer in step 6. The next plan's Process
  Engineer reads the records of the quick change. Retire the plan as
  step 6 describes.

The other steps stay: the full verification command, the last `/binc:pm`
milestone, `binc hr period end`, `binc hr review`, and `binc finance payroll`.

**Leave the quick path** after the stage commit in two cases:

- `git diff --numstat` of the commit shows more than 400 changed lines.
- The commit changes code of case 2 of "Routing": code that guards,
  locks, or shares state between processes.

Then delete the line `**Path:** quick` from the plan, and run the whole
list of "After the last stage".

## Modes

The Client picks the mode when execution starts. Otherwise, the
`execution_mode` option gives it: `${user_config.execution_mode}`. The
default is `staged`.

- **`staged`:** binc builds one stage, and then waits for the Client. The
  Client reviews the finished stage.
  - "Execute stage N" allows the whole stage: the stage commit when the
    Machinist reports, the QC shift with the Green check, the second
    Green run, and each amend of the stage commit. The amends are a fix
    that Green needs, and the QC edits after the second cold read.
  - After the stage, stop. Do not start stage N+1 before the Client
    asks. Other follow-up fixes stay uncommitted until the Client asks.
  - The cleanup of the plan's commits waits for the Client's approval too.
    Show the groups, and ask.
- **`independent`:** the Client's choice of this mode is blanket
  permission to commit for this plan's stages, as the git rules allow.
  - Commit each stage when the Machinist reports. Amend a fix that Green
    needs into that commit. Each stage ends with its QC shift and a
    second Green run. Then fold the QC edits into the stage commit, and
    start the next stage, until the plan is done.
  - Missing work that the stage's QC shift finds in the stage's own diff
    is a follow-up of the same stage. Do it after step 7 of the build
    loop, and before step 8. The Toolmaker writes its cases, the
    Machinist builds it, and the Green script runs again. Then fold it
    into the stage commit with `binc commit amend`. Never add it to a
    later stage.
  - The choice of this mode also allows the cleanup of the plan's commits
    ("Clean up" in `qc/SKILL.md`), a new order included, at the end of the
    plan. This covers only this plan's own commits that are not pushed. A
    cleanup of other commits waits for the Client.
  - The choice of this mode also allows each sync of
    [tiger teams](#tiger-teams): its rebase and its fast-forward. This
    covers only this plan's own commits that are not pushed.
  - Never push. Permission to commit never includes permission to push.

In `independent` mode, pause and ask the Client in six cases:

1. Green fails after QC, and reverting the QC edits does not fix it.
2. A stage hits a "stop and ask" assumption.
3. HR reaches the firing limit: 3 workers of one role fired in one task.
4. A ticket needs to be created or closed.
5. A stage reaches the restart cap.
6. A sync fails: a conflict, or a failed **Green:** check of the sync
   stage.

## Run alone

`/binc:execute <plan file> [stage N]` builds the stage, or the next stage
that has no commit. Its first output is the stage's **Result:** line and
the Machinist that builds it.
