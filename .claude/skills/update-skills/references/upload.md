# Upload to claude.ai

Each skill of `skills/` is also a plugin in My Uploads on claude.ai, with
the name of the skill.

1. Build a wrapper folder in the scratchpad:
   `<name>/.claude-plugin/plugin.json` with `name`, `description`, and the
   `version` from `metadata.version` of the skill, and
   a copy of the skill at `<name>/skills/<name>/`.
2. Upload the wrapper folder as a plugin.

- The plugins of `plugins/` upload from their own folders.
- claude.ai refuses a plugin description of more than 500 characters. A
  `SKILL.md` description can have 1,536 characters. Shorten only the
  text in the `plugin.json` of the wrapper.
- To find a copy that is behind, compare `skills/<name>` with
  `~/.claude/plugins/synced/<org>/<name>~gN/skills/<name>`. A `name:`
  with quotes in the synced copy is no difference.
