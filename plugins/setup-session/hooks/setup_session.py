#!/usr/bin/env python3
"""Set up a Claude Code session: make the personal skills available, and keep their rules.

Runs as a SessionStart hook at startup, on --resume, and after a compaction. It updates a clone of the
personal-skills repository in $CLAUDE_PLUGIN_DATA. Then it links each skill that is missing, keeps the
rules and the required settings, and offers the binc plugin. After a compaction, it tells Claude to load
the skills again. At a prompt, --if-stale starts a background fetch of a clone older than 24 hours. The hook
never fails the session: problems become warnings. plugins/setup-session/README.md has the detail.
"""

import argparse
import contextlib
import fcntl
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
RETRY_S = 600
COMPACT_NOTE = (
    "Claude Code compacted the context. Compaction keeps only the start of each skill that you loaded, "
    "and it drops the reference files that a skill told you to read. Before your next reply, "
    "load again with the Skill tool each skill in ~/.claude/rules/setup-session-skills.md whose "
    "condition applies to the current work. Do this even if you loaded the skill before the "
    "compaction. Then read again the reference files that each skill tells you to read for the "
    "current work. If the user turned off i-have-adhd with \"normal mode\", keep it off."
)
GIT_TIMEOUT_S = 40
START_TIMEOUT_S = 20
LOCK_WAIT_S = 15
CLAUDE = os.environ.get("SETUP_SESSION_CLAUDE", "claude")
LIST_TIMEOUT_S = 10
NOT_LISTED = object()
BINC = "binc"
CIRCLE_BACK = "circle-back"
BINC_QUESTION = (
    "The binc plugin from the personal-skills repository is not installed on this machine. Ask the "
    "user once, with AskUserQuestion, whether to install it. binc is an engineering subcontractor in "
    "one plugin: a Chief Engineer routes each brief to Design, Execution, QC, Debug, and Project "
    "Management. The answer also covers circle-back, a plugin that lists each decision that waits for "
    "the user above the prompt. Then save the answer with `{python} -I {hook} --binc yes` or "
    "`--binc no`. With yes, binc loads at the next session start. Do not ask again in this session."
)
QUOTED_VALUE = re.compile(r"""(?P<key>[ \t]*[\w-]+:[ \t]+)(?P<q>["'])(?P<value>.*)(?P=q)(?P<cr>\r?)""")
FOOTER = re.compile(rf"\n<!-- {NAME} sha256=(?P<hash>[0-9a-f]+)[^>]*-->\n?\Z")


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def git(*args, timeout_s=GIT_TIMEOUT_S):
    """Run git, and return its stdout."""
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
    command = args[2] if args[0] == "-C" else args[0]
    try:
        return subprocess.run(["git", *map(str, args)], check=True, capture_output=True, text=True,
                              timeout=timeout_s, env=env).stdout
    except subprocess.CalledProcessError as error:
        lines = (error.stderr or "").strip().splitlines()
        raise OSError(lines[-1] if lines else f"git {command} failed") from None
    except subprocess.TimeoutExpired:
        raise OSError(f"git {command} took longer than {timeout_s} s") from None


@contextlib.contextmanager
def locked(clone, wait_s):
    """Hold the update lock <clone>.lock for the with block. Yield True when it holds the lock, else False.

    It tries each 0.1 s until wait_s ends, and once when wait_s is 0. The kernel releases the lock when
    the process ends, so a crash leaves no stale lock.
    """
    lock = clone.with_name(clone.name + ".lock")
    lock.parent.mkdir(parents=True, exist_ok=True)
    with open(lock, "a") as handle:
        give_up_timestamp = time.monotonic() + wait_s
        while True:
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                got = True
            except BlockingIOError:
                got = False
            if got or time.monotonic() >= give_up_timestamp:
                break
            time.sleep(0.1)
        yield got


def _take_lock(stack, clone):
    """Enter the update lock on stack, with LOCK_WAIT_S. Return None when it holds the lock, else the reason."""
    try:
        if stack.enter_context(locked(clone, LOCK_WAIT_S)):
            return None
    except OSError as error:
        return f"could not open the update lock ({error})"
    return "another session holds the update lock"


