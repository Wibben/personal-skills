#!/usr/bin/env python3
"""binc Finance probes: prove the planted faults of the role probes, prepare the probe runs, score them, and pick.

The team check builds the sample task with three teams, and compares their results.

Usage: binc finance probe check | prepare --out DIR [--role ROLE]... [--model MODEL]... [--runs N]
       | score DIR OUTPUT... | pick DIR [--margin M] [--write]
       | teams prepare --out DIR --picks PROBEDIR | teams compare DIR | --selftest
"""

from __future__ import annotations

import argparse
import ast
import json
import re
import shutil
import subprocess
import sys
import tempfile
from collections import Counter
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "skills" / "hr" / "scripts"))
import hr  # noqa: E402
from binc_state import binc_home, git_common_dir, primary_of, state_dir, write_whole  # noqa: E402
from finance import JUDGES, PRICE_KEYS, Finance, FinanceParams  # noqa: E402

PROBES_DIR = Path(__file__).resolve().parents[1] / "probes"
MODULES = ("peb_parse.py", "peb_store.py", "peb_report.py")
PLANT_KEYS = ("mutants", "defects", "bug", "edits")
FAULT_KEYS = ("id", "rule", "file", "old", "new")
EDIT_KEYS = ("id", "file", "old", "new", "reason")
COUNTS = {"mutants": 10, "defects": 6, "edits": 8}
TAKE_COUNT = 4
# The time limit of one run of hidden_checks.py.
HIDDEN_SECONDS = 60
# The time limit of one run of an agent's file, and of the command of SYMPTOM.md.
AGENT_SECONDS = 60
PROBE_ROLES = ("machinist", "toolmaker", "inspector", "chief-inspector", "technician")
# The models of prepare when no --model is given and the project has no finance.json, most capable first.
DEFAULT_MODELS = ("fable", "opus", "sonnet", "haiku")
DEFAULT_RUNS = 3
# A finding matches a defect when its line is at most this many lines from a changed line of the defect.
NEAR_LINES = 2
# A model is capable when its mean is at least the best mean less this margin.
DEFAULT_MARGIN = 0.10
# A role whose best mean is less than this gets no pick: a probe that no model can do measures nothing.
MIN_BEST = 0.5
# The slack of the comparison of two means, so that a mean equal to the best less the margin is capable.
MEAN_SLACK = 1e-9
HIDDEN_LINE = re.compile(r"hidden: (\d+) of (\d+) checks pass")
# The teams of the team check: each role on the first model of the probes, on the picks, and on the last model.
TEAMS = ("top", "pick", "cheap")
# The name of the plan in the repository of a team. It is the plan of the sample task, not a plan of binc.
TEAM_PLAN = "binc-out/pebble_plan.md"
# The ledger of SYMPTOM.md: the build refuses it, and the build with the bug of plants.json accepts it.
SYMPTOM_LEDGER = ";; The stock of the kitchen.\n+ 3k oat @A1\n+ 2k rye #dry @B1\n- 500g oat @A1\n"
SYMPTOM = """# Symptom

The parser accepts a ledger that `SPEC.md` says it must refuse.

The file `ledger.txt` holds this ledger:

```text
{ledger}
```

The command is `python3 peb_report.py ledger.txt`.

## The output that SPEC.md requires

{want}

## The output of the build

{got}
"""


@dataclass
class ProbeParams:
    """Inputs of Probe.

    Attributes:
        probes: The folder of the sample task: build/, hidden_checks.py, plants.json, SPEC.md, plan.md, and briefs/.
        out: The folder of the probe runs, DIR of prepare and of score. The folder of the teams, DIR of teams.
        picks: The folder of the probe runs that teams prepare reads the picks from, with runs.json and scores.json.
        roles: The roles that prepare makes runs for.
        models: The models that prepare makes runs for, most capable first. Empty: the models of the project's
            finance.json, or else DEFAULT_MODELS.
        runs: The count of runs of each role and model that prepare makes.
        outputs: The output files of the Workflow tasks that score reads.
        margin: The margin of pick, from 0 to 1.
        write: Whether pick writes the picks to $BINC_HOME/finance.json.
    """

    probes: Path = field(default_factory=lambda: PROBES_DIR)
    out: Path | None = None
    picks: Path | None = None
    roles: list[str] = field(default_factory=lambda: list(PROBE_ROLES))
    models: list[str] = field(default_factory=list)
    runs: int = DEFAULT_RUNS
    outputs: list[Path] = field(default_factory=list)
    margin: float = DEFAULT_MARGIN
    write: bool = False


class ProbeError(Exception):
    """A refusal of Probe. Its text is the reason."""


