---
name: fetch
description: "Force fetch for setup-session: update the clone of the personal-skills repository now, whatever its age. Use when the user types /setup-session:fetch, or asks to force fetch, re-fetch, refresh, or update the personal skills. Works only in Claude Code."
---

# Force fetch

This skill works only in Claude Code. If the command in step 1 still
shows a name in `${...}`, tell the user that, and stop.

1. Run this command with the Bash tool:
   `CLAUDE_PLUGIN_DATA="${CLAUDE_PLUGIN_DATA}" sh "${CLAUDE_PLUGIN_ROOT}/hooks/run_python.sh" "${CLAUDE_PLUGIN_ROOT}/hooks/setup_session.py" --fetch`
2. Show each output line to the user.
3. If a line says that a rule changed, read that file in
   `~/.claude/rules/` again. A skill that the command installed loads
   at the next session start.
