#!/usr/bin/env python3
"""Self-test of finance.py, which `binc finance --selftest` runs."""

from __future__ import annotations

import contextlib
import json
import os
import re
import select
import subprocess
import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path
from typing import Iterator

sys.path.insert(0, str(Path(__file__).resolve().parent))
from finance import PLUGIN_DIR, PROFILES, JUDGES, FinanceParams, Finance  # noqa: E402
from payroll import model_label, use_colour  # noqa: E402
import hr  # noqa: E402
from binc_state import state_dir  # noqa: E402
from test_support import CASE_TIMEOUT, case_env  # noqa: E402


def selftest() -> None:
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
    step_3 = "step 3 of /binc:finance"

    def no_file_line(path: Path) -> str:
        """Return the last line of the cost report when the finance.json at path is missing or has no prices."""
        return f"no prices in {path}: do {step_3}"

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
            person.save(folder / f"{role.upper()}-{name}.md")

        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp).resolve()
            home, project = base / "home", base / "project"
            project.mkdir()
            lines = run_cost(home, project)
            assert lines and lines[-1].startswith(f"no prices in {home}/") and \
                lines[-1].endswith(f"/finance.json: do {step_3}"), \
                f"an empty state folder: the last line does not name the finance.json path and step 3: {lines}"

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

            # No finance.json: the standard profile, no amount, and a last line on the path and step 3.
            lines = run_cost(home, project)
            found = role_lines(lines)
            order = ["technician", "machinist", "toolmaker", "tech-lead"]
            assert [r for r in found if r in order] == order, \
                f"standard: the lines are not ordered by tier, effort, and role name: {lines}"
            assert found["machinist"][1:8] == (fable, "strong", "high", "400000", "200000", "2000000", "100000"), \
                f"the machinist line does not sum the two tasks of p1: {lines}"
            assert all("unknown" in fields[8] for fields in found.values()), f"no prices, but an amount: {lines}"
            assert lines[-1] == no_file_line(state / "finance.json"), \
                f"no finance.json: the last line is not {no_file_line(state / 'finance.json')!r}: {lines}"
            # Step 3a: each line gives the time of its tasks, and "total time" follows the lines of the roles.
            times = {role: fields[9] for role, fields in found.items()}
            assert times == {"machinist": "90", "toolmaker": "15", "tech-lead": "0", "technician": "0"}, \
                f"the lines do not give 'time <n> s' with the sum of wall_s of p1 (machinist 30 + 60): {lines}"
            assert lines[len(found):] == ["total time 105 s", no_file_line(state / "finance.json")], \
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
            assert lines[-1] == no_file_line(state / "finance.json"), \
                f"finance.json without prices: the last line is not {no_file_line(state / 'finance.json')!r}: {lines}"

    no_prices = f"no prices: do {step_3}"

    def priced_on(as_of: object) -> dict:
        result = priced("standard", {"fable": dict(fable_price)})
        result["prices"]["as_of"] = as_of
        return result

    def no_source(as_of: str) -> dict:
        """Return a standard assignment with the record of a price search with no result on as_of."""
        result = assignment("standard")
        result["prices"] = {"as_of": as_of, "source": "none", "models": {}}
        return result

    def old_problem(as_of: str) -> str:
        return f"prices: as_of {as_of} is more than 30 days old: do {step_3}"

    def project_state(home: Path, project: Path) -> Path:
        """Return the state folder of project when BINC_HOME is home."""
        old_home = os.environ.get("BINC_HOME")
        os.environ["BINC_HOME"] = str(home)
        try:
            return state_dir(project)
        finally:
            if old_home is None:
                del os.environ["BINC_HOME"]
            else:
                os.environ["BINC_HOME"] = old_home

    def prices_due_case() -> None:
        # Step 9: prices_due names no prices or old prices against FinanceParams.today. validate reads no clock.
        today = date(2030, 3, 10)
        dated = Finance(FinanceParams(today=today))
        bare = assignment("standard")
        assert dated.validate(bare) == [], f"validate gives problems for an assignment with no prices: " \
                                           f"{dated.validate(bare)}"
        assert dated.prices_due(bare) == [no_prices], \
            f"no prices: prices_due gives {dated.prices_due(bare)}, not [{no_prices!r}]"
        for days in (0, 30):
            as_of = (today - timedelta(days=days)).isoformat()
            assert dated.prices_due(priced_on(as_of)) == [], \
                f"an as_of {days} days before today {today}: prices_due gives {dated.prices_due(priced_on(as_of))}"
        old = (today - timedelta(days=31)).isoformat()
        assert dated.prices_due(priced_on(old)) == [old_problem(old)], \
            f"an as_of 31 days before today {today}: prices_due gives {dated.prices_due(priced_on(old))}"
        late = (today + timedelta(days=1)).isoformat()
        assert dated.prices_due(priced_on(late)) == [f"prices: as_of {late} is after today"], \
            f"an as_of 1 day after today {today}: prices_due gives {dated.prices_due(priced_on(late))}"
        for as_of in ("2000-01-01", "2999-01-01"):
            assert dated.validate(priced_on(as_of)) == [], \
                f"validate reads the clock: an as_of of {as_of} gives {dated.validate(priced_on(as_of))}"
        assert dated.prices_due(priced_on("March 2030")) == [], \
            f"an as_of that is no date: prices_due gives {dated.prices_due(priced_on('March 2030'))}"
        assert any("as_of" in p for p in dated.validate(priced_on("March 2030"))), \
            f"an as_of that is no date: validate does not name as_of: {dated.validate(priced_on('March 2030'))}"
        text = assignment("standard")
        text["prices"] = "a price list"
        assert dated.prices_due(text) == [], f"prices that are not an object: prices_due gives {dated.prices_due(text)}"
        record = no_source(today.isoformat())
        assert dated.prices_due(record) == [], \
            f"the record of a search with no result on today: prices_due gives {dated.prices_due(record)}"
        later = Finance(FinanceParams(today=today + timedelta(days=31)))
        assert later.prices_due(record) == [old_problem(today.isoformat())], \
            f"the record of a search with no result, 31 days later: prices_due gives {later.prices_due(record)}"

        # The command reads the date of the host.
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp).resolve()
            home, project, path = base / "home", base / "project", base / "finance.json"
            project.mkdir()

            def run_validate(content: dict) -> tuple[int, list[str], str]:
                """Write content to path, and return the exit code, the problem lines, and the output of the command."""
                path.write_text(json.dumps(content))
                result = subprocess.run(
                    [sys.executable, str(PLUGIN_DIR / "tools" / "binc"), "finance", "validate", str(path)],
                    cwd=project, env=case_env(BINC_HOME=str(home)), capture_output=True, text=True,
                    timeout=CASE_TIMEOUT)
                problems = [line for line in result.stderr.splitlines() if line.startswith("problem: ")]
                return result.returncode, problems, result.stdout.strip()

            host = date.today()
            got = run_validate(assignment("standard"))
            assert got[:2] == (1, [f"problem: {no_prices}"]), f"binc finance validate with no prices: {got}"
            got = run_validate(priced_on(host.isoformat()))
            assert got == (0, [], f"{path}: valid"), f"binc finance validate with an as_of of today: {got}"
            old = (host - timedelta(days=31)).isoformat()
            got = run_validate(priced_on(old))
            assert got[:2] == (1, [f"problem: {old_problem(old)}"]), \
                f"binc finance validate with an as_of of 31 days before today: {got}"
            wrong = assignment("standard")
            effort = finance.target("architect", "standard")[1]
            wrong["roles"]["architect"]["effort"] = "low" if effort != "low" else "max"
            got = run_validate(wrong)
            assert got[:2] == (1, [f"problem: architect: effort must be {effort} under the standard profile",
                                   f"problem: {no_prices}"]), \
                f"binc finance validate with a wrong effort and no prices: not the two problems in order: {got}"
            got = run_validate({"profile": "standard", "models": models})
            assert got[:2] == (1, [f"problem: {KEYS_PROBLEM_TEXT}"]), \
                f"binc finance validate with no roles key: not the one problem of the keys: {got}"

    def no_source_case() -> None:
        # Step 9: the record of a search with no result is valid, and binc finance cost names it in its last line.
        problems = finance.validate(no_source("2000-01-01"))
        assert problems == [], f"the record of a search with no result gives {problems}"
        problems = finance.validate(priced("standard", {}))
        assert problems == ["prices: models is empty, so the source must be none"], \
            f"an empty models with the source 'a price list' gives {problems}"
        one = no_source("2000-01-01")
        one["prices"]["models"] = {"fable": dict(fable_price)}
        problems = finance.validate(one)
        assert problems == ["prices: the source is none, so models must be empty"], \
            f"the source none with an entry for fable gives {problems}"

        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp).resolve()
            home, project = base / "home", base / "project"
            project.mkdir()
            state = project_state(home, project)
            save_workers(state, [(role, name, payroll_task("p1", FABLE, (100000, 200000, 1000000, 40000)))
                                 for role, name in (("machinist", "Ivo"), ("toolmaker", "Rhea"))])

            (state / "finance.json").write_text(json.dumps(no_source("2000-01-01")))
            lines = run_cost(home, project)
            found = role_lines(lines)
            assert set(found) == {"machinist", "toolmaker"} and all(f[8] == "unknown" for f in found.values()), \
                f"the record of a search with no result: not 'cost unknown' on each role line: {lines}"
            assert not any(line.startswith("total cost") for line in lines), \
                f"the record of a search with no result: a 'total cost' line: {lines}"
            assert lines[-1] == f"no prices: {step_3} found no price source on 2000-01-01", \
                f"the record of a search with no result: the last line: {lines}"

            # Old prices: cost gives the amounts, because it does not check the age.
            (state / "finance.json").write_text(json.dumps(priced_on("2000-01-01")))
            lines = run_cost(home, project)
            found = role_lines(lines)
            for role in ("machinist", "toolmaker"):
                got = amount(found[role][8]) if role in found else None
                assert got is not None and abs(got - 3.25) < 0.005, \
                    f"prices as of 2000-01-01: {role} is not 3.25: {lines}"
            assert lines[-1] == "prices as of 2000-01-01, from a price list", \
                f"prices as of 2000-01-01: the last line: {lines}"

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
            person.save(folder / f"{role.upper()}-{name}.md")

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

    probes_value = {"as_of": "2026-12-23", "models": models, "margin": 0.1, "runs": 3,
                    "roles": {"machinist": {"pick": "haiku", "effort": "high",
                                            "means": {"fable": 0.9, "opus": 0.9, "sonnet": 0.85, "haiku": 0.85}},
                              "inspector": {"pick": "sonnet", "effort": "medium",
                                            "means": {"fable": 0.8, "opus": 0.8, "sonnet": 0.75, "haiku": 0.4}}}}
    probe_picks = {"machinist": "haiku", "inspector": "sonnet"}

    def probes_key_case() -> None:
        # Stage 6: validate allows the key probes when its value is an object, and the keys problem names it.
        for name, value in (("the value that pick writes", probes_value), ("an empty object", {})):
            problems = finance.validate({**assignment("standard"), "probes": value})
            assert problems == [], f"an assignment with probes as {name} gives {problems}"
        both = {**priced("standard", {"fable": dict(fable_price)}), "probes": probes_value}
        assert finance.validate(both) == [], f"an assignment with prices and probes gives {finance.validate(both)}"
        for name, value in (("a text", "haiku"), ("a list", [probes_value]), ("null", None), ("a number", 3)):
            problems = finance.validate({**assignment("standard"), "probes": value})
            assert any("probes" in problem for problem in problems), \
                f"an assignment with probes as {name}: want a problem that names probes, got {problems}"
        extra = {**assignment("standard"), "probes": probes_value, "budget": 10}
        assert finance.validate(extra) == [KEYS_PROBLEM_TEXT], \
            f"an assignment with probes and the unknown key budget: want [{KEYS_PROBLEM_TEXT!r}], " \
            f"got {finance.validate(extra)}"
        only = {"probes": probes_value}
        assert finance.validate(only) == [KEYS_PROBLEM_TEXT], \
            f"a file with only probes is no assignment: want [{KEYS_PROBLEM_TEXT!r}], got {finance.validate(only)}"

        # load_assignment, which each cost report calls, accepts a project finance.json with probes.
        with tempfile.TemporaryDirectory() as temp:
            state = Path(temp).resolve()
            (state / "finance.json").write_text(json.dumps({**assignment("standard"), "probes": probes_value}))
            try:
                loaded = Finance(FinanceParams(state=state)).load_assignment()
            except SystemExit as error:
                raise AssertionError(f"load_assignment fails on a finance.json with probes: {error}") from None
            assert loaded is not None and loaded.get("probes") == probes_value, \
                f"load_assignment of a finance.json with probes gives {loaded}"

    def probes_of(reader: Finance) -> object:
        """Return the value of Finance.probes."""
        return reader.probes()

    def probes_read_case() -> None:
        # Stage 6: Finance.probes reads only $BINC_HOME/finance.json, and returns its probes or None.
        with payroll_base() as base:
            home, project = base / "home", base / "project"
            project.mkdir()
            state = project_state(home, project)
            state.mkdir(parents=True)
            reader = Finance(FinanceParams(state=state))
            assert probes_of(reader) is None, f"no $BINC_HOME/finance.json: Finance.probes gives {probes_of(reader)}"
            (state / "finance.json").write_text(json.dumps({**assignment("standard"), "probes": probes_value}))
            got = probes_of(Finance(FinanceParams(state=state)))
            assert got is None, f"only the project finance.json has probes: Finance.probes gives {got}, not None"
            files = {"an assignment with no probes": assignment("standard"),
                     "only the key probes": {"probes": probes_value},
                     "an assignment with prices and probes":
                         {**priced("standard", {"fable": dict(fable_price)}), "probes": probes_value}}
            for name, content in files.items():
                (home / "finance.json").write_text(json.dumps(content))
                want = content.get("probes")
                got = probes_of(Finance(FinanceParams(state=state)))
                assert got == want, f"$BINC_HOME/finance.json with {name}: Finance.probes gives {got}, not {want}"

    def run_targets(home: Path, project: Path, profile: str) -> dict[str, list[str]]:
        """Return the words of each line of `binc finance targets profile`, by role, with the BINC_HOME home."""
        result = subprocess.run([sys.executable, str(PLUGIN_DIR / "tools" / "binc"), "finance", "targets", profile],
                                cwd=project, env=case_env(BINC_HOME=str(home)), capture_output=True, text=True,
                                timeout=CASE_TIMEOUT)
        assert result.returncode == 0 and "Traceback" not in result.stderr, \
            f"binc finance targets {profile}: exit {result.returncode}, stderr {result.stderr.strip()!r}"
        lines = {line.split()[0]: line.split() for line in result.stdout.splitlines() if line.strip()}
        assert set(lines) == set(finance.roles), \
            f"binc finance targets {profile}: want one line for each role of roles.json, got {result.stdout!r}"
        return lines

    def expect_targets(home: Path, project: Path, picks: dict[str, str], what: str) -> None:
        """Assert the lines of targets under each profile, with the pick of picks as a fourth word under lean and
        standard."""
        for profile in PROFILES:
            lines = run_targets(home, project, profile)
            for role, words in lines.items():
                pick = picks.get(role) if profile != "max" else None
                want = [role, *finance.target(role, profile), *([pick] if pick else [])]
                assert words == want, f"{what}: binc finance targets {profile}: want the line {' '.join(want)!r}, " \
                                      f"got {' '.join(words)!r}"

    def targets_pick_case() -> None:
        # Stage 6: targets prints the pick of $BINC_HOME/finance.json as a fourth word, under lean and standard only.
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp).resolve()
            home, project = base / "home", base / "project"
            home.mkdir()
            project.mkdir()
            expect_targets(home, project, {}, "no $BINC_HOME/finance.json")
            state = project_state(home, project)
            state.mkdir(parents=True)
            (state / "finance.json").write_text(json.dumps({**assignment("standard"), "probes": probes_value}))
            expect_targets(home, project, {}, "only the project finance.json has probes")
            (home / "finance.json").write_text(json.dumps({"probes": probes_value}))
            expect_targets(home, project, probe_picks, "a $BINC_HOME/finance.json with only probes")
            (home / "finance.json").write_text(json.dumps({**assignment("lean"), "probes": probes_value}))
            expect_targets(home, project, probe_picks, "a $BINC_HOME/finance.json of lean with probes")
            (home / "finance.json").write_text(json.dumps(assignment("standard")))
            expect_targets(home, project, {}, "a $BINC_HOME/finance.json with no probes")

    def probes_past_case() -> None:
        # The problem of a probes that is not an object, and a $BINC_HOME/finance.json or a probes of a wrong form.
        problems = finance.validate({**assignment("standard"), "probes": "haiku"})
        assert problems == ["probes must be an object"], \
            f"probes as a text: want ['probes must be an object'], got {problems}"
        with payroll_base() as base:
            home, project = base / "home", base / "project"
            home.mkdir()
            project.mkdir()
            state = project_state(home, project)
            for name, text in (("not JSON", "{"), ("a list", json.dumps([probes_value])), ("a number", "3")):
                (home / "finance.json").write_text(text)
                got = probes_of(Finance(FinanceParams(state=state)))
                assert got is None, f"a $BINC_HOME/finance.json that is {name}: Finance.probes gives {got}, not None"
            wrong = {"not JSON": "{", "probes a list": {"probes": [probes_value]},
                     "probes.roles a list": {"probes": {**probes_value, "roles": [probe_picks]}},
                     "a role entry that is a text": {"probes": {**probes_value, "roles": probe_picks}},
                     **{f"a pick of {value!r}": {"probes": {**probes_value, "roles": {
                         role: {**probes_value["roles"][role], "pick": value} for role in probe_picks}}}
                        for value in ("", 5, None)}}
            for name, content in wrong.items():
                (home / "finance.json").write_text(content if isinstance(content, str) else json.dumps(content))
                lines = run_targets(home, project, "standard")
                long = [" ".join(words) for words in lines.values() if len(words) != 3]
                assert not long, f"binc finance targets standard with {name}: want no pick, got the lines {long}"

    failed = []
    for case in (targets_case, profiles_case, judge_case, judge_tiers_case, prices_case, cost_case,
                 prices_due_case, no_source_case, instance_cost_case, model_label_case, payroll_layout_case,
                 payroll_ledger_case, payroll_price_case, payroll_colour_case, payroll_split_case,
                 payroll_no_agent_type_case, payroll_zero_case, payroll_order_case, payroll_window_case,
                 payroll_transcript_case, probes_key_case, probes_read_case, targets_pick_case,
                 probes_past_case):
        try:
            case()
        except Exception as error:  # noqa: BLE001  # report each failing case, then fail once
            failed.append(case.__name__)
            detail = str(error) if isinstance(error, AssertionError) else traceback.format_exc()
            print(f"finance: FAIL {case.__name__}: {detail}", file=sys.stderr)
    if failed:
        sys.exit(f"finance: selftest failed: {', '.join(failed)}")
    print("finance: selftest passed")


