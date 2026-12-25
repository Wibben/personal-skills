---
name: qc
description: "binc QC department. Runs a QC shift on a committed code change or a branch. The scope can be a plan stage, a ticket, an MR or PR description, or other notes. Read-only inspector crews propose edits in parallel, deletions included. The Chief Inspector rates each edit BETTER, SAME, or WORSE, and CLEANER, SAME, or MESSIER with complexity metrics. It applies only the edits that pass. A review shift returns findings as comments for a change of another author, and applies no edit. Use after each stage commit of a binc plan. Also use when the Client asks to QC or inspect a change or a branch, or types /binc:qc. Also use when the Client asks to clean up, fold, squash, reorder, or compact the commits of a branch. Trigger words: review, inspect, audit, check, or critique a change, a commit, a branch, or a PR."
argument-hint: "[--instance <name>] [--history] [--review] [branch] [ticket, MR, PR, or notes] [specialties]"
---

# binc QC

QC is quality control: it inspects the product, one change at a time.
Improving the process is a separate job, which HR's Process Engineer does.

A QC shift reviews one committed change or one branch with several
independent inspectors.
It applies only the edits that make the code better or cleaner. The shift
runs as a workflow, so the inspectors' reports stay out of your context.
Follow the company policy in [`policy.md`](../../policy.md).

When the Chief Engineer runs, it does every step in this skill. When
`/binc:qc` runs alone, the main session does the Chief Engineer's part.

## The crew

| Role | Job | Count |
|---|---|---|
| **Chief Inspector** | Judges each crew's edits when the crew reports, applies the edits that pass, and measures before and after | 1 worker: 1 judging call for each crew that proposes an edit, a design finding, or a missing-work note, plus 1 merge, and 1 Green call in a stage shift |
| **Line Inspectors** | Review the whole change, each from a different starting point: the scope, the diff, or the callers | 3 |
| **Specialist pair** | Two inspectors who review through one specialty, so the Chief Inspector can compare them | 2 per specialty |
| **Surveyor** | Reads the report of `binc qc survey`, and proposes reuse edits and design findings. The Chief Inspector judges its edits like a crew's | 1, in a branch shift and in the integration shift |
| **Record Clerk** | Reads each commit with its message, and returns notes on the message. It also proposes the groups for a cleanup: in the order of the history, and in a new order when one topic area is in two places. The Chief Inspector does not judge them | 1, in a branch shift and in the integration shift. It works alone in a history shift |

Each inspector is one worker. The role cards are `binc:inspector` and
`binc:chief-inspector`. Inspectors are read-only. They return edits as data (`file`, `old_text`,
`new_text`) and never write to the tree. Every inspector asks of each block
whether the scope needs it at all, and proposes to delete what the scope
does not need.

In a review shift, each Inspector is a Reviewer. It works from the card
`binc:reviewer`: it runs commands, returns findings, and edits nothing.
"A review shift" describes it.

## Specialties

Wiring Inspectors, Labellers, and Parts Clerks work every shift. A
`specialties` list adds crews to them. A `without` list turns off the
Labellers or the Parts Clerks. The Wiring Inspectors work every shift: the
workflow refuses `readability` in `without`. A shift has at most six
specialties. The keys and crew names are also in `workflow.js`, so change
both together.

| Key | Crew | Looks at |
|---|---|---|
| `readability` | Wiring Inspectors | names, length, nesting, tangled control flow |
| `docs` | Labellers | comments, docstrings, and docs that the change made wrong |
| `logic` | Calibrators | branches, boundaries, off-by-one errors, units |
| `errors` | Pipefitters | swallowed errors, cleanup on failure, leaks |
| `validation` | Test Engineers | test verdicts, skipped runs, exit codes, state restored on an error, time limits, the value card of each new test |
| `concurrency` | Timekeepers | races, shared state, re-entrancy, interrupts |
| `firmware` | Millwrights | `volatile`, registers, endianness, alignment, stack |
| `security` | Gate Guards | injection, secrets, untrusted input |
| `reuse` | Parts Clerks | helpers not used, copied blocks, values built twice, thin wrappers, a new library where the repository has its own way, new functions and tables against their siblings, helpers with one caller |
| `api` | Fitters | signatures, caller compatibility, unread fields |
| `performance` | Efficiency Engineers | hot-path allocations, quadratic loops, memory |
| `observability` | Gauge Readers | log and error messages, log strings that scripts search for |
| `data` | Shipping and Receiving | migrations, serialized formats, config keys |

