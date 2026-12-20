#!/usr/bin/env python3
"""Set up a Claude Code session: make the personal skills available, and keep their rules.

Runs as a SessionStart hook at startup, on --resume, and after a compaction.
It has four jobs:

  skills  Every skill in the personal-skills repository must be available,
          from claude.ai (~/.claude/skills/synced/) or installed locally.
          The hook links a missing skill into ~/.claude/skills from a clone
          of the repository. It removes its own link when a claude.ai copy
          arrives. It reports a claude.ai copy that differs from the
          repository, because only a new upload can update that copy.
  rules   Each file in the repository's plugins/setup-session/rules/ folder
          is kept as ~/.claude/rules/setup-session-<name>.md. The hook leaves
          a rule file that was edited by hand, and reports it.
  settings  Each value in required-settings.json is merged into
          ~/.claude/settings.json at every session start. A list gets the
          missing entries. Any other value is overwritten. Other settings
          stay.
  reload  After a compaction, it tells Claude to load the skills again.
          Compaction keeps only the start of each loaded skill, and drops
          the files that a skill told Claude to read.
  binc    It asks once whether to install the binc plugin, and saves the
          answer. With "yes", it links ~/.claude/skills/binc to the clone's
          plugins/binc, which loads as binc@skills-dir at the next start.
          The answer also covers circle-back: the hook links
          ~/.claude/skills/circle-back to the clone's plugins/circle-back.

The clone is in $CLAUDE_PLUGIN_DATA and is refreshed at most once a day.
Rules and settings come from the clone, so a change reaches every machine
without a new plugin upload. The hook never fails the session: problems become
warnings.

Usage: setup_session.py [--check] [--binc yes|no] [--selftest]
  --check     reports, and changes nothing
  --binc      saves the answer to the binc question, and links binc and circle-back for "yes"
"""

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

NAME = "setup-session"
REPO = os.environ.get("SETUP_SESSION_REPO", "https://github.com/Wibben/personal-skills.git")
REFRESH_S = 24 * 3600
COMPACT_NOTE = (
    "Claude Code compacted the context. Compaction keeps only the start of each skill that you loaded, "
    "and it drops the reference files that a skill told you to read. Before your next reply, "
    "load again with the Skill tool each skill in ~/.claude/rules/setup-session-skills.md whose "
    "condition applies to the current work. Do this even if you loaded the skill before the "
    "compaction. Then read again the reference files that each skill tells you to read for the "
    "current work. If the user turned off i-have-adhd with \"normal mode\", keep it off."
)
GIT_TIMEOUT_S = 40
CLAUDE = os.environ.get("SETUP_SESSION_CLAUDE", "claude")
LIST_TIMEOUT_S = 20
BINC = "binc"
CIRCLE_BACK = "circle-back"
BINC_QUESTION = (
    "The binc plugin from the personal-skills repository is not installed on this machine. Ask the "
    "user once, with AskUserQuestion, whether to install it. binc is an engineering subcontractor in "
    "one plugin: a Chief Engineer routes each brief to Design, Execution, QC, Debug, and Project "
    "Management. The answer also covers circle-back, a plugin that lists each decision that waits for "
    "the user above the prompt. Then save the answer with `python3 -I {hook} --binc yes` or "
    "`--binc no`. With yes, binc loads at the next session start. Do not ask again in this session."
)
FOOTER = re.compile(rf"\n<!-- {NAME} sha256=(?P<hash>[0-9a-f]+)[^>]*-->\n?\Z")


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def git(*args):
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
    try:
        subprocess.run(["git", *map(str, args)], check=True, capture_output=True, text=True,
                       timeout=GIT_TIMEOUT_S, env=env)
    except subprocess.CalledProcessError as error:
        lines = (error.stderr or "").strip().splitlines()
        raise OSError(lines[-1] if lines else f"git {args[0]} failed") from None
    except subprocess.TimeoutExpired:
        raise OSError(f"git {args[0]} took longer than {GIT_TIMEOUT_S} s") from None


