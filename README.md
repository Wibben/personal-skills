# Personal skills

A collection of Claude Code skills. Each folder in `skills/` is one skill: a
`SKILL.md` file, plus the references and scripts that it loads when needed.

| Skill | Use it for | Works best with |
|---|---|---|
| [`asd-ste100`](skills/asd-ste100/SKILL.md) | Writing or rewriting technical prose: docs, plans, PR descriptions, commit messages, comments. ASD-STE100, Zinsser, Google developer style, and Canadian spelling. | — |
| [`i-have-adhd`](skills/i-have-adhd/SKILL.md) | Shaping replies into a more effective format: next action first, numbered steps, state restated each turn, no preamble or closers. Stays on until "normal mode". The `setup-session` rules set which replies it shapes when `asd-ste100` is also loaded. | — |
| [`coding-standards`](skills/coding-standards/SKILL.md) | Writing and reviewing code. General rules, plus files for C and C++, firmware, Python, web, shell, debug scripts, and validation scripts. Includes a code-review procedure. | `asd-ste100` |
| [`staged-plan`](skills/staged-plan/SKILL.md) | Writing a staged plan from a template, answering its questions, and executing it stage by stage. Each stage ends on a check that a reader can run, and the plan works from a cold start. | `asd-ste100`, `coding-standards` |
| [`debugging`](skills/debugging/SKILL.md) | Finding the root cause of a bug from a debug plan driven by hypotheses. Reproduce, collect sourced evidence, change one variable per experiment, and prove the cause before the fix. | `staged-plan` |
| [`delegation`](skills/delegation/SKILL.md) | Briefing, running, and judging subagents: the brief, the report, a judge above its crew, varied order, and evidence over judgment. | — |
| [`colour-scheme`](skills/colour-scheme/SKILL.md) | Light and dark colour schemes for web pages, UIs, artifacts, and slide decks, built from the 348 palettes in *A Dictionary of Colour Combinations*. Chains related schemes for cards and other nested areas, previews candidates as HTML, and outputs CSS or JSON. | — |
| [`config-cleanup`](skills/config-cleanup/SKILL.md) | Auditing and tidying `~/.claude`: stale files, dead config entries, one-off permissions, settings that contradict `CLAUDE.md`, outdated prices, and memory hygiene. Install with `--user`. | — |

The skills refer to each other by name, but each one works alone. Where a
skill depends on another one, it carries a short fallback.

## Importing the skills

### Instructions for Claude

If a user asks you to import skills from this repository, do this:

1. **Choose the target.**
   - If the current project has a `.claude/` directory, install into
     `<project>/.claude/skills/`.
   - Otherwise, install into `~/.claude/skills/`.
   - If the user names a target, use it.
   - `config-cleanup` always goes into `~/.claude/skills/`
     (`install.sh --user config-cleanup`), because it works on the user's
     own Claude Code directory, not on a project.
2. **Choose the skills.** Install all of them unless the user names some.
   Tell the user if a skill they picked works best with one they did not.
3. **Run the installer** from the project directory:

   ```bash
   <this-repo>/install.sh                        # auto target, all skills
   <this-repo>/install.sh --user                 # force ~/.claude/skills
   <this-repo>/install.sh --project . coding-standards
   ```

   By default the installer symlinks into `~/.claude/skills`, so a
   `git pull` here updates the skills. It copies into a project, because a
   project's `.claude/` is often committed and a symlink to a personal path
   breaks for everyone else. `--copy` and `--link` override this.
4. **Resolve conflicts with the user.** Exit code 2 means a skill with the
   same name already exists and differs. Show the user the difference
   (`diff -r`), and rerun with `--force` only if they agree.
5. **Report** what was installed, where, and in which mode. If a new skill
   does not show up in the running session, start a new one.

### Manual install

Copy or symlink a folder from `skills/` into `~/.claude/skills/` or
`<project>/.claude/skills/`. Run `./install.sh --help` for the options.

## Adding a skill

1. Create `skills/<name>/SKILL.md` with `name` and `description` in the
   front matter. The description decides when Claude loads the skill, so it
   names the tasks and the trigger phrases.
2. Keep `SKILL.md` short. Move detail that is needed only sometimes into
   `references/`, and deterministic checks into `scripts/` (standard library
   only, so the skill has no install step).
3. Add a row to the table in this README.
4. Add the skill to `manifest.json`, with a source for anything it takes
   from elsewhere (see `.claude/skills/update-skills/SKILL.md`, mode 3).

## Plugins

[`plugins/setup-session`](plugins/setup-session/README.md) sets up each
session on any machine. At startup it installs any skill from this
repository that is missing, whether you expected it from claude.ai or
from a local install. It also keeps the rules that tell Claude when to
load each skill in `~/.claude/rules/`.

[`plugins/binc`](plugins/binc/README.md) is an engineering subcontractor
in one plugin. The Chief Engineer routes each brief to the departments.
Design writes a staged plan, and Execution builds it stage by stage. QC
reviews each stage commit, and Debug finds the root cause of a bug.
Project Management, HR, and Finance support them. It works best with
`asd-ste100`, `coding-standards`, and `i-have-adhd`.

[`plugins/circle-back`](plugins/circle-back/README.md) keeps each decision
that waits for you, and a row above the prompt shows the count. On the
terminal, `ctrl+x c` or `/circle-back` expands the row into one tab for each
decision. On the other surfaces, `/circle-back` opens a pane. The model
records a decision with a tool, and each question of a question dialog
counts too. A blocking decision opens the question dialog by itself when the
model's turn ends.
`setup-session` links it when it links binc.

## Working on this repository

`update-skills` lives in `.claude/skills/`, so it loads only when you work
in this repository and is never installed elsewhere. It pulls changes from
the projects that skills came from, and reviews skills for a newer model.

## Sources and updates

`manifest.json` records where each skill came from: GitHub projects, local
files, web pages, and books. It also records the model each skill was last
reviewed for. The `update-skills` skill uses it to pull upstream changes and
to review skills for a newer model. Sources that are private files on one
machine go in `manifest.local.json`, which git ignores.

## Licence

MIT, in `LICENSE`. Third-party content keeps its own licence. The sources and
their copyright holders are in `THIRD_PARTY_NOTICES.md`.
