#!/usr/bin/env python3
"""binc HR: hire, bind, watch, review, and fire the named workers of a project.

Each worker has a personnel file in the project's state folder. The hooks
hr_ledger.py and scope_guard.py write one ledger line for each subagent
event. This script reads that ledger and the personnel files.

Usage: binc hr <command> [arguments...] | binc hr --selftest
"""

from __future__ import annotations

import argparse
import contextlib
import fcntl
import io
import json
import os
import random
import re
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

PLUGIN_DIR = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(PLUGIN_DIR / "scripts"))
from binc_state import state_dir  # noqa: E402

NAMES = (
    "Ada", "Alba", "Arlo", "Bea", "Bo", "Bram", "Cato", "Cleo", "Cyd", "Dax",
    "Dora", "Edda", "Elio", "Emil", "Faye", "Fern", "Finn", "Gil", "Greta", "Gus",
    "Hana", "Hedy", "Hugo", "Ines", "Ivo", "Jory", "Jules", "Juniper", "Juno", "Kai",
    "Kit", "Lars", "Lena", "Milo", "Mira", "Nell", "Nico", "Odile", "Oswin", "Otto",
    "Pax", "Pia", "Quinn", "Rafe", "Rhea", "Sol", "Sven", "Tess", "Tova", "Ugo",
    "Uma", "Vera", "Viggo", "Wes", "Wren", "Yara", "Yuki", "Zeke", "Zola", "Ione",
)
STANDING_NOTES_LINES = 40
LESSONS_LIMIT = 40
LESSON_PERIODS = 3
PROJECT_FACTS = "project-facts"
REPEAT_FAIL_COUNT = 3
STALLED_CALLS = 40
FILE_TOOLS = {"Edit": "file_path", "Write": "file_path", "NotebookEdit": "notebook_path"}
TEST_FILE = re.compile(r"(^|/)(test_[^/]*|[^/]*_test\.[^/]*|[^/]*\.(test|spec)\.[^/]*)$|(^|/)tests?/")
TEST_MARKERS = re.compile(r"\bdef test|\bassert|\bTEST(_F)?\(|\b(EXPECT|ASSERT)_|\bit\(|\btest\(|\bexpect\(")
TOKEN_KEYS = {"input": "input_tokens", "cache_write": "cache_creation_input_tokens",
              "cache_read": "cache_read_input_tokens", "output": "output_tokens"}