def refresh(clone):
    """Clone the repository, or update the clone if it is older than a day."""
    stamp = clone.with_name(clone.name + ".fetched")
    if (clone / ".git").is_dir():
        if stamp.exists() and time.time() - stamp.stat().st_mtime < REFRESH_S:
            return
        git("-C", clone, "fetch", "--quiet", "--depth", "1", "origin", "HEAD")
        git("-C", clone, "reset", "--quiet", "--hard", "FETCH_HEAD")
    else:
        # Clone beside the target, then move it, so a failed clone leaves nothing behind.
        partial = clone.with_name(clone.name + ".partial")
        shutil.rmtree(partial, ignore_errors=True)
        shutil.rmtree(clone, ignore_errors=True)
        clone.parent.mkdir(parents=True, exist_ok=True)
        git("clone", "--quiet", "--depth", "1", REPO, partial)
        os.replace(partial, clone)
    stamp.touch()


def skill_files(root):
    return {p.relative_to(root): p for p in root.rglob("*")
            if p.is_file() and "__pycache__" not in p.parts
            and not any(part.startswith(".") for part in p.relative_to(root).parts)}


def same_skill(a, b):
    """True when two skill folders hold the same files, byte for byte."""
    files_a, files_b = skill_files(a), skill_files(b)
    return files_a.keys() == files_b.keys() and all(files_a[k].read_bytes() == files_b[k].read_bytes() for k in files_a)


def sync_skills(config, clone, project, write):
    """Return (changes, warnings)."""
    changes, warnings = [], []
    user_dir, source_dir = config / "skills", clone / "skills"
    names = sorted(d.name for d in source_dir.iterdir() if (d / "SKILL.md").is_file())
    for name in names:
        source, local = source_dir / name, user_dir / name
        ours = local.is_symlink() and local.resolve() == source.resolve()
        synced = [d for d in (user_dir / "synced").glob(f"*/{name}") if (d / "SKILL.md").is_file()]
        if synced:
            if ours:
                if write:
                    local.unlink()
                changes.append(f"removed the local link for {name}, because claude.ai now has it")
            if not any(same_skill(copy, source) for copy in synced):
                warnings.append(f"the claude.ai copy of {name} differs from the repository: upload the new version")
            continue
        if ours or (local / "SKILL.md").is_file() or (project / ".claude" / "skills" / name / "SKILL.md").is_file():
            continue
        if local.is_symlink() or local.exists():
            warnings.append(f"{local} exists but holds no SKILL.md, so {name} was not installed")
            continue
        if write:
            user_dir.mkdir(parents=True, exist_ok=True)
            local.symlink_to(source)
        changes.append(f"installed {name}")
    # Remove links of ours whose skill has left the repository.
    for link in (user_dir.iterdir() if user_dir.is_dir() else []):
        if link.is_symlink() and Path(os.readlink(link)).parent == source_dir and link.name not in names:
            if write:
                link.unlink()
            changes.append(f"removed {link.name}, because it is no longer in the repository")
    return changes, warnings


def sync_rules(config, rules_dir, write):
    """Return (changes, warnings, the text of the rules that changed)."""
    changes, warnings, changed = [], [], []
    target_dir = config / "rules"
    wanted = {f"{NAME}-{f.stem}.md": f.read_text().rstrip("\n") + "\n" for f in sorted(rules_dir.glob("*.md"))}
    present = {p.name: p for p in target_dir.glob(f"{NAME}-*.md")} if target_dir.is_dir() else {}

    def unchanged_by_hand(path):
        text = path.read_text()
        match = FOOTER.search(text)
        return match and digest(text[:match.start()]) == match["hash"], match and match["hash"]

    for name, body in wanted.items():
        path = target_dir / name
        if name in present:
            clean, recorded = unchanged_by_hand(path)
            if not clean:
                warnings.append(f"{path} was edited by hand, so it was not updated: move the edit into the repository")
                continue
            if recorded == digest(body):
                continue
        if write:
            target_dir.mkdir(parents=True, exist_ok=True)
            footer = f"<!-- {NAME} sha256={digest(body)} (managed: edit the rules in the personal-skills repository) -->\n"
            tmp = path.with_name(path.name + ".tmp")
            tmp.write_text(body + "\n" + footer)
            os.replace(tmp, path)
        changes.append(f"{'updated' if name in present else 'added'} the rule {name}")
        changed.append(body)
    for name, path in present.items():
        if name not in wanted:
            if unchanged_by_hand(path)[0]:
                if write:
                    path.unlink()
                changes.append(f"removed the rule {name}")
            else:
                warnings.append(f"{path} is no longer in the repository but was edited by hand, so it was kept")
    return changes, warnings, changed