def refresh(clone, timeout_s=GIT_TIMEOUT_S):
    """Clone the repository, or update the clone."""
    stamp = clone.with_name(clone.name + ".fetched")
    if (clone / ".git").is_dir():
        git("-C", clone, "fetch", "--quiet", "--depth", "1", "origin", "HEAD", timeout_s=timeout_s)
        git("-C", clone, "reset", "--quiet", "--hard", "FETCH_HEAD", timeout_s=timeout_s)
    else:
        # Clone beside the target, then move it, so a failed clone leaves nothing behind.
        partial = clone.with_name(clone.name + ".partial")
        shutil.rmtree(partial, ignore_errors=True)
        shutil.rmtree(clone, ignore_errors=True)
        clone.parent.mkdir(parents=True, exist_ok=True)
        git("clone", "--quiet", "--depth", "1", REPO, partial, timeout_s=timeout_s)
        os.replace(partial, clone)
    stamp.touch()


def _older(path, limit_s, now):
    """True when the file does not exist, or its time is more than limit_s before now."""
    try:
        return now - path.stat().st_mtime > limit_s
    except FileNotFoundError:
        return True


def fetch_due(clone, now):
    """True when <clone>.fetched is absent or older than REFRESH_S, and <clone>.tried is absent or older than RETRY_S.

    <clone>.tried records the start of each background fetch, so offline a session tries once each RETRY_S.
    """
    return (_older(clone.with_name(clone.name + ".fetched"), REFRESH_S, now)
            and _older(clone.with_name(clone.name + ".tried"), RETRY_S, now))


def skill_files(root):
    return {p.relative_to(root): p for p in root.rglob("*")
            if p.is_file() and "__pycache__" not in p.parts
            and not any(part.startswith(".") for part in p.relative_to(root).parts)}


def skill_md_key(text):
    """Return text with one pair of quotes removed from the value of each key: value line of its front matter.

    The front matter is the lines from a first line --- to the next line ---. Other lines stay as they are.
    """
    lines = text.split("\n")
    ends = [i for i, line in enumerate(lines) if line.rstrip("\r") == "---"][:2]
    if len(ends) < 2 or ends[0] != 0:
        return text
    for i in range(1, ends[1]):
        match = QUOTED_VALUE.fullmatch(lines[i])
        if match:
            lines[i] = match["key"] + match["value"] + match["cr"]
    return "\n".join(lines)


def _skill_md_text(path):
    return skill_md_key(path.read_bytes().decode("utf-8", errors="replace"))


def same_skill(a, b):
    """True when two skill folders hold the same files, byte for byte, except the root SKILL.md.

    The root SKILL.md files compare as skill_md_key() of their text, so a pair of quotes around a front-matter value does not count.
    """
    files_a, files_b = skill_files(a), skill_files(b)
    return files_a.keys() == files_b.keys() and all(
        _skill_md_text(files_a[k]) == _skill_md_text(files_b[k]) if k == Path("SKILL.md")
        else files_a[k].read_bytes() == files_b[k].read_bytes() for k in files_a)


def synced_copies(config, name, plugins):
    """Return each claude.ai copy of the skill name: a folder with a SKILL.md.

    A copy is in <config>/skills/synced/<bucket>/<name>, or at <installPath>/skills/<name> of the entry
    <name>@synced in plugins. That installPath is the current generation of the plugin folder.
    """
    folders = list((config / "skills" / "synced").glob(f"*/{name}"))
    for entry in plugins or []:
        install = entry.get("installPath") if isinstance(entry, dict) and entry.get("id") == f"{name}@synced" else None
        # A path that is not absolute would resolve against the working folder of the hook.
        if isinstance(install, str) and os.path.isabs(install):
            folders.append(Path(install) / "skills" / name)
    return [d for d in folders if (d / "SKILL.md").is_file()]


