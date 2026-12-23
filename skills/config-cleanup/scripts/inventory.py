#!/usr/bin/env python3
"""Inventory a Claude Code user directory for the config-cleanup skill.

Reports, and never deletes:

  files     stale IDE locks, old shell snapshots, the skills trash folder,
            and failed-telemetry files older than 7 days
  config    ~/.claude.json project entries whose folder no longer exists
  perms     one-off allow rules (exact commands with literal paths), and in
            each list a duplicate rule or a rule that another rule covers
  hooks     files under hooks/ that no settings file names
  caches    entries of cache/ and debug/ of 1 MB or more, unchanged for 30 days
  model     the default model, flagged when it selects a 1M context
  memory    broken [[links]], index lines that point to missing files, and
            memory files missing from MEMORY.md
  claudemd  model names and prices in CLAUDE.md, for a currency check, and
            a CLAUDE.md longer than 200 lines
  rules     rule files with no paths: front matter (they load every session)

The only changes it can make are --prune-projects, which removes the config
entries for missing folders from ~/.claude.json, and --record FILE, which appends one
line to cleanup-log.md for each item of the JSON report FILE that is gone.

Usage: inventory.py [--json] [--prune-projects] [--claude-dir DIR] [--config FILE]
       inventory.py --record FILE [--claude-dir DIR] [--config FILE]
       inventory.py --selftest
"""

import argparse
import json
import os
import re
import shlex
import sys
import time
from pathlib import Path

TELEMETRY_MAX_AGE_S = 7 * 24 * 3600
CACHE_DIRS = ("cache", "debug")
CACHE_MAX_AGE_S = 30 * 24 * 3600
CACHE_MIN_BYTES = 1_000_000
SETTINGS_FILES = ("settings.json", "settings.local.json")
CLAUDE_MD_MAX_LINES = 200
MODEL_MENTION = re.compile(r"\b(?:Opus|Sonnet|Haiku|Fable|Mythos)\s+\d+(?:\.\d+)?\b|\bclaude-[a-z]+-[\d-]+\b")
PRICE_MENTION = re.compile(r"\$\d+(?:\.\d+)?\s*/\s*M\b|\$\d+(?:\.\d+)?/MTok|per million", re.IGNORECASE)
LINK = re.compile(r"\[\[([^\]]+)\]\]")
INDEX_ENTRY = re.compile(r"\]\(([^)]+\.md)\)")


