# Plan conventions

These rules apply to every plan, while you draft and again on the final
pass. The shape of each section is in `templates/plan.md`. These rules tell
you how to write the plan. They are not content for the plan, so do not
copy them into it.

## Content

- **Write the plan as if in one pass.** The plan states the current code and
  the design, and nothing about how the plan got there. It has no
  "Decision" labels, no rejected options, no "originally" or "we changed",
  and no revision notes. When the plan changes, rewrite the affected text in
  place, and report the change to the user in your reply. An alternative
  appears in two forms only: as a "do not" for a real temptation (see the
  rule for "do not"), and in a `[default` marker (see Questions). An
  `[approved` marker is a source, not history: it stays.
- **Put each design point in the stage it changes.** A general design
  section collects everything and helps nobody. Keep one only for three or
  more items that apply to every stage.
- **Open questions mean a draft.** The finished plan has no Questions
  section. It can have `[default` markers.
- **Say "do not" only for real temptations.** Warn against X only when
  something in the plan makes X look like the right move.
- **Name each extension point, with its evidence.** When a stage builds a
  structure for future uses, such as an operations table where one flag
  would do today, add an **Extension point.** bullet. It names at least two
  future uses, each with a source: a ticket, the user's words, or code
  that already repeats the shape. A use with no source becomes a Question.
  A reviewer keeps a named extension point.
- **An incidental property is not a requirement.** Do not require the plan
  to keep an incidental property of the old code, such as option order or
  exact output text, unless the plan names its consumer.
- **A stage that removes duplicates is done only when the copies are gone.**
  Its **Green:** line counts the copies that remain. A difference in output
  text is not a reason to keep a copy: unify the text.
- **Name each piece of interim code.** An adapter, a thin call of an old
  form, or a temporary namespace is named in the stage that adds it, with
  the stage that removes it. That stage also adds the code that replaces
  it, so no commit only removes interim code.
- **Put a prefactor first.** A prefactor is a refactor that keeps the
  behaviour and makes a later stage smaller. Look for one during the
  scout. Make it a stage of its own, or Step Na of the stage that needs
  it. Its **Green:** check is the tests that pass today. A prefactor adds
  no test.
- **Stage a wide refactor as expand, migrate, and contract.** A wide
  refactor is one mechanical change with call sites in many files, such
  as a new name for a shared symbol. One stage cannot change each call
  site and stay green. So the refactor has three kinds of stage:
  - The expand stage adds the new form next to the old form.
  - Each migrate stage moves one batch of call sites to the new form, such
    as one package or one folder. It depends on the expand stage only. So
    migrate stages that touch no common file can be in tiger teams.
  - The contract stage removes the old form. It depends on each migrate
    stage. Its **Green:** line counts the uses of the old form that
    remain.

  The old form is not interim code, because it worked before the plan. So
  the rule "Name each piece of interim code" does not apply, and the
  contract stage can be a commit that only removes code.
- **Decide the details.** Pick the interface, the value, and the name instead
  of listing options. Write the exact output that the verification section
  looks for, so the plan and the check match.
- **Mark untested assumptions, and tell the implementer to stop.** If a stage
  relies on untested behaviour, say what it assumes. If the assumption
  turns out false, the implementer must **stop and ask**, not redesign.
  > Example: "The exchange-rate provider quotes each rate per one unit of the
  > trip's base currency. If it quotes the inverse, **stop and ask**."
- **Write down the invariant the design relies on.** Readers do not guess
  the property that everything quietly depends on.
  > Example: "Migrations run on every start. They are the only thing that
  > changes the schema, so a fresh install and an upgraded one have the same
  > tables."
- **Reuse first.** Use the helpers, fixtures, tests, and scripts that
  exist before you add new ones. If several stages need the same check,
  write one shared helper.
- **Give each reason once**, in the place that needs it, not in every
  section.
- **Keep long literal text in a side file.** Text that ships word for word
  and is longer than about 40 lines goes in a side file next to the plan:
  `<plan stem>_<topic>_plan.md`. `<plan stem>` is the plan's file name
  without `_plan.md`. In the side file, each step has a heading
  `## Step Na — <title>`, and each text has a numbered section under it,
  such as `### 3a.1 <target file>, <place>`. The step in the plan names
  the section, and the plan does not repeat the text. The design, the
  steps, the checks, and the Additional context stay in the plan. The
  first paragraph of a side file names each kind of note in it that does
  not ship, such as a source ID.
- **Give each stage its dependencies.** Stage B has a blocking edge from
  stage A when B cannot build, or cannot pass its **Green:** check,
  without the result of A. The `**Depends on:**` line of a stage names
  `none`, or stage A of each blocking edge to the stage. A lower stage
  number alone is no blocking edge. For each stage on the line, a
  **Preconditions.** bullet names the result that this stage needs. Fewer
  blocking edges let more stages run in tiger teams. The stage numbers
  stay a valid build order. So a reader with no support for tiger teams
  builds the stages in number order, and a sync stage is then only its
  **Green:** check.
- **Put independent stages in tiger teams.** Stages in two or three tiger
  teams can run at the same time. Follow these rules:
  - A tiger team is open from its first stage to the next sync stage that
    names it. While a tiger team is open, each stage is in a tiger team.
  - A group is the set of tiger teams that are open at the same time. A
    group has 2 or 3 tiger teams. A sync stage names each open tiger
    team.
  - A stage does not depend on a stage of another open tiger team. It does
    not list an earlier stage of its own tiger team, because a tiger team
    builds in number order.
  - Two stages of different tiger teams in one group do not touch the same
    path. Two paths overlap when they are equal, or when one ends with
    `/**` and the other is in its folder.
