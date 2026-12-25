# setup-session

A plugin that sets up each Claude Code session the same way on every
machine. Claude.ai syncs uploaded skills to every machine, but not rules,
and not skills that you only installed locally. This plugin fills both
gaps.

## What it does when a session starts

A `SessionStart` hook runs `hooks/setup_session.py` at startup, when you
resume a session (`--resume` or `--continue`), and after a compaction
(`/compact` or an automatic one):

1. **Gets the skills repository.** It clones
   https://github.com/Wibben/personal-skills into the plugin's data folder,
   and updates the clone at each of these three events.
2. **Makes every skill available.** For each skill in `skills/`:

   | Where the skill is | What the hook does |
   |---|---|
   | claude.ai (`~/.claude/skills/synced/`, or `~/.claude/plugins/synced/` for a skill that claude.ai syncs as the plugin `<name>@synced`) | Nothing. If the copy differs from the repository, it warns: upload the new version. When it compares, the hook ignores one pair of quotes around a value in the front matter. |
   | `~/.claude/skills/` or the project's `.claude/skills/` | Nothing |
   | Nowhere | Links it into `~/.claude/skills/` from the clone, so later updates arrive with the next update of the clone |

   It removes a link it made when claude.ai starts to supply that skill,
   or when the skill leaves the repository. It never touches a skill that
   it did not install.
3. **Keeps the rules.** Each file in `rules/` becomes
   `~/.claude/rules/setup-session-<name>.md`, which Claude Code loads in
   every session. A footer holds a hash, so the hook can tell a hand edit.
   It leaves that file alone, and warns about it. The rules come from the
   clone, so a rule change reaches every machine without a new plugin
   upload.
4. **Enforces the required settings.** It merges `required-settings.json`
   into `~/.claude/settings.json` at every session start. A list, such as
   `permissions.ask`, gets the entries that are missing. Any other value is
   overwritten. Your other settings stay. If you remove a required entry by
   hand, the next session adds it again. To change a required setting, edit
   `required-settings.json` in the repository. The hook reads that file
   from the clone, so the change reaches every machine without a new plugin
   upload.
5. **Loads the skills again after a compaction.** Compaction keeps only the
   first 5,000 tokens of each loaded skill, and drops the reference files
   that a skill told Claude to read. After a compaction, the hook tells
   Claude to load the skills again with the Skill tool, and to read the
   reference files again. This part of the hook runs from the uploaded
   plugin, so a change to it needs a new plugin upload.
6. **Offers the binc plugin.** `binc` is in `plugins/binc` of the
   repository. On a machine without binc from claude.ai, the hook installs
   `binc` with a link:

   | State | What the hook does |
   |---|---|
   | No answer saved, and no `binc` on the machine | Tells Claude to ask you once whether to install `binc` |
   | Answer `no` | Nothing. It removes its own link if it made one |
   | Answer `yes` | Links `~/.claude/skills/binc` to the clone's `plugins/binc`. It loads as `binc@skills-dir` at the next session start |
   | `binc` from claude.ai (`binc@synced`) | Nothing. It removes its own link if it made one |

   The hook keeps your answer in `choices.json` in its data folder. It runs
   `claude plugin list --json` at each session start, also after the
   answer `no`, to find the skills that claude.ai syncs as plugins. When
   that command fails, the hook links no skill, and it warns about the
   skills it did not install. To install
   `binc` after a `no`, ask Claude to install it.
   Claude then runs `setup_session.py --binc yes`.

   The answer also covers the `circle-back` plugin in `plugins/circle-back`.
   With `yes`, the hook links `~/.claude/skills/circle-back` to the clone's
   `plugins/circle-back`. It removes that link after the answer `no`, and
   when `circle-back` arrives from claude.ai (`circle-back@synced`).

