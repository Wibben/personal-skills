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

The project's assignment is `finance.json` in the project's state folder.
`binc state` prints the folder.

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
of models that Finance built the assignment from.

## When to run

Before the first staffing of a task, look at the project's `finance.json`:

- **No `finance.json` in the project:** if `$BINC_HOME/finance.json` has
  the same models and profile, copy it. `BINC_HOME` defaults to
  `~/.claude/binc`. Otherwise, run the steps in the next section.
- **The available models differ from its `models` list:** run the steps.
- **`roles.json` has a role that its `roles` lacks:** run the steps.
- **The profile differs from its `profile`:** run the steps.
- **Otherwise:** use it as it is.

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
3. **Get each role's tier and effort** under the profile:

   ```sh
   binc finance targets <profile>
   ```

   It prints one line for each role: the role, its tier, and its effort.
   `standard` uses each role's needs as given. `lean` moves each role down
   one tier and one effort level, and `max` moves it up one level. Neither
   goes past the end of a scale.
4. **Write `finance.json`.** Give each role the model of its tier, the
   effort from step 3, and a reason of one line. List `models` from the
   most capable to the least.
   - A judge's model ranks above the model of its crew: the Chief
     Inspector above the inspectors, and the Principal above the Tech
     Leads. A judge that shares a model with its crew favours output like
     its own.
   - When the crew already has the top model, give the crew the next
     model down.
   - With one model, every role uses it.
5. **Check the file:**

   ```sh
   binc finance validate <state folder>/finance.json
   ```

   It exits 1 and names each problem. It finds a missing role, and a model
   that is not in `models`. It finds an effort that does not match the
   profile, and a judge that does not rank above its crew. Fix each
   problem, and run it again.

Write the alias of each model (`fable`, `opus`, `sonnet`, or `haiku`),
because the Agent tool takes only these aliases. Use a full model ID only
for a model that has no alias.

Write `$BINC_HOME/finance.json` only when the Client asks for it. That file
holds the defaults for every project.

## How callers use the assignment

- **The Agent tool:** pass the role's `model` and `effort` when you start
  the agent.
- **A workflow:** pass `args.models`, which is `{role: {model, effort}}`
  from `finance.json`, without the reasons.

Tell the Client the result in a table: role, model, effort, and reason.

## Run alone

`/binc:finance` prints the table of each role with its model, effort, and
reason.