def now_timestamp() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@contextmanager
def locked(state: Path) -> Iterator[None]:
    """Hold the state folder's lock. Hooks of parallel agents write the same files."""
    state.mkdir(parents=True, exist_ok=True)
    with open(state / ".lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def append_ledger(state: Path, session_id: str, record: dict) -> None:
    """Append one line to the session's ledger, and point ledger/current at the session."""
    ledger = state / "ledger"
    ledger.mkdir(parents=True, exist_ok=True)
    with locked(state):
        with open(ledger / f"{session_id}.jsonl", "a") as out:
            out.write(json.dumps({"event_timestamp": now_timestamp(), **record}) + "\n")
        current = ledger / "current"
        if not current.is_file() or current.read_text().strip() != session_id:
            current.write_text(session_id + "\n")


def load_bindings(state: Path) -> list[dict]:
    path = state / "bindings.json"
    return json.loads(path.read_text()) if path.is_file() else []


def save_bindings(state: Path, bindings: list[dict]) -> None:
    (state / "bindings.json").write_text(json.dumps(bindings, indent=2) + "\n")


def claim_binding(state: Path, agent_id: str, agent_type: str) -> dict | None:
    """Give the oldest unclaimed binding of agent_type to agent_id, and return it."""
    with locked(state):
        bindings = load_bindings(state)
        for binding in bindings:
            if binding["agent_type"] == agent_type and binding["agent_id"] is None:
                binding["agent_id"] = agent_id
                save_bindings(state, bindings)
                return binding
    return None


def binding_for_agent(state: Path, agent_id: str | None) -> dict | None:
    if not agent_id:
        return None
    return next((b for b in load_bindings(state) if b["agent_id"] == agent_id), None)


def glob_regex(pattern: str) -> re.Pattern:
    """Compile a path glob: `**` crosses folders, `*` and `?` stay inside one folder."""
    out = ""
    i = 0
    while i < len(pattern):
        if pattern.startswith("**/", i):
            out += "(?:.*/)?"
            i += 3
        elif pattern.startswith("**", i):
            out += ".*"
            i += 2
        else:
            out += {"*": "[^/]*", "?": "[^/]"}.get(pattern[i], re.escape(pattern[i]))
            i += 1
    return re.compile(out + r"\Z")


def outside_scope(paths: list[str], globs: list[str], root: Path) -> list[str]:
    """Return the absolute paths that no glob matches.

    A relative glob matches a path relative to root, the worktree of the bound
    agent. An absolute glob matches the absolute path.
    """
    regexes = [glob_regex(g) for g in globs]
    outside = []
    for path in paths:
        absolute = Path(path)
        try:
            relative = absolute.relative_to(root).as_posix()
        except ValueError:
            relative = None
        names = [absolute.as_posix()] + ([relative] if relative is not None else [])
        if not any(r.match(name) for r in regexes for name in names):
            outside.append(path)
    return outside


def is_test_file(path: str) -> bool:
    return bool(TEST_FILE.search(Path(path).as_posix()))


def test_markers(text: str) -> int:
    """Count the tests and assertions in a piece of test code."""
    return len(TEST_MARKERS.findall(text))


def sum_transcript_usage(path: Path) -> dict | None:
    """Sum the token use of one agent transcript.

    Claude Code writes one transcript line for each content block of a message,
    and each line repeats the message's usage. So each message ID counts once.
    """
    if not path.is_file():
        return None
    usage_by_message: dict[str, dict] = {}
    model = None
    for line in path.read_text().splitlines():
        record = json.loads(line)
        message = record.get("message")
        if not isinstance(message, dict) or not message.get("usage"):
            continue
        usage_by_message[message.get("id") or str(len(usage_by_message))] = message["usage"]
        model = message.get("model", model)
    totals = {key: sum(u.get(name, 0) for u in usage_by_message.values())
              for key, name in TOKEN_KEYS.items()}
    return {**totals, "model": model}


@dataclass
class Personnel:
    """One personnel file: a header, standing notes, and a performance log."""

    role: str
    name: str
    department: str
    hired: str
    status: str = "active"
    tokens: dict = field(default_factory=lambda: dict.fromkeys(TOKEN_KEYS, 0))
    notes: list[str] = field(default_factory=list)
    log: list[dict] = field(default_factory=list)

    def render(self) -> str:
        tokens = ", ".join(f"{key} {self.tokens.get(key, 0)}" for key in TOKEN_KEYS)
        lines = [
            f"# {self.role.upper()} {self.name}", "",
            f"- **Role:** {self.role}",
            f"- **Name:** {self.name}",
            f"- **Department:** {self.department}",
            f"- **Hired:** {self.hired}",
            f"- **Status:** {self.status}",
            f"- **Tokens:** {tokens}",
            f"- **Policy:** {PLUGIN_DIR / 'policy.md'}", "",
            "## Standing notes", "",
            *(self.notes or ["None yet."]), "",
            "## Performance log", "",
            "One JSON object for each task. HR writes it from the task's report.", "",
            "```jsonl",
            *(json.dumps(entry) for entry in self.log),
            "```", "",
        ]
        return "\n".join(lines)

    @classmethod
    def parse(cls, text: str) -> "Personnel":
        header = dict(re.findall(r"^- \*\*(\w+):\*\* (.*)$", text, re.M))
        tokens = {key: int(value) for key, value in re.findall(r"(\w+) (\d+)", header["Tokens"])}
        notes = text.split("## Standing notes\n", 1)[1].split("## Performance log", 1)[0]
        notes_lines = [line for line in notes.strip().splitlines() if line != "None yet."]
        log = text.split("```jsonl\n", 1)[1].split("```", 1)[0]
        return cls(role=header["Role"], name=header["Name"], department=header["Department"],
                   hired=header["Hired"], status=header["Status"], tokens=tokens, notes=notes_lines,
                   log=[json.loads(line) for line in log.splitlines() if line.strip()])


@dataclass
class HrParams:
    """Inputs of Hr.

    Attributes:
        state: The project's state folder. Default: the folder of the current project.
        session: The session whose ledger to read. Default: the one in ledger/current.
    """

    state: Path = field(default_factory=lambda: state_dir("."))
    session: str | None = None


class Hr:
    def __init__(self, params: HrParams | None = None) -> None:
        self.params = params if params is not None else HrParams()
        self.state = self.params.state
        self.roles = json.loads((PLUGIN_DIR / "roles.json").read_text())

    def fail(self, message: str) -> None:
        print(f"binc hr: {message}", file=sys.stderr)
        sys.exit(1)

    def ledger_path(self) -> Path:
        session = self.params.session
        if session is None:
            current = self.state / "ledger" / "current"
            if not current.is_file():
                self.fail(f"no ledger yet in {self.state / 'ledger'}")
            session = current.read_text().strip()
        return self.state / "ledger" / f"{session}.jsonl"

    def worker_files(self, role: str | None = None, alumni: bool = False) -> list[Path]:
        folders = [self.state / "personnel"] + ([self.state / "alumni"] if alumni else [])
        prefix = f"{role.upper()}-" if role else ""
        return sorted(p for folder in folders if folder.is_dir() for p in folder.rglob(f"{prefix}*.md")
                      if not p.name.startswith("_"))

    def read_worker(self, worker: str) -> tuple[Path, Personnel]:
        path = Path(worker)
        if not path.is_file():
            self.fail(f"no personnel file {worker}")
        return path, Personnel.parse(path.read_text())

    def lessons_path(self, role: str) -> Path:
        return self.state / "personnel" / self.roles[role]["department"] / f"_lessons-{role.upper()}.md"

    def current_period(self) -> dict | None:
        path = self.state / "period.json"
        return json.loads(path.read_text()) if path.is_file() else None

    def hire(self, role: str) -> Path:
        """Write a new worker's personnel file, and return its path."""
        if role not in self.roles:
            self.fail(f"unknown role {role!r}. Roles: {', '.join(self.roles)}")
        with locked(self.state):
            taken = {p.stem.split("-")[-1] for p in self.worker_files(alumni=True)}
            free = [name for name in NAMES if name not in taken]
            if not free:
                self.fail("every name in the list is taken")
            name = random.choice(free)
            lessons = self.lessons_path(role)
            notes = [line for line in lessons.read_text().splitlines() if line.startswith("- ")] \
                if lessons.is_file() else []
            worker = Personnel(role=role, name=name, department=self.roles[role]["department"],
                               hired=now_timestamp()[:10], notes=notes[:STANDING_NOTES_LINES])
            path = self.state / "personnel" / worker.department / f"{role.upper()}-{name}.md"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(worker.render())
        return path

    def chief_engineer(self) -> Path:
        """Return the Chief Engineer's file, and name the Chief Engineer on first use in the project."""
        with locked(self.state):
            office = self.state / "personnel" / "office"
            existing = sorted(office.glob("CHIEF-ENGINEER-*.md")) if office.is_dir() else []
            if existing:
                return existing[0]
            taken = {p.stem.split("-")[-1] for p in self.worker_files(alumni=True)}
            free = [name for name in NAMES if name not in taken]
            if not free:
                self.fail("every name in the list is taken")
            name = random.choice(free)
            person = Personnel(role="chief-engineer", name=name, department="office", hired=now_timestamp()[:10])
            path = office / f"CHIEF-ENGINEER-{name}.md"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(person.render())
        return path

    def bind(self, worker: str, agent_type: str, paths: list[str], allow_test_changes: bool = False) -> None:
        """Record that the next SubagentStart of agent_type belongs to worker."""
        self.read_worker(worker)
        with locked(self.state):
            bindings = load_bindings(self.state)
            if any(b["agent_type"] == agent_type and b["agent_id"] is None for b in bindings):
                self.fail(f"an earlier {agent_type} binding is not claimed yet. Wait for `binc hr bound`")
            bindings = [b for b in bindings if b["worker"] != worker]
            bindings.append({"worker": worker, "agent_type": agent_type, "paths": paths,
                             "allow_test_changes": allow_test_changes,
                             "agent_id": None, "bound_timestamp": now_timestamp()})
            save_bindings(self.state, bindings)

    def bound(self, worker: str, timeout_s: float) -> str:
        """Wait until the ledger shows the agent that claimed worker's binding. Return its ID."""
        deadline = time.monotonic() + timeout_s
        while True:
            binding = next((b for b in load_bindings(self.state) if b["worker"] == worker), None)
            if binding is None:
                self.fail(f"{worker} has no binding")
            if binding["agent_id"] and any(
                    r.get("event") == "SubagentStart" and r.get("agent_id") == binding["agent_id"]
                    for r in self.read_ledger()):
                return binding["agent_id"]
            if time.monotonic() > deadline:
                self.fail(f"no agent claimed {worker} within {timeout_s:g} s")
            time.sleep(0.5)

    def read_ledger(self) -> list[dict]:
        path = self.ledger_path()
        if not path.is_file():
            return []
        return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]

    def period(self, action: str, name: str | None) -> None:
        """Start or end a performance period, in period.json and in the ledger."""
        record = self.current_period()
        if action == "start":
            if record and record["end_timestamp"] is None:
                # A missed period end must not block the next plan, so it ends here.
                print(f"binc hr: ended the open period {record['name']!r}", file=sys.stderr)
                self.period("end", None)
                record = self.current_period()
            ended = record.get("ended", []) if record else []
            record = {"name": name, "start_timestamp": now_timestamp(), "end_timestamp": None, "ended": ended}
        else:
            if not record or record["end_timestamp"] is not None:
                self.fail("no period is open")
            record["end_timestamp"] = now_timestamp()
            record["ended"] = record.get("ended", []) + [record["name"]]
        self.state.mkdir(parents=True, exist_ok=True)
        (self.state / "period.json").write_text(json.dumps(record, indent=2) + "\n")
        current = self.state / "ledger" / "current"
        if self.params.session or current.is_file():
            session = self.params.session or current.read_text().strip()
            append_ledger(self.state, session, {"event": f"Period{action.title()}", "period": record["name"]})

    def report(self, worker: str, text: str) -> None:
        """Append a task's report to worker's performance log, and add its tokens to the total."""
        entry = json.loads(sys.stdin.read() if text == "-" else text)
        missing = {"did", "learned", "blockers"} - set(entry)
        if missing:
            self.fail(f"the report needs {', '.join(sorted(missing))}")
        unknown = set(entry) - {"did", "learned", "blockers", "metrics", "tokens", "facts", "commit"}
        if unknown:
            self.fail(f"unknown report keys: {', '.join(sorted(unknown))}")
        facts = entry.pop("facts", None) or []
        period = self.current_period()
        entry = {"recorded_timestamp": now_timestamp(),
                 "period": period["name"] if period and period["end_timestamp"] is None else None,
                 "metrics": {}, "tokens": None, **entry}
        with locked(self.state):
            path, person = self.read_worker(worker)
            person.log.append(entry)
            for key in TOKEN_KEYS:
                person.tokens[key] = person.tokens.get(key, 0) + (entry["tokens"] or {}).get(key, 0)
            path.write_text(person.render())
        if facts:
            self.add_project_facts(worker, facts)

    def add_project_facts(self, worker: str, facts: list[dict]) -> None:
        """Keep each fact about the project in the project-facts subject, until someone retracts it."""
        sys.path.insert(0, str(PLUGIN_DIR / "skills" / "consult" / "scripts"))
        import consult  # noqa: E402  # consult imports this module, so the import waits until it is needed
        store = consult.Consult(consult.ConsultParams(project=Path.cwd(), state=self.state))
        if PROJECT_FACTS not in store.keys():
            store.add(PROJECT_FACTS, "project", "Project facts",
                      "Facts about this project that workers found, such as its hosts, tools, and limits.")
        folder, _, _ = store.subject(PROJECT_FACTS)
        with locked(folder):
            for fact in facts:
                try:
                    fid, what = store.add_fact(PROJECT_FACTS, {"seen": now_timestamp()[:10], **fact}, worker, "active")
                except ValueError as error:
                    self.fail(f"a project fact was refused: {error}")
                print(f"{what} {PROJECT_FACTS} {fid}")

    def escaped(self, commit: str, reason: str) -> list[Path]:
        """Charge a defect that a later root cause found to each worker whose task made commit."""
        if len(commit) < 7:
            self.fail("give at least 7 characters of the commit")
        charged = []
        with locked(self.state):
            for path in self.worker_files(alumni=True):
                person = Personnel.parse(path.read_text())
                hits = [e for e in person.log if str(e.get("commit") or "").startswith(commit)
                        or commit.startswith(str(e.get("commit") or "-"))]
                for entry in hits:
                    entry.setdefault("metrics", {})["escaped"] = [1, 1]
                    entry["escaped_reason"] = reason
                if hits:
                    path.write_text(person.render())
                    charged.append(path)
        if not charged:
            self.fail(f"no binc task recorded the commit {commit}")
        return charged

    def tokens(self, run_folder: Path) -> dict:
        """Return the token use of each agent label in a finished workflow run."""
        journal = run_folder / "journal.jsonl"
        if not journal.is_file():
            self.fail(f"no journal.jsonl in {run_folder}")
        totals: dict[str, dict] = {}
        for line in journal.read_text().splitlines():
            record = json.loads(line)
            if record.get("type") != "started":
                continue
            usage = sum_transcript_usage(run_folder / f"agent-{record['agentId']}.jsonl")
            if usage is None:
                continue
            label = totals.setdefault(record["label"], {**dict.fromkeys(TOKEN_KEYS, 0), "model": None})
            for key in TOKEN_KEYS:
                label[key] += usage[key]
            label["model"] = usage["model"] or label["model"]
        return totals

    def review(self, role: str, period_name: str | None) -> list[str]:
        """Judge each worker of role on its KPIs, rebuild the role's lessons, and return the report lines."""
        if role not in self.roles:
            self.fail(f"unknown role {role!r}")
        if period_name is None:
            period = self.current_period()
            period_name = period["name"] if period else None
        lines = []
        for path in self.worker_files(role):
            person = Personnel.parse(path.read_text())
            tasks = [e for e in person.log if period_name is None or e.get("period") == period_name]
            for kpi in self.roles[role]["kpis"]:
                lines.append(self.judge(path, tasks, kpi))
            for task in tasks:
                tokens = task.get("tokens") or {}
                spent = ", ".join(f"{key} {tokens.get(key, 0)}" for key in TOKEN_KEYS)
                lines.append(f"  tokens {path} {task['recorded_timestamp']}: {spent}, model {tokens.get('model')}")
        self.rebuild_lessons(role)
        return lines

    def judge(self, path: Path, tasks: list[dict], kpi: dict) -> str:
        """Judge one KPI over the last `window` tasks that carry its metric.

        A metric given as [hits, total] is a share: the hits over the totals. A
        metric given as one number is a count: the mean over the tasks.
        """
        metric, window = kpi["metric"], kpi["window"]
        values = [t["metrics"][metric] for t in tasks if metric in t.get("metrics", {})][-window:]
        if len(values) < window:
            return f"NOT JUDGED {path} {metric}: {len(values)} of {window} tasks"
        if isinstance(values[0], list):
            total = sum(v[1] for v in values)
            value = sum(v[0] for v in values) / total if total else 0.0
        else:
            value = sum(values) / len(values)
        passed = value <= kpi["threshold"] if kpi["op"] == "<=" else value >= kpi["threshold"]
        return f"{'PASS' if passed else 'FAIL'} {path} {metric} {value:.2f} {kpi['op']} {kpi['threshold']}"

    def rebuild_lessons(self, role: str) -> None:
        """Keep the newest-supported lessons of the role.

        A lesson's support is the last report that gave it. A lesson leaves when
        no report gives it for LESSON_PERIODS ended periods. A task in a period
        where its worker failed a KPI supports no lesson.
        """
        ended = (self.current_period() or {}).get("ended", [])
        lessons: dict[str, dict] = {}
        for path in self.worker_files(role, alumni=True):
            person = Personnel.parse(path.read_text())
            failed = {name for name in {t.get("period") for t in person.log} if name and any(
                self.judge(path, [t for t in person.log if t.get("period") == name], kpi).startswith("FAIL")
                for kpi in self.roles[role]["kpis"])}
            for entry in person.log:
                learned = " ".join(str(entry.get("learned") or "").split())
                if not learned or entry.get("period") in failed:
                    continue
                # An entry from the open period, or from no period, is as new as it gets.
                index = ended.index(entry["period"]) if entry.get("period") in ended else len(ended)
                lesson = lessons.setdefault(learned, {"last": ("", 0), "index": -1, "count": 0, "name": ""})
                lesson["count"] += 1
                lesson["index"] = max(lesson["index"], index)
                # A later line of the same log breaks a tie between reports of the same second.
                support = (entry["recorded_timestamp"], person.log.index(entry))
                if support > lesson["last"]:
                    lesson.update(last=support, name=person.name)
        current = [(text, l) for text, l in lessons.items() if len(ended) - 1 - l["index"] < LESSON_PERIODS]
        current.sort(key=lambda item: item[1]["last"], reverse=True)
        bullets = [f"- {text} (last supported {l['last'][0][:10]} by {l['name']}, {l['count']} reports)"
                   for text, l in current[:LESSONS_LIMIT]]
        path = self.lessons_path(role)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"# Lessons for the {role} role\n\nHR rebuilds this file at each review. The most "
                        f"recently supported come first. A lesson leaves after {LESSON_PERIODS} periods "
                        "with no report that gives it.\n\n" + "\n".join(bullets) + "\n")

    def fire(self, worker: str, tree: Path | None = None) -> Path:
        """Move worker's file to alumni/, and drop its binding.

        With tree, it first writes the status and the diff of the worker's bound
        paths in that tree to handoffs/fired/, for the replacement to sort.
        """
        binding = next((b for b in load_bindings(self.state) if b["worker"] == worker), None)
        if tree is not None and binding:
            self.save_partial_work(worker, tree, binding["paths"])
        with locked(self.state):
            path, person = self.read_worker(worker)
            person.status = f"fired {now_timestamp()[:10]}"
            target = self.state / "alumni" / path.name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(person.render())
            path.unlink()
            save_bindings(self.state, [b for b in load_bindings(self.state) if b["worker"] != worker])
        return target

    def save_partial_work(self, worker: str, tree: Path, globs: list[str]) -> Path:
        """Write the status and diff of the bound paths in tree, and return the handoff path."""
        def git(*args: str) -> str:
            return subprocess.run(["git", "-C", str(tree), *args], capture_output=True, text=True).stdout

        root = Path(git("rev-parse", "--show-toplevel").strip() or tree)
        # git pathspecs take the same ** globs as the binding, relative to the tree's root.
        specs = [f":(glob){g}" for g in globs if not g.startswith("/")]
        handoff = self.state / "handoffs" / "fired" / Path(worker).name
        handoff.parent.mkdir(parents=True, exist_ok=True)
        handoff.write_text(f"# Partial work of {Path(worker).stem}\n\nTree: {root}\n\n"
                           "Sort each changed file: adopt it, fix it, or revert it.\n\n"
                           f"## Status\n\n```text\n{git('status', '--short', '--', *specs)}```\n\n"
                           f"## Diff\n\n```diff\n{git('diff', 'HEAD', '--', *specs)}```\n")
        print(handoff)
        return handoff

    def watch(self, follow: bool) -> None:
        """Print a STRIKE or BREACH line for each event in the ledger. With follow, wait for more."""
        watcher = Watcher()
        path = self.ledger_path()
        offset = 0
        while True:
            if path.is_file():
                with open(path) as ledger:
                    ledger.seek(offset)
                    for line in ledger:
                        if not line.endswith("\n"):
                            break
                        offset += len(line.encode())
                        for out in watcher.feed(json.loads(line)):
                            print(out, flush=True)
            if not follow:
                return
            time.sleep(1)