## The verdict grid

The Chief Inspector first applies a scope gate. An edit to code that the change did
not touch becomes an out-of-scope note for the Client, never an edit. Then:

| | CLEANER | SAME | MESSIER |
|---|---|---|---|
| **BETTER** | take | take | take |
| **SAME** | take | drop | drop |
| **WORSE** | drop | drop | drop |

BETTER means the edit fixes a real defect. The Chief Inspector takes a
SAME edit with a `rule` or a `precedent` proof, with any cleanliness. Such
an edit makes the code meet a named rule, or do a task the way the
repository already does it. So an edit to only a comment, a docstring, or
white space can pass. CLEANER comes from
`binc qc metrics`: cyclomatic complexity, cognitive complexity,
nesting, parameter count, and length of each touched function, measured
with the edit applied in memory. It also counts the lines and the prose
of each changed file, and the comment blocks over a limit. It counts the
lines of the diff against the base too. The Chief Inspector compares the totals, the
count of functions over a limit, and the diff lines. Step 4 of
`judgePrompt` in [`workflow.js`](workflow.js) holds the rules that decide
CLEANER.

## Evidence for each verdict

The rules come from step 7 of the review procedure in the
`coding-standards` skill, which binc requires. This section adds how QC
runs them.

A judge favours output like its own, the edit it reads first, and long
reasons. So a verdict that takes an edit needs evidence that a command, a fact,
or a second trace gives, not only the judge's reading:

| Verdict | Proof | What the Chief Inspector runs at the merge |
|---|---|---|
| BETTER | `test`: an edit that adds a test, and a command | The command fails before the edit and passes after it |
| BETTER | `fact`: an active fact ID from a subject's digest | Nothing. The fact must not be under `## Check before use` |
| BETTER | `trace`: the input, each `file:line` step, and the wrong result. The report lists the edit as unconfirmed | Nothing. The report names the test or the run that would prove the edit |
| SAME and CLEANER | `same`: a command that runs the changed code | The command passes before and after the edit. Where it can, it also compares the old and the new function on the same inputs |
| SAME, any cleanliness | `rule`: one rule by file and heading, and a check command | The command shows the rule broken before the edit and met after it |
| SAME, any cleanliness | `precedent`: two or more `file:line` sites, and a command | It reads each site. The command passes before and after the edit |

- An edit without the proof that its verdict needs is not taken. An edit
  whose proof fails at the merge is undone.
