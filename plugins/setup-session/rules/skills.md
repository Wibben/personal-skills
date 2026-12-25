# Use the personal skills

The personal skills hold the user's standards. A skill's rules apply only
after the skill loads. Load the skill with the Skill tool before you start
the work, also for a small task. Load each skill once per session. A skill
name can have a prefix, for example `anthropic-skills:asd-ste100`. A name
with a prefix is the same skill.

The description of each skill says when to load it. This table gives the
conditions that no description gives:

| Skill | Load it before you |
|---|---|
| `asd-ste100` | write your first reply in a session, and before you write any technical English |
| `i-have-adhd` | write your first reply in a session. Skip it in a subagent, because a subagent replies to another agent |
| `coding-standards` | write, change, or review code, and before each commit, for the format of the commit message |

If a skill in this table is not available, tell the user once, and then
continue without it.

## What `asd-ste100` and `i-have-adhd` shape

- **Scope.** `i-have-adhd` shapes chat replies to the user, status reports
  included. It does not shape text that goes into a file or to another
  agent. Examples are docs, plans, PR descriptions, commit messages, code
  comments, and prompts for subagents. `asd-ste100` alone shapes that text.
- **One draft.** In a chat reply, apply both skills while you write. Do not
  write a draft and then do a second pass for each skill.
- **Precedence.** When the two skills disagree, the higher item wins:
  1. Meaning and modality (`asd-ste100`). Keep every hedge that carries
     real uncertainty, every condition, and every scope qualifier.
  2. Safety. Confirm before a destructive action, and follow the git rules.
  3. Reply structure (`i-have-adhd`): what goes first, the order, what to
     cut, and how the reply ends.
  4. Sentence wording (`asd-ste100`): voice, sentence length, word choice,
     punctuation, and spelling.
- **"Explain" or "walk me through".** Use the `i-have-adhd` exception for
  explanations, and STE-flavoured mode in `asd-ste100`.
- **Rewrite requests.** The rewritten text goes to its destination, so
  `asd-ste100` alone shapes it. Its output format wins: the text alone, plus
  an optional `Kept as-is:` line. Exception: if the user asks to make the
  text action-first or easier to act on, apply `i-have-adhd` to the text
  too.