class Watcher:
    """Turn ledger lines into STRIKE and BREACH lines.

    An edit outside the scope is a BREACH at once. A repeat-fail or a stalled
    event is a STRIKE the first time in a period, and a BREACH after that.
    """

    def __init__(self) -> None:
        self.events: dict[str, int] = {}
        self.fail_row: dict[str, tuple[str, int]] = {}
        self.idle_calls: dict[str, int] = {}

    def feed(self, record: dict) -> list[str]:
        event = record.get("event")
        if event in ("PeriodStart", "PeriodEnd"):
            self.events.clear()
            self.fail_row.clear()
            self.idle_calls.clear()
            return []
        worker = record.get("worker")
        if not worker:
            return []
        out = []
        if record.get("outside"):
            out.append(f"BREACH {worker} scope {', '.join(record['outside'])}")
        if record.get("tests"):
            out.append(f"BREACH {worker} tests {', '.join(record['tests'])}")
        if record.get("unsafe"):
            out.append(self.strike(worker, "unsafe", ", ".join(record["unsafe"])))
        if event not in ("PostToolUse", "PostToolUseFailure"):
            return out
        if record.get("paths"):
            self.idle_calls[worker] = 0
            self.fail_row.pop(worker, None)
        else:
            self.idle_calls[worker] = self.idle_calls.get(worker, 0) + 1
            if self.idle_calls[worker] >= STALLED_CALLS:
                self.idle_calls[worker] = 0
                out.append(self.strike(worker, "stalled", f"{STALLED_CALLS} tool calls with no file change"))
        if event == "PostToolUseFailure":
            command = record.get("command", "")
            last, count = self.fail_row.get(worker, ("", 0))
            count = count + 1 if command == last else 1
            self.fail_row[worker] = (command, count)
            if count >= REPEAT_FAIL_COUNT:
                self.fail_row.pop(worker)
                out.append(self.strike(worker, "repeat-fail", command))
        return out

    def strike(self, worker: str, kind: str, detail: str) -> str:
        self.events[worker] = self.events.get(worker, 0) + 1
        return f"{'STRIKE' if self.events[worker] == 1 else 'BREACH'} {worker} {kind} {detail}"


