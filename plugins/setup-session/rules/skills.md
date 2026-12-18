# Use the personal skills

The personal skills hold the user's standards. A skill's rules apply only
after the skill loads. Load the skill with the Skill tool before you start
the work, also for a small task. Load each skill once per session, and
again after each compaction: compaction keeps only the start of a skill. A skill name can have a prefix, for example
`anthropic-skills:asd-ste100`. A name with a prefix is the same skill.

| Skill | Load it before you |
|---|---|
| `asd-ste100` | write your first reply in a session, and before you write any technical English. Technical English includes replies, status reports, specs, plans, docs, READMEs, PR descriptions, commit messages, code comments, docstrings, error messages, and prompts for other agents. Use STE-flavoured mode for explanations and Strict mode for procedures |
| `i-have-adhd` | write your first reply in a session. Skip it in a subagent, because a subagent replies to another agent. It stays on until the user says "normal mode". See the next section for what it shapes |
| `coding-standards` | write, change, or review code, and before each commit. It sets when to commit and the format of the commit message |
| `staged-plan` | write, refine, or execute a staged plan |
| `debugging` | debug a bug, a crash, a regression, a failure, or a flaky test |
| `delegation` | write a prompt for a subagent, start a crew of agents, or judge agent output |
| `binc:chief-engineer` | take a brief for a software change, a bug, or a review that the binc departments can run |
| `binc:design` | write or refine a staged plan |
| `binc:execute` | execute a plan stage by stage |
| `binc:qc` | QC or inspect a committed code change or a branch, and after each stage commit of a plan |
| `colour-scheme` | choose colours for a web page, a UI, an artifact, or a slide deck |
| `config-cleanup` | audit or clean up `~/.claude` |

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
