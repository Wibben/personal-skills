---
name: qc
description: "binc QC department. Runs a QC shift on a committed code change or a branch. The scope can be a plan stage, a ticket, an MR or PR description, or other notes. Read-only inspector crews propose edits in parallel, deletions included. The Chief Inspector rates each edit BETTER, SAME, or WORSE, and CLEANER, SAME, or MESSIER with complexity metrics. It applies only the edits that pass. Use after each stage commit of a binc plan. Also use when the Client asks to QC or inspect a change or a branch, or types /binc:qc. Trigger words: review, inspect, audit, check, or critique a change, a commit, a branch, or a PR."
argument-hint: "[branch] [ticket, MR, PR, or notes] [specialties]"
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
| **Chief Inspector** | Judges each crew's edits when the crew reports, applies the edits that pass, and measures before and after | 1 worker: 1 judging call per crew, plus 1 merge |
| **Line Inspectors** | Review the whole change, each from a different starting point: the scope, the diff, or the callers | 3 |
| **Specialist pair** | Two inspectors who review through one specialty, so the Chief Inspector can compare them | 2 per specialty |

Each inspector is one worker. The role cards are `binc:inspector` and
`binc:chief-inspector`. Inspectors are read-only. They return edits as data (`file`, `old_text`,
`new_text`) and never write to the tree. Every inspector asks of each block
whether the scope needs it at all, and proposes to delete what the scope
does not need.

## Specialties

Wiring Inspectors and Labellers work every shift unless the plan turns them
off. A `specialties` list adds crews to them, and a `without` list turns
them off. A shift has at most five specialties. The keys and crew names are also
in `workflow.js`, so change both together.

| Key | Crew | Looks at |
|---|---|---|
| `readability` | Wiring Inspectors | names, length, nesting, tangled control flow |
| `docs` | Labellers | comments, docstrings, and docs that the change made wrong |
| `logic` | Calibrators | branches, boundaries, off-by-one errors, units |
| `errors` | Pipefitters | swallowed errors, cleanup on failure, leaks |
| `concurrency` | Timekeepers | races, shared state, re-entrancy, interrupts |
| `firmware` | Millwrights | `volatile`, registers, endianness, alignment, stack |
| `security` | Gate Guards | injection, secrets, untrusted input |
| `reuse` | Parts Clerks | helpers not used, copied blocks |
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

BETTER means the edit fixes a real defect. CLEANER comes from
`binc qc metrics`: cyclomatic complexity, cognitive complexity,
nesting, parameter count, and length of each touched function, measured
with the edit applied in memory. The Chief Inspector compares the totals
and the count of functions over a limit. A deletion that keeps behaviour
is CLEANER.

## Evidence for each verdict

The rules come from step 7 of the review procedure in the
`coding-standards` skill, which binc requires. This section adds how QC
runs them.

A judge favours output like its own, the edit it reads first, and long
reasons. So a verdict that takes an edit needs evidence that a command or
a fact gives, not only the judge's reading:

| Verdict | Proof | What the Chief Inspector runs at the merge |
|---|---|---|
| BETTER | `test`: an edit that adds a test, and a command | The command fails before the edit and passes after it |
| BETTER | `fact`: an active fact ID from a subject's digest | Nothing. The fact must not be under `## Check before use` |
| SAME and CLEANER | `same`: a command that runs the changed code | The command passes before and after the edit. Where it can, it also compares the old and the new function on the same inputs |

- An edit without the proof that its verdict needs is not taken. An edit
  whose proof fails at the merge is undone.
