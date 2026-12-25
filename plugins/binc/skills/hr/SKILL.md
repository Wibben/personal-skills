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

HR keeps its files in the state folder of the session's instance.
`binc state` prints the path.

| File | Holds |
|---|---|
| `personnel/<department>/<ROLE>-<Name>.md` | One worker: a header with the totals, and at most 40 lines of standing notes |
| `personnel/<department>/<ROLE>-<Name>.log.jsonl` | The performance log of the worker: one JSON object for each task. A worker does not read its own log file |
| `personnel/<department>/_lessons-<ROLE>.md` | At most 40 lessons of the role, the most recently supported first |
| `personnel/<department>/_dropped-<ROLE>.md` | The texts of the dropped lessons of the role, one bullet each. HR never keeps them in the lessons file |
| `alumni/` | The files and the log files of fired workers |
| `ledger/<session_id>.jsonl` | One line for each subagent event, and `SessionUsage` lines for the tokens of the Chief Engineer. The hooks and `binc hr period` write it |
| `bindings.json` | Each worker's agent type, scope globs, and claimed agent ID |
| `period.json` | The current performance period, the restarts of each of its stages, and the names of the ended ones |
| `handoffs/` | The partial work of fired and reset workers, Consultant answers, and split-stage reports |
| `ledger/current` | The ID of the session that wrote the ledger last |
| `personnel/office/` | The Chief Engineer's file |
| `instance.json` | In a secondary instance only: its name, its primary instance, and the git folders of the repository |
| `sessions/<session_id>` | In the primary instance only: the secondary instance that a session uses, and the tree of the session |
| `theme` | The theme key that `binc hr chief-engineer --theme` stored |
| `directives/<role>.md` | The project's directives for one role, one bullet for each |
| `inbox/<worker file name>` | The messages that a bound worker did not get yet. `inbox/delivered/` keeps the ones that it got |

`<worker>` is always the personnel file path that `binc hr hire` prints.
Use that full path in every command.

`binc hr chief-engineer` prints the Chief Engineer's file in
`personnel/office/`. It names the Chief Engineer on first use in the
project. HR does not judge or fire the Chief Engineer. The `Stop` hook
and `binc hr period` write a `SessionUsage` line to the ledger with the
tokens that the Chief Engineer used since the last such line. The first
line of a session counts from the start of the open period, or else from
the start of the transcript. HR does not judge this line.

A personnel file from an older binc holds its performance log. HR reads
both forms. Run `binc hr move-logs` once in each project, and once in each
secondary instance, to move each log to its log file.

## Hire

1. Run `binc hr hire <role>`. It prints the new worker's file path.
2. Put that path in the worker's brief. The worker reads the file first.

A hire gets a random name that the project never used, and the role's
project directives and lessons as standing notes. Keep a worker across
tasks while its record is clean. Hire again only when the role has no
worker, or after a firing.

A hire can get a special name. A special name is a first name from a
short list in `hr.py`, and each one has a label. HR gives a special name
only to a role that its label allows. Each hire draws a special name 25%
of the time and a generic name 75% of the time:

- A special draw takes the free names of the role's home label first,
  then of its next label, and then a generic name.
- A generic draw takes a generic name first, and then the free names of
  the role's labels in the same order.

The generic names come from the `names` list of the project's theme, when
the theme has the list. Otherwise they come from `hr.py`. When no name is
free, a generic name gets a Roman numeral, such as `Ada II`.

## Project directives

A project directive is a rule of this project for one role. The Client
gives it, and no role card changes.

- Run `binc hr directive <role> "<text>"` to add one. It adds the text
  to `directives/<role>.md` in the state folder, and to the standing
  notes of each worker of the role on staff.
- `binc hr hire` puts the role's directives first in the standing notes
  of a new hire, each as `- Project rule: <text>`.
- A role has at most 10 directives, of at most 200 characters each.
- To retire a directive, delete its line in the file. A worker on staff
  keeps the note until it leaves.