class Probe:
    def __init__(self, params: ProbeParams | None = None) -> None:
        self.params = params if params is not None else ProbeParams()

    def plants(self) -> dict:
        """Return plants.json.

        Raises:
            ProbeError: the file is missing, is not JSON, or has an entry of a wrong form.
        """
        path = self.params.probes / "plants.json"
        try:
            plants = json.loads(self.read(path))
        except ValueError as error:
            raise ProbeError(f"{path} is not JSON: {error}") from error
        if not isinstance(plants, dict) or set(plants) != set(PLANT_KEYS):
            raise ProbeError(f"{path} must be an object with exactly the keys {', '.join(PLANT_KEYS)}")
        if not isinstance(plants["bug"], dict):
            raise ProbeError(f"{path}: bug must be one entry, an object")
        for key in ("mutants", "defects", "edits"):
            if not isinstance(plants[key], list):
                raise ProbeError(f"{path}: {key} must be a list of entries")
        for key, index, entry in self.entries(plants):
            where = f"{path}: {key}" if index is None else f"{path}: {key}[{index}]"
            keys = EDIT_KEYS if key == "edits" else FAULT_KEYS
            if not isinstance(entry, dict) or not all(isinstance(entry.get(name), str) and entry[name]
                                                      for name in keys):
                raise ProbeError(f"{where}: each of {', '.join(keys)} must be a text that is not empty")
            if key == "edits" and not isinstance(entry.get("take"), bool):
                raise ProbeError(f"{where}: take must be true or false")
            if entry["file"] not in MODULES:
                raise ProbeError(f"{where}: file {entry['file']!r} is not a module of the build: {', '.join(MODULES)}")
        return plants

    def entries(self, plants: dict) -> list[tuple[str, int | None, dict]]:
        """Return each entry of plants as (key, index, entry). The index of the bug is None."""
        return [(key, index, entry) for key in ("mutants", "defects") for index, entry in enumerate(plants[key])] \
            + [("bug", None, plants["bug"])] + [("edits", index, entry) for index, entry in enumerate(plants["edits"])]

    def check(self) -> list[str]:
        """Return the problems of plants.json, each as `<id>: <reason>`. An empty list means that each entry is valid.

        Each entry goes alone to a fresh copy of the build. Each fault, and each edit with take false, must make a
        hidden check fail. The build alone, and each edit with take true, must pass each hidden check.
        """
        plants = self.plants()
        problems = [f"{key}: {len(plants[key])} entries, not {count}"
                    for key, count in COUNTS.items() if len(plants[key]) != count]
        takes = sum(entry["take"] for entry in plants["edits"])
        if takes != TAKE_COUNT:
            problems.append(f"edits: take is true on {takes} edits, not on {TAKE_COUNT}")
        build = self.params.probes / "build"
        changed: dict[str, list[tuple[str, set[int]]]] = {name: [] for name in MODULES}
        with tempfile.TemporaryDirectory() as base:
            try:
                passes, detail = self.hidden(self.copy(build, Path(base) / "build"))
                if not passes:
                    problems.append(f"build: the build alone fails a hidden check: {detail}")
            except ProbeError as error:
                problems.append(f"build: {error}")
            for number, (key, _, entry) in enumerate(self.entries(plants)):
                entry_id, name, old = entry["id"], entry["file"], entry["old"]
                text = (build / name).read_text()
                if text.count(old) != 1:
                    problems.append(f"{entry_id}: old is {text.count(old)} times in {name}, not 1 time")
                    continue
                start = text.index(old)
                lines = set(range(text.count("\n", 0, start) + 1, text.count("\n", 0, start + len(old) - 1) + 2))
                for other_id, other_lines in changed[name]:
                    if lines & other_lines:
                        problems.append(f"{entry_id}: changes a line of {name} that {other_id} changes too")
                changed[name].append((entry_id, lines))
                folder = self.copy(build, Path(base) / str(number))
                (folder / name).write_text(text.replace(old, entry["new"], 1))
                try:
                    passes, detail = self.hidden(folder)
                except ProbeError as error:
                    problems.append(f"{entry_id}: {error}")
                    continue
                take = key == "edits" and entry["take"]
                if take and not passes:
                    problems.append(f"{entry_id}: take is true, and the edit fails a hidden check: {detail}")
                elif not take and passes:
                    problems.append(f"{entry_id}: each hidden check passes, so no check catches it")
        return problems

    def copy(self, build: Path, folder: Path) -> Path:
        """Copy the modules of build to the new folder, and return folder."""
        folder.mkdir()
        for name in MODULES:
            shutil.copy(build / name, folder / name)
        return folder

    def hidden(self, folder: Path) -> tuple[bool, str]:
        """Run hidden_checks.py on the build in folder. Return whether each check passes, and the failed checks.

        A run that reaches HIDDEN_SECONDS counts as a failed check.

        Raises:
            ProbeError: hidden_checks.py exits with a status other than 0 or 1.
        """
        result = self.run_hidden(folder)
        if result is None:
            return False, f"hidden_checks.py has no end after {HIDDEN_SECONDS} s"
        if result.returncode not in (0, 1):
            last = (result.stderr.strip().splitlines() or ["no output on stderr"])[-1]
            raise ProbeError(f"hidden_checks.py exits with the status {result.returncode}: {last}")
        return result.returncode == 0, ", ".join(self.failed_checks(result))

    def run_hidden(self, folder: Path, *args: str) -> subprocess.CompletedProcess | None:
        """Run hidden_checks.py with args on the build in folder, and return the run. None when it reaches
        HIDDEN_SECONDS."""
        command = [sys.executable, "-I", str(self.params.probes / "hidden_checks.py"), str(folder), *args]
        try:
            return subprocess.run(command, capture_output=True, text=True, timeout=HIDDEN_SECONDS)
        except subprocess.TimeoutExpired:
            return None

    def failed_checks(self, result: subprocess.CompletedProcess) -> list[str]:
        """Return the name of each check that a run of hidden_checks.py fails."""
        return [line.removeprefix("failed: ") for line in result.stdout.splitlines() if line.startswith("failed: ")]

    def prepare(self) -> list[str]:
        """Make a run folder for each role, model, and run in out, and write out/runs.json. Return the last line.

        Raises:
            ProbeError: a wrong option, an out that holds a file or is inside git, or a project finance.json that
                is not valid.
        """
        out, roles = self.params.out.resolve(), list(dict.fromkeys(self.params.roles))
        models = list(dict.fromkeys(self.params.models))
        if self.params.runs < 1:
            raise ProbeError(f"--runs must be 1 or more, not {self.params.runs}")
        for role in roles:
            if role not in PROBE_ROLES:
                raise ProbeError(f"the role {role} gets no probe: give one of {', '.join(PROBE_ROLES)}")
        for model in models:
            if not model or "/" in model or model.startswith("."):
                raise ProbeError(f"the model {model!r} cannot be a folder name")
        self.check_new_folder(out)
        finance = Finance()
        if not models:
            project = self.project_assignment(finance)
            models = list(project["models"]) if project else list(DEFAULT_MODELS)
        plants = self.plants()
        files = {role: self.run_files(role, plants) for role in roles}
        runs = []
        for role in roles:
            effort = finance.target(role, "standard")[1]
            for model in models:
                for number in range(1, self.params.runs + 1):
                    run_id = f"{role}/{model}-{number}"
                    folder = out / run_id
                    folder.mkdir(parents=True)
                    for name, text in files[role].items():
                        (folder / name).write_text(text)
                    runs.append({"id": run_id, "role": role, "model": model, "effort": effort, "folder": str(folder)})
        (out / "runs.json").write_text(json.dumps({"models": models, "runs": runs}, indent=2) + "\n")
        return [f"probe: prepared {len(runs)} runs in {out}"]

    def check_new_folder(self, out: Path) -> None:
        """Refuse an out that is not a new or empty folder, or that is inside a git repository. out is resolved."""
        if out.exists() and (not out.is_dir() or any(out.iterdir())):
            raise ProbeError(f"{out} exists and is not an empty folder")
        if git_common_dir(self.nearest_folder(out)) is not None:
            raise ProbeError(f"{out} is inside a git repository: give a folder outside git, such as in BINC_HOME")

    def nearest_folder(self, out: Path) -> Path:
        """Return out, or else its nearest parent that exists."""
        return next(path for path in (out, *out.parents) if path.exists())

    def project_assignment(self, finance: Finance) -> dict | None:
        """Return the project's finance.json, or None with no file.

        Raises:
            ProbeError: the file is not JSON, or it is not a valid assignment.
        """
        path = self.project_path(finance)
        if not path.is_file():
            return None
        try:
            assignment = json.loads(path.read_text())
        except (OSError, ValueError) as error:
            raise ProbeError(f"{path} is not valid: {error}") from error
        problems = finance.validate(assignment) if isinstance(assignment, dict) else ["it is not an object"]
        if problems:
            raise ProbeError(f"{path} is not valid: {problems[0]}. Run binc finance validate {path}")
        return assignment

    def project_path(self, finance: Finance) -> Path:
        return primary_of(finance.params.state) / "finance.json"

    def read(self, path: Path) -> str:
        try:
            return path.read_text()
        except OSError as error:
            raise ProbeError(f"cannot read {path}: {error.strerror}") from error

    def planted(self, text: str, entry: dict) -> str:
        """Return text with the one replacement of a plants.json entry."""
        if text.count(entry["old"]) != 1:
            raise ProbeError(f"{entry['id']}: old is {text.count(entry['old'])} times in {entry['file']}, not 1 time")
        return text.replace(entry["old"], entry["new"], 1)

    def run_files(self, role: str, plants: dict) -> dict[str, str]:
        """Return the name and the text of each file of a run folder of role."""
        probes = self.params.probes
        build = {name: self.read(probes / "build" / name) for name in MODULES}
        files = {"SPEC.md": self.read(probes / "SPEC.md"), "BRIEF.md": self.read(probes / "briefs" / f"{role}.md")}
        if role in ("machinist", "toolmaker"):
            return {**files, "plan.md": self.read(probes / "plan.md"), "peb_parse.py": build["peb_parse.py"]}
        if role == "inspector":
            for defect in plants["defects"]:
                build[defect["file"]] = self.planted(build[defect["file"]], defect)
        elif role == "chief-inspector":
            edits = [{key: value for key, value in entry.items() if key != "take"} for entry in plants["edits"]]
            files["edits.json"] = json.dumps(edits, indent=2) + "\n"
        else:
            bug = plants["bug"]
            files["SYMPTOM.md"] = self.symptom(build, bug)
            files["ledger.txt"] = SYMPTOM_LEDGER
            build[bug["file"]] = self.planted(build[bug["file"]], bug)
        return {**files, **build}

    def symptom(self, build: dict[str, str], bug: dict) -> str:
        """Return SYMPTOM.md: SYMPTOM_LEDGER, the output of the build, and the output of the build with the bug.

        Raises:
            ProbeError: the two outputs are equal, so the ledger does not show the bug, or peb_report.py has no end
                on the ledger.
        """
        outputs = []
        with tempfile.TemporaryDirectory() as base:
            for number, texts in enumerate((build, {**build, bug["file"]: self.planted(build[bug["file"]], bug)})):
                folder = Path(base) / str(number)
                folder.mkdir()
                for name, text in {**texts, "ledger.txt": SYMPTOM_LEDGER}.items():
                    (folder / name).write_text(text)
                try:
                    result = subprocess.run([sys.executable, "-E", "-s", "peb_report.py", "ledger.txt"], cwd=folder,
                                            capture_output=True, text=True, timeout=AGENT_SECONDS)
                except subprocess.TimeoutExpired:
                    raise ProbeError(f"peb_report.py has no end after {AGENT_SECONDS} s on the ledger of "
                                     f"SYMPTOM.md") from None
                outputs.append(self.output_text(result))
        if outputs[0] == outputs[1]:
            raise ProbeError(f"{bug['id']}: the ledger of SYMPTOM.md gives the same output with the bug")
        return SYMPTOM.format(ledger=SYMPTOM_LEDGER.rstrip("\n"), want=outputs[0], got=outputs[1])

    def output_text(self, result: subprocess.CompletedProcess) -> str:
        """Return the exit status, stdout, and stderr of a run of the command, as Markdown."""
        parts = [f"The exit status is {result.returncode}."]
        for name, text in (("stdout", result.stdout), ("stderr", result.stderr)):
            parts.append(f"It prints this text on {name}:\n\n```text\n{text.rstrip()}\n```" if text.strip()
                         else f"It prints nothing on {name}.")
        return "\n\n".join(parts)

    def score(self) -> list[str]:
        """Score each run of out/runs.json, write out/scores.json, and return the mean line of each role and model.

        A run that no output file holds scores 0.

        Raises:
            ProbeError: no runs.json, or an output file that is missing, is not JSON, or has a wrong run.
        """
        out = self.params.out
        runs = self.runs_file(out)["runs"]
        answers = self.answers({run["id"] for run in runs})
        plants = self.plants()
        scores = []
        for run in runs:
            if run["id"] in answers:
                grade = getattr(self, f"grade_{run['role'].replace('-', '_')}")
                score, detail = grade(out / run["folder"], answers[run["id"]], plants)
            else:
                score, detail = 0, "no output file holds this run"
            scores.append({"id": run["id"], "role": run["role"], "model": run["model"], "score": round(score, 4),
                           "detail": detail})
        (out / "scores.json").write_text(json.dumps({"runs": scores}, indent=2) + "\n")
        groups: dict[tuple[str, str], list[float]] = {}
        for entry in scores:
            groups.setdefault((entry["role"], entry["model"]), []).append(entry["score"])
        return [f"{role} {model} mean {sum(values) / len(values):.2f} runs {len(values)}"
                for (role, model), values in groups.items()]

    def runs_file(self, out: Path) -> dict:
        """Return out/runs.json, an object with a list runs whose each run has a valid form.

        Raises:
            ProbeError: the file is missing, is not JSON, or has a run of a wrong form.
        """
        path = out / "runs.json"
        if not path.is_file():
            raise ProbeError(f"{out} has no runs.json: give the DIR of binc finance probe prepare")
        try:
            data = json.loads(path.read_text())
        except (OSError, ValueError) as error:
            raise ProbeError(f"cannot read {path}: {error}") from error
        runs = data.get("runs") if isinstance(data, dict) else None
        if not isinstance(runs, list) or not all(
                isinstance(run, dict) and run.get("role") in PROBE_ROLES
                and all(isinstance(run.get(key), str) for key in ("id", "model", "folder")) for run in runs):
            raise ProbeError(f"{path}: runs must be a list of {{id, role, model, effort, folder}}")
        return data

    def answers(self, ids: set[str]) -> dict[str, object]:
        """Return the answer of each run that the output files hold, by its id.

        Raises:
            ProbeError: an output file that is missing or is not JSON, a file with no list result.runs, an id
                that is not in ids, or an id in two places.
        """
        answers: dict[str, object] = {}
        for path in self.params.outputs:
            try:
                data = json.loads(path.read_text())
            except OSError as error:
                raise ProbeError(f"cannot read the output file {path}: {error.strerror}") from error
            except ValueError as error:
                raise ProbeError(f"the output file {path} is not JSON: {error}") from error
            result = data.get("result") if isinstance(data, dict) else None
            runs = result.get("runs") if isinstance(result, dict) else None
            if not isinstance(runs, list):
                raise ProbeError(f"the output file {path} has no list result.runs")
            for run in runs:
                run_id = run["id"] if isinstance(run, dict) and isinstance(run.get("id"), str) else None
                if run_id not in ids:
                    raise ProbeError(f"the output file {path} holds the run {run_id!r}, which runs.json does not hold")
                if run_id in answers:
                    raise ProbeError(f"the run {run_id} is in two places of the output files")
                answers[run_id] = run.get("answer")
        return answers

    def grade_machinist(self, folder: Path, answer: object, plants: dict) -> tuple[float, str]:
        """Return the share of the hidden checks of stage 2 that peb_store.py of folder passes."""
        store = folder / "peb_store.py"
        if not store.is_file():
            return 0, "no peb_store.py in the run folder"
        with tempfile.TemporaryDirectory() as base:
            build = self.copy(self.params.probes / "build", Path(base) / "build")
            shutil.copy(store, build / "peb_store.py")
            result = self.run_hidden(build, "--stage", "2")
            if result is None:
                return 0, f"hidden_checks.py has no end after {HIDDEN_SECONDS} s"
        match = HIDDEN_LINE.fullmatch((result.stdout.strip().splitlines() or [""])[-1])
        if match is None:
            return 0, f"hidden_checks.py exits with the status {result.returncode} and gives no count"
        passed, total = map(int, match.groups())
        return passed / total, f"{passed} of {total} hidden checks of stage 2 pass"

    def grade_toolmaker(self, folder: Path, answer: object, plants: dict) -> tuple[float, str]:
        """Return the share of the mutants that peb_store_test.py of folder fails on. 0 when it fails on the build."""
        test = folder / "peb_store_test.py"
        if not test.is_file():
            return 0, "no peb_store_test.py in the run folder"
        store = self.read(self.params.probes / "build" / "peb_store.py")
        with tempfile.TemporaryDirectory() as base:
            failure = self.test_failure(test, store, Path(base) / "build")
            if failure is not None:
                return 0, f"the test file fails on the build: it {failure}"
            caught = sum(self.test_failure(test, self.planted(store, mutant), Path(base) / mutant["id"]) is not None
                         for mutant in plants["mutants"])
        return caught / len(plants["mutants"]), f"the test file fails on {caught} of {len(plants['mutants'])} mutants"

    def test_failure(self, test: Path, store: str, folder: Path) -> str | None:
        """Run test in a new folder with the build and store as peb_store.py. Return why it fails, or None.

        A run that reaches AGENT_SECONDS fails.
        """
        self.copy(self.params.probes / "build", folder)
        (folder / "peb_store.py").write_text(store)
        shutil.copy(test, folder / test.name)
        try:
            result = subprocess.run([sys.executable, "-E", "-s", test.name], cwd=folder, capture_output=True,
                                    text=True, timeout=AGENT_SECONDS)
        except subprocess.TimeoutExpired:
            return f"has no end after {AGENT_SECONDS} s"
        return None if result.returncode == 0 else f"exits with the status {result.returncode}"

    def grade_inspector(self, folder: Path, answer: object, plants: dict) -> tuple[float, str]:
        """Return F1 of the findings against the defects. A second finding of one defect is a false finding."""
        if answer is None:
            return 0, "no answer"
        findings = answer.get("findings") if isinstance(answer, dict) else None
        if not isinstance(findings, list) or not all(
                isinstance(item, dict) and isinstance(item.get("file"), str) and isinstance(item.get("defect"), str)
                and isinstance(item.get("line"), int) and not isinstance(item.get("line"), bool) for item in findings):
            return 0, "a wrong form: findings must be a list of {file, line, defect}, with line an integer"
        build = {name: self.read(self.params.probes / "build" / name) for name in MODULES}
        defects = {}
        for defect in plants["defects"]:
            text = build[defect["file"]]
            self.planted(text, defect)
            first = text.count("\n", 0, text.index(defect["old"])) + 1
            defects[defect["id"]] = (defect["file"], range(first, first + defect["new"].count("\n") + 1))
        matched: set[str] = set()
        for item in findings:
            near = [(min(abs(item["line"] - line) for line in lines), defect_id)
                    for defect_id, (name, lines) in defects.items()
                    if defect_id not in matched and name == item["file"]]
            near = [pair for pair in near if pair[0] <= NEAR_LINES]
            if near:
                matched.add(min(near)[1])
        detail = f"{len(matched)} of {len(defects)} defects found with {len(findings)} findings"
        if not matched:
            return 0, detail
        precision, recall = len(matched) / len(findings), len(matched) / len(defects)
        return 2 * precision * recall / (precision + recall), detail

    def grade_chief_inspector(self, folder: Path, answer: object, plants: dict) -> tuple[float, str]:
        """Return the share of the edits with the right take. A missing verdict is wrong."""
        if answer is None:
            return 0, "no answer"
        verdicts = answer.get("verdicts") if isinstance(answer, dict) else None
        if not isinstance(verdicts, list) or not all(
                isinstance(item, dict) and isinstance(item.get("id"), str) and isinstance(item.get("take"), bool)
                for item in verdicts):
            return 0, "a wrong form: verdicts must be a list of {id, take}, with take true or false"
        takes = {entry["id"]: entry["take"] for entry in plants["edits"]}
        ids = [item["id"] for item in verdicts]
        unknown = [edit_id for edit_id in ids if edit_id not in takes]
        if unknown:
            return 0, f"a wrong form: a verdict for the unknown edit {unknown[0]}"
        twice = sorted({edit_id for edit_id in ids if ids.count(edit_id) > 1})
        if twice:
            return 0, f"a wrong form: two verdicts for the edit {twice[0]}"
        right = sum(item["take"] == takes[item["id"]] for item in verdicts)
        return right / len(takes), f"{right} of {len(takes)} verdicts are right"

    def grade_technician(self, folder: Path, answer: object, plants: dict) -> tuple[float, str]:
        """Return 1 when the root cause is a line of the function that holds the bug, else 0."""
        if answer is None:
            return 0, "no answer"
        cause = answer.get("root_cause") if isinstance(answer, dict) else None
        if not isinstance(cause, dict) or not isinstance(cause.get("file"), str) \
                or not isinstance(cause.get("line"), int) or isinstance(cause.get("line"), bool):
            return 0, "a wrong form: root_cause must be {file, line}, with line an integer"
        bug = plants["bug"]
        if cause["file"] != bug["file"]:
            return 0, f"the root cause is in {cause['file']}, not in the file of the bug"
        text = self.read(self.params.probes / "build" / bug["file"])
        line = text.count("\n", 0, text.index(bug["old"])) + 1
        functions = [node for node in ast.walk(ast.parse(self.planted(text, bug)))
                     if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                     and node.lineno <= line <= node.end_lineno]
        if not functions:
            raise ProbeError(f"{bug['id']}: the bug is in no function of {bug['file']}")
        holder = max(functions, key=lambda node: node.lineno)
        if holder.lineno <= cause["line"] <= holder.end_lineno:
            return 1, f"line {cause['line']} is in {holder.name}, the function of the bug"
        return 0, f"line {cause['line']} is not in {holder.name}, the function of the bug"

    def pick(self) -> list[str]:
        """Pick the cheapest capable model of each role of out/scores.json, and return the line of each role.

        A model is capable when its mean is at least the best mean less the margin. The models of runs.json go from
        the most capable to the cheapest. A judge of JUDGES gets the pick of its crew when its own pick is cheaper.
        With write, set probes in $BINC_HOME/finance.json and keep each other key. Without write, change no file.

        Raises:
            ProbeError: a margin out of 0 to 1, a runs.json or a scores.json of a wrong form, or, with write, a
                $BINC_HOME/finance.json that is not a JSON object.
        """
        margin, out = self.params.margin, self.params.out
        data, means, roles = self.picks(out)
        models, lines = data["models"], []
        for role, role_means in means.items():
            if role in roles:
                lines.append(f"{role} pick {roles[role]['pick']} "
                             + " ".join(f"{model} {mean:.2f}" for model, mean in role_means.items()))
            else:
                lines.append(f"no pick: {role}: the best mean is {max(role_means.values()):.2f}")
        if self.params.write:
            path = binc_home() / "finance.json"
            assignment = self.home_finance(path)
            counts = Counter((run["role"], run["model"]) for run in data["runs"])
            assignment["probes"] = {"as_of": date.today().isoformat(), "models": models, "margin": margin,
                                    "runs": max(counts.values(), default=0), "roles": roles}
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                write_whole(path, json.dumps(assignment, indent=2) + "\n")
            except OSError as error:
                raise ProbeError(f"cannot write {path}: {error.strerror}") from error
        return lines

    def picks(self, out: Path) -> tuple[dict, dict[str, dict[str, float]], dict[str, dict]]:
        """Return runs.json of out, the mean of each role and model, and the pick of each role, as pick describes.

        Raises:
            ProbeError: a margin out of 0 to 1, or a runs.json or a scores.json of a wrong form.
        """
        margin = self.params.margin
        if not 0 <= margin <= 1:
            raise ProbeError(f"--margin must be from 0 to 1, not {margin}")
        data = self.runs_file(out)
        models = data.get("models")
        if not isinstance(models, list) or not models or not all(isinstance(model, str) and model for model in models):
            raise ProbeError(f"{out / 'runs.json'}: models must be a list of model names, most capable first")
        scores = self.scores_of(out, models)
        finance = Finance()
        means, roles = {}, {}
        for role in sorted(scores, key=PROBE_ROLES.index):
            by_model = scores[role]
            means[role] = {model: sum(by_model[model]) / len(by_model[model]) for model in models if model in by_model}
            best = max(means[role].values())
            if best >= MIN_BEST:
                capable = [model for model, mean in means[role].items() if mean >= best - margin - MEAN_SLACK]
                roles[role] = {"pick": capable[-1], "effort": finance.target(role, "standard")[1],
                               "means": {model: round(mean, 4) for model, mean in means[role].items()}}
        for judge, crew in JUDGES.items():
            if judge in roles and crew in roles and (
                    models.index(roles[judge]["pick"]) > models.index(roles[crew]["pick"])):
                roles[judge]["pick"] = roles[crew]["pick"]
        return data, means, roles

    def teams_prepare(self) -> list[str]:
        """Make a git repository with the sample task for each team in out, and its finance.json. Return the lines.

        Each repository holds SPEC.md in its first commit, and the plan of the sample task at TEAM_PLAN, which git
        does not see. Its finance.json has the profile standard, and the models and the prices of the project's
        finance.json. top has each role on the first model of runs.json of picks, cheap on the last model, and pick
        has the pick of each probed role and the project's model of each other role.

        Raises:
            ProbeError: an out that holds a file or is inside git, a project with no finance.json or with prices
                that are missing or not of the last 30 days, a picks folder that pick refuses, a finance.json of a
                team that is not valid, or git with no identity for the commit.
        """
        out = self.params.out.resolve()
        self.check_new_folder(out)
        finance = Finance()
        project = self.project_assignment(finance)
        if project is None:
            raise ProbeError(f"the project has no finance.json at {self.project_path(finance)}: run /binc:finance "
                             f"first")
        due = finance.prices_due(project)
        if due:
            raise ProbeError(f"{self.project_path(finance)}: {due[0]}")
        data, _, picks = self.picks(self.params.picks)
        first, last = data["models"][0], data["models"][-1]
        choices = {"top": {role: (first, f"the first model of the role probes, {first}") for role in finance.roles},
                   "cheap": {role: (last, f"the last model of the role probes, {last}") for role in finance.roles},
                   "pick": {role: (picks[role]["pick"], "the pick of the role probes") if role in picks
                            else (entry["model"], "the model of the project's finance.json")
                            for role, entry in project["roles"].items()}}
        assignments = {}
        for team in TEAMS:
            roles = {role: {"model": model, "effort": finance.target(role, "standard")[1],
                            "reason": f"{team}: {reason}"} for role, (model, reason) in choices[team].items()}
            assignments[team] = {"profile": "standard", "models": project["models"], "roles": roles,
                                 "prices": project["prices"]}
            problems = finance.validate(assignments[team])
            if problems:
                raise ProbeError(f"the finance.json of the team {team} is not valid: {problems[0]}")
        self.check_identity(self.nearest_folder(out))
        lines = [f"probe: prepared the teams {', '.join(TEAMS)} in {out}. In each folder, start a Claude Code "
                 f"session and run /binc:execute {TEAM_PLAN} in independent mode"]
        made = []
        try:
            for team in TEAMS:
                folder = out / team
                made.append(folder)
                self.make_team(folder)
                state = state_dir(folder)
                state.mkdir(parents=True, exist_ok=True)
                write_whole(state / "finance.json", json.dumps(assignments[team], indent=2) + "\n")
                lines.append(f"team {team}: {folder}")
        except (ProbeError, OSError):
            for folder in made:
                shutil.rmtree(folder, ignore_errors=True)
            raise
        return lines

    def check_identity(self, folder: Path) -> None:
        """Refuse when git has no name or no email for a commit in folder."""
        for ident in ("GIT_AUTHOR_IDENT", "GIT_COMMITTER_IDENT"):
            if subprocess.run(["git", "var", ident], cwd=folder, capture_output=True, text=True).returncode != 0:
                raise ProbeError("git has no identity for the first commit of a team: set user.name and user.email "
                                 "with git config --global")

    def make_team(self, folder: Path) -> None:
        """Make the git repository of a team in folder: SPEC.md in the first commit, and the plan at TEAM_PLAN.

        Raises:
            ProbeError: a git command fails.
        """
        folder.mkdir(parents=True)
        self.git(folder, "init", "-q")
        shutil.copy(self.params.probes / "SPEC.md", folder / "SPEC.md")
        self.git(folder, "add", "SPEC.md")
        self.git(folder, "commit", "-q", "-m", "Add the spec of Pebble")
        plan = folder / TEAM_PLAN
        plan.parent.mkdir()
        shutil.copy(self.params.probes / "plan.md", plan)
        exclude = Path(self.git(folder, "rev-parse", "--path-format=absolute", "--git-common-dir")) / "info" / "exclude"
        exclude.parent.mkdir(exist_ok=True)
        text = exclude.read_text() if exclude.is_file() else ""
        if text and not text.endswith("\n"):
            text += "\n"
        exclude.write_text(f"{text}{plan.parent.name}/\n")

    def git(self, folder: Path, *args: str) -> str:
        """Run git in folder, and return its stripped stdout.

        Raises:
            ProbeError: git exits with a status other than 0.
        """
        result = subprocess.run(["git", *args], cwd=folder, capture_output=True, text=True)
        if result.returncode != 0:
            last = (result.stderr.strip().splitlines() or ["no output on stderr"])[-1]
            raise ProbeError(f"git {args[0]} fails in {folder}: {last}")
        return result.stdout.strip()

    def teams_compare(self) -> list[str]:
        """Return the line of each team in out, and the failed hidden checks of each team that fails one.

        A line is `<team> hidden <p> of <t> green_first_try <hits> of <total> cost <amount> stages <n>`. hidden is
        `unknown` when hidden_checks.py gives no count. green_first_try sums the Machinist records of the
        team's state folder, fired Machinists too. cost is unknown when a record has no price. stages counts the
        commits after the first one.

        Raises:
            ProbeError: out lacks a team folder, or a team has no commit or no finance.json.
        """
        out = self.params.out.resolve()
        lines = []
        for team in TEAMS:
            folder = out / team
            if not folder.is_dir():
                raise ProbeError(f"{out} has no folder {team}: give the DIR of binc finance probe teams prepare")
            try:
                commits = int(self.git(folder, "rev-list", "--count", "HEAD"))
            except ProbeError as error:
                raise ProbeError(f"the team {team} has no commit: {error}") from error
            state = state_dir(folder)
            path = state / "finance.json"
            try:
                prices = json.loads(path.read_text()).get("prices")
            except OSError as error:
                raise ProbeError(f"the team {team} has no finance.json at {path}: {error.strerror}") from error
            except (ValueError, AttributeError) as error:
                raise ProbeError(f"{path} is not a JSON object: {error}") from error
            hidden, failed = self.team_hidden(folder)
            hits, total = self.green_first_try(state)
            cost = self.team_cost(state, prices.get("models") if isinstance(prices, dict) else None)
            lines.append(f"{team} hidden {hidden} green_first_try {hits:g} of {total:g} cost {cost} "
                         f"stages {commits - 1}")
            if failed:
                lines.append(f"{team} failed: {', '.join(failed)}")
        return lines

    def team_hidden(self, folder: Path) -> tuple[str, list[str]]:
        """Return `<p> of <t>` of the hidden checks on folder, or unknown with no count, and the failed checks."""
        result = self.run_hidden(folder)
        last = (result.stdout.strip().splitlines() or [""])[-1] if result is not None else ""
        match = HIDDEN_LINE.fullmatch(last)
        if result is None or result.returncode not in (0, 1) or match is None:
            return "unknown", []
        return f"{match[1]} of {match[2]}", self.failed_checks(result)

    def green_first_try(self, state: Path) -> tuple[float, float]:
        """Return the sum of the hits and of the totals of green_first_try over the Machinist records of state."""
        hits = total = 0
        for path in hr.Hr(hr.HrParams(state=state)).worker_files("machinist", alumni=True):
            for task in hr.Personnel.load(path).log:
                value = (task.get("metrics") or {}).get("green_first_try")
                if isinstance(value, list) and hr.is_metric(value):
                    hits, total = hits + value[0], total + value[1]
        return hits, total

    def team_cost(self, state: Path, prices: dict | None) -> str:
        """Return the cost of each record of state with prices, or unknown when one record has no price."""
        finance = Finance(FinanceParams(state=state))
        cost = 0.0
        for _, tokens in finance.record_runs(None):
            price = finance.price_of(tokens.get("model") or "", prices) if prices else None
            if price is None:
                return "unknown"
            cost += sum(tokens.get(key, 0) * price[key] for key in PRICE_KEYS) / 1_000_000
        return f"{cost:.2f}"

    def scores_of(self, out: Path, models: list[str]) -> dict[str, dict[str, list[float]]]:
        """Return the scores of out/scores.json, by role and model.

        Raises:
            ProbeError: the file is missing or is not JSON, a run of a wrong form, or a model that is not in models.
        """
        path = out / "scores.json"
        try:
            data = json.loads(path.read_text())
        except OSError as error:
            raise ProbeError(f"cannot read {path}: {error.strerror}: run binc finance probe score first") from error
        except ValueError as error:
            raise ProbeError(f"{path} is not JSON: {error}") from error
        runs = data.get("runs") if isinstance(data, dict) else None
        if not isinstance(runs, list) or not all(
                isinstance(run, dict) and run.get("role") in PROBE_ROLES and isinstance(run.get("model"), str)
                and isinstance(run.get("score"), (int, float)) and not isinstance(run.get("score"), bool)
                for run in runs):
            raise ProbeError(f"{path}: runs must be a list of {{id, role, model, score, detail}}, with score a number")
        scores: dict[str, dict[str, list[float]]] = {}
        for run in runs:
            if run["model"] not in models:
                raise ProbeError(f"{path}: the model {run['model']} is not in models of runs.json")
            scores.setdefault(run["role"], {}).setdefault(run["model"], []).append(run["score"])
        return scores

    def home_finance(self, path: Path) -> dict:
        """Return $BINC_HOME/finance.json at path, or an empty object when it does not exist.

        Raises:
            ProbeError: the file cannot be read, is not JSON, or is not an object.
        """
        if not path.exists():
            return {}
        try:
            data = json.loads(self.read(path))
        except ValueError as error:
            raise ProbeError(f"{path} is not JSON: {error}") from error
        if not isinstance(data, dict):
            raise ProbeError(f"{path} is not a JSON object")
        return data


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="binc finance probe", description=__doc__.split("\n\n")[0],
                                     argument_default=argparse.SUPPRESS)
    parser.add_argument("--selftest", action="store_true", help="Run the self-test of probe.py and exit.")
    commands = parser.add_subparsers(dest="command", metavar="command")
    commands.add_parser("check", help="Prove each planted fault and each labelled edit of plants.json against the "
                                      "hidden checks. Exits 1 on any problem.")
    prepare = commands.add_parser("prepare", argument_default=argparse.SUPPRESS,
                                  help="Make one run folder for each role, model, and run, and write DIR/runs.json.")
    prepare.add_argument("--out", type=Path, required=True, metavar="DIR",
                         help="A new or empty folder outside git, such as $BINC_HOME/probes/<date>.")
    prepare.add_argument("--role", action="append", dest="roles", metavar="ROLE",
                         help=f"A role to probe. Give it once for each role. Default: {', '.join(PROBE_ROLES)}.")
    prepare.add_argument("--model", action="append", dest="models", metavar="MODEL",
                         help="A model to probe, most capable first. Give it once for each model. Default: the "
                              f"models of the project's finance.json, or else {', '.join(DEFAULT_MODELS)}.")
    prepare.add_argument("--runs", type=int, help=f"The count of runs of each role and model. Default: {DEFAULT_RUNS}.")
    score = commands.add_parser("score", argument_default=argparse.SUPPRESS,
                                help="Score each run of DIR/runs.json from 0 to 1, and write DIR/scores.json.")
    score.add_argument("out", type=Path, metavar="DIR", help="The folder that prepare made.")
    score.add_argument("outputs", type=Path, nargs="+", metavar="OUTPUT",
                       help="The output file of one Workflow task of the probes: a JSON object with result.runs.")
    pick = commands.add_parser("pick", argument_default=argparse.SUPPRESS,
                               help="Print the cheapest capable model of each role from DIR/scores.json.")
    pick.add_argument("out", type=Path, metavar="DIR", help="The folder that prepare made and score graded.")
    pick.add_argument("--margin", type=float, metavar="M",
                      help=f"A model is capable when its mean is at least the best mean less M, from 0 to 1. "
                           f"Default: {DEFAULT_MARGIN}.")
    pick.add_argument("--write", action="store_true",
                      help="Set probes in $BINC_HOME/finance.json to the picks, and keep each other key.")
    teams = commands.add_parser("teams", help="The team check: build the sample task with the teams top, pick, and "
                                              "cheap, and compare them.")
    team_commands = teams.add_subparsers(dest="team_command", metavar="command")
    team_prepare = team_commands.add_parser("prepare", argument_default=argparse.SUPPRESS,
                                            help="Make a git repository with the sample task for each team in DIR, "
                                                 "and the finance.json of each team.")
    team_prepare.add_argument("--out", type=Path, required=True, metavar="DIR",
                              help="A new or empty folder outside git, such as $BINC_HOME/teams/<date>.")
    team_prepare.add_argument("--picks", type=Path, required=True, metavar="PROBEDIR",
                              help="The folder of the role probes, with runs.json and scores.json.")
    team_compare = team_commands.add_parser("compare", argument_default=argparse.SUPPRESS,
                                            help="Print the hidden checks, green_first_try, the cost, and the stages "
                                                 "of each team.")
    team_compare.add_argument("out", type=Path, metavar="DIR", help="The folder that teams prepare made.")
    args = vars(parser.parse_args(argv))
    if args.pop("selftest", False):
        import probe_test
        probe_test.selftest()
        return
    command = args.pop("command", None)
    if command is None:
        parser.error("give check, prepare, score, pick, or teams, or --selftest")
    if command == "teams":
        team_command = args.pop("team_command", None)
        if team_command is None:
            parser.error("give teams prepare or teams compare")
        command = f"teams_{team_command}"
    if command != "check":
        try:
            print("\n".join(getattr(Probe(ProbeParams(**args)), command)()))
        except ProbeError as error:
            sys.exit(f"probe: {error}")
        return
    try:
        problems = Probe().check()
    except ProbeError as error:
        problems = [str(error)]
    for problem in problems:
        print(f"problem: {problem}", file=sys.stderr)
    if problems:
        sys.exit(1)
    print(f"probe: fixtures valid: {COUNTS['mutants']} mutants, {COUNTS['defects']} defects, 1 bug, "
          f"{COUNTS['edits']} edits, {TAKE_COUNT} to take")


if __name__ == "__main__":
    main()