- Step 7 of [Run a shift](#run-a-shift) runs the whole Green check after
  the merge. It shows that the
  rest of the code still works.
- The Chief Inspector writes its analysis before each verdict, and picks
  one error type from a fixed list.
- Each crew's edits reach the Chief Inspector in a shuffled order.
- An edit that deletes a test or an assertion is WORSE. So is an edit
  that makes an assertion weaker. The scope can say that the Client
  approved such an edit.
- Code more generic than the scope needs is over-engineering, which is a
  defect.
- Finance gives the Chief Inspector a model that ranks above the
  inspectors' model.

## Tests that tell right from wrong

- A test proof names `fails_with`: the failure that the edit's reason
  predicts. At the merge, the test must fail with that text before the
  edit. An import error or a syntax error is not a proof.
- The scope Line Inspector imagines two wrong builds that look right, for
  each test that the change adds or relies on. A test that would pass on
  both is weak, and becomes a missing-work note.
- An inspector that finds a defect searches the scope for the same defect
  elsewhere, and proposes one edit for each place.
- A structure that the scope names as an extension point stays. An edit
  that deletes it or collapses it into a flag is out of scope.

## The integration shift

`/binc:execute` runs one integration shift after the last stage of a plan.
It runs `/binc:qc` with `mode: "plan"` over `<commit before Stage 1>..HEAD`,
with the plan file as the scope. Plan mode runs only 3 Line Inspectors,
because each stage already had its specialty crews. They start from:

1. each **Result:** line against the code
2. each interface that one stage makes and a later stage uses
3. each **Green:** line and each verification row against what the code
   prints

Staff it with 3 inspectors and the Chief Inspector. The 400-line split
still applies.

## What the crews cover

The crews cover each maintainability part of ISO/IEC 25010:

| Part | Crews |
|---|---|
| Modularity | `api`, `reuse` |
| Reusability | `reuse` |
| Analyzability | `readability`, `docs`, `observability` |
| Modifiability | `readability`, Line Inspectors |
| Testability | `logic`, `errors` |

## Run a shift

Each shift keeps its files in the repository's common git folder, where git
never tracks them:

```bash
qc="$(git rev-parse --path-format=absolute --git-common-dir)/binc/qc/<slug>"   # <slug>: the branch name with / replaced by -
mkdir -p "$qc"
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
   tell the Client that QC needs them committed, and stop.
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

   If the only source is the commit messages, tell the Client that the scope
   is thin, and continue.
4. **Write the diff:** `git diff <base> <branch> > "$qc/change.diff"`.
   Reviewers find fewer defects past about 400 changed lines. So split a
   larger diff by file into parts of at most 400 lines. Run one shift for
   each part.
5. **Staff the shift.** A shift with N specialties needs 3 + 2N
   inspectors and one Chief Inspector.
   - Take the models from the project's `finance.json`, as `/binc:finance`
     describes. Run Finance first if the project has none.
   - Keep the workers of the last shift while their records are clean.
     Hire the others with `binc hr hire inspector` and
     `binc hr hire chief-inspector`.
6. **Start the workflow.** Call the Workflow tool with `scriptPath` set to
   `workflow.js` in this skill's folder, and these `args`:
   - `repo`: the tree from step 1
   - `base`, `diffFile`, `scopeFile`: the base commit, and absolute paths
   - `specialties`: the keys to add to the default two
   - `without`: the default keys to turn off, from the stage's **QC.** line
   - `standardsDir`: the folder of the `coding-standards` skill, if you have it
   - `workers`: `{"inspector": [...], "chief-inspector": [...]}`, with the
     personnel file paths from step 5. The workflow throws if a count is
     wrong
   - `models`: `{role: {model, effort}}` from `finance.json`
   - `mode`: `"plan"` for the integration shift at the end of a plan. Omit
     it for a stage or a branch
   - `digests`: `[{subject, path}]`, from `binc consult brief` for each
     subject that the scope names. Omit it when there are none

   A shift with N specialties uses 5 + 3N agents. This skill asks for that
   scale, which can exceed the default workflow size.
7. **Run the check once, in the tree.** Use the stage's **Green:** check,
   or the project's check command. If it fails, find the applied edit that
   causes it, and revert that file with `git checkout -- <file>`. The tree
   was clean before the shift, so this reverts QC edits only. Run the check
   again.
8. **Report** to the Client:
   - the edits applied and dropped, per crew
   - the metrics before and after
   - the missing work and the out-of-scope notes
   - each `fact_conflicts` note: the code looks right, and a fact looks
     wrong. Ask the subject's Consultant to check the fact, as
     `/binc:consult` describes
   - any inspector that returned nothing
   - the worktree path, if step 1 created one

   The QC edits stay uncommitted until the Client asks for a commit. Do not
   delete a worktree that holds QC edits. When the Client is done with it,
   tell the Client to run `git worktree remove "$qc/worktree"`.
9. **Record each worker's task with HR.** The workflow returns
   `worker_reports`, one for each worker that ran, and `workers_not_run`.
   For each report, run `binc hr report <worker> <json>`, as `/binc:hr`
   describes:
   - an inspector: the `metrics` from its entry, `edit_taken`
   - the Chief Inspector: `qc_revert` as `[reverted, applied]`. `applied`
     is in its entry, and `reverted` is the count of files that step 7
     reverted. Add `escaped` as `[0, 1]`, and the stage's `commit`
   - `tokens`: run `binc hr tokens <run folder>`. The run folder is
     `subagents/workflows/<run ID>/` in the session's transcript folder.
     The Chief Inspector's tokens are the sum of every label that starts
     with "Chief Inspector".

## Run alone

`/binc:qc [branch] [ticket, MR, PR, or notes] [specialties]` runs one
shift. Its first output is the report of step 8.