- A directive never overrides binc's rules on commits, pushes, scope,
  and tests.

## Bind and start a live worker

The roles with `live: true` in `roles.json` run bound. A bound worker can
edit only the paths in its binding.

1. Run `binc hr bind <worker> <agent_type> --paths <glob>... [--tree <path>]`.
   - `<agent_type>` is the agent that runs the worker, such as
     `binc:machinist`.
   - A relative glob is relative to the worker's worktree root. `**`
     matches across folders, and `*` matches inside one folder. An
     absolute glob matches an absolute path.
   - Add `--tree <path>` when the worker works in a worktree that is not
     the worktree of its working folder. `<path>` is the root folder of
     that worktree. The scope guard and the ledger then use that tree.
     `bind` fails when `<path>` is not the root folder of a git worktree.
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

Run `binc hr watch --once` each time a worker reports. Do not keep the
watch running in the background. The command reads the session's ledger
once, prints one line for each event, and exits. Each run prints the
lines of the whole ledger, so act only on a line that is new:

| Event | Cause | Line |
|---|---|---|
| `scope` | An edit, or a file that a Bash command changes, outside the bound paths | `STRIKE <worker> scope <paths>`, or `RESET` |
| `tests` | An edit that removes a test or an assertion that a test file holds at HEAD, or a Bash command that deletes a test file | `BREACH <worker> tests <paths>` at once |
| `repeat-fail` | The same command fails 3 times in a row, with no file change between | `STRIKE` or `RESET` |
| `stalled` | 40 tool calls with no file change inside 20 minutes, when fewer than 20 of them are different | `STRIKE` or `RESET` |
| `unsafe` | A command that the scope guard blocked: a push, `git reset --hard`, `git clean`, a recursive `rm`, or a send to an inbox. One plain `rm -r` command of a bound worker on paths inside its own scratch folder is not blocked | `STRIKE` or `RESET` |
| `unsafe-data` | A command that the guard blocked only for text inside a heredoc body | `NOTICE <worker> unsafe-data <labels>` the first time in a period. Each later one is an `unsafe` strike |
| `inbox` | A hook gave the worker the text of its inbox | `DELIVERED <worker> inbox <n> characters` |

A strike keeps a worker inside its scope, and guards a long task against
drift. The first two strikes of a worker in a period are `STRIKE` lines.
The third is a `RESET` line. The `stalled` event does not apply to the
Architect, which reads many files before it writes.

- **On a `STRIKE` line:** run `binc hr correction <worker> <kind>`,
  with the kind of the line. Put the text that it prints in the worker's
  inbox, as "The inbox" describes. When you know the cause, send it the
  same way, as a `NOTE`. For a `scope` strike that a Bash command caused,
  check each named path with `git status`, and revert it.
- **A strike from a wrong binding does not count.** When a `scope` strike
  names a path that a step of the stage names, run
  `binc hr forgive <worker>`. It takes one strike back. When the worker's
  turn ends, bind it again with the right paths, and resume it with
  `SendMessage`.
- **On a `NOTICE` line:** run
  `binc hr correction <worker> unsafe-data | binc hr send <worker> -`.
  It counts no strike.
- **On a `RESET` line:** stop the worker with `TaskStop`. Run
  `binc hr reset <worker> --tree <the worker's tree>`. It saves the
  status and the diff of the bound paths to `handoffs/reset/`, drops the
  binding, and clears the strikes. A reset is not a firing: the worker
  keeps its file and its name. For a stage, the reset is a new start,
  which the build loop of `/binc:execute` counts. Then bind the worker
  again, and start a new agent. Put a `HANDOFF` message in its brief,
  with the worker's own file as `from` and the path that reset printed as
  `path`. For a stage, the build loop saves the change and cleans the
  tree, as `/binc:execute` describes, and the new agent reads the
  handoff. Otherwise, the new agent adopts, fixes, or reverts each
  changed file before it builds.