def load_choices(data):
    path = data / "choices.json"
    try:
        return json.loads(path.read_text()) if path.is_file() else {}
    except ValueError:
        return {}


def save_choice(data, key, value):
    choices = load_choices(data)
    choices[key] = value
    data.mkdir(parents=True, exist_ok=True)
    tmp = data / "choices.json.tmp"
    tmp.write_text(json.dumps(choices, indent=2) + "\n")
    os.replace(tmp, data / "choices.json")


def installed_ids():
    """Return the IDs of the binc and circle-back plugins that Claude Code lists, or None if it cannot list them."""
    try:
        result = subprocess.run([CLAUDE, "plugin", "list", "--json"], capture_output=True, text=True,
                                timeout=LIST_TIMEOUT_S, check=True)
        prefixes = (BINC + "@", CIRCLE_BACK + "@")
        return {entry["id"] for entry in json.loads(result.stdout) if entry.get("id", "").startswith(prefixes)}
    except (OSError, subprocess.SubprocessError, ValueError, TypeError, KeyError):
        return None


def _plugin_link(config, clone, name):
    """Return the clone's plugin folder, its link in ~/.claude/skills, and whether that link is the hook's own."""
    source, link = clone / "plugins" / name, config / "skills" / name
    return source, link, link.is_symlink() and link.resolve() == source.resolve()


def _unlink(name, link, ours, write, reason=""):
    """Remove the hook's own link, and return the change."""
    if not ours:
        return []
    if write:
        link.unlink()
    return [f"removed the local link for {name}{reason}"]


def _link(name, source, link, write):
    """Make the link when its path is free. Return (changes, warnings)."""
    if link.is_symlink() or link.exists():
        return [], [f"{link} exists and is not the repository's {name}, so {name} was not linked"]
    if write:
        link.parent.mkdir(parents=True, exist_ok=True)
        link.symlink_to(source)
    return [f"installed {name}, which loads at the next session start"], []


def _sync_binc_link(config, clone, choice, ids, write):
    """Return (changes, warnings, question) for binc."""
    source, link, ours = _plugin_link(config, clone, BINC)
    if choice == "no" or not (source / ".claude-plugin" / "plugin.json").is_file():
        return _unlink(BINC, link, ours, write), [], None
    if ids is None:
        return [], [f"could not list the plugins, so {BINC} was not checked"], None
    if f"{BINC}@synced" in ids:
        return _unlink(BINC, link, ours, write, ", because claude.ai now has it"), [], None
    if ours:
        return [], [], None
    if choice is None:
        present = any(i.startswith(BINC + "@") for i in ids) or link.is_symlink() or link.exists()
        return [], [], None if present else BINC_QUESTION.format(hook=Path(__file__).resolve())
    changes, warnings = _link(BINC, source, link, write)
    return changes, warnings, None


def _sync_circle_back_link(config, clone, choice, ids, write):
    """Return (changes, warnings) for circle-back, which follows the answer to the binc question."""
    source, link, ours = _plugin_link(config, clone, CIRCLE_BACK)
    if choice == "no" or not (source / ".claude-plugin" / "plugin.json").is_file():
        return _unlink(CIRCLE_BACK, link, ours, write), []
    if ids is None or choice is None:
        return [], []
    if f"{CIRCLE_BACK}@synced" in ids:
        return _unlink(CIRCLE_BACK, link, ours, write, ", because claude.ai now has it"), []
    if ours:
        return [], []
    return _link(CIRCLE_BACK, source, link, write)