- Step 7 of [Run a shift](#run-a-shift) runs the whole Green check after
  the merge. It shows that the
  rest of the code still works.
- The prompts in [`workflow.js`](workflow.js) give the inspectors and the
  Chief Inspector the other rules of a verdict: `inspectorPrompt`,
  `judgePrompt`, and `mergePrompt`.

## The integration shift

`/binc:execute` runs one integration shift after the last stage of a plan.
It runs `/binc:qc` with `mode: "plan"` over `<commit before Stage 1>..HEAD`,
with the plan file as the scope. Plan mode runs 3 Line Inspectors and no
specialty crews, because each stage already had its specialty crews. A
plan with the line `**Path:** quick` under its title has no integration
shift, because its stage shift reviewed the same diff. "A quick change"
in `/binc:execute` describes it. The Line Inspectors start from:

1. each **Result:** line against the code
2. each interface that one stage makes and a later stage uses
3. each **Green:** line and each verification row against what the code
   prints

Staff it with 5 inspectors and the Chief Inspector: the 3 Line Inspectors,
the Surveyor, and the Record Clerk. The 400-line split still applies.
Step 4 counts the lines and makes the parts for this shift too, and the
workflow refuses a part that is too large.

## Clean up

A cleanup folds each group of commits into one commit, and can put the
groups in a new order. It keeps the final tree, and it never changes a
pushed commit. It also removes what binc made for the work: its
worktrees, the branches of the recorded ones, and the scratch folders.
The Record Clerk proposes the groups. Before a cleanup, no worker runs,
the tree is clean, and the edits of the shift are committed, or the shift
applied none. The Chief Engineer does these steps:

1. **Permission.** At the end of a plan in `independent` mode, the
   Client's choice of the mode allows the cleanup of the plan's own
   commits, a new order included. In each other case, show the groups and
   ask the Client. In `staged` mode at the end of a plan, ask one question
   for both: the commit of the integration shift's edits, and the
   cleanup. Without that commit, change no commit, and do only step 8. A
   secondary instance with `tree: shared` never changes a commit. It
   reports the groups, and does only step 8.
2. **Base.** For a plan, the base is the commit before Stage 1, which is
   the base of the integration shift. For a branch, the base is the
   output of `binc qc cleanup --print-base --repo <tree>`. When
   `git rev-list --count <base>..HEAD` prints less than 2, do only step 8.
3. **Groups.** The result of the shift has `fold_groups`, in the order of
   the history. It can also have `reorder_groups`, where each group has
   its `paths`. Take `reorder_groups` when the result has them and the
   project has a check command. Otherwise, take `fold_groups`. With
   `parts`, take them from `shifts[0]`, because the Record Clerk works in
   the first part only. Write `{"groups": <groups>}` to
   `$qc/cleanup.json`. A commit of the integration shift's edits is newer
   than `commits.txt`. When the shift made that commit, add its hash to
   the last group of `fold_groups`. For `reorder_groups`, add its hash to
   the group whose `paths` hold most of its files. When one of its files
   is under the `paths` of no group, add the file to the `paths` of that
   group.
4. **Dry run.** Run this command. It prints one line for each group, and
   it removes nothing:

   ```bash
   binc qc cleanup --repo <tree> --base <base> --groups "$qc/cleanup.json" --dry-run
   ```

   - When it refuses a pushed commit, tell the Client, and do only
     step 8.
   - When it refuses `reorder_groups`, write `fold_groups` to
     `$qc/cleanup.json`, and run it again.
   - When it refuses the cover of `fold_groups`, run a history shift
     once, and use its groups. After a second refusal, tell the Client,
     and do only step 8.
   - When it prints a `long:` line, fix that message in
     `$qc/cleanup.json`, and run it again. The exception is project rules
     that give another commit format.
5. **Cold read.** Start one Inspector with each group's message and the
   diff of the group. For a group with `paths`, the diff is the output of
   `git diff <base> HEAD -- <paths>`. For each other group, it is the
   output of `git diff <range>`, for the range on the group's line of the
   dry run. The Inspector checks that each line of a message is true of
   the diff, and that the message leaves out no change. Fix each message
   in `$qc/cleanup.json` from its report.
6. **Clean up.** Run the command of step 4 with
   `--map "$qc/cleanup-map.json"` in place of `--dry-run`. For groups
   with `paths`, write the check command to `$qc/check.sh`, and add
   `--check "sh $qc/check.sh"`. The check command is the plan's full
   verification command, or the project's check command. Make the script
   exit with a status that is not 0 when a check fails. The tool runs it
   in a worktree of each new commit but the last one. It moves the branch
   only when each run passes. When a run fails, the tool changes nothing.
   Then write `fold_groups` to `$qc/cleanup.json`, and do steps 4 to 6
   again.

   The tool prints the old HEAD and the new HEAD. Then
   `git diff <old HEAD> HEAD` must print nothing. No other check runs
   after the cleanup, because the tree did not change. When the tool
   prints `qc_cleanup: no change`, it wrote no map. Then skip step 7.
7. **HR.** Run `binc hr remap "$qc/cleanup-map.json"`.
8. **Sweep.** The command of step 6 also removes what binc made. When
   step 6 did not run, run `binc qc cleanup --sweep --repo <tree>`. It
   removes these items, and prints one line for each item that it
   removes or keeps:
   - each worktree in the folder that holds the shift folders of the
     instance
   - each worktree that `binc qc cleanup --made` recorded, and its branch
   - the scratch folders in the state folder

   It keeps a worktree with a change that the tree of `--repo` does not
   hold. It never removes the tree of `--repo`, another worktree, or
   another branch. With `--dry-run`, it lists the items and removes
   nothing.
9. **Report.** Give the Client the groups, the old HEAD, the new HEAD,
   and each item that the tool removed or kept. binc makes no backup
   branch. To undo the cleanup, the Client runs
   `git reset --soft <old HEAD>`. The reflog of the branch keeps the old
   commits, for 30 days by default. binc never pushes the result.

## What the crews cover

The crews cover each maintainability part of ISO/IEC 25010:

| Part | Crews |
|---|---|
| Modularity | `api`, `reuse`, the Surveyor |
| Reusability | `reuse`, the Surveyor |
| Analyzability | `readability`, `docs`, `observability` |
| Modifiability | `readability`, Line Inspectors |
| Testability | `logic`, `errors`, `validation` |

## Run a shift

Each shift keeps its files in the repository's common git folder, where git
never tracks them:

```bash
qc="$(git rev-parse --path-format=absolute --git-common-dir)/binc/qc/<slug>"   # <slug>: the branch name with / replaced by -
mkdir -p "$qc"
```

In a secondary instance, the folder is `binc/qc-<instance name>/<slug>`,
so that two instances can review one branch at the same time. When
`binc state --use <name>` printed `tree: shared`, the shift does not edit
the tree of the session:

- In step 1, always create the worktree:
  `git worktree add --detach "$qc/worktree" <branch>`. If the worktree
  exists from an earlier shift, write its patch first, as the next bullet
  describes. Then remove it with
  `git worktree remove --force "$qc/worktree"`.
- In step 8, write the applied edits as a patch for the Client, and give
  its path in the report. Do not commit in that worktree.

  ```bash
  mkdir -p binc-out/<name>
  git -C "$qc/worktree" add -A
  git -C "$qc/worktree" diff --cached > binc-out/<name>/<slug>_qc.diff
  ```

1. **Find the tree to review.**
   - No branch given, or the branch is checked out here: the tree is the
     repository root.
   - The branch is checked out in another worktree (`git worktree list`):
     use that worktree.
   - Otherwise, create a worktree for it: `git worktree add "$qc/worktree"
     <branch>`. Your own checkout stays as it is.

   In the tree, `git status --porcelain` must show nothing, so that the QC
   edits are the only uncommitted change afterwards. If it shows changes,
   tell the Client that QC needs them committed, and stop. The tree stays
   clean for the whole shift. For a stage shift, no Toolmaker and no
   Machinist of the next stage in the same tree starts before the QC
   edits are in the stage commit. The rule is for one tree. A tiger team
   in another worktree continues, and so does the Toolmaker of the next
   stage in its ahead worktree.
2. **Find the base.**
   - A plan stage: the commit before the stage commit.
   - An MR or PR: `git merge-base <target branch> <branch>`. The target
     comes from the MR or PR.
   - Otherwise: `git merge-base <default branch> <branch>`. The default
     branch is in `git symbolic-ref refs/remotes/origin/HEAD`, or is `main`.
3. **Write the scope** to `$qc/scope.md`. Include each source that the
   Client gives, under its own heading:
   - a plan: its path, and the stage heading to review
   - a Jira ticket: fetch it with the Atlassian connector
   - a GitHub issue or PR: `gh issue view` or `gh pr view`, with
     `--json title,body` (add `baseRefName` for a PR)
   - an MR description or other text: copy it as the Client gives it
   - always the commit messages: `git log --format='%h %s%n%n%b'
     <base>..<branch>`
   - "Consumers": the repositories and the teams that run the changed
     tools. Take them from the project rules or the Client.
   - "Extension points": each **Extension point.** bullet of the stage or
     the plan under review, copied from a plan that the Client approved.
     A plan that binc executes is such a plan. Write "None." for each
     other shift. An MR, a PR, or a ticket description names no extension
     point.

   Then run `binc qc metrics --base <base> --repo <tree>` on the whole
   change. Under the heading "Change metrics", write its `totals`, its
   `diff_lines`, and each block over a limit from its `files` list. An
   inspector runs no command, so it reads them there.

   Write each source but the commit messages, and the "Change metrics",
   to `$qc/scope-head.md`. Then `$qc/scope.md` is that file, plus the
   heading "Commit messages" with the output of the `git log` command.

   If the only source is the commit messages, tell the Client that the scope
   is thin, and continue.
4. **Write the diff:** `git diff <base> <branch> > "$qc/change.diff"`.
   Reviewers find fewer defects past about 400 changed lines. So split a
   larger diff by file into parts of at most 400 lines. Run one shift for
   each part.

   Count the lines with `git diff --numstat <base> <branch>`. `diffLines`
   is the sum of the added column and the deleted column, so a line that
   the change modifies counts as 2. `diffFiles` is the number of files.
   The workflow refuses a diff of more than 500 lines in more than one
   file. One file of more than 400 lines cannot split by file, so it is
   one part. To split a diff:
   - Run
     `binc qc parts --base <base> --repo <tree> --scope-head "$qc/scope-head.md" --out "$qc"`,
     and give its output as `parts`.
   - Start one workflow run for all the parts. Give it `parts`: one
     entry for each part folder, in the order of the folder numbers.
   - The workflow reviews the parts at the same time. Then it merges
     them one after the other, in the order of the parts. So no call
     reads the tree while a merge changes it.

   Keep a code file and its test file in one part. For that reason only,
   a part can hold up to 500 lines. The workflow refuses a larger part in
   more than one file.

   The `scope.md` of a part is the scope of step 3, plus the heading "This
   part" with the files of the part. These are the files that a shift
   names.
5. **Staff the shift.** A shift with N specialties needs 3 + 2N
   inspectors and one Chief Inspector. N counts each default crew that
   `without` keeps, and each added crew key once. The workflow refuses
   an N over 6. Then turn off `reuse` with `without`. If N is still over
   6, ask the Client. Add 1 inspector for the Surveyor
   and 1 for the Record Clerk when step 6 gives their files. Staff a split
   diff once: each part runs with the same workers. A worker runs as one
   agent for each part that runs its crew. The reviews run at the same time, and the merges
   run one after the other. A history shift needs 1 inspector and no Chief
   Inspector.
   - **Size the shift to the change,** when the stage has no **QC.** line.
     A light shift has the Line Inspectors and the Wiring Inspectors: give
     `without` as `docs` and `reuse`. Run a light shift when the diff adds
     no line to a code file: the added column of `git diff --numstat` is 0
     for each code file. A line of a prompt string that the plan gives
     word for word is prose, not code. Keep the Labellers when the diff
     changes prose that the plan does not dictate: give `without` as
     `reuse` only. The plan dictates prose when the stage's Design or
     Details bullets give its text, or each rule that it states. Prose
     that describes code, such as a skill that explains a script, is not
     dictated. In
     each other case, run a full shift: each default crew, and the crews
     of the next bullet. The integration shift and the history shift do
     not change.
   - Add crews from the files in the diff. Add `firmware` for a C or C++
     file under a firmware path that the project rules name. Add
     `validation` and `errors` for a file that decides pass or fail: a
     test file, a test configuration, or a path that the project rules
     name. With `parts`, give these crews in the `specialties` of each
     part that holds a file of the rule. Only those parts run them. Count
     each crew key once in N. A **QC.** line still adds its crews to each
     part.
   - Take the models from the project's `finance.json`, as `/binc:finance`
     describes. Run Finance first if the project has none.
   - Give a crew its own model with one more entry in `models`. Its key
     is `inspector:<crew key>`, and it goes over the `inspector` entry
     for that crew only. The crew keys are the specialty keys, and
     `line`, `survey`, and `history`.
   - By default, the Labellers run on the least capable model of
     `finance.json`: the last one of its `models` list, at the effort
     of the `inspector` entry. Each other crew runs on the `inspector`
     entry.
   - Give no crew a model or an effort above the `inspector` entry. So
     the Chief Inspector ranks above each crew.
   - Keep the workers of the last shift while their records are clean.
     Hire the others with `binc hr hire inspector` and
     `binc hr hire chief-inspector`.
   - If no period is open, run `binc hr period start qc-<slug>` before
     the first worker reports. `period.json` in the state folder has an
     `end_timestamp` of `null` while a period is open. A shift that
     `/binc:execute` starts finds its period open.
6. **Start the workflow.** Call the Workflow tool with `scriptPath` set to
   `workflow.js` in this skill's folder, and these `args`:
   - `repo`: the tree from step 1
   - `base`, `diffFile`, `scopeFile`: the base commit, and absolute paths
   - `diffLines`, `diffFiles`: the counts of step 4
   - `parts`: `[{diffFile, scopeFile, diffLines, diffFiles}]`, one entry
     for each part folder of step 4. Give it in place of `diffFile`,
     `scopeFile`, `diffLines`, and `diffFiles` for a split diff.
     An entry can also hold `specialties`: the crew keys of that part only.
   - `specialties`: the keys to add to the defaults (`readability`, `docs`,
     and `reuse`), from the stage's **QC.** line, and from step 5 when the
     diff has no parts. Each part runs them
   - `without`: `docs`, `reuse`, or both, from the stage's **QC.** line,
     or from the size rule of step 5. Never `readability`
   - `standardsDir`: the folder of the `coding-standards` skill, if you have it
   - `projectRules`: absolute paths of the project's `CLAUDE.md`, each
     file in `.claude/rules/`, and each `feedback` memory in the
     project's memory folder. Omit it when there are none
   - `workers`: `{"inspector": [...], "chief-inspector": [...]}`, with the
     personnel file paths from step 5. The workflow throws if a count is
     wrong
   - `models`: `{role: {model, effort}}` from `finance.json`, and the crew
     entries of step 5
   - `mode`: `"plan"` for the integration shift at the end of a plan, and
     `"history"` for a history shift, and `"review"` for a review shift,
     as "A review shift" describes. Omit it for a stage or a branch
   - `green`: for a stage shift only, the command of the Green script, as
     "A stage shift" describes
   - `digests`: `[{subject, path}]`, from `binc consult brief` for each
     subject that the scope names, and for each subject whose sources
     cover a path in the diff. Compare the diff paths with the sources
     in `binc consult list`. Omit it when there are none
   - `survey`: the path of `$qc/survey.md`. Write the output of
     `binc qc survey --base <base> --repo <tree>` to it. The Surveyor
     reads it
   - `commitsFile`: the path of `$qc/commits.txt`. Write the output of
     `git log --stat -p <base>..<branch>` to it. The Record Clerk reads it

   Give `survey` and `commitsFile` for a branch shift and for the
   integration shift. Give neither for a stage shift, because
   `/binc:execute` already gets a cold read of the stage commit. With
   `parts`, the workflow gives both to the first part only.

   A history shift reviews only the commits, and the Record Clerk works
   alone. Give `mode: "history"`, `repo`, `base`, `scopeFile`,
   `commitsFile`, `workers`, and `models`, and skip step 4 and step 7. The
   base is the output of `binc qc cleanup --print-base --repo <tree>`. The
   scope holds the commit messages and each source that the Client gives,
   with no "Change metrics".

   The workflow gives an edit that several Inspectors propose to one
   judging call, and credits each of them.

   A crew that proposes no edit, no design finding, and no missing-work
   note gets no judging call. Its `out_of_scope` and `scope_stale` notes
   still reach the report. So a shift with N specialties uses
   at most 5 + 3N agents. The Surveyor and the Record Clerk add at most
   3: the Surveyor, its judging call, and the Record Clerk. This skill asks for that scale, which can exceed the default
   workflow size.

   If the Workflow tool refuses that path, because the session cannot
   read the plugin folder, copy `workflow.js` to `$qc/workflow.js`, and
   pass the copy as `scriptPath`.
7. Check the tree first. Run `git status --porcelain` in the tree. Each
   path must be the `file` or the `test_file` of an entry in `applied`.
   With `parts`, use the `applied` list of each entry in `shifts`.
   Revert each other tracked file with `git checkout -- <file>`, and
   delete each other file that git does not track. Then run the check.

   **Run the check once, in the tree.** Use the stage's **Green:** check,
   or the project's check command. If it fails, find the applied edit that
   causes it, and revert that file with `git checkout -- <file>`. The tree
   was clean before the shift, so this reverts QC edits only. Run the check
   again.
8. **Report** to the Client:
   - the design findings, ranked, before the edits
   - the edits applied and dropped, per crew
   - the metrics before and after
   - the change verdict of Line Inspector 1: whether the change is worth
     its size, with its numbers
   - the missing work and the out-of-scope notes
   - the stale scope claims: each claim in the scope that the diff does
     not support
   - each `commit_notes` note of the Record Clerk, with its proposed
     message
   - each group of `fold_groups` and of `reorder_groups`: its commits, its
     message, its paths, and its reason, which names the topic area
   - each `fact_conflicts` note: the code looks right, and a fact looks
     wrong. Ask the subject's Consultant to check the fact, as
     `/binc:consult` describes
   - any inspector that returned nothing
   - each file that step 7 reverted or deleted because no applied edit
     names it, or "none"
   - the worktree path, if step 1 created one

   With `parts`, the workflow returns `shifts`: one entry for each part,
   with its `diffFile` and the keys of one shift. Report each part.

   The QC edits stay uncommitted until the Client asks for a commit. Do not
   delete a worktree that holds QC edits. The sweep of
   [Clean up](#clean-up) removes the worktree when it holds no
   uncommitted change.
9. **Record each worker's task with HR.** The workflow returns
   `worker_reports`, one for each worker that ran in each part, and
   `workers_not_run`. The Chief Inspector has at most one entry for each shift.
   Its report is the summary of the shift that the merge call writes. When
   no edit passes, no merge runs, and the entry holds the report of one
   judging call. When no crew gets a judging call and the shift has no
   Green call, the Chief Inspector has no entry. Then its file is in
   `workers_not_run`. Record each entry as one task. Run
   `binc qc record <task output> <run folder> --commit <hash>`. The task
   output is the output file of the Workflow task of step 6. The run
   folder is `subagents/workflows/<run ID>/` in the session's transcript
   folder. When step 7 reverted a file, add `--reverted` with one count
   for each Chief Inspector entry, in part order. Each count is the
   number of files of that part that step 7 reverted. The command
   records:
   - an inspector: the `metrics` from its entry, `edit_taken`. The Record
     Clerk's task has `metrics: {}`, also in a history shift
   - the Chief Inspector: `qc_revert` as `[reverted, applied]`. `applied`
     is in its entry, and `reverted` is the count of files that step 7
     reverted. Add `escaped` as `[0, 1]`, and the stage's `commit`
   - When step 5 opened the period, run `binc hr period end` after the
     last report. Then run `binc hr review inspector` and
     `binc hr review chief-inspector`, and act on each line as
     `/binc:hr` describes.

## A stage shift

`/binc:execute` runs a stage shift on the stage commit, as soon as the
commit exists. So the review runs while the Green check runs. A stage
shift follows "Run a shift", with these differences:

- **The scope** of step 3 has the heading "Commands". Copy each command
  of the stage's **Green:** line under it, a `cmp` or a `grep` too, not
  only the tests. An Inspector runs no command, so it takes the command
  of each proof from there. The Chief Inspector rates an edit that makes
  one of these commands fail as WORSE.
- **`green`** is one more argument of step 6: the command that runs the
  Green script. The workflow runs it once, in one call of the Chief
  Inspector, while the Inspectors review. No judging call starts before
  that call returns. When the command fails, the workflow judges and
  applies nothing. It returns `green.passed` as false, and the last lines
  of the output in `green.output`.
- **The check** of step 7 is the Green script. It is the step "Green
  again" of the build loop. Skip it when the shift applied no edit and
  the tree check changed no file, because the Green call ran on the same
  tree.
- **The record** of step 9 waits for step 8 of the build loop, so that
  `commit` is the hash of the stage commit after the amend. The tokens of
  the label `Chief Inspector: Green` belong to the Chief Inspector's
  entry, and with `parts` to its entry of part 1. For a shift whose Green
  failed, record no `escaped` and no `commit`.
- **The commit** of the QC edits is step 7 of the build loop, which
  amends them into the stage commit. The sentence of step 8 of "Run a
  shift" that keeps the QC edits uncommitted does not apply.

## A review shift

A review shift reviews a change of another author, and returns its
findings to the Client as comments. It follows "Run a shift", with these
differences:

- **Intake.** Ask the Client once for every source: the ticket, each MR
  or PR description, the plan, and each page of notes. For a stack, also
  ask for the branches in order, and for the target branch. Start no
  worker before the Client answers.
- **The trees** of step 1. For one branch, step 1 applies. For a stack,
  create one detached worktree for each branch:

  ```bash
  git worktree add --detach "$qc/trees/<branch slug>" <branch>
  ```

  `<branch slug>` is the branch name with / replaced by -, as the
  `<slug>` of "Run a shift". `repo` is the tree of the top branch. For a
  stack, `<slug>` is the slug of the top branch.
- **The base** of step 2. In a stack, the base of a branch is the tip of
  the branch under it. The base of the first branch is the merge base
  with the target branch.
- **The scope** of step 3. Add the heading "Commands", with the exact
  commands that a Reviewer runs: the tests, the hooks, and the inputs
  that must pass and must fail. Under "Extension points", write "None.",
  unless the Client says that the Client approved the plan.
- **Check the tools** before step 5. Run each command of "Commands" once
  in each tree, before you staff the shift. One branch has one tree. A
  stack has one tree for each branch, and the commands of the scope of a
  branch run in the tree of that branch.
  - When a tool is missing, install it, or ask the Client.
  - Write each command the way that it works on this host.
  - Do not start the workflow while a command fails for a reason that is
    not the change.

  After the check, run `git status --porcelain` in each tree. It must
  print nothing. Remove each file that the commands made before you start
  the workflow. So the tree check of step 7 shows only what the shift
  changed.
- **The parts** of step 4. A stack has one or more parts for each branch,
  in the order of the stack. Each entry of `parts` gets `branch`, `repo`,
  and `base`. `binc qc parts` takes one base and one tree. So for a
  stack, write the part folders of each branch by hand, each with its
  `change.diff` and its `scope.md`.
- **The staff** of step 5. The count of Inspectors is the count of a
  normal shift without the Record Clerk, plus 1 for the Stack Reviewer of
  a stack. Each Inspector works from the card `binc:reviewer`. The size
  rule of step 5 applies. For a stack, also turn off `docs` and `reuse`,
  unless the Client asks for more crews. The Wiring Inspectors work in
  each review shift. The crew key of the Stack Reviewer is `stack`, so
  `inspector:stack` gives it its own model.
- **The workflow** of step 6. Give `mode: "review"`. Give no
  `commitsFile` and no `green`. Give `survey` only for one branch. For a
  stack, `base` is the base of the first branch, and each entry of
  `parts` gives its own `base`.
- **The tree check** of step 7. No Green check runs. `git status
  --porcelain` must print nothing in each tree. Revert each tracked file
  that it prints, delete each other file, and name each one in the
  report. The proof folder of each part is outside each tree, and it
  stays.
- **The findings file.** Run
  `binc qc findings new <run folder> binc-out/<slug>_findings.json`. In a
  secondary instance, the file and the review report go in
  `binc-out/<name>/`, as the patch of "Run a shift" does: run
  `mkdir -p binc-out/<name>` first. The tool prints two counts. Compare
  them with `findings` and `rejected` of the result. When they differ,
  stop, and tell the Client.
- **The report** of step 8. Run `binc qc findings report` on the findings
  file, and write its output to `binc-out/<slug>_review.md`, or to
  `binc-out/<name>/<slug>_review.md` in a secondary instance. Give the
  Client the path, the table of counts, and each blocker. Take each count
  and each status from the output of the tool. Never count by hand. Use a
  finding ID only for a finding of the file. Add no finding in the
  report: a problem that you see goes to the Client as a note outside the
  findings. Also report `change_verdict`, each `fact_conflicts` note, and
  each Reviewer that returned nothing.
- **The record** of step 9. A Reviewer's task has the `metrics` of its
  entry: `edit_taken`. A crew that reports no finding gets no verifying
  call, and each of its Reviewers has `edit_taken` of `[0, 0]`. A
  Reviewer's task has no metric only when the verifying call of its crew
  ran and returned nothing. The findings call runs in each review, so the
  Chief Inspector has one entry for the run, with `metrics: {}` and no
  `commit`. Its tokens are the sum of each label
  that holds `Chief Inspector`.
- **Patches.** Make a patch only when the Client asks, and only for the
  findings that the Client chooses. Run a normal shift on the branch of
  the findings. Its scope gets the heading "Chosen findings", with the
  path of the findings file, and the ID and the title of each chosen
  finding. Turn off `docs` and `reuse`. After the shift, set the status
  of each chosen finding with `binc qc findings set`:
  - `patched` when the shift applied each edit for it
  - `partly-patched` when the shift applied one edit for it and dropped
    another
  - no change when the shift applied no edit for it

  Then make the report again.

## Run alone

`/binc:qc [branch] [ticket, MR, PR, or notes] [specialties]` runs one
shift. Its first output is the report of step 8.

`/binc:qc --history [branch]` runs a history shift, and then
[Clean up](#clean-up).

`/binc:qc --review [branch] [sources]` runs a review shift. Its first
output is the intake question, or the report when the Client gave each
source.

With `--instance <name>`, do "Your instance" of `/binc:chief-engineer`
before any `binc` command.
