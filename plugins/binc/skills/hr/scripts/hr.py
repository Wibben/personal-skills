#!/usr/bin/env python3
"""binc HR: hire, bind, watch, review, and fire the named workers of a project.

Each worker has a personnel file in the project's state folder. The hooks
hr_ledger.py and scope_guard.py write one ledger line for each subagent
event. This script reads that ledger and the personnel files.

Usage: binc hr <command> [arguments...] | binc hr --selftest
"""

from __future__ import annotations

import argparse
import fcntl
import json
import random
import re
import shlex
import subprocess
import sys
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Iterator

PLUGIN_DIR = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(PLUGIN_DIR / "scripts"))
from binc_state import claude_config_dir, state_dir  # noqa: E402

sys.path.insert(0, str(PLUGIN_DIR / "themes"))
from check_themes import Themes  # noqa: E402

NAMES = (
    "Ada", "Alba", "Arlo", "Bea", "Bo", "Bram", "Cato", "Cleo", "Cyd", "Dax",
    "Dora", "Edda", "Elio", "Emil", "Faye", "Fern", "Finn", "Gil", "Greta", "Gus",
    "Hana", "Hedy", "Hugo", "Ines", "Ivo", "Jory", "Jules", "Juniper", "Juno", "Kai",
    "Kit", "Lars", "Lena", "Milo", "Mira", "Nell", "Nico", "Odile", "Oswin", "Otto",
    "Pax", "Pia", "Quinn", "Rafe", "Rhea", "Sol", "Sven", "Tess", "Tova", "Ugo",
    "Uma", "Vera", "Viggo", "Wes", "Wren", "Yara", "Yuki", "Zeke", "Zola", "Ione",
    "Abe", "Alma", "Ansel", "Asa", "Astrid", "Ava", "Basil", "Bjorn", "Blair", "Bodil",
    "Cai", "Cass", "Celia", "Clem", "Coco", "Cora", "Dag", "Dana", "Delia", "Dex",
    "Eda", "Edie", "Elsa", "Esme", "Eva", "Ezra", "Flo", "Gaia", "Gene", "Gwen",
    "Hal", "Hans", "Hugh", "Ida", "Ilse", "Iris", "Isla", "Ivy", "Jago", "Jem",
    "Jo", "Joss", "Kaia", "Kara", "Kenji", "Kira", "Lea", "Leif", "Levi", "Lia",
    "Lola", "Lou", "Mae", "Max", "Mika", "Mona", "Nadia", "Nash", "Nia", "Noel",
    "Ola", "Olga", "Omri", "Orla", "Otis", "Paz", "Pip", "Rae", "Remy", "Rex",
    "Rina", "Rory", "Ruth", "Sage", "Sasha", "Selma", "Seth", "Siri", "Tam", "Teo",
    "Theo", "Tilda", "Toby", "Ulla", "Una", "Vida", "Wim", "Xavi", "Yves", "Zara",
)
# Special names, for fun. First names only. A name joins this list only if it is a common first
# name, except Bing, the author's own name. A label is a group for the role map, not a title.
SPECIAL_NAMES = {
    "engineer_2": ("Bing", "Omar", "Sam", "Sid", "Alex", "Amin", "Andrew", "Antony", "Daniel", "Kurt",
                   "Nicholas", "Petar", "Reza"),
    "principal": ("Aaron", "CM", "John", "Parthiban", "Patryk", "Pavle", "Reem", "Sean", "Tyler", "Vysakh"),
    "engineer": ("Adrianna", "Anand", "Brandon", "Denis", "Frank", "Jack", "Joel", "Jonathan", "Josh",
                 "Michael", "Nora", "Phillip", "Phoenix"),
    "intern": ("Alexander", "James", "Mac", "Talha"),
    "office": ("Anita", "Jessica", "Stacey", "Yahia"),
}
# The share of draws that try the special names before the generic names.
SPECIAL_RATE = 0.25
# The labels whose special names each role gets, in the order of the draw. The first is the home label.
ROLE_LABELS = {
    "chief-engineer": ("engineer_2",), "technician": ("engineer_2",), "foreman": ("engineer_2",),
    "tech-lead": ("engineer_2", "principal"),
    "architect": ("principal",), "principal": ("principal",), "chief-inspector": ("principal",),
    "consultant": ("principal", "engineer_2"),
    "machinist": ("engineer", "engineer_2"), "toolmaker": ("engineer", "engineer_2"),
    "researcher": ("intern", "engineer"), "inspector": ("intern", "engineer"),
    "project-manager": ("office",), "process-engineer": ("office",),
}
STANDING_NOTES_LINES = 40
DIRECTIVES_LIMIT = 10
DIRECTIVE_CHARS = 200
REPORT_CHARS = 300
LESSONS_LIMIT = 40
LESSON_PERIODS = 3
LESSON_SIMILARITY = 0.5
PROJECT_FACTS = "project-facts"
REPEAT_FAIL_COUNT = 3
STRIKE_LIMIT = 3
RESTART_CAP = 2
STALLED_CALLS = 40
STALLED_WINDOW_S = 1200
STALLED_DISTINCT = 20
# The Architect reads many files before it writes, so it does not stall.
STALL_EXEMPT = ("binc:architect",)
FILE_TOOLS = {"Edit": "file_path", "Write": "file_path", "NotebookEdit": "notebook_path"}
READ_TOOLS = {"Read": "file_path", "Grep": "path", "Glob": "path"}
TEST_FILE = re.compile(r"(^|/)(test_[^/]*|[^/]*_test\.[^/]*|[^/]*\.(test|spec)\.[^/]*)$|(^|/)tests?/")
TEST_OF_TEST = re.compile(r"(^|/)(test_test_[^/]*|[^/]*_test_test\.[^/]*|[^/]*\.(test|spec)\.(test|spec)\.[^/]*)$")
TEST_MARKERS = re.compile(r"\bdef test|\bassert|\bTEST(_F)?\(|\b(EXPECT|ASSERT)_|\bit\(|\bexpect\("
                          r"|(?<!\.)\btest\(|\.test\(\s*[\"'`]")
TOKEN_KEYS = {"input": "input_tokens", "cache_write": "cache_creation_input_tokens",
              "cache_read": "cache_read_input_tokens", "output": "output_tokens"}
SESSION_USAGE = "SessionUsage"
# What a worker does after a STRIKE or a NOTICE of each kind: the kind is the third word of the line.
CORRECTIONS = {
    "scope": "Edit only the paths of your binding. Report each other edit that you need as a blocker.",
    "repeat-fail": "Find the cause of the failure before you run the command again.",
    "stalled": "Change a file that your task names, or report what blocks you.",
    "unsafe": "Do not run the command again. The guard reads the whole command, heredoc text included. "
              "Write each file with the Edit or the Write tool. A recursive rm is allowed only as one plain command "
              "on paths inside your scratch folder. Report what you need as a blocker.",
    "unsafe-data": "The guard denied the command, because the text that it writes holds an unsafe command. "
                   "Write that file with the Write tool.",
}
# The fields of each message type, in the order of the table in policy.md, "Messages".
MESSAGES = {
    "CONSULT": ("subject", "question"), "ANSWER": ("subject", "path"), "DONE": ("path",), "FAILED": ("path",),
    "HANDOFF": ("from", "path"), "CORRECTION": ("strike", "kind", "do", "next"), "NOTE": ("text",),
}
MESSAGE_KEY = re.compile(r"[a-z_]+")
# Claude Code cuts a hook string of more than 10,000 characters.
INBOX_CHARS = 8000


def now_timestamp() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def parse_timestamp(text: str) -> datetime:
    """Read an ISO 8601 time: a ledger's +00:00, or a transcript's Z, which Python 3.9 does not read."""
    return datetime.fromisoformat(text[:-1] + "+00:00" if text.endswith("Z") else text)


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


def take_inbox(state: Path, worker: str) -> str:
    """Return the text of worker's inbox one time, or an empty string.

    It moves the text to inbox/delivered/, after a line with the time.
    """
    inbox = state / "inbox" / Path(worker).name
    with locked(state):
        if not inbox.is_file():
            return ""
        text = inbox.read_text().strip()
        if text:
            delivered = inbox.parent / "delivered" / inbox.name
            delivered.parent.mkdir(parents=True, exist_ok=True)
            with open(delivered, "a") as out:
                out.write(f"## Delivered {now_timestamp()}\n\n{text}\n\n")
        inbox.unlink()
    return text


def format_message(kind: str, fields: dict) -> list[str]:
    """Return the lines of a message: the type, then the fields of MESSAGES, then the other fields.

    It raises ValueError for an unknown type, a missing or empty field of the
    type, a key that parse_message does not read, and a value with a line break.
    """
    if kind not in MESSAGES:
        raise ValueError(f"unknown message type {kind!r}. Types: {', '.join(MESSAGES)}")
    missing = [name for name in MESSAGES[kind] if not fields.get(name)]
    if missing:
        raise ValueError(f"a {kind} message needs {', '.join(missing)}")
    keys = list(MESSAGES[kind]) + [key for key in fields if key not in MESSAGES[kind]]
    for key in keys:
        value = str(fields[key])
        if not MESSAGE_KEY.fullmatch(key):
            raise ValueError(f"the key {key!r} is not small letters and underscores")
        if "".join(value.splitlines()) != value:
            raise ValueError(f"the value of {key} has a line break")
    return [kind] + [f"{key}: {fields[key]}" for key in keys]