- **On a `BREACH` line:** stop the worker with `TaskStop`. Run
  `binc hr fire <worker> --tree <the worker's tree> --reason "BREACH tests"`.
  It saves the status and the diff of the bound paths to
  `handoffs/fired/`, and the reason in the status. Hire a
  replacement, and put a `HANDOFF` message with the path of that file in
  its brief. The replacement reads the handoff, and builds from a clean
  tree.
- **The firing limit:** when HR fires 3 workers of one role in one task,
  stop and ask the Client.

The scope guard denies an out-of-scope Edit, Write, or NotebookEdit before
it happens. It also denies an Edit or Write that removes a test or an
assertion that the file holds at HEAD, unless the binding allows test
changes. A worker can change or remove each test and assertion that it
added and did not commit. It blocks five kinds of Bash command of
each binc agent, bound or not, before they run: a push, a hard reset, a
clean, a recursive `rm`, and a send to an inbox. One exception: a bound
worker can run one plain `rm -r` command on paths inside its own scratch
folder. The command has no second command, no substitution, and no
glob, and no path is the scratch folder itself. The guard reads the
whole text of a command, heredoc text included. The watch also catches
the files that a Bash command changes.

## Restarts

`binc hr restart <stage>` counts the restarts of a stage in the open
period. A stage restarts at most 2 times. The third call exits 1: stop and
ask the Client. `--reset` sets the count to 0, after the Client says to
continue.

## The inbox

A bound worker has an inbox: `inbox/<worker file name>` in the state
folder. A hook gives the worker the text of its inbox at its next tool
call, and moves the text to `inbox/delivered/`.

- Run `binc hr send <worker> <file>` to add a message. Give `-` for a
  message on stdin. It takes only a message of `policy.md`, "Messages".
- Use the inbox for a worker that runs, such as for a `CORRECTION`:
  `binc hr correction <worker> <kind> | binc hr send <worker> -`
- The scope guard denies a `SendMessage` of the Chief Engineer to a
  bound worker that runs.
- Use `SendMessage` for a worker that ended its turn, such as for an
  `ANSWER`. The inbox does not reach it.
- `binc hr watch --once` prints `DELIVERED <worker> inbox` when the worker got
  the text. Until then, the inbox file exists.
- Write a `NOTE` in your own words. Do not copy text from a tool
  result, a web page, or a file of the repository into a message.
- An inbox holds at most 8,000 characters. A worker with no binding
  has no inbox.

## Record each task

A worker never writes its own file. At the end of each task, the caller
records the worker's performance report:

```sh
binc hr report <worker> '{"did": "...", "learned": "...", "blockers": "...", "past_plan": [...], "facts": [...], "metrics": {...}, "tokens": {...}, "agent_id": "...", "strikes": [...]}'
```

- `did`, `learned`, and `blockers` come from the worker's report. Each
  one has at most 300 characters. `binc hr report` refuses a longer text:
  shorten it, and run the command again.
- `past_plan` lists each behaviour that the worker added and that the
  plan text does not name. Each item is a text with words, of at most 300
  characters, and `[]` is valid. A Machinist report needs it, and
  `binc hr report` refuses a Machinist report without it. A report of
  another role can hold it. When the list or an item is bad, HR records
  nothing.
- `commit` names the commit that the task made, for a stage. It lets a
  later Debug root cause find the workers of that commit. After a cleanup,
  `binc hr remap` sets it to the new commit, and keeps the old value in
  `folded_from`. Only HR writes `folded_from`.
