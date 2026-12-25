# Role probes and the team check

This file is a part of [`SKILL.md`](../SKILL.md) of `/binc:finance`. "The
steps" are in that file.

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
