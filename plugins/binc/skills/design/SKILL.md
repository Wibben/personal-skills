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
| **Architect** | `binc:architect`, one worker | Writes the plan, and folds in answers and findings |
| **Researchers** | `binc:researcher`, one worker per topic | Answer one question each from the code and the docs, with a source for every fact |
| **Tech Leads** | `binc:tech-lead`, four workers | Review the plan, each through one lens: the Scheduler, the Auditor, the Pruner, and the New Hire |
| **Principal** | `binc:principal`, one worker | Checks and merges the Tech Leads' findings |

The plan's Questions section is the only channel between the Architect and
the Client. The Architect writes each question there, and the Client
answers there.

## Files

The plan follows the `staged-plan` skill, which binc requires. Its
`templates/plan.md` is the plan skeleton, and its
`references/conventions.md` holds the rules for every plan. In a binc
plan, the user is the Client, and the implementer is the Machinist. binc
adds two bullets to a stage's Additional context:

- **QC.** The `binc:qc` specialties for the stage's QC shift. It takes the
  place of the template's **Review.** bullet.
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
     each one the type and parent that the Client states. Write a short
     description where the title makes it obvious. Use the Client's text
     where it carries design intent. Without a tracker, use a task list.
2. **Staff.** Take the models from the project's `finance.json`, as
   `/binc:finance` describes. Keep the Architect of the last plan while its
   record is clean. Otherwise, run `binc hr hire architect`. If no period
   is open, run `binc hr period start <plan slug>` before the first worker
   reports. `/binc:execute` keeps the same period. Start the Architect with
   the brief and its personnel file path.
3. **Scout.** The Architect reads the core sources in full. These are the
   files that the goal and the tickets name, and the code, configs, and
   scripts that they use. It does not guess a name. It drafts a stage outline. Some
   stages need answers that it has not read yet. For each such question, it
   writes a research topic: the question, the stage it serves, and the
   files to start from. A question about a subject that has a Consultant
   names that `subject` too. It returns the topics.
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
   when there is no ticket. The plan goes in the project's plans folder if
   one exists, or else at the repository root. The Architect fills each
   section, deletes each template comment, and lists the files it read in
   Files to reference.
6. **Answer.** The Client answers the Questions in the file, one at a time.
   The Architect folds each answer into the section it changes (see
   the `staged-plan` conventions).
7. **Iterate.** The Client will push back on sections that are too long,
   that repeat, or that disagree with each other. This often changes the
   stages themselves, not only the wording.
8. **Design review**, once, before the first stage runs. The Chief Engineer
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
When the plan's Work items list tickets, run `/binc:pm` at the
plan-approved milestone.

The plan must work from a cold start. A new session with only the plan and
the repository must be able to continue the work.

## Workflow arguments

Start each workflow with the Workflow tool, with `scriptPath` set to the
file in this skill's folder. A skill that tells you to run a workflow
counts as the Client's request for it.

| Workflow | `args` |
|---|---|
| `research.js` | `repo` (absolute path), `goal` (one paragraph), `topics`: a list of `{id, stage, question, start_files, subject, digest}`, `workers`: `{"researcher": [...], "consultant": [...]}` with one worker per topic |
| `design-review.js` | `repo`, `planFile` (absolute path), `skillDir` (the `staged-plan` skill's folder), `workers`: `{"tech-lead": [4 workers], "principal": [1 worker]}` |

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
  `[kept, found]`, and `report_returned` for the Principal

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

## Run alone

`/binc:design <goal> [ticket IDs] [files to read first]` runs steps 1 to 9.
Its first output is the stage outline and the research topics.
