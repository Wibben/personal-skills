#!/usr/bin/env python3
"""Self-test of check_roles.py, which `binc roles check --selftest` runs."""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_roles import PLUGIN_DIR, CheckRolesParams, CheckRoles  # noqa: E402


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
            "principal": "You confirm the findings.",
        }
        for name, body in bad.items():
            (root / "agents" / f"{name}.md").write_text(card.format(name=name, body=body))
            check = CheckRoles(params)
            check.run()
            assert any(p.startswith(f"agents/{name}.md") for p in check.problems), f"{name} passed"
            (root / "agents" / f"{name}.md").unlink()
        (root / "skills" / "qc").mkdir(parents=True)
        (root / "skills" / "qc" / "workflow.js").write_text(
            "const SPECIALTIES = {\n  docs: { crew: 'Labellers', focus: 'x' },\n  logic: { crew: 'Calibrators', focus: 'x' },\n}\n")
        (root / "skills" / "qc" / "SKILL.md").write_text(
            "| Key | Crew |\n|---|---|\n| `docs` | Labellers |\n\nSee [the policy](../../policy.md).\n")
        (root / "agents" / "architect.md").write_text(
            "---\nname: architect\nskills:\n  - no-such-skill\n---\n\nYour KPI is plan_blocking. Follow policy.md.\n")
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


if __name__ == "__main__":
    selftest()