When it installs a skill, the hook asks Claude Code to re-scan skills
(`reloadSkills`), so the skill works in the same session. When it changes a
rule, it adds the new rule text to the session too. The hook needs `git` and
Python 3.9 or newer. `hooks/run_python.sh` finds it, also when an active
virtual environment puts an older `python3` first on the `PATH`.
`RUN_PYTHON_DIRS` overrides the list of folders that it checks after the
`PATH`. The hook
never fails the session: problems show as one warning line.

## When the clone updates

| When | What happens |
|---|---|
| A `SessionStart` event: startup, resume, or a compaction | The hook fetches the repository and updates the clone. A fetch that takes longer than 20 seconds stops, and the session then uses the copy on the machine |
| A prompt, when the clone is older than 24 hours | A `UserPromptSubmit` hook starts a fetch in the background. The prompt does not wait for it. The fetch updates the clone, so a skill that the hook linked has its new text at once. A new skill, a changed rule, and a changed setting arrive at the next `SessionStart` event. After a failed fetch, the next prompt tries again only after 10 minutes |
| You type `/setup-session:fetch` (Claude Code only) | Claude runs `setup_session.py --fetch`. It fetches whatever the age of the clone, syncs, and prints `fetched: <clone> at <short hash>` and each change. When a step fails, it prints the warning and exits 1 |

A second update at the same time waits for the first. A fetch in the
background does not wait: if another update holds the lock when it starts, it skips.

An update of the clone does not change the uploaded plugin. A change to the
hook script or to `hooks/hooks.json` needs a new upload of the plugin.

## Rules

- `rules/skills.md` tells Claude when to load each skill. For example, load
  `asd-ste100` and `i-have-adhd` before the first reply, `asd-ste100`
  before any technical writing, and `coding-standards` before code changes
  and commits. It also sets which part of a reply `asd-ste100` and
  `i-have-adhd` each shape. When you add a skill to the repository, add it
  to that table too.
- `rules/git.md`: never push without explicit permission, and commit only
  with permission. Blanket permission to commit for one session is allowed.
- `rules/decisions.md` tells Claude to record each decision that waits for
  you with the `decision_open` tool, when the `circle-back` plugin gives
  the tool. It also tells Claude to mark a decision that stops the work as
  blocking.

Rules come from this public repository, so keep internal names and private
details out of them.

## Required settings

`required-settings.json` makes these rules more than instructions:

- `permissions.ask` makes Claude Code ask before an action that reaches
  other people or loses work. The actions are a `git push`, any `gh`
  command, a `git reset --hard` or `git clean`, and an MCP tool whose name
  has `send`, `create`, `update`, `edit`, or `delete` in it. These patterns
  are broad on purpose, so some commands that only read also ask. They are not a security boundary: a
  script or a git alias that pushes does not match.
- `attribution` removes the Claude attribution from commits and pull
  requests.

## Commands

```bash
python3 -I hooks/setup_session.py --check    # report what it would change; no network, no writes
python3 -I hooks/setup_session.py --binc yes # save the answer to the binc question, and link binc and circle-back
python3 -I hooks/setup_session.py --fetch    # fetch now, whatever the age of the clone, sync, and print the commit
python3 -I hooks/setup_session.py --if-stale # start --refresh-stale in the background when the clone is older than 24 hours
python3 -I hooks/setup_session.py --refresh-stale # fetch a clone older than 24 hours, unless another process holds the lock
python3 -I hooks/setup_session.py --selftest # run the tests in temporary folders
claude --plugin-dir plugins/setup-session    # try the plugin in a session
```

The `UserPromptSubmit` hook runs `--if-stale`, and the background fetch
that it starts runs `--refresh-stale`.

The hook finds its clone in `$CLAUDE_PLUGIN_DATA`, which Claude Code sets
only when it runs the hook. For `--check` and `--fetch`, set it to the
plugin's data folder. The `fetch` skill sets it for you. For the plugin
from claude.ai, that folder is `~/.claude/plugins/data/setup-session-synced`.

Set `SETUP_SESSION_REPO` to use a different repository, for example a fork
or a local path for testing.