def sync_skills(config, clone, project, write, plugins):
    """Return (changes, warnings). plugins is the list that `claude plugin list --json` prints, or None when it failed.

    With None, it links no skill: a skill that claude.ai syncs as a plugin would then load twice.
    """
    changes, warnings, unlisted = [], [], []
    user_dir, source_dir = config / "skills", clone / "skills"
    names = sorted(d.name for d in source_dir.iterdir() if (d / "SKILL.md").is_file())
    for name in names:
        source, local = source_dir / name, user_dir / name
        ours = local.is_symlink() and local.resolve() == source.resolve()
        synced = synced_copies(config, name, plugins)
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
        if plugins is None:
            unlisted.append(name)
            continue
        if write:
            user_dir.mkdir(parents=True, exist_ok=True)
            local.symlink_to(source)
        changes.append(f"installed {name}")
    if unlisted:
        warnings.append(f"could not list the plugins, so these skills were not installed: {', '.join(unlisted)}")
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


def list_plugins():
    """Return the entries of `claude plugin list --json`, or None when the command fails or prints no JSON list."""
    try:
        result = subprocess.run([CLAUDE, "plugin", "list", "--json"], capture_output=True, text=True,
                                timeout=LIST_TIMEOUT_S, check=True)
        plugins = json.loads(result.stdout)
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    return plugins if isinstance(plugins, list) else None


def installed_ids(plugins):
    """Return the IDs of the binc and circle-back plugins in plugins, or None when plugins is None."""
    if plugins is None:
        return None
    prefixes = (BINC + "@", CIRCLE_BACK + "@")
    return {entry["id"] for entry in plugins
            if isinstance(entry, dict) and isinstance(entry.get("id"), str) and entry["id"].startswith(prefixes)}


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
        return [], [], None if present else BINC_QUESTION.format(python=sys.executable, hook=Path(__file__).resolve())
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


def sync_binc(config, clone, data, write, plugins=NOT_LISTED):
    """Return (changes, warnings, question) for binc and circle-back. The question asks to install binc.

    Without plugins, it runs `claude plugin list --json` itself, unless the answer is no.
    """
    choice = load_choices(data).get(BINC)
    if plugins is NOT_LISTED:
        plugins = None if choice == "no" else list_plugins()
    ids = None if choice == "no" else installed_ids(plugins)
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


def _refresh_and_sync(check, project, timeout_s=GIT_TIMEOUT_S):
    """Return (changes, warnings, changed rules, skills changed, question, fetch error).

    The fetch error is the OSError of a failed fetch, and None when the fetch works or check is true.
    """
    config, data, clone = paths()
    plugin_root = Path(os.environ.get("CLAUDE_PLUGIN_ROOT") or Path(__file__).resolve().parent.parent)
    changes, warnings, changed_rules, skills_changed, question, fetch_error = [], [], [], False, None, None
    if not check:
        try:
            refresh(clone, timeout_s)
        except OSError as error:
            fetch_error = error
            fallback = "; using the copy on this machine" if (clone / "skills").is_dir() else ""
            warnings.append(f"could not update the skills repository ({error}){fallback}")
    if (clone / "skills").is_dir():
        plugins = list_plugins()
        more, warn = sync_skills(config, clone, project, not check, plugins)
        changes += more
        warnings += warn
        skills_changed = bool(more)
        more, warn, question = sync_binc(config, clone, data, not check, plugins)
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
    return changes, warnings, changed_rules, skills_changed, question, fetch_error


def run(check, project):
    """Return (changes, warnings, changed rules, skills changed, question).

    An update holds the update lock, because git removes a file of the clone for a moment, and a sync then
    removes the link of that skill. Without the lock, it changes nothing. --check writes nothing, so it
    takes no lock.
    """
    with contextlib.ExitStack() as stack:
        reason = None if check else _take_lock(stack, paths()[2])
        if reason:
            return [], [f"{reason}, so this session did not update the skills"], [], False, None
        return _refresh_and_sync(check, project, START_TIMEOUT_S)[:5]