# The payroll report that the Client approved, line by line. layout_state gives it with today of 2026-12-21.
PAYROLL_SAMPLE = """\
PAYROLL REPORT · binc_enforce · 2026-12-21
Prices: Claude API skill, as of 2026-11-03

                                       Tokens      Cost
──────────────────────────────────────────────────────────────────────────
 DESIGN                                 16.2M    $20.81   23%
 ─────────────────────────────────────────────────────────────────────────
  Architect       Zeke      Fable 5.2    8.0M    $13.55   ███████ (15%)
  Tech Leads      4         Opus 5.5     6.0M     $5.54   ███ (6%)
  Principal       Nell      Opus 5.5     2.2M     $1.72   █ (2%)

 EXECUTION                              18.5M    $16.51   18%
 ─────────────────────────────────────────────────────────────────────────
  Toolmakers      2         Opus 5.5    14.4M    $12.52   ██████ (14%)
  Machinists      2         Opus 5.5     4.1M     $3.99   ██ (4%)

 QC                                     21.7M    $25.10   28%
 ─────────────────────────────────────────────────────────────────────────
  Inspectors      28        Sonnet 5.5  11.8M    $13.84   ███████ (15%)
  Chief Insp.     2         Opus 5.5     7.5M    $11.04   ██████ (12%)
  Inspectors      14        Haiku 5.5    2.4M     $0.22   ▏ (0%)

 OFFICE                                 61.5M    $27.60   30%
 ─────────────────────────────────────────────────────────────────────────
  Chief Engineer  Wes       Opus 5.5    61.5M    $27.60   ██████████████ (30%)

 UNRECORDED                              1.4M     $1.25    1%
 ─────────────────────────────────────────────────────────────────────────
  Inspectors      -         Sonnet 5.5   1.4M     $1.25   █ (1%)

══════════════════════════════════════════════════════════════════════════
TOTAL                                  119.3M    $91.27
By model: ■ Opus 5.5 $62.41 · ■ Sonnet 5.5 $15.09 · ■ Fable 5.2 $13.55 · ■ Haiku 5.5 $0.22"""
PAYROLL_DAY = date(2026, 12, 21)
PAYROLL_PERIOD = "binc_enforce"
FABLE, OPUS, SONNET, HAIKU = "claude-fable-5-2", "claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5-20261001"
# The price of one million tokens, in the order of hr.TOKEN_KEYS. Each row of the sample costs whole cents.
PAYROLL_PRICES = {"fable": (10, 12.5, 1, 50), "opus": (4, 5, 0.25, 20), "sonnet": (2, 2.5, 0.2, 10),
                  "haiku": (0.8, 1, 0.08, 4)}
