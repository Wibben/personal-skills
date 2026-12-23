---
name: design
description: "binc Design department. Takes a brief to a reviewed, staged plan for a software change: firmware, drivers, host tools, libraries, services, web front ends, or scripts. The Architect writes the plan file: work items, current state, ordered stages that each end on a verifiable check, verification, and files to reference. Researchers answer open topics, and a design crew of Tech Leads reviews the plan. Use when the Client asks for a plan, a staged plan, or a plan for a ticket, or types /binc:design. Trigger words: a plan, a spec, a design doc, a proposal, a breakdown, or a roadmap."
argument-hint: "<goal> [ticket IDs] [files to read first]"
---

# binc Design

Design takes a brief to a plan that `/binc:execute` can build stage by
stage. Follow the company policy in [`policy.md`](../../policy.md).

When the Chief Engineer runs, it starts the Architect as a worker, and it
runs every workflow. When `/binc:design` runs alone, the main session is
the Chief Engineer and the Architect.

## Roles

| Role | Who | Job |
|---|---|---|
| **Client** | The user | Gives the goal, answers the plan's Questions, and approves commits and pushes |
| **Chief Engineer** | The main session | Staffs the roles, runs the research and design-review workflows, and reports to the Client |
| **Architect** | `binc:architect`, one live worker | Writes the plan, and folds in answers and findings |
| **Researchers** | `binc:researcher`, one worker per topic | Answer one question each from the code and the docs, with a source for every fact |
| **Tech Leads** | `binc:tech-lead`, four workers | Review the plan, each through one lens: the Scheduler, the Auditor, the Pruner, and the New Hire |
| **Principal** | `binc:principal`, one worker | Checks and merges the Tech Leads' findings |

The plan is the channel between the Architect and the Client. The
Architect writes each choice that has a clear recommendation as design,
with a `[default` marker, and each real fork as a question in the plan's
Questions section. The Client answers in the plan, one question at a
time. The Client can answer a pressing question in the chat, and the
Chief Engineer then sends the answer to the Architect. A choice that the
Client approves gets an `[approved` marker, as the `staged-plan`
conventions describe.

## Files

The plan follows the `staged-plan` skill, which binc requires. Its
`templates/plan.md` is the plan skeleton, and its
`references/conventions.md` holds the rules for every plan. In a binc
plan, the user is the Client, and the implementer is the Machinist. binc
adds two bullets to a stage's Additional context:

- **QC.** The `binc:qc` specialties for the stage's QC shift. It takes the
  place of the template's **Review.** bullet. Leave out the **QC.** line
  of a stage that adds no code. The size rule of `qc/SKILL.md` then picks
  a light shift. Write a **QC.** line only to add a specialty.
- **Consultants.** The subjects that the stage relies on, by their keys in
  `binc consult list`. The Machinists and the QC shift get each subject's
  digest.

| File | Use |
|---|---|
| `workflows/research.js` | The Researchers |
| `workflows/design-review.js` | The design crew: the Tech Leads and the Principal |

Read the template and the conventions again after a compaction.

## Workflow

1. **Brief.** The Client gives a goal and, optionally, ticket IDs and the
   files to read first. If the goal is missing, ask for it.
   - If the Client wants tickets and a tracker tool is available (Jira,
     GitHub Issues, Linear), the Chief Engineer creates them first. Give
     each one the type and parent that the Client states. Write a brief
     description that says why the ticket exists: the problem or the
     goal, in at most 5 lines. A person who reads only the ticket must see
     its purpose. Use the Client's text where it carries design intent.
     Without a tracker, use a task list.
