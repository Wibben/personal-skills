---
name: delegation
description: "Brief, run, and judge subagents and multi-agent workflows. Covers what a brief holds, what a worker reports, and why a worker never judges its own work. Also covers the judge's model, judge bias, and when to resume or restart a worker. Use before you write a prompt for a subagent, start a crew of agents, or review agent output. Trigger words: subagent, agent prompt, delegate, crew, workflow, fan out, parallel agents, judge, reviewer agent."
metadata:
  version: "1.0.0"
---

# Delegation

A subagent knows only its brief. It returns only its report. Both handoffs
lose detail, so write each one with care.

## The brief

Give each worker:

1. **The goal,** in one or two sentences, and why it matters.
2. **The scope:** the paths that it may change, and what it must not do.
   Make a read-only worker read-only by its tools, not only by its prompt.
3. **The start:** the files to read first, and what is ruled out already.
4. **The output:** a fixed format, such as a JSON schema, and the report.

## The report

Ask each worker to end with:

- `did`: what it changed or found, in one or two lines
- `learned`: a lesson about the job, for the next worker in the role
- `blockers`: what stopped it or slowed it down
- `facts`: facts about the project that stay true, each with its source

A claim in a report is not evidence. Check a changed file before you rely
on the report that it changed.

## Judge the work

1. **A worker never judges its own work.** A separate reviewer decides.
2. **The judge ranks above the crew.** Use a more capable model, or the
   same model at a higher effort. A judge on the crew's model and effort
   favours output like its own. When only one model is available, say so.
3. **Vary the order.** Show a judge the items in a shuffled order. A judge
   favours the item that it reads first, and long reasons.
4. **Evidence beats judgment.** A fix comes with a test that fails before
   it, for the reason it names, and passes after it. A claim comes with a
   source. Judgment decides only what no tool can.
5. **Analysis before the verdict.** The judge writes what the code does and
   what the task needs, then picks one error type from a fixed list.
6. **Precision over recall.** Keep a finding only when the judge can check
   it against the code or a source. A finding that fails the check goes to
   a rejected list, with the reason.

## Run the crew

- **The main session starts every crew.** A subagent does not wait for the
  subagents that it starts, so a worker asks the main session for help.
- **Parallel writers get separate worktrees.** Merge their work by its
  diff, then run the check once.
- **Watch for loops.** The same command that fails three times, or many
  tool calls with no file change, means that the worker is stuck. Send it
  one message about the problem. Then stop it, and start a new worker with a handoff.
- **Resume or restart.** Resume a worker with a message when its context
  is worth keeping. Start a new one with a handoff after a failure.
- **Keep the main context thin.** Take reports, not file contents.
