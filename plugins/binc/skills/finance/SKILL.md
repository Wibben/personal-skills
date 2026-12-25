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
     inspectors, and the Principal above the Tech Leads. A judge on its
     crew's model and effort favours output like its own.
   - In `roles.json`, each judge's effort is one level above its crew's.
     So a judge on its crew's model still ranks above the crew.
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

A role probe measures how well a model does the work of a role. Each
probe is one agent on one fixed task, and a script gives its score from 0
to 1, with no judge. Five roles get a probe: `machinist`, `toolmaker`,
`inspector`, `chief-inspector`, and `technician`. The other roles keep
the model of their tier.

`binc finance probe pick` picks the cheapest model of each role whose
mean score is at most 0.10 less than the best mean. A role whose best
mean is less than 0.5 gets no pick. The picks go to `probes` in
`$BINC_HOME/finance.json`, and step 4 of "The steps" prints them.

Finance never starts the probes by itself. Only the Client starts them.
The Chief Engineer does these steps. `<date>` is the date of today, as
`YYYY-MM-DD`.

1. Tell the Client the count of runs and the estimate: 60 agents, and
   about $30 to $100. Start only when the Client says so.
2. Start a period, and make the run folders:

   ```sh
   binc hr period start probes-<date>
   binc finance probe prepare --out "$BINC_HOME/probes/<date>"
   ```

3. Run `workflows/probes.js` one time for each role. As `args.runs`, give
   the entries of `runs` in `$BINC_HOME/probes/<date>/runs.json` that
   have that role. One run of the workflow has 12 agents. The Client can
   stop after the first role. Keep the output file of each run.
4. Score the runs, and pick the models:

   ```sh
   binc finance probe score "$BINC_HOME/probes/<date>" <output>...
   binc finance probe pick "$BINC_HOME/probes/<date>"
   ```

   Give the output files of all the workflow runs to one `score` call. A
   run that no output file holds scores 0. Show the lines to the Client.
5. End the period, and get the cost:

   ```sh
   binc hr period end
   binc finance payroll --period probes-<date>
   ```

   The block UNRECORDED shows the cost of the probe agents.
6. Offer the team check to the Client before you write the picks: see
   "Team check". Write the picks only when the Client approves them.

   ```sh
   binc finance probe pick "$BINC_HOME/probes/<date>" --write
   ```

   Then do steps 4 to 6 of "The steps" for the project.

The workflow has these limits:

- It has no time limit for an agent, because the Workflow tool gives
  none. An agent that never returns keeps its run of the workflow from
  ending.
- A run whose agent fails or returns nothing gets the answer `null`, and
  scores 0. The workflow does not start it again as another agent type.
- A reply of a wrong form goes to `score` as the answer. `score` gives it
  0, and names the cause in `detail`.

## Team check

The team check builds the sample task of the probes with three teams, and
compares their results. Each team is a new git repository with
`SPEC.md` and the plan `binc-out/pebble_plan.md`. Each team has a
`finance.json` of its own, with the profile `standard`:

- `top` puts each role on the first model of the probes.
- `pick` puts each probed role on its pick, and each other role on the
  model of the project's `finance.json`.
- `cheap` puts each role on the last model of the probes.

Finance never starts the team check by itself. binc starts no session of
a team. The Chief Engineer does these steps. `<date>` is the date of
today, as `YYYY-MM-DD`.

1. Tell the Client the estimate: three teams of three stages, and about
   $100 to $200. Start only when the Client says so.
2. Make the three teams:

   ```sh
   binc finance probe teams prepare --out "$BINC_HOME/teams/<date>" \
     --picks "$BINC_HOME/probes/<date>"
   ```

   The project's `finance.json` must have prices of the last 30 days.
   Show the Client the three folders that the last three lines name. In
   each folder, the Client starts one Claude Code session, and runs
   `/binc:execute binc-out/pebble_plan.md` in `independent` mode. Then
   wait for the Client.
3. When the Client says that the three teams finished their plans,
   compare the teams:

   ```sh
   binc finance probe teams compare "$BINC_HOME/teams/<date>"
   ```

   Each team gets one line: the hidden checks that pass, the
   `green_first_try` share of its Machinists, its cost, and its count of
   stages. A line `<team> failed: <checks>` follows when a hidden check
   fails. The failed hidden checks of a team are its escaped defects.
   `hidden unknown` means that the hidden checks gave no count. A cost of
   `unknown` means that a record of the team has no price.
4. Tell the Client to run `binc finance payroll` in each team folder.
   That report adds the cost of each Chief Engineer.

If a team session builds its `finance.json` again, stop and ask the
Client: the result of that team does not count.

## How callers use the assignment

- **The Agent tool:** pass the role's `model` and `effort` when you start
  the agent.
- **A workflow:** pass `args.models`, which is `{role: {model, effort}}`
  from `finance.json`, without the reasons.

Tell the Client the result in a table: role, model, effort, and reason.

## Cost report

`binc finance cost` prints the tokens and the cost of each role for a
period, from the logs that HR keeps:

```sh
binc finance cost [--period <name>]...
```

- The default period is the latest one. For a plan with more than one
  period, give `--period` once for each period.
- It prints the line of each role, the highest tier and effort first, and
  then the totals. The amounts come from `prices` in `finance.json`.
  With no `prices`, the last line names `finance.json` and step 3. With
  the record of a search that found no price source, the last line
  names step 3 and the `as_of` of the search.
- The report changes no tier. No limit on the cost of a period stops the
  work.

## Payroll report

`binc finance payroll` prints the tokens and the cost of a period in one
block for each department, with one row for each role and model:

```sh
binc finance payroll [--period <name>]... [--tokens] [--color auto|always|never]
```

- The default period is the latest one, as in `binc finance cost`.
- `--tokens` adds the input, cache write, cache read, and output counts
  of each line.
- The report has colour only on a terminal. `NO_COLOR` turns the colour
  off, and `--color` overrides the two.

The report has four sources:

- **A block for each department:** the task records that HR keeps for
  the period.
- **OFFICE:** the `SessionUsage` lines of the Chief Engineer in the
  ledgers of the period.
- **OFFICE, from a transcript:** a session with ledger lines in a window
  of the period and no `SessionUsage` line there. OFFICE takes the
  tokens of the messages in that window from the transcript of the
  session. One line for each such session follows the "By model" line:
  `Note: session <ID>: the tokens of the Chief Engineer come from the transcript`,
  or with no transcript file
  `Note: session <ID>: no transcript, so the report has no tokens of its Chief Engineer`.
- **UNRECORDED:** the `SubagentStop` tokens of the period, less the task
  record tokens, for each agent type and model.

The report has these limits:

- In UNRECORDED, it does not count an agent that wrote no `SubagentStop` line, or a
  `SubagentStop` line with no `tokens`.
- It does not count the tokens of the Chief Engineer after the last
  `SessionUsage` line.
- It reads no transcript of a session with no ledger line in the
  window. Such a session ran no subagent and no `binc hr period` command
  in the period.
- It reads no transcript that Claude Code deleted, or that is on another
  host.
- A message in the same second as a window border can count on the
  other side of the border. A transcript has the time in milliseconds,
  and a ledger line in seconds.
- A task that HR records in a period after its agent stopped in another
  period moves tokens between the two reports.

## Run alone

`/binc:finance` prints the table of each role with its model, effort, and
reason.

With `--instance <name>`, do "Your instance" of `/binc:chief-engineer`
before any `binc` command.