def sync_binc(config, clone, data, write):
    """Return (changes, warnings, question) for binc and circle-back. The question asks to install binc."""
    choice = load_choices(data).get(BINC)
    ids = None if choice == "no" else installed_ids()
    changes, warnings, question = _sync_binc_link(config, clone, choice, ids, write)
    more, warn = _sync_circle_back_link(config, clone, choice, ids, write)
    return changes + more, warnings + warn, question


def merge(current, required, prefix=""):
    """Merge required into current, in place. Return a description of each change."""
    changes = []
    for key, value in required.items():
        name = f"{prefix}{key}"
        if isinstance(value, dict):
            if not isinstance(current.get(key), dict):
                current[key] = {}
            changes += merge(current[key], value, f"{name}.")
        elif isinstance(value, list):
            if not isinstance(current.get(key), list):
                current[key] = []
            missing = [entry for entry in value if entry not in current[key]]
            current[key] += missing
            changes += [f"added {json.dumps(entry)} to {name}" for entry in missing]
        elif current.get(key) != value:
            current[key] = value
            changes.append(f"set {name} to {json.dumps(value)}")
    return changes


def sync_settings(config, required_file, write):
    """Return (changes, warnings)."""
    # Resolve a symlink, so a settings.json kept in a dotfiles repository stays a link.
    path = (config / "settings.json").resolve()
    try:
        settings = json.loads(path.read_text()) if path.exists() else {}
    except ValueError:
        return [], [f"{path} is not valid JSON, so the required settings were not applied"]
    changes = merge(settings, json.loads(required_file.read_text()))
    if changes and write:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(json.dumps(settings, indent=2, ensure_ascii=False) + "\n")
        os.replace(tmp, path)
    return [f"{change} in settings.json" for change in changes], []


def paths():
    """Return the Claude config folder, the plugin data folder, and the clone."""
    config = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
    data = Path(os.environ.get("CLAUDE_PLUGIN_DATA") or Path.home() / ".cache" / NAME)
    return config, data, data / "personal-skills"


def run(check, project):
    config, data, clone = paths()
    plugin_root = Path(os.environ.get("CLAUDE_PLUGIN_ROOT") or Path(__file__).resolve().parent.parent)
    changes, warnings, changed_rules, skills_changed, question = [], [], [], False, None
    if not check:
        try:
            refresh(clone)
        except OSError as error:
            fallback = "; using the copy on this machine" if (clone / "skills").is_dir() else ""
            warnings.append(f"could not update the skills repository ({error}){fallback}")
    if (clone / "skills").is_dir():
        more, warn = sync_skills(config, clone, project, write=not check)
        changes += more
        warnings += warn
        skills_changed = bool(more)
        more, warn, question = sync_binc(config, clone, data, write=not check)
        changes += more
        warnings += warn
        skills_changed = skills_changed or bool(more)
    else:
        warnings.append(f"no copy of {REPO} on this machine, so the skills were not checked")
    # Rules from the clone are newer than the plugin's own copy.
    rules_dir = next((d for d in (clone / "plugins" / NAME / "rules", plugin_root / "rules") if d.is_dir()), None)
    if rules_dir:
        more, warn, changed_rules = sync_rules(config, rules_dir, write=not check)
        changes += more
        warnings += warn
    required_file = next((f for f in (clone / "plugins" / NAME / "required-settings.json",
                                      plugin_root / "required-settings.json") if f.is_file()), None)
    if required_file:
        more, warn = sync_settings(config, required_file, write=not check)
        changes += more
        warnings += warn
    return changes, warnings, changed_rules, skills_changed, question


def choose_binc(answer):
    """Save the answer to the binc question, and link or unlink binc at once."""
    config, data, clone = paths()
    save_choice(data, BINC, answer)
    changes, warnings, _ = sync_binc(config, clone, data, write=True)
    print("\n".join([f"saved: {BINC} {answer}"] + changes + [f"warning: {w}" for w in warnings]))