class Inventory:
    def __init__(self):
        parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
        parser.add_argument("--json", action="store_true", help="print the report as JSON")
        parser.add_argument("--prune-projects", action="store_true",
                            help="remove ~/.claude.json entries for folders that no longer exist")
        parser.add_argument("--claude-dir", type=Path, default=Path.home() / ".claude")
        parser.add_argument("--config", type=Path, default=Path.home() / ".claude.json")
        parser.add_argument("--selftest", action="store_true", help="run the cases of inventory_test.py and exit")
        parser.add_argument("--record", type=Path, metavar="FILE",
                            help="append a line to cleanup-log.md for each item of the JSON report FILE that is gone")
        self.args = parser.parse_args()
        self.root = self.args.claude_dir
        self.report = {"delete": [], "config": [], "perms": [], "hooks": [], "caches": [], "model": [],
                       "memory": [], "claudemd": [], "claudemd_lines": 0, "rules": [], "sizes": {}}

    def run(self):
        if self.args.selftest:
            sys.path.insert(0, str(Path(__file__).resolve().parent))
            import inventory_test
            inventory_test.selftest()
            return
        if self.args.record:
            self.record(self.args.record)
            return
        self.check_files()
        self.check_config()
        self.check_settings()
        self.check_hooks()
        self.check_caches()
        self.check_memory()
        self.check_claude_md()
        self.check_rules()
        self.check_sizes()
        if self.args.json:
            print(json.dumps(self.report, indent=2))
        else:
            self.print_report()

    def check_files(self):
        """Collect files that Claude Code leaves behind and does not prune."""
        for lock in sorted((self.root / "ide").glob("*.lock")):
            if lock.stem.isdigit() and not self.pid_running(int(lock.stem)):
                self.report["delete"].append({"path": str(lock), "why": "IDE lock for a process that is not running"})
        snapshots = sorted((self.root / "shell-snapshots").glob("*.sh"), key=lambda p: p.stat().st_mtime)
        for snapshot in snapshots[:-1]:
            self.report["delete"].append({"path": str(snapshot), "why": "shell snapshot older than the newest one"})
        trash = self.root / "skills" / ".trash"
        if trash.is_dir():
            self.report["delete"].append({"path": str(trash), "why": "deleted-skills trash folder"})
        now = time.time()
        for event in (self.root / "telemetry").glob("1p_failed_events.*"):
            if now - event.stat().st_mtime > TELEMETRY_MAX_AGE_S:
                self.report["delete"].append({"path": str(event), "why": "failed-telemetry file older than 7 days"})

    def pid_running(self, pid):
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
        return True

    def check_config(self):
        """Find project entries in ~/.claude.json whose folder is gone, and prune them on request."""
        if not self.args.config.is_file():
            return
        config = json.loads(self.args.config.read_text())
        missing = [path for path in config.get("projects", {}) if not os.path.isdir(path)]
        self.report["config"] = missing
        if missing and self.args.prune_projects:
            for path in missing:
                del config["projects"][path]
            mode = self.args.config.stat().st_mode & 0o777
            temporary = self.args.config.with_suffix(".json.tmp")
            temporary.write_text(json.dumps(config, indent=2))
            os.chmod(temporary, mode)
            os.replace(temporary, self.args.config)
            self.report["config_pruned"] = True

    def check_settings(self):
        """Flag one-off, duplicate, and covered permission rules, and a default model with a 1M context."""
        for name in SETTINGS_FILES:
            path = self.root / name
            if not path.is_file():
                continue
            settings = json.loads(path.read_text())
            for kind in ("allow", "ask", "deny"):
                for rule, why in self.rule_findings(kind, settings.get("permissions", {}).get(kind, [])):
                    self.report["perms"].append({"file": name, "list": kind, "rule": rule, "why": why})
            model = settings.get("model")
            if model:
                self.report["model"].append({"file": name, "model": model,
                                             "one_m_context": "[1m]" in model})

    def rule_findings(self, kind, rules):
        """Give (rule, why) for each duplicate or covered rule of one list, and each one-off rule of an allow list."""
        seen = set()
        for rule in rules:
            if rule in seen:
                yield rule, "duplicate"
            else:
                cover = next((other for other in rules if self.covers(other, rule)), None)
                if cover:
                    yield rule, f"covered by {cover}"
            seen.add(rule)
            if kind == "allow":
                why = self.one_off_reason(rule)
                if why:
                    yield rule, why

    def one_off_reason(self, rule):
        """Return why a Bash rule looks like a one-off, or None."""
        match = re.fullmatch(r"Bash\((.*)\)", rule, re.DOTALL)
        if not match or "*" in match.group(1):
            return None
        command = match.group(1)
        if re.search(r"(?:^|\s)['\"]?(?:/|~/)", command):
            return "exact command with a literal path"
        try:
            words = shlex.split(command)
        except ValueError:
            words = command.split()
        if len(words) >= 3 or any(c in command for c in "|\"'"):
            return "exact command with literal arguments"
        return None

    def covers(self, pattern, rule):
        """Tell whether the text of the rule `pattern` covers the other rule `rule`.

        This compares text and is not the permission engine, so a covered rule is a candidate.
        """
        found = re.fullmatch(r"([^(]+)\((.*)\)", rule, re.DOTALL)
        if pattern == rule:
            return False
        if not found:
            return "(" not in pattern and "*" in pattern and "*" not in rule and self.wildcard_match(pattern, rule)
        tool, content = found.groups()
        if pattern in (tool, f"{tool}(*)"):
            return True
        bash = re.fullmatch(r"Bash\((.*)\)", pattern, re.DOTALL)
        if tool != "Bash" or not bash or "*" in content:
            return False
        wildcard = bash.group(1)
        if wildcard.endswith(":*"):
            wildcard = wildcard[:-2] + " *"
        return self.wildcard_match(wildcard, content)

    def wildcard_match(self, wildcard, text):
        """Tell whether `wildcard` matches all of `text`, where each `*` matches any text."""
        return re.fullmatch(".*".join(map(re.escape, wildcard.split("*"))), text, re.DOTALL) is not None

    def check_hooks(self):
        """List the files under hooks/ whose name is in no settings file of the Claude folder."""
        texts = [(self.root / name).read_text() for name in SETTINGS_FILES if (self.root / name).is_file()]
        for script in sorted((self.root / "hooks").rglob("*")):
            if script.is_file() and not any(script.name in text for text in texts):
                self.report["hooks"].append(str(script))

    def check_caches(self):
        """List the large entries of the cache folders whose newest file is older than 30 days."""
        now = time.time()
        for name in CACHE_DIRS:
            for entry in sorted((self.root / name).glob("*")):
                files = [entry] if entry.is_file() else [f for f in entry.rglob("*") if f.is_file() and not f.is_symlink()]
                stats = []
                for f in files:
                    try:
                        stats.append(f.stat())
                    except FileNotFoundError:
                        continue  # A live session can delete a file of debug/ after rglob lists it.
                if (sum(s.st_size for s in stats) >= CACHE_MIN_BYTES
                        and now - max(s.st_mtime for s in stats) > CACHE_MAX_AGE_S):
                    self.report["caches"].append(str(entry))

    def check_memory(self):
        """Check each project's memory folder for broken links and index drift."""
        for memory in sorted((self.root / "projects").glob("*/memory")):
            files = {p.name: p.read_text(errors="replace") for p in memory.glob("*.md") if p.name != "MEMORY.md"}
            project = memory.parent.name
            if not files and not (memory / "MEMORY.md").exists():
                continue
            names = {self.slug(Path(name).stem) for name in files}
            for text in files.values():
                found = re.search(r"^name:\s*(.+)$", text, re.MULTILINE)
                if found:
                    names.add(self.slug(found.group(1).strip().strip("'\"")))
            for name, text in files.items():
                for link in LINK.findall(text):
                    if self.slug(link) not in names:
                        self.report["memory"].append({"project": project, "file": name,
                                                      "issue": f"[[{link}]] matches no memory "
                                                               "(fine if it marks a memory not yet written)"})
            index = memory / "MEMORY.md"
            listed = set(INDEX_ENTRY.findall(index.read_text())) if index.exists() else set()
            for entry in sorted(listed - set(files)):
                self.report["memory"].append({"project": project, "file": "MEMORY.md",
                                              "issue": f"index points to missing {entry}"})
            for name in sorted(set(files) - listed):
                self.report["memory"].append({"project": project, "file": name,
                                              "issue": "not listed in MEMORY.md"})

    def slug(self, name):
        return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")

    def check_claude_md(self):
        """List lines in the user CLAUDE.md that name a model or a price."""
        path = self.root / "CLAUDE.md"
        if not path.is_file():
            return
        lines = path.read_text().splitlines()
        self.report["claudemd_lines"] = len(lines)
        for number, line in enumerate(lines, 1):
            if MODEL_MENTION.search(line) or PRICE_MENTION.search(line):
                self.report["claudemd"].append({"line": number, "text": line.strip()[:160]})

    def check_rules(self):
        """List rule files that load into every session because they have no paths: filter."""
        for rule in sorted((self.root / "rules").rglob("*.md")):
            text = rule.read_text(errors="replace")
            front = re.match(r"---\n(.*?)\n---", text, re.DOTALL)
            if not front or not re.search(r"^paths:", front.group(1), re.MULTILINE):
                self.report["rules"].append({"path": str(rule), "lines": len(text.splitlines())})

    def check_sizes(self):
        for child in sorted(self.root.iterdir()):
            if child.is_dir():
                total = sum(f.stat().st_size for f in child.rglob("*") if f.is_file() and not f.is_symlink())
                self.report["sizes"][child.name] = total

    def record(self, path):
        """Append one line to cleanup-log.md for each item of the report at `path` that is gone.

        It reads all input before it opens the log, so a bad report writes nothing.
        """
        try:
            lines = self.gone_lines(json.loads(path.read_text()))
        except (OSError, ValueError, KeyError, TypeError) as error:
            sys.exit(f"inventory: --record wrote nothing: {type(error).__name__}: {error}")
        log = self.root / "cleanup-log.md"
        with open(log, "a", encoding="utf-8") as out:
            out.writelines(line + "\n" for line in lines)
        print(f"{log}: {len(lines)} lines appended")

    def gone_lines(self, report):
        """Give a dated log line with an undo note for each item of `report` that is no longer there."""
        today = time.strftime("%Y-%m-%d")
        lines = []
        for path in [item["path"] for item in report["delete"]] + report["caches"]:
            if not os.path.lexists(path):
                lines.append(f"- {today} deleted `{path}`. Undo: none, the file is gone.")
        projects = json.loads(self.args.config.read_text()).get("projects", {}) if self.args.config.is_file() else {}
        for path in report["config"]:
            if path not in projects:
                lines.append(f"- {today} removed the config entry `{path}`. Undo: none, Claude Code makes"
                             " a new entry when the folder opens again.")
        for name, kind, rule in dict.fromkeys((item["file"], item["list"], item["rule"]) for item in report["perms"]):
            settings = self.root / name
            held = json.loads(settings.read_text()).get("permissions", {}).get(kind, []) if settings.is_file() else []
            if rule not in held:
                lines.append(f"- {today} removed `{rule}` from `permissions.{kind}` of `{settings}`."
                             f" Undo: add `{rule}` to `permissions.{kind}` of `{settings}` again.")
        return lines

    def print_report(self):
        report = self.report
        print(f"# Claude Code cleanup inventory: {self.root}\n")
        print("## Files to delete (run the command below; this script deletes nothing)")
        for item in report["delete"]:
            print(f"- {item['path']} ({item['why']})")
        self.print_command([item["path"] for item in report["delete"]])
        print("\n## Large cache entries older than 30 days (candidates: leave out this command to keep them)")
        for path in report["caches"]:
            print(f"- {path}")
        self.print_command(report["caches"])
        print(f"\n## Config entries for missing folders ({self.args.config})")
        for path in report["config"] or ["none"]:
            print(f"- {path}")
        if report.get("config_pruned"):
            print("- pruned")
        elif report["config"]:
            print("- prune with: inventory.py --prune-projects")
        print("\n## Permission rules: one-off, duplicate, or covered (a covered rule is a candidate)")
        for item in report["perms"]:
            print(f"- {item['file']} {item['list']}: {item['rule']} ({item['why']})")
        if not report["perms"]:
            print("- none")
        print("\n## Hook scripts that no setting names (another script can import one)")
        for path in report["hooks"] or ["none"]:
            print(f"- {path}")
        print("\n## Default model")
        for item in report["model"] or [{"file": "", "model": "not set", "one_m_context": False}]:
            flag = "  <- 1M context: compare with CLAUDE.md cost rules" if item["one_m_context"] else ""
            print(f"- {item['file']}: {item['model']}{flag}")
        print("\n## Memory")
        for item in report["memory"] or [{"project": "", "file": "", "issue": "no issues"}]:
            print(f"- {item['project']}/{item['file']}: {item['issue']}")
        print("\n## CLAUDE.md lines that name a model or a price (check they are current)")
        for item in report["claudemd"] or [{"line": "-", "text": "none"}]:
            print(f"- {item['line']}: {item['text']}")
        size = report["claudemd_lines"]
        print(f"- CLAUDE.md length: {size} lines" + ("  <- over 200: move detail into skills or rules" if size > CLAUDE_MD_MAX_LINES else ""))
        print("\n## Rule files without a paths: filter (load into every session)")
        for item in report["rules"]:
            print(f"- {item['path']} ({item['lines']} lines)")
        if not report["rules"]:
            print("- none")
        print("\n## Sizes")
        for name, size in sorted(report["sizes"].items(), key=lambda kv: -kv[1]):
            if size >= 50_000:
                    print(f"- {name}: {size / 1e6:.1f} MB")

    def print_command(self, paths):
        """Print one `!` command that removes `paths`, or "none" when the list is empty."""
        if paths:
            print("\n```\n! rm -rf " + " ".join(shlex.quote(path) for path in paths) + "\n```")
        else:
            print("- none")


if __name__ == "__main__":
    Inventory().run()