- **Let the tool draw the execution tree.** A plan with a `**Tiger team:**`
  line has one execution tree in "Staging", before the first stage. The
  stage lines are the source, and the tree is a drawing of them. Run
  `scripts/plan_tool.py tree <plan>` to draw it. Do not draw it by hand.
  `renumber` draws it again after it changes the labels.
- **Write each Green line in clauses.** `scripts/plan_tool.py green`
  converts the Green line of a stage into a shell script. A clause is a
  command in code font, and then nothing, `passes`, `exits 0`, `prints N`,
  `prints N or more`, or `prints` and a text in code font. A text check
  also needs the command to exit 0. A count check reads only the output,
  because `grep -c` exits 1 when it prints 0.
- **Name only real things.** Every file, function, type, field, route, and
  config key in the plan exists, or a stage creates it. A name from a
  research finding goes in only after you read the cited lines.
- **Read the whole plan again at the end.** Editing creates contradictions,
  so search for them. Run `scripts/plan_tool.py check` first. It finds a
  reference with no target, a check with no row in the verification table,
  a marker with a fault, a section of a side file that does not exist, a
  template comment, and a TODO. It also finds each fault of the stage
  lines, and an execution tree that is not the tree of the stages. Then
  search for what a tool cannot find.
  Each **Green:** line needs a matching row in the verification table.
  Nothing that an edit deleted may still appear in a later stage. No
  template comment is left.

## Questions

Write the plan as if the user takes each of your recommendations. The
user then reads a complete plan, and changes only what is wrong.

- **A choice with a clear recommendation is design text with a marker.**
  Write your pick as the design. On the next line, write
  `[default; other: <the other choice, in a few words>]`, alone on the
  line. A search for `[default` then lists each choice that the user did
  not make.
- **A marker is plan text.** Put it after a code block, never in one. It
  never goes into a file that the plan changes.
- **A decision of the user gets an `[approved` marker.** When the user
  confirms your pick, replace the `[default` marker with
  `[approved: "<the user's words>"]`, alone on the line. When the user
  takes the other choice, rewrite the text as that design, and replace
  the marker in the same way. A design that the user asked for in chat
  gets the same marker, on the line after it. A general "take the
  defaults" keeps each `[default` marker.
- **A reviewer keeps an approved design.** The marker quotes the user, so
  the design is a request of the user and not scope that nobody asked
  for. Only the user removes it.
- **A question is for a real fork.** These earn a question:
  - a choice between designs that are materially different, where you
    have no clear recommendation
  - a scope decision that the brief does not settle: is the deliverable
    X, or X and Y
  - a fact about hardware, an external system, or intent that the code
    does not show, and that research could not find
- **These earn no question and no marker:** facts in the source, and
  matters of taste.

The steps for a question:

1. **Draft.** The last section of the plan is `## Questions`. Number the
   questions in the order of the stages they affect, so the user can
   answer from the top. Write the plan with the choice that is cheaper to
   change later.
2. **Answer.** The user writes each answer under its question, one at a
   time. The user can also answer in the chat.
3. **Fold.** Move each answer into the section it affects, written as part
   of the design (not "the user said" or "decided"). Delete the question,
   and keep no list of answered questions. When the last question goes,
   the section goes too.

Write each question so that one word can answer it: state the choice, the
trade-off in one clause, the choice that the plan has, and the sections
that the other choice changes.

> Example: "**Link scope** — one share token with a hide-prices flag, or
> separate public and private tokens? One token is simpler, but revoking it
> ends both views. The plan has separate tokens. One token changes Stage 2
> and the first row of Verification."

Folding is more than pasting. An answer often invalidates something earlier
in the plan. Re-order stages if the answer changes a dependency. Update the
**Green:** lines it touches. Delete each concept it retires. Rewrite the
affected text so that it reads as if you had the answer from the start.
When an answer contradicts an earlier assumption, tell the user in your
reply, not in the plan.

## Plans are not documents

A plan is a local working file. It is finished and deleted. The spec and the
design docs are not.

- **Ignore plans in git.** Add `*_plan.md` to `.gitignore`, with the user's
  approval, if it is not there. Ignoring the pattern, not only
  leaving the file unadded, stops a `git add -A` from committing a stale
  plan.
- **Nothing tracked refers to a plan.** No doc, comment, or commit message
  links to a `*_plan.md`. A reference to a file that no longer exists is
  worse than no reference.
- **A plan is not a backup.** A plan that outlives its work starts to
  contradict the spec. Anything in it that must survive moves into the spec
  or the design doc before the plan is deleted.

## Style

- Markdown, wrapped at about 80 columns.
- Use tables for matrices and mappings, and bullets for stage work. Use
  prose only for reasoning that does not fit in a bullet.
- Code font for every file, function, type, config key, route, and command.
- Bold the labels a reader scans for: **Result:**, **Green:**, **Step Na**,
  and the names of obstacles.

## Prose

Write every sentence of the plan with the `asd-ste100` skill, in
STE-flavoured mode. If that skill is not installed, apply at least these
rules:

- one term for one concept, defined once
- at most 20 words in an instruction and 25 in a description
- active voice and present tense, with the actor named by role
- the condition before the instruction
- no Latin abbreviations, no semicolons, and no clutter words
- headings in sentence case
