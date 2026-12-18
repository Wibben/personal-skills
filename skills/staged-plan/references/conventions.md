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
  place, and report the change to the user in your reply. An
  alternative appears only as a "do not" for a real temptation (see the
  rule for "do not").
- **Put each design point in the stage it changes.** A general design
  section collects everything and helps nobody. Keep one only for three or
  more items that apply to every stage.
- **Open questions mean a draft.** The finished plan has no Questions
  section.
- **Say "do not" only for real temptations.** Warn against X only when
  something in the plan makes X look like the right move.
- **Name each extension point, with its evidence.** When a stage builds a
  structure for future uses, such as an operations table where one flag
  would do today, add an **Extension point.** bullet. It names at least two
  future uses, each with a source: a ticket, the user's words, or code
  that already repeats the shape. A use with no source becomes a Question.
  A reviewer keeps a named extension point.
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
- **Name only real things.** Every file, function, type, field, route, and
  config key in the plan exists, or a stage creates it. A name from a
  research finding goes in only after you read the cited lines.
- **Read the whole plan again at the end.** Editing creates contradictions,
  so search for them. Each **Green:** line needs a matching row in the
  verification table. Nothing that an edit deleted may still appear in a
  later stage. No template comment is left.

## Questions

1. **Draft.** The last section of the plan is `## Questions`. Number the
   questions in the order of the stages they affect, so the user can
   answer from the top.
2. **Answer.** The user writes each answer under its question,
   one at a time.
3. **Fold.** Move each answer into the section it affects, written as part
   of the design (not "the user said" or "decided"). Delete the question.
   When the last question goes, the section goes too.

A question must change the work. These earn a question:

- a choice between designs that are materially different
- a scope decision: is the deliverable X, or X and Y
- a fact about hardware, an external system, or intent that the code does
  not show, and that research could not find

These do not earn a question: facts in the source, choices with an obvious
default (state your pick and move on), and matters of taste.

Write each question so that one word can answer it: state the choice, the
trade-off in one clause, and your own preference.

> Example: "**Link scope** — one share token with a hide-prices flag, or
> separate public and private tokens? One token is simpler, but revoking it
> ends both views. I prefer separate tokens."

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
