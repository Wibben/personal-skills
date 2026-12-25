<!--
Plan template. Copy this file to <id>_<topic>_plan.md, then fill each
section. Each comment tells you the job of a section and how to write it.
Delete each comment when its section is done. A finished plan has no
comments from this template. Also follow references/conventions.md.

The examples come from one imagined change to a self-hosted trip planner:
share links that hide prices from viewers.
-->

# <id>: <goal>

<!--
One paragraph: what changes, for whom, and how a reader knows it is done.
-->

## Work items

<!--
Job: make the mapping from work items to stages clear before any prose.

- With tickets: a linked Ticket | Type | Title table. List related tickets
  that already exist too, marked as existing.
- Without tickets: a Task | Title table, with stable IDs (T1, T2, ...).
  Stages refer to these IDs the same way they refer to tickets.

Example:
| Ticket | Type | Title |
|---|---|---|
| [#41](…) | Feature | Share links that hide prices from viewers |
| [#37](…) | Feature (existing) | Calendar feed token |
-->

| Ticket | Type | Title |
|---|---|---|

## Where we are

<!--
Job: show a reader who has no context what already works, what does not,
and what the new work can reuse. Four parts.
-->

### State matrix

<!--
Put the features or variants on one axis, and the layers or
implementations on the other. Each cell says `works` (and names what makes
it work), `stub`, `empty shell`, or `new`. A cell that does not work names
its work item.
-->

### What passes today

<!--
The exact tests or runs that pass before any change, and the command that
runs them. Every stage must keep them passing.
-->

### Why it is not a simple change

<!--
A numbered list of the obstacles. Bold each obstacle's name, and tie each
one to a work item.

Example: "**A share link shows everything.** `GET /share/:token` looks up
one token and returns the whole trip, prices included. Nothing limits what
a viewer sees. → #41."
-->

### What to build on

<!--
Existing functions, types, config keys, routes, components, files, and
earlier work that solves a similar problem. List each entry point and each
caller of the code that the plan changes, also in other folders and in the
tests. Name each test that overrides or wraps a function that a stage
removes or moves.

Example: "The server's budget rollup is the only place costs are totalled.
A viewer response drops the rollup's price fields. It does not compute
totals of its own."
-->

## Staging

<!--
Job: the part of the plan that gets executed. Stages run in order, and you
can check each one on its own.

Opening lines: before the first stage, state what is true for all of them:
- where each stage's green run happens
- which tests that already exist cover the new work. Extending them is
  better than adding new ones, so say if there are no new test files.
- how a run picks a variant (a config field, a flag, a feature flag).
  Every stage uses that one way.
- which doc files must be updated before a stage counts as done

Stage order: groundwork and refactors first, before the features that need
them. The stage numbers are always a valid build order.
A prefactor keeps the behaviour and makes a later stage smaller. It comes
first, as a stage of its own or as Step Na of the stage that needs it.
A wide refactor has an expand stage, migrate stages, and a contract stage.
Depends on names only the earlier stages of blocking edges. A blocking
edge means that a stage cannot build, or cannot pass its Green check,
without the result of an earlier stage.

Dependencies and tiger teams: each stage has the line
`- **Depends on:**` after **Result:**. It names `none`, or the earlier
stages whose result the stage needs. Three more lines let stages run at
the same time. Each line is one list item, in the first column:
- `- **Tiger team:** <name>` puts the stage in a tiger team. A name has
  lower-case letters, digits, and hyphens. A stage with no Tiger team
  line is on the main line.
- `- **Touches:**` lists, in code font, each path or glob that a tiger
  team stage changes.
- `- **Sync:** <team>, <team>` makes a main-line stage a sync stage.
  The tiger teams that it names merge there. A sync stage builds nothing,
  and its **Green:** line checks the merged tree.

A plan with a Tiger team line has an execution tree in Staging, before
the first stage. The tree is the line **Execution tree:**, an empty line,
and a `text` fence. Do not draw it by hand.
`scripts/plan_tool.py tree <plan>` draws it from the stage lines. A row
with `*` is a stage, `|\` is a split, and
`|/` is a sync. A group of 3 tiger teams has 3 columns, the split
`|\ \`, and the sync `|/ /`. Example:

**Execution tree:**

```text
|\
* |  1  api   T1: the server returns a role
| *  2  web   T2: the page hides the prices
* |  3  api   T1: the server checks the role
|/
*    4  sync  Sync: the tiger teams `api` and `web` merge
*    5        T3: the docs show the viewer link
```

Each stage has two parts. The summary is for the user, who reads the
plan. The Additional context is for the implementer, who builds it.

The summary is short enough to read and act on:
- **Result:** comes first. It says in concrete terms what works after the
  stage, not how the stage gets there.
- Number the steps, and use at most five. Each step is one bounded action
  and names the file, function, or command that it acts on.
- When a stage both refactors working code and adds new code, split the
  steps into **Step Na** and **Step Nb**. Give each one its own **Green:**
  line, so that a failure belongs to one of them. If a stage needs more
  than five steps, split it the same way, or into two stages.
- **Green:** comes last, with the exact result that a reader can see.
- No reasons, background, or preconditions. They go in the Additional
  context.
- Literal text of more than about 40 lines goes in a side file, and the
  step names its section (see the conventions).
- A user who reads only the summaries knows what each stage delivers
  and how to check it.

The Additional context holds what the implementer needs to build the
stage from a cold start. The user can skip it. It adds to the summary
and does not repeat it. Use these bullets, and omit the ones with nothing
to say:
- **Preconditions.** What must already be true before the check runs, even
  if an earlier stage said it too.
- **Order.** When the order of the stages matters, the reason in one line.
- **Design.** How the stage does the work. Add a one-line reason only where
  the approach is not obvious. Write the design as fact: no alternatives,
  and no "we chose" or "instead of". A choice that the user did not make
  gets a `[default; other: ...]` marker on the next line (see the
  conventions). A choice that the user approves gets an `[approved`
  marker in its place (see the conventions).
- **Details.** Each bullet names a real thing: a file, function, type,
  field, route, component, or config key. Not a vague intention.
- **Assumptions.** Mark each untested assumption, and say where to stop and
  ask.
- **Review.** What the review of this stage looks at first, chosen from
  the files that the stage touches, such as security. Omit it when a
  general review fits.
- **Extension point.** A structure that the stage builds for future uses,
  where a smaller change would do today. Name at least two uses, each with
  its source: a ticket, the user's words, or code that already repeats
  the shape. Write it as `<structure>: <use> (<source>), <use> (<source>)`.

Example:

### Stage 2 — #41: viewer links hide prices

**Result:** a viewer share link shows the trip without any price.

- **Depends on:** Stage 1

1. Add a `role` column to `share_tokens` in `server/db/schema.ts`
2. Delete the price fields for viewers in `GET /share/:token`
3. Add a viewer case to `server/routes/share.test.ts`

**Green:** `npm run check` passes, and the share endpoint test shows that a
viewer link returns the trip with no price field in any activity.

#### Additional context

- **Preconditions.** The Stage 1 migration ran, so `share_tokens` exists.
- **Design.** The route handler deletes the price fields from the
  response. The budget rollup reads the same query and needs the prices.
- **Review.** Security first: the route decides what a viewer sees.
-->

### Stage 1 — <work item>: <what it enables>

**Result:** <what works after this stage>

- **Depends on:** <none, or the earlier stages whose result this stage needs>

1. <one bounded action>

**Green:** <the exact result that a reader can see>

#### Additional context

- **Preconditions.** <what must already be true>

## Verification

<!--
Job: make "is it green?" a mechanical check, not a judgement call.

- Environment. Where the checks run: a browser, a container, a service, a
  simulator, or a board. List the traps: settings that drift, environments
  that give wrong results for this work, extra arguments a run needs, and
  limits on parallel runs.
- Commands. The build command, the quick command for one stage, and the
  full command that runs everything. Say how to choose a variant without
  editing a config file.
- What to check per run. A Check | Pattern | Applies to table, run against
  a named log or report. One row covers the error output that must not
  appear.
- What a clean exit does not prove. Name the check that would catch a test
  that did no work. Name the check that is the only proof for a case with
  nothing to compare.
- Every iteration, not only the last. Where a run repeats N times, name the
  count that must equal N.
- Keep the checks in step with the code. If a change edits output that a
  check searches for, the same change updates the check.
- Do not blame flakiness until runs one at a time show it.

Add the checks that fit the domain:
- Firmware, drivers, hardware: build for the target. Run on a simulator, an
  FPGA, or a board. Check counters, status registers, and the test log.
  Check that fault and assert messages do not appear.
- Libraries and host tools: unit tests. Integration tests against a real or
  recorded device or service. Sanitizers (ASan, UBSan) for C and C++. Type
  checks for Python.
- Services and back ends: unit and integration tests. A local run with real
  requests. Schema migrations on a fresh database and on an upgraded one.
- Web front ends: type check, lint, and unit tests. Run the app in a
  browser and exercise the changed flow. An accessibility check on changed
  views.
- Debug and validation scripts: run against a known-good case and a
  known-bad case. The bad case must fail.

Example row: | Prices hidden | no "cost" key in the viewer response | public link |

Example: "A viewer response has no price to compare, so the absent-field
check is the whole proof. A test that passes on a trip with no activities
proves nothing. Seed the test trip with priced activities."
-->

| Check | Pattern | Applies to |
|---|---|---|

## Files to reference

<!--
Job: let a new session start work without exploring the tree again.

Group by layer, in the order the work touches them: database and schema,
shared types, server, front end, scripts, tests, docs, and conventions. For
firmware work, the layers are firmware, shared interfaces, drivers, and
host tools. One line per entry: the path, then the symbols or the role that
make it matter.

Example: "`server/routes/share.ts` — `GET /share/:token`, token lookup,
response shape"
-->

## Coding practices

<!--
Job: say how to write the code while the implementer builds the stages.

- Name the coding-standards skill files that apply, from the kinds of file
  the plan touches. Always general.md. Then, for example, web.md, or
  c-cpp.md and firmware.md, or python.md and validation.md.
- Do not copy those rules into the plan. Add only rules that are specific
  to this plan, such as a naming scheme for new tokens, or a file the plan
  must not touch.
- If coding-standards is not installed, write the general rules out in this
  section.
-->

## Questions

<!--
Draft only. A question is for a real fork: a choice with no clear
recommendation, or a fact that the code does not show. A choice with a
clear recommendation is design text with a [default; other: ...] marker.
An answer of the user changes that marker to an [approved marker, as
references/conventions.md describes.
Number the questions in the order of the stages they affect. The rules for
writing and folding questions are in references/conventions.md. When the
last question goes, delete this section.
-->
