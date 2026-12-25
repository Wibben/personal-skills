---
name: finance
description: "binc Finance department. Assigns a model and an effort to each binc role, from the models that are available and the budget profile, and writes the project's finance.json. Use before binc staffs a role, or when the available models or the budget profile change. Also use when the Client asks which model each binc role uses. Trigger words: models, budget, cost, tiers, or effort."
---

# binc Finance

Finance decides which model and which effort each binc role runs with. The
plugin fixes no model. Finance decides at run time. Follow the
company policy in [`policy.md`](../../policy.md).

When the Chief Engineer runs, it does every step in this skill. When
`/binc:finance` runs alone, the main session does the Chief Engineer's part.

## The assignment file

The project's assignment is `finance.json` in the state folder of the
primary instance. Each instance of the project reads it.
`binc state --primary` prints the folder.

```json
{
  "profile": "standard",
  "models": ["fable", "opus", "sonnet", "haiku"],
  "roles": {
    "architect": {"model": "fable", "effort": "high", "reason": "deep tier: the most capable model"}
  }
}
```

`roles` has one entry for each role in `roles.json`. `models` is the list
of models that Finance built the assignment from. Step 3 of "The steps"
writes `prices`, and step 6 refuses a file without it.

## When to run

Before the first staffing of a task, look at the project's `finance.json`.
When the file exists, run the command of step 6 on it:

- **No `finance.json` in the project:** if `$BINC_HOME/finance.json` has
  the same models and profile, copy it. `BINC_HOME` defaults to
  `~/.claude/binc`. A `$BINC_HOME/finance.json` with no `models` is no
  assignment to copy. Otherwise, run the steps in the next section. After
  a copy, run the command of step 6 on the copy.
- **The available models differ from its `models` list:** run the steps.
- **`roles.json` has a role that its `roles` lacks:** run the steps.
- **The profile differs from its `profile`:** run the steps.
- **The command of step 6 names a problem of `prices`:** the file
  has no `prices`, or `prices.as_of` is more than 30 days old or is
  after today. Do only step 3, and then step 6.
- **Otherwise:** use it as it is.

The role probes are due in each of these cases:

- `$BINC_HOME/finance.json` has no `probes`.
- The available models differ from `probes.models`.
- A model of `probes.models` has a release after `probes.as_of`.

When they are due, tell the Client one time in the task, with the
estimate of [Role probes](#role-probes). Then continue with the case of
the first list.

The profile is the `budget_profile` option, `${user_config.budget_profile}`.
A profile that the Client gives for one task overrides the option for that
task.

## The steps

1. **Find the models.** Take them from these sources, in this order:
   1. the models that the Client names
   2. the models that the session's environment lists
   3. the aliases `fable`, `opus`, `sonnet`, and `haiku`
2. **Rank the models into the four tiers:** `deep`, `strong`, `standard`,
   and `light`. Use what you know of each model's capability and price.
   `deep` gets the most capable model, and `light` gets the cheapest
   model that can do simple work. One model can fill more than one tier.
3. **Find the prices.** Look for the price of each model in the session's
   environment. The source can be a skill, a tool, or a document that the
   session can read and that lists model prices. Read the list of skills
   first, because a skill on the API of a model provider can hold a price
   table. Write each price that you find to `finance.json`, as `prices`:

   ```text
   "prices": {
     "as_of": "<YYYY-MM-DD>",
     "source": "<where you read the prices>",
     "models": {"<model>": {"input": <price>, "cache_write": <price>, "cache_read": <price>, "output": <price>}}
   }
   ```

   - Each price is for one million tokens. `as_of` is the date when you
     read the prices. Each `<model>` is a name in `models`.
   - A model with no price in the environment gets no entry.
   - When the environment gives no price at all, write the record of a
     search with no result: `"source": "none"` and `"models": {}`, with
     the date of the search as `as_of`. Step 6 refuses a file with no
     `prices`.
   - Do not write a price from memory. A price changes, and the cost
     report would then show an old amount as a fact.
4. **Get each role's tier and effort** under the profile:

   ```sh
   binc finance targets <profile>
   ```

   It prints one line for each role: the role, its tier, and its effort.
   Under `lean` and `standard`, a role with a pick of the role probes gets
   a fourth word: the model of the pick. `standard` uses each role's needs as given. `lean` moves each role down
   one tier and one effort level, and `max` moves it up one level. Neither
   goes past the end of a scale.
5. **Write `finance.json`.** Give each role the model of its tier, the
   effort from step 4, and a reason of one line. List `models` from the
   most capable to the least.
   - A role with a fourth word in step 4 gets that model, not the model
     of its tier. Its reason names the role probes and their
     `probes.as_of`, such as `pick of the role probes of 2026-12-24`.
   - A judge ranks above its crew: a more capable model, or the
     same model at a higher effort. The Chief Inspector ranks above the
     inspectors, and the Principal above the Tech Leads.
   - With one model, every role uses it.
6. **Check the file:**

   ```sh
   binc finance validate "$(binc state --primary)/finance.json"
   ```

   It exits 1 and names each problem. It finds a missing role, and a model
   that is not in `models`. It finds an effort that does not match the
   profile, and a judge that does not rank above its crew by model and
   effort. It finds a price for a model that is not in `models`, and an
   entry without the four prices as numbers. It finds a file with no
   `prices`, and an `as_of` that is more than 30 days old or after today.
   For each of them, do step 3 again. Fix each problem, and run it again.

Write the alias of each model (`fable`, `opus`, `sonnet`, or `haiku`),
because the Agent tool takes only these aliases. Use a full model ID only
for a model that has no alias.

Write `$BINC_HOME/finance.json` only when the Client asks for it. That file
holds the defaults for every project.

## Role probes

A role probe measures how well a model does the work of a role. Finance
never starts the probes by itself. When the Client starts them, read
[`references/probes.md`](references/probes.md), and do its steps. The
estimate is 60 agents, and about $30 to $100.

## Team check

The team check builds the sample task of the probes with three teams, and
compares their results. Only the Client starts it. Its steps are in
[`references/probes.md`](references/probes.md). The estimate is about $100
to $200.

## How callers use the assignment

- **The Agent tool:** pass the role's `model` and `effort` when you start
  the agent.
- **A workflow:** pass `args.models`, which is `{role: {model, effort}}`
  from `finance.json`, without the reasons.

Tell the Client the result in a table: role, model, effort, and reason.

## Payroll report

`binc finance payroll` prints the tokens, the cost, and the wall time of a
period in one block for each department, with one row for each role and
model:

```sh
binc finance payroll [--period <name>]... [--tokens] [--color auto|always|never]
```

- The default period is the latest one. For a plan with more than one
  period, give `--period` once for each period.
- `--tokens` adds the input, cache write, cache read, and output counts
  of each line.
- The report has colour only on a terminal. `NO_COLOR` turns the colour
  off, and `--color` overrides the two.

## Run alone

`/binc:finance` prints the table of each role with its model, effort, and
reason.