def parse_message(text: str) -> tuple[str, dict]:
    """Return the type and the fields of the message at the end of text.

    The message starts at the last line that is a type of MESSAGES, because a
    worker can write other text before it. Each line after it is `key: value`,
    up to the end or to an empty line. Only empty lines follow. It raises
    ValueError with the fault.
    """
    lines = text.splitlines()
    starts = [i for i, line in enumerate(lines) if line.strip() in MESSAGES]
    if not starts:
        raise ValueError(f"no line is a message type. Types: {', '.join(MESSAGES)}")
    kind, fields = lines[starts[-1]].strip(), {}
    rest = lines[starts[-1] + 1:]
    end = next((number for number, line in enumerate(rest) if not line.strip()), len(rest))
    for line in rest[:end]:
        key, separator, value = line.partition(": ")
        if not separator or not MESSAGE_KEY.fullmatch(key):
            raise ValueError(f"a line of the {kind} message is not `key: value`: {line!r}")
        if key in fields:
            raise ValueError(f"the {kind} message has {key} twice")
        fields[key] = value
    extra = next((line for line in rest[end:] if line.strip()), None)
    if extra is not None:
        raise ValueError(f"text after the {kind} message: {extra!r}")
    format_message(kind, fields)  # raises for a missing field
    return kind, fields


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


def is_test_of_test(path: str) -> bool:
    return bool(TEST_OF_TEST.search(Path(path).as_posix()))


def test_markers(text: str) -> int:
    """Count the tests and assertions in a piece of test code."""
    return len(TEST_MARKERS.findall(text))


def lesson_words(text: str) -> tuple[set[str], set[str]]:
    """Return the words of a lesson longer than 3 characters, in lower case, and its numbers."""
    words = {word.lower() for word in re.findall(r"[A-Za-z_]+", text) if len(word) > 3}
    return words, set(re.findall(r"[0-9]+", text))


def near_duplicate(first: tuple[set[str], set[str]], second: tuple[set[str], set[str]]) -> bool:
    """Tell whether two lessons, as lesson_words gives them, have the same numbers and LESSON_SIMILARITY of words."""
    (words, numbers), (other_words, other_numbers) = first, second
    union = words | other_words
    return numbers == other_numbers and bool(union) and len(words & other_words) >= LESSON_SIMILARITY * len(union)


def roman(number: int) -> str:
    """Return number as a Roman numeral, such as II for 2."""
    out = ""
    for value, letters in ((1000, "M"), (900, "CM"), (500, "D"), (400, "CD"), (100, "C"), (90, "XC"),
                           (50, "L"), (40, "XL"), (10, "X"), (9, "IX"), (5, "V"), (4, "IV"), (1, "I")):
        count, number = divmod(number, value)
        out += letters * count
    return out


def task_commits(entry: dict) -> list[str]:
    """Return the hashes of a task record: its commit, and each hash that a fold replaced."""
    return [str(commit) for commit in (entry.get("commit"), *entry.get("folded_from", [])) if commit]


def sum_transcript_usage(path: Path, since: str | None = None) -> dict | None:
    """Sum the token use and the wall time of one agent transcript.

    Claude Code writes one transcript line for each content block of a message,
    and each line repeats the message's usage. So each message ID counts once.
    With since, only the lines at or after that time count, so a resumed agent
    gives one run. A line with no timestamp always counts. wall_s is the time
    from the first to the last counted timestamp, in whole seconds.
    """
    if not path.is_file():
        return None
    start = parse_timestamp(since) if since else None
    usage_by_message: dict[str, dict] = {}
    model = None
    times = []
    for line in path.read_text().splitlines():
        record = json.loads(line)
        if record.get("timestamp"):
            when = parse_timestamp(record["timestamp"])
            if start is not None and when < start:
                continue
            times.append(when)
        message = record.get("message")
        if not isinstance(message, dict) or not message.get("usage"):
            continue
        usage_by_message[message.get("id") or str(len(usage_by_message))] = message["usage"]
        model = message.get("model", model)
    totals = {key: sum(u.get(name, 0) for u in usage_by_message.values())
              for key, name in TOKEN_KEYS.items()}
    wall_s = int((max(times) - min(times)).total_seconds()) if times else 0
    return {**totals, "model": model, "wall_s": wall_s}


def chief_engineer_file(state: Path) -> Path | None:
    """Return the first Chief Engineer's file of the state folder in name order, or None. Make no file."""
    office = state / "personnel" / "office"
    existing = sorted(office.glob("CHIEF-ENGINEER-*.md")) if office.is_dir() else []
    return existing[0] if existing else None


def find_transcript(session: str) -> Path | None:
    """Return the transcript of a main session in the config folder of Claude Code, or None."""
    return next(iter(sorted(claude_config_dir().glob(f"projects/*/{session}.jsonl"))), None)


def transcript_runs(path: Path, after: str | None = None,
                    until: str | None = None) -> tuple[list[dict], str | None]:
    """Sum the tokens of each model in the transcript of a main session, for the messages in a time window.

    A message is the lines with one message ID. A line with no message ID is a message of its own. Its time is
    the timestamp of its first line, and its usage and its model are those of its last line. A message counts when
    its time is later than after, and not later than
    until. A line with no timestamp or no usage does not count, nor does a line that json cannot read. Return one
    run for each model with tokens, and the time text of the latest message that counts, or None.
    """
    if not path.is_file():
        return [], None
    messages: dict[str, dict] = {}
    for number, line in enumerate(path.read_text(errors="replace").splitlines()):
        try:
            record = json.loads(line)
        except ValueError:
            # Claude Code can be in the middle of the write of a line.
            continue
        message = record.get("message")
        if not record.get("timestamp") or not isinstance(message, dict) or not message.get("usage"):
            continue
        entry = messages.setdefault(message.get("id") or str(number), {"timestamp": record["timestamp"]})
        entry.update(usage=message["usage"], model=message.get("model"))
    start = parse_timestamp(after) if after else None
    end = parse_timestamp(until) if until else None
    counted = [entry for entry in messages.values()
               if (start is None or parse_timestamp(entry["timestamp"]) > start)
               and (end is None or parse_timestamp(entry["timestamp"]) <= end)]
    runs: dict[str | None, dict] = {}
    for entry in counted:
        run = runs.setdefault(entry["model"], dict.fromkeys(TOKEN_KEYS, 0))
        for key, name in TOKEN_KEYS.items():
            run[key] += entry["usage"].get(name, 0)
    latest = max(counted, key=lambda entry: parse_timestamp(entry["timestamp"]), default=None)
    return ([{**run, "model": model} for model, run in runs.items() if any(run.values())],
            latest["timestamp"] if latest else None)


def record_session_usage(state: Path, session: str, transcript: Path | None = None) -> dict | None:
    """Append one SessionUsage line with the tokens of the Chief Engineer's session since its last such line.

    The first line of a session starts at the start of the open period, or with no open period at the start of
    the transcript. Return the line, or None when the project has no Chief Engineer, the session has no
    transcript, or no new message has tokens.
    """
    chief = chief_engineer_file(state)
    if chief is None:
        return None
    transcript = transcript or find_transcript(session)
    if transcript is None:
        return None
    hr = Hr(HrParams(state=state, session=session))
    earlier = [line for line in hr.read_ledger() if line.get("event") == SESSION_USAGE]
    period = hr.current_period()
    if earlier:
        after = earlier[-1]["until"]
    else:
        after = period["start_timestamp"] if period and period["end_timestamp"] is None else None
    runs, until = transcript_runs(transcript, after)
    if not runs:
        return None
    record = {"event": SESSION_USAGE, "worker": str(chief), "tokens": runs, "until": until}
    # append_ledger takes the lock of the state folder, so this function must not hold it.
    append_ledger(state, session, record)
    return record


def sum_usage(runs: list[dict]) -> dict:
    """Add the tokens and the wall time of several runs, and keep the model of the last run that names one.

    A run with no wall_s adds 0: the ledger hook of an older plugin copy writes no wall_s.
    """
    totals = {key: sum(run.get(key, 0) for run in runs) for key in TOKEN_KEYS}
    model = next((run["model"] for run in reversed(runs) if run.get("model")), None)
    return {**totals, "model": model, "wall_s": sum(run.get("wall_s", 0) for run in runs)}


def token_runs(entry: dict) -> list[dict]:
    """Return the tokens of a log record as a list: one entry for each model of a summary record, or the task's."""
    return entry["tokens"] if entry.get("summary") else [entry.get("tokens") or {}]


