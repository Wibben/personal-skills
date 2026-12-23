---
name: staged-plan
description: "Write, refine, and execute a staged plan for a software change: firmware, drivers, host tools, libraries, services, web front ends, or scripts. Each stage ends on a check that a reader can run, and the plan works from a cold start. Use when the user asks for a plan, a staged plan, an implementation plan, a spec, or a breakdown. Also use to execute a plan stage by stage. Trigger words: plan, staged plan, implementation plan, design doc, breakdown, roadmap, execute stage, phase."
argument-hint: "<goal> [ticket IDs] [files to read first]"
---

# Staged plan

A staged plan takes a goal to working code in stages that each end on a
check. The plan file is a local working file. A new session with only the
plan and the repository can continue the work.

## Files

| File | Use |
|---|---|
| `templates/plan.md` | The plan skeleton. Copy it to start a plan. Its comments say how to fill each section |
| `references/conventions.md` | The rules for every plan: content, extension points, questions, style, and prose. Read it before you write or edit a plan |
| `scripts/plan_tool.py` | Gives the stages, the steps, and the questions of a plan their numbers again after a change, and checks a plan for mechanical faults. It also draws the execution tree of a plan with tiger teams. `plan_tool.py green <plan> <stage>` prints the check of a stage as a shell script. Run it with `python3` |

Read the template and the conventions again after a compaction.

## Write the plan

1. **Brief.** The user gives a goal and, optionally, ticket IDs and the
   files to read first. If the goal is missing, ask for it. If the user
   wants tickets and a tracker tool is available, create them first.
   Without a tracker, use a task list.
2. **Scout.** Read the core sources in full: the files that the goal and
   the tickets name, and the code, configs, and scripts that they use. Do
   not guess a name. Look for a prefactor: a refactor that keeps the
   behaviour and makes a later stage smaller. Draft a stage outline. List each question that a stage
   needs answered, with the files to start from.
3. **Research.** Give each open question to one read-only subagent. It
   answers from the code and the docs, with a `path:line` source for every
   fact. Read the cited lines before a name goes into the plan. A
   low-confidence answer becomes another question, or a Question for the
   user.
4. **Write.** Copy `templates/plan.md` to `<id>_<topic>_plan.md`, in the
   current working directory. Fill each section, delete each template
   comment, and list the files you read. Write each choice that has a
   clear recommendation as design, with a `[default` marker, as
   `references/conventions.md` describes.
5. **Answer.** The user answers the Questions in the file, one at a time,
   or in the chat. Fold each answer into the section it changes, as
   `references/conventions.md` describes. A choice that the user
   approves gets an `[approved` marker, as the same file describes.
6. **Iterate.** The user pushes back on sections that are too long, that
   repeat, or that disagree. This often changes the stages themselves.
   After you add, move, or delete a stage or a step, run
   `python3 scripts/plan_tool.py renumber <plan>`.
7. **Review in a fresh context**, once, before the first stage. Run
   `python3 scripts/plan_tool.py check <plan>` first, and fix each problem.
   Give the plan and the repository to one or more subagents that did not
   see the drafting. Ask for four lenses: order and preconditions,
   verification that a reader can run, scope and simplicity, and a cold
   start. Check each finding against the plan and the code before you act
   on it. Fix each blocking finding, and tell the user what changed.

Steps 2 to 7 are discussion. Commit nothing during them.

## Execute the plan

1. **Build each stage in order** to its **Green:** check. A tool with
   support for tiger teams can build the tiger teams at the same time.
   "Execute stage N" allows one commit for that stage, after its green run.
   Follow-up fixes stay uncommitted until the user asks. A `[default`
   marker is a note for the user: build the text before it.
2. **Review each stage commit** in a fresh context, with the review
   procedure of the `coding-standards` skill if it is installed. Its edits
   stay uncommitted until the user asks.
3. **Stop and ask** when a stage relies on an assumption that turns out
   false. Do not redesign the stage.
4. **Keep the context clean.** After a failed attempt, start again from the
   stage with what you learned. Before a compaction, give it a focus. A new
   stage can start in a new session.
5. **Check the whole plan** after the last stage. Run the plan's full
   verification command. Then review the whole plan's diff in a fresh
   context, against each **Result:** line, the interfaces between stages,
   and the verification table.
6. **Retire the plan.** Move what must survive into the spec, the design
   doc, or the project's guidelines. Ask the user before you delete the
   plan.
