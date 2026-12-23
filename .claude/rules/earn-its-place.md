# A new part earns its place

Each part costs tokens and attention in each run that loads it. So a new
part needs evidence that it helps, or a dated trial.

A part is one of these:

- A new skill, a new plugin, or a new rule file.
- A new step, check, role, or hook of binc.

## Evidence or a trial

The change that adds a part states its evidence, or it adds a trial.

- **Evidence** is a failure that the part prevents, with its date and its
  source: a commit, a ledger line, or a report. Evidence is also a
  measured result of a run with the part against a run without it.
- **A trial** is a row of `TRIALS.md` at the root of this repository. The
  row has the part, the date of the change, the reason, the measure, and
  the date of the decision. The measure compares a run with the part
  against a run without it. The date of the decision is at most 60 days
  after the change.

In a staged plan, the stage that adds a part names its evidence or its
trial row in its Additional context.

## At the date of the decision

1. Run the measure of the trial.
2. Write the result in the "Result" column of the row.
3. Keep the part when the result shows that it helps. Otherwise, remove
   the part.

## Safety gates

A safety gate needs a stated reason, and no measure. A gate stops a rare
bad run, and the mean of many runs does not show that run.