def choose_binc(answer):
    """Save the answer to the binc question, and link or unlink binc at once while it holds the update lock."""
    config, data, clone = paths()
    save_choice(data, BINC, answer)
    with contextlib.ExitStack() as stack:
        reason = _take_lock(stack, clone)
        if reason:
            changes, warnings = [], [f"{reason}, so the link changes at the next session start"]
        else:
            changes, warnings, _ = sync_binc(config, clone, data, write=True)
    print("\n".join([f"saved: {BINC} {answer}"] + changes + [f"warning: {w}" for w in warnings]))


def _short_commit(clone):
    """Return the short hash of the HEAD of the clone. Raise OSError when git fails or prints nothing."""
    commit = git("-C", clone, "rev-parse", "--short", "HEAD").strip()
    if not commit:
        raise OSError("git rev-parse printed no commit")
    return commit


def fetch_now(project):
    """Fetch the clone whatever its age, and sync. Print `fetched: <clone> at <hash>`, the changes, and the warnings.

    It reads the hash while it holds the update lock. It raises SystemExit(1) when it gets no lock, when the fetch
    fails, when the sync raises an OSError, or when it cannot read the hash.
    """
    clone = paths()[2]
    with contextlib.ExitStack() as stack:
        reason = _take_lock(stack, clone)
        if reason:
            print(f"warning: {reason}, so the skills did not update")
            raise SystemExit(1)
        try:
            changes, warnings, *_, fetch_error = _refresh_and_sync(False, project)
            failed = fetch_error is not None
        except OSError as error:
            changes, warnings, failed = [], [f"setup failed: {error}"], True
        fetched = []
        if not failed:
            try:
                fetched = [f"fetched: {clone} at {_short_commit(clone)}"]
            except OSError as error:
                warnings.append(f"could not read the commit of the clone ({error})")
                failed = True
    print("\n".join(fetched + changes + [f"warning: {w}" for w in warnings]))
    if failed:
        raise SystemExit(1)


def _start_background_refresh():
    """When fetch_due() is true, touch <clone>.tried and start --refresh-stale in a detached process.

    The prompt does not wait for the network: the process gets no stdin and no output of this hook.
    """
    clone = paths()[2]
    if not fetch_due(clone, time.time()):
        return
    clone.with_name(clone.name + ".tried").touch()
    subprocess.Popen([sys.executable, "-I", str(Path(__file__).resolve()), "--refresh-stale"],
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     start_new_session=True)


def _refresh_stale():
    """Fetch and reset the clone when <clone>.fetched is still older than REFRESH_S.

    It takes the update lock with no wait: another holder is updating the clone, so this process skips.
    """
    clone = paths()[2]
    with locked(clone, 0) as got:
        if got and _older(clone.with_name(clone.name + ".fetched"), REFRESH_S, time.time()):
            refresh(clone)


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
    parser.add_argument("--fetch", action="store_true",
                        help="Fetch the clone now, whatever its age, sync, and print the commit of the clone.")
    parser.add_argument("--if-stale", action="store_true",
                        help="Start a fetch in the background when the clone is older than 24 hours.")
    parser.add_argument("--refresh-stale", action="store_true",
                        help="Fetch a clone that is older than 24 hours, unless another process holds the lock.")
    parser.add_argument("--selftest", action="store_true", help="Run the self-test and exit.")
    args = parser.parse_args(argv)
    if args.selftest:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import setup_session_test
        setup_session_test.selftest()
        selftest()
        return
    if args.binc:
        choose_binc(args.binc)
        return
    if args.fetch:
        # A Bash command can have a stdin that never closes (assumed), so --fetch reads no stdin.
        fetch_now(Path(os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()))
        return
    if args.if_stale or args.refresh_stale:
        # Claude Code adds the stdout of a prompt hook to the context, and an exit code of 2 blocks the
        # prompt. So both options read no stdin, print nothing, and exit 0.
        with contextlib.suppress(OSError):
            if args.if_stale:
                _start_background_refresh()
            else:
                _refresh_stale()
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
