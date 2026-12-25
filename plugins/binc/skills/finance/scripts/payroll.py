"""binc Finance payroll: the report of the tokens, the cost, and the wall time of a period, by department, role, and
model.

Finance.payroll in finance.py gives the report, and binc finance payroll prints it.
"""

from __future__ import annotations

import sys
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Mapping

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "skills" / "hr" / "scripts"))
import hr  # noqa: E402

if TYPE_CHECKING:
    from finance import Finance

# The count of bar blocks of the row with the highest cost in the payroll report.
PAYROLL_BAR = 14
# The singular and the plural label of each role whose label is longer than 15 characters, or has another plural.
PAYROLL_LABELS = {"chief-inspector": ("Chief Insp.", "Chief Insp."), "foreman": ("Foreman", "Foremen"),
                  "project-manager": ("Project Mgr.", "Project Mgrs."),
                  "process-engineer": ("Process Eng.", "Process Eng.")}
# Basic ANSI codes only, so the theme of the terminal sets each shade. The key is the first word of a model label.
PAYROLL_COLOURS = {"Fable": 35, "Opus": 33, "Sonnet": 34, "Haiku": 32}
BOLD, DIM = 1, 2
# The sums of each row: the token counts and the wall time in seconds.
RUN_KEYS = (*hr.TOKEN_KEYS, "wall_s")


def model_label(model: str) -> str:
    """Return the words of a model ID with a capital first letter, then its version: Haiku 4.5.

    The part claude and each part of more than two digits go. An ID that leaves no part stays as it is.
    """
    parts = [part for part in model.split("-")
             if part and part != "claude" and not (part.isdigit() and len(part) > 2)]
    words = " ".join(part[:1].upper() + part[1:] for part in parts if not part.isdigit())
    version = ".".join(part for part in parts if part.isdigit())
    return " ".join(text for text in (words, version) if text) or model


def use_colour(mode: str, terminal: bool, environ: Mapping[str, str]) -> bool:
    """Return whether the report gets colour: always, or auto on a terminal with no NO_COLOR or an empty one."""
    return mode == "always" or (mode == "auto" and terminal and not environ.get("NO_COLOR"))


def paint(text: str, *codes: int) -> str:
    """Return text between the ANSI codes and the reset code. With no code, return text."""
    return f"\033[{';'.join(map(str, codes))}m{text}\033[0m" if codes else text


def add_tokens(sums: dict, run: dict) -> None:
    """Add each count of RUN_KEYS in run to sums. A missing count or a count of None adds 0."""
    for name in RUN_KEYS:
        sums[name] += run.get(name) or 0


def time_text(seconds: int) -> str:
    """Return a wall time as - for 0, 45s below one minute, 12m30s below one hour, and 2h05m from one hour up."""
    if not seconds:
        return "-"
    if seconds < 60:
        return f"{seconds}s"
    if seconds < 3600:
        return f"{seconds // 60}m{seconds % 60:02d}s"
    return f"{seconds // 3600}h{seconds % 3600 // 60:02d}m"


