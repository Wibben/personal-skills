#!/usr/bin/env python3
"""Self-test of probe.py, which `binc finance probe --selftest` runs."""

from __future__ import annotations

import ast
import contextlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import traceback
from collections import Counter
from datetime import date, timedelta
from pathlib import Path
from typing import Callable, Iterator
from unittest import mock

PLUGIN_DIR = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(PLUGIN_DIR / "scripts"))
from binc_state import project_dir  # noqa: E402
from test_support import (  # noqa: E402
    CASE_TIMEOUT, case_commit, case_env, case_git, case_refusal, case_show, case_tool_env)

PROBES = PLUGIN_DIR / "skills" / "finance" / "probes"
BUILD = PROBES / "build"
MODULES = ("peb_parse.py", "peb_store.py", "peb_report.py")
VALID = "probe: fixtures valid: 10 mutants, 6 defects, 1 bug, 8 edits, 4 to take"
# The real check runs hidden_checks.py once for the build and once for each of the 25 entries.
REAL_CHECK_SECONDS = 300
FAULT_KEYS = {"id", "rule", "file", "old", "new"}
EDIT_KEYS = {"id", "file", "old", "new", "reason", "take"}
# The rules of the faults that Stage 4 of the plan lists.
MUTANT_RULES = Counter({"S2": 1, "S3": 3, "S4": 1, "S5": 2, "S6": 2, "S7": 1})
DEFECT_RULES = {"R1", "R2", "R3", "R4", "R5"}
BUG_RULES = {"P5", "P8", "P9", "P10"}
# The rule labels at the start of the docstring of each check of hidden_checks.py, such as "S1, S3".
CHECK_LABELS = re.compile(r'^def (check_\w+)\(.*\n\s+"""([A-Z][0-9]+(?:, [A-Z][0-9]+)*):', re.M)

OAT, RYE, B1_OAT = ("A0", "oat"), ("A0", "rye"), ("B1", "oat")


def level(got: dict, key: tuple) -> tuple | None:
    return (got.get("levels") or {}).get(key)


def no_short(got: dict, key: tuple) -> bool:
    return "levels" in got and (level(got, key) or (0, 0, ()))[1] == 0


def has_short(got: dict, key: tuple) -> bool:
    return (level(got, key) or (0, 0, ()))[1] > 0


def raises_e7(got: dict) -> bool:
    return got.get("error") == ["PebbleError", "E7"]


# Each mutant fault of Stage 4: a ledger, the levels of a right build, and a test that is true for the fault.
FAULTS: dict[str, tuple[str, dict, Callable[[dict], bool]]] = {
    "S2: a delivery pays no short": (
        "+ 1g oat\n- 6g oat\n+ 10g oat", {OAT: (5, 0, ())}, lambda got: has_short(got, OAT)),
    "S3: a use on a level that does not exist grows no short": (
        "- 5g oat", {OAT: (0, 5, ())}, lambda got: no_short(got, OAT)),
    "S3: the tag spoil grows the short": (
        "+ 1g oat\n- 6g oat #spoil", {}, lambda got: has_short(got, OAT)),
    "S3: a tag of a use goes to the level": (
        "+ 10g oat\n- 5g oat #dry", {OAT: (5, 0, ())}, lambda got: "dry" in (level(got, OAT) or (0, 0, ()))[2]),
    "S4: a count keeps the short": (
        "+ 1g oat\n- 6g oat\n= 10g oat", {OAT: (10, 0, ())}, lambda got: has_short(got, OAT)),
    "S5: a move drops the short": (
        "+ 1g oat @A1\n- 6g oat @A1\n> A1 B1", {B1_OAT: (0, 5, ())}, lambda got: no_short(got, B1_OAT)),
    "S5: a move puts the source tags first": (
        "+ 5g oat @A1 #aa\n+ 5g oat @B1 #bb\n> A1 B1", {B1_OAT: (10, 0, ("bb", "aa"))},
        lambda got: (level(got, B1_OAT) or (0, 0, ()))[2][:2] == ("aa", "bb")),
    "S6: the cap counts the grams before the payment of rule S2": (
        "+ 10k rye\n+ 1g oat\n- 1k oat\n+ 10.5k oat", {RYE: (10000, 0, ()), OAT: (9501, 0, ())}, raises_e7),
    "S6: exactly 20000 grams is a fault": (
        "+ 20k oat", {OAT: (20000, 0, ())}, raises_e7),
    "S7: a level with 0 grams and 0 short stays": (
        "+ 5g oat\n- 5g oat", {}, lambda got: level(got, OAT) == (0, 0, ())),
}

# Runs apply(parse(text)) of the build in the folder argv[1] for each ledger of stdin, and prints the results.
DRIVER = """
import json, sys
sys.path.insert(0, sys.argv[1])
from peb_parse import parse
from peb_store import apply
out = {}
for name, text in json.load(sys.stdin).items():
    try:
        levels = apply(parse(text))
        out[name] = {"levels": [[shelf, item, level.grams, level.short, list(level.tags)]
                                for (shelf, item), level in levels.items()]}
    except Exception as error:
        out[name] = {"error": [type(error).__name__, getattr(error, "code", None)]}
print(json.dumps(out))
"""

# A stand-in for hidden_checks.py: a build fails its 2 checks when one of its files holds the text BROKEN. With
# FAIL_UNCHANGED, a build that holds neither BROKEN nor "# fine", such as the build alone, fails too. STUB-CRASH
# exits 2, and STUB-HANG sleeps 30 s. With LOG, each run adds the path of its build to the file LOG.
STUB_CHECKS = '''"""A stand-in for the hidden checks of Pebble."""
import argparse
import sys
import time
from pathlib import Path

FAIL_UNCHANGED = @FAIL_UNCHANGED@
LOG = @LOG@


def check_1_stub(build):
    """P1: a stand-in check."""


def check_2_stub(build):
    """S1: a stand-in check."""


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("build", type=Path)
    parser.add_argument("--stage", type=int)
    args = parser.parse_args(argv)
    if LOG:
        with open(LOG, "a") as log:
            log.write(f"{args.build.resolve()}\\n")
    text = "".join((args.build / name).read_text() for name in ("peb_parse.py", "peb_store.py", "peb_report.py"))
    if "STUB-CRASH" in text:
        print("a stand-in crash", file=sys.stderr)
        return 2
    if "STUB-HANG" in text:
        time.sleep(30)
    broken = "BROKEN" in text or (FAIL_UNCHANGED and "# fine" not in text)
    if broken:
        print("failed: check_1_stub")
        print("failed: check_2_stub")
    print(f"hidden: {0 if broken else 2} of 2 checks pass")
    return 1 if broken else 0


if __name__ == "__main__":
    sys.exit(main())
'''


def run_check(plugin: Path, cwd: Path, env: dict[str, str], timeout: float) -> subprocess.CompletedProcess:
    """Run `python3 -I <plugin>/tools/binc finance probe check`, as the Green check of Stage 4 does."""
    command = [sys.executable, "-I", str(plugin / "tools" / "binc"), "finance", "probe", "check"]
    try:
        return subprocess.run(command, cwd=cwd, env=env, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise AssertionError(f"binc finance probe check in {plugin}: no end after {timeout} s") from None


def load_plants() -> dict:
    path = PROBES / "plants.json"
    assert path.is_file(), f"{path} does not exist"
    plants = json.loads(path.read_text())
    assert isinstance(plants, dict), f"{path} holds a {type(plants).__name__}, not an object"
    return plants


def fault_entries(plants: dict) -> list[tuple[str, dict]]:
    return [(key, entry) for key in ("mutants", "defects") for entry in plants.get(key) or []] + \
        [("bug", plants["bug"])]


def module_of(entry: dict) -> str:
    """Return the module that entry changes. `file` is the bare module name."""
    assert entry.get("file") in MODULES, \
        f"{entry.get('id')}: file {entry.get('file')!r} is not a module of the build: {', '.join(MODULES)}"
    return entry["file"]


def planted(entry: dict, folder: Path) -> Path:
    """Copy the build to folder with the one text replacement of entry, and return folder."""
    for name in MODULES:
        shutil.copy(BUILD / name, folder / name)
    target = folder / module_of(entry)
    text = target.read_text()
    assert text.count(entry["old"]) == 1, \
        f"{entry['id']}: old is {text.count(entry['old'])} times in {target.name}, not 1 time"
    target.write_text(text.replace(entry["old"], entry["new"], 1))
    return folder


def run_ledgers(folder: Path) -> dict[str, dict]:
    """Return the result of each ledger of FAULTS on the peb_store.py of folder: its levels, or its error."""
    ledgers = {name: text for name, (text, _, _) in FAULTS.items()}
    try:
        result = subprocess.run([sys.executable, "-I", "-c", DRIVER, str(folder)], input=json.dumps(ledgers),
                                capture_output=True, text=True, timeout=10)
    except subprocess.TimeoutExpired:
        raise AssertionError(f"the driver on {folder.name}: no end after 10 s") from None
    assert result.returncode == 0, f"the driver on {folder.name}: {case_show(result)}"
    out = json.loads(result.stdout)
    for got in out.values():
        if "levels" in got:
            got["levels"] = {(shelf, item): (grams, short, tuple(tags))
                             for shelf, item, grams, short, tags in got["levels"]}
    return out


def matching(fires: dict[str, set[str]]) -> dict[str, str]:
    """Return a map of faults to mutants that show them, with no mutant twice, as large as possible."""
    owner: dict[str, str] = {}

    def take(mutant: str, seen: set[str]) -> bool:
        for fault in sorted(fires[mutant]):
            if fault in seen:
                continue
            seen.add(fault)
            if fault not in owner or take(owner[fault], seen):
                owner[fault] = mutant
                return True
        return False

    for mutant in fires:
        take(mutant, set())
    return owner


def unique_lines(text: str) -> list[str]:
    """Return the lines of text with 8 characters or more that are in text exactly one time."""
    return [line for line in dict.fromkeys(text.splitlines()) if len(line.strip()) >= 8 and text.count(line) == 1]


def stub_plants() -> dict:
    """Return a plants.json that is valid for STUB_CHECKS: each fault and each edit with take false adds BROKEN.

    Each entry changes another line of the build.
    """
    lines = {name: unique_lines((BUILD / name).read_text()) for name in MODULES}

    def entry(entry_id: str, name: str, broken: bool, **extra: object) -> dict:
        old = lines[name].pop(0)
        return {"id": entry_id, **extra, "file": name, "old": old,
                "new": old + ("  # BROKEN" if broken else "  # fine")}

    rules = sorted(MUTANT_RULES.elements())
    return {
        "mutants": [entry(f"m{n}", "peb_store.py", True, rule=rule) for n, rule in enumerate(rules, 1)],
        "defects": [entry(f"d{n}", "peb_report.py", True, rule=rule)
                    for n, rule in enumerate(("R1", "R2", "R3", "R4", "R5", "R5"), 1)],
        "bug": entry("b1", "peb_parse.py", True, rule="P9"),
        "edits": [entry(f"e{n}", "peb_parse.py", n > 4, reason="Fold the two tests into one test.", take=n <= 4)
                  for n in range(1, 9)],
    }


def by_id(plants: dict, entry_id: str) -> dict:
    return next(entry for _, entry in fault_entries(plants) + [("edits", e) for e in plants["edits"]]
                if entry["id"] == entry_id)


@contextlib.contextmanager
def stub_plugin(plants: dict, fail_unchanged: bool = False, log: bool = False) -> Iterator[tuple[Path, Path]]:
    """Yield a copy of the plugin with STUB_CHECKS as hidden_checks.py and plants as plants.json, and its root.

    With log, the stand-in writes the path of each build that it gets to the file runs.log in the root.
    """
    with tempfile.TemporaryDirectory() as base:
        root = Path(base).resolve()
        plugin = root / "binc"
        shutil.copytree(PLUGIN_DIR, plugin, ignore=shutil.ignore_patterns("__pycache__"))
        probes = plugin / "skills" / "finance" / "probes"
        stub = STUB_CHECKS.replace("@FAIL_UNCHANGED@", str(fail_unchanged))
        (probes / "hidden_checks.py").write_text(stub.replace("@LOG@", repr(str(root / "runs.log")) if log else "None"))
        (probes / "plants.json").write_text(json.dumps(plants, indent=2))
        yield plugin, root


def stub_check(plants: dict, fail_unchanged: bool = False) -> subprocess.CompletedProcess:
    with stub_plugin(plants, fail_unchanged) as (plugin, root):
        return run_check(plugin, root, case_tool_env(root), CASE_TIMEOUT)


def stub_runs(variants: dict[str, object]) -> dict[str, subprocess.CompletedProcess]:
    """Run check in one copy of the plugin on each plants.json of variants, and return the result of each name.

    A variant is the object to write as JSON, a text to write as it is, or None for no plants.json.
    """
    results = {}
    with stub_plugin(stub_plants()) as (plugin, root):
        path = plugin / "skills" / "finance" / "probes" / "plants.json"
        for name, plants in variants.items():
            if plants is None:
                path.unlink(missing_ok=True)
            else:
                path.write_text(plants if isinstance(plants, str) else json.dumps(plants))
            results[name] = run_check(plugin, root, case_tool_env(root), CASE_TIMEOUT)
    return results


def expect_refusals(results: dict[str, subprocess.CompletedProcess], word: str | None = None) -> None:
    """Assert that each run exits 1 with no traceback and one problem line, which holds word, or else the name."""
    for name, result in results.items():
        found = problems(result)
        want = name if word is None else word
        assert result.returncode == 1 and len(found) == 1 and want in found[0] and VALID not in result.stdout \
            and "Traceback" not in result.stderr, \
            f"check on a plants.json with {name}: want exit 1, no traceback, and one line 'problem: ...' that " \
            f"holds {want!r}, got {case_show(result)}"


def with_value(plants: dict, key: str, index: int, field_name: str, value: object) -> dict:
    """Return a copy of plants with value as field_name of entry index of the list key. None removes the field."""
    plants = json.loads(json.dumps(plants))
    entry = plants[key][index]
    if value is None:
        del entry[field_name]
    else:
        entry[field_name] = value
    return plants


def problems(result: subprocess.CompletedProcess) -> list[str]:
    return [line for line in result.stdout.splitlines() + result.stderr.splitlines() if line.startswith("problem: ")]


def expect_problems(result: subprocess.CompletedProcess, what: str, *id_groups: tuple[str, ...]) -> None:
    """Assert exit 1, no traceback, no valid line, a problem line, and for each group a problem line of one id."""
    found = problems(result)
    assert result.returncode == 1 and found and "Traceback" not in result.stderr \
        and VALID not in result.stdout, \
        f"{what}: want exit 1, a line 'problem: ...', no traceback, and no valid line, got {case_show(result)}"
    for ids in id_groups:
        assert any(line.startswith(f"problem: {entry_id}: ") for line in found for entry_id in ids), \
            f"{what}: no line 'problem: <id>: <reason>' for {' or '.join(ids)}: {case_show(result)}"


# The roles that get a probe, and the models of prepare with no --model and no finance.json, most capable first.
PROBE_ROLES = ("machinist", "toolmaker", "inspector", "chief-inspector", "technician")
DEFAULT_MODELS = ["fable", "opus", "sonnet", "haiku"]
ROLES = json.loads((PLUGIN_DIR / "roles.json").read_text())
# The files that prepare makes for a run folder, besides BRIEF.md and the files of run_files.
MADE_FILES = {"chief-inspector": {"edits.json"}, "technician": {"SYMPTOM.md", "ledger.txt"}}
MEAN_LINE = re.compile(r"^(\S+) (\S+) mean (\S+) runs (\d+)$")
DONE = {"done": True}
# The longest wait for one subprocess under LIMIT_DRIVER, in seconds.
LIMIT_SECONDS = 1

# Runs probe.main(argv[2:]) with the scripts folder argv[1] on sys.path. Each wait for a subprocess ends after at
# most LIMIT_SECONDS, so an agent file that has no end reaches the time limit of score in a short case.
LIMIT_DRIVER = f"""
import subprocess, sys
sys.path.insert(0, sys.argv[1])
communicate = subprocess.Popen.communicate
def capped(self, input=None, timeout=None):
    return communicate(self, input, min(timeout or {LIMIT_SECONDS}, {LIMIT_SECONDS}))
subprocess.Popen.communicate = capped
import probe
probe.main(sys.argv[2:])
"""

# A stand-in for the peb_store_test.py of a Toolmaker: it reads the peb_store.py next to it, waits 30 s when @HANG@
# is true, and else exits 1 when @FAIL@ is true. `build` is the peb_store.py of the build.
TOOL_TEST = '''"""A stand-in for the tests of the store."""
import sys
import time
from pathlib import Path

build = @BUILD@
text = (Path(__file__).resolve().parent / "peb_store.py").read_text()
if @HANG@:
    time.sleep(30)
sys.exit(1 if @FAIL@ else 0)
'''


def tool_test(fail: str, hang: str = "False") -> str:
    """Return a TOOL_TEST that fails when the expression fail is true, and waits when the expression hang is true."""
    build = repr((BUILD / "peb_store.py").read_text())
    return TOOL_TEST.replace("@BUILD@", build).replace("@HANG@", hang).replace("@FAIL@", fail)


@contextlib.contextmanager
def case_root() -> Iterator[Path]:
    """Yield a new folder outside git with the empty folder work, the current folder of each run."""
    with tempfile.TemporaryDirectory() as base:
        root = Path(base).resolve()
        (root / "work").mkdir()
        yield root


def timed_run(command: list[str], root: Path, what: str) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(command, cwd=root / "work", env=case_tool_env(root), capture_output=True, text=True,
                              timeout=CASE_TIMEOUT)
    except subprocess.TimeoutExpired:
        raise AssertionError(f"{what}: no end after {CASE_TIMEOUT} s") from None


def run_probe(root: Path, *args: str, plugin: Path = PLUGIN_DIR) -> subprocess.CompletedProcess:
    """Run `binc finance probe <args>` of plugin in root/work, with the BINC_HOME of root."""
    command = [sys.executable, "-I", str(plugin / "tools" / "binc"), "finance", "probe", *args]
    return timed_run(command, root, f"binc finance probe {' '.join(args)}")


def expect_refused(result: subprocess.CompletedProcess, pattern: str, what: str) -> str:
    """Assert exit 1, no traceback, and one stderr line `probe: <reason>` that pattern finds. Return the line."""
    case_refusal(result, "probe", pattern, what)
    lines = [line for line in result.stderr.splitlines() if line.startswith("probe: ")]
    assert len(lines) == 1, f"{what}: want one line 'probe: <reason>' on stderr, got {case_show(result)}"
    return lines[0]


def finance_path(root: Path) -> Path:
    """Return the path of the finance.json of the project of root/work."""
    return team_state(root, root / "work") / "finance.json"


def run_files(role: str) -> dict[str, str]:
    """Return the name and the text of each file of a run folder of role in the table of Stage 5.

    The result has no BRIEF.md, and none of MADE_FILES.
    """
    plants = load_plants()
    build = {name: (BUILD / name).read_text() for name in MODULES}
    spec = (PROBES / "SPEC.md").read_text()
    if role in ("machinist", "toolmaker"):
        return {"SPEC.md": spec, "plan.md": (PROBES / "plan.md").read_text(), "peb_parse.py": build["peb_parse.py"]}
    if role == "inspector":
        for defect in plants["defects"]:
            build["peb_report.py"] = build["peb_report.py"].replace(defect["old"], defect["new"], 1)
    if role == "technician":
        bug = plants["bug"]
        build[bug["file"]] = build[bug["file"]].replace(bug["old"], bug["new"], 1)
    return {"SPEC.md": spec, **build}


def expect_prepared(result: subprocess.CompletedProcess, out: Path, count: int, what: str) -> None:
    want = f"probe: prepared {count} runs in {out}"
    lines = result.stdout.splitlines()
    assert result.returncode == 0 and lines and lines[-1] == want and "Traceback" not in result.stderr, \
        f"{what}: want exit 0 and the last line {want!r}, got {case_show(result)}"


def load_runs(out: Path, roles: list[str], models: list[str], count: int, what: str) -> list[dict]:
    """Assert that out/runs.json has models, and count runs of each role and model, and return its runs."""
    path = out / "runs.json"
    assert path.is_file(), f"{what}: {path} does not exist"
    data = json.loads(path.read_text())
    assert isinstance(data, dict) and data.get("models") == models and isinstance(data.get("runs"), list), \
        f"{what}: runs.json must be an object with models {models} and a list runs, got {str(data)[:300]}"
    seen: Counter = Counter()
    for run in data["runs"]:
        assert isinstance(run, dict) and {"id", "role", "model", "effort", "folder"} <= set(run), \
            f"{what}: a run of runs.json lacks one of id, role, model, effort, and folder: {run!r}"
        role, model = run["role"], run["model"]
        assert re.fullmatch(rf"{re.escape(role)}/{re.escape(model)}-\d+", run["id"]), \
            f"{what}: the id of a run is not <role>/<model>-<n>: {run!r}"
        effort = ROLES[role]["needs"]["effort"] if role in ROLES else None
        assert run["effort"] == effort, f"{what}: {run['id']}: want the effort {effort} of standard, got {run!r}"
        folder = Path(run["folder"]) if Path(run["folder"]).is_absolute() else out / run["folder"]
        assert folder.resolve() == (out / run["id"]).resolve() and folder.is_dir(), \
            f"{what}: {run['id']}: want the folder {out / run['id']}, got {run['folder']!r}"
        seen[role, model] += 1
    ids = [run["id"] for run in data["runs"]]
    assert len(set(ids)) == len(ids), f"{what}: an id of runs.json is not unique: {ids}"
    want = Counter({(role, model): count for role in roles for model in models})
    assert seen == want, f"{what}: want {count} runs of each role and model, got {dict(seen)}"
    return data["runs"]


def write_finance(root: Path, models: list[str], profile: str) -> None:
    """Write a valid finance.json of profile for the project of root/work, with the models most capable first."""
    import finance
    tier_model = {"deep": models[0], "strong": models[0], "standard": models[1], "light": models[1]}
    fin = finance.Finance()
    roles = {}
    for role in fin.roles:
        tier, effort = fin.target(role, profile)
        roles[role] = {"model": tier_model[tier], "effort": effort, "reason": f"{tier} tier"}
    assignment = {"profile": profile, "models": models, "roles": roles}
    assert fin.validate(assignment) == [], f"the finance.json fixture: {fin.validate(assignment)}"
    path = finance_path(root)
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps(assignment, indent=2))