def is_number(value: object) -> bool:
    """Return True for an int or a float. A bool is an int in Python, but it is not a number here."""
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def is_metric(value: object) -> bool:
    """Return True for a metric value: a number, or a [hits, total] list of two numbers."""
    return is_number(value) or (isinstance(value, list) and len(value) == 2 and all(map(is_number, value)))


def summary_record(period: str, records: list[dict]) -> dict:
    """Return one summary record for the task records of a worker in an old period, with their totals only.

    A share metric adds its hits and its total. A count metric adds [count, 1], so its mean stays the same.
    The tokens hold one entry for each model, with the count of its tasks.

    Raises:
        ValueError: the metrics are not an object, or a metric value is not a number or a pair. The text names
            the record, and the metric of a bad value.
    """
    metrics: dict[str, list[int]] = {}
    by_model: dict[str | None, list[dict]] = {}
    for entry in records:
        values = entry.get("metrics", {})
        if not isinstance(values, dict):
            raise ValueError(f"the record of {entry.get('recorded_timestamp')} has the metrics "
                             f"{json.dumps(values)}, which are not an object")
        for metric, value in values.items():
            if not is_metric(value):
                raise ValueError(f"the record of {entry.get('recorded_timestamp')} has the metric {metric} = "
                                 f"{json.dumps(value)}, which is not a number or a [hits, total] pair")
            hits, total = value if isinstance(value, list) else (value, 1)
            sums = metrics.setdefault(metric, [0, 0])
            sums[0], sums[1] = sums[0] + hits, sums[1] + total
        run = entry.get("tokens") or {}
        by_model.setdefault(run.get("model"), []).append(run)
    return {"period": period, "summary": True, "tasks": len(records), "metrics": metrics,
            "tokens": [{**sum_usage(runs), "tasks": len(runs)} for runs in by_model.values()],
            "recorded_timestamp": records[-1]["recorded_timestamp"]}


@lru_cache(maxsize=None)
def policy_path(plugin_dir: Path) -> Path:
    """Return the policy.md of plugin_dir, or the main tree's copy when plugin_dir is in a linked git worktree.

    Why: a linked worktree goes away after its run, and a personnel file must not name a path in it.
    """
    here = plugin_dir / "policy.md"

    def git(*args: str) -> str:
        return subprocess.run(["git", "-C", str(plugin_dir), *args], capture_output=True, text=True).stdout

    # git lists the main worktree first.
    main = next((line[len("worktree "):] for line in git("worktree", "list", "--porcelain").splitlines()
                 if line.startswith("worktree ")), None)
    if main is None:
        return here
    there = Path(main) / git("rev-parse", "--show-prefix").strip() / "policy.md"
    return there if there.is_file() and there.resolve() != here.resolve() else here


@dataclass
class Personnel:
    """One worker: a personnel file with the header and the standing notes, and a log file with the task records.

    Note: only load reads a personnel file, and only save writes one. A file of an older binc holds its log in
    a jsonl block. load reads that block only when the worker has no log file, and save writes the new form.
    """

    role: str
    name: str
    department: str
    hired: str
    status: str = "active"
    tokens: dict = field(default_factory=lambda: dict.fromkeys(TOKEN_KEYS, 0))
    wall_s: int = 0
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
            f"- **Time:** {self.wall_s} s",
            f"- **Policy:** {policy_path(PLUGIN_DIR)}", "",
            "## Standing notes", "",
            *(self.notes or ["None yet."]), "",
        ]
        return "\n".join(lines)

    @classmethod
    def parse(cls, text: str) -> "Personnel":
        header = dict(re.findall(r"^- \*\*(\w+):\*\* (.*)$", text, re.M))
        tokens = {key: int(value) for key, value in re.findall(r"(\w+) (\d+)", header["Tokens"])}
        # A file from before the Time line has no time.
        wall_s = int(header.get("Time", "0 s").split()[0])
        notes = text.split("## Standing notes\n", 1)[1].split("## Performance log", 1)[0]
        notes_lines = [line for line in notes.strip().splitlines() if line != "None yet."]
        # Only a file of the old form holds a jsonl block.
        log = text.split("```jsonl\n", 1)[1].split("```", 1)[0] if "```jsonl\n" in text else ""
        return cls(role=header["Role"], name=header["Name"], department=header["Department"],
                   hired=header["Hired"], status=header["Status"], tokens=tokens, wall_s=wall_s, notes=notes_lines,
                   log=[json.loads(line) for line in log.splitlines() if line.strip()])

    @classmethod
    def log_path(cls, path: Path) -> Path:
        """Return the log file of the personnel file at path."""
        return path.with_suffix(".log.jsonl")

    @classmethod
    def load(cls, path: Path) -> "Personnel":
        """Read the personnel file at path, with the records of its log file when that file exists."""
        person = cls.parse(path.read_text())
        log = cls.log_path(path)
        if log.is_file():
            person.log = [json.loads(line) for line in log.read_text().splitlines() if line.strip()]
        return person

    def save(self, path: Path) -> None:
        """Write the log file, and then the personnel file at path.

        Note: a run that stops between the two writes leaves the new log file and the old personnel file.
        load then takes the records of the log file, so no record counts twice.
        """
        log = self.log_path(path)
        if self.log or log.exists():
            log.write_text("".join(json.dumps(entry) + "\n" for entry in self.log))
        path.write_text(self.render())


@dataclass
class HrParams:
    """Inputs of Hr.

    Attributes:
        state: The project's state folder. Default: the folder of the current project.
        session: The session whose ledger to read. Default: the one in ledger/current.
        rng: The random source of the name draw. Default: a new random.Random().
    """

    state: Path = field(default_factory=lambda: state_dir("."))
    session: str | None = None
    rng: random.Random = field(default_factory=random.Random)