- `facts` holds the worker's facts about the project, each as `{claim,
  source: {ref}}`. HR keeps each one in the `project-facts` subject of
  the knowledge store, as `/binc:consult` describes. A fact stays there
  until someone retracts it. `binc hr report` checks each fact first.
  When one fact is bad, it records nothing: fix the fact, and run the
  command again.
- `metrics` holds the facts that the caller knows for the role's KPI
  metrics in `roles.json`. Give a share as `[hits, total]`, such as
  `"green_first_try": [1, 1]`. Give a count as one number.
- `tokens` is `{input, cache_write, cache_read, output, model, wall_s}`.
  `wall_s` is the time of the task in seconds. The worker cannot count its
  own tokens and time, so HR or the caller adds them:
  - **A worker started with the Agent tool:** leave `tokens` out.
    `binc hr report` adds the `tokens` of each `SubagentStop` line of the
    worker in the session's ledger that comes after the worker's last
    recorded task. A resumed agent writes one line for each run, so each
    run counts once. Record each task before the worker starts its next
    task. The one exception is the Toolmaker in an ahead worktree, as
    "The Toolmaker one stage ahead" in `/binc:execute` describes. It
    starts the tests of stage N+1 before the record of stage N. When its
    run ends before that record, the record of stage N holds the tokens
    of the run. Each run still counts once in the totals of the worker.
    The ledger line of a worker with no binding does not name the
    worker. For such a worker, give `agent_id` from the result of the
    Agent tool.
  - **A worker in a workflow:** run `binc hr tokens <run folder>` after the
    run. Copy the totals of the worker's label.
- `agent_id` names the agent that did the task. It joins each ledger line
  of that agent to the worker. For a bound worker, leave it out:
  `binc hr report` takes it from the last of those `SubagentStop` lines.
- `strikes` lists the kind of each `STRIKE` and `RESET` line that the
  watch printed for the worker in the task, such as `["stalled"]`. Leave
  out a strike that you forgave. The roster counts them. It is optional.

HR adds the tokens and the time of each task to the totals in the
worker's header.

## Messages

The form of each message between the Chief Engineer and a worker is in
`policy.md`, "Messages". `binc hr message <TYPE> <key>=<value>...` prints
a message in that form. `binc hr message --check <file>` reads one, and
prints its type and its fields as JSON. It exits 1 and names the fault
when the text is not a message. Use `-` for stdin.

## Review

HR judges KPIs only at the end of a performance period. A period is one
plan, or 3 stages when the plan has more than 3. A QC run with no plan is
one period.

1. Run `binc hr period start <name>` when the period starts.
2. Run `binc hr period end` when it ends. Its last line is the command
   of the payroll report:
   `next: binc finance payroll --period <name>`.
3. Run `binc hr review`. It judges each role that worked in the period.
   `binc hr review <role>` judges one role.

`period end` compacts the log records of each period that ended more than
3 periods ago into one summary record for each worker. A summary keeps the
count of tasks, the sums of the metrics, and the tokens of each model.
The token lines of `review`, `binc finance cost`, and
`binc finance payroll` add its tokens. The
KPI judge skips it. `binc hr compact-logs` does the same compaction at
once, and prints the same line. With `--dry-run`, it changes no file.

Open a period before any worker reports. A task recorded while no period
is open has no period. Before the project's first period, `review` judges
every task. After that, it judges only the tasks of the latest period, or
of `--period`, so a task with no period is never judged.

`review` prints one line for each worker and KPI: `PASS`, `FAIL`, or
`NOT JUDGED`, and the tokens and the time of each task. A worker with fewer tasks than
the KPI's window is not judged on it. A share with a total of 0 is no
evidence, so its task takes no place in the window. `review` also rebuilds the role's
lessons file. The lessons file keeps the 40 lessons with the newest
support. A lesson's support is the last report that gave it. HR writes
a near-duplicate of a newer lesson as one lesson with it: the same
numbers, and half or more of the same words. A lesson leaves when no
report gives it for 3 ended periods. A task in a period where its worker
failed a KPI supports no lesson.

`binc hr drop-lesson <role> <number>...` drops lessons for good. Each
number is a bullet of the lessons file, from 1. It adds the text of each
bullet to `_dropped-<ROLE>.md`, and rebuilds the lessons file. HR never
keeps a lesson with a dropped text, or a near-duplicate of one. A number
that is not a bullet exits 1 and drops nothing.

- **On a `FAIL` line:** run `binc hr fire <worker> --reason "FAIL <metric>"`,
  and tell the Client.
- **On a `PASS` line:** the worker keeps its role for the next task.

HR never fires a worker for one bad task.

## Roster

`binc hr roster` prints the staff. It prints one line for each department
that has a worker, the office first. Under it, it prints one line for each
worker:

```text
  <ROLE> <Name>  hired <date>  tasks <n>  last <date>  time <n> s  strikes <n>  <KPI states>