def selftest():
    global CLAUDE
    with tempfile.TemporaryDirectory() as temp:
        base = Path(temp)
        os.environ.update(HOME=str(base / "home"), CLAUDE_CONFIG_DIR="", CLAUDE_PLUGIN_DATA=str(base / "data"))
        config, data, clone = paths()
        (clone / "plugins" / BINC / ".claude-plugin").mkdir(parents=True)
        (clone / "plugins" / BINC / ".claude-plugin" / "plugin.json").write_text("{}")
        listing = base / "list.json"
        stub = base / "claude"
        stub.write_text(f"#!/bin/sh\ncat '{listing}'\n")
        stub.chmod(0o755)
        CLAUDE = str(stub)
        link = config / "skills" / BINC

        listing.write_text(json.dumps([{"id": "setup-session@synced"}]))
        _, _, question = sync_binc(config, clone, data, write=True)
        assert question and "AskUserQuestion" in question and "--binc yes" in question, question

        save_choice(data, BINC, "no")
        assert sync_binc(config, clone, data, write=True) == ([], [], None), "choice no added something"
        assert not link.exists()

        save_choice(data, BINC, "yes")
        changes, warnings, question = sync_binc(config, clone, data, write=True)
        assert link.is_symlink() and link.resolve() == (clone / "plugins" / BINC).resolve(), "binc was not linked"
        assert changes and not warnings and question is None, (changes, warnings)
        assert sync_binc(config, clone, data, write=True) == ([], [], None), "a second run changed something"

        listing.write_text(json.dumps([{"id": f"{BINC}@synced"}]))
        changes, warnings, question = sync_binc(config, clone, data, write=True)
        assert not link.is_symlink() and changes and question is None, "the link stayed beside a synced binc"
        assert sync_binc(config, clone, data, write=True) == ([], [], None), "a synced binc added something"

        # The cases of circle-back. Each case sets the answer, the listing, and the links that it needs,
        # and each one runs when an earlier one fails.
        cb_source, cb_link = clone / "plugins" / "circle-back", config / "skills" / "circle-back"
        (cb_source / ".claude-plugin").mkdir(parents=True)
        (cb_source / ".claude-plugin" / "plugin.json").write_text("{}")
        no_plugins = json.dumps([{"id": "setup-session@synced"}])
        kept = cb_link / "keep" / "note.txt"

        def names_circle_back(texts):
            return any("circle-back" in text for text in texts)

        def link_as_the_hook_does():
            if not cb_link.is_symlink():
                cb_link.parent.mkdir(parents=True, exist_ok=True)
                cb_link.symlink_to(cb_source)

        def no_answer_then_yes():
            (data / "choices.json").unlink(missing_ok=True)
            listing.write_text(no_plugins)
            _, _, question = sync_binc(config, clone, data, write=True)
            words = (question or "").replace(str(Path(__file__).resolve()), "")
            assert "circle-back" in words, f"the question does not name circle-back: {question}"
            assert not cb_link.is_symlink() and not cb_link.exists(), "circle-back was linked with no answer"
            listing.write_text(json.dumps([{"id": "setup-session@synced"}, {"id": "circle-back@synced"}]))
            assert sync_binc(config, clone, data, write=True)[2], "a synced circle-back alone hid the question"
            listing.write_text(no_plugins)
            save_choice(data, BINC, "yes")
            changes, warnings, question = sync_binc(config, clone, data, write=True)
            assert cb_link.is_symlink() and cb_link.resolve() == cb_source.resolve(), "circle-back was not linked"
            assert names_circle_back(changes) and not warnings and question is None, (changes, warnings)
            assert sync_binc(config, clone, data, write=True) == ([], [], None), "a second run changed something"

        def synced_circle_back():
            save_choice(data, BINC, "yes")
            listing.write_text(no_plugins)
            sync_binc(config, clone, data, write=True)
            link_as_the_hook_does()
            listing.write_text(json.dumps([{"id": f"{BINC}@synced"}, {"id": "circle-back@synced"}]))
            changes, warnings, question = sync_binc(config, clone, data, write=True)
            assert not cb_link.is_symlink(), "the circle-back link stayed beside a synced circle-back"
            assert not link.is_symlink(), "the binc link stayed beside a synced binc"
            assert names_circle_back(changes) and not warnings and question is None, (changes, warnings)
            assert sync_binc(config, clone, data, write=True) == ([], [], None), "a synced circle-back added something"

        def plain_folder():
            save_choice(data, BINC, "yes")
            listing.write_text(no_plugins)
            if cb_link.is_symlink():
                cb_link.unlink()
            kept.parent.mkdir(parents=True, exist_ok=True)
            kept.write_text("mine")
            for _ in range(2):
                changes, warnings, _ = sync_binc(config, clone, data, write=True)
                assert names_circle_back(warnings), f"no warning names circle-back: {warnings}"
                assert not names_circle_back(changes), f"a change names circle-back: {changes}"
                assert not cb_link.is_symlink() and kept.is_file() and kept.read_text() == "mine", \
                    "the folder at the circle-back link path changed"

        def answer_no():
            if cb_link.is_dir() and not cb_link.is_symlink():
                shutil.rmtree(cb_link)
            save_choice(data, BINC, "yes")
            listing.write_text(no_plugins)
            sync_binc(config, clone, data, write=True)
            link_as_the_hook_does()
            save_choice(data, BINC, "no")
            changes, warnings, question = sync_binc(config, clone, data, write=True)
            assert not cb_link.is_symlink() and not cb_link.exists(), "the circle-back link stayed after the answer no"
            assert names_circle_back(changes) and not warnings and question is None, (changes, warnings)

        failed = []
        for case in (no_answer_then_yes, synced_circle_back, plain_folder, answer_no):
            try:
                case()
            except AssertionError as error:
                failed.append(f"{case.__name__}: {error}")
        assert not failed, "\n".join(failed)
    print("setup_session: selftest passed")


