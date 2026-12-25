# Trials

Each row is a trial of a new part, as `.claude/rules/earn-its-place.md`
describes. At the "Decide by" date, run the measure, write the result, and
keep or remove the part.

| Part | Added | Reason | Measure | Decide by | Result |
|---|---|---|---|---|---|
| The test value card of the Test Engineers, in `plugins/binc/skills/qc/workflow.js` | 2026-12-22 | A test that protects nothing costs each run and each review | On 3 stage commits that add tests, run the Test Engineers with the card and without it. Count the low-value notes that the Chief Inspector keeps | 2027-02-20 | |
| The rule that a new part earns its place, in `.claude/rules/earn-its-place.md` | 2026-12-22 | A part that nobody measures costs tokens and attention in each run that loads it | Compare the 60 days before 2026-12-22, without the rule, with the 60 days after it, with the rule. In each period, find the share of the new parts whose commit states evidence or adds a trial row | 2027-02-20 | |
| The Toolmaker of the next stage in an ahead worktree: `binc ahead`, and "The Toolmaker one stage ahead" in `plugins/binc/skills/execute/SKILL.md` | 2026-12-24 | The Toolmaker is the longest serial step of a stage: 7 to 8 of about 20 minutes, in the ledger of the plan `venv_hook-python` of 2026-12-23 | Use 2 plans with 3 or more main-line stages in `independent` mode. Take the time between the `recorded_timestamp` of the Machinist's records of two stages in a row. Compare the mean of the stages that landed ahead tests with the about 20 minutes of 2026-12-23, which had no ahead worktree. Count the stages whose ahead tests needed a revise | 2027-02-22 | |
| The role probes and the team check of Finance: `binc finance probe`, and `plugins/binc/skills/finance/probes/` | 2026-12-24 | No run shows that a cheaper model does the work of a role, so each role has the model of a tier that nobody measured | Run the team check. Compare the team with the picks against the team with the top model: the failed hidden checks, the `green_first_try` share, and the cost. The part helps when the team with the picks costs less and fails no more hidden checks | 2027-02-22 | |
