#!/usr/bin/env python3
"""Check that roles.json holds the binc roles, that each role card matches it, and that files stay in step.

For each role whose card exists in agents/, the card's body must not be
empty, must name each of the role's KPI metrics, and must name policy.md.
Each skill that a card preloads must exist. The QC specialty table must
match workflow.js, and each relative link in a Markdown file must resolve.
Prints "<roles> roles, <cards> cards" and exits 1 on any problem.

Usage: check_roles.py [--plugin-dir DIR] | --selftest
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from binc_state import find_skill  # noqa: E402

PLUGIN_DIR = Path(__file__).resolve().parent.parent
ROLES = ("architect", "researcher", "tech-lead", "principal", "foreman", "machinist",
         "inspector", "chief-inspector", "technician", "project-manager", "consultant",
         "toolmaker", "process-engineer")
DEPARTMENTS = ("design", "execution", "qc", "debug", "pm", "consulting", "hr")
TIERS = ("deep", "strong", "standard", "light")
# The personal skills that binc's skills and role cards name. A skill never names binc.
REQUIRED_SKILLS = ("asd-ste100", "i-have-adhd", "coding-standards", "staged-plan", "debugging",
                   "delegation", "config-cleanup")
EFFORTS = ("low", "medium", "high", "xhigh", "max")


@dataclass
class CheckRolesParams:
    """Inputs of CheckRoles.

    Attributes:
        plugin_dir: Root of the binc plugin.
        skills_dir: The repository's personal skills, which a card can preload.
    """

    plugin_dir: Path = field(default_factory=lambda: PLUGIN_DIR)
    skills_dir: Path = field(default_factory=lambda: PLUGIN_DIR.parents[1] / "skills")


class CheckRoles:
    def __init__(self, params: CheckRolesParams | None = None) -> None:
        self.params = params if params is not None else CheckRolesParams()
        self.problems: list[str] = []

    def run(self) -> tuple[int, int]:
        """Check the catalogue and the cards. Return the counts of roles and cards."""
        roles = json.loads((self.params.plugin_dir / "roles.json").read_text())
        if sorted(roles) != sorted(ROLES):
            self.problems.append(f"roles.json must hold exactly {', '.join(ROLES)}")
        cards = 0
        for name, role in roles.items():
            self.check_entry(name, role)
            card = self.params.plugin_dir / "agents" / f"{name}.md"
            if card.is_file():
                cards += 1
                self.check_card(name, role, card.read_text())
        self.check_specialties()
        self.check_links()
        for skill in REQUIRED_SKILLS:
            if find_skill(skill, self.params.skills_dir) is None:
                self.problems.append(f"binc requires the skill {skill}, and no installed skill has that name")
        return len(roles), cards

    def check_entry(self, name: str, role: dict) -> None:
        if set(role) != {"department", "needs", "kpis", "live"}:
            self.problems.append(f"{name}: keys must be department, needs, kpis, live")
            return
        if role["department"] not in DEPARTMENTS:
            self.problems.append(f"{name}: unknown department {role['department']!r}")
        needs = role["needs"]
        if needs.get("tier") not in TIERS or needs.get("effort") not in EFFORTS:
            self.problems.append(f"{name}: needs must give a known tier and effort")
        if not role["kpis"]:
            self.problems.append(f"{name}: needs at least one KPI")
        for kpi in role["kpis"]:
            if set(kpi) != {"metric", "op", "threshold", "window"} or kpi["op"] not in ("<=", ">="):
                self.problems.append(f"{name}: a KPI needs metric, op (<= or >=), threshold, window")
        if not isinstance(role["live"], bool):
            self.problems.append(f"{name}: live must be true or false")

    def check_card(self, name: str, role: dict, text: str) -> None:
        body = text.split("---", 2)[2] if text.startswith("---") and text.count("---") >= 2 else text
        if not body.strip():
            self.problems.append(f"agents/{name}.md: the body is empty")
            return
        for kpi in role["kpis"]:
            if kpi["metric"] not in body:
                self.problems.append(f"agents/{name}.md: the body does not name its KPI {kpi['metric']}")
        if "policy.md" not in body:
            self.problems.append(f"agents/{name}.md: the body does not name policy.md")
        front = text.split("---", 2)[1] if text.startswith("---") else ""
        for skill in re.findall(r"^\s+-\s+(\S+)\s*$", front.split("skills:", 1)[1], re.M) if "skills:" in front else []:
            if not (self.params.plugin_dir / "skills" / skill / "SKILL.md").is_file() \
                    and find_skill(skill, self.params.skills_dir) is None:
                self.problems.append(f"agents/{name}.md: it preloads {skill}, which is no binc or personal skill")

    def check_specialties(self) -> None:
        """The specialty table in qc/SKILL.md lists the same keys and crews as workflow.js."""
        qc = self.params.plugin_dir / "skills" / "qc"
        if not (qc / "workflow.js").is_file() or not (qc / "SKILL.md").is_file():
            return
        code = set(re.findall(r"^\s+(\w+): \{ crew: '([^']+)'", (qc / "workflow.js").read_text(), re.M))
        table = set(re.findall(r"^\| `(\w+)` \| ([^|]+?) \|", (qc / "SKILL.md").read_text(), re.M))
        for key, crew in sorted(code ^ table):
            where = "workflow.js" if (key, crew) in code else "qc/SKILL.md"
            self.problems.append(f"skills/qc: only {where} has the specialty {key} ({crew})")

    def check_links(self) -> None:
        """Each relative link in a Markdown file of the plugin points at a file that exists."""
        for page in sorted(self.params.plugin_dir.rglob("*.md")):
            for target in re.findall(r"\]\(([^)\s]+)\)", page.read_text()):
                # Skip URLs, anchors, and the placeholders that templates use, such as (…) and (<path>).
                if re.match(r"[a-z]+:|#|<|…", target):
                    continue
                if not (page.parent / target.split("#")[0]).exists():
                    rel = page.relative_to(self.params.plugin_dir)
                    self.problems.append(f"{rel}: the link {target} points at no file")


def selftest() -> None:
    card = "---\nname: {name}\ndescription: x\n---\n\n{body}\n"
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        (root / "agents").mkdir()
        shutil.copy(PLUGIN_DIR / "roles.json", root / "roles.json")
        params = CheckRolesParams(plugin_dir=root)
        good = "Your KPI is plan_blocking. Follow policy.md."
        (root / "agents" / "architect.md").write_text(card.format(name="architect", body=good))
        check = CheckRoles(params)
        assert check.run() == (13, 1) and not check.problems, check.problems
        bad = {
            "researcher": "",
            "tech-lead": "Follow policy.md.",
            "principal": "Your KPI is report_returned.",
        }
        for name, body in bad.items():
            (root / "agents" / f"{name}.md").write_text(card.format(name=name, body=body))
            check = CheckRoles(params)
            check.run()
            assert any(p.startswith(f"agents/{name}.md") for p in check.problems), f"{name} passed"
            (root / "agents" / f"{name}.md").unlink()
        roles = json.loads((root / "roles.json").read_text())
        del roles["foreman"]
        (root / "roles.json").write_text(json.dumps(roles))
        check = CheckRoles(params)
        check.run()
        assert check.problems, "a missing role passed"
        (root / "skills" / "qc").mkdir(parents=True)
        (root / "skills" / "qc" / "workflow.js").write_text(
            "const SPECIALTIES = {\n  docs: { crew: 'Labellers', focus: 'x' },\n  logic: { crew: 'Calibrators', focus: 'x' },\n}\n")
        (root / "skills" / "qc" / "SKILL.md").write_text(
            "| Key | Crew |\n|---|---|\n| `docs` | Labellers |\n\nSee [the policy](../../policy.md).\n")
        (root / "agents" / "architect.md").write_text(
            "---\nname: architect\nskills:\n  - no-such-skill\n---\n\nYour KPI is plan_blocking. Follow policy.md.\n")
        roles = json.loads((PLUGIN_DIR / "roles.json").read_text())
        (root / "roles.json").write_text(json.dumps(roles))
        # An empty config folder, so the skills that this machine has installed do not count.
        os.environ["CLAUDE_CONFIG_DIR"] = str(root / "empty-config")
        check = CheckRoles(CheckRolesParams(plugin_dir=root, skills_dir=root / "none"))
        check.run()
        found = "\n".join(check.problems)
        assert "only workflow.js has the specialty logic" in found, found
        assert "the link ../../policy.md points at no file" in found, found
        assert "it preloads no-such-skill" in found, found
        assert "binc requires the skill staged-plan" in found, found
    print("check_roles: selftest passed")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0],
                                     argument_default=argparse.SUPPRESS)
    parser.add_argument("--plugin-dir", type=Path, help="Root of the binc plugin. Default: this script's plugin.")
    parser.add_argument("--selftest", action="store_true", help="Run the self-test and exit.")
    args = vars(parser.parse_args())
    if args.pop("selftest", False):
        selftest()
        return
    check = CheckRoles(CheckRolesParams(**args))
    roles, cards = check.run()
    for problem in check.problems:
        print(f"problem: {problem}", file=sys.stderr)
    print(f"{roles} roles, {cards} cards")
    sys.exit(1 if check.problems else 0)


if __name__ == "__main__":
    main()