def main(argv):
    parser = argparse.ArgumentParser(description="Set up a Claude Code session for the personal skills.")
    parser.add_argument("--check", action="store_true", help="Report what is needed, and change nothing.")
    parser.add_argument("--binc", choices=("yes", "no"), help="Save the answer to the binc question.")
    parser.add_argument("--selftest", action="store_true", help="Run the self-test and exit.")
    args = parser.parse_args(argv)
    if args.selftest:
        selftest()
        return
    if args.binc:
        choose_binc(args.binc)
        return
    check = args.check
    try:
        hook_input = {} if check or sys.stdin.isatty() else json.loads(sys.stdin.read() or "{}")
    except ValueError:
        hook_input = {}
    project = Path(os.environ.get("CLAUDE_PROJECT_DIR") or hook_input.get("cwd") or os.getcwd())
    try:
        changes, warnings, changed_rules, skills_changed, question = run(check, project)
    except OSError as error:
        changes, warnings, changed_rules, skills_changed, question = [], [f"setup failed: {error}"], [], False, None

    if check:
        needed = [f"needed: {c}" for c in changes] + (["needed: ask whether to install binc"] if question else [])
        print("\n".join(needed + [f"warning: {w}" for w in warnings]) or "all set")
        return
    output = {}
    if changes or warnings:
        message = f"{NAME}: " + "; ".join(changes + warnings) + "."
        output["systemMessage"] = message.replace(str(Path.home()), "~")
    specific = {}
    if skills_changed:
        specific["reloadSkills"] = True
    context = []
    if changed_rules:
        # Rules can load before this hook writes them, so give this session the new text too.
        context.append(f"The {NAME} hook changed these rules in ~/.claude/rules/. "
                       "They apply from now on:\n\n" + "\n\n".join(changed_rules))
    if hook_input.get("source") == "compact":
        context.append(COMPACT_NOTE)
    if question:
        context.append(question)
    if context:
        specific["additionalContext"] = "\n\n".join(context)
    if specific:
        output["hookSpecificOutput"] = {"hookEventName": "SessionStart", **specific}
    if output:
        print(json.dumps(output))


if __name__ == "__main__":
    main(sys.argv[1:])