INSPECTORS = tuple(f"Ins{number:02d}" for number in range(1, 29))
# Each row of a department in the sample: the role, the model, the workers, and the counts of hr.TOKEN_KEYS.
# The 14 Inspectors of the Haiku row also have a Sonnet record, so a row counts the workers of its model only.
LAYOUT_ROWS = (
    ("architect", FABLE, ("Zeke",), (602267, 7960, 7348180, 1593)),
    ("tech-lead", OPUS, ("Wren", "Ada", "Bo", "Cy"), (1062533, 6012, 4942592, 1208)),
    ("principal", OPUS, ("Nell",), (306566, 2204, 1895104, 447)),
    ("toolmaker", OPUS, ("Rhea", "Otto"), (2345206, 14400, 12037504, 2890)),
    ("machinist", OPUS, ("Ivo", "Kai"), (779467, 4123, 3339028, 838)),
    ("inspector", SONNET, INSPECTORS, (6349813, 11800, 5436020, 2367)),
    ("chief-inspector", OPUS, ("Lena", "Moe"), (2425769, 7512, 5077216, 1503)),
    ("inspector", HAIKU, INSPECTORS[:14], (33198, 2400, 2363920, 482)),
)
LAYOUT_OFFICE = (3118626, 61480, 58287584, 12310)
LAYOUT_UNRECORDED = (535532, 1400, 862780, 288)
# The colour code of the first word of each model label, from the design of Stage 11.
COLOUR_CODES = {"Fable": 35, "Opus": 33, "Sonnet": 34, "Haiku": 32}
SGR = re.compile(r"\033\[([0-9;]*)m")
NO_PRICES_LINE = "Prices: none: do step 3 of /binc:finance"
# The one problem of an assignment with a missing or an unknown key.
KEYS_PROBLEM_TEXT = "the assignment must have the keys profile, models, and roles, and can have prices and probes"


@contextlib.contextmanager
def payroll_base() -> Iterator[Path]:
    """Yield a temporary folder. BINC_HOME is in it, and CLAUDE_CONFIG_DIR is an empty folder in it."""
    saved = {key: os.environ.get(key) for key in ("BINC_HOME", "CLAUDE_CONFIG_DIR")}
    with tempfile.TemporaryDirectory() as temp:
        base = Path(temp).resolve()
        (base / "claude-config").mkdir()
        os.environ.update(BINC_HOME=str(base / "home"), CLAUDE_CONFIG_DIR=str(base / "claude-config"))
        try:
            yield base
        finally:
            for key, value in saved.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value


def new_project(base: Path, name: str) -> tuple[Path, Path]:
    """Make a project folder under base, and return it with its state folder."""
    project = base / name
    project.mkdir()
    state = state_dir(project)
    state.mkdir(parents=True, exist_ok=True)
    return project, state


def payroll_task(period: str, model: str, counts: tuple[int, ...]) -> dict:
    return {"recorded_timestamp": "2026-12-20T12:00:00+00:00", "period": period, "metrics": {},
            "tokens": {**dict(zip(hr.TOKEN_KEYS, counts)), "model": model, "wall_s": 10},
            "did": "a task", "learned": "-", "blockers": "-"}