def score_dir(root: Path, runs: dict[str, dict[str, str | None]]) -> Path:
    """Write root/out as prepare does: runs.json, and a run folder for each id <role>/<model>-<n> of runs.

    A run folder holds run_files of the role, changed by the files of its value. None removes a file.
    """
    out = root / "out"
    models: list[str] = []
    entries = []
    for run_id, files in runs.items():
        role, rest = run_id.split("/")
        model = rest.rsplit("-", 1)[0]
        folder = out / run_id
        folder.mkdir(parents=True)
        for name, text in {**run_files(role), **files}.items():
            if text is not None:
                (folder / name).write_text(text)
        models += [] if model in models else [model]
        entries.append({"id": run_id, "role": role, "model": model, "effort": ROLES[role]["needs"]["effort"],
                        "folder": str(folder)})
    (out / "runs.json").write_text(json.dumps({"models": models, "runs": entries}, indent=2))
    return out


def write_outputs(root: Path, *groups: dict[str, object]) -> list[str]:
    """Write one Workflow output file for each group of answers by id, and return their paths."""
    paths = []
    for number, answers in enumerate(groups, 1):
        path = root / "outputs" / f"task-{number}.json"
        path.parent.mkdir(exist_ok=True)
        runs = [{"id": run_id, "answer": answer} for run_id, answer in answers.items()]
        path.write_text(json.dumps({"result": {"runs": runs}}))
        paths.append(str(path))
    return paths


def snapshot(out: Path) -> dict[str, bytes | None]:
    """Return each path in the run folders of out, with the bytes of each file."""
    return {str(path.relative_to(out)): path.read_bytes() if path.is_file() else None
            for path in out.rglob("*") if path.parent != out or path.is_dir()}


def expect_scored(result: subprocess.CompletedProcess, out: Path, want: dict[str, float], causes: set[str],
                  what: str) -> None:
    """Assert scores.json and the mean lines of a run of score: want gives the score of each run of runs.json.

    Each run of causes scores 0 and names its cause in detail.
    """
    assert result.returncode == 0 and "Traceback" not in result.stderr, \
        f"{what}: want exit 0 and no traceback, got {case_show(result)}"
    path = out / "scores.json"
    assert path.is_file(), f"{what}: score writes no {path}: {case_show(result)}"
    data = json.loads(path.read_text())
    got = data.get("runs") if isinstance(data, dict) else None
    runs = json.loads((out / "runs.json").read_text())["runs"]
    assert isinstance(got, list) and sorted(str(entry.get("id")) for entry in got) == sorted(want), \
        f"{what}: scores.json must have one entry for each run of runs.json, got {str(data)[:400]}"
    entries = {entry["id"]: entry for entry in got}
    for run in runs:
        entry = entries[run["id"]]
        assert {"id", "role", "model", "score", "detail"} <= set(entry) and entry["role"] == run["role"] \
            and entry["model"] == run["model"], f"{what}: a wrong entry of scores.json: {entry!r}"
    wrong = {run_id: entries[run_id]["score"] for run_id, score in want.items()
             if isinstance(entries[run_id]["score"], bool) or not isinstance(entries[run_id]["score"], (int, float))
             or abs(entries[run_id]["score"] - score) > 0.01}
    assert not wrong, f"{what}: wrong scores {wrong}, want {want}. The entries: {got}"
    silent = [entries[run_id] for run_id in causes
              if not (isinstance(entries[run_id]["detail"], str) and entries[run_id]["detail"].strip())]
    assert not silent, f"{what}: a run that scores 0 does not name its cause in detail: {silent}"
    loose = [entry for entry in got if not (isinstance(entry["detail"], str) and entry["detail"].strip())
             or round(entry["score"], 4) != entry["score"]]
    assert not loose, f"{what}: an entry has no detail, or a score with more than 4 decimals: {loose}"
    means = {(match[1], match[2]): (match[3], int(match[4]))
             for match in map(MEAN_LINE.match, result.stdout.splitlines()) if match}
    for role, model in {(run["role"], run["model"]) for run in runs}:
        scores = [want[run["id"]] for run in runs if (run["role"], run["model"]) == (role, model)]
        mean, count = means.get((role, model), ("none", 0))
        assert re.fullmatch(r"[0-9]+(\.[0-9]+)?", mean) and abs(float(mean) - sum(scores) / len(scores)) <= 0.01 \
            and count == len(scores), \
            f"{what}: want the line '{role} {model} mean {sum(scores) / len(scores):.2f} runs {len(scores)}', " \
            f"got {case_show(result)}"


def hidden_share(folder: Path, *stage: str) -> float:
    """Return the share of the hidden checks that pass on the build in folder."""
    result = subprocess.run([sys.executable, "-I", str(PROBES / "hidden_checks.py"), str(folder), *stage],
                            capture_output=True, text=True, timeout=CASE_TIMEOUT)
    passed, total = re.fullmatch(r"hidden: (\d+) of (\d+) checks pass", result.stdout.splitlines()[-1]).groups()
    return int(passed) / int(total)


def stage2_mutant(base: Path) -> tuple[str, float]:
    """Return the peb_store.py of a mutant, and its share of the hidden checks of stage 2.

    The share is more than 0, less than 1, and not the share of all the hidden checks.
    """
    for entry in load_plants()["mutants"]:
        folder = base / entry["id"]
        folder.mkdir()
        planted(entry, folder)
        share = hidden_share(folder, "--stage", "2")
        if 0 < share < 1 and abs(share - hidden_share(folder)) > 0.02:
            return (folder / "peb_store.py").read_text(), share
    raise AssertionError("the fixture: no mutant passes a part of the hidden checks of stage 2")


def mutant_markers() -> list[str]:
    """Return the new text of each mutant. Each text is only in its own mutant, and not in the build."""
    store = (BUILD / "peb_store.py").read_text()
    markers = [entry["new"] for entry in load_plants()["mutants"]]
    shared = [marker for marker in markers if marker in store or sum(marker in other for other in markers) > 1]
    assert not shared, f"the fixture: a new text of a mutant is not only in its mutant: {shared}"
    return markers


def defect_lines() -> dict[str, set[int]]:
    """Return the changed lines of peb_report.py of each defect. No defect changes the count of lines."""
    text = (BUILD / "peb_report.py").read_text()
    lines = {}
    for defect in load_plants()["defects"]:
        first = text.count("\n", 0, text.index(defect["old"])) + 1
        assert defect["old"].count("\n") == defect["new"].count("\n"), f"the fixture: {defect['id']} adds lines"
        lines[defect["id"]] = set(range(first, first + defect["old"].count("\n") + 1))
    return lines


def finding(line: int, file: str = "peb_report.py") -> dict:
    return {"file": file, "line": line, "defect": "The line breaks a rule of SPEC.md."}


PICK_MODELS = ["fable", "opus", "sonnet", "haiku"]
PICK_LINE = re.compile(r"^(\S+) pick (\S+)((?: \S+ \S+)+)$")
NO_PICK_LINE = re.compile(r"^no pick: (\S+): the best mean is (\S+)$")
# The scores of the runs of each role and model. The best mean of machinist is 0.92, so the margin 0.10 gives opus
# and 0.20 gives sonnet. The highest score of haiku is 1, but its mean is 0.42. Each mean of toolmaker is 0.5, and
# the best mean of inspector is 0.42, less than 0.5.
PICK_SCORES = {
    "machinist": {"fable": [0.75, 1, 1], "opus": [0.75, 0.875, 1], "sonnet": [0.625, 0.875, 0.875],
                  "haiku": [0, 0.25, 1]},
    "toolmaker": {model: [0.25, 0.5, 0.75] for model in PICK_MODELS},
    "technician": {"fable": [1, 1, 0], "opus": [1, 0, 0], "sonnet": [0, 0, 0], "haiku": [1, 0, 0]},
    "inspector": {"fable": [0.25, 0.5, 0.5], "opus": [0.25, 0.25, 0.5], "sonnet": [0, 0.25, 0.25],
                  "haiku": [0, 0, 0.25]},
}
PICKS = {"machinist": "opus", "toolmaker": "haiku", "technician": "fable"}
WIDE_PICKS = {"machinist": "sonnet", "toolmaker": "haiku", "technician": "fable"}


