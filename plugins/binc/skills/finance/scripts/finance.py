#!/usr/bin/env python3
"""binc Finance: check a model assignment for the binc roles, and report the tokens and the cost of a period.

An assignment is finance.json: the budget profile, the models it was built from (most capable first), and a
model, an effort, and a reason for each role in roles.json. The assignment also holds the prices of the models,
and the date when Finance read them. $BINC_HOME/finance.json can also hold probes, the model that the role probes
pick for a role. A judge ranks above the crew that it judges: a more capable model, or the same model at a
higher effort.

Usage: binc finance targets <profile> | validate <file> | cost [--period NAME]...
       | payroll [--period NAME]... [--tokens] [--color auto|always|never] | probe ... | --selftest
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Iterator

PLUGIN_DIR = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(PLUGIN_DIR / "scripts"))
sys.path.insert(0, str(PLUGIN_DIR / "skills" / "hr" / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import hr  # noqa: E402
from binc_state import binc_home, primary_of, state_dir  # noqa: E402
from payroll import Payroll, use_colour  # noqa: E402

PROFILES = ("lean", "standard", "max")
EFFORTS = ("low", "medium", "high", "xhigh", "max")
TIERS = ("light", "standard", "strong", "deep")
PROFILE_STEP = {"lean": -1, "standard": 0, "max": 1}
# Each judge and the crew whose work it judges.
JUDGES = {"chief-inspector": "inspector", "principal": "tech-lead"}
ASSIGNMENT_KEYS = {"profile", "models", "roles"}
# Each price is for one million tokens of one kind.
PRICE_KEYS = tuple(hr.TOKEN_KEYS)
PRICE_MAX_AGE_DAYS = 30
# The source of the prices key when a search found no price at all.
NO_PRICE_SOURCE = "none"
KEYS_PROBLEM = "the assignment must have the keys profile, models, and roles, and can have prices and probes"


@dataclass
class FinanceParams:
    """Inputs of Finance.

    Attributes:
        roles_file: The roles catalogue, with each role's needs.
        state: The project's state folder. Default: the folder of the current project.
        today: The date that prices_due compares as_of with. Default: the date of the host.
    """

    roles_file: Path = field(default_factory=lambda: PLUGIN_DIR / "roles.json")
    state: Path = field(default_factory=lambda: state_dir("."))
    today: date = field(default_factory=date.today)


class Finance:
    def __init__(self, params: FinanceParams | None = None) -> None:
        self.params = params if params is not None else FinanceParams()
        self.roles = json.loads(self.params.roles_file.read_text())

    def target(self, role: str, profile: str) -> tuple[str, str]:
        """Return the tier and effort of role under profile, one level up or down, inside the scale."""
        step = PROFILE_STEP[profile]
        needs = self.roles[role]["needs"]
        tier = TIERS[min(max(TIERS.index(needs["tier"]) + step, 0), len(TIERS) - 1)]
        effort = EFFORTS[min(max(EFFORTS.index(needs["effort"]) + step, 0), len(EFFORTS) - 1)]
        return tier, effort

    def fail(self, message: str) -> None:
        print(f"binc finance: {message}", file=sys.stderr)
        sys.exit(1)

    def validate(self, assignment: dict) -> list[str]:
        """Return the problems of the form of an assignment. Presence and age of prices are checked by prices_due."""
        problems = []
        if not ASSIGNMENT_KEYS <= set(assignment) or set(assignment) - ASSIGNMENT_KEYS - {"prices", "probes"}:
            return [KEYS_PROBLEM]
        if "probes" in assignment and not isinstance(assignment["probes"], dict):
            problems.append("probes must be an object")
        profile, models, roles = assignment["profile"], assignment["models"], assignment["roles"]
        if profile not in PROFILES:
            problems.append(f"profile must be one of {', '.join(PROFILES)}")
        if not models or not all(isinstance(m, str) and m for m in models):
            problems.append("models must be a list of model names")
        for role in sorted(set(self.roles) - set(roles)):
            problems.append(f"{role}: no assignment")
        for role in sorted(set(roles) - set(self.roles)):
            problems.append(f"{role}: not a role in roles.json")
        for role, entry in roles.items():
            if role not in self.roles:
                continue
            if set(entry) != {"model", "effort", "reason"}:
                problems.append(f"{role}: needs exactly model, effort, and reason")
                continue
            if entry["model"] not in models:
                problems.append(f"{role}: model {entry['model']!r} is not in models")
            if not str(entry["reason"]).strip():
                problems.append(f"{role}: the reason is empty")
            if profile in PROFILES:
                effort = self.target(role, profile)[1]
                if entry["effort"] != effort:
                    problems.append(f"{role}: effort must be {effort} under the {profile} profile")
        for judge, crew in JUDGES.items():
            judge_entry, crew_entry = roles.get(judge) or {}, roles.get(crew) or {}
            ranks = [self.rank(entry, models) for entry in (judge_entry, crew_entry)]
            if None not in ranks and ranks[0] <= ranks[1]:
                problems.append(f"{judge}: its model and effort must rank above those of {crew} "
                                f"({crew_entry['model']}, {crew_entry['effort']})")
        if "prices" in assignment:
            problems += self.price_problems(assignment["prices"], models)
        return problems

    def rank(self, entry: dict, models: list[str]) -> tuple[int, int] | None:
        """Return the rank of a role's entry: a more capable model first, then a higher effort.

        A greater tuple ranks higher. None when the model or the effort is unknown.
        """
        if entry.get("model") not in models or entry.get("effort") not in EFFORTS:
            return None
        return -models.index(entry["model"]), EFFORTS.index(entry["effort"])

    def price_problems(self, prices: object, models: list[str]) -> list[str]:
        """Return the problems of the prices key of an assignment."""
        if not isinstance(prices, dict) or set(prices) != {"as_of", "source", "models"}:
            return ["prices needs exactly as_of, source, and models"]
        problems = []
        try:
            date.fromisoformat(str(prices["as_of"]))
        except ValueError:
            problems.append("prices: as_of must be a date, YYYY-MM-DD")
        if not isinstance(prices["source"], str) or not prices["source"].strip():
            problems.append("prices: the source is empty")
        if not isinstance(prices["models"], dict):
            return problems + ["prices: models must map each model to its prices"]
        if not prices["models"] and prices["source"] != NO_PRICE_SOURCE:
            problems.append(f"prices: models is empty, so the source must be {NO_PRICE_SOURCE}")
        if prices["models"] and prices["source"] == NO_PRICE_SOURCE:
            problems.append(f"prices: the source is {NO_PRICE_SOURCE}, so models must be empty")
        for model, price in prices["models"].items():
            if model not in models:
                problems.append(f"prices: model {model!r} is not in models")
            if not isinstance(price, dict) or set(price) != set(PRICE_KEYS) or not all(
                    isinstance(value, (int, float)) and not isinstance(value, bool) and value >= 0
                    for value in price.values()):
                problems.append(f"prices: {model} needs exactly {', '.join(PRICE_KEYS)}, each a number")
        return problems

    def prices_due(self, assignment: dict) -> list[str]:
        """Return the problems that make step 3 of /binc:finance due: no prices, or an as_of out of range.

        It reads the clock through FinanceParams.today. No problem when prices is not
        an object or as_of is not a date, because validate names that fault.
        """
        if "prices" not in assignment:
            return ["no prices: do step 3 of /binc:finance"]
        prices = assignment["prices"]
        if not isinstance(prices, dict):
            return []
        try:
            as_of = date.fromisoformat(str(prices.get("as_of")))
        except ValueError:
            return []
        if as_of > self.params.today:
            return [f"prices: as_of {prices['as_of']} is after today"]
        if (self.params.today - as_of).days > PRICE_MAX_AGE_DAYS:
            return [f"prices: as_of {prices['as_of']} is more than {PRICE_MAX_AGE_DAYS} days old: "
                    f"do step 3 of /binc:finance"]
        return []

    def load_assignment(self) -> dict | None:
        """Return the project's finance.json, or None when it does not exist. Fails on a problem.

        Each instance of the project reads the file of the primary instance.
        """
        path = primary_of(self.params.state) / "finance.json"
        if not path.is_file():
            return None
        assignment = json.loads(path.read_text())
        problems = self.validate(assignment)
        if problems:
            self.fail(f"{path}: {problems[0]}. Run binc finance validate {path}")
        return assignment

    def probes(self) -> object:
        """Return the value of probes in $BINC_HOME/finance.json, the picks of binc finance probe pick.

        None when the file is missing, is not a JSON object, or has no probes.
        """
        try:
            data = json.loads((binc_home() / "finance.json").read_text())
        except (OSError, ValueError):
            return None
        return data.get("probes") if isinstance(data, dict) else None

    def cost(self, periods: list[str] | None) -> list[str]:
        """Return the tokens, the cost, and the time of each role and model, over the tasks of periods.

        With no periods, the latest period, as in binc hr review. With no period at all, each task.
        The tier and the effort come from the profile of finance.json, or standard with no file.
        """
        periods = self.default_periods(periods)
        assignment = self.load_assignment() or {}
        profile = assignment.get("profile", "standard")
        prices = assignment.get("prices")
        rows: dict[tuple[str, str], dict] = {}
        for person, tokens in self.record_runs(periods):
            row = rows.setdefault((person.role, tokens.get("model") or "-"),
                                  {**dict.fromkeys(PRICE_KEYS, 0), "tasks": 0, "wall_s": 0})
            for key in (*PRICE_KEYS, "wall_s"):
                row[key] += tokens.get(key, 0)
            row["tasks"] += tokens.get("tasks", 1)

        lines = []
        total, unpriced = 0.0, 0
        targets = {role: self.target(role, profile) for role, _ in rows}
        order = sorted(rows, key=lambda key: (-TIERS.index(targets[key[0]][0]),
                                              -EFFORTS.index(targets[key[0]][1]), *key))
        for role, model in order:
            row = rows[role, model]
            price = self.price_of(model, prices["models"]) if prices else None
            if price is None:
                unpriced += row["tasks"]
                amount = "unknown"
            else:
                cost = sum(row[key] * price[key] for key in PRICE_KEYS) / 1_000_000
                total += cost
                amount = f"{cost:.2f}"
            counts = " ".join(f"{key} {row[key]}" for key in PRICE_KEYS)
            lines.append(f"{role} {model} {' '.join(targets[role])} {counts} cost {amount} time {row['wall_s']} s")
        lines.append(f"total time {sum(row['wall_s'] for row in rows.values())} s")
        if not prices:
            assignment_path = primary_of(self.params.state) / "finance.json"
            lines.append(f"no prices in {assignment_path}: do step 3 of /binc:finance")
        elif prices["source"] == NO_PRICE_SOURCE:
            lines.append(f"no prices: step 3 of /binc:finance found no price source on {prices['as_of']}")
        else:
            lines.append(f"total cost {total:.2f}, {unpriced} {'task' if unpriced == 1 else 'tasks'} with no price")
            lines.append(f"prices as of {prices['as_of']}, from {prices['source']}")
        return lines

    def default_periods(self, periods: list[str] | None) -> list[str] | None:
        """Return periods, or with no periods the latest period, as in binc hr review. None when no period exists."""
        if periods:
            return periods
        period = hr.Hr(hr.HrParams(state=self.params.state)).current_period()
        return [period["name"]] if period else None

    def record_runs(self, periods: list[str] | None) -> Iterator[tuple[hr.Personnel, dict]]:
        """Yield each worker of a role in roles.json, fired workers too, with each token run of its tasks in periods.

        With periods of None, each task counts.
        """
        for path in hr.Hr(hr.HrParams(state=self.params.state)).worker_files(alumni=True):
            person = hr.Personnel.load(path)
            if person.role not in self.roles:
                continue
            for task in person.log:
                if periods is None or task.get("period") in periods:
                    for tokens in hr.token_runs(task):
                        yield person, tokens

    def payroll(self, periods: list[str] | None, colour: bool = False, split: bool = False) -> list[str]:
        """Return the lines of the payroll report of periods. colour adds ANSI codes, and split the token counts."""
        return Payroll(self).report(periods, colour=colour, split=split)

    def price_of(self, model: str, prices: dict) -> dict | None:
        """Return the prices of a task's model.

        An entry matches when its name is the model name, or one of its parts between hyphens.
        So fable matches claude-fable-5-2.
        """
        if model in prices:
            return prices[model]
        return next((price for name, price in prices.items() if name in model.split("-")), None)


def main() -> None:
    if sys.argv[1:2] == ["probe"]:
        import probe
        probe.main(sys.argv[2:])
        return
    parser = argparse.ArgumentParser(prog="binc finance", description=__doc__.split("\n\n")[0])
    parser.add_argument("--selftest", action="store_true", help="Run the self-test and exit.")
    commands = parser.add_subparsers(dest="command", metavar="command")
    targets = commands.add_parser("targets", help="Print the tier and effort of each role under a profile, and "
                                                  "under lean and standard the pick of the role probes.")
    targets.add_argument("profile", choices=PROFILES, help="The budget profile.")
    validate = commands.add_parser("validate", help="Check an assignment file and the age of its prices. "
                                                    "Exits 1 on any problem.")
    validate.add_argument("file", type=Path, help="The assignment file, such as finance.json.")
    cost = commands.add_parser("cost", help="Print the tokens and the cost of each role for a period.")
    cost.add_argument("--period", action="append", dest="periods",
                      help="A period to report. Give it once for each period. Default: the latest period.")
    payroll = commands.add_parser("payroll", help="Print the tokens and the cost of each department, role, and "
                                                  "model for a period, with the Chief Engineer.")
    payroll.add_argument("--period", action="append", dest="periods",
                         help="A period to report. Give it once for each period. Default: the latest period.")
    payroll.add_argument("--tokens", action="store_true",
                         help="Add the input, cache write, cache read, and output counts of each line.")
    payroll.add_argument("--color", choices=("auto", "always", "never"), default="auto",
                         help="Colour the report: auto only on a terminal and with no NO_COLOR.")
    args = parser.parse_args()
    if args.selftest:
        import finance_test
        finance_test.selftest()
        return
    if args.command is None:
        parser.error("give a command, or --selftest")
    if args.command == "targets":
        finance = Finance()
        probes = finance.probes() if args.profile != "max" else None
        picks = probes.get("roles") if isinstance(probes, dict) else None
        for role in finance.roles:
            entry = picks.get(role) if isinstance(picks, dict) else None
            pick = entry.get("pick") if isinstance(entry, dict) else None
            print(role, *finance.target(role, args.profile), *([pick] if isinstance(pick, str) and pick else []))
        return
    if args.command == "cost":
        print("\n".join(Finance().cost(args.periods)))
        return
    if args.command == "payroll":
        colour = use_colour(args.color, sys.stdout.isatty(), os.environ)
        lines = Finance().payroll(args.periods, colour=colour, split=args.tokens)
        # The report has characters outside ASCII, such as the rules and the bars.
        sys.stdout.reconfigure(encoding="utf-8")
        print("\n".join(lines))
        return
    finance = Finance()
    assignment = json.loads(args.file.read_text())
    problems = finance.validate(assignment)
    if problems != [KEYS_PROBLEM]:
        problems += finance.prices_due(assignment)
    for problem in problems:
        print(f"problem: {problem}", file=sys.stderr)
    if problems:
        sys.exit(1)
    print(f"{args.file}: valid")


if __name__ == "__main__":
    main()