def split_counts(counts: tuple[int, ...], parts: int) -> list[tuple[int, ...]]:
    """Split each count into parts whole numbers that add to it."""
    return [tuple(count // parts + (1 if part < count % parts else 0) for count in counts) for part in range(parts)]


def save_worker(state: Path, role: str, name: str, log: list[dict], department: str | None = None,
                alumni: bool = False) -> Path:
    department = department or Finance().roles[role]["department"]
    folder = state / "alumni" if alumni else state / "personnel" / department
    folder.mkdir(parents=True, exist_ok=True)
    person = hr.Personnel(role=role, name=name, department=department, hired="2026-12-01",
                          status="fired 2026-12-10" if alumni else "active", log=log)
    path = folder / f"{role.upper()}-{name}.md"
    person.save(path)
    return path


def save_workers(state: Path, tasks: list[tuple[str, str, dict]]) -> None:
    """Save one worker for each role and name, with its tasks in order."""
    logs: dict[tuple[str, str], list[dict]] = {}
    for role, name, task in tasks:
        logs.setdefault((role, name), []).append(task)
    for (role, name), log in logs.items():
        save_worker(state, role, name, log)


def ledger_time(second: int) -> str:
    return f"2026-12-20T09:{second // 60:02d}:{second % 60:02d}+00:00"


def period_line(second: int, event: str, period: str) -> dict:
    return {"event_timestamp": ledger_time(second), "event": event, "period": period}


def usage_line(second: int, chief: Path, model: str, counts: tuple[int, ...]) -> dict:
    return {"event_timestamp": ledger_time(second), "event": "SessionUsage", "worker": str(chief),
            "tokens": [{**dict(zip(hr.TOKEN_KEYS, counts)), "model": model}], "until": ledger_time(second)}


def stop_line(second: int, agent_type: str | None, model: str, counts: tuple[int, ...] | None) -> dict:
    tokens = None if counts is None else {**dict(zip(hr.TOKEN_KEYS, counts)), "model": model, "wall_s": 5}
    return {"event_timestamp": ledger_time(second), "event": "SubagentStop", "agent_id": f"agent-{second}",
            "agent_type": agent_type, "worker": None, "tokens": tokens}


def write_ledger(state: Path, session: str, lines: list[dict], tail: str = "") -> None:
    """Write the ledger of a session: each line with a newline at its end, and then tail."""
    folder = state / "ledger"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{session}.jsonl").write_text("".join(json.dumps(line) + "\n" for line in lines) + tail)
    (folder / "current").write_text(session + "\n")


def payroll_assignment(prices: dict | None, source: str = "Claude API skill", as_of: str = "2026-11-03",
                       extra_models: tuple[str, ...] = ()) -> dict:
    """Return a valid standard assignment. prices maps a model name to its prices in the order of hr.TOKEN_KEYS."""
    finance = Finance()
    tier_model = {"deep": "fable", "strong": "opus", "standard": "sonnet", "light": "haiku"}
    roles = {}
    for role in finance.roles:
        tier, effort = finance.target(role, "standard")
        roles[role] = {"model": tier_model[tier], "effort": effort, "reason": f"{tier} tier"}
    result = {"profile": "standard", "models": ["fable", "opus", "sonnet", "haiku", *extra_models], "roles": roles}
    if prices is not None:
        result["prices"] = {"as_of": as_of, "source": source,
                            "models": {name: dict(zip(hr.TOKEN_KEYS, values)) for name, values in prices.items()}}
    return result


def layout_state(base: Path) -> tuple[Path, Path]:
    """Make the project of PAYROLL_SAMPLE, and return it with its state folder."""
    project, state = new_project(base, "layout")
    tasks = []
    for role, model, names, counts in LAYOUT_ROWS:
        for name, part in zip(names, split_counts(counts, len(names))):
            tasks.append((role, name, payroll_task(PAYROLL_PERIOD, model, part)))
    # A task of another period does not count.
    tasks.append(("architect", "Zeke", payroll_task("p0", FABLE, (10 ** 9,) * 4)))
    save_workers(state, [task for task in tasks if task[1] not in ("Rhea", "Otto")])
    rhea, otto = (task for role, name, task in tasks if name in ("Rhea", "Otto"))
    # Rhea has a summary record of two tasks. Otto is fired, and his file is in the alumni folder.
    halves = split_counts(tuple(rhea["tokens"][key] for key in hr.TOKEN_KEYS), 2)
    save_worker(state, "toolmaker", "Rhea", [hr.summary_record(PAYROLL_PERIOD, [
        payroll_task(PAYROLL_PERIOD, OPUS, half) for half in halves])])
    save_worker(state, "toolmaker", "Otto", [otto], alumni=True)
    chief = save_worker(state, "chief-engineer", "Wes", [], department="office")
    inspector_sonnet = next(counts for role, model, _, counts in LAYOUT_ROWS if model == SONNET)
    stop_counts = tuple(a + b for a, b in zip(inspector_sonnet, LAYOUT_UNRECORDED))
    write_ledger(state, "s1", [period_line(0, "PeriodStart", PAYROLL_PERIOD),
                               usage_line(10, chief, OPUS, LAYOUT_OFFICE),
                               stop_line(20, "binc:inspector", SONNET, stop_counts)])
    (state / "period.json").write_text(json.dumps({"name": PAYROLL_PERIOD, "start_timestamp": ledger_time(0),
                                                   "end_timestamp": None, "ended": []}))
    (state / "finance.json").write_text(json.dumps(payroll_assignment(PAYROLL_PRICES)))
    return project, state


def payroll_of(state: Path, periods: list[str] | None, today: date = PAYROLL_DAY, **flags: bool) -> list[str]:
    return Finance(FinanceParams(state=state, today=today)).payroll(periods, **flags)


def payroll_env(**extra: str) -> dict[str, str]:
    """Return the environment of a binc finance payroll run: no NO_COLOR unless extra gives one."""
    env = case_env(BINC_HOME=os.environ["BINC_HOME"], CLAUDE_CONFIG_DIR=os.environ["CLAUDE_CONFIG_DIR"])
    env.pop("NO_COLOR", None)
    env.update(extra)
    return env


def payroll_command(*args: str) -> list[str]:
    return [sys.executable, str(PLUGIN_DIR / "tools" / "binc"), "finance", "payroll", *args]


def run_payroll(project: Path, *args: str, **extra: str) -> str:
    """Run binc finance payroll in project with a pipe as stdout, and return its stdout."""
    result = subprocess.run(payroll_command(*args), cwd=project, env=payroll_env(**extra), capture_output=True,
                            encoding="utf-8", timeout=CASE_TIMEOUT)
    assert result.returncode == 0 and "Traceback" not in result.stderr, \
        f"binc finance payroll {' '.join(args)} with {extra} exits {result.returncode}: {result.stderr.strip()}"
    return result.stdout


def run_payroll_tty(project: Path, *args: str, **extra: str) -> str:
    """Run binc finance payroll in project with a terminal as stdout, and return its stdout with no carriage return."""
    import pty
    main_fd, terminal_fd = pty.openpty()
    process = subprocess.Popen(payroll_command(*args), cwd=project, env=payroll_env(**extra),
                               stdin=subprocess.DEVNULL, stdout=terminal_fd, stderr=subprocess.PIPE)
    os.close(terminal_fd)
    chunks = []
    try:
        while True:
            ready, _, _ = select.select([main_fd], [], [], CASE_TIMEOUT)
            if not ready:
                process.kill()
                process.communicate()
                raise AssertionError(f"binc finance payroll {' '.join(args)} on a terminal did not end")
            try:
                data = os.read(main_fd, 65536)
            except OSError:
                break
            if not data:
                break
            chunks.append(data)
    finally:
        os.close(main_fd)
    errors = process.communicate(timeout=CASE_TIMEOUT)[1].decode("utf-8", "replace")
    assert process.returncode == 0 and "Traceback" not in errors, \
        f"binc finance payroll {' '.join(args)} on a terminal exits {process.returncode}: {errors.strip()}"
    return b"".join(chunks).decode("utf-8").replace("\r\n", "\n")


def title_today(periods: str) -> str:
    return f"PAYROLL REPORT · {periods} · {date.today().isoformat()}"


def expect_lines(got: list[str], expected: list[str], what: str) -> None:
    """Assert that got is expected, and name the first line that differs."""
    if got == expected:
        return
    number = next((n for n, (one, other) in enumerate(zip(got, expected)) if one != other),
                  min(len(got), len(expected)))
    have = got[number] if number < len(got) else "no line"
    want = expected[number] if number < len(expected) else "no line"
    raise AssertionError(f"{what}: line {number + 1} is {have!r}, not {want!r}. The lines: {got}")


def expect_stdout(stdout: str, expected: list[str], what: str) -> None:
    """Assert that stdout is the expected lines, each with a newline at its end, byte for byte."""
    expect_lines(stdout.split("\n"), [*expected, ""], what)


def token_text(count: int) -> str:
    """Return the tokens field of a count: 8.0M from 999,950 up, 12.3K from 1,000 up, and the number below that."""
    if count >= 999_950:
        return f"{count / 1_000_000:.1f}M"
    if count >= 1000:
        return f"{count / 1000:.1f}K"
    return str(count)


def four_fields(counts: tuple[int, ...]) -> str:
    return "".join(f"{token_text(count):>9}" for count in counts)


def row_text(label: str, worker: str, model: str, counts: tuple[int, ...], cost: str, tail: str = "",
             split: bool = False) -> str:
    """Return a row of the report. tail follows the cost field, as the bar and the share."""
    fields = four_fields(counts) if split else ""
    return f"  {label:<16}{worker:<10}{model:<10}{token_text(sum(counts)):>7}{fields}{cost:>10}{tail}"


def department_text(name: str, counts: tuple[int, ...], cost: str, share: str = "", split: bool = False) -> str:
    fields = four_fields(counts) if split else ""
    line = f" {name:<37}{token_text(sum(counts)):>7}{fields}{cost:>10}"
    return f"{line}   {share:>3}" if share else line


def is_department(line: str) -> bool:
    return len(line) > 1 and line[0] == " " and line[1] not in " ─"


def block_of(lines: list[str], name: str) -> list[str]:
    """Return the lines of a block: its department line, its rule, and its rows, up to the empty line."""
    start = next((n for n, line in enumerate(lines) if is_department(line) and line.split()[0] == name), None)
    assert start is not None, f"no {name} block: {lines}"
    end = lines.index("", start) if "" in lines[start:] else len(lines)
    return lines[start:end]


def strip_codes(line: str) -> str:
    return SGR.sub("", line)


def styled(line: str) -> list[tuple[str, tuple[int, ...]]]:
    """Return each character of a line with colour codes, with the codes that are on at it."""
    result = []
    active: tuple[int, ...] = ()
    position = 0
    for match in SGR.finditer(line):
        result += [(char, active) for char in line[position:match.start()]]
        for code in [int(part) for part in match.group(1).split(";") if part] or [0]:
            active = () if code == 0 else active + (code,)
        position = match.end()
    return result + [(char, active) for char in line[position:]]


def model_code(label: str) -> tuple[int, ...]:
    code = COLOUR_CODES.get(label.split(" ")[0])
    return (code,) if code else ()


def painted(line: str, block: str | None) -> list[tuple[int, ...]]:
    """Return the codes of each character of a line with no colour, from the spans table of Stage 11."""
    codes: list[tuple[int, ...]] = [()] * len(line)

    def span(start: int, end: int, *code: int) -> None:
        codes[start:end] = [code] * (end - start)

    dim = (2,) if block == "UNRECORDED" else ()
    if line.startswith("PAYROLL REPORT"):
        span(0, len("PAYROLL REPORT"), 1)
    elif line.startswith("Prices:"):
        span(0, len(line), 2)
    elif line.startswith("TOTAL"):
        span(0, len(line), 1)
    elif line.startswith(" ─"):
        span(0, len(line), 2)
    elif line.startswith("By model: "):
        start = len("By model: ")
        for part in line[start:].split(" · "):
            label = part[2:-len(" no price")] if part.endswith(" no price") else part[2:].rsplit(" ", 1)[0]
            span(start, start + 2 + len(label), *model_code(label))
            start += len(part) + len(" · ")
    elif line.strip().startswith("Tokens") or not line.strip() or line.startswith("Note:"):
        pass
    elif line.startswith("  "):
        span(0, len(line), *dim)
        span(28, 38, *dim, *model_code(line[28:38].strip()))
        bar = next((n for n, char in enumerate(line) if char in "█▏"), None)
        if bar is not None:
            end = bar
            while end < len(line) and line[end] in "█▏":
                end += 1
            span(bar, end, *dim, *model_code(line[28:38].strip()))
    elif is_department(line):
        span(0, len(line), *((2, 1) if line.split()[0] == "UNRECORDED" else (1,)))
    return codes


def expect_colour(coloured: list[str], plain: list[str], what: str) -> None:
    """Assert that the codes add no character to plain, and that each character has the codes of its span."""
    expect_lines([strip_codes(line) for line in coloured], plain, f"{what}, with each colour code removed")
    block = None
    for number, (line, text) in enumerate(zip(coloured, plain)):
        if is_department(text):
            block = text.split()[0]
        got = styled(line)
        expected = list(zip(text, painted(text, block)))
        if got != expected:
            column = next(n for n, (one, other) in enumerate(zip(got, expected)) if one != other)
            raise AssertionError(f"{what}: line {number + 1}, character {column + 1} {text[column]!r} has the "
                                 f"codes {got[column][1]}, not {expected[column][1]}: {line!r}")


def model_label_case() -> None:
    """Stage 11: model_label gives the words of a model ID with capitals, then its version."""
    for model, label in (("claude-fable-5-2", "Fable 5.2"), ("claude-haiku-4-5-20251001", "Haiku 4.5"),
                         ("claude-3-5-sonnet-20241022", "Sonnet 3.5"), ("claude-opus-5-5", "Opus 5.5"),
                         ("fable", "Fable"), ("-", "-"), ("claude", "claude")):
        got = model_label(model)
        assert got == label, f"model_label({model!r}) gives {got!r}, not {label!r}"


def payroll_layout_case() -> None:
    """Stage 11: the report of layout_state is PAYROLL_SAMPLE, and the command prints it after its title line."""
    with payroll_base() as base:
        project, state = layout_state(base)
        expected = PAYROLL_SAMPLE.split("\n")
        expect_lines(payroll_of(state, [PAYROLL_PERIOD]), expected, "Finance.payroll(['binc_enforce'])")
        title = title_today(PAYROLL_PERIOD)
        expect_stdout(run_payroll(project), [title, *expected[1:]], "binc finance payroll")
        expect_stdout(run_payroll(project, "--period", PAYROLL_PERIOD, PYTHONIOENCODING="ascii"),
                      [title, *expected[1:]], "binc finance payroll --period binc_enforce, with an ASCII stdout")


def payroll_ledger_case() -> None:
    """Stage 11: the OFFICE and UNRECORDED blocks count the ledger lines in the windows of the periods."""
    with payroll_base() as base:
        project, state = new_project(base, "windows")
        chief = save_worker(state, "chief-engineer", "Wes", [], department="office")

        def usage(second: int, *counts: int) -> dict:
            return usage_line(second, chief, OPUS, counts)

        # The input counts of p0 are powers of 2, so the sum shows each line that counts. p1 counts cache_write.
        write_ledger(state, "s1", [
            usage(0, 1, 0, 0, 0), usage(10, 2, 0, 0, 0), period_line(10, "PeriodStart", "p0"), usage(20, 4, 0, 0, 0),
            usage(30, 8, 0, 0, 0), period_line(30, "PeriodEnd", "p0"), usage(40, 16, 0, 0, 0),
            period_line(50, "PeriodStart", "p0"), usage(60, 32, 0, 0, 0), period_line(70, "PeriodEnd", "p0"),
            usage(80, 64, 0, 0, 0), period_line(120, "PeriodStart", "p1"), usage(130, 0, 1, 0, 0),
            usage(200, 0, 2, 0, 0)])
        partial = json.dumps(usage(26, 512, 0, 0, 0))
        write_ledger(state, "s2", [usage(25, 128, 0, 0, 0), usage(45, 256, 0, 0, 0), usage(300, 0, 4, 0, 0)],
                     tail=partial[:len(partial) // 2])
        for periods, counts, what in (
                (["p0"], (172, 0, 0, 0), "p0 counts 4, 8, and 32 of s1 and 128 of s2, in its two windows"),
                (["p1"], (0, 7, 0, 0), "p1 has no end, so it counts each later line of s1 and s2"),
                (["p0", "p1"], (172, 7, 0, 0), "p0 and p1 add their lines")):
            lines = payroll_of(state, periods, split=True)
            expected = [department_text("OFFICE", counts, "no price", split=True), " " + "─" * 109,
                        row_text("Chief Engineer", "Wes", "Opus 5.5", counts, "no price", split=True)]
            got = block_of(lines, "OFFICE")
            got[0] = got[0].rstrip()
            expect_lines(got, expected, f"the OFFICE block of Finance.payroll({periods}, split=True): {what}")
            assert not [line for line in lines if line.startswith("Note:")], \
                f"Finance.payroll({periods}): a Note line, but each period starts in the ledger: {lines}"
        lines = run_payroll(project, "--period", "p0", "--period", "p1", "--tokens").split("\n")
        assert lines[0] == title_today("p0, p1"), \
            f"binc finance payroll --period p0 --period p1: the title {lines[0]!r}"
        row = row_text("Chief Engineer", "Wes", "Opus 5.5", (172, 7, 0, 0), "no price", split=True)
        assert row in lines, f"binc finance payroll --period p0 --period p1 --tokens has no row {row!r}: {lines}"

        project, state = new_project(base, "unrecorded")
        save_workers(state, [
            ("machinist", "Ivo", payroll_task("u", OPUS, (10, 20, 30, 40))),
            ("inspector", "Ada", payroll_task("u", SONNET, (1, 1, 1, 1))),
            ("inspector", "Bo", payroll_task("u", SONNET, (0, 1, 2, 3))),
            ("inspector", "Ada", payroll_task("old", SONNET, (100, 0, 0, 0))),
            ("toolmaker", "Rhea", payroll_task("u", OPUS, (50, 50, 50, 50))),
            ("architect", "Zeke", payroll_task("u", FABLE, (100, 100, 100, 100))),
            ("researcher", "Bartholomew", payroll_task("u", FABLE, (3, 0, 0, 0))),
            ("project-manager", "Pam", payroll_task("u", OPUS, (9, 0, 0, 0))),
            ("process-engineer", "Pru", payroll_task("u", OPUS, (2, 0, 0, 0))),
            ("machinist", "Ivo", payroll_task("v", OPUS, (10, 20, 30, 40))),
            ("architect", "Zeke", payroll_task("v", FABLE, (100, 100, 100, 100))),
            ("machinist", "Ivo", payroll_task("ghost", OPUS, (1, 0, 0, 0)))])
        write_ledger(state, "s1", [
            stop_line(0, "binc:inspector", SONNET, (1000, 0, 0, 0)), period_line(10, "PeriodStart", "u"),
            stop_line(20, "binc:machinist", OPUS, (10, 20, 30, 40)),
            stop_line(21, "binc:inspector", SONNET, (51, 100, 150, 200)),
            stop_line(22, "binc:inspector", SONNET, (51, 104, 156, 208)),
            stop_line(23, "binc:toolmaker", OPUS, (70, 10, 50, 90)),
            stop_line(24, "binc:architect", FABLE, (1, 1, 1, 1)),
            stop_line(25, "binc:machinist", HAIKU, (5, 0, 0, 0)),
            stop_line(26, "general-purpose", SONNET, (7, 0, 0, 0)),
            stop_line(27, "Explore", SONNET, None),
            stop_line(28, "statusline-setup-extra", SONNET, (3, 0, 0, 0)),
            stop_line(29, "binc:foreman", SONNET, (2, 0, 0, 0)),
            stop_line(30, "binc:project-manager", SONNET, (1, 0, 0, 0)),
            period_line(50, "PeriodEnd", "u")])
        write_ledger(state, "s2", [period_line(100, "PeriodStart", "v"),
                                   stop_line(110, "binc:machinist", OPUS, (10, 20, 30, 40)),
                                   stop_line(111, "binc:architect", FABLE, (1, 1, 1, 1))])
        lines = payroll_of(state, ["u"], split=True)
        rows = (("Inspectors", "Sonnet 5.5", (101, 202, 303, 404)), ("Toolmakers", "Opus 5.5", (20, 0, 0, 40)),
                ("general-purpose", "Sonnet 5.5", (7, 0, 0, 0)), ("Machinists", "Haiku 5.5", (5, 0, 0, 0)),
                ("statusline-setu", "Sonnet 5.5", (3, 0, 0, 0)), ("Foremen", "Sonnet 5.5", (2, 0, 0, 0)),
                ("Project Mgrs.", "Sonnet 5.5", (1, 0, 0, 0)))
        expected = [department_text("UNRECORDED", (139, 202, 303, 444), "no price", split=True), " " + "─" * 109,
                    *(row_text(label, "-", model, counts, "no price", split=True) for label, model, counts in rows)]
        got = block_of(lines, "UNRECORDED")
        got[0] = got[0].rstrip()
        expect_lines(got, expected, "the UNRECORDED block of Finance.payroll(['u'], split=True), the difference of "
                                    "each count of each agent type and model, each below 0 as 0")
        names = [line.split()[0] for line in lines if is_department(line)]
        assert names == ["DESIGN", "EXECUTION", "QC", "PM", "HR", "UNRECORDED"], \
            f"Finance.payroll(['u']): the blocks are not in the order of the first role of each department in " \
            f"roles.json: {names}"
        for prefix in (f"  {'Researcher':<16}{'Bartholom':<10}{'Fable 5.2':<10}", f"  {'Project Mgr.':<16}Pam  ",
                       f"  {'Process Eng.':<16}Pru  "):
            assert any(line.startswith(prefix) for line in lines), \
                f"Finance.payroll(['u']): no row starts with {prefix!r}: {lines}"

        lines = payroll_of(state, ["v"])
        assert not any(is_department(line) and line.split()[0] == "UNRECORDED" for line in lines), \
            f"Finance.payroll(['v']): ledger sums equal to or below the record sums give an UNRECORDED block: {lines}"
        lines = payroll_of(state, ["ghost"])
        note = "Note: the ledger has no start of the period ghost"
        assert lines[-1] == note and lines[-2].startswith("By model: "), \
            f"Finance.payroll(['ghost']): the last two lines are not the By model line and {note!r}: {lines}"
        assert any(line.startswith(f"  {'Machinist':<16}{'Ivo':<10}{'Opus 5.5':<10}") for line in lines), \
            f"Finance.payroll(['ghost']): no Machinist row from the task records: {lines}"
        # Stage 12: with a SessionUsage line in the window of u, s1 gets no Note line of a transcript.
        with open(state / "ledger" / "s1.jsonl", "a") as out:
            chief = state / "personnel" / "office" / "CHIEF-ENGINEER-Wes.md"
            out.write(json.dumps(usage_line(40, chief, OPUS, (1, 0, 0, 0))) + "\n")
        lines = payroll_of(state, ["u", "ghost"])
        notes = [line for line in lines if line.startswith("Note:")]
        assert notes == [note] and lines[-1] == note, \
            f"Finance.payroll(['u', 'ghost']): not one Note line for ghost, at the end: {lines}"


def price_state(base: Path, name: str, prices: dict | None, **assignment: str) -> tuple[Path, Path]:
    """Make a project with four design rows and one execution row, and return it with its state folder.

    finance.json holds prices, as payroll_assignment writes it. With prices of None, it has no prices key.
    """
    project, state = new_project(base, name)
    save_workers(state, [("principal", "Nell", payroll_task("p1", OPUS, (3_500_000, 0, 0, 0))),
                         ("tech-lead", "Wren", payroll_task("p1", OPUS, (625_000, 0, 0, 0))),
                         ("researcher", "Pia", payroll_task("p1", FABLE, (5_040_000, 0, 0, 0))),
                         ("architect", "Zeke", payroll_task("p1", FABLE, (3_000_000, 0, 0, 0))),
                         ("machinist", "Ivo", payroll_task("p1", OPUS, (875_000, 0, 0, 0)))])
    write_ledger(state, "s1", [period_line(0, "PeriodStart", "p1")])
    (state / "finance.json").write_text(json.dumps(payroll_assignment(prices, **assignment)))
    return project, state


def payroll_price_case() -> None:
    """Stage 11: a model with no price, a finance.json with no prices, and a state folder with no worker."""
    head = ["", f"{'Tokens':>45}{'Cost':>10}", "─" * 74]
    rule = " " + "─" * 73
    with payroll_base() as base:
        project, state = price_state(base, "one-price", {"opus": PAYROLL_PRICES["opus"]}, source="a price list",
                                     as_of="2026-12-01")
        # The title has FinanceParams.today, not the date of the host.
        expected = [
            "PAYROLL REPORT · p1 · 2031-05-06", "Prices: a price list, as of 2026-12-01", *head,
            department_text("DESIGN", (12_165_000,), "$16.50", "83%"), rule,
            row_text("Principal", "Nell", "Opus 5.5", (3_500_000,), "$14.00", f"   {'█' * 14} (70%)"),
            row_text("Tech Lead", "Wren", "Opus 5.5", (625_000,), "$2.50", "   ███ (13%)"),
            row_text("Researcher", "Pia", "Fable 5.2", (5_040_000,), "no price"),
            row_text("Architect", "Zeke", "Fable 5.2", (3_000_000,), "no price"), "",
            department_text("EXECUTION", (875_000,), "$3.50", "18%"), rule,
            row_text("Machinist", "Ivo", "Opus 5.5", (875_000,), "$3.50", "   ████ (18%)"), "",
            "═" * 74, f"{'TOTAL':<38}{'13.0M':>7}{'$20.00':>10}",
            "By model: ■ Opus 5.5 $20.00 · ■ Fable 5.2 no price"]
        expect_lines(payroll_of(state, ["p1"], date(2031, 5, 6)), expected,
                     "Finance.payroll(['p1']) with no price for fable, and today of 2031-05-06")
        lines = payroll_of(state, ["p1"], split=True)
        row = row_text("Architect", "Zeke", "Fable 5.2", (3_000_000, 0, 0, 0), "no price", split=True)
        assert row in lines, f"Finance.payroll(['p1'], split=True) has no row {row!r}: {lines}"

        project, state = price_state(base, "no-prices", None)
        lines = payroll_of(state, ["p1"])
        assert lines[1] == NO_PRICES_LINE, f"no prices in finance.json: the second line is {lines[1]!r}: {lines}"
        assert not any("%" in line or "█" in line or "▏" in line for line in lines), \
            f"no prices in finance.json: a line has a share or a bar: {lines}"
        rows = [row_text("Researcher", "Pia", "Fable 5.2", (5_040_000,), "no price"),
                row_text("Principal", "Nell", "Opus 5.5", (3_500_000,), "no price"),
                row_text("Architect", "Zeke", "Fable 5.2", (3_000_000,), "no price"),
                row_text("Tech Lead", "Wren", "Opus 5.5", (625_000,), "no price")]
        got = block_of(lines, "DESIGN")
        got[0] = got[0].rstrip()
        expect_lines(got, [department_text("DESIGN", (12_165_000,), "no price"), rule, *rows],
                     "no prices in finance.json: the DESIGN block, the most tokens first")
        total = f"{'TOTAL':<38}{'13.0M':>7}{'no price':>10}"
        assert total in lines, f"no prices in finance.json: no line {total!r}: {lines}"
        by_model = next((line for line in lines if line.startswith("By model: ")), "")
        assert sorted(by_model[len("By model: "):].split(" · ")) == ["■ Fable 5.2 no price", "■ Opus 5.5 no price"], \
            f"no prices in finance.json: the By model line is not 'no price' for each model: {lines}"
        (state / "finance.json").unlink()
        lines = payroll_of(state, ["p1"])
        assert lines[1] == NO_PRICES_LINE, f"no finance.json: the second line is {lines[1]!r}: {lines}"

        project, state = price_state(base, "no-source", {}, source="none", as_of="2000-01-01")
        lines = payroll_of(state, ["p1"])
        assert lines[1] == "Prices: none, as of 2000-01-01", \
            f"the record of a search with no result: the second line is {lines[1]!r}: {lines}"
        assert not any("$" in line or "%" in line for line in lines), \
            f"the record of a search with no result: a line has an amount or a share: {lines}"

        project, state = new_project(base, "empty")
        expected = ["PAYROLL REPORT · all tasks · " + date.today().isoformat(), NO_PRICES_LINE, *head, "═" * 74,
                    f"{'TOTAL':<38}{'0':>7}{'$0.00':>10}"]
        expect_stdout(run_payroll(project), expected, "binc finance payroll with no worker, no ledger, and no period")


def payroll_colour_case() -> None:
    """Stage 11: use_colour, the colour codes of each span, and the colour rule of the command."""
    for mode, terminal, environ, colour in (
            ("never", True, {}, False), ("always", False, {}, True), ("always", False, {"NO_COLOR": "1"}, True),
            ("auto", True, {}, True), ("auto", True, {"NO_COLOR": ""}, True), ("auto", True, {"NO_COLOR": "1"}, False),
            ("auto", False, {}, False)):
        got = use_colour(mode, terminal, environ)
        assert got is colour, f"use_colour({mode!r}, {terminal}, {environ}) gives {got!r}, not {colour}"
    plain = PAYROLL_SAMPLE.split("\n")
    with payroll_base() as base:
        project, state = layout_state(base)
        coloured = payroll_of(state, [PAYROLL_PERIOD], colour=True)
        expect_colour(coloured, plain, "Finance.payroll(['binc_enforce'], colour=True)")
        architect = ("  Architect       Zeke      \033[35mFable 5.2 \033[0m   8.0M    $13.55   "
                     "\033[35m███████\033[0m (15%)")
        for text in (architect, "\033[1mPAYROLL REPORT\033[0m", "\033[33m■ Opus 5.5\033[0m $62.41"):
            assert any(text in line for line in coloured), \
                f"Finance.payroll(['binc_enforce'], colour=True) has no {text!r}: {coloured}"
        starts = {"Prices:": "\033[2m", "DESIGN": "\033[1m", "TOTAL": "\033[1m", "UNRECORDED": "\033[2;1m"}
        for word, code in starts.items():
            line = next(line for line in coloured if strip_codes(line).split()[:1] == [word])
            assert line.startswith(code), f"the {word} line does not start with {code!r}: {line!r}"
        unrecorded = block_of([strip_codes(line) for line in coloured], "UNRECORDED")[2]
        row = coloured[plain.index(unrecorded)]
        assert "\033[2;34mSonnet 5.5" in row, f"the UNRECORDED row has no '\\033[2;34mSonnet 5.5': {row!r}"

        title = title_today(PAYROLL_PERIOD)
        for args, extra, what in (((), {}, "no option"), ((), {"NO_COLOR": "1"}, "NO_COLOR=1"),
                                  (("--color", "never"), {}, "--color never")):
            stdout = run_payroll(project, *args, **extra)
            assert "\033" not in stdout, f"binc finance payroll with {what} and a pipe prints an escape: {stdout!r}"
            expect_stdout(stdout, [title, *plain[1:]], f"binc finance payroll with {what} and a pipe")
        for extra in ({}, {"NO_COLOR": "1"}):
            lines = run_payroll(project, "--color", "always", **extra).split("\n")
            assert strip_codes(lines[0]) == title, f"binc finance payroll --color always: the title {lines[0]!r}"
            expect_lines(lines[1:], [*coloured[1:], ""], f"binc finance payroll --color always with {extra}")
        lines = run_payroll_tty(project).split("\n")
        expect_lines(lines[1:], [*coloured[1:], ""], "binc finance payroll on a terminal")
        for value in ("1", "x"):
            stdout = run_payroll_tty(project, NO_COLOR=value)
            assert "\033" not in stdout, f"binc finance payroll on a terminal with NO_COLOR={value} prints an escape"

        project, state = new_project(base, "mystery")
        save_workers(state, [("machinist", "Ivo", payroll_task("p1", "claude-mystery-1-0", (1_000_000, 0, 0, 0))),
                             ("architect", "Zeke", payroll_task("p1", FABLE, (2_000_000, 0, 0, 0)))])
        write_ledger(state, "s1", [period_line(0, "PeriodStart", "p1")])
        (state / "finance.json").write_text(json.dumps(payroll_assignment(
            {"opus": PAYROLL_PRICES["opus"], "mystery": (1, 1, 1, 1)}, extra_models=("mystery",))))
        coloured = payroll_of(state, ["p1"], colour=True)
        row = next((line for line in coloured if line.startswith("  Machinist")), None)
        assert row is not None and "\033" not in row, \
            f"the row of Mystery 1.0, a model with no entry in PAYROLL_COLOURS, has an escape: {coloured}"
        expect_colour(coloured, payroll_of(state, ["p1"]), "Finance.payroll(['p1'], colour=True), Mystery and Fable")


def payroll_split_case() -> None:
    """Stage 11: split adds the four token counts after character 45 of the head, each count line, and TOTAL."""
    plain = PAYROLL_SAMPLE.split("\n")
    rows = [counts for _, _, _, counts in LAYOUT_ROWS]
    blocks = [rows[0:3], rows[3:5], rows[5:8], [LAYOUT_OFFICE], [LAYOUT_UNRECORDED]]
    # The counts of each line of the sample with counts, in order: each department line, then its rows.
    counted = []
    for block in blocks:
        counted += [tuple(map(sum, zip(*block))), *block]
    counted.append(tuple(map(sum, zip(*rows, LAYOUT_OFFICE, LAYOUT_UNRECORDED))))
    with payroll_base() as base:
        project, state = layout_state(base)
        lines = payroll_of(state, [PAYROLL_PERIOD], split=True)
        assert len(lines) == len(plain), f"split=True gives {len(lines)} lines, not {len(plain)}: {lines}"
        head = f"{'Input':>9}{'Cache wr':>9}{'Cache rd':>9}{'Output':>9}"
        remaining = iter(counted)
        for number, (line, text) in enumerate(zip(lines, plain)):
            where = f"Finance.payroll(['binc_enforce'], split=True), line {number + 1}"
            if text.strip().startswith("Tokens"):
                fields = head
            elif is_department(text) or text.startswith(("  ", "TOTAL")):
                fields = four_fields(next(remaining))
            elif text and set(text.strip()) in ({"─"}, {"═"}):
                rule = " " + "─" * 109 if text.startswith(" ") else text[0] * 110
                assert line == rule, f"{where} is {line!r}, not the rule of 110 characters {rule!r}"
                continue
            else:
                assert line == text, f"{where} is {line!r}, not {text!r}"
                continue
            assert line[:45] + line[81:] == text and line[45:81] == fields, \
                f"{where} is {line!r}, not {text[:45] + fields + text[45:]!r}"
        expect_colour(payroll_of(state, [PAYROLL_PERIOD], colour=True, split=True), lines,
                      "Finance.payroll(['binc_enforce'], colour=True, split=True)")
        stdout = run_payroll(project, "--tokens")
        expect_stdout(stdout, [title_today(PAYROLL_PERIOD), *lines[1:]], "binc finance payroll --tokens")

        project, state = new_project(base, "forms")
        save_workers(state, [("toolmaker", "Rhea", payroll_task("p1", OPUS, (999, 1500, 2_000_000, 30_000_000))),
                             ("machinist", "Ivo", payroll_task("p1", OPUS, (999_949, 999_950, 0, 1000)))])
        write_ledger(state, "s1", [period_line(0, "PeriodStart", "p1")])
        lines = payroll_of(state, ["p1"], split=True)
        for start, fields in (("  Toolmaker", f"{'32.0M':>7}{'999':>9}{'1.5K':>9}{'2.0M':>9}{'30.0M':>9}"),
                              ("  Machinist", f"{'2.0M':>7}{'999.9K':>9}{'1.0M':>9}{'0':>9}{'1.0K':>9}")):
            row = next((line for line in lines if line.startswith(start)), "")
            assert row[38:81] == fields, f"Finance.payroll(['p1'], split=True): the {start.strip()} row does not " \
                                         f"hold {fields!r} from character 39: {row!r}"


def payroll_no_agent_type_case() -> None:
    """Stage 11: a SubagentStop line with no agent_type, null or no key, counts in the UNRECORDED row of -."""
    with payroll_base() as base:
        project, state = new_project(base, "no-agent-type")
        keyless = stop_line(30, None, SONNET, (2, 0, 0, 0))
        del keyless["agent_type"]
        write_ledger(state, "s1", [period_line(10, "PeriodStart", "p1"), stop_line(20, None, SONNET, (5, 0, 0, 0)),
                                   keyless])
        expected = [department_text("UNRECORDED", (7,), "no price"), " " + "─" * 73,
                    row_text("-", "-", "Sonnet 5.5", (7,), "no price")]
        expect_lines(block_of(payroll_of(state, ["p1"]), "UNRECORDED"), expected,
                     "the UNRECORDED block of Finance.payroll(['p1']), two SubagentStop lines with no agent_type")


def payroll_zero_case() -> None:
    """Stage 11: when the priced rows cost $0, each share is 0% and each bar is the short bar."""
    with payroll_base() as base:
        project, state = new_project(base, "zero")
        save_workers(state, [("machinist", "Ivo", payroll_task("p1", OPUS, (1000, 0, 0, 0))),
                             ("toolmaker", "Rhea", payroll_task("p1", OPUS, (2000, 0, 0, 0)))])
        write_ledger(state, "s1", [period_line(0, "PeriodStart", "p1")])
        (state / "finance.json").write_text(json.dumps(payroll_assignment({"opus": (0, 0, 0, 0)})))
        expected = [
            "PAYROLL REPORT · p1 · 2026-12-21", "Prices: Claude API skill, as of 2026-11-03", "",
            f"{'Tokens':>45}{'Cost':>10}", "─" * 74, department_text("EXECUTION", (3000,), "$0.00", "0%"),
            " " + "─" * 73, row_text("Machinist", "Ivo", "Opus 5.5", (1000,), "$0.00", "   ▏ (0%)"),
            row_text("Toolmaker", "Rhea", "Opus 5.5", (2000,), "$0.00", "   ▏ (0%)"), "", "═" * 74,
            f"{'TOTAL':<38}{'3.0K':>7}{'$0.00':>10}", "By model: ■ Opus 5.5 $0.00"]
        expect_lines(payroll_of(state, ["p1"]), expected, "Finance.payroll(['p1']) with a price of 0 for opus")


def payroll_order_case() -> None:
    """Stage 11: ties of cost or tokens sort by label, then by model_label. By model puts each unpriced model last.

    The unpriced models in By model go with the most tokens first, and a tie by label. The records hold each
    tie in the other order: a file in alumni comes first, and Ivo and Ada each have the later model label first.
    The model IDs sort in the other order too: claude-1-zeta before claude-alpha-1. In the tie of Machinist and
    Toolmaker, the label and the model label give two different orders.
    """
    with payroll_base() as base:
        project, state = new_project(base, "order")
        save_worker(state, "tech-lead", "Wren", [payroll_task("p1", OPUS, (250_000, 0, 0, 0))], alumni=True)
        save_worker(state, "researcher", "Pia", [payroll_task("p1", FABLE, (1_000_000, 0, 0, 0))], alumni=True)
        save_workers(state, [
            ("architect", "Zeke", payroll_task("p1", OPUS, (250_000, 0, 0, 0))),
            ("principal", "Nell", payroll_task("p1", FABLE, (1_000_000, 0, 0, 0))),
            ("machinist", "Ivo", payroll_task("p1", "claude-1-zeta", (3_000_000, 0, 0, 0))),
            ("machinist", "Ivo", payroll_task("p1", "claude-alpha-1", (3_000_000, 0, 0, 0))),
            ("toolmaker", "Rhea", payroll_task("p1", FABLE, (3_000_000, 0, 0, 0))),
            ("inspector", "Ada", payroll_task("p1", "claude-3-5-sonnet-20241022", (1_000_000, 0, 0, 0))),
            ("inspector", "Ada", payroll_task("p1", "claude-haiku-4-5", (2_000_000, 0, 0, 0)))])
        write_ledger(state, "s1", [period_line(0, "PeriodStart", "p1")])
        prices = {"opus": PAYROLL_PRICES["opus"], "sonnet": PAYROLL_PRICES["sonnet"], "haiku": (1, 1.25, 0.1, 5)}
        (state / "finance.json").write_text(json.dumps(payroll_assignment(prices)))
        rule = " " + "─" * 73
        expected = [
            "PAYROLL REPORT · p1 · 2026-12-21", "Prices: Claude API skill, as of 2026-11-03", "",
            f"{'Tokens':>45}{'Cost':>10}", "─" * 74,
            department_text("DESIGN", (2_500_000,), "$2.00", "33%"), rule,
            row_text("Architect", "Zeke", "Opus 5.5", (250_000,), "$1.00", "   ███████ (17%)"),
            row_text("Tech Lead", "Wren", "Opus 5.5", (250_000,), "$1.00", "   ███████ (17%)"),
            row_text("Principal", "Nell", "Fable 5.2", (1_000_000,), "no price"),
            row_text("Researcher", "Pia", "Fable 5.2", (1_000_000,), "no price"), "",
            department_text("EXECUTION", (9_000_000,), "no price"), rule,
            row_text("Machinist", "Ivo", "Alpha 1", (3_000_000,), "no price"),
            row_text("Machinist", "Ivo", "Zeta 1", (3_000_000,), "no price"),
            row_text("Toolmaker", "Rhea", "Fable 5.2", (3_000_000,), "no price"), "",
            department_text("QC", (3_000_000,), "$4.00", "67%"), rule,
            row_text("Inspector", "Ada", "Haiku 4.5", (2_000_000,), "$2.00", f"   {'█' * 14} (33%)"),
            row_text("Inspector", "Ada", "Sonnet 3.5", (1_000_000,), "$2.00", f"   {'█' * 14} (33%)"), "",
            "═" * 74, f"{'TOTAL':<38}{'14.5M':>7}{'$6.00':>10}",
            "By model: ■ Haiku 4.5 $2.00 · ■ Opus 5.5 $2.00 · ■ Sonnet 3.5 $2.00 · ■ Fable 5.2 no price · "
            "■ Alpha 1 no price · ■ Zeta 1 no price"]
        expect_lines(payroll_of(state, ["p1"]), expected, "Finance.payroll(['p1']) with ties of cost and of tokens")


def payroll_window_case() -> None:
    """Stage 11: an end in another ledger closes a window, and an end just before a start in its second does not."""
    with payroll_base() as base:
        project, state = new_project(base, "ends")
        chief = save_worker(state, "chief-engineer", "Wes", [], department="office")

        def usage(second: int, count: int) -> dict:
            return usage_line(second, chief, OPUS, (count, 0, 0, 0))

        # The input counts are powers of 2, so the sum shows each line that counts.
        write_ledger(state, "s1", [
            period_line(10, "PeriodStart", "p"), usage(20, 1), usage(60, 4), period_line(100, "PeriodStart", "q"),
            usage(105, 8), period_line(120, "PeriodEnd", "q"), period_line(120, "PeriodStart", "q"), usage(130, 16)])
        write_ledger(state, "s2", [usage(30, 2), period_line(50, "PeriodEnd", "p")])
        for period, count, what in (
                ("p", 3, "the PeriodEnd of p in s2 closes the window of its PeriodStart in s1"),
                ("q", 24, "the PeriodEnd of q just before its second PeriodStart, in the same second, does not "
                          "close the second window")):
            lines = payroll_of(state, [period], split=True)
            row = row_text("Chief Engineer", "Wes", "Opus 5.5", (count, 0, 0, 0), "no price", split=True)
            assert row in lines, f"Finance.payroll(['{period}'], split=True) has no row {row!r}: {what}: {lines}"


def chat_time(second: int, millisecond: int = 0) -> str:
    """Return the time text of a transcript line, on the clock of ledger_time: 2026-12-20T09:00:10.001Z."""
    return f"2026-12-20T09:{second // 60:02d}:{second % 60:02d}.{millisecond:03d}Z"


def seeded(seed: int) -> tuple[int, int, int, int]:
    """Return the four token counts of a message with seed: seed, 3 seed, 5 seed, and 7 seed."""
    return seed, 3 * seed, 5 * seed, 7 * seed


def chat_line(second: int, millisecond: int, message_id: str, model: str, seed: int) -> str:
    """Return one line of the transcript of a main session: a message of model with the counts seeded(seed)."""
    record = {"type": "assistant", "timestamp": chat_time(second, millisecond), "message": {
        "id": message_id, "model": model, "role": "assistant",
        "usage": dict(zip(hr.TOKEN_KEYS.values(), seeded(seed)))}}
    return json.dumps(record) + "\n"


def write_transcript(session: str, lines: list[str]) -> Path:
    """Write the transcript of a session to projects/x/<session>.jsonl in CLAUDE_CONFIG_DIR, and return its path."""
    path = Path(os.environ["CLAUDE_CONFIG_DIR"]) / "projects" / "x" / f"{session}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(lines))
    return path


def transcript_note(session: str) -> str:
    return f"Note: session {session}: the tokens of the Chief Engineer come from the transcript"


def no_transcript_note(session: str) -> str:
    return f"Note: session {session}: no transcript, so the report has no tokens of its Chief Engineer"


def office_report(periods: str, rows: list[tuple[str, str, tuple[int, ...]]], notes: list[str]) -> list[str]:
    """Return the report of Finance.payroll with split=True and no prices, with OFFICE as its only block.

    Each row is a worker, a model label, and four counts. The row with the most tokens comes first.
    """
    total = tuple(sum(counts[number] for _, _, counts in rows) for number in range(4))
    lines = [f"PAYROLL REPORT · {periods} · {PAYROLL_DAY.isoformat()}", NO_PRICES_LINE, "",
             f"{'Tokens':>45}{'Input':>9}{'Cache wr':>9}{'Cache rd':>9}{'Output':>9}{'Cost':>10}", "─" * 110]
    if rows:
        lines += [department_text("OFFICE", total, "no price", split=True), " " + "─" * 109,
                  *(row_text("Chief Engineer", worker, model, counts, "no price", split=True)
                    for worker, model, counts in rows), ""]
    cost = "no price" if rows else "$0.00"
    lines += ["═" * 110, f"{'TOTAL':<38}{token_text(sum(total)):>7}{four_fields(total)}{cost:>10}"]
    if rows:
        lines.append("By model: " + " · ".join(f"■ {model} no price" for _, model, _ in rows))
    return lines + notes


# The ledger of a session with lines in the windows of p1 and p2, and no SessionUsage line.
# p1 is from 09:00:10 to 09:01:00, and p2 is from 09:02:00 to 09:03:00.
TRANSCRIPT_LEDGER = (
    period_line(10, "PeriodStart", "p1"), stop_line(20, "Explore", SONNET, None), period_line(60, "PeriodEnd", "p1"),
    period_line(120, "PeriodStart", "p2"), stop_line(130, "Explore", SONNET, None),
    period_line(180, "PeriodEnd", "p2"))
# c2 is at the start of p1, c3 one millisecond after it, c6 at the end of p1, and c7 one millisecond after it.
TRANSCRIPT_CHAT = (
    chat_line(5, 0, "c1", OPUS, 1), chat_line(10, 0, "c2", OPUS, 2), chat_line(10, 1, "c3", OPUS, 4),
    chat_line(30, 0, "c4", SONNET, 16), chat_line(40, 0, "c5", OPUS, 8), chat_line(60, 0, "c6", OPUS, 32),
    chat_line(60, 1, "c7", OPUS, 64), chat_line(90, 0, "c8", SONNET, 128), chat_line(150, 0, "c9", OPUS, 256))


def payroll_transcript_case() -> None:
    """Stage 12: a session with ledger lines and no SessionUsage line in a window adds the tokens of its transcript.

    The seed of each message is another power of 2, so the counts of a row show each message that counts.
    """
    with payroll_base() as base:
        project, state = new_project(base, "transcript")
        save_worker(state, "chief-engineer", "Wes", [], department="office")
        write_ledger(state, "s1", list(TRANSCRIPT_LEDGER))
        write_transcript("s1", list(TRANSCRIPT_CHAT))
        expected = office_report("p1", [("Wes", "Opus 5.5", seeded(4 + 8 + 32)), ("Wes", "Sonnet 5.5", seeded(16))],
                                 [transcript_note("s1")])
        expect_lines(payroll_of(state, ["p1"], split=True), expected,
                     "Finance.payroll(['p1'], split=True), a session with a transcript and no SessionUsage line: "
                     "c3 one millisecond after the start, c4, c5, and c6 at the end count, and c1 before the start and c2 at the start, "
                     "c7, c8, and c9 do not. The Note line follows the By model line")
        expect_stdout(run_payroll(project, "--period", "p1", "--tokens"), [title_today("p1"), *expected[1:]],
                      "binc finance payroll --period p1 --tokens, a session with a transcript and no SessionUsage line")
        expected = office_report("p1, p2", [("Wes", "Opus 5.5", seeded(4 + 8 + 32 + 256)),
                                            ("Wes", "Sonnet 5.5", seeded(16))], [transcript_note("s1")])
        expect_lines(payroll_of(state, ["p1", "p2"], split=True), expected,
                     "Finance.payroll(['p1', 'p2'], split=True): the window of p2 adds c9, and the session gets one "
                     "Note line for its two windows")

    with payroll_base() as base:
        project, state = new_project(base, "usage")
        chief = save_worker(state, "chief-engineer", "Wes", [], department="office")
        write_ledger(state, "s1", [*TRANSCRIPT_LEDGER[:2], usage_line(30, chief, OPUS, (512, 0, 0, 0)),
                                   *TRANSCRIPT_LEDGER[2:3]])
        write_transcript("s1", list(TRANSCRIPT_CHAT))
        usage_only = office_report("p1", [("Wes", "Opus 5.5", (512, 0, 0, 0))], [])
        expect_lines(payroll_of(state, ["p1"], split=True), usage_only,
                     "Finance.payroll(['p1'], split=True), a session with a transcript and a SessionUsage line in "
                     "the window: OFFICE has only the tokens of the SessionUsage line, and the report has no Note line")

    with payroll_base() as base:
        project, state = new_project(base, "no-transcript")
        save_worker(state, "chief-engineer", "Wes", [], department="office")
        # s2 has the earlier ledger line, and s1 the earlier session ID.
        write_ledger(state, "s2", [stop_line(15, "Explore", SONNET, None)])
        write_ledger(state, "s1", list(TRANSCRIPT_LEDGER[:3]))
        notes = [no_transcript_note("s1"), no_transcript_note("s2")]
        expect_lines(payroll_of(state, ["p1"], split=True), office_report("p1", [], notes),
                     "Finance.payroll(['p1'], split=True), two sessions with no transcript and no SessionUsage line: "
                     "no OFFICE block, and one Note line for each session, in the order of the session IDs")
        ghost = "Note: the ledger has no start of the period ghost"
        expect_lines(payroll_of(state, ["p1", "ghost"], split=True), office_report("p1, ghost", [], [ghost, *notes]),
                     "Finance.payroll(['p1', 'ghost'], split=True): the Note lines of the sessions follow the Note "
                     "line of a period with no start")

    with payroll_base() as base:
        project, state = new_project(base, "no-line")
        chief = save_worker(state, "chief-engineer", "Wes", [], department="office")
        write_ledger(state, "s1", [TRANSCRIPT_LEDGER[0], usage_line(30, chief, OPUS, (512, 0, 0, 0)),
                                   TRANSCRIPT_LEDGER[2]])
        # The two lines of s2 are at the start of p1 and after its end, so no line of s2 is in the window.
        write_ledger(state, "s2", [stop_line(10, "Explore", SONNET, None), stop_line(100, "Explore", SONNET, None)])
        write_transcript("s2", [chat_line(30, 0, "d1", OPUS, 1)])
        usage_only = office_report("p1", [("Wes", "Opus 5.5", (512, 0, 0, 0))], [])
        expect_lines(payroll_of(state, ["p1"], split=True), usage_only,
                     "Finance.payroll(['p1'], split=True), a session with a transcript and no ledger line in the "
                     "window: its transcript adds nothing, and the report has no Note line")

    with payroll_base() as base:
        project, state = new_project(base, "two-sessions")
        chief = save_worker(state, "chief-engineer", "Wes", [], department="office")
        write_ledger(state, "s1", [TRANSCRIPT_LEDGER[0], usage_line(20, chief, OPUS, (512, 0, 0, 0)),
                                   TRANSCRIPT_LEDGER[2]])
        write_transcript("s1", [chat_line(30, 0, "e1", OPUS, 1024)])
        write_ledger(state, "s2", [stop_line(30, "Explore", SONNET, None)])
        write_transcript("s2", [chat_line(25, 0, "e2", OPUS, 1), chat_line(70, 0, "e3", OPUS, 2)])
        expected = office_report("p1", [("Wes", "Opus 5.5", (513, 3, 5, 7))], [transcript_note("s2")])
        expect_lines(payroll_of(state, ["p1"], split=True), expected,
                     "Finance.payroll(['p1'], split=True): the SessionUsage line of s1 and e2 of the transcript of s2 "
                     "add in one row, e1 of s1 does not count, and one Note line names s2")

    with payroll_base() as base:
        project, state = new_project(base, "open")
        write_ledger(state, "s1", list(TRANSCRIPT_LEDGER[:2]))
        # A line in the middle and the last line are parts of a line, as when Claude Code is in its write.
        cut = chat_line(3500, 0, "f5", OPUS, 16)
        write_transcript("s1", [chat_line(5, 0, "f1", OPUS, 1), chat_line(30, 0, "f2", OPUS, 2),
                                chat_line(3300, 0, "f4", OPUS, 8)[:50] + "\n", chat_line(3000, 0, "f3", OPUS, 4),
                                cut[:len(cut) // 2]])
        try:
            got = payroll_of(state, ["p1"], split=True)
        except ValueError as error:
            raise AssertionError(f"Finance.payroll(['p1']) stops on a transcript line that json cannot read: "
                                 f"{type(error).__name__}: {error}") from None
        expect_lines(got, office_report("p1", [("-", "Opus 5.5", seeded(2 + 4))], [transcript_note("s1")]),
                     "Finance.payroll(['p1'], split=True), an open window and no file of the Chief Engineer: f2 and "
                     "f3 at 09:50:00 count, f1 before the start does not, the worker is -, and the parts of a line "
                     "in the middle and at the end count as nothing")


if __name__ == "__main__":
    selftest()