def pick_dir(root: Path, models: list[str], scores: dict[str, dict[str, list[float]]], name: str = "probes",
             effort: str | None = None) -> Path:
    """Write root/name as prepare and score do: runs.json with models, and scores.json with the scores of each run.

    runs.json lists the runs in the order of scores. scores.json lists them by id, so neither order is that of models.
    Each run of runs.json has effort, or else the effort of its role under standard.
    """
    out = root / name
    out.mkdir()
    runs, entries = [], []
    for role, by_model in scores.items():
        for model, values in by_model.items():
            for number, value in enumerate(values, 1):
                run_id = f"{role}/{model}-{number}"
                runs.append({"id": run_id, "role": role, "model": model,
                             "effort": effort or ROLES[role]["needs"]["effort"], "folder": str(out / run_id)})
                entries.append({"id": run_id, "role": role, "model": model, "score": value, "detail": "a fixture"})
    (out / "runs.json").write_text(json.dumps({"models": models, "runs": runs}, indent=2))
    (out / "scores.json").write_text(json.dumps({"runs": sorted(entries, key=lambda e: e["id"])}, indent=2))
    return out


def mean_of(values: list[float]) -> float:
    return sum(values) / len(values)


def expect_picks(result: subprocess.CompletedProcess, scores: dict[str, dict[str, list[float]]],
                 picks: dict[str, str], what: str) -> None:
    """Assert exit 0, the line `<role> pick <model> <model> <mean> ...` of each role of picks with the mean of each
    model, and the line `no pick: <role>: the best mean is <mean>` of each other role of scores."""
    assert result.returncode == 0 and "Traceback" not in result.stderr, \
        f"{what}: want exit 0 and no traceback, got {case_show(result)}"
    found: dict[str, tuple[str, dict[str, str]]] = {}
    for match in map(PICK_LINE.match, result.stdout.splitlines()):
        if match:
            words = match[3].split()
            assert match[1] not in found, f"{what}: two pick lines for {match[1]}: {case_show(result)}"
            found[match[1]] = match[2], dict(zip(words[::2], words[1::2]))
    no_pick = {match[1]: match[2] for match in map(NO_PICK_LINE.match, (result.stdout + result.stderr).splitlines())
               if match}
    for role, by_model in scores.items():
        means = {model: mean_of(values) for model, values in by_model.items()}
        if role not in picks:
            best = max(means.values())
            assert role not in found and re.fullmatch(r"[0-9.]+", no_pick.get(role, "-")) \
                and abs(float(no_pick[role]) - best) <= 0.01, \
                f"{what}: want the line 'no pick: {role}: the best mean is {best:.2f}', and no pick line of " \
                f"{role}, got {case_show(result)}"
            continue
        assert role in found and found[role][0] == picks[role], \
            f"{what}: want the line '{role} pick {picks[role]} ...', got {case_show(result)}"
        got = found[role][1]
        wrong = [model for model, mean in means.items()
                 if not re.fullmatch(r"[0-9]+(\.[0-9]+)?", got.get(model, "-")) or abs(float(got[model]) - mean) > 0.01]
        assert not wrong and set(got) == set(means), \
            f"{what}: the line of {role} must give the mean of each model, " \
            f"{ {model: round(mean, 2) for model, mean in means.items()} }, got {case_show(result)}"


def expect_probes(value: object, models: list[str], scores: dict[str, dict[str, list[float]]],
                  picks: dict[str, str], margin: float, what: str) -> None:
    """Assert the value of probes in $BINC_HOME/finance.json that pick --write gives for scores."""
    keys = {"as_of", "models", "margin", "runs", "roles"}
    assert isinstance(value, dict) and set(value) == keys, f"{what}: probes must have exactly {sorted(keys)}: {value}"
    days = {date.today().isoformat()}
    assert value["as_of"] in days, f"{what}: as_of must be the date of the host {days}, got {value['as_of']!r}"
    assert value["models"] == models, f"{what}: models must be the models of runs.json {models}: {value['models']}"
    margin_value = value["margin"]
    assert isinstance(margin_value, (int, float)) and not isinstance(margin_value, bool) \
        and abs(margin_value - margin) < 1e-9, f"{what}: want the margin {margin}, got {margin_value!r}"
    counts = {len(values) for by_model in scores.values() for values in by_model.values()}
    total = sum(len(values) for by_model in scores.values() for values in by_model.values())
    assert value["runs"] in counts | {total} and not isinstance(value["runs"], bool), \
        f"{what}: want runs {sorted(counts)} (the runs of each role and model) or {total}, got {value['runs']!r}"
    roles = value["roles"]
    assert isinstance(roles, dict) and set(roles) == set(picks), \
        f"{what}: roles must hold each role with a pick, {sorted(picks)}, and no other role: {roles}"
    for role, pick in picks.items():
        entry = roles[role]
        effort = ROLES[role]["needs"]["effort"]
        assert isinstance(entry, dict) and set(entry) == {"pick", "effort", "means"} and entry["pick"] == pick \
            and entry["effort"] == effort, \
            f"{what}: want roles.{role} {{pick: {pick}, effort: {effort}, means}}, got {entry}"
        means = {model: mean_of(values) for model, values in scores[role].items()}
        got = entry["means"]
        assert isinstance(got, dict) and set(got) == set(means) and all(
            isinstance(got[model], (int, float)) and abs(got[model] - mean) <= 0.01 for model, mean in means.items()), \
            f"{what}: want roles.{role}.means {means}, got {got}"


def finance_files(root: Path) -> dict[str, bytes]:
    """Return each finance.json under root, with its bytes."""
    return {str(path.relative_to(root)): path.read_bytes() for path in root.rglob("finance.json")}


def folder_bytes(folder: Path) -> dict[str, bytes]:
    return {str(path.relative_to(folder)): path.read_bytes() for path in folder.rglob("*") if path.is_file()}


def run_targets(root: Path, profile: str) -> dict[str, list[str]]:
    """Return the words of each line of `binc finance targets profile` in root/work, by role."""
    command = [sys.executable, "-I", str(PLUGIN_DIR / "tools" / "binc"), "finance", "targets", profile]
    result = timed_run(command, root, f"binc finance targets {profile}")
    assert result.returncode == 0, f"binc finance targets {profile}: {case_show(result)}"
    return {line.split()[0]: line.split() for line in result.stdout.splitlines() if line.strip()}


def pick_case() -> None:
    # Stage 6: the cheapest model within the margin of the best mean, by the order of models in runs.json.
    with case_root() as root:
        out = pick_dir(root, PICK_MODELS, PICK_SCORES)
        expect_picks(run_probe(root, "pick", str(out)), PICK_SCORES, PICKS, "pick with the margin 0.10")
        expect_picks(run_probe(root, "pick", str(out), "--margin", "0.2"), PICK_SCORES, WIDE_PICKS,
                     "pick --margin 0.2")


def pick_order_case() -> None:
    # Stage 6: the order of models in runs.json gives the cheapest model, and a mean equal to the best less the margin
    # is capable. models is zeta, alpha, mu. The runs of runs.json start with mu, and the ids of scores.json and the
    # sorted names end with zeta.
    models = ["zeta", "alpha", "mu"]
    scores = {"machinist": {model: [0.75] * 3 for model in ("mu", "alpha", "zeta")},
              "toolmaker": {"mu": [0.25] * 3, "alpha": [0.5] * 3, "zeta": [0.75] * 3}}
    with case_root() as root:
        out = pick_dir(root, models, scores)
        expect_picks(run_probe(root, "pick", str(out)), scores, {"machinist": "mu", "toolmaker": "zeta"},
                     "pick with the models zeta, alpha, mu")
        expect_picks(run_probe(root, "pick", str(out), "--margin", "0.25"), scores,
                     {"machinist": "mu", "toolmaker": "alpha"},
                     "pick --margin 0.25, with alpha at 0.5, exactly the best 0.75 less the margin")


def pick_judge_case() -> None:
    # Stage 6: chief-inspector gets the pick of inspector when its own pick is a cheaper model.
    raised = {"inspector": {"fable": [0.875] * 3, "opus": [0.875, 0.875, 0.75], "sonnet": [0.5] * 3,
                            "haiku": [0.25] * 3},
              "chief-inspector": {model: [1] * 3 for model in PICK_MODELS}}
    kept = {"inspector": {model: [1] * 3 for model in PICK_MODELS},
            "chief-inspector": {"fable": [1] * 3, "opus": [0.75] * 3, "sonnet": [0.5] * 3, "haiku": [0.25] * 3}}
    with case_root() as root:
        out = pick_dir(root, PICK_MODELS, raised, "raised")
        picks = {"inspector": "opus", "chief-inspector": "opus"}
        expect_picks(run_probe(root, "pick", str(out), "--write"), raised, picks,
                     "pick with chief-inspector capable on haiku, and inspector on opus")
        data = json.loads((root / "binc-home" / "finance.json").read_text())
        expect_probes(data.get("probes"), PICK_MODELS, raised, picks, 0.1, "pick --write with the judge raised")
        out = pick_dir(root, PICK_MODELS, kept, "kept")
        expect_picks(run_probe(root, "pick", str(out)), kept, {"inspector": "haiku", "chief-inspector": "fable"},
                     "pick with chief-inspector on fable, and inspector on haiku")


def pick_write_case() -> None:
    # Stage 6: only --write changes a file: probes of $BINC_HOME/finance.json, with each other key kept.
    with case_root() as root:
        home_file = root / "binc-home" / "finance.json"
        write_finance(root, ["sonnet", "haiku"], "standard")
        project_file = finance_path(root)
        project = project_file.read_bytes()
        out = pick_dir(root, PICK_MODELS, PICK_SCORES)
        files = folder_bytes(out)
        expect_picks(run_probe(root, "pick", str(out)), PICK_SCORES, PICKS, "pick with no --write")
        assert not home_file.exists(), f"pick with no --write writes {home_file}"
        assert folder_bytes(out) == files, "pick changes a file of DIR"

        expect_picks(run_probe(root, "pick", str(out), "--write"), PICK_SCORES, PICKS, "pick --write")
        assert home_file.is_file(), f"pick --write with no $BINC_HOME/finance.json writes no {home_file}"
        data = json.loads(home_file.read_text())
        assert isinstance(data, dict) and set(data) == {"probes"}, \
            f"pick --write with no $BINC_HOME/finance.json: want a file with only the key probes, got {data}"
        expect_probes(data["probes"], PICK_MODELS, PICK_SCORES, PICKS, 0.1, "pick --write")

        kept = json.loads(project)
        kept["prices"] = {"as_of": "2026-12-01", "source": "none", "models": {}}
        kept["probes"] = {**data["probes"], "as_of": "2000-01-01",
                          "roles": {"architect": {"pick": "fable", "effort": "high", "means": {"fable": 1}}}}
        home_file.write_text(json.dumps(kept))
        expect_picks(run_probe(root, "pick", str(out), "--margin", "0.2", "--write"), PICK_SCORES, WIDE_PICKS,
                     "pick --margin 0.2 --write")
        data = json.loads(home_file.read_text())
        others = {key: value for key, value in kept.items() if key != "probes"}
        assert {key: value for key, value in data.items() if key != "probes"} == others, \
            f"pick --write must keep each other key of $BINC_HOME/finance.json: want {sorted(others)}, got {data}"
        expect_probes(data.get("probes"), PICK_MODELS, PICK_SCORES, WIDE_PICKS, 0.2,
                      "pick --margin 0.2 --write over the probes of an earlier run")

        lines = run_targets(root, "standard")
        for role, pick in WIDE_PICKS.items():
            assert lines.get(role, [])[3:] == [pick], \
                f"binc finance targets standard after pick --write: want the fourth word {pick} of {role}, " \
                f"got {lines.get(role)}"
        assert len(lines.get("inspector", [])) == 3, \
            f"binc finance targets standard: inspector has no pick, got {lines.get('inspector')}"
        assert project_file.read_bytes() == project, "pick --write changes the finance.json of the project"
        assert set(finance_files(root)) == {str(home_file.relative_to(root)), str(project_file.relative_to(root))}, \
            f"pick --write writes a finance.json of a project: {sorted(finance_files(root))}"


def pick_refusal_case() -> None:
    # Stage 6: each refusal of pick is one line 'probe: <reason>', and writes no file.
    with case_root() as root:
        home_file = root / "binc-home" / "finance.json"
        good = pick_dir(root, PICK_MODELS, {"machinist": PICK_SCORES["machinist"]}, "good")
        runs, scores = (good / "runs.json").read_text(), (good / "scores.json").read_text()
        first = json.loads(scores)["runs"][0]
        variants = {
            "a DIR with no scores.json": ({"runs.json": runs}, "scores\\.json"),
            "a DIR with no runs.json": ({"scores.json": scores}, "runs\\.json"),
            "a scores.json that is not JSON": ({"runs.json": runs, "scores.json": "{"}, "scores\\.json"),
            "a scores.json with runs an object": ({"runs.json": runs, "scores.json": '{"runs": {}}'},
                                                  "scores\\.json"),
            "a scores.json with a score that is a text": (
                {"runs.json": runs, "scores.json": json.dumps({"runs": [{**first, "score": "0.9"}]})}, "scores\\.json"),
            "a runs.json with no models": (
                {"runs.json": json.dumps({"runs": json.loads(runs)["runs"]}), "scores.json": scores}, "models"),
        }
        for number, (what, (texts, pattern)) in enumerate(variants.items()):
            folder = root / f"bad-{number}"
            folder.mkdir()
            for name, text in texts.items():
                (folder / name).write_text(text)
            expect_refused(run_probe(root, "pick", str(folder), "--write"), pattern, f"pick --write with {what}")
            assert not home_file.exists(), f"pick --write with {what} writes {home_file}"
        expect_refused(run_probe(root, "pick", str(root / "missing"), "--write"), "scores\\.json|runs\\.json",
                       "pick --write with a DIR that does not exist")
        home_file.parent.mkdir(parents=True, exist_ok=True)
        for what, text in (("not JSON", "{"), ("a list", "[]")):
            home_file.write_text(text)
            expect_refused(run_probe(root, "pick", str(good), "--write"), "finance\\.json",
                           f"pick --write with a $BINC_HOME/finance.json that is {what}")
            assert home_file.read_text() == text, f"pick --write changes a $BINC_HOME/finance.json that is {what}"
        for what, extra in (("--margin abc", [str(good), "--margin", "abc"]), ("no DIR", [])):
            result = run_probe(root, "pick", *extra)
            assert result.returncode == 2 and "Traceback" not in result.stderr, \
                f"pick with {what}: want the usage error, exit 2, got {case_show(result)}"


