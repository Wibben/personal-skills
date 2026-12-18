---
name: hr
description: "binc HR department. Hires named workers for binc roles, binds each live worker to its scope, and watches it while it runs. Records performance reports, reviews KPIs at the end of a period, and fires workers that fail. Use when a binc department staffs a role, when a worker reports, or when the Client asks to hire, review, or fire binc workers. Trigger words: hire, staff, assign, review, or fire a worker, or KPIs and performance."
---

# binc HR

HR keeps a personnel file for each named worker of the project. It hires,
binds, watches, reviews, and fires workers. Follow the company policy in
[`policy.md`](../../policy.md).

When the Chief Engineer runs, it does every step in this skill. When
`/binc:hr` runs alone, the main session does the Chief Engineer's part.

## The files

HR keeps its files in the project's state folder. `binc state` prints the
path.

| File | Holds |
|---|---|
| `personnel/<department>/<ROLE>-<Name>.md` | One worker: a header, at most 40 lines of standing notes, and the performance log |
| `personnel/<department>/_lessons-<ROLE>.md` | At most 40 lessons of the role, the most recently supported first |
| `alumni/` | The files of fired workers |
| `ledger/<session_id>.jsonl` | One line for each subagent event. The hooks write it |
| `bindings.json` | Each worker's agent type, scope globs, and claimed agent ID |
| `period.json` | The current performance period, and the names of the ended ones |
| `handoffs/` | Fired workers' partial work, Consultant answers, and split-stage reports |
| `ledger/current` | The ID of the session that wrote the ledger last |
| `personnel/office/` | The Chief Engineer's file |

`<worker>` is always the personnel file path that `binc hr hire` prints.
Use that full path in every command.

`binc hr chief-engineer` prints the Chief Engineer's file in
`personnel/office/`. It names the Chief Engineer on first use in the
project. HR does not judge or fire the Chief Engineer.

## Hire

1. Run `binc hr hire <role>`. It prints the new worker's file path.
2. Put that path in the worker's brief. The worker reads the file first.

A hire gets a random name that the project never used, and the role's
lessons as standing notes. Keep a worker across tasks while its record is
clean. Hire again only when the role has no worker, or after a firing.

## Bind and start a live worker

The roles with `live: true` in `roles.json` run bound. A bound worker can
edit only the paths in its binding.

1. Run `binc hr bind <worker> <agent_type> --paths <glob>...`.
   - `<agent_type>` is the agent that runs the worker, such as
     `binc:machinist`.
   - A relative glob is relative to the worker's worktree root. `**`
     matches across folders, and `*` matches inside one folder. An
     absolute glob matches an absolute path.
   - Add `--allow-test-changes` only when the Client approved that the
     stage deletes or weakens a test.
2. Start the agent.
3. Run `binc hr bound <worker>`. It exits 0 and prints the agent ID when
   the ledger shows the agent that claimed the binding. It exits 1 after
   `--timeout-s` seconds. The default is 60.
4. Start the next worker of the same agent type only after step 3.

Each `SubagentStart` claims the oldest open binding of its type. So start
workers of one type one at a time, also when they run in parallel.

## Watch

Run `binc hr watch` in the background while live workers run. It follows
the session's ledger and prints one line for each event:

| Event | Cause | Line |
|---|---|---|
| `scope` | An edit, or a file that a Bash command changes, outside the bound paths | `BREACH <worker> scope <paths>` at once |
| `tests` | An edit that leaves a test file with fewer tests or assertions, or a Bash command that deletes a test file | `BREACH <worker> tests <paths>` at once |
| `repeat-fail` | The same command fails 3 times in a row, with no file change between | `STRIKE` or `BREACH` |
| `stalled` | 40 tool calls with no file change | `STRIKE` or `BREACH` |
| `unsafe` | A command that the scope guard blocked: a push, `git reset --hard`, `git clean`, or a recursive `rm` | `STRIKE` or `BREACH` |

The first `repeat-fail`, `stalled`, or `unsafe` event of a worker in a
period is a `STRIKE`. The next one is a `BREACH`.

- **On a `STRIKE` line:** send the worker a correction.
- **On a `BREACH` line:** stop the worker with `TaskStop`. Run
  `binc hr fire <worker> --tree <the worker's tree>`. It saves the status
  and the diff of the bound paths to `handoffs/fired/`. Hire a
  replacement, and name that file in its brief. The replacement adopts,
  fixes, or reverts each changed file before it builds.