def selftest() -> None:
    global NAMES
    with tempfile.TemporaryDirectory() as temp:
        os.environ["BINC_HOME"] = temp
        hr = Hr(HrParams(state=Path(temp) / "demo-000000", session="s1"))
        first, second = hr.hire("machinist"), hr.hire("machinist")
        assert first != second and first.is_file(), (first, second)
        all_names = NAMES
        NAMES = (first.stem.split("-")[-1], "Zed", "Yan")
        hr.fire(str(first))
        third = hr.hire("machinist")
        assert third.stem.endswith("Zed") or third.stem.endswith("Yan"), f"{third} reuses a fired name"
        NAMES = all_names

        lessons = hr.lessons_path("foreman")
        lessons.parent.mkdir(parents=True, exist_ok=True)
        lessons.write_text("# Lessons\n\n" + "".join(f"- lesson {i}\n" for i in range(50)))
        notes = Personnel.parse(hr.hire("foreman").read_text()).notes
        assert len(notes) == STANDING_NOTES_LINES, len(notes)

        hr.bind(str(second), "binc:machinist", ["src/**"])
        assert claim_binding(hr.state, "agent-a", "binc:machinist")["worker"] == str(second)
        hr.bind(str(third), "binc:machinist", ["docs/**"])
        assert claim_binding(hr.state, "agent-b", "binc:machinist")["worker"] == str(third)
        assert binding_for_agent(hr.state, "agent-a")["worker"] == str(second)
        assert claim_binding(hr.state, "agent-c", "binc:machinist") is None

        root = Path("/repo")
        assert outside_scope(["/repo/src/a/b.py", "/repo/docs/x.md"], ["src/**"], root) == ["/repo/docs/x.md"]
        assert outside_scope(["/repo/src/b.py"], ["src/*.py"], root) == []
        assert outside_scope(["/repo/src/a/b.py"], ["src/*.py"], root) == ["/repo/src/a/b.py"]
        assert outside_scope(["/state/h/x.md"], ["/state/h/*.md"], root) == []

        watcher = Watcher()
        fail = {"event": "PostToolUseFailure", "worker": "W", "command": "make"}
        printed = [watcher.feed(fail) for _ in range(6)]
        assert [len(p) for p in printed] == [0, 0, 1, 0, 0, 1], printed
        assert printed[2][0].startswith("STRIKE W repeat-fail") and printed[5][0].startswith("BREACH W"), printed
        watcher.feed({"event": "PeriodEnd"})
        printed = [watcher.feed(fail) for _ in range(3)]
        assert printed[2] and printed[2][0].startswith("STRIKE W repeat-fail"), printed
        watcher = Watcher()
        call = {"event": "PostToolUse", "worker": "W", "tool": "Read"}
        printed = [watcher.feed(call) for _ in range(80)]
        hits = [i + 1 for i, p in enumerate(printed) if p]
        assert hits == [40, 80], hits
        assert printed[39][0].startswith("STRIKE W stalled") and printed[79][0].startswith("BREACH W stalled")
        watcher = Watcher()
        assert watcher.feed({"event": "PostToolUse", "worker": "W", "paths": ["/x"], "outside": ["/x"]}) \
            == ["BREACH W scope /x"]
        assert watcher.feed({"event": "PostToolUseFailure", "command": "make"}) == []
        assert watcher.feed({"event": "PostToolUse", "worker": "W", "paths": ["/t"], "tests": ["/t"]}) \
            == ["BREACH W tests /t"]
        assert is_test_file("src/test_stats.py") and is_test_file("tests/data.json") and is_test_file("a/b.spec.ts")
        assert not is_test_file("src/stats.py") and not is_test_file("src/contest.py")
        assert test_markers("def test_a():\n    assert x\n    assert y\n") == 3

        task = {"did": "d", "learned": "keep the build warm", "blockers": "",
                "metrics": {"green_first_try": [1, 1]},
                "tokens": {"input": 5, "cache_write": 1, "cache_read": 2, "output": 3, "model": "m"}}
        hr.period("start", "plan-1")
        for _ in range(2):
            hr.report(str(second), json.dumps(task))
        person = Personnel.parse(second.read_text())
        assert person.tokens == {"input": 10, "cache_write": 2, "cache_read": 4, "output": 6}, person.tokens
        assert person.log[0]["period"] == "plan-1"
        assert f"- **Policy:** {PLUGIN_DIR / 'policy.md'}" in second.read_text(), "the file does not name the policy"
        lines = hr.review("machinist", None)
        assert any(line.startswith(f"NOT JUDGED {second} green_first_try: 2 of 3") for line in lines), lines
        hr.report(str(second), json.dumps({**task, "metrics": {"green_first_try": [0, 1]}}))
        lines = hr.review("machinist", None)
        assert any(line.startswith(f"PASS {second} green_first_try 0.67") for line in lines), lines
        assert "- keep the build warm" in hr.lessons_path("machinist").read_text()
        hr.period("end", None)

        chief = hr.chief_engineer()
        assert chief == hr.chief_engineer(), "a second call named another Chief Engineer"
        assert chief.parent.name == "office" and chief.stem.split("-")[-1] in NAMES, chief
        assert chief not in hr.worker_files("machinist"), "the Chief Engineer counts as a Machinist"

        run = Path(temp) / "run"
        run.mkdir()
        (run / "journal.jsonl").write_text(
            json.dumps({"type": "started", "agentId": "x1", "label": "Inspector: logic"}) + "\n"
            + json.dumps({"type": "started", "agentId": "x2", "label": "Chief Inspector"}) + "\n")
        for agent, numbers in (("x1", (1, 2, 3, 4)), ("x2", (10, 20, 30, 40))):
            usage = dict(zip(TOKEN_KEYS.values(), numbers))
            lines_out = [{"message": {"id": f"{agent}-m1", "model": "m", "usage": usage}},
                         {"message": {"id": f"{agent}-m1", "model": "m", "usage": usage}},
                         {"message": {"id": f"{agent}-m2", "model": "m", "usage": usage}}]
            (run / f"agent-{agent}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in lines_out))
        totals = hr.tokens(run)
        assert totals["Inspector: logic"] == {"input": 2, "cache_write": 4, "cache_read": 6, "output": 8,
                                              "model": "m"}, totals
        assert totals["Chief Inspector"]["output"] == 80, totals
        lessons_test(Path(temp))
        fire_test(Path(temp))
        escaped_test(Path(temp))
    print("hr: selftest passed")


def escaped_test(base: Path) -> None:
    hr = Hr(HrParams(state=base / "escaped-000000"))
    builder, judge, other = hr.hire("machinist"), hr.hire("chief-inspector"), hr.hire("machinist")
    task = {"did": "d", "learned": "", "blockers": "", "metrics": {"escaped": [0, 1]}}
    hr.report(str(builder), json.dumps({**task, "commit": "abc1234def"}))
    hr.report(str(judge), json.dumps({**task, "commit": "abc1234def"}))
    hr.report(str(other), json.dumps({**task, "commit": "9999999aaa"}))
    assert sorted(hr.escaped("abc1234", "off-by-one in the total")) == sorted([builder, judge])
    entry = Personnel.parse(builder.read_text()).log[-1]
    assert entry["metrics"]["escaped"] == [1, 1] and entry["escaped_reason"].startswith("off-by-one"), entry
    assert Personnel.parse(other.read_text()).log[-1]["metrics"]["escaped"] == [0, 1], "another commit was charged"


def fire_test(base: Path) -> None:
    repo = base / "fire-repo"
    (repo / "src").mkdir(parents=True)
    run = lambda *args: subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True)  # noqa: E731
    run("init", "-q")
    (repo / "src" / "a.py").write_text("x = 1\n")
    (repo / "notes.md").write_text("n\n")
    run("add", "-A")
    run("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "x")
    (repo / "src" / "a.py").write_text("x = 2\n")
    (repo / "notes.md").write_text("changed outside the scope\n")
    hr = Hr(HrParams(state=base / "fire-000000"))
    worker = hr.hire("machinist")
    hr.bind(str(worker), "binc:machinist", ["src/**"])
    with contextlib.redirect_stdout(io.StringIO()):
        hr.fire(str(worker), repo)
    text = (hr.state / "handoffs" / "fired" / worker.name).read_text()
    assert "+x = 2" in text and "src/a.py" in text, text
    assert "notes.md" not in text, "the handoff holds a file outside the binding"


def lessons_test(base: Path) -> None:
    hr = Hr(HrParams(state=base / "lessons-000000"))
    task = {"did": "d", "blockers": "", "metrics": {"green_first_try": [1, 1]}}
    many = hr.hire("foreman")
    for n in range(50):
        hr.report(str(many), json.dumps({**task, "learned": f"Lesson number {n}."}))
    hr.rebuild_lessons("foreman")
    bullets = [line for line in hr.lessons_path("foreman").read_text().splitlines() if line.startswith("- ")]
    assert len(bullets) == LESSONS_LIMIT and bullets[0].startswith("- Lesson number 49."), bullets[:2]

    old, kept, failing = hr.hire("machinist"), hr.hire("machinist"), hr.hire("machinist")
    hr.period("start", "p1")
    hr.report(str(old), json.dumps({**task, "learned": "Only in p1."}))
    hr.report(str(kept), json.dumps({**task, "learned": "Given again."}))
    for _ in range(3):
        hr.report(str(failing), json.dumps({**task, "learned": "From a failed period.",
                                            "metrics": {"green_first_try": [0, 1]}}))
    hr.period("end", None)
    for name in ("p2", "p3", "p4"):
        hr.period("start", name)
        if name == "p3":
            hr.report(str(kept), json.dumps({**task, "learned": "Given again."}))
        hr.period("end", None)
    hr.rebuild_lessons("machinist")
    text = hr.lessons_path("machinist").read_text()
    assert "Only in p1." not in text, "a lesson with no support for 3 periods stayed"
    assert "Given again." in text and "2 reports" in text, text
    assert "From a failed period." not in text, "a lesson from a failed period stayed"

    fact = {"claim": "The build host resolves its own name through reverse DNS, so it cannot take a static global IP.",
            "source": {"ref": "nslookup output, 2026-12-18"}}
    with contextlib.redirect_stdout(io.StringIO()):
        hr.report(str(kept), json.dumps({**task, "learned": "", "facts": [fact]}))
    for name in ("p5", "p6", "p7", "p8"):
        hr.period("start", name)
        hr.period("end", None)
    sys.path.insert(0, str(PLUGIN_DIR / "skills" / "consult" / "scripts"))
    import consult  # noqa: E402
    store = consult.Consult(consult.ConsultParams(project=base, state=hr.state))
    active = [f for _, f in store.all_facts(PROJECT_FACTS).values() if f.get("status") == "active"]
    assert len(active) == 1 and active[0]["claim"] == fact["claim"], active

    with contextlib.redirect_stderr(io.StringIO()):
        hr.period("start", "q1")
        hr.period("start", "q2")
    record = hr.current_period()
    assert record["name"] == "q2" and record["ended"][-1] == "q1", "an open period blocked the next start"


def main() -> None:
    parser = argparse.ArgumentParser(prog="binc hr", description=__doc__.split("\n\n")[0])
    parser.add_argument("--selftest", action="store_true", help="Run the self-test and exit.")
    parser.add_argument("--session", help="The session whose ledger to read. Default: ledger/current.")
    commands = parser.add_subparsers(dest="command", metavar="command")
    hire = commands.add_parser("hire", help="Hire a worker for a role. Prints its personnel file path.")
    hire.add_argument("role", help="A role key from roles.json.")
    bind = commands.add_parser("bind", help="Bind the next SubagentStart of an agent type to a worker.")
    bind.add_argument("worker", help="The worker's personnel file path.")
    bind.add_argument("agent_type", help="The agent type that the worker runs as, such as binc:machinist.")
    bind.add_argument("--paths", nargs="+", required=True,
                      help="Globs that the worker may edit, relative to its worktree root, or absolute.")
    bind.add_argument("--allow-test-changes", action="store_true",
                      help="Let the worker delete or weaken tests. Only with the Client's approval.")
    bound = commands.add_parser("bound", help="Wait until an agent claims the worker's binding.")
    bound.add_argument("worker", help="The worker's personnel file path.")
    bound.add_argument("--timeout-s", type=float, default=60.0, help="Seconds to wait. Default: 60.")
    period = commands.add_parser("period", help="Start or end a performance period.")
    period.add_argument("action", choices=("start", "end"), help="start or end.")
    period.add_argument("name", nargs="?", help="The period's name, for start.")
    report = commands.add_parser("report", help="Add a task's performance report to a worker's log.")
    report.add_argument("worker", help="The worker's personnel file path.")
    report.add_argument("json", help="{did, learned, blockers, facts, metrics, tokens} as JSON, or - for stdin.")
    tokens = commands.add_parser("tokens", help="Print the token use of each agent in a workflow run.")
    tokens.add_argument("run_folder", type=Path, help="The workflow run folder, with journal.jsonl.")
    review = commands.add_parser("review", help="Judge a role's workers on their KPIs.")
    review.add_argument("role", help="A role key from roles.json.")
    review.add_argument("--period", help="The period to judge. Default: the latest period.")
    commands.add_parser("chief-engineer", help="Print the Chief Engineer's file. Names it on first use.")
    escaped = commands.add_parser("escaped", help="Charge a defect found later to the workers of a commit.")
    escaped.add_argument("commit", help="The commit that brought in the defect, at least 7 characters.")
    escaped.add_argument("--reason", required=True, help="The root cause, in one line.")
    fire = commands.add_parser("fire", help="Fire a worker: move its file to alumni/.")
    fire.add_argument("worker", help="The worker's personnel file path.")
    fire.add_argument("--tree", type=Path, help="The worker's tree. Saves its partial work to handoffs/fired/.")
    watch = commands.add_parser("watch", help="Print a STRIKE or BREACH line for each event in the ledger.")
    watch.add_argument("--once", action="store_true", help="Read the ledger once and exit.")
    args = parser.parse_args()
    if args.selftest:
        selftest()
        return
    if args.command is None:
        parser.error("give a command, or --selftest")
    if args.command == "period" and args.action == "start" and not args.name:
        parser.error("period start needs a name")
    hr = Hr(HrParams(session=args.session))
    if args.command == "hire":
        print(hr.hire(args.role))
    elif args.command == "bind":
        hr.bind(args.worker, args.agent_type, args.paths, args.allow_test_changes)
    elif args.command == "bound":
        print(hr.bound(args.worker, args.timeout_s))
    elif args.command == "period":
        hr.period(args.action, args.name)
    elif args.command == "report":
        hr.report(args.worker, args.json)
    elif args.command == "tokens":
        print(json.dumps(hr.tokens(args.run_folder), indent=2))
    elif args.command == "review":
        print("\n".join(hr.review(args.role, args.period)))
    elif args.command == "escaped":
        print("\n".join(str(path) for path in hr.escaped(args.commit, args.reason)))
    elif args.command == "chief-engineer":
        print(hr.chief_engineer())
    elif args.command == "fire":
        print(hr.fire(args.worker, args.tree))
    elif args.command == "watch":
        hr.watch(follow=not args.once)


if __name__ == "__main__":
    main()