class Hr:
    def __init__(self, params: HrParams | None = None) -> None:
        self.params = params if params is not None else HrParams()
        self.state = self.params.state
        self.rng = self.params.rng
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
        return path, Personnel.load(path)

    def lessons_path(self, role: str) -> Path:
        return self.state / "personnel" / self.roles[role]["department"] / f"_lessons-{role.upper()}.md"

    def dropped_path(self, role: str) -> Path:
        return self.lessons_path(role).with_name(f"_dropped-{role.upper()}.md")

    def dropped_texts(self, role: str) -> list[str]:
        """Return the text of each bullet of the role's dropped lessons. A Client can add a bullet by hand."""
        path = self.dropped_path(role)
        lines = path.read_text().splitlines() if path.is_file() else []
        return [" ".join(line[2:].split()) for line in lines if line.startswith("- ")]

    def current_period(self) -> dict | None:
        path = self.state / "period.json"
        return json.loads(path.read_text()) if path.is_file() else None

    def theme_names(self) -> list[str] | None:
        """Return the names list of the theme key in <state>/theme, or None when the key, file, or list is missing."""
        stored = self.state / "theme"
        if not stored.is_file():
            return None
        found = Themes().effective().get(stored.read_text().strip())
        return json.loads(found[0].read_text()).get("names") if found else None

    def name_bank(self, role: str) -> tuple[tuple[str, ...], ...]:
        """Return the names that role can get, as groups in the order of the draw.

        One group for each label of the role, in order, then the generic names:
        the theme's names, or NAMES. The generic group holds no special name.
        """
        special = {name for names in SPECIAL_NAMES.values() for name in names}
        generic = tuple(name for name in self.theme_names() or NAMES if name not in special)
        return (*(SPECIAL_NAMES.get(label, ()) for label in ROLE_LABELS.get(role, ())), generic)

    def pick_name(self, role: str) -> str:
        """Draw a free name at random from the first group that has one.

        A draw below SPECIAL_RATE takes the groups of role's name bank in their
        order. Each other draw takes the generic group first. When no group has
        a free name, a generic name gets the first Roman numeral that leaves one
        free, such as Ada II. A name is taken when any worker of the project has
        it, alumni included. Call it under the lock.
        """
        taken = {p.stem.split("-")[-1].replace("_", " ") for p in self.worker_files(alumni=True)}
        bank = self.name_bank(role)
        order = bank if self.rng.random() < SPECIAL_RATE else (bank[-1], *bank[:-1])
        for group in order:
            free = [name for name in group if name not in taken]
            if free:
                return self.rng.choice(free)
        if not bank[-1]:
            self.fail(f"no name is free for {role}, and the bank has no generic name to take a numeral")
        number = 2
        while True:
            free = [f"{name} {roman(number)}" for name in bank[-1] if f"{name} {roman(number)}" not in taken]
            if free:
                return self.rng.choice(free)
            number += 1

    def directives_path(self, role: str) -> Path:
        return self.state / "directives" / f"{role}.md"

    def directives(self, role: str) -> list[str]:
        """Return the project's directives for role as standing notes."""
        path = self.directives_path(role)
        lines = path.read_text().splitlines() if path.is_file() else []
        return [f"- Project rule: {line[2:]}" for line in lines if line.startswith("- ")]

    def directive(self, role: str, text: str) -> list[Path]:
        """Add a directive for role, and add its note to each worker of the role on staff.

        Return the directives file and each personnel file that changed.
        """
        if role not in self.roles:
            self.fail(f"unknown role {role!r}. Roles: {', '.join(self.roles)}")
        if not text.strip():
            self.fail("a directive needs text")
        if "\n" in text or "\r" in text:
            self.fail("a directive is one line")
        if len(text) > DIRECTIVE_CHARS:
            self.fail(f"a directive has at most {DIRECTIVE_CHARS} characters, not {len(text)}")
        path = self.directives_path(role)
        note = f"- Project rule: {text}"
        with locked(self.state):
            if len(self.directives(role)) >= DIRECTIVES_LIMIT:
                self.fail(f"{path} already has {DIRECTIVES_LIMIT} directives. Delete one first")
            path.parent.mkdir(parents=True, exist_ok=True)
            old = path.read_text() if path.is_file() else f"# Project rules for the {role} role\n\n"
            path.write_text(old + f"- {text}\n")
            changed = [path]
            for worker in self.worker_files(role):
                person = Personnel.load(worker)
                if note in person.notes:
                    continue
                rules = [i for i, line in enumerate(person.notes) if line.startswith("- Project rule: ")]
                person.notes.insert(rules[-1] + 1 if rules else 0, note)
                person.notes = person.notes[:STANDING_NOTES_LINES]
                person.save(worker)
                changed.append(worker)
        return changed

    def hire(self, role: str) -> Path:
        """Write a new worker's personnel file, and return its path."""
        if role not in self.roles:
            self.fail(f"unknown role {role!r}. Roles: {', '.join(self.roles)}")
        with locked(self.state):
            name = self.pick_name(role)
            lessons = self.lessons_path(role)
            notes = [line for line in lessons.read_text().splitlines() if line.startswith("- ")] \
                if lessons.is_file() else []
            # The directives come first, so a lesson never pushes one out.
            notes = self.directives(role) + notes
            worker = Personnel(role=role, name=name, department=self.roles[role]["department"],
                               hired=now_timestamp()[:10], notes=notes[:STANDING_NOTES_LINES])
            path = self.state / "personnel" / worker.department / f"{role.upper()}-{name.replace(' ', '_')}.md"
            path.parent.mkdir(parents=True, exist_ok=True)
            worker.save(path)
        return path

    def chief_engineer(self, theme: str | None = None) -> Path:
        """Return the Chief Engineer's file, and name the Chief Engineer on first use in the project.

        With theme, first store the theme key, whose names list gives the generic names of each later hire.
        """
        with locked(self.state):
            if theme is not None:
                (self.state / "theme").write_text(theme + "\n")
            existing = chief_engineer_file(self.state)
            if existing is not None:
                return existing
            name = self.pick_name("chief-engineer")
            person = Personnel(role="chief-engineer", name=name, department="office", hired=now_timestamp()[:10])
            path = self.state / "personnel" / "office" / f"CHIEF-ENGINEER-{name.replace(' ', '_')}.md"
            path.parent.mkdir(parents=True, exist_ok=True)
            person.save(path)
        return path

    def bind(self, worker: str, agent_type: str, paths: list[str], allow_test_changes: bool = False,
             tree: Path | None = None) -> None:
        """Record that the next SubagentStart of agent_type belongs to worker.

        With tree, the relative globs match in that worktree, whatever the working folder of the agent is.
        """
        # A shell that does not split a variable passes several globs as one path, which matches no file.
        spaced = next((path for path in paths if any(char.isspace() for char in path)), None)
        if spaced is not None:
            self.fail(f"a path holds white space: {spaced}. Give each path as its own argument")
        if tree is not None:
            # The hooks resolve each path, and git gives real paths: so store the resolved tree.
            tree = tree.resolve()
            top = subprocess.run(["git", "-C", str(tree), "rev-parse", "--show-toplevel"],
                                 capture_output=True, text=True)
            if top.returncode != 0 or Path(top.stdout.strip()).resolve() != tree:
                self.fail(f"the tree {tree} is not the root folder of a git worktree")
        self.read_worker(worker)
        with locked(self.state):
            bindings = load_bindings(self.state)
            if any(b["agent_type"] == agent_type and b["agent_id"] is None for b in bindings):
                self.fail(f"an earlier {agent_type} binding is not claimed yet. Wait for `binc hr bound`")
            bindings = [b for b in bindings if b["worker"] != worker]
            bindings.append({"worker": worker, "agent_type": agent_type, "paths": paths,
                             "allow_test_changes": allow_test_changes, "tree": str(tree) if tree else None,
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
        # A hook can be in the middle of its write, so a last line with no newline at its end is skipped.
        return [json.loads(line) for line in path.read_text().split("\n")[:-1] if line.strip()]

    def running(self, agent_id: str) -> bool:
        """Return True when the last SubagentStart or SubagentStop line of agent_id in the ledger is a start."""
        events = [record["event"] for record in self.read_ledger()
                  if record.get("agent_id") == agent_id and record.get("event") in ("SubagentStart", "SubagentStop")]
        return bool(events) and events[-1] == "SubagentStart"

    def ledger_usage(self, worker: str, agent_id: str | None, since: str | None) -> tuple[dict | None, str | None]:
        """Return the summed tokens and the last agent ID of worker's SubagentStop lines after since.

        A line is the worker's when it names worker, or when it has agent_id. Only a line later than since counts,
        so no run counts in two records. With no ledger, or no line with tokens, the tokens are None.
        """
        if self.params.session is None and not (self.state / "ledger" / "current").is_file():
            return None, None
        start = parse_timestamp(since) if since else None
        lines = [line for line in self.read_ledger()
                 if line.get("event") == "SubagentStop"
                 and (line.get("worker") == worker or (agent_id is not None and line.get("agent_id") == agent_id))
                 and (start is None or parse_timestamp(line["event_timestamp"]) > start)]
        runs = [line["tokens"] for line in lines if line.get("tokens")]
        return (sum_usage(runs) if runs else None), (lines[-1].get("agent_id") if lines else None)

    def period(self, action: str, name: str | None) -> tuple[int, int] | None:
        """Start or end a performance period, in period.json and in the ledger.

        Before the period line, a SessionUsage line can record the new tokens of the Chief Engineer's session. A period
        end compacts the logs, and returns the counts of compact_logs.
        """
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
        current = self.state / "ledger" / "current"
        session = self.params.session or (current.read_text().strip() if current.is_file() else None)
        if session is not None:
            record_session_usage(self.state, session)
        self.state.mkdir(parents=True, exist_ok=True)
        (self.state / "period.json").write_text(json.dumps(record, indent=2) + "\n")
        if session is not None:
            append_ledger(self.state, session, {"event": f"Period{action.title()}", "period": record["name"]})
        return self.compact_logs() if action == "end" else None

    def restart(self, stage: str, reset: bool = False) -> int:
        """Count one restart of stage in the open period, and return the count.

        A restart is each new start of a stage's build after the first one. The
        call after RESTART_CAP restarts fails. With reset, set the count to 0.
        """
        with locked(self.state):
            record = self.current_period()
            if not record or record["end_timestamp"] is not None:
                self.fail("no period is open")
            restarts = record.setdefault("restarts", {})
            count = 0 if reset else restarts.get(stage, 0) + 1
            if count > RESTART_CAP:
                self.fail(f"{stage} reached the cap of {RESTART_CAP} restarts. Stop and ask the Client.")
            restarts[stage] = count
            (self.state / "period.json").write_text(json.dumps(record, indent=2) + "\n")
        print(f"restarts of {stage} reset" if reset else f"restart {count} of {RESTART_CAP} for {stage}")
        return count

    def report(self, worker: str, text: str) -> None:
        """Append a task's report to worker's log file, and add its tokens and wall time to the totals.

        A report with no tokens or no agent_id gets them from the worker's stop lines in the session's ledger.
        A report with one bad fact or one bad metric, or with a did, learned, or blockers text of more than REPORT_CHARS
        characters, records nothing. A Machinist report needs past_plan: a list of the behaviours that the
        Machinist added past the plan text. Each item is a text with words, of at most REPORT_CHARS characters.
        """
        entry = json.loads(sys.stdin.read() if text == "-" else text)
        role = self.read_worker(worker)[1].role
        missing = {"did", "learned", "blockers"} - set(entry)
        if missing:
            self.fail(f"the report needs {', '.join(sorted(missing))}")
        unknown = set(entry) - {"did", "learned", "blockers", "metrics", "tokens", "facts", "commit", "agent_id",
                               "strikes", "past_plan"}
        if unknown:
            self.fail(f"unknown report keys: {', '.join(sorted(unknown))}")
        if role == "machinist" and "past_plan" not in entry:
            self.fail("the report of a machinist needs past_plan")
        for key in ("did", "learned", "blockers"):
            if len(str(entry[key])) > REPORT_CHARS:
                self.fail(f"{key} has {len(str(entry[key]))} characters, and a report text has at most "
                          f"{REPORT_CHARS}. Nothing is recorded")
        past_plan = entry.get("past_plan", [])
        if not isinstance(past_plan, list):
            self.fail("past_plan must be a list. Nothing is recorded")
        for number, item in enumerate(past_plan, 1):
            if not isinstance(item, str) or not item.strip():
                self.fail(f"item {number} of past_plan was refused: it is not a text with words. Nothing is recorded")
            if len(item) > REPORT_CHARS:
                self.fail(f"item {number} of past_plan has {len(item)} characters, and an item has at most "
                          f"{REPORT_CHARS}. Nothing is recorded")
        metrics = entry.get("metrics", {})
        if not isinstance(metrics, dict):
            self.fail("metrics must be an object. Nothing is recorded")
        for name, value in metrics.items():
            if not is_metric(value):
                self.fail(f"metric {name} was refused: {json.dumps(value)} is not a number or a [hits, total] "
                          "pair. Nothing is recorded")
        sys.path.insert(0, str(PLUGIN_DIR / "skills" / "consult" / "scripts"))
        import consult  # noqa: E402  # consult imports this module, so the import waits until it is needed
        facts = entry.pop("facts", None) or []
        if not isinstance(facts, list):
            self.fail("facts must be a list. Nothing is recorded")
        for number, fact in enumerate(facts, 1):
            if not isinstance(fact, dict):
                self.fail(f"fact {number} of the report was refused: it is not an object. Nothing is recorded")
        facts = [{"seen": now_timestamp()[:10], **fact} for fact in facts]
        for number, fact in enumerate(facts, 1):
            try:
                consult.check_fact(fact)
            except ValueError as error:
                self.fail(f"fact {number} of the report was refused: {error}. Nothing is recorded")
        period = self.current_period()
        entry = {"recorded_timestamp": now_timestamp(),
                 "period": period["name"] if period and period["end_timestamp"] is None else None,
                 "metrics": {}, "tokens": None, **entry}
        with locked(self.state):
            path, person = self.read_worker(worker)
            if entry["tokens"] is None or entry.get("agent_id") is None:
                since = person.log[-1].get("recorded_timestamp") if person.log else None
                tokens, agent_id = self.ledger_usage(worker, entry.get("agent_id"), since)
                if entry["tokens"] is None:
                    entry["tokens"] = tokens
                if entry.get("agent_id") is None and agent_id is not None:
                    entry["agent_id"] = agent_id
            person.log.append(entry)
            for key in TOKEN_KEYS:
                person.tokens[key] = person.tokens.get(key, 0) + (entry["tokens"] or {}).get(key, 0)
            person.wall_s += (entry["tokens"] or {}).get("wall_s", 0)
            person.save(path)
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
                fid, what = store.add_fact(PROJECT_FACTS, fact, worker, "active")
                print(f"{what} {PROJECT_FACTS} {fid}")

    def escaped(self, commit: str, reason: str) -> list[Path]:
        """Charge a defect that a later root cause found to each worker whose task made commit."""
        if len(commit) < 7:
            self.fail("give at least 7 characters of the commit")
        charged = []
        with locked(self.state):
            for path in self.worker_files(alumni=True):
                person = Personnel.load(path)
                hits = [e for e in person.log
                        if any(h.startswith(commit) or commit.startswith(h) for h in task_commits(e))]
                for entry in hits:
                    entry.setdefault("metrics", {})["escaped"] = [1, 1]
                    entry["escaped_reason"] = reason
                if hits:
                    person.save(path)
                    charged.append(path)
        if not charged:
            self.fail(f"no binc task recorded the commit {commit}")
        return charged

    def remap(self, map_file: Path) -> tuple[list[Path], int]:
        """Link each task record of an old commit in a fold map to its new commit. Return the changed files and records.

        A record matches an old hash when its commit has 7 or more characters and starts the old hash. The record
        keeps its recorded value in folded_from, so escaped finds it with the new hash and with the old one.
        """
        data = json.loads(map_file.read_text())
        mapping = data.get("map") if isinstance(data, dict) else None
        if not isinstance(mapping, dict):
            raise ValueError(f"{map_file} has no map of old hashes to new hashes")
        changed, count = [], 0
        with locked(self.state):
            for path in self.worker_files(alumni=True):
                person = Personnel.load(path)
                hits = 0
                for entry in person.log:
                    recorded = str(entry.get("commit") or "")
                    new = next((new for old, new in mapping.items() if old.startswith(recorded)), None) \
                        if len(recorded) >= 7 else None
                    if new is not None:
                        entry.setdefault("folded_from", []).append(recorded)
                        entry["commit"] = new
                        hits += 1
                if hits:
                    person.save(path)
                    changed.append(path)
                    count += hits
        return changed, count

    def move_logs(self) -> list[Path]:
        """Move the log of each personnel file of the old form, alumni included, to its log file. Return those files."""
        changed = []
        with locked(self.state):
            for path in self.worker_files(alumni=True):
                if "```jsonl\n" in path.read_text():
                    Personnel.load(path).save(path)
                    changed.append(path)
        return changed

    def compact_logs(self, dry_run: bool = False) -> tuple[int, int]:
        """Replace the task records of each old period with one summary record for each worker, alumni included.

        An old period ended more than LESSON_PERIODS periods before the last ended period. The lessons read
        none of its records. Return the count of the records that became summaries, and the count of workers.
        With dry_run, write no file.
        """
        old = (self.current_period() or {}).get("ended", [])[:-(LESSON_PERIODS + 1)]
        records = workers = 0
        if not old:
            return records, workers
        with locked(self.state):
            for path in self.worker_files(alumni=True):
                person = Personnel.load(path)
                groups: dict[str, list[dict]] = {}
                for entry in person.log:
                    if entry.get("period") in old and not entry.get("summary"):
                        groups.setdefault(entry["period"], []).append(entry)
                if not groups:
                    continue
                log = []
                for entry in person.log:
                    group = None if entry.get("summary") else groups.get(entry.get("period"))
                    if group is None:
                        log.append(entry)
                    elif entry is group[-1]:
                        try:
                            log.append(summary_record(entry["period"], group))
                        except ValueError as error:
                            self.fail(f"cannot compact {path}: {error}. Fix the record, then run binc hr compact-logs")
                person.log = log
                records += sum(len(group) for group in groups.values())
                workers += 1
                if not dry_run:
                    person.save(path)
        return records, workers

    def tokens(self, run_folder: Path) -> dict:
        """Return the token use and the wall time (wall_s) of each agent label in a finished workflow run."""
        journal = run_folder / "journal.jsonl"
        if not journal.is_file():
            self.fail(f"no journal.jsonl in {run_folder}")
        runs: dict[str, list[dict]] = {}
        for line in journal.read_text().splitlines():
            record = json.loads(line)
            if record.get("type") != "started":
                continue
            usage = sum_transcript_usage(run_folder / f"agent-{record['agentId']}.jsonl")
            if usage is None:
                continue
            runs.setdefault(record["label"], []).append(usage)
        return {label: sum_usage(label_runs) for label, label_runs in runs.items()}

    def review(self, role: str, period_name: str | None) -> list[str]:
        """Judge each worker of role on its KPIs, rebuild the role's lessons, and return the report lines."""
        if role not in self.roles:
            self.fail(f"unknown role {role!r}")
        if period_name is None:
            period = self.current_period()
            period_name = period["name"] if period else None
        lines = []
        for path in self.worker_files(role):
            person = Personnel.load(path)
            tasks = [e for e in person.log if period_name is None or e.get("period") == period_name]
            for kpi in self.roles[role]["kpis"]:
                lines.append(self.judge(path, tasks, kpi))
            for task in tasks:
                for tokens in token_runs(task):
                    spent = ", ".join(f"{key} {tokens.get(key, 0)}" for key in TOKEN_KEYS)
                    lines.append(f"  tokens {path} {task['recorded_timestamp']}: {spent}, "
                                 f"model {tokens.get('model')}, wall_s {tokens.get('wall_s', 0)}")
        self.rebuild_lessons(role)
        return lines

    def roster(self, alumni: bool = False) -> list[str]:
        """Return the roster lines: each department, the office first, and under it each worker.

        A worker's line gives its strikes and KPI states in the latest period, and
        ends with bound when it has a binding. With alumni, add each alumnus and its status.
        """
        period = self.current_period()
        period_name = period["name"] if period else None
        bound = {binding["worker"] for binding in load_bindings(self.state)}
        order = ["office", *dict.fromkeys(role["department"] for role in self.roles.values())]
        people = [(path, Personnel.load(path)) for path in self.worker_files()]
        people.sort(key=lambda item: order.index(item[1].department) if item[1].department in order else len(order))
        lines = []
        department = None
        for path, person in people:
            if person.department != department:
                department = person.department
                lines.append(department)
            tasks = [entry for entry in person.log if period_name is None or entry.get("period") == period_name]
            count = sum(entry["tasks"] if entry.get("summary") else 1 for entry in person.log)
            fields = [f"  {person.role.upper()} {person.name}", f"hired {person.hired}", f"tasks {count}",
                      f"last {person.log[-1]['recorded_timestamp'][:10] if person.log else '-'}",
                      f"time {person.wall_s} s", f"strikes {sum(len(entry.get('strikes') or []) for entry in tasks)}"]
            for kpi in self.roles.get(person.role, {}).get("kpis", []):
                verdict = self.judge(path, tasks, kpi)
                state = "NOT JUDGED" if verdict.startswith("NOT JUDGED") else verdict.split()[0]
                fields.append(f"{kpi['metric']} {state}")
            lines.append("  ".join(fields + (["bound"] if str(path) in bound else [])))
        if alumni:
            lines.append("alumni")
            folder = self.state / "alumni"
            for path in sorted(folder.glob("*.md")) if folder.is_dir() else []:
                person = Personnel.load(path)
                lines.append(f"  {person.role.upper()} {person.name}  {person.status}")
        return lines

    def review_all(self, period_name: str | None) -> list[str]:
        """Review each role that has a task in the period, in the order of roles.json."""
        if period_name is None:
            period = self.current_period()
            period_name = period["name"] if period else None
        lines = []
        for role in self.roles:
            if any(period_name is None or entry.get("period") == period_name
                   for path in self.worker_files(role, alumni=True) for entry in Personnel.load(path).log):
                lines += self.review(role, period_name)
        return lines

    def judge(self, path: Path, tasks: list[dict], kpi: dict) -> str:
        """Judge one KPI over the last `window` tasks that carry its metric.

        A metric given as [hits, total] is a share: the hits over the totals. A
        share with a total of 0 is no evidence, so its task takes no place in the
        window. A metric given as one number is a count: the mean over the tasks.
        A summary record of an old period is not a task, so it takes no place in the window.
        """
        metric, window = kpi["metric"], kpi["window"]
        values = [t["metrics"][metric] for t in tasks if metric in t.get("metrics", {}) and not t.get("summary")]
        values = [v for v in values if not (isinstance(v, list) and v[1] == 0)][-window:]
        if len(values) < window:
            return f"NOT JUDGED {path} {metric}: {len(values)} of {window} tasks"
        if isinstance(values[0], list):
            total = sum(v[1] for v in values)
            value = sum(v[0] for v in values) / total
        else:
            value = sum(values) / len(values)
        passed = value <= kpi["threshold"] if kpi["op"] == "<=" else value >= kpi["threshold"]
        return f"{'PASS' if passed else 'FAIL'} {path} {metric} {value:.2f} {kpi['op']} {kpi['threshold']}"

    def rebuild_lessons(self, role: str) -> None:
        """Keep the newest-supported lessons of the role.

        A lesson's support is the last report that gave it. A lesson leaves when
        no report gives it for LESSON_PERIODS ended periods. A task in a period
        where its worker failed a KPI supports no lesson. A dropped lesson, or a
        near-duplicate of one, never comes back.
        """
        ended = (self.current_period() or {}).get("ended", [])
        lessons: dict[str, dict] = {}
        for path in self.worker_files(role, alumni=True):
            person = Personnel.load(path)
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
        dropped = self.dropped_texts(role)
        dropped_words = [lesson_words(text) for text in dropped]
        # A near-duplicate joins the newer lesson that HR kept, which keeps its text, date, and name.
        kept: list[tuple[str, dict, tuple[set[str], set[str]]]] = []
        for text, lesson in current:
            words = lesson_words(text)
            if text in dropped or any(near_duplicate(words, other) for other in dropped_words):
                continue
            for _, kept_lesson, kept_words in kept:
                if near_duplicate(words, kept_words):
                    kept_lesson["count"] += lesson["count"]
                    break
            else:
                kept.append((text, lesson, words))
        bullets = [f"- {text} (last supported {l['last'][0][:10]} by {l['name']}, {l['count']} reports)"
                   for text, l, _ in kept[:LESSONS_LIMIT]]
        path = self.lessons_path(role)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"# Lessons for the {role} role\n\nHR rebuilds this file at each review. The most "
                        f"recently supported come first. A lesson leaves after {LESSON_PERIODS} periods "
                        "with no report that gives it.\n\n" + "\n".join(bullets) + "\n")

    def drop_lessons(self, role: str, numbers: list[int]) -> int:
        """Add the text of each numbered bullet of the role's lessons to its dropped lessons, and rebuild the lessons.

        The bullets count from 1. A number that is not a bullet drops nothing. Return the count of dropped lessons.
        """
        if role not in self.roles:
            self.fail(f"unknown role {role!r}")
        path = self.lessons_path(role)
        bullets = [line for line in path.read_text().splitlines() if line.startswith("- ")] if path.is_file() else []
        wrong = [str(number) for number in numbers if not 1 <= number <= len(bullets)]
        if wrong:
            self.fail(f"{role} has {len(bullets)} lessons, so {', '.join(wrong)} names no lesson. Nothing is dropped")
        texts = [bullets[number - 1][2:].rsplit(" (last supported ", 1)[0] for number in dict.fromkeys(numbers)]
        dropped = self.dropped_path(role)
        if not dropped.is_file():
            dropped.write_text(f"# Dropped lessons for the {role} role\n\nHR never keeps a lesson with one of "
                               "these texts, or a near-duplicate of one. You can add or delete a bullet.\n\n")
        with dropped.open("a") as out:
            out.write("".join(f"- {text}\n" for text in texts))
        self.rebuild_lessons(role)
        return len(texts)

    def fire(self, worker: str, tree: Path | None = None, reason: str | None = None) -> Path:
        """Move worker's file and log file to alumni/, and drop its binding. The status keeps the reason.

        With tree, it first writes the status and the diff of the worker's bound
        paths in that tree to handoffs/fired/, for the replacement to sort.
        """
        binding = next((b for b in load_bindings(self.state) if b["worker"] == worker), None)
        if tree is not None and binding:
            self.save_partial_work(worker, tree, binding["paths"])
        with locked(self.state):
            path, person = self.read_worker(worker)
            person.status = f"fired {now_timestamp()[:10]}" + (f": {reason}" if reason else "")
            target = self.state / "alumni" / path.name
            target.parent.mkdir(parents=True, exist_ok=True)
            person.save(target)
            path.unlink()
            Personnel.log_path(path).unlink(missing_ok=True)
            save_bindings(self.state, [b for b in load_bindings(self.state) if b["worker"] != worker])
        return target

    def reset(self, worker: str, tree: Path | None = None) -> None:
        """Prepare worker for a new agent: drop its binding, and clear its strikes. It keeps its file.

        With tree, it first writes the status and the diff of the worker's bound
        paths in that tree to handoffs/reset/, for the new agent to sort. A
        worker with no binding has no bound paths, so it prints that no handoff
        was saved.
        """
        self.read_worker(worker)
        binding = next((b for b in load_bindings(self.state) if b["worker"] == worker), None)
        if tree is not None and binding:
            self.save_partial_work(worker, tree, binding["paths"], folder="reset")
        elif tree is not None:
            print(f"no binding: no handoff saved for {worker}")
        with locked(self.state):
            save_bindings(self.state, [b for b in load_bindings(self.state) if b["worker"] != worker])
        if self.params.session is not None or (self.state / "ledger" / "current").is_file():
            append_ledger(self.state, self.ledger_path().stem, {"event": "WorkerReset", "worker": worker})

    def restaff(self, role: str | None = None, department: str | None = None, chief_engineer: bool = False,
                yes: bool = False) -> list[Path]:
        """Fire each worker of the project, of one department, or of one role, and return the alumni files.

        Without yes, print each personnel file that it would fire, and exit 1. It
        refuses while a selected worker's binding is unclaimed, or while its agent's
        last start or stop in the session's ledger is a start.
        """
        if role is not None and role not in self.roles:
            self.fail(f"unknown role {role!r}. Roles: {', '.join(self.roles)}")
        workers = [path for path in self.worker_files(role)
                   if (department is None or path.parent.name == department)
                   and (chief_engineer or not path.name.startswith("CHIEF-ENGINEER-"))]
        has_ledger = self.params.session is not None or (self.state / "ledger" / "current").is_file()
        live = [binding["worker"] for binding in load_bindings(self.state)
                if Path(binding["worker"]) in workers
                and (binding["agent_id"] is None or (has_ledger and self.running(binding["agent_id"])))]
        if live:
            self.fail(f"these bound workers can still run: {', '.join(live)}. Stop each one first")
        if not yes:
            for path in workers:
                print(path)
            self.fail(f"restaff fires the {len(workers)} workers above. Run it again with --yes")
        return [self.fire(str(path), reason="restaff") for path in workers]

    def save_partial_work(self, worker: str, tree: Path, globs: list[str], folder: str = "fired") -> Path:
        """Write the status and diff of the bound paths in tree to handoffs/<folder>/, and return the handoff path."""
        def git(*args: str) -> str:
            return subprocess.run(["git", "-C", str(tree), *args], capture_output=True, text=True).stdout

        root = Path(git("rev-parse", "--show-toplevel").strip() or tree)
        # git pathspecs take the same ** globs as the binding, relative to the tree's root.
        specs = [f":(glob){g}" for g in globs if not g.startswith("/")]
        handoff = self.state / "handoffs" / folder / Path(worker).name
        handoff.parent.mkdir(parents=True, exist_ok=True)
        handoff.write_text(f"# Partial work of {Path(worker).stem}\n\nTree: {root}\n\n"
                           "Sort each changed file: adopt it, fix it, or revert it.\n\n"
                           f"## Status\n\n```text\n{git('status', '--short', '--', *specs)}```\n\n"
                           f"## Diff\n\n```diff\n{git('diff', 'HEAD', '--', *specs)}```\n")
        print(handoff)
        return handoff

    def watch(self, follow: bool) -> None:
        """Print a line of Watcher for each event in the ledger. With follow, wait for more."""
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

    def strikes(self, worker: str) -> int:
        """Return the count of worker's strikes in the period, as the watch counts them in the session's ledger."""
        watcher = Watcher()
        for record in self.read_ledger():
            watcher.feed(record)
        return watcher.events.get(worker, 0)

    def correction(self, worker: str, kind: str) -> list[str]:
        """Return the numbered correction for worker's strike of kind, from the session's ledger.

        The kind unsafe-data answers a NOTICE, so it is valid with no strike.
        """
        count = self.strikes(worker)
        if count == 0 and kind != "unsafe-data":
            self.fail(f"the watch shows no strike for {worker}")
        if count >= STRIKE_LIMIT:
            self.fail(f"{worker} has a RESET. Reset it.")
        return format_message("CORRECTION", {"strike": f"{count} of {STRIKE_LIMIT}", "kind": kind,
                                             "do": CORRECTIONS[kind],
                                             "next": f"Strike {STRIKE_LIMIT} in this period is a reset: a new agent "
                                                     "continues your task from a handoff file."})

    def forgive(self, worker: str) -> int:
        """Take back one strike of worker with a StrikeForgiven ledger line. Return the new count."""
        count = self.strikes(worker)
        if count == 0:
            self.fail(f"the watch shows no strike for {worker}")
        append_ledger(self.state, self.ledger_path().stem, {"event": "StrikeForgiven", "worker": worker})
        return count - 1

    def message(self, kind: str, pairs: list[str]) -> list[str]:
        """Return the lines of a message of kind, with a field for each `key=value` of pairs."""
        fields = {}
        for pair in pairs:
            key, separator, value = pair.partition("=")
            if not separator:
                self.fail(f"{pair!r} is not key=value")
            if key in fields:
                self.fail(f"{key} is given twice")
            fields[key] = value
        try:
            return format_message(kind, fields)
        except ValueError as error:
            self.fail(str(error))

    def read_message(self, source: str) -> tuple[str, dict]:
        """Return the type and the fields of the message in a file, or on stdin for `-`."""
        try:
            text = sys.stdin.read() if source == "-" else Path(source).read_text()
        except OSError as error:
            self.fail(f"cannot read {source}: {error.strerror}")
        except UnicodeDecodeError:
            self.fail(f"{source} is not UTF-8 text")
        try:
            return parse_message(text)
        except ValueError as error:
            self.fail(str(error))

    def send(self, worker: str, source: str) -> Path:
        """Add the message in a file, or on stdin for `-`, to the inbox of a bound worker. Return the inbox.

        The inbox gets the message as format_message writes it, never the
        other text of the source: the hook gives the inbox to the worker.
        """
        message = "\n".join(format_message(*self.read_message(source))) + "\n"
        inbox = self.state / "inbox" / Path(worker).name
        with locked(self.state):
            if not any(binding["worker"] == worker for binding in load_bindings(self.state)):
                self.fail(f"{worker} has no binding, so it has no inbox")
            text = (inbox.read_text() + "\n" if inbox.is_file() else "") + message
            if len(text) > INBOX_CHARS:
                self.fail(f"the inbox of {worker} would hold {len(text)} characters, more than {INBOX_CHARS}")
            inbox.parent.mkdir(parents=True, exist_ok=True)
            inbox.write_text(text)
        return inbox


class Watcher:
    """Turn ledger lines into STRIKE, RESET, NOTICE, BREACH, and DELIVERED lines.

    An edit outside the scope, and a repeat-fail, stalled, or unsafe event, is a
    strike: a STRIKE line while the worker has fewer than STRIKE_LIMIT in a period,
    and a RESET line from then on. The first unsafe_data line of a worker in a
    period is a NOTICE, and each later one is an unsafe strike. A weakened test is a
    BREACH at once. NOTICE, BREACH, and DELIVERED count no strike.
    A stall needs two signals: STALLED_CALLS calls with no file change inside
    STALLED_WINDOW_S, and fewer than STALLED_DISTINCT different calls among them.
    An agent type in STALL_EXEMPT does not stall.
    """

    def __init__(self) -> None:
        self.events: dict[str, int] = {}
        self.fail_row: dict[str, tuple[str, int]] = {}
        # Each call with no file change since the last one that changed a file: its time and its call ID.
        self.idle_calls: dict[str, list[tuple[float | None, str | None]]] = {}
        self.noticed: set[str] = set()

    def feed(self, record: dict) -> list[str]:
        event = record.get("event")
        if event in ("PeriodStart", "PeriodEnd"):
            self.events.clear()
            self.fail_row.clear()
            self.idle_calls.clear()
            self.noticed.clear()
            return []
        worker = record.get("worker")
        if not worker:
            return []
        if event == "InboxDelivered":
            return [f"DELIVERED {worker} inbox {record.get('chars')} characters"]
        if event == "StrikeForgiven":
            self.events[worker] = max(self.events.get(worker, 0) - 1, 0)
            return []
        if event == "WorkerReset":
            for table in (self.events, self.fail_row, self.idle_calls):
                table.pop(worker, None)
            self.noticed.discard(worker)
            return []
        out = []
        if record.get("outside"):
            out.append(self.strike(worker, "scope", ", ".join(record["outside"])))
        if record.get("tests"):
            out.append(f"BREACH {worker} tests {', '.join(record['tests'])}")
        if record.get("unsafe"):
            out.append(self.strike(worker, "unsafe", ", ".join(record["unsafe"])))
        if record.get("unsafe_data"):
            labels = ", ".join(record["unsafe_data"])
            if worker in self.noticed:
                out.append(self.strike(worker, "unsafe", labels))
            else:
                self.noticed.add(worker)
                out.append(f"NOTICE {worker} unsafe-data {labels}")
        if event not in ("PostToolUse", "PostToolUseFailure"):
            return out
        if record.get("paths"):
            self.idle_calls[worker] = []
            self.fail_row.pop(worker, None)
        elif record.get("agent_type") not in STALL_EXEMPT:
            stalled = self.idle(worker, record)
            if stalled:
                out.append(stalled)
        if event == "PostToolUseFailure":
            command = record.get("command", "")
            last, count = self.fail_row.get(worker, ("", 0))
            count = count + 1 if command == last else 1
            self.fail_row[worker] = (command, count)
            if count >= REPEAT_FAIL_COUNT:
                self.fail_row.pop(worker)
                out.append(self.strike(worker, "repeat-fail", command))
        return out

    def idle(self, worker: str, record: dict) -> str | None:
        """Count one call with no file change. Return the stalled line when both signals agree."""
        when = parse_timestamp(record["event_timestamp"]).timestamp() if record.get("event_timestamp") else None
        calls = self.idle_calls.setdefault(worker, [])
        calls.append((when, record.get("call")))
        if when is not None:
            # A record with no time counts, and drops nothing.
            calls[:] = [(t, c) for t, c in calls if t is None or when - t <= STALLED_WINDOW_S]
        if len(calls) < STALLED_CALLS:
            return None
        different = len({c for _, c in calls})
        if different >= STALLED_DISTINCT:
            # Many different calls are work, not a loop. The next call tests the newest STALLED_CALLS.
            calls.pop(0)
            return None
        calls.clear()
        return self.strike(worker, "stalled", f"{STALLED_CALLS} tool calls with no file change in "
                                              f"{STALLED_WINDOW_S // 60} minutes, {different} different")

    def strike(self, worker: str, kind: str, detail: str) -> str:
        self.events[worker] = self.events.get(worker, 0) + 1
        return f"{'STRIKE' if self.events[worker] < STRIKE_LIMIT else 'RESET'} {worker} {kind} {detail}"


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
    bind.add_argument("--tree", type=Path,
                      help="The root folder of the worker's git worktree. The relative globs match there. "
                           "Default: the worktree of the agent's working folder.")
    bound = commands.add_parser("bound", help="Wait until an agent claims the worker's binding.")
    bound.add_argument("worker", help="The worker's personnel file path.")
    bound.add_argument("--timeout-s", type=float, default=60.0, help="Seconds to wait. Default: 60.")
    period = commands.add_parser("period", help="Start or end a performance period.")
    period.add_argument("action", choices=("start", "end"), help="start or end.")
    period.add_argument("name", nargs="?", help="The period's name, for start.")
    report = commands.add_parser("report", help="Add a task's performance report to a worker's log.")
    report.add_argument("worker", help="The worker's personnel file path.")
    report.add_argument("json", help="{did, learned, blockers, past_plan, facts, metrics, tokens, commit, agent_id, "
                                     "strikes} as JSON, or - for stdin. A machinist report needs past_plan.")
    tokens = commands.add_parser("tokens", help="Print the token use and wall time of each agent in a workflow run.")
    tokens.add_argument("run_folder", type=Path, help="The workflow run folder, with journal.jsonl.")
    review = commands.add_parser("review", help="Judge the workers of a role, or of each role that worked, on KPIs.")
    review.add_argument("role", nargs="?",
                        help="A role key from roles.json. Default: each role with a task in the period.")
    review.add_argument("--period", help="The period to judge. Default: the latest period.")
    chief = commands.add_parser("chief-engineer", help="Print the Chief Engineer's file. Names it on first use.")
    chief.add_argument("--theme", help="The theme key. Its names list gives the generic names of later hires.")
    escaped = commands.add_parser("escaped", help="Charge a defect found later to the workers of a commit.")
    escaped.add_argument("commit", help="The commit that brought in the defect, at least 7 characters.")
    escaped.add_argument("--reason", required=True, help="The root cause, in one line.")
    remap = commands.add_parser("remap", help="Link the task records to the new commits after binc qc cleanup.")
    remap.add_argument("map_file", type=Path, help="The map file that binc qc cleanup wrote.")
    commands.add_parser("move-logs", help="Move the performance log of each old personnel file to its log file.")
    compact = commands.add_parser("compact-logs", help="Replace the task records of each period that ended more "
                                                       f"than {LESSON_PERIODS} periods ago with summary records.")
    compact.add_argument("--dry-run", action="store_true", help="Print the counts, and change no file.")
    drop = commands.add_parser("drop-lesson", help="Drop lessons of a role for good, and rebuild its lessons.")
    drop.add_argument("role", help="A role key from roles.json.")
    drop.add_argument("numbers", type=int, nargs="+", help="The number of a bullet of the lessons file, from 1.")
    fire = commands.add_parser("fire", help="Fire a worker: move its file and log file to alumni/.")
    fire.add_argument("worker", help="The worker's personnel file path.")
    fire.add_argument("--tree", type=Path, help="The worker's tree. Saves its partial work to handoffs/fired/.")
    fire.add_argument("--reason", help="Why the worker leaves, such as the BREACH or FAIL line. Kept in the status.")
    roster = commands.add_parser("roster", help="Print each worker by department, with its strikes and KPI states.")
    roster.add_argument("--alumni", action="store_true", help="Also print each alumnus and its status.")
    restaff = commands.add_parser("restaff", help="Fire a team. Without --yes, print the workers and exit 1.")
    team = restaff.add_mutually_exclusive_group()
    team.add_argument("--role", help="Fire only the workers of this role.")
    team.add_argument("--department", help="Fire only the workers of this department.")
    restaff.add_argument("--chief-engineer", action="store_true", help="Fire the Chief Engineer too.")
    restaff.add_argument("--yes", action="store_true", help="Fire the workers. Run it only after the Client confirms.")
    directive = commands.add_parser("directive", help="Add a project directive for a role. Prints the changed files.")
    directive.add_argument("role", help="A role key from roles.json.")
    directive.add_argument("text", help=f"The directive: one line of at most {DIRECTIVE_CHARS} characters.")
    correction = commands.add_parser("correction", help="Print the numbered correction for a STRIKE or a NOTICE.")
    correction.add_argument("worker", help="The worker's personnel file path, as the line gives it.")
    correction.add_argument("kind", choices=tuple(CORRECTIONS), help="The kind: the third word of the line.")
    forgive = commands.add_parser("forgive", help="Take back one strike of a worker. Prints its strikes.")
    forgive.add_argument("worker", help="The worker's personnel file path, as the STRIKE line gives it.")
    reset = commands.add_parser("reset", help="Reset a worker for a new agent: drop its binding and clear its strikes.")
    reset.add_argument("worker", help="The worker's personnel file path, as the RESET line gives it.")
    reset.add_argument("--tree", type=Path, help="The worker's tree. Saves its partial work to handoffs/reset/.")
    message = commands.add_parser("message", help="Print a message of policy.md, or check one with --check.")
    message.add_argument("type", nargs="?", help="The message type, such as DONE.")
    message.add_argument("fields", nargs="*", metavar="key=value", help="One field of the message.")
    message.add_argument("--check", metavar="FILE",
                         help="Read a message from FILE, or stdin for -, and print its type and fields as JSON.")
    send = commands.add_parser("send", help="Add a message to the inbox of a bound worker. Prints the inbox path.")
    send.add_argument("worker", help="The worker's personnel file path.")
    send.add_argument("file", help="The file that holds the message, or - for stdin.")
    watch = commands.add_parser("watch", help="Print a STRIKE, RESET, NOTICE, BREACH, or DELIVERED line for each "
                                              "event in the ledger.")
    watch.add_argument("--once", action="store_true", help="Read the ledger once and exit.")
    restart = commands.add_parser("restart", help="Count a restart of a stage. Exits 1 after the cap.")
    restart.add_argument("stage", help="The stage, as stage-<N>.")
    restart.add_argument("--reset", action="store_true", help="Set the count to 0, after the Client says to continue.")
    args = parser.parse_args()
    if args.selftest:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import hr_test
        hr_test.selftest()
        return
    if args.command is None:
        parser.error("give a command, or --selftest")
    if args.command == "period" and args.action == "start" and not args.name:
        parser.error("period start needs a name")
    if args.command == "message" and (args.type is None) == (args.check is None):
        parser.error("message needs a type, or --check, and not both")
    hr = Hr(HrParams(session=args.session))
    if args.command == "hire":
        print(hr.hire(args.role))
    elif args.command == "bind":
        hr.bind(args.worker, args.agent_type, args.paths, args.allow_test_changes, args.tree)
    elif args.command == "bound":
        print(hr.bound(args.worker, args.timeout_s))
    elif args.command in ("period", "compact-logs"):
        counts = hr.period(args.action, args.name) if args.command == "period" else hr.compact_logs(args.dry_run)
        if counts:
            print(f"compacted {counts[0]} records of {counts[1]} workers")
        if args.command == "period" and args.action == "end":
            print(f"next: binc finance payroll --period {shlex.quote(hr.current_period()['name'])}")
    elif args.command == "drop-lesson":
        print(f"dropped {hr.drop_lessons(args.role, args.numbers)} lessons of {args.role}")
    elif args.command == "report":
        hr.report(args.worker, args.json)
    elif args.command == "tokens":
        print(json.dumps(hr.tokens(args.run_folder), indent=2))
    elif args.command == "review":
        lines = hr.review(args.role, args.period) if args.role else hr.review_all(args.period)
        print("\n".join(lines))
    elif args.command == "escaped":
        print("\n".join(str(path) for path in hr.escaped(args.commit, args.reason)))
    elif args.command == "remap":
        try:
            changed, count = hr.remap(args.map_file)
        except (OSError, ValueError) as error:
            hr.fail(f"cannot remap with {args.map_file}: {error}")
        print("\n".join([*(str(path) for path in changed), f"remapped {count} task records in {len(changed)} files"]))
    elif args.command == "move-logs":
        changed = hr.move_logs()
        print("\n".join([*(str(path) for path in changed), f"moved the logs of {len(changed)} files"]))
    elif args.command == "chief-engineer":
        print(hr.chief_engineer(args.theme))
    elif args.command == "fire":
        print(hr.fire(args.worker, args.tree, args.reason))
    elif args.command == "roster":
        print("\n".join(hr.roster(args.alumni)))
    elif args.command == "restaff":
        for path in hr.restaff(args.role, args.department, args.chief_engineer, args.yes):
            print(path)
    elif args.command == "directive":
        print("\n".join(str(path) for path in hr.directive(args.role, args.text)))
    elif args.command == "correction":
        print("\n".join(hr.correction(args.worker, args.kind)))
    elif args.command == "forgive":
        print(f"strikes of {args.worker}: {hr.forgive(args.worker)} of {STRIKE_LIMIT}")
    elif args.command == "reset":
        hr.reset(args.worker, args.tree)
    elif args.command == "message" and args.check:
        kind, fields = hr.read_message(args.check)
        print(json.dumps({"type": kind, "fields": fields}))
    elif args.command == "message":
        print("\n".join(hr.message(args.type, args.fields)))
    elif args.command == "send":
        print(hr.send(args.worker, args.file))
    elif args.command == "watch":
        hr.watch(follow=not args.once)
    elif args.command == "restart":
        hr.restart(args.stage, args.reset)


if __name__ == "__main__":
    main()