- **The firing limit:** when HR fires 3 workers of one role in one task,
  stop and ask the Client.

The scope guard denies an out-of-scope Edit, Write, or NotebookEdit before
it happens. It also denies an Edit or Write that weakens a test, unless
the binding allows test changes. It blocks a bound worker's Bash command
that pushes, resets hard, cleans, or deletes a folder tree, before it
runs. The watch also catches the files that a Bash command changes.

## Record each task

A worker never writes its own file. At the end of each task, the caller
records the worker's performance report:

```sh
binc hr report <worker> '{"did": "...", "learned": "...", "blockers": "...", "facts": [...], "metrics": {...}, "tokens": {...}}'
```

- `did`, `learned`, and `blockers` come from the worker's report.
- `commit` names the commit that the task made, for a stage. It lets a
  later Debug root cause find the workers of that commit.
- `facts` holds the worker's facts about the project, each as `{claim,
  source: {ref}}`. HR keeps each one in the `project-facts` subject of
  the knowledge store, as `/binc:consult` describes. A fact stays there
  until someone retracts it.
- `metrics` holds the facts that the caller knows for the role's KPI
  metrics in `roles.json`. Give a share as `[hits, total]`, such as
  `"green_first_try": [1, 1]`. Give a count as one number.
- `tokens` is `{input, cache_write, cache_read, output, model}`. The worker
  cannot count its own tokens, so the caller adds them:
  - **A worker started with the Agent tool:** copy `tokens` from the
    worker's `SubagentStop` line in the ledger.
  - **A worker in a workflow:** run `binc hr tokens <run folder>` after the
    run. Copy the totals of the worker's label.

## Review

HR judges KPIs only at the end of a performance period. A period is one
plan, or 3 stages when the plan has more than 3.

1. Run `binc hr period start <name>` when the period starts.
2. Run `binc hr period end` when it ends.
3. Run `binc hr review <role>` for each role that worked in the period.

Open a period before any worker reports. A task recorded while no period
is open has no period. Before the project's first period, `review` judges
every task. After that, it judges only the tasks of the latest period, or
of `--period`, so a task with no period is never judged.

`review` prints one line for each worker and KPI: `PASS`, `FAIL`, or
`NOT JUDGED`, and the tokens of each task. A worker with fewer tasks than
the KPI's window is not judged on it. `review` also rebuilds the role's
lessons file, by the knowledge-hygiene rules in the `config-cleanup`
skill. The lessons file keeps the 40 lessons with the newest
support. A lesson's support is the last report that gave it. A lesson
leaves when no report gives it for 3 ended periods. A task in a period
where its worker failed a KPI supports no lesson.

- **On a `FAIL` line:** run `binc hr fire <worker>`, and tell the Client.
- **On a `PASS` line:** the worker keeps its role for the next task.

HR never fires a worker for one bad task.

## Defects that escape

When a Debug root cause traces a defect to a commit that binc made, run
`binc hr escaped <commit> --reason <root cause>`. It sets `escaped` to
`[1, 1]` on each task that recorded that commit, and prints the workers.
The Machinist, the Foreman, the Toolmaker, and the Chief Inspector of that
stage share the charge. Their `escaped` KPI allows one escape in three
stages.

## Process review

Workers learn from each task, and the lessons reach the next worker of the
role. The Process Engineer makes the company learn: it proposes changes to
the role cards.

1. After the last `binc hr review` of a plan, keep the Process Engineer of
   the last plan while its record is clean. Otherwise, run
   `binc hr hire process-engineer`.
2. Start it with the paths of the period's personnel files, `alumni/`, the
   ledger, the lessons files, and the review output.
3. It returns proposals. Each one gives a file, the old text and the new
   text, and at least two incidents as evidence. A proposal can add or
   delete a role-card rule, add a guard to the project, or drop a lesson
   that conflicts with the rules.
4. Show each proposal to the Client. The Client applies the approved ones
   in the repository that holds binc.
5. Record its task with `proposal_kept`: the approved proposals, out of
   all of them.

## Run alone

`/binc:hr review <role>` prints the KPI result of each worker of the role.
The Client can also ask HR to hire or fire a worker by name.
