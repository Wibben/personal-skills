# Writing skills

Read this guide when you write, add, or change a skill, and when Mode 2
reviews a skill. It has five sections:

1. [Levels](#levels): where each fact goes.
2. [Pointers](#pointers): how to word a `description`, and a line that
   names a reference file.
3. [Before you add a line](#before-you-add-a-line): the steps that come
   before new text.
4. [Prune](#prune): what to cut.
5. [Form](#form): the shape of the text, and the front matter.

## Levels

Put each fact on the lowest level that still reaches Claude before it
needs the fact. Each level in the table loads less often than the level
before it, so it costs less context.

| Level | Holds | Loads | Size |
|---|---|---|---|
| `description`, and `when_to_use` when the skill has one | What the skill is for, and the cases that start it | In each session | At most 1,536 characters for the two texts together. Claude Code cuts the rest in the skill list |
| The body of `SKILL.md` | What each use needs: the rules, and the steps that a run must not skip | At each use | Less than 500 lines |
| A file in `references/` | What some cases need | When its pointer line fits the case | One topic |
| The `--help` of a script | Options, values, and examples | When Claude picks the command | No limit |
| The errors of a script | The right name, the fix, and the next step | When a call is wrong | No limit |

The two size limits come from the skill page of the Claude Code
documentation, <https://code.claude.com/docs/en/skills.md>, as read on
2026-12-22. The page gives no limit for the `description` alone, no limit
in tokens, and no size for a reference file.

- The body of `SKILL.md` loads in full each time the skill starts. Move
  detail that only some cases need into `references/`.
- `SKILL.md` names each reference file. It says what the file holds, and
  when to load it. [Pointers](#pointers) gives the form of that line.
- A compaction keeps only the first 5,000 tokens of each loaded skill,
  and drops the reference files that Claude read. So put the rules that
  must stay after a compaction in the first 5,000 tokens of `SKILL.md`.
  "What it does when a session starts" in the `README.md` of the
  `setup-session` plugin gives this fact.

## Pointers

A pointer is a `description`, or a line in `SKILL.md` that names a
reference file. Claude reads the pointer to decide if it reads the
material. So the words of the pointer decide when Claude gets the
material.

- Say what the material is, and the case in which to read it.
- Put the words that decide first.
- Write a reference line in this form: "Read `<file>` when `<case>`."
- A `description` is for Claude, not for a person. It says what the skill
  is for, and it names the phrases that users type for each case that
  starts the skill.
- A `description` keeps the words that users type for one request, such
  as "review, inspect, audit". "Skill and tool descriptions" in the
  `asd-ste100` skill has this house rule.
- A `description` does not repeat the body. Keep it short, because the
  descriptions of all skills share one context budget.

## Before you add a line

Do these steps in order. Stop at the first step that handles the change.

1. **Fix it below the skill.** Change an error message, add an option, or
   add a check to a script. A check that a script can make goes in
   `scripts/`, not in prose.
2. **The line earns its place.** Add the line only when a new session
   does worse without it. [Prune](#prune) gives the test. When the line
   fails the test, add nothing. For a new part, follow
   `.claude/rules/earn-its-place.md` at the root of the repository.
3. **Change the line that has the idea.** Add no second line for the same
   idea, so each rule has one place.
4. **Pick the level.** Use the table in [Levels](#levels).

## Prune

- For each sentence, ask if a new session does the same without it. A
  run answers that question, not a debate.
- A sentence that the current model follows by default fails the test.
  Keep what pushes Claude away from its defaults.
- When a sentence fails the test, remove the whole sentence. Do not cut
  words from it.
- Leave out what `--help` or a config file shows. Claude can read the
  source, and a copy goes stale.
- Write the rule, and put the story of the incident in the commit
  message.
- State what to do. Write a ban only for a guard, and put the right
  action next to the ban.
- End each step on a check that tells done from not done.

## Form

- **Goals over railroading.** Newer models do better with goals and
  constraints than with rigid step lists. Keep the steps that a run must
  not skip.
- **No shouting.** Remove emphasis written for older models ("CRITICAL",
  "ALWAYS", "YOU MUST") unless a rule is safety-critical.
- **Gotchas.** A short section of real failures is the highest-value
  content in a skill. Keep it, and add to it.
- **Front matter.** Custom keys go under `metadata:`. Consider these
  fields:
  - `disable-model-invocation: true` for a skill with destructive effects
  - `context: fork` for a skill that reads a lot and returns a short
    result
  - `paths:` to limit where a skill fires