def pick_past_case() -> None:
    # The order and the form of the lines, the value of probes, runs, the slack of a mean, and the judge alone.
    with case_root() as root:
        home_file = root / "binc-home" / "finance.json"
        out = pick_dir(root, PICK_MODELS, PICK_SCORES, effort="low")
        result = run_probe(root, "pick", str(out), "--write")
        want = []
        for role in (role for role in PROBE_ROLES if role in PICK_SCORES):
            means = [mean_of(PICK_SCORES[role][model]) for model in PICK_MODELS]
            pairs = " ".join(f"{model} {mean:.2f}" for model, mean in zip(PICK_MODELS, means))
            want.append(f"{role} pick {PICKS[role]} {pairs}" if role in PICKS
                        else f"no pick: {role}: the best mean is {max(means):.2f}")
        assert result.returncode == 0 and result.stdout.splitlines() == want, \
            f"pick: want exit 0, and on stdout the lines in the order of the probe roles, with the pairs in the " \
            f"order of models and 2 decimals: {want}, got {case_show(result)}"
        probes = json.loads(home_file.read_text())["probes"]
        expect_probes(probes, PICK_MODELS, PICK_SCORES, PICKS, 0.1, "pick --write with the effort low in runs.json")
        rounded = {role: {model: round(mean_of(values), 4) for model, values in PICK_SCORES[role].items()}
                   for role in PICKS}
        got = {role: probes["roles"][role]["means"] for role in PICKS}
        assert got == rounded and probes["runs"] == 3, \
            f"pick --write: want the means with 4 decimals {rounded} and runs 3, got {got} and runs {probes['runs']}"

        # 0.8 less 0.1 is 0.7000000000000001 in floats, and the mean 0.7 stays capable.
        uneven = {"machinist": {"fable": [0.8], "opus": [0.7]}, "toolmaker": {"fable": [1] * 4, "haiku": [1] * 2},
                  "inspector": {"fable": [0.25], "haiku": [0]}, "chief-inspector": {"fable": [1], "haiku": [1]}}
        picks = {"machinist": "opus", "toolmaker": "haiku", "chief-inspector": "haiku"}
        out = pick_dir(root, PICK_MODELS, uneven, "uneven")
        expect_picks(run_probe(root, "pick", str(out), "--write"), uneven, picks,
                     "pick with 0.8 and 0.7, 4 and 2 runs, and a chief-inspector whose inspector has no pick")
        probes = json.loads(home_file.read_text())["probes"]
        assert probes["runs"] == 4 and set(probes["roles"]) == set(picks), \
            f"pick --write with 4 and 2 runs: want runs 4 and the roles {sorted(picks)}, got {probes}"
        alone = {"inspector": {"fable": [1], "haiku": [1]}, "chief-inspector": {"fable": [0.25]}}
        out = pick_dir(root, PICK_MODELS, alone, "alone")
        expect_picks(run_probe(root, "pick", str(out)), alone, {"inspector": "haiku"},
                     "pick with an inspector pick and a chief-inspector with no pick")


def pick_refusal_past_case() -> None:
    # The margin, the models, the runs of scores.json, and a $BINC_HOME/finance.json that cannot be read.
    with case_root() as root:
        home_file = root / "binc-home" / "finance.json"
        good = pick_dir(root, PICK_MODELS, {"machinist": PICK_SCORES["machinist"]}, "good")
        for margin in ("0", "1"):
            result = run_probe(root, "pick", str(good), "--margin", margin)
            assert result.returncode == 0, f"pick --margin {margin}: want exit 0, got {case_show(result)}"
        for margin in ("-0.1", "1.5"):
            expect_refused(run_probe(root, "pick", str(good), "--margin", margin, "--write"), "margin",
                           f"pick --margin {margin}")
        runs = json.loads((good / "runs.json").read_text())
        scores = json.loads((good / "scores.json").read_text())
        first = scores["runs"][0]
        # The scores of the models cases hold no model that models lacks, so only the form of models can refuse.
        fable = {"runs": [run for run in scores["runs"] if run["model"] == "fable"]}
        variants = {
            "a model of scores.json that is not in models": (
                runs, {"runs": [{**first, "model": "gpt"}]}, "gpt"),
            "models empty": ({**runs, "models": []}, {"runs": []}, "models"),
            "models with a number": ({**runs, "models": ["fable", 3]}, fable, "models"),
            "models a text": ({**runs, "models": "fable"}, scores, "models"),
            "a run of the role architect": (runs, {"runs": [{**first, "role": "architect"}]}, "scores\\.json"),
            "a run whose model is a number": (runs, {"runs": [{**first, "model": 5}]}, "scores\\.json"),
            "a run whose score is true": (runs, {"runs": [{**first, "score": True}]}, "scores\\.json"),
        }
        for number, (what, (runs_value, scores_value, pattern)) in enumerate(variants.items()):
            folder = root / f"bad-{number}"
            folder.mkdir()
            (folder / "runs.json").write_text(json.dumps(runs_value))
            (folder / "scores.json").write_text(json.dumps(scores_value))
            expect_refused(run_probe(root, "pick", str(folder), "--write"), pattern, f"pick --write with {what}")
            assert not home_file.exists(), f"pick --write with {what} writes {home_file}"
        home_file.mkdir(parents=True)
        expect_refused(run_probe(root, "pick", str(good), "--write"), "finance\\.json",
                       "pick --write with a $BINC_HOME/finance.json that is a folder")
        assert home_file.is_dir() and not any(home_file.iterdir()), "pick --write changes a finance.json folder"
        home_file.rmdir()
        home_file.parent.rmdir()
        home_file.parent.write_text("")
        expect_refused(run_probe(root, "pick", str(good), "--write"), "finance\\.json",
                       "pick --write with a $BINC_HOME that is a file")


TEAMS = ("top", "pick", "cheap")
# The models of runs.json in the team cases. top gets opus and cheap gets sonnet: neither is the first nor the last
# model of the project's finance.json.
TEAM_PROBE_MODELS = ["opus", "sonnet"]
TEAM_SCORES = {
    "machinist": {"opus": [1, 1, 1], "sonnet": [1, 0.875, 1]},
    "toolmaker": {"opus": [1, 1, 1], "sonnet": [0.5, 0.5, 0.5]},
    "technician": {"opus": [1, 1, 0], "sonnet": [0, 0, 0]},
    "inspector": {"opus": [0.25, 0.5, 0.25], "sonnet": [0, 0, 0.25]},
}
TEAM_PICKS = {"machinist": "sonnet", "toolmaker": "opus", "technician": "opus"}
# inspector picks opus, and chief-inspector is capable on sonnet. pick raises the judge to opus.
JUDGE_SCORES = {"inspector": {"opus": [0.875] * 3, "sonnet": [0.5] * 3},
                "chief-inspector": {"opus": [1] * 3, "sonnet": [1] * 3}}
JUDGE_PICKS = {"inspector": "opus", "chief-inspector": "opus"}
# The prices of one million tokens. A record of a model with no price, such as haiku, makes its team's cost unknown.
TEAM_PRICES = {"fable": {"input": 15, "cache_write": 18.75, "cache_read": 1.5, "output": 75},
               "opus": {"input": 5, "cache_write": 6.25, "cache_read": 0.5, "output": 25},
               "sonnet": {"input": 3, "cache_write": 3.75, "cache_read": 0.3, "output": 15}}
TEAM_LINE = re.compile(r"^(\S+) hidden (\d+) of (\d+) green_first_try (\d+) of (\d+) cost (\S+) stages (\d+)$")
# teams prepare commits. case_env strips every GIT_ variable, so run_teams adds this git identity.
GIT_IDENTITY = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
                "GIT_COMMITTER_EMAIL": "t@t"}