2. **Staff.** Take the models from the project's `finance.json`, as
   `/binc:finance` describes. Keep the Architect of the last plan while its
   record is clean. Otherwise, run `binc hr hire architect`. If no period
   is open, run `binc hr period start <plan slug>` before the first worker
   reports. `/binc:execute` keeps the same period. The Architect runs
   bound, as `/binc:hr` describes. Choose the plan's name first:
   `<plan stem>` is the `<id>_<topic>` of step 5. Bind the Architect to
   the plan files:
   ```sh
   binc hr bind <worker> binc:architect --paths '<plan folder>/<plan stem>*_plan.md' '<state>/scratch/design/**'
   ```
   `<plan folder>` is the absolute path of the folder that step 5 names.
   Add one path for each other file that the brief tells the Architect
   to write. Start the Architect with the brief, the plan path, the path of
   its scratch folder `<state>/scratch/design/`, and its personnel file
   path. `<state>` is the output of `binc state`. Run `binc hr bound <worker>`. When the Architect
   reports, run `binc hr watch --once`. Act on each new `STRIKE`, `NOTICE`,
   `RESET`, and `BREACH` line as `/binc:hr` describes. On a `RESET` line,
   reset the Architect without `--tree`: the plan file is the handoff. For a task that only
   folds answers or findings into the plan, start the Architect with
   `effort: medium`. For each other task, use its effort of
   `finance.json`.
3. **Scout.** The Architect reads the core sources in full. These are the
   files that the goal and the tickets name, and the code, configs, and
   scripts that they use. It does not guess a name. It drafts a stage outline.
   For each stage, the outline gives the stages that it depends on and the
   files that it changes. Some stages need answers that it has not read
   yet. For each such question, it writes a research topic: the question,
   the stage it serves, and the files to start from. A question about a subject that has a Consultant
   names that `subject` too. It returns the topics, also when the brief
   defers research. The Chief Engineer decides when to run them. A check
   of many rules or sources against their targets is a topic, not the
   Architect's own reading.