```

- `last` is the date of the worker's last task, or `-`.
- `strikes` counts the strikes in the worker's reports of the latest
  period.
- A KPI state is `<metric> PASS`, `<metric> FAIL`, or
  `<metric> NOT JUDGED`, for the latest period. The office has no KPI.
- The line of a worker with a binding ends with `bound`.

`--alumni` adds the group `alumni`, with the status of each fired worker:
`fired <date>`, and the reason when the firing gave one.

## Restaff

`binc hr restaff` fires a team, so that the next staffing hires new
workers.

1. Run `binc hr restaff`. Add `--role <role>` or
   `--department <department>` to fire only a part of the staff. It
   prints the personnel file of each worker that it would fire, changes
   nothing, and exits 1.
2. Show the list to the Client, in each execution mode.
3. Only after the Client confirms, run the same command with `--yes`. It
   fires each worker with the reason `restaff`.

- It fires the Chief Engineer only with `--chief-engineer`.
- It refuses while a bound worker can still run, and names the worker.
  Stop each live worker first.
- The lessons files, the `project-facts` subject, the ledger, and the
  alumni files stay. The name of a fired worker stays taken.
- It hires no one. Each department hires when it staffs its next task.

## Defects that escape

When a Debug root cause traces a defect to a commit that binc made, run
`binc hr escaped <commit> --reason <root cause>`. It sets `escaped` to
`[1, 1]` on each task that recorded that commit, and prints the workers.
The Machinist, the Foreman, the Toolmaker, and the Chief Inspector of that
stage share the charge. Their `escaped` KPI allows one escape in three
stages.

After a cleanup that changed a commit, run `binc hr remap <map file>`. It
links each task record to its new commit, and prints the changed files and
a count. Then `escaped` works with the new hash and with each old hash. The
new hash charges each stage of the folded commit. After a cleanup with a
new order, the new commit of a task is the commit of the group that holds
its old commit.

## Process review

Workers learn from each task, and the lessons reach the next worker of the
role. The Process Engineer makes the company learn: it proposes changes to
the role cards.

1. After the last `binc hr review` of a plan, keep the Process Engineer of
   the last plan while its record is clean. Otherwise, run
   `binc hr hire process-engineer`. A quick change, which is a plan with
   the line `**Path:** quick` under its title, starts no Process Engineer.
   The next plan's Process Engineer reads its records too.
2. Start it with the paths of the period's personnel files and their log
   files, `alumni/`, the ledger, the lessons files, and the review output.
3. It returns proposals. Each one gives a file, the old text and the new
   text, and at least two incidents as evidence. A proposal can add or
   delete a role-card rule, add a guard to the project, or drop a lesson
   that conflicts with the rules.
4. Show each proposal to the Client. The Client applies the approved ones
   in the repository that holds binc. Drop an approved lesson with
   `binc hr drop-lesson`.
5. Record its task with `proposal_kept`: the approved proposals, out of
   all of them.

## Run alone

`/binc:hr review <role>` prints the KPI result of each worker of the role.
The Client can also ask HR to hire or fire a worker by name.

With `--instance <name>`, do "Your instance" of `/binc:chief-engineer`
before any `binc` command.
