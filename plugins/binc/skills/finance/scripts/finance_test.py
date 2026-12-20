#!/usr/bin/env python3
"""Self-test of finance.py, which `binc finance --selftest` runs."""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from finance import PLUGIN_DIR, PROFILES, JUDGES, FinanceParams, Finance  # noqa: E402
import hr  # noqa: E402
from binc_state import state_dir  # noqa: E402


def selftest() -> None:
    import os
    import re
    import subprocess
    import tempfile
    import traceback

    finance = Finance()
    models = ["fable", "opus", "sonnet", "haiku"]
    tier_model = {"deep": "fable", "strong": "opus", "standard": "sonnet", "light": "haiku"}

    def assignment(profile: str) -> dict:
        roles = {}
        for role in finance.roles:
            tier, effort = finance.target(role, profile)
            roles[role] = {"model": tier_model[tier], "effort": effort, "reason": f"{tier} tier"}
        return {"profile": profile, "models": models, "roles": roles}

    def one_model(profile: str) -> dict:
        single = assignment(profile)
        single["models"] = ["opus"]
        for entry in single["roles"].values():
            entry["model"] = "opus"
        return single

    def judge_problem(judge: str, roles: dict) -> str:
        crew = JUDGES[judge]
        return (f"{judge}: its model and effort must rank above those of {crew} "
                f"({roles[crew]['model']}, {roles[crew]['effort']})")

    def targets_case() -> None:
        assert finance.target("project-manager", "lean") == ("light", "low"), "lean goes below the scale"
        assert finance.target("architect", "max") == ("deep", "xhigh"), finance.target("architect", "max")
        assert finance.target("researcher", "lean") == ("light", "low")
        missing = assignment("standard")
        del missing["roles"]["foreman"]
        assert finance.validate(missing) == ["foreman: no assignment"], finance.validate(missing)
        wrong = assignment("lean")
        wrong["roles"]["architect"]["effort"] = "high"
        wrong["roles"]["machinist"]["model"] = "unlisted"
        problems = finance.validate(wrong)
        assert any(p.startswith("architect: effort must be medium") for p in problems), problems
        assert any(p.startswith("machinist: model 'unlisted'") for p in problems), problems

    def profiles_case() -> None:
        # Step 2a: a judge on its crew's model at a higher effort ranks above the crew, at each profile.
        for profile in PROFILES:
            for name, good in (("models", assignment(profile)), ("one model", one_model(profile))):
                problems = finance.validate(good)
                assert problems == [], f"{profile}, {name}: the tier models give problems {problems}"

    def judge_case() -> None:
        # Step 2a: on the crew's model, the crew's effort fails and a higher effort passes.
        same = assignment("standard")
        roles = same["roles"]
        roles["chief-inspector"]["model"] = roles["inspector"]["model"]
        roles["chief-inspector"]["effort"] = roles["inspector"]["effort"]
        roles["principal"]["model"] = "haiku"
        problems = finance.validate(same)
        for judge in JUDGES:
            assert judge_problem(judge, roles) in problems, f"no line {judge_problem(judge, roles)!r} in {problems}"
        higher = assignment("standard")
        roles = higher["roles"]
        for judge, crew in JUDGES.items():
            roles[judge]["model"] = roles[crew]["model"]
        problems = finance.validate(higher)
        assert problems == [], f"a judge on its crew's model at a higher effort gives {problems}"
        lower = assignment("standard")
        lower["roles"]["chief-inspector"]["effort"] = "low"
        problems = finance.validate(lower)
        assert not any(p.startswith("chief-inspector: its model") for p in problems), \
            f"a judge on a more capable model at a lower effort gives {problems}"
        single = one_model("standard")
        roles = single["roles"]
        roles["chief-inspector"]["effort"] = roles["inspector"]["effort"]
        problems = finance.validate(single)
        assert judge_problem("chief-inspector", roles) in problems, \
            f"with one model, a judge at its crew's effort gives {problems}"

    def judge_tiers_case() -> None:
        # Step 2b: the two judges have the strong tier at high effort.
        for judge in JUDGES:
            assert finance.target(judge, "standard") == ("strong", "high"), \
                f"{judge} under standard: {finance.target(judge, 'standard')}, not ('strong', 'high')"

    fable_price = {"input": 5, "cache_write": 6.25, "cache_read": 0.5, "output": 25}

    def priced(profile: str, entries: dict) -> dict:
        result = assignment(profile)
        result["prices"] = {"as_of": "2026-12-01", "source": "a price list", "models": entries}
        return result

    def prices_case() -> None:
        # Step 2c: validate allows the prices key, and checks its form.
        problems = finance.validate(priced("standard", {"fable": dict(fable_price)}))
        assert problems == [], f"an assignment with a good prices key gives {problems}"
        problems = finance.validate(priced("standard", {"unlisted": dict(fable_price)}))
        assert problems, "a prices entry for a model that is not in models gives no problem"
        no_read = {key: value for key, value in fable_price.items() if key != "cache_read"}
        problems = finance.validate(priced("standard", {"fable": no_read}))
        assert problems, "a prices entry without cache_read gives no problem"
        problems = finance.validate(priced("standard", {"fable": {**fable_price, "output": "25"}}))
        assert problems, "a prices entry with a text price gives no problem"
        extra = assignment("standard")
        extra["budget"] = 10
        assert finance.validate(extra), "an assignment with an unknown key gives no problem"

    line_pattern = re.compile(r"^(\S+) (\S+) (\S+) (\S+) input (\d+) cache_write (\d+) "
                              r"cache_read (\d+) output (\d+) cost (\S+) time (\d+) s$")
    rule_of_thumb = "no prices in the environment: a higher tier and more effort cost more"

    def amount(text: str) -> float | None:
        number = re.search(r"\d+(?:\.\d+)?", text)
        return float(number.group()) if number else None

    def run_cost(home: Path, project: Path, *args: str) -> list[str]:
        result = subprocess.run([sys.executable, str(PLUGIN_DIR / "tools" / "binc"), "finance", "cost", *args],
                                cwd=project, env={**os.environ, "BINC_HOME": str(home)},
                                capture_output=True, text=True)
        assert result.returncode == 0, \
            f"binc finance cost {' '.join(args)} exited {result.returncode}: {result.stderr.strip()}"
        return result.stdout.splitlines()

    def role_lines(lines: list[str]) -> dict[str, tuple]:
        """Map each role line to its fields, in the order of the output.

        The fields are the role, the model, the tier, the effort, the four counts, the cost text, and the
        time in seconds as text.
        """
        found = {}
        for line in lines:
            match = line_pattern.match(line)
            if match and match.group(1) in finance.roles:
                assert match.group(1) not in found, f"two lines for {match.group(1)}: {lines}"
                found[match.group(1)] = match.groups()
        return found

    def cost_case() -> None:
        # Step 2c: binc finance cost reports the tokens and the cost of each role for a period.

        def task(period: str, model: str | None, *counts: int, wall_s: int | None = None) -> dict:
            tokens = {**dict(zip(hr.TOKEN_KEYS, counts)), "model": model} if model else None
            if tokens is not None and wall_s is not None:
                tokens["wall_s"] = wall_s
            return {"recorded_timestamp": "2026-12-02T00:00:00+00:00", "period": period, "metrics": {},
                    "tokens": tokens, "did": "a task", "learned": "-", "blockers": "-"}

        def write_worker(folder: Path, role: str, name: str, tasks: list[dict], status: str = "active") -> None:
            person = hr.Personnel(role=role, name=name, department=finance.roles[role]["department"],
                                  hired="2026-12-01", status=status, log=tasks)
            folder.mkdir(parents=True, exist_ok=True)
            (folder / f"{role.upper()}-{name}.md").write_text(person.render())

        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp).resolve()
            home, project = base / "home", base / "project"
            project.mkdir()
            lines = run_cost(home, project)
            assert lines and lines[-1].startswith("no prices in the environment"), \
                f"an empty state folder: the last line is not the rule of thumb: {lines}"

            old_home = os.environ.get("BINC_HOME")
            os.environ["BINC_HOME"] = str(home)
            try:
                state = state_dir(project)
            finally:
                if old_home is None:
                    del os.environ["BINC_HOME"]
                else:
                    os.environ["BINC_HOME"] = old_home
            (state / "period.json").parent.mkdir(parents=True, exist_ok=True)
            (state / "period.json").write_text(json.dumps(
                {"name": "p1", "start_timestamp": "2026-12-02T00:00:00+00:00", "end_timestamp": None,
                 "ended": ["p0"]}))
            fable = "claude-fable-5-2"
            # Two machinist tasks of p1, one by a fired worker. One more task of the earlier period p0.
            write_worker(state / "personnel" / "execution", "machinist", "Ivo",
                         [task("p1", fable, 100000, 200000, 1000000, 40000, wall_s=30),
                          task("p0", fable, 1000000, 0, 0, 0, wall_s=1000)])
            write_worker(state / "alumni", "machinist", "Otto",
                         [task("p1", fable, 300000, 0, 1000000, 60000, wall_s=60)], status="fired 2026-12-03")
            write_worker(state / "personnel" / "execution", "toolmaker", "Rhea",
                         [task("p1", fable, 200000, 0, 0, 0, wall_s=15)])
            write_worker(state / "personnel" / "design", "tech-lead", "Wren",
                         [task("p1", fable, 0, 0, 0, 40000)])
            write_worker(state / "personnel" / "debug", "technician", "Hugo",
                         [task("p1", "claude-opus-4-1", 10, 0, 0, 5)])
            write_worker(state / "personnel" / "design", "researcher", "Pia", [task("p0", None)])

            # No finance.json: the standard profile, no amount, and the rule of thumb.
            lines = run_cost(home, project)
            found = role_lines(lines)
            order = ["technician", "machinist", "toolmaker", "tech-lead"]
            assert [r for r in found if r in order] == order, \
                f"standard: the lines are not ordered by tier, effort, and role name: {lines}"
            assert found["machinist"][1:8] == (fable, "strong", "high", "400000", "200000", "2000000", "100000"), \
                f"the machinist line does not sum the two tasks of p1: {lines}"
            assert all("unknown" in fields[8] for fields in found.values()), f"no prices, but an amount: {lines}"
            assert lines[-1] == rule_of_thumb, f"no prices: the last line is not the rule of thumb: {lines}"
            # Step 3a: each line gives the time of its tasks, and "total time" follows the lines of the roles.
            times = {role: fields[9] for role, fields in found.items()}
            assert times == {"machinist": "90", "toolmaker": "15", "tech-lead": "0", "technician": "0"}, \
                f"the lines do not give 'time <n> s' with the sum of wall_s of p1 (machinist 30 + 60): {lines}"
            assert lines[len(found):] == ["total time 105 s", rule_of_thumb], \
                f"no line 'total time 105 s' directly after the lines of the roles, before the last line: {lines}"

            # A price for fable gives the amount of each fable line, the total, and the source.
            (state / "finance.json").write_text(json.dumps(priced("standard", {"fable": dict(fable_price)})))
            lines = run_cost(home, project)
            found = role_lines(lines)
            assert [r for r in found if r in order] == order, f"prices: the order changed: {lines}"
            expected = {"machinist": 6.75, "toolmaker": 1.0, "tech-lead": 1.0}
            for role, cost in expected.items():
                got = amount(found[role][8])
                assert got is not None and abs(got - cost) < 0.005, f"{role}: cost {found[role][8]}, not {cost}"
            assert "unknown" in found["technician"][8], f"a model with no price has an amount: {lines}"
            total = re.match(r"total cost \$?(\d+(?:\.\d+)?)(.*)$", lines[-2]) if len(lines) > 1 else None
            assert total and abs(float(total.group(1)) - 8.75) < 0.005, f"the total is not 8.75: {lines}"
            assert re.search(r"\b1\b", total.group(2)), f"the total does not count 1 task with no price: {lines}"
            assert lines[-1] == "prices as of 2026-12-01, from a price list", f"the last line: {lines}"
            assert lines[len(found)] == "total time 105 s", \
                f"prices: no line 'total time 105 s' directly after the lines of the roles: {lines}"

            # A named period, and more than one period.
            found = role_lines(run_cost(home, project, "--period", "p0"))
            assert found["machinist"][4:8] == ("1000000", "0", "0", "0"), f"--period p0: {found}"
            assert found["machinist"][9] == "1000", f"--period p0: the machinist time is not 1000 s: {found}"
            assert abs(amount(found["machinist"][8]) - 5.0) < 0.005, f"--period p0: {found}"
            found = role_lines(run_cost(home, project, "--period", "p0", "--period", "p1"))
            assert found["machinist"][4:8] == ("1400000", "200000", "2000000", "100000"), \
                f"--period p0 --period p1: {found}"
            assert found["machinist"][9] == "1090", f"--period p0 --period p1: the machinist time: {found}"

            # The tier and the effort come from the profile of finance.json.
            (state / "finance.json").write_text(json.dumps(assignment("max")))
            lines = run_cost(home, project)
            found = role_lines(lines)
            assert found["machinist"][2:4] == finance.target("machinist", "max"), f"max profile: {lines}"
            assert [r for r in found if r in order] == ["machinist", "technician", "toolmaker", "tech-lead"], \
                f"max: the lines are not ordered by tier, effort, and role name: {lines}"
            assert lines[-1] == rule_of_thumb, f"finance.json without prices: {lines}"

    def instance_cost_case() -> None:
        # Step 10c: cost for a secondary instance reads finance.json of the primary folder, and only its own staff.
        from binc_state import use_instance

        def write_worker(folder: Path, role: str, name: str, model: str) -> None:
            task = {"recorded_timestamp": "2026-12-02T00:00:00+00:00", "period": "p1", "metrics": {},
                    "tokens": {**dict(zip(hr.TOKEN_KEYS, (1000, 0, 0, 100))), "model": model, "wall_s": 5},
                    "did": "a task", "learned": "-", "blockers": "-"}
            person = hr.Personnel(role=role, name=name, department=finance.roles[role]["department"],
                                  hired="2026-12-01", status="active", log=[task])
            folder.mkdir(parents=True, exist_ok=True)
            (folder / f"{role.upper()}-{name}.md").write_text(person.render())

        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp).resolve()
            home, project = base / "home", base / "project"
            project.mkdir()
            old_home = os.environ.get("BINC_HOME")
            os.environ["BINC_HOME"] = str(home)
            try:
                primary = state_dir(project)
                review, _ = use_instance(project, "s2", "review")
            finally:
                if old_home is None:
                    del os.environ["BINC_HOME"]
                else:
                    os.environ["BINC_HOME"] = old_home
            assert review != primary, f"use_instance gives the primary folder {review}"
            primary.mkdir(parents=True, exist_ok=True)
            (primary / "finance.json").write_text(json.dumps(assignment("max")))
            write_worker(primary / "personnel" / "execution", "toolmaker", "Rhea", "claude-fable-5-2")
            write_worker(review / "personnel" / "execution", "machinist", "Ivo", "claude-fable-5-2")
            expected = finance.target("machinist", "max")
            assert expected != finance.target("machinist", "standard"), "the fixture needs max to differ from standard"

            found = role_lines(Finance(FinanceParams(state=review)).cost(None))
            assert found.get("machinist", ())[2:4] == expected, \
                f"cost for the review instance does not take the max profile of the primary finance.json: {found}"
            assert "toolmaker" not in found, f"cost for the review instance counts a worker of the primary: {found}"
            assert not (review / "finance.json").exists(), "cost wrote a finance.json in the review instance"

            # The command, in a session that uses the review instance.
            result = subprocess.run([sys.executable, str(PLUGIN_DIR / "tools" / "binc"), "finance", "cost"],
                                    cwd=project, env={**os.environ, "BINC_HOME": str(home), "BINC_SESSION": "s2"},
                                    capture_output=True, text=True, timeout=120)
            assert result.returncode == 0, f"binc finance cost with BINC_SESSION s2 exits {result.returncode}: " \
                                           f"{result.stderr.strip()}"
            found = role_lines(result.stdout.splitlines())
            assert set(found) == {"machinist"} and found["machinist"][2:4] == expected, \
                f"binc finance cost with BINC_SESSION s2 does not give the review machinist at max: {found}"

            # A finance.json in the secondary folder does not win over the one of the primary folder.
            (review / "finance.json").write_text(json.dumps(assignment("lean")))
            found = role_lines(Finance(FinanceParams(state=review)).cost(None))
            assert found.get("machinist", ())[2:4] == expected, \
                f"cost for the review instance reads its own finance.json, not the primary one: {found}"

    failed = []
    for case in (targets_case, profiles_case, judge_case, judge_tiers_case, prices_case, cost_case,
                 instance_cost_case):
        try:
            case()
        except Exception as error:  # noqa: BLE001  # report each failing case, then fail once
            failed.append(case.__name__)
            detail = str(error) if isinstance(error, AssertionError) else traceback.format_exc()
            print(f"finance: FAIL {case.__name__}: {detail}", file=sys.stderr)
    if failed:
        sys.exit(f"finance: selftest failed: {', '.join(failed)}")
    print("finance: selftest passed")


if __name__ == "__main__":
    selftest()