4. **Research.** The Chief Engineer runs `workflows/research.js` (see
   [Workflow arguments](#workflow-arguments)), at most 12 topics per run.
   It gives the findings to the Architect.
   - Before a name from a finding goes into the plan, the Architect reads
     the cited lines.
   - A low-confidence finding, or an unknown that changes the design,
     becomes another topic or a Question.
   - Skip this step when the scouting answered everything.
5. **Write the plan.** The Architect copies the `staged-plan` template to
   `<id>_<topic>_plan.md`. `<id>` is the main ticket ID, or a short slug
   when there is no ticket. The plan goes in `binc-out/` in the current
   working directory, as "Files for the Client" in `policy.md` describes.
   The Architect fills each section, deletes each template comment, and
   lists the files it read in Files to reference. It marks each default
   choice, and it puts literal text of more than about 40 lines in a side
   file, as the `staged-plan` conventions describe.
   - The Architect writes the `**Depends on:**` line of each stage. A tiger
     team stage does not list an earlier stage of its own tiger team.
   - Two sets of stages can be tiger teams when they do not depend on each
     other and change no common file. The Architect makes groups of 2 or
     3 tiger teams, and adds the sync stage. A change that two tiger teams
     need in one file goes to a main-line stage.
     The limit is 3, because each more tiger team needs one more
     Toolmaker and one more Machinist, and adds a rebase that can conflict.
   - When the plan has a tiger team, the Architect writes the line
     `**Execution tree:**` and an empty `text` fence in "Staging", before
     the first stage. Then it runs
     `python3 <skillDir>/scripts/plan_tool.py tree <plan file>`, which
     draws the execution tree, and `plan_tool.py check`. `<skillDir>` is
     the `staged-plan` skill's folder. The Architect does not draw the
     tree by hand.
6. **Answer.** The Client answers the Questions in the file, one at a
   time, or in the chat for a pressing one. To change a default, the
   Client names its marker. The Architect folds each answer into the
   section it changes, and deletes the question (see the `staged-plan`
   conventions). A brief for a fold never asks the Architect to
   keep an answered question, or a list of answers.
7. **Iterate.** The Client will push back on sections that are too long,
   that repeat, or that disagree with each other. This often changes the
   stages themselves, not only the wording. After the Architect adds,
   moves, or deletes a stage or a step, it runs
   `python3 <skillDir>/scripts/plan_tool.py renumber <plan file>`.
   `renumber` also draws the execution tree again. After a change to a
   `**Tiger team:**` or a `**Sync:**` line, or to a stage heading, the
   Architect runs `plan_tool.py tree`.
8. **Design review**, once, before the first stage runs. First, the Chief
   Engineer runs `python3 <skillDir>/scripts/plan_tool.py check <plan file>`,
   and the Architect fixes each problem that it prints. The Chief Engineer
   runs `workflows/design-review.js`. The crew sees only the plan and the
   repository, so it finds what the drafting context misses. The Architect
   fixes every blocking finding. It folds the others in, or says why not.
   The Chief Engineer reports what changed to the Client.
9. **Record each worker's task with HR.** Each workflow returns
   `worker_reports` and `workers_not_run`. In `research.js`,
   `worker_reports` covers the Researchers only. Each Consultant's report
   comes from `binc consult record`. When the Tech Leads find nothing, the
   Principal does not run and gets no task record. For each report, run `binc hr report <worker> <json>`,
   as `/binc:hr` describes. The Architect's metric is `plan_blocking`, the
   count of blocking findings that the Principal kept. The design review
   returns it.

Steps 3 to 8 are discussion. Commit nothing during them. When the plan has
no Questions left and the review is folded in, `/binc:execute` builds it.
A `[default` marker does not stop the build: it marks a choice that the
Client can still change. An `[approved` marker quotes a decision of the
Client, as the `staged-plan` conventions describe. When the plan's Work
items list tickets, run
`/binc:pm` at the plan-approved milestone.

The plan must work from a cold start. A new session with only the plan and
the repository must be able to continue the work.

## Workflow arguments

Start each workflow with the Workflow tool, with `scriptPath` set to the
file in this skill's folder. A skill that tells you to run a workflow
counts as the Client's request for it.

| Workflow | `args` |
|---|---|
| `research.js` | `repo` (absolute path), `goal` (one paragraph), `topics`: a list of `{id, stage, question, start_files, subject, digest}`, `workers`: `{"researcher": [...], "consultant": [...]}` with one worker per topic |
| `design-review.js` | `repo`, `planFile` (absolute path), `skillDir` (the `staged-plan` skill's folder), `workers`: `{"tech-lead": [4 workers], "principal": [1 worker]}`, and `built` when a stage is built: the stage labels and the output of `git status --short` |

A topic with a `subject` runs as that subject's Consultant. For each one,
run `binc consult brief <subject>`, and give its worker and its `digest`
path. The workflow returns each Consultant's output in `consultations`.
Run `binc consult record` on each, as `/binc:consult` describes.

Both take `models`: `{role: {model, effort}}` from `finance.json`. Hire the
workers with `binc hr hire <role>` before the run, or keep the workers of
the last run while their records are clean. Each workflow throws if a
worker count is wrong.

The metrics that each workflow returns:

- `research.js`: `low_confidence` for each Researcher, as `[low, 1]`
- `design-review.js`: `finding_kept` for each Tech Lead, as
  `[kept, found]`. The Principal has no KPI, and its task has
  `metrics: {}`

For the tokens of each worker, run `binc hr tokens <run folder>`. The run
folder is `subagents/workflows/<run ID>/` in the session's transcript
folder.

## Consultants

The Architect asks a Consultant in two ways. Before the first draft, a
research topic names the `subject`. While it folds in answers and
findings, it ends its turn with a consult request, as `/binc:consult`
describes. When a stage relies on a subject, the Architect names it in
the stage's Additional context as `**Consultants.** <subject>, ...`.

## Research mid-stage

When a stage of `/binc:execute` hits a question, the Chief Engineer starts
one Researcher with the Agent tool, as `binc:researcher`. It gives the
Researcher the question, the files to start from, and its personnel file.

## A plan that grows

The Client can add work items to a plan one at a time.

1. Do not send a new work item to an Architect that is running. Hold the
   new items, and send them together when it returns. If an item is
   urgent, tell the Architect to stop and report first.
2. Start a new Architect agent for each batch of new items. Give it the
   same worker, the plan path, and the items. The plan works from a cold
   start, so it is the handoff. Bind the worker again before you start
   the agent, as step 2 of the Workflow describes.
3. Resume the last Architect agent only to fold answers or findings into
   the work items that it wrote. A resumed agent keeps its binding.
4. When the Client answers a question or changes a default in the chat,
   hold the answer as you hold a new item. Send it with the next batch, or
   resume the last agent to fold it.

## Run alone

`/binc:design <goal> [ticket IDs] [files to read first]` runs steps 1 to 9.
Its first output is the stage outline and the research topics.

With `--instance <name>`, do "Your instance" of `/binc:chief-engineer`
before any `binc` command.