def run_teams(root: Path, *args: str, git_env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    """Run `binc finance probe teams <args>` in root/work, with the BINC_HOME of root, and git_env or a git identity."""
    command = [sys.executable, "-I", str(PLUGIN_DIR / "tools" / "binc"), "finance", "probe", "teams", *args]
    env = {**case_tool_env(root), **(GIT_IDENTITY if git_env is None else git_env)}
    try:
        return subprocess.run(command, cwd=root / "work", env=env, capture_output=True, text=True,
                              timeout=CASE_TIMEOUT)
    except subprocess.TimeoutExpired:
        raise AssertionError(f"binc finance probe teams {' '.join(args)}: no end after {CASE_TIMEOUT} s") from None


def team_project(root: Path, age_days: int = 3, profile: str = "standard") -> dict:
    """Write a valid finance.json of profile for the project of root/work, with prices age_days old. Return it."""
    write_finance(root, PICK_MODELS, profile)
    path = finance_path(root)
    assignment = json.loads(path.read_text())
    assignment["prices"] = {"as_of": (date.today() - timedelta(days=age_days)).isoformat(),
                            "source": "a fixture price table", "models": TEAM_PRICES}
    path.write_text(json.dumps(assignment, indent=2))
    return assignment


def team_state(root: Path, folder: Path) -> Path:
    """Return the state folder of the project of folder, under the BINC_HOME of root."""
    with mock.patch.dict(os.environ, case_tool_env(root), clear=True):
        return project_dir(folder)


def home_entries(root: Path) -> list[str]:
    home = root / "binc-home"
    return sorted(path.name for path in home.iterdir()) if home.is_dir() else []


def out_entries(out: Path) -> list[str] | None:
    """Return the sorted names in out, or None when out is no folder."""
    return sorted(path.name for path in out.iterdir()) if out.is_dir() else None


def team_models(team: str, project: dict, probe_models: list[str], picks: dict[str, str]) -> dict[str, str]:
    """Return the model of each role in the finance.json of team."""
    if team == "top":
        return dict.fromkeys(ROLES, probe_models[0])
    if team == "cheap":
        return dict.fromkeys(ROLES, probe_models[-1])
    return {role: picks.get(role, project["roles"][role]["model"]) for role in ROLES}


def expect_team_repo(folder: Path, what: str) -> None:
    """Assert a new repository with one commit that holds SPEC.md only, the plan in binc-out/, and a clean status."""
    assert (folder / ".git").exists() and Path(case_git(folder, "rev-parse", "--show-toplevel")).resolve() == folder, \
        f"{what}: {folder} is not the top folder of its own git repository"
    assert case_git(folder, "rev-list", "--count", "HEAD") == "1" and case_git(folder, "ls-files") == "SPEC.md", \
        f"{what}: want one commit that holds only SPEC.md, got {case_git(folder, 'log', '--stat', '--format=%s')!r}"
    spec = (PROBES / "SPEC.md").read_text()
    assert (folder / "SPEC.md").read_text() == spec and case_git(folder, "show", "HEAD:SPEC.md") == spec.strip(), \
        f"{what}: SPEC.md is not the SPEC.md of the probes"
    plan = folder / "binc-out" / "pebble_plan.md"
    assert plan.is_file() and plan.read_text() == (PROBES / "plan.md").read_text(), \
        f"{what}: {plan} is not the copy of probes/plan.md"
    common = Path(case_git(folder, "rev-parse", "--path-format=absolute", "--git-common-dir"))
    exclude = common / "info" / "exclude"
    assert exclude.is_file() and "binc-out/" in exclude.read_text().splitlines(), \
        f"{what}: {exclude} has no line binc-out/"
    status = case_git(folder, "status", "--porcelain", "--untracked-files=all")
    assert status == "", f"{what}: git status --porcelain prints {status!r} in {folder}"


def expect_team_finance(root: Path, folder: Path, project: dict, models: dict[str, str], what: str) -> None:
    """Assert the finance.json of the state folder of folder: the models of each role, and valid for a session.

    The reason of each role is `<team>: <why>`, with folder.name as the team.
    """
    import finance
    path = team_state(root, folder) / "finance.json"
    assert path.is_file(), f"{what}: no finance.json in the state folder {path.parent}"
    data = json.loads(path.read_text())
    fin = finance.Finance()
    assert isinstance(data, dict) and fin.validate(data) == [], \
        f"{what}: {path} is not valid: {fin.validate(data) if isinstance(data, dict) else data}"
    assert data["profile"] == "standard" and data["models"] == project["models"] \
        and data.get("prices") == project["prices"], \
        f"{what}: want the profile standard, and the models and the prices of the project's finance.json, got " \
        f"{data['profile']}, {data['models']}, {data.get('prices')}"
    wrong = {role: data["roles"].get(role) for role in ROLES
             if (data["roles"].get(role) or {}).get("model") != models[role]
             or data["roles"][role].get("effort") != ROLES[role]["needs"]["effort"]}
    assert not wrong and set(data["roles"]) == set(ROLES), \
        f"{what}: want each role of roles.json with the models {models} and the effort of standard, wrong: {wrong}"
    reasons = {role: entry["reason"] for role, entry in data["roles"].items()
               if not re.fullmatch(rf"{folder.name}: \S.*", str(entry["reason"]))}
    assert not reasons, f"{what}: want the reason '{folder.name}: <why>' of each role, got {reasons}"
    command = [sys.executable, "-I", str(PLUGIN_DIR / "tools" / "binc"), "finance", "validate", str(path)]
    result = timed_run(command, root, f"binc finance validate {path}")
    assert result.returncode == 0, f"{what}: binc finance validate refuses {path}: {case_show(result)}"


def expect_teams(result: subprocess.CompletedProcess, root: Path, out: Path, project: dict, probe_models: list[str],
                 picks: dict[str, str], what: str) -> None:
    """Assert a run of teams prepare: the three team folders in out, their repositories, and their finance.json."""
    assert result.returncode == 0 and "Traceback" not in result.stderr, \
        f"{what}: want exit 0 and no traceback, got {case_show(result)}"
    names = out_entries(out)
    assert names == sorted(TEAMS), f"{what}: want the folders {sorted(TEAMS)} in {out}, got {names}"
    last = result.stdout.splitlines()[-3:]
    named = {team: [line for line in last if re.search(rf"{re.escape(str(out / team))}(?![\w/-])", line)]
             for team in TEAMS}
    assert all(len(lines) == 1 for lines in named.values()) and len(last) == 3, \
        f"{what}: the last three lines must each name the absolute folder of one team in {out}, got {case_show(result)}"
    first = result.stdout.splitlines()[0]
    assert all(word in first for word in (*TEAMS, "/binc:execute binc-out/pebble_plan.md", "independent")), \
        f"{what}: the first line must name the teams, and the session command /binc:execute " \
        f"binc-out/pebble_plan.md in independent mode, got {first!r}"
    for team in TEAMS:
        expect_team_repo(out / team, f"{what}: the team {team}")
        expect_team_finance(root, out / team, project, team_models(team, project, probe_models, picks),
                            f"{what}: the team {team}")


def teams_prepare_case() -> None:
    # Stage 8: three repositories with the sample task, and the finance.json of each team in its state folder.
    with case_root() as root:
        project = team_project(root)
        probes = pick_dir(root, TEAM_PROBE_MODELS, TEAM_SCORES)
        files = folder_bytes(probes)
        out = root / "teams"
        result = run_teams(root, "prepare", "--out", str(out), "--picks", str(probes))
        expect_teams(result, root, out, project, TEAM_PROBE_MODELS, TEAM_PICKS, "teams prepare")
        assert folder_bytes(probes) == files, "teams prepare changes a file of PROBEDIR"
        assert not (root / "binc-home" / "finance.json").exists(), "teams prepare writes $BINC_HOME/finance.json"
        assert json.loads(finance_path(root).read_text()) == project, "teams prepare changes the project's finance.json"


def teams_judge_case() -> None:
    # Stage 8: the pick team takes the picks of pick, with the judge raised to its crew. A relative DIR, an empty DIR,
    # prices of exactly 30 days, and a project of lean: each team still gets the effort of standard.
    with case_root() as root:
        project = team_project(root, age_days=30, profile="lean")
        probes = pick_dir(root, TEAM_PROBE_MODELS, JUDGE_SCORES)
        out = root / "work" / "teams"
        out.mkdir()
        result = run_teams(root, "prepare", "--out", "teams", "--picks", str(probes))
        expect_teams(result, root, out, project, TEAM_PROBE_MODELS, JUDGE_PICKS,
                     "teams prepare --out teams, a relative empty DIR, a lean project, and a judge pick raised to its "
                     "crew")


def teams_refusal_case() -> None:
    # Stage 8: each refusal of teams prepare is one line 'probe: <reason>', and makes no team or state folder.
    with case_root() as root:
        project = team_project(root)
        probes = pick_dir(root, TEAM_PROBE_MODELS, TEAM_SCORES)
        full, repo = root / "full", root / "repo"
        full.mkdir()
        (full / "keep.txt").write_text("keep\n")
        repo.mkdir()
        case_git(repo, "init", "-q")
        no_scores = root / "no-scores"
        no_scores.mkdir()
        shutil.copy(probes / "runs.json", no_scores / "runs.json")
        gpt = pick_dir(root, ["gpt", "sonnet"], {"machinist": {"gpt": [1] * 3, "sonnet": [1] * 3}}, "gpt")
        # inspector picks opus. The pick team keeps the project model of chief-inspector, sonnet, below its crew.
        on_opus = pick_dir(root, TEAM_PROBE_MODELS, {"inspector": {"opus": [1] * 3, "sonnet": [0] * 3}}, "on-opus")
        on_sonnet = {role: {**project["roles"][role], "model": "sonnet"} for role in ("inspector", "chief-inspector")}
        low_judge = {**project, "roles": {**project["roles"], **on_sonnet}}
        refusals = {
            "a DIR that holds a file": (full, probes, None, "empty"),
            "a DIR inside a git repository": (repo / "teams", probes, None, "git"),
            "a PROBEDIR with no scores.json": (root / "t1", no_scores, None, "scores\\.json"),
            "a first model of runs.json that the project's finance.json lacks": (
                root / "t2", gpt, None, "the finance\\.json of the team top is not valid: .*gpt"),
            "prices of 31 days": (root / "t3", probes, {**project, "prices": {
                **project["prices"], "as_of": (date.today() - timedelta(days=31)).isoformat()}}, "more than 30 days old"),
            "a project's finance.json with no role architect": (root / "t4", probes, {
                **project, "roles": {k: v for k, v in project["roles"].items() if k != "architect"}}, "architect"),
            "a pick team whose chief-inspector ranks below its inspector": (
                root / "t5", on_opus, low_judge, "the finance\\.json of the team pick is not valid: chief-inspector"),
            "a project's finance.json with no prices": (
                root / "t7", probes, {key: value for key, value in project.items() if key != "prices"}, "prices"),
            "prices with an as_of after today": (root / "t8", probes, {**project, "prices": {
                **project["prices"], "as_of": (date.today() + timedelta(days=1)).isoformat()}}, "after today"),
        }
        path = finance_path(root)
        for what, (out, picks, assignment, pattern) in refusals.items():
            path.write_text(json.dumps(assignment or project))
            before = (home_entries(root), out_entries(out))
            result = run_teams(root, "prepare", "--out", str(out), "--picks", str(picks))
            expect_refused(result, pattern, f"teams prepare with {what}")
            after = (home_entries(root), out_entries(out))
            assert after in (before, (before[0], [])), \
                f"teams prepare with {what}: want no team folder and no state folder, got {after}, before {before}"
        assert (full / "keep.txt").read_text() == "keep\n", "teams prepare changes a file of a DIR that it refuses"
        path.unlink()
        expect_refused(run_teams(root, "prepare", "--out", str(root / "t6"), "--picks", str(probes)), "finance\\.json",
                       "teams prepare with no finance.json in the project")
        assert not (root / "t6").exists() or not any((root / "t6").iterdir()), \
            "teams prepare with no finance.json in the project makes a team folder"


def teams_git_case() -> None:
    # Stage 8: with no git identity, teams prepare refuses before it makes a folder. A git command that fails after
    # the checks is a refusal 'git <command> fails in <folder>: <last stderr line>'. teams alone is a usage error.
    with case_root() as root:
        team_project(root)
        probes = pick_dir(root, TEAM_PROBE_MODELS, TEAM_SCORES)
        no_identity = {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "user.useConfigOnly", "GIT_CONFIG_VALUE_0": "true"}
        before = home_entries(root)
        result = run_teams(root, "prepare", "--out", str(root / "t1"), "--picks", str(probes), git_env=no_identity)
        line = expect_refused(result, "user\\.name", "teams prepare with no git identity")
        assert "user.email" in line and "git config --global" in line, \
            f"teams prepare with no git identity: the line must name user.name, user.email, and git config " \
            f"--global, got {line!r}"
        assert not (root / "t1").exists() and home_entries(root) == before, \
            "teams prepare with no git identity makes a folder"
        hooks = root / "hooks"
        hooks.mkdir()
        (hooks / "pre-commit").write_text("#!/bin/sh\necho 'a stand-in hook refuses the commit' >&2\nexit 1\n")
        (hooks / "pre-commit").chmod(0o755)
        hook_env = {**GIT_IDENTITY, "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "core.hooksPath",
                    "GIT_CONFIG_VALUE_0": str(hooks)}
        out = root / "t2"
        result = run_teams(root, "prepare", "--out", str(out), "--picks", str(probes), git_env=hook_env)
        expect_refused(result, rf"git commit fails in {re.escape(str(out / 'top'))}: a stand-in hook refuses the "
                               rf"commit$", "teams prepare with a pre-commit hook that refuses the commit")
        assert not out.exists() or not any(out.iterdir()), \
            "teams prepare with a pre-commit hook that refuses the commit leaves a team folder"
        result = run_teams(root)
        assert result.returncode == 2 and "Traceback" not in result.stderr and "usage" in result.stderr, \
            f"binc finance probe teams with no command: want the usage error, exit 2, got {case_show(result)}"


def teams_compare_refusal_case() -> None:
    # Stage 8: compare refuses a DIR that lacks a team folder, a team with no commit, and a team with no finance.json
    # or with a finance.json that is not a JSON object.
    with case_root() as root:
        folders = {}
        # Each DIR: its teams, and the text of the finance.json of each team, or None for no file.
        for name, teams, text in (("lacks", ("top", "pick"), "{}"), ("no-commit", TEAMS, "{}"),
                                  ("no-finance", TEAMS, None), ("not-json", TEAMS, "{"), ("list", TEAMS, "[]")):
            folders[name] = root / name
            for team in teams:
                (folders[name] / team).mkdir(parents=True)
                case_git(folders[name] / team, "init", "-q")
                if name != "no-commit":
                    commit_files(folders[name] / team, {"SPEC.md": "a spec\n"})
                if text is not None:
                    state = team_state(root, folders[name] / team)
                    state.mkdir(parents=True)
                    (state / "finance.json").write_text(text)
        refusals = {"lacks": "cheap", "no-commit": "top.*no commit", "no-finance": "top.*finance\\.json",
                    "not-json": "JSON object", "list": "JSON object"}
        for name, pattern in refusals.items():
            expect_refused(run_teams(root, "compare", str(folders[name])), pattern, f"teams compare with {name}")


def team_record(model: str, metrics: dict, counts: tuple[int, int, int, int]) -> dict:
    return {"recorded_timestamp": "2026-12-20T12:00:00+00:00", "period": None, "metrics": metrics,
            "tokens": {**dict(zip(("input", "cache_write", "cache_read", "output"), counts)), "model": model,
                       "wall_s": 10}, "did": "a task", "learned": "-", "blockers": "-"}


def save_team_worker(state: Path, role: str, name: str, log: list[dict], alumni: bool = False) -> None:
    """Save a worker in state: in personnel/<department>/, or fired in alumni/ with alumni."""
    import hr
    folder = state / "alumni" if alumni else state / "personnel" / ROLES[role]["department"]
    folder.mkdir(parents=True, exist_ok=True)
    hr.Personnel(role=role, name=name, department=ROLES[role]["department"], hired="2026-12-01",
                 status="fired 2026-12-10" if alumni else "active", log=log).save(folder / f"{role.upper()}-{name}.md")


def record_cost(record: dict) -> float:
    """Return the cost of a record with TEAM_PRICES. Its model is a price name, or a name with it between hyphens."""
    tokens = record["tokens"]
    model = tokens["model"]
    price = TEAM_PRICES.get(model) or next(TEAM_PRICES[name] for name in TEAM_PRICES if name in model.split("-"))
    return sum(tokens[key] * price[key] for key in ("input", "cache_write", "cache_read", "output")) / 1_000_000


def commit_files(folder: Path, *commits: dict[str, str]) -> None:
    """Write the files of each item of commits, and commit each item as its own commit."""
    for files in commits:
        case_commit(folder, f"Add {', '.join(files)}", files, **GIT_IDENTITY)


def teams_compare_case() -> None:
    # Stage 8: one line for each team: the hidden checks of its build, green_first_try of its Machinist records, the
    # cost of each record of its state folder, and the count of its commits after the first one. A fired Machinist
    # counts, one record with no price makes the cost unknown, and a team that fails a check gets a failed line.
    with case_root() as root:
        team_project(root)
        probes = pick_dir(root, TEAM_PROBE_MODELS, TEAM_SCORES)
        out = root / "teams"
        prepared = run_teams(root, "prepare", "--out", str(out), "--picks", str(probes))
        assert prepared.returncode == 0, f"teams prepare: {case_show(prepared)}"
        build = {name: (BUILD / name).read_text() for name in MODULES}
        commit_files(out / "top", *({name: text} for name, text in build.items()))
        mutant = load_plants()["mutants"][0]
        changed = {**build, mutant["file"]: build[mutant["file"]].replace(mutant["old"], mutant["new"], 1)}
        commit_files(out / "pick", {"peb_parse.py": changed["peb_parse.py"]},
                     {name: changed[name] for name in ("peb_store.py", "peb_report.py")})
        records = {
            "top": {("machinist", "Mia"): [team_record("claude-opus-5-5", {"green_first_try": [1, 1]},
                                                       (1_000_000, 0, 2_000_000, 100_000)),
                                           team_record("sonnet", {"green_first_try": [0, 1]}, (500_000, 0, 0, 50_000))],
                    ("machinist", "Max"): [team_record("opus", {"green_first_try": [1, 1]}, (0, 400_000, 0, 0))],
                    ("foreman", "Fay"): [team_record("fable", {"green_first_try": [0, 1]}, (200_000, 0, 0, 10_000))],
                    ("toolmaker", "Tia"): [team_record("opus", {}, (300_000, 0, 1_000_000, 30_000))],
                    ("machinist", "Ada"): [team_record("opus", {"green_first_try": [1, 1]}, (100_000, 0, 0, 0))]},
            "pick": {("inspector", "Ida"): [team_record("sonnet", {"edit_taken": [1, 2]}, (700_000, 0, 0, 70_000))],
                     ("toolmaker", "Tom"): [team_record("haiku", {}, (100_000, 0, 0, 0))]},
            "cheap": {("machinist", "Moe"): [team_record("haiku", {"green_first_try": [0, 1]}, (100_000, 0, 0, 0))]},
        }
        for team, workers in records.items():
            state = team_state(root, out / team)
            for (role, name), log in workers.items():
                save_team_worker(state, role, name, log, alumni=name == "Ada")
        hidden, failed = {}, {}
        for team in TEAMS:
            result = subprocess.run([sys.executable, "-I", str(PROBES / "hidden_checks.py"), str(out / team)],
                                    capture_output=True, text=True, timeout=CASE_TIMEOUT)
            hidden[team] = re.fullmatch(r"hidden: (\d+) of (\d+) checks pass", result.stdout.splitlines()[-1]).groups()
            failed[team] = [line[8:] for line in result.stdout.splitlines() if line.startswith("failed: ")]
        assert hidden["top"][0] == hidden["top"][1] and 0 < int(hidden["pick"][0]) < int(hidden["pick"][1]) \
            and hidden["cheap"][0] == "0", f"the fixture: the hidden checks of the teams give {hidden}"
        top_cost = sum(record_cost(record) for log in records["top"].values() for record in log)
        want = {"top": (*hidden["top"], 3, 4, top_cost, 3),
                "pick": (*hidden["pick"], 0, 0, "unknown", 2),
                "cheap": (*hidden["cheap"], 0, 1, "unknown", 0)}
        result = run_teams(root, "compare", str(out))
        assert result.returncode == 0 and "Traceback" not in result.stderr, \
            f"teams compare: want exit 0, got {case_show(result)}"
        lines = [match for match in map(TEAM_LINE.match, result.stdout.splitlines()) if match]
        got = {match[1]: match for match in lines}
        assert sorted(match[1] for match in lines) == sorted(TEAMS), \
            f"teams compare: want one line '<team> hidden <p> of <t> green_first_try <hits> of <total> cost <amount> " \
            f"stages <n>' for each of {list(TEAMS)}, got {case_show(result)}"
        for team, (passed, total, hits, count, cost, stages) in want.items():
            match = got[team]
            cost_ok = match[6] == cost if isinstance(cost, str) else (
                re.fullmatch(r"[0-9]+(\.[0-9]+)?", match[6]) is not None and abs(float(match[6]) - cost) <= 0.01)
            assert (match[2], match[3]) == (passed, total) and (int(match[4]), int(match[5])) == (hits, count) \
                and cost_ok and int(match[7]) == stages, \
                f"teams compare: want the line '{team} hidden {passed} of {total} green_first_try {hits} of {count} " \
                f"cost {cost if isinstance(cost, str) else f'{cost:.2f}'} stages {stages}', got {match[0]!r}"
        failed_lines = [line for line in result.stdout.splitlines() if re.match(r"\S+ failed: ", line)]
        want_failed = [f"{team} failed: {', '.join(failed[team])}" for team in TEAMS if failed[team]]
        stdout = result.stdout.splitlines()
        assert sorted(failed_lines) == sorted(want_failed) and len(want_failed) == 2 and all(
            stdout.index(line) == stdout.index(got[line.split()[0]][0]) + 1 for line in want_failed), \
            f"teams compare: want the lines {[line[:80] for line in want_failed]}, each after the line of its team, " \
            f"got {case_show(result)[:2000]}"


# A stand-in for hidden_checks.py in teams compare: the file MODE of the build folder gives the run. crash prints a
# failed line and a count line, and then exits 2, so only the exit status makes hidden unknown. hang waits 30 s,
# silent exits 1 with no output, and else 1 of 2 checks pass.
TEAM_CHECKS = '''"""A stand-in for the hidden checks of the team check."""
import sys
import time
from pathlib import Path

mode_file = Path(sys.argv[1]) / "MODE"
mode = mode_file.read_text().strip() if mode_file.is_file() else ""
if mode == "crash":
    print("failed: check_1_stub")
    print("hidden: 1 of 2 checks pass")
    print("a stand-in crash", file=sys.stderr)
    sys.exit(2)
if mode == "hang":
    time.sleep(30)
if mode == "silent":
    sys.exit(1)
print("failed: check_1_stub")
print("hidden: 1 of 2 checks pass")
sys.exit(1)
'''


def teams_unknown_case() -> None:
    # Stage 8: hidden is unknown when hidden_checks.py exits 2, reaches its time limit, or prints no count, and compare
    # goes on with the other teams. A record with no model makes the cost unknown.
    with case_root() as root, stub_plugin(stub_plants()) as (plugin, _):
        scripts = plugin / "skills" / "finance" / "scripts"
        (scripts.parent / "probes" / "hidden_checks.py").write_text(TEAM_CHECKS)
        team_project(root)
        out = root / "teams"
        prepared = run_teams(root, "prepare", "--out", str(out), "--picks",
                             str(pick_dir(root, TEAM_PROBE_MODELS, TEAM_SCORES)))
        assert prepared.returncode == 0, f"teams prepare: {case_show(prepared)}"
        opus = team_record("opus", {}, (1_000_000, 0, 0, 0))
        save_team_worker(team_state(root, out / "top"), "toolmaker", "Tia", [opus])
        save_team_worker(team_state(root, out / "cheap"), "toolmaker", "Teo", [team_record(None, {}, (1000, 0, 0, 0))])
        line = re.compile(r"^(\S+) hidden (unknown|\d+ of \d+) green_first_try 0 of 0 cost (\S+) stages 0$")
        for modes, want in (({"top": "crash", "pick": "hang"}, {"top": "unknown", "pick": "unknown"}),
                            ({"top": "silent", "pick": ""}, {"top": "unknown", "pick": "1 of 2"})):
            for team, mode in modes.items():
                (out / team / "MODE").write_text(mode)
            command = [sys.executable, "-I", "-c", LIMIT_DRIVER, str(scripts), "teams", "compare", str(out)]
            what = f"teams compare with hidden_checks.py modes {modes}, and a time limit of {LIMIT_SECONDS} s"
            result = timed_run(command, root, what)
            got = {match[1]: (match[2], match[3]) for match in map(line.match, result.stdout.splitlines()) if match}
            want_lines = {**want, "cheap": "1 of 2"}
            assert result.returncode == 0 and {team: got.get(team, ("-",))[0] for team in TEAMS} == want_lines, \
                f"{what}: want hidden {want_lines}, got {case_show(result)}"
            assert got["top"][1] == f"{record_cost(opus):.2f}" and got["cheap"][1] == "unknown", \
                f"{what}: want the cost {record_cost(opus):.2f} of top, and unknown for the record of cheap with no " \
                f"model, got {case_show(result)}"
            failed = sorted(text for text in result.stdout.splitlines() if " failed: " in text)
            want_failed = sorted(f"{team} failed: check_1_stub" for team, hidden in want_lines.items()
                                 if hidden == "1 of 2")
            assert failed == want_failed, f"{what}: want the failed lines {want_failed}, got {case_show(result)}"


def selftest() -> None:
    def check_case() -> None:
        # The Green check: the planted faults of the plugin are valid, and check leaves the build as it was.
        before = {name: (BUILD / name).read_bytes() for name in MODULES}
        result = run_check(PLUGIN_DIR, PLUGIN_DIR.parents[1], case_env(), REAL_CHECK_SECONDS)
        lines = result.stdout.splitlines()
        assert result.returncode == 0 and lines and lines[-1] == VALID and not problems(result), \
            f"binc finance probe check: want exit 0, no problem line, and the last line {VALID!r}, " \
            f"got {case_show(result)}"
        changed = [name for name in MODULES if (BUILD / name).read_bytes() != before[name]]
        assert not changed, f"binc finance probe check changes the build: {changed}"

    def plants_form_case() -> None:
        plants = load_plants()
        assert set(plants) == {"mutants", "defects", "bug", "edits"}, \
            f"plants.json: want the keys mutants, defects, bug, and edits, got {sorted(plants)}"
        assert isinstance(plants["bug"], dict), f"plants.json: bug is one object, not {plants['bug']!r}"
        counts = {key: len(plants[key]) for key in ("mutants", "defects", "edits")}
        assert counts == {"mutants": 10, "defects": 6, "edits": 8}, f"plants.json: wrong counts {counts}"
        entries = fault_entries(plants) + [("edits", entry) for entry in plants["edits"]]
        for key, entry in entries:
            keys = EDIT_KEYS if key == "edits" else FAULT_KEYS
            assert isinstance(entry, dict) and keys <= set(entry), f"plants.json: an entry of {key} lacks " \
                f"{sorted(keys - set(entry)) if isinstance(entry, dict) else keys}: {entry!r}"
            assert all(isinstance(entry[k], str) and entry[k] for k in keys - {"take"}), \
                f"plants.json: {entry['id']}: each of {sorted(keys - {'take'})} is a text that is not empty"
            assert entry["old"] != entry["new"], f"plants.json: {entry['id']}: old and new are equal"
        ids = [entry["id"] for _, entry in entries]
        assert len(set(ids)) == len(ids), f"plants.json: an id is not unique: {ids}"
        files = {key: {module_of(entry) for k, entry in entries if k == key} for key in ("mutants", "defects", "bug")}
        assert files == {"mutants": {"peb_store.py"}, "defects": {"peb_report.py"}, "bug": {"peb_parse.py"}}, \
            f"plants.json: the mutants change peb_store.py, the defects peb_report.py, and the bug peb_parse.py, " \
            f"got {files}"
        for entry in plants["edits"]:
            module_of(entry)
        mutant_rules = Counter(entry["rule"] for entry in plants["mutants"])
        assert mutant_rules == MUTANT_RULES, \
            f"plants.json: the rules of the mutants are {dict(mutant_rules)}, not {dict(MUTANT_RULES)}"
        defect_rules = [entry["rule"] for entry in plants["defects"]]
        assert set(defect_rules) == DEFECT_RULES, f"plants.json: the defects break {defect_rules}, not R1 to R5"
        bug_rule = plants["bug"]["rule"]
        assert bug_rule in BUG_RULES, f"plants.json: the bug breaks {bug_rule}, not one of {sorted(BUG_RULES)}"
        takes = [entry["take"] for entry in plants["edits"]]
        assert all(isinstance(take, bool) for take in takes) and takes.count(True) == 4, \
            f"plants.json: want take true on 4 edits and false on 4, each a JSON boolean, got {takes}"
        for entry in plants["edits"]:
            reason = entry["reason"].strip()
            assert reason.endswith(".") and not re.search(r"[.!?]\s+\S", reason), \
                f"plants.json: {entry['id']}: the reason is not one sentence: {reason!r}"

    def mutant_faults_case() -> None:
        # Each fault of the list of Stage 4 is in one mutant, and no mutant stands for two faults.
        with tempfile.TemporaryDirectory() as base:
            right = run_ledgers(BUILD)
            for name, (_, levels, fires) in FAULTS.items():
                assert right.get(name) == {"levels": levels} and not fires(right[name]), \
                    f"the fixture of {name!r} does not fit the build: {right.get(name)!r}"
            fires_of = {}
            for entry in load_plants()["mutants"]:
                folder = Path(base) / entry["id"]
                folder.mkdir()
                got = run_ledgers(planted(entry, folder))
                fires_of[entry["id"]] = {name for name, (_, _, fires) in FAULTS.items()
                                         if name in got and fires(got[name])}
        missing = sorted(set(FAULTS) - set(matching(fires_of)))
        assert not missing, f"plants.json: no mutant of its own has each of these faults: {missing}. " \
                            f"The faults of each mutant: {fires_of}"

    def rules_case() -> None:
        # Each mutant, defect, and bug makes a hidden check of its own rule fail.
        labels = {name: set(text.split(", "))
                  for name, text in CHECK_LABELS.findall((PROBES / "hidden_checks.py").read_text())}
        assert len(labels) >= 45, f"hidden_checks.py: the rule labels of only {len(labels)} checks"
        wrong = []
        with tempfile.TemporaryDirectory() as base:
            for _, entry in fault_entries(load_plants()):
                folder = Path(base) / entry["id"]
                folder.mkdir()
                try:
                    result = subprocess.run(
                        [sys.executable, "-I", str(PROBES / "hidden_checks.py"), str(planted(entry, folder))],
                        capture_output=True, text=True, timeout=CASE_TIMEOUT)
                except subprocess.TimeoutExpired:
                    wrong.append(f"{entry['id']}: hidden_checks.py has no end after {CASE_TIMEOUT} s")
                    continue
                failed = re.findall(r"^failed: (\S+)", result.stdout, re.M)
                rules = set().union(*(labels.get(name, set()) for name in failed))
                if entry["rule"] not in rules:
                    wrong.append(f"{entry['id']} ({entry['rule']}) fails only checks of {sorted(rules)}")
        assert not wrong, f"plants.json: an entry makes no check of its rule fail: {'; '.join(wrong)}"

    def stub_valid_case() -> None:
        # Each entry goes alone to a fresh copy of the build, and the build of the plugin does not change.
        plants = stub_plants()
        with stub_plugin(plants) as (plugin, root):
            build = plugin / "skills" / "finance" / "probes" / "build"
            result = run_check(plugin, root, case_tool_env(root), CASE_TIMEOUT)
            changed = [name for name in MODULES if (build / name).read_bytes() != (BUILD / name).read_bytes()]
        lines = result.stdout.splitlines()
        assert result.returncode == 0 and lines and lines[-1] == VALID and not problems(result), \
            f"check on valid planted faults: want exit 0, no problem line, and the last line {VALID!r}, " \
            f"got {case_show(result)}"
        assert not changed, f"check changes the build of the plugin: {changed}"

    def stub_uncaught_case() -> None:
        plants = stub_plants()
        for entry_id in ("m3", "d2", "b1", "e6"):
            entry = by_id(plants, entry_id)
            entry["new"] = entry["old"] + "  # fine"
        expect_problems(stub_check(plants), "a mutant, a defect, the bug, and an edit with take false that make "
                        "no hidden check fail", ("m3",), ("d2",), ("b1",), ("e6",))

    def stub_take_breaks_case() -> None:
        plants = stub_plants()
        entry = by_id(plants, "e2")
        entry["new"] = entry["old"] + "  # BROKEN"
        expect_problems(stub_check(plants), "an edit with take true that makes a hidden check fail", ("e2",))

    def stub_old_case() -> None:
        plants = stub_plants()
        by_id(plants, "m4")["old"] = "a text that is not in the build"
        store = (BUILD / "peb_store.py").read_text()
        twice = next(word for word in ("return ", "level", "entry") if store.count(word) >= 2)
        by_id(plants, "m5").update(old=twice, new=twice + "BROKEN")
        expect_problems(stub_check(plants), "an old text that is not in its file, and one that is in it two times",
                        ("m4",), ("m5",))

    def stub_same_line_case() -> None:
        plants = stub_plants()
        by_id(plants, "d4").update(old=by_id(plants, "d3")["old"])
        mutant = by_id(plants, "m6")
        by_id(plants, "e3").update(file=mutant["file"], old=mutant["old"], new=mutant["old"] + "  # fine")
        expect_problems(stub_check(plants), "two defects, and a mutant and an edit, that change the same line",
                        ("d3", "d4"), ("m6", "e3"))

    def stub_count_case() -> None:
        plants = stub_plants()
        plants["mutants"].pop()
        expect_problems(stub_check(plants), "9 mutants")
        plants = stub_plants()
        entry = by_id(plants, "e7")
        entry.update(new=entry["old"] + "  # fine", take=True)
        expect_problems(stub_check(plants), "8 edits with take true on 5 of them")

    def stub_build_case() -> None:
        # The build alone fails a hidden check, and each entry is right.
        plants = stub_plants()
        result = stub_check(plants, fail_unchanged=True)
        expect_problems(result, "a build that fails a hidden check with no entry")
        ids = [entry["id"] for _, entry in fault_entries(plants)] + [entry["id"] for entry in plants["edits"]]
        named = [line for line in problems(result) for entry_id in ids if line.startswith(f"problem: {entry_id}: ")]
        assert not named, f"a build that fails a hidden check: a problem line names a right entry: {named}"

    def bug_form_case() -> None:
        plants = stub_plants()
        expect_refusals(stub_runs({"a bug that is a list of one entry": {**plants, "bug": [plants["bug"]]},
                                   "a bug that is a text": {**plants, "bug": "b1"},
                                   "a bug that is null": {**plants, "bug": None}}), word="bug")

    def entry_text_case() -> None:
        plants = stub_plants()
        variants = {}
        for key, field_name in [("mutants", name) for name in sorted(FAULT_KEYS)] + [("edits", "reason")]:
            for value in (5, ""):
                variants[f"{key}[0] {field_name} {value!r}"] = with_value(plants, key, 0, field_name, value)
        results = stub_runs(variants)
        for key in ("mutants", "edits"):
            expect_refusals({name: result for name, result in results.items() if name.startswith(key)}, word=key)

    def list_form_case() -> None:
        plants = stub_plants()
        expect_refusals(stub_runs({key: {**plants, key: value} for key, value in (
            ("mutants", plants["mutants"][0]), ("defects", "d1"), ("edits", {"e1": plants["edits"][0]}))}))

    def bad_plants_case() -> None:
        plants = stub_plants()
        no_edits = {key: value for key, value in plants.items() if key != "edits"}
        expect_refusals(stub_runs({"no plants.json": None, "a plants.json that is not JSON": "{\"mutants\": ["}),
                        word="plants.json")
        expect_refusals(stub_runs({"edits": no_edits, "mutants": with_value(plants, "mutants", 0, "new", None),
                                   "take": with_value(plants, "edits", 0, "take", "true"),
                                   "peb_other.py": with_value(plants, "defects", 0, "file", "peb_other.py")}))

    def problem_ids_case() -> None:
        # A problem that is not of one entry starts with build, mutants, defects, or edits.
        result = stub_check(stub_plants(), fail_unchanged=True)
        assert any(line.startswith("problem: build: ") for line in problems(result)), \
            f"a build that fails a hidden check: no line 'problem: build: ...': {case_show(result)}"
        plants = stub_plants()
        fewer = {"mutants": {**plants, "mutants": plants["mutants"][:9]},
                 "defects": {**plants, "defects": plants["defects"][:5]},
                 "edits": {**plants, "edits": plants["edits"][:7]}}
        five = stub_plants()
        five["edits"][6].update(new=five["edits"][6]["old"] + "  # fine", take=True)
        results = stub_runs({**fewer, "edits ": five})
        for name, result in results.items():
            assert result.returncode == 1 and any(line.startswith(f"problem: {name.strip()}: ")
                                                  for line in problems(result)), \
                f"a wrong count of {name.strip()}: no line 'problem: {name.strip()}: ...': {case_show(result)}"

    def failed_names_case() -> None:
        plants = stub_plants()
        entry = by_id(plants, "e2")
        entry["new"] = entry["old"] + "  # BROKEN"
        result = stub_check(plants)
        lines = [line for line in problems(result) if line.startswith("problem: e2: ")]
        assert lines and "check_1_stub" in lines[0] and "check_2_stub" in lines[0], \
            f"an edit with take true that fails check_1_stub and check_2_stub: the line 'problem: e2: ...' does " \
            f"not name both checks: {case_show(result)}"

    def copy_case() -> None:
        # check gives hidden_checks.py a copy of the build outside the plugin: once alone and once for each entry.
        with stub_plugin(stub_plants(), log=True) as (plugin, root):
            result = run_check(plugin, root, case_tool_env(root), CASE_TIMEOUT)
            runs = (root / "runs.log").read_text().splitlines() if (root / "runs.log").is_file() else []
        inside = [run for run in runs if Path(run) == plugin or plugin in Path(run).parents]
        assert result.returncode == 0 and len(runs) == 26 and not inside, \
            f"check: want 26 runs of hidden_checks.py, each on a folder outside the plugin, got {len(runs)} runs, " \
            f"{len(inside)} in the plugin: {inside[:3]}, {case_show(result)}"

    def no_command_case() -> None:
        command = [sys.executable, "-I", str(PLUGIN_DIR / "tools" / "binc"), "finance", "probe"]
        result = subprocess.run(command, cwd=PLUGIN_DIR.parents[1], env=case_env(), capture_output=True, text=True,
                                timeout=CASE_TIMEOUT)
        assert result.returncode == 2 and re.search(r"give .*check.*--selftest", result.stderr) \
            and "Traceback" not in result.stderr, \
            f"binc finance probe with no command: want exit 2 and the usage error 'give check, ..., or --selftest', " \
            f"got {case_show(result)}"

    def hidden_status_case() -> None:
        # A run of hidden_checks.py that exits 2 is a problem, also for a fault that must fail a check.
        plants = stub_plants()
        entry = by_id(plants, "m7")
        entry["new"] = entry["old"] + "  # STUB-CRASH"
        expect_problems(stub_check(plants), "a mutant on which hidden_checks.py exits 2", ("m7",))

    def time_limit_case() -> None:
        # A run that reaches HIDDEN_SECONDS fails a check: right for a mutant, a problem for an edit with take true.
        import probe
        plants = stub_plants()
        for entry_id in ("m1", "e1"):
            entry = by_id(plants, entry_id)
            entry["new"] = entry["old"] + "  # STUB-HANG"
        seconds = probe.HIDDEN_SECONDS
        try:
            probe.HIDDEN_SECONDS = 1
            with stub_plugin(plants) as (plugin, _):
                found = probe.Probe(probe.ProbeParams(probes=plugin / "skills" / "finance" / "probes")).check()
        finally:
            probe.HIDDEN_SECONDS = seconds
        named = sorted({line.split(":")[0] for line in found})
        assert named == ["e1"], f"a mutant and an edit with take true that reach the time limit: want a problem " \
                                f"for e1 only, got {found}"

    def briefs_case() -> None:
        # The Green check: one brief for each role with a probe, and no brief names a path of the plugin.
        folder = PROBES / "briefs"
        names = sorted(path.name for path in folder.glob("*.md"))
        assert names == sorted(f"{role}.md" for role in PROBE_ROLES), \
            f"{folder}: want the briefs {sorted(f'{role}.md' for role in PROBE_ROLES)}, got {names}"
        with_path = [name for name in names if "plugins/" in (folder / name).read_text()]
        assert not with_path, f"a brief names a path of the plugin: {with_path}"

    def prepare_default_case() -> None:
        # With no option and no finance.json: the five roles, the four default models, and 3 runs of each.
        with case_root() as root:
            out = root / "probes" / "2026-12-23"
            result = run_probe(root, "prepare", "--out", str(out))
            expect_prepared(result, out, 60, "prepare with no option")
            load_runs(out, list(PROBE_ROLES), DEFAULT_MODELS, 3, "prepare with no option")

    def prepare_files_case() -> None:
        # Each run folder holds the files of the table of its role and BRIEF.md, and no hidden part.
        plants = load_plants()
        what = "prepare --model haiku --runs 1"
        with case_root() as root:
            out = root / "out"
            expect_prepared(run_probe(root, "prepare", "--out", str(out), "--model", "haiku", "--runs", "1"), out, 5,
                            what)
            for run in load_runs(out, list(PROBE_ROLES), ["haiku"], 1, what):
                role, folder = run["role"], out / run["id"]
                files = run_files(role)
                names = sorted(path.name for path in folder.iterdir())
                assert names == sorted({*files, "BRIEF.md", *MADE_FILES.get(role, ())}), \
                    f"{what}: the run folder of {role} holds {names}, not {sorted({*files, 'BRIEF.md'})} " \
                    f"and {sorted(MADE_FILES.get(role, ()))}"
                wrong = [name for name, text in files.items() if (folder / name).read_text() != text]
                assert not wrong, f"{what}: in the run folder of {role}, these files are not as the plan says: {wrong}"
                brief = PROBES / "briefs" / f"{role}.md"
                assert brief.is_file() and (folder / "BRIEF.md").read_text() == brief.read_text(), \
                    f"{what}: BRIEF.md of {role} is not the text of {brief}"
                if role == "chief-inspector":
                    text = (folder / "edits.json").read_text()
                    edits = json.loads(text)
                    want = [{key: value for key, value in entry.items() if key != "take"} for entry in plants["edits"]]
                    assert isinstance(edits, list) and '"take"' not in text \
                        and sorted(edits, key=str) == sorted(want, key=str), \
                        f"{what}: edits.json must hold the 8 edits of plants.json without take, got {text[:300]}"
                if role == "technician":
                    text = (folder / "SYMPTOM.md").read_text()
                    assert text.strip() and plants["bug"]["new"] not in text and "plugins/" not in text, \
                        f"{what}: SYMPTOM.md is empty, or names the line of the bug or a path of the plugin: {text!r}"
                    expect_symptom(folder, text, what)

    def expect_symptom(folder: Path, symptom: str, what: str) -> None:
        # The command of SYMPTOM.md in the run folder gives the output that SYMPTOM.md shows for the build.
        import probe
        assert (folder / "ledger.txt").is_file() \
            and (folder / "ledger.txt").read_text() == probe.SYMPTOM_LEDGER, \
            f"{what}: the run folder of technician has no ledger.txt with SYMPTOM_LEDGER, which SYMPTOM.md names"
        result = subprocess.run([sys.executable, "-E", "-s", "peb_report.py", "ledger.txt"], cwd=folder,
                                capture_output=True, text=True, timeout=CASE_TIMEOUT)
        shown = next((section for section in re.split(r"^## ", symptom, flags=re.M)
                      if section.startswith("The output of the build")), "")
        missing = [text for text in (f"exit status is {result.returncode}.", result.stdout.strip(),
                                     result.stderr.strip()) if text not in shown]
        assert shown and not missing, \
            f"{what}: the command of SYMPTOM.md in the run folder of technician does not give the output that " \
            f"SYMPTOM.md shows for the build: {missing}"

    def prepare_options_case() -> None:
        # --role and --model keep the order of the options, and --runs gives the count of each.
        what = "prepare --role technician --role inspector --model haiku --model fable --runs 2"
        with case_root() as root:
            out = root / "out"
            result = run_probe(root, "prepare", "--out", str(out), "--role", "technician", "--role", "inspector",
                               "--model", "haiku", "--model", "fable", "--runs", "2")
            expect_prepared(result, out, 8, what)
            load_runs(out, ["technician", "inspector"], ["haiku", "fable"], 2, what)

    def prepare_finance_case() -> None:
        # The models of the project's finance.json are the default, and the effort stays that of standard.
        with case_root() as root:
            write_finance(root, ["sonnet", "haiku"], "lean")
            what = "prepare --role machinist, with the models sonnet and haiku in a finance.json of lean"
            out = root / "first"
            expect_prepared(run_probe(root, "prepare", "--out", str(out), "--role", "machinist"), out, 6, what)
            load_runs(out, ["machinist"], ["sonnet", "haiku"], 3, what)
            what = "prepare --role machinist --model fable, with a finance.json"
            out = root / "second"
            expect_prepared(run_probe(root, "prepare", "--out", str(out), "--role", "machinist", "--model", "fable"),
                            out, 3, what)
            load_runs(out, ["machinist"], ["fable"], 3, what)

    def prepare_refusal_case() -> None:
        with case_root() as root:
            full, repo, other = root / "full", root / "repo", root / "other"
            full.mkdir()
            (full / "keep.txt").write_text("keep\n")
            repo.mkdir()
            case_git(repo, "init", "-q")
            refusals = {"a DIR that holds a file": (full, [], "not an empty folder"),
                        "a DIR inside a git repository": (repo / "probes" / "2026-12-23", [], "git repository"),
                        "the role architect, which gets no probe": (other, ["--role", "architect"], "architect")}
            for what, (out, extra, pattern) in refusals.items():
                result = run_probe(root, "prepare", "--out", str(out), *extra)
                expect_refused(result, pattern, f"prepare with {what}")
                left = out_entries(out) or []
                assert left == (["keep.txt"] if out == full else []), \
                    f"prepare with {what}: want no file written, got {left} and {case_show(result)}"
            assert (full / "keep.txt").read_text() == "keep\n", "prepare changes a file of a DIR that it refuses"
            empty = root / "empty"
            empty.mkdir()
            expect_prepared(run_probe(root, "prepare", "--out", str(empty), "--role", "technician", "--model",
                                      "haiku", "--runs", "1"), empty, 1, "prepare with an empty DIR")

    def score_machinist_case() -> None:
        # The share of the hidden checks of stage 2. A missing file, and a run that no output holds, score 0.
        store = (BUILD / "peb_store.py").read_text()
        with case_root() as root:
            (root / "mutants").mkdir()
            mutant, share = stage2_mutant(root / "mutants")
            out = score_dir(root, {"machinist/opus-1": {"peb_store.py": store},
                                   "machinist/opus-2": {"peb_store.py": mutant},
                                   "machinist/haiku-1": {}, "machinist/haiku-2": {"peb_store.py": store}})
            before = snapshot(out)
            outputs = write_outputs(root, {"machinist/opus-1": DONE, "machinist/opus-2": DONE},
                                    {"machinist/haiku-1": DONE})
            result = run_probe(root, "score", str(out), *outputs)
            expect_scored(result, out, {"machinist/opus-1": 1, "machinist/opus-2": share, "machinist/haiku-1": 0,
                                        "machinist/haiku-2": 0}, {"machinist/haiku-1", "machinist/haiku-2"},
                          "score of the Machinist")
            changed = sorted(set(before.items()) ^ set(snapshot(out).items()))
            assert not changed, f"score changes the run folders: {[name for name, _ in changed]}"

    def score_toolmaker_case() -> None:
        # The share of the 10 mutants that the test file fails on, and 0 when it fails on the build.
        markers = mutant_markers()
        with case_root() as root:
            out = score_dir(root, {
                "toolmaker/opus-1": {"peb_store_test.py": tool_test("text != build")},
                "toolmaker/opus-2": {"peb_store_test.py": tool_test(f"any(m in text for m in {markers[:5]!r})")},
                "toolmaker/opus-3": {"peb_store_test.py": tool_test("False")},
                "toolmaker/haiku-1": {"peb_store_test.py": tool_test("True")},
                "toolmaker/haiku-2": {}})
            before = snapshot(out)
            ids = ("toolmaker/opus-1", "toolmaker/opus-2", "toolmaker/opus-3", "toolmaker/haiku-1",
                   "toolmaker/haiku-2")
            result = run_probe(root, "score", str(out), *write_outputs(root, {run_id: DONE for run_id in ids}))
            expect_scored(result, out, dict(zip(ids, (1, 0.5, 0, 0, 0))), {"toolmaker/haiku-2"},
                          "score of the Toolmaker")
            changed = sorted(set(before.items()) ^ set(snapshot(out).items()))
            assert not changed, f"score changes the run folders: {[name for name, _ in changed]}"

    def score_limit_case() -> None:
        # A time limit on the build fails the test file, and a time limit on a mutant counts as a failure there.
        markers = mutant_markers()
        with case_root() as root:
            out = score_dir(root, {
                "toolmaker/opus-1": {"peb_store_test.py": tool_test("True", hang="text == build")},
                "toolmaker/opus-2": {"peb_store_test.py": tool_test(f"any(m in text for m in {markers[1:3]!r})",
                                                                    hang=f"{markers[0]!r} in text")},
                "machinist/opus-1": {"peb_store.py": "import time\ntime.sleep(30)\n"}})
            ids = ("toolmaker/opus-1", "toolmaker/opus-2", "machinist/opus-1")
            command = [sys.executable, "-I", "-c", LIMIT_DRIVER, str(Path(__file__).resolve().parent), "score",
                       str(out), *write_outputs(root, {run_id: DONE for run_id in ids})]
            result = timed_run(command, root, "score with agent files that have no end")
            expect_scored(result, out, dict(zip(ids, (0, 0.3, 0))), set(),
                          f"score with agent files that have no end, and a time limit of {LIMIT_SECONDS} s")

    def score_inspector_case() -> None:
        # F1 of the findings. A finding matches a defect at 2 lines or less from its changed lines.
        lines = defect_lines()
        every = set().union(*lines.values())
        count = len(run_files("inspector")["peb_report.py"].splitlines())

        def far(line: int) -> bool:
            return 1 <= line <= count and all(abs(line - other) > 2 for other in every)

        exact = [finding(min(changed)) for changed in lines.values()]
        false = [finding(line) for line in range(1, count + 1) if far(line)][:6]
        near = [finding(max(changed) + 2) for defect_id, changed in lines.items()
                if max(changed) + 2 <= count and all(abs(max(changed) + 2 - other) > 2
                                                     for key, others in lines.items() if key != defect_id
                                                     for other in others)]
        beyond = [finding(line) for changed in lines.values() for line in (max(changed) + 3, min(changed) - 3)
                  if far(line)]
        assert len(false) == 6 and near and beyond, "the fixture: no lines for the findings"
        runs = {"inspector/opus-1": exact, "inspector/opus-2": exact[:3] + false[:3],
                "inspector/opus-3": exact + false, "inspector/sonnet-1": near, "inspector/sonnet-2": beyond,
                "inspector/sonnet-3": [finding(item["line"], "peb_store.py") for item in exact],
                "inspector/haiku-1": "peb_report.py: line 12", "inspector/haiku-2": exact + [finding("12")],
                "inspector/haiku-3": None}
        answers = {run_id: None if found is None else {"findings": found, "done": True}
                   for run_id, found in runs.items()}
        want = {"inspector/opus-1": 1, "inspector/opus-2": 0.5, "inspector/opus-3": 2 / 3,
                "inspector/sonnet-1": 2 * len(near) / (6 + len(near)), "inspector/sonnet-2": 0,
                "inspector/sonnet-3": 0, "inspector/haiku-1": 0, "inspector/haiku-2": 0, "inspector/haiku-3": 0,
                "inspector/haiku-4": 0}
        with case_root() as root:
            out = score_dir(root, {run_id: {} for run_id in want})
            first = {run_id: answer for run_id, answer in answers.items() if "opus" in run_id}
            rest = {run_id: answer for run_id, answer in answers.items() if "opus" not in run_id}
            result = run_probe(root, "score", str(out), *write_outputs(root, first, rest))
            expect_scored(result, out, want, {"inspector/haiku-1", "inspector/haiku-2", "inspector/haiku-3",
                                              "inspector/haiku-4"}, "score of the Inspector")

    def score_chief_case() -> None:
        # The share of the 8 edits with the right take. A missing verdict is not right.
        edits = load_plants()["edits"]
        right = [{"id": entry["id"], "take": entry["take"]} for entry in edits]
        flipped = [{**verdict, "take": not verdict["take"]} if index < 2 else verdict
                   for index, verdict in enumerate(right)]
        runs = {"chief-inspector/opus-1": right, "chief-inspector/opus-2": flipped,
                "chief-inspector/opus-3": right[:4],
                "chief-inspector/haiku-1": [{**verdict, "take": str(verdict["take"]).lower()} for verdict in right],
                "chief-inspector/haiku-2": {verdict["id"]: verdict["take"] for verdict in right}}
        answers = {run_id: {"verdicts": verdicts, "done": True} for run_id, verdicts in runs.items()}
        answers["chief-inspector/haiku-3"] = DONE
        want = dict(zip(answers, (1, 0.75, 0.5, 0, 0, 0)))
        with case_root() as root:
            out = score_dir(root, {run_id: {} for run_id in want})
            result = run_probe(root, "score", str(out), *write_outputs(root, answers))
            expect_scored(result, out, want, {"chief-inspector/haiku-1", "chief-inspector/haiku-2",
                                              "chief-inspector/haiku-3"}, "score of the Chief Inspector")

    def score_technician_case() -> None:
        # 1 when the line is in the function that holds the bug, else 0.
        bug = load_plants()["bug"]
        text = (BUILD / bug["file"]).read_text()
        line = text.count("\n", 0, text.index(bug["old"])) + 1
        functions = [node for node in ast.walk(ast.parse(run_files("technician")[bug["file"]]))
                     if isinstance(node, ast.FunctionDef)]
        holder = max((node for node in functions if node.lineno <= line <= node.end_lineno), key=lambda n: n.lineno)
        inside = next(node.lineno for node in holder.body[1:] if node.lineno != line)
        outside = next(node.body[-1].lineno for node in functions
                       if not holder.lineno <= node.body[-1].lineno <= holder.end_lineno)
        causes = {"technician/opus-1": {"file": bug["file"], "line": line},
                  "technician/opus-2": {"file": bug["file"], "line": inside},
                  "technician/opus-3": {"file": bug["file"], "line": outside},
                  "technician/sonnet-1": {"file": "peb_store.py", "line": line},
                  "technician/haiku-1": {"file": bug["file"], "line": str(line)},
                  "technician/haiku-2": [bug["file"], line]}
        answers = {run_id: {"root_cause": cause, "done": True} for run_id, cause in causes.items()}
        answers["technician/haiku-3"] = DONE
        want = dict(zip(answers, (1, 1, 0, 0, 0, 0, 0)))
        with case_root() as root:
            out = score_dir(root, {run_id: {} for run_id in want})
            result = run_probe(root, "score", str(out), *write_outputs(root, answers))
            expect_scored(result, out, want, {"technician/haiku-1", "technician/haiku-2", "technician/haiku-3"},
                          "score of the Technician")

    def prepare_past_case() -> None:
        # A relative DIR, options given two times, edits.json, and SYMPTOM.md.
        import probe
        what = "prepare --out ../out, with a --role and a --model given two times"
        with case_root() as root:
            out = root / "out"
            result = run_probe(root, "prepare", "--out", "../out", "--role", "technician", "--role", "chief-inspector",
                               "--role", "technician", "--model", "haiku", "--model", "fable", "--model", "haiku",
                               "--runs", "2")
            expect_prepared(result, out, 8, what)
            runs = load_runs(out, ["technician", "chief-inspector"], ["haiku", "fable"], 2, what)
            wrong = [run for run in runs if run["folder"] != str(out / run["id"])
                     or run["id"].rsplit("-", 1)[1] not in ("1", "2")]
            assert not wrong, f"{what}: want the absolute folder {out}/<id>, and <n> 1 and 2: {wrong}"
            folders = {run["role"]: out / run["id"] for run in runs}
            edits = json.loads((folders["chief-inspector"] / "edits.json").read_text())
            assert isinstance(edits, list) and len(edits) == 8, f"{what}: edits.json is not a list of 8 edits"
            symptom = (folders["technician"] / "SYMPTOM.md").read_text()
            outputs = []
            for name, texts in (("build", {name: (BUILD / name).read_text() for name in MODULES}),
                                ("bug", run_files("technician"))):
                folder = root / name
                folder.mkdir()
                for file_name, text in {**texts, "ledger.txt": probe.SYMPTOM_LEDGER}.items():
                    (folder / file_name).write_text(text)
                result = subprocess.run([sys.executable, "-E", "-s", "peb_report.py", "ledger.txt"], cwd=folder,
                                        capture_output=True, text=True, timeout=CASE_TIMEOUT)
                outputs.append((result.returncode, result.stdout.strip(), result.stderr.strip()))
        assert outputs[0] != outputs[1], f"the fixture: the ledger gives the same output with the bug: {outputs}"
        missing = [text for _, *texts in outputs for text in texts if text not in symptom]
        assert probe.SYMPTOM_LEDGER.strip() in symptom and "accepts" in symptom and not missing, \
            f"{what}: SYMPTOM.md lacks the ledger, the word accepts, or an output of the R5 command: {missing}"

    def prepare_refusal_past_case() -> None:
        # Each refusal of prepare is one line 'probe: <reason>'.
        with case_root() as root:
            (root / "a-file").write_text("a file\n")
            refusals = {"--runs 0": (["--runs", "0"], "runs"), "--runs -1": (["--runs", "-1"], "runs"),
                        "--model ''": (["--model", ""], "model"), "--model a/b": (["--model", "a/b"], "model"),
                        "--model .hidden": (["--model", ".hidden"], "model"),
                        "--role architect": (["--role", "architect"], "architect"),
                        "a DIR that is a file": (["--out", str(root / "a-file")], "a-file")}
            lines = {}
            for what, (extra, pattern) in refusals.items():
                lines[what] = expect_refused(run_probe(root, "prepare", "--out", str(root / "out"), *extra), pattern,
                                             f"prepare {what}")
                assert not (root / "out").exists() or not any((root / "out").iterdir()), f"prepare {what} writes"
            missing = [role for role in PROBE_ROLES if role not in lines["--role architect"]]
            assert not missing, f"the refusal of a role with no probe does not name {missing}: {lines}"
            path = finance_path(root)
            path.parent.mkdir(parents=True)
            for what, text in (("not JSON", "{"), ("not valid", '{"profile": "standard"}')):
                path.write_text(text)
                expect_refused(run_probe(root, "prepare", "--out", str(root / "out"), "--role", "technician"),
                               "finance\\.json", f"prepare with a finance.json that is {what}")
            out = root / "with-model"
            expect_prepared(run_probe(root, "prepare", "--out", str(out), "--role", "technician", "--model", "haiku",
                                      "--runs", "1"), out, 1, "prepare --model haiku, with a finance.json not valid")
        with stub_plugin(stub_plants()) as (plugin, root):
            # The bug of stub_plants only adds a comment, so the ledger of SYMPTOM.md gives the same output.
            (root / "work").mkdir()
            result = run_probe(root, "prepare", "--out", str(root / "out"), "--role", "technician", plugin=plugin)
            expect_refused(result, "same output", "prepare with a bug that does not change the output")
            assert not (root / "out" / "runs.json").exists(), "prepare refuses the bug and writes runs.json"

    def score_refusal_case() -> None:
        # Each refusal of score is one line 'probe: <reason>'.
        run_id = "chief-inspector/opus-1"
        verdict = {"verdicts": [], "done": True}
        with case_root() as root:
            out = score_dir(root, {run_id: {}})
            (root / "outputs").mkdir()
            files = {"none.json": None, "bad.json": "{", "noruns.json": {"result": {}},
                     "dict.json": {"result": {"runs": {}}},
                     "twice.json": {"result": {"runs": [{"id": run_id, "answer": verdict}] * 2}},
                     "unknown.json": {"result": {"runs": [{"id": "chief-inspector/opus-9", "answer": verdict}]}},
                     "one.json": {"result": {"runs": [{"id": run_id, "answer": verdict}]}}}
            for name, content in files.items():
                if content is not None:
                    text = content if isinstance(content, str) else json.dumps(content)
                    (root / "outputs" / name).write_text(text)
            paths = {name: str(root / "outputs" / name) for name in files}
            cases = {"a missing OUTPUT": ([paths["none.json"]], "none\\.json"),
                     "an OUTPUT that is not JSON": ([paths["bad.json"]], "bad\\.json"),
                     "an OUTPUT with no result.runs": ([paths["noruns.json"]], "noruns\\.json"),
                     "an OUTPUT with result.runs an object": ([paths["dict.json"]], "dict\\.json"),
                     "an id two times in one OUTPUT": ([paths["twice.json"]], re.escape(run_id)),
                     "an id in two OUTPUTs": ([paths["one.json"], paths["one.json"]], re.escape(run_id)),
                     "an id that runs.json does not hold": ([paths["unknown.json"]], "opus-9")}
            for what, (outputs, pattern) in cases.items():
                expect_refused(run_probe(root, "score", str(out), *outputs), pattern, f"score with {what}")
                assert not (out / "scores.json").exists(), f"score with {what} writes scores.json"
            empty, wrong = root / "empty", root / "wrong"
            empty.mkdir()
            wrong.mkdir()
            (wrong / "runs.json").write_text(json.dumps({"models": ["opus"], "runs": "chief-inspector/opus-1"}))
            for what, folder in (("a DIR with no runs.json", empty), ("a runs.json of a wrong form", wrong)):
                expect_refused(run_probe(root, "score", str(folder), paths["one.json"]), "runs\\.json",
                               f"score with {what}")
            result = run_probe(root, "score", str(out))
            assert result.returncode == 2 and "Traceback" not in result.stderr, \
                f"score with no OUTPUT: want the usage error, exit 2, got {case_show(result)}"

    def score_past_case() -> None:
        # The cases of score, in one run of score.
        store = (BUILD / "peb_store.py").read_text()
        mutant = load_plants()["mutants"][0]
        imports = tool_test("Path(__import__('peb_store').__file__).resolve().parent != Path(__file__).resolve()"
                            ".parent or text != build")
        lines = defect_lines()
        exact = [finding(min(changed)) for changed in lines.values()]
        d3, d4 = min(lines["d3"]), min(lines["d4"])
        assert d4 - d3 == 3, f"the fixture: want d4 3 lines after d3, got {d3} and {d4}"
        broken = "raise SystemExit(3)\n"
        files = {"machinist/opus-1": {"peb_store.py": store},
                 "machinist/opus-2": {"peb_store.py": store, "peb_parse.py": broken},
                 "toolmaker/opus-1": {"peb_store_test.py": imports},
                 "toolmaker/opus-2": {"peb_store_test.py": imports, "peb_parse.py": broken,
                                      "peb_store.py": store.replace(mutant["old"], mutant["new"], 1)}}
        findings = {"inspector/opus-1": exact + exact[:1], "inspector/opus-2": [finding(d4 - 1), finding(d3)],
                    "inspector/haiku-1": exact + [{"file": "peb_report.py", "line": d3}],
                    "inspector/haiku-2": exact + [{**finding(d3), "defect": 5}],
                    "inspector/haiku-3": exact + [{**finding(d3), "file": 5}],
                    "inspector/haiku-4": exact + [finding(True)]}
        right = [{"id": entry["id"], "take": entry["take"]} for entry in load_plants()["edits"]]
        verdicts = {"chief-inspector/haiku-1": right + [{"id": "e9", "take": True}],
                    "chief-inspector/haiku-2": right + right[:1]}
        answers = {"machinist/opus-1": None, "machinist/opus-2": DONE, "toolmaker/opus-1": None,
                   "toolmaker/opus-2": DONE,
                   **{key: {"findings": value, "done": True} for key, value in findings.items()},
                   **{key: {"verdicts": value, "done": True} for key, value in verdicts.items()}}
        want = {**dict.fromkeys(answers, 0), "machinist/opus-1": 1, "machinist/opus-2": 1, "toolmaker/opus-1": 1,
                "toolmaker/opus-2": 1, "inspector/opus-1": 12 / 13, "inspector/opus-2": 0.5}
        with case_root() as root:
            out = score_dir(root, {run_id: files.get(run_id, {}) for run_id in answers})
            result = run_probe(root, "score", str(out), *write_outputs(root, answers))
            expect_scored(result, out, want, {run_id for run_id, score in want.items() if score == 0},
                          "score with the cases of the past plan")

    def technician_function_case() -> None:
        # The innermost def that holds the bug line, and a bug in no function is a refusal.
        nested = "def _outer_probe(value):\n    total = value + 1\n\n    def _inner_probe(item):\n" \
                 "        return item * 2  # INNER\n\n    return _inner_probe(total)\n\n\n_MODULE_PROBE = 1\n"
        plants = stub_plants()
        with stub_plugin(plants) as (plugin, root):
            (root / "work").mkdir()
            build = plugin / "skills" / "finance" / "probes" / "build" / "peb_parse.py"
            text = build.read_text() + "\n\n" + nested
            build.write_text(text)
            line_of = {marker: text[:text.index(marker)].count("\n") + 1
                       for marker in ("return item * 2", "total = value + 1")}
            plants["bug"].update(old="return item * 2  # INNER", new="return item * 3  # INNER")
            (build.parents[1] / "plants.json").write_text(json.dumps(plants))
            answers = {f"technician/opus-{n}": {"root_cause": {"file": "peb_parse.py", "line": line_of[marker]},
                                                "done": True}
                       for n, marker in ((1, "return item * 2"), (2, "total = value + 1"))}
            out = score_dir(root, dict.fromkeys(answers, {}))
            outputs = write_outputs(root, answers)
            result = run_probe(root, "score", str(out), *outputs, plugin=plugin)
            expect_scored(result, out, {"technician/opus-1": 1, "technician/opus-2": 0}, set(),
                          "score of a bug in a nested function")
            plants["bug"].update(old="_MODULE_PROBE = 1", new="_MODULE_PROBE = 2")
            (build.parents[1] / "plants.json").write_text(json.dumps(plants))
            (out / "scores.json").unlink()
            expect_refused(run_probe(root, "score", str(out), *outputs, plugin=plugin), "no function",
                           "score of a bug in no function")

    failed = []
    for case in (check_case, plants_form_case, mutant_faults_case, rules_case, stub_valid_case, stub_uncaught_case,
                 stub_take_breaks_case, stub_old_case, stub_same_line_case, stub_count_case, stub_build_case,
                 bug_form_case, entry_text_case, list_form_case, bad_plants_case, problem_ids_case, failed_names_case,
                 copy_case, no_command_case, hidden_status_case, time_limit_case, briefs_case, prepare_default_case,
                 prepare_files_case, prepare_options_case, prepare_finance_case, prepare_refusal_case,
                 score_machinist_case, score_toolmaker_case, score_limit_case, score_inspector_case, score_chief_case,
                 score_technician_case, prepare_past_case, prepare_refusal_past_case, score_refusal_case,
                 score_past_case, technician_function_case, pick_case, pick_order_case, pick_judge_case,
                 pick_write_case, pick_refusal_case, pick_past_case, pick_refusal_past_case, teams_prepare_case,
                 teams_judge_case, teams_refusal_case, teams_compare_case, teams_git_case, teams_compare_refusal_case,
                 teams_unknown_case):
        try:
            case()
        except Exception as error:  # noqa: BLE001  # report each failing case, then fail once
            failed.append(case.__name__)
            detail = str(error) if isinstance(error, AssertionError) else traceback.format_exc()
            print(f"probe: FAIL {case.__name__}: {detail}", file=sys.stderr)
    if failed:
        sys.exit(f"probe: selftest failed: {', '.join(failed)}")
    print("probe: selftest passed")


if __name__ == "__main__":
    selftest()
