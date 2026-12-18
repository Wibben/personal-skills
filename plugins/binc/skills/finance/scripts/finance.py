#!/usr/bin/env python3
"""binc Finance: check a model assignment for the binc roles.

An assignment is finance.json: the budget profile, the models it was built
from (most capable first), and a model, an effort, and a reason for each
role in roles.json. A judge's model ranks above the model of the crew that
it judges, when there is more than one model.

Usage: binc finance targets <profile> | validate <file> | --selftest
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path

PLUGIN_DIR = Path(__file__).resolve().parents[3]
PROFILES = ("lean", "standard", "max")
EFFORTS = ("low", "medium", "high", "xhigh", "max")
TIERS = ("light", "standard", "strong", "deep")
PROFILE_STEP = {"lean": -1, "standard": 0, "max": 1}
# Each judge and the crew whose work it judges.
JUDGES = {"chief-inspector": "inspector", "principal": "tech-lead"}


@dataclass
class FinanceParams:
    """Inputs of Finance.

    Attributes:
        roles_file: The roles catalogue, with each role's needs.
    """

    roles_file: Path = field(default_factory=lambda: PLUGIN_DIR / "roles.json")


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

    def validate(self, assignment: dict) -> list[str]:
        """Return the problems of an assignment. An empty list means it is valid."""
        problems = []
        if set(assignment) != {"profile", "models", "roles"}:
            return ["the assignment must have exactly the keys profile, models, and roles"]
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
        if len(models) > 1:
            for judge, crew in JUDGES.items():
                judge_model, crew_model = (roles.get(judge) or {}).get("model"), (roles.get(crew) or {}).get("model")
                if judge_model in models and crew_model in models and models.index(judge_model) >= models.index(crew_model):
                    problems.append(f"{judge}: its model must rank above the model of {crew} ({crew_model})")
        return problems


def selftest() -> None:
    finance = Finance()
    models = ["fable", "opus", "sonnet", "haiku"]
    tier_model = {"deep": "fable", "strong": "opus", "standard": "sonnet", "light": "haiku"}

    def assignment(profile: str) -> dict:
        roles = {}
        for role in finance.roles:
            tier, effort = finance.target(role, profile)
            roles[role] = {"model": tier_model[tier], "effort": effort, "reason": f"{tier} tier"}
        for judge, crew in JUDGES.items():
            # Under max, a crew can reach the top model. Then the crew takes the next model down.
            if roles[judge]["model"] == roles[crew]["model"]:
                roles[crew]["model"] = models[models.index(roles[crew]["model"]) + 1]
        return {"profile": profile, "models": models, "roles": roles}

    for profile in PROFILES:
        good = assignment(profile)
        assert finance.validate(good) == [], finance.validate(good)
    assert finance.target("project-manager", "lean") == ("light", "low"), "lean goes below the scale"
    assert finance.target("architect", "max") == ("deep", "xhigh"), finance.target("architect", "max")
    assert finance.target("researcher", "lean") == ("light", "low")

    missing = assignment("standard")
    del missing["roles"]["foreman"]
    assert finance.validate(missing) == ["foreman: no assignment"], finance.validate(missing)
    same = assignment("standard")
    same["roles"]["chief-inspector"]["model"] = same["roles"]["inspector"]["model"]
    same["roles"]["principal"]["model"] = "haiku"
    problems = finance.validate(same)
    assert any(p.startswith("chief-inspector: its model must rank above") for p in problems), problems
    assert any(p.startswith("principal: its model must rank above") for p in problems), problems
    single = assignment("standard")
    single["models"] = ["opus"]
    for entry in single["roles"].values():
        entry["model"] = "opus"
    assert finance.validate(single) == [], finance.validate(single)

    wrong = assignment("lean")
    wrong["roles"]["architect"]["effort"] = "high"
    wrong["roles"]["machinist"]["model"] = "unlisted"
    problems = finance.validate(wrong)
    assert any(p.startswith("architect: effort must be medium") for p in problems), problems
    assert any(p.startswith("machinist: model 'unlisted'") for p in problems), problems

    print("finance: selftest passed")


def main() -> None:
    parser = argparse.ArgumentParser(prog="binc finance", description=__doc__.split("\n\n")[0])
    parser.add_argument("--selftest", action="store_true", help="Run the self-test and exit.")
    commands = parser.add_subparsers(dest="command", metavar="command")
    targets = commands.add_parser("targets", help="Print the tier and effort of each role under a profile.")
    targets.add_argument("profile", choices=PROFILES, help="The budget profile.")
    validate = commands.add_parser("validate", help="Check an assignment file. Exits 1 on any problem.")
    validate.add_argument("file", type=Path, help="The assignment file, such as finance.json.")
    args = parser.parse_args()
    if args.selftest:
        selftest()
        return
    if args.command is None:
        parser.error("give a command, or --selftest")
    if args.command == "targets":
        finance = Finance()
        for role in finance.roles:
            print(role, *finance.target(role, args.profile))
        return
    problems = Finance().validate(json.loads(args.file.read_text()))
    for problem in problems:
        print(f"problem: {problem}", file=sys.stderr)
    if problems:
        sys.exit(1)
    print(f"{args.file}: valid")


if __name__ == "__main__":
    main()