class Payroll:
    def __init__(self, finance: Finance) -> None:
        self.finance = finance
        self.state = finance.params.state

    def session_ledgers(self) -> dict[str, list[dict]]:
        """Return the lines of each session's ledger in the state folder, by session ID in name order."""
        return {path.stem: hr.Hr(hr.HrParams(state=self.state, session=path.stem)).read_ledger()
                for path in sorted((self.state / "ledger").glob("*.jsonl"))}

    def ledger_lines(self) -> list[dict]:
        """Return the lines of each session's ledger in the state folder, in time order."""
        lines = [line for session_lines in self.session_ledgers().values() for line in session_lines]
        return sorted(lines, key=lambda line: hr.parse_timestamp(line["event_timestamp"]))

    def windows(self, periods: list[str] | None) -> list[tuple[datetime | None, datetime | None]]:
        """Return a time window for each PeriodStart line of periods in the ledgers, to the next end of its period.

        A start with no later end gives a window with no end. With periods of None, one window with no bounds.
        """
        if periods is None:
            return [(None, None)]
        lines = self.ledger_lines()
        windows = []
        for number, line in enumerate(lines):
            if line.get("event") != "PeriodStart" or line.get("period") not in periods:
                continue
            end = next((later["event_timestamp"] for later in lines[number + 1:]
                        if later.get("event") == "PeriodEnd" and later.get("period") == line["period"]), None)
            windows.append((hr.parse_timestamp(line["event_timestamp"]), hr.parse_timestamp(end) if end else None))
        return windows

    def role_labels(self, role: str) -> tuple[str, str]:
        """Return the singular and the plural label of a role in the payroll report: Tech Lead and Tech Leads."""
        singular = " ".join(word.capitalize() for word in role.split("-"))
        return PAYROLL_LABELS.get(role, (singular, singular + "s"))

    def report(self, periods: list[str] | None, colour: bool = False, split: bool = False) -> list[str]:
        """Return the lines of the payroll report: the tokens, the cost, and the wall time of each role and model, by
        department.

        OFFICE holds the SessionUsage lines of the windows of periods, or the transcript of a session with no such
        line in a window, and UNRECORDED the SubagentStop tokens and time less the task record ones, per agent type
        and model. colour adds ANSI codes. split adds the four token counts.
        """
        roles = self.finance.roles
        periods = self.finance.default_periods(periods)
        windows = self.windows(periods)
        ledger = self.ledger_lines()

        def within(line: dict, start: datetime | None, end: datetime | None) -> bool:
            return ((start is None or hr.parse_timestamp(line["event_timestamp"]) > start)
                    and (end is None or hr.parse_timestamp(line["event_timestamp"]) <= end))

        counted = [line for line in ledger if any(within(line, start, end) for start, end in windows)]
        blocks: dict[str, dict[tuple[str, str], dict]] = {}

        def row_of(block: str, key: tuple[str, str], labels: tuple[str, str]) -> dict:
            return blocks.setdefault(block, {}).setdefault(key, {
                "labels": labels, "model": key[1], "workers": set(), **dict.fromkeys(RUN_KEYS, 0)})

        def add_office(run: dict, chief: Path | None) -> None:
            row = row_of("OFFICE", ("chief-engineer", run.get("model") or "-"), ("Chief Engineer",) * 2)
            if chief is not None:
                row["workers"].add(chief.stem.removeprefix("CHIEF-ENGINEER-"))
            add_tokens(row, run)

        recorded: dict[tuple[str, str], dict] = {}
        for person, run in self.finance.record_runs(periods):
            key = (person.role, run.get("model") or "-")
            row = recorded[key] = row_of(roles[person.role]["department"].upper(), key,
                                         self.role_labels(person.role))
            row["workers"].add(person.name)
            add_tokens(row, run)
        stopped: dict[tuple[str, str], dict] = {}
        for line in counted:
            if line.get("event") == hr.SESSION_USAGE:
                for run in line["tokens"]:
                    add_office(run, Path(line["worker"]))
            elif line.get("event") == "SubagentStop" and line.get("tokens"):
                sums = stopped.setdefault((line.get("agent_type") or "-", line["tokens"].get("model") or "-"),
                                          dict.fromkeys(RUN_KEYS, 0))
                add_tokens(sums, line["tokens"])
        # A window of a session with ledger lines and no SessionUsage line takes the transcript of the session.
        chief = hr.chief_engineer_file(self.state)
        session_notes = []
        for session, session_lines in self.session_ledgers().items():
            transcript_windows = []
            for start, end in windows:
                events = {line.get("event") for line in session_lines if within(line, start, end)}
                if events and hr.SESSION_USAGE not in events:
                    transcript_windows.append((start, end))
            if not transcript_windows:
                continue
            transcript = hr.find_transcript(session)
            session_notes.append(f"Note: session {session}: " + (
                "the tokens of the Chief Engineer come from the transcript" if transcript
                else "no transcript, so the report has no tokens of its Chief Engineer"))
            for start, end in transcript_windows if transcript else []:
                runs, _ = hr.transcript_runs(transcript, start and start.isoformat(), end and end.isoformat())
                for run in runs:
                    add_office(run, chief)
        # UNRECORDED is the SubagentStop sum less the record sum, per agent type and model, and not below zero. The
        # wall time follows the token counts, and a row needs a token count.
        binc_roles = {f"binc:{role}": role for role in roles}
        for (agent_type, model), sums in stopped.items():
            role = binc_roles.get(agent_type)
            records = recorded.get((role, model), {})
            counts = {name: max(sums[name] - records.get(name, 0), 0) for name in RUN_KEYS}
            if any(counts[name] for name in hr.TOKEN_KEYS):
                plural = self.role_labels(role)[1] if role else agent_type
                row_of("UNRECORDED", (agent_type, model), (plural, plural)).update(counts)

        prices = (self.finance.load_assignment() or {}).get("prices")
        for row in (row for rows in blocks.values() for row in rows.values()):
            price = self.finance.price_of(row["model"], prices["models"]) if prices else None
            row["cost"] = None if price is None else sum(row[key] * price[key] for key in hr.TOKEN_KEYS) / 1_000_000
            row["tokens"] = sum(row[key] for key in hr.TOKEN_KEYS)
            row["label"] = row["labels"][len(row["workers"]) > 1]
            row["worker"] = (str(len(row["workers"])) if len(row["workers"]) > 1
                             else next(iter(row["workers"]), "-"))
        departments = dict.fromkeys(entry["department"].upper() for entry in roles.values())
        order = [name for name in (*departments, "OFFICE", "UNRECORDED") if name in blocks]
        started = {line.get("period") for line in ledger if line.get("event") == "PeriodStart"}
        notes = [f"Note: the ledger has no start of the period {name}" for name in periods or [] if name not in started]
        return self.lines(periods, prices, {name: list(blocks[name].values()) for name in order},
                          colour, split) + notes + session_notes

    def lines(self, periods: list[str] | None, prices: dict | None, blocks: dict[str, list[dict]],
              colour: bool, split: bool) -> list[str]:
        """Return the lines of the payroll report of the rows of each block, with the blocks in order."""
        rows = [row for block in blocks.values() for row in block]
        costs = [row["cost"] for row in rows if row["cost"] is not None]
        total, highest = sum(costs), max(costs, default=0)
        width = 118 if split else 82

        def style(text: str, *codes: int) -> str:
            return paint(text, *codes) if colour and text else text

        def amount(cost: float | None) -> str:
            return "no price" if cost is None else f"${cost:.2f}"

        def time_field(timed_rows: list[dict]) -> str:
            return f"{time_text(sum(row['wall_s'] for row in timed_rows)):>8}"

        def share(cost: float) -> str:
            return f"{int(100 * cost / (total or 1) + 0.5)}%"

        def counts_text(counted_rows: list[dict]) -> str:
            sums = [sum(row[key] for row in counted_rows) for key in hr.TOKEN_KEYS]
            fields = "".join(f"{self.token_text(count):>9}" for count in sums) if split else ""
            return f"{self.token_text(sum(sums)):>7}{fields}"

        def rank(entry: dict) -> tuple[bool, float]:
            """Order the entries with a price first, the highest cost first, then the most tokens first."""
            return entry["cost"] is None, -(entry["tokens"] if entry["cost"] is None else entry["cost"])

        def model_codes(model: str) -> tuple[int, ...]:
            code = PAYROLL_COLOURS.get(model.split(" ")[0])
            return (code,) if code else ()

        periods_text = ", ".join(periods) if periods else "all tasks"
        heads = f"{'Input':>9}{'Cache wr':>9}{'Cache rd':>9}{'Output':>9}" if split else ""
        lines = [style("PAYROLL REPORT", BOLD) + f" · {periods_text} · {self.finance.params.today.isoformat()}",
                 style(f"Prices: {prices['source']}, as of {prices['as_of']}" if prices
                       else "Prices: none: do step 3 of /binc:finance", DIM),
                 "", f"{'Tokens':>45}{heads}{'Cost':>10}{'Time':>8}", "─" * width]
        for name, block in blocks.items():
            dim = (DIM,) if name == "UNRECORDED" else ()
            block_costs = [row["cost"] for row in block if row["cost"] is not None]
            cost = sum(block_costs) if block_costs else None
            line = f" {name:<37}{counts_text(block)}{amount(cost):>10}{time_field(block)}"
            lines += [style(line if cost is None else f"{line}   {share(cost):>3}", *dim, BOLD),
                      style(" " + "─" * (width - 1), DIM)]
            for row in sorted(block, key=lambda row: (*rank(row), row["label"], model_label(row["model"]))):
                model = model_label(row["model"])
                parts = [(f"  {row['label'][:15]:<16}{row['worker'][:9]:<10}", dim),
                         (f"{model[:10]:<10}", (*dim, *model_codes(model))),
                         (f"{counts_text([row])}{amount(row['cost']):>10}{time_field([row])}", dim)]
                if row["cost"] is not None:
                    blocks_count = int(PAYROLL_BAR * row["cost"] / (highest or 1) + 0.5)
                    parts += [("   ", dim), ("█" * blocks_count or "▏", (*dim, *model_codes(model))),
                              (f" ({share(row['cost'])})", dim)]
                lines.append("".join(style(text, *codes) for text, codes in parts))
            lines.append("")
        total_text = amount(total if costs or not rows else None)
        lines += ["═" * width, style(f"{'TOTAL':<38}{counts_text(rows)}{total_text:>10}{time_field(rows)}", BOLD)]
        by_model: dict[str, dict] = {}
        for row in rows:
            entry = by_model.setdefault(model_label(row["model"]), {"cost": None, "tokens": 0})
            entry["tokens"] += row["tokens"]
            if row["cost"] is not None:
                entry["cost"] = (entry["cost"] or 0) + row["cost"]
        if by_model:
            order = sorted(by_model, key=lambda model: (*rank(by_model[model]), model))
            lines.append("By model: " + " · ".join(f"{style(f'■ {model}', *model_codes(model))} "
                                                   f"{amount(by_model[model]['cost'])}" for model in order))
        return lines

    def token_text(self, count: int) -> str:
        """Return a token count as 8.0M from 999,950 up, as 12.3K from 1,000 up, and as the number below that."""
        if count >= 999_950:
            return f"{count / 1_000_000:.1f}M"
        if count >= 1000:
            return f"{count / 1000:.1f}K"
        return str(count)
