#!/usr/bin/env python3
"""Self-test of pm.py, which `binc pm --selftest` runs."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

sys.path.insert(0, str(Path(__file__).resolve().parent))
from pm import PLUGIN_DIR, Vet, CommentStoreParams  # noqa: E402
from binc_state import state_dir  # noqa: E402


HEADLINE = "Stage 2 is done and its Green check passes."
SUMMARY = ["The share endpoint test covers viewer links.",
           "The commit is 2f09e5a.",
           "The ticket moves to In Review.",
           "Next: Stage 3 adds the calendar feed."]
STAGE_LIST = ["- Stage 1 is done. The commit is 0a1b2c3. The Green check passes.",
              "- Stage 2 is done. The commit is 2f09e5a. The Green check passes.",
              "- Stage 3 adds the calendar feed. It has not started.",
              "- Stage 4 adds the share links. It has not started.",
              "- Stage 5 adds the export. It has not started.",
              "- Stage 6 adds the import. It has not started.",
              "- Stage 7 adds the audit log. It has not started.",
              "- Stage 8 adds the docs. It has not started."]
NO_RECORD = '{"comment_id": null, "body": null}'


def vet_lines(lines: list[str]) -> list[str]:
    """Write lines to a draft file in a temporary folder, and return the problems that Vet finds."""
    with tempfile.TemporaryDirectory() as temp:
        draft = Path(temp) / "comment.md"
        draft.write_text("\n".join(lines) + "\n")
        return Vet().run(draft)


def first_lines(problems: list[str]) -> list[str]:
    """Return the first line of each problem, for a short failure message."""
    return [problem.splitlines()[0] for problem in problems]


def vet_limit_test() -> None:
    five = [HEADLINE, *SUMMARY]
    assert vet_lines(five) == [], vet_lines(five)
    problems = vet_lines(five + ["The QC shift starts now."])
    assert len(problems) == 1 and problems[0].startswith("6 lines"), problems
    assert any(p.startswith("ste-lint.py failed") for p in vet_lines(["Stage 2 is done; its Green check passes."])), \
        "a semicolon passed"


def vet_stage_list_test() -> None:
    body = [HEADLINE, "", *SUMMARY, "", *STAGE_LIST]
    problems = vet_lines(body)
    assert problems == [], f"a headline, 4 summary lines, and a stage list of 8 lines must pass. Problems: {first_lines(problems)}"


def vet_lines_outside_list_test() -> None:
    body = [HEADLINE, "", *SUMMARY, "", *STAGE_LIST, "", "The QC shift starts now."]
    problems = vet_lines(body)
    assert len(problems) == 1 and problems[0].startswith("6 lines"), \
        f"6 lines outside the stage list must give one problem that starts with '6 lines'. Problems: {first_lines(problems)}"


def vet_prose_on_list_test() -> None:
    body = [HEADLINE, "", *SUMMARY, "", "- Stage 1 is done; the commit is 0a1b2c3.", *STAGE_LIST[1:3]]
    problems = vet_lines(body)
    assert len(problems) == 1 and problems[0].startswith("ste-lint.py failed"), \
        f"a semicolon in a stage list line must give only the ste-lint.py problem. Problems: {first_lines(problems)}"


@contextmanager
def comment_project() -> Iterator[tuple[Path, Path]]:
    """Yield a temporary project folder and its state folder, with BINC_HOME in the same temporary folder."""
    old_home = os.environ.get("BINC_HOME")
    with tempfile.TemporaryDirectory() as temp:
        base = Path(temp).resolve()
        project = base / "demo"
        project.mkdir()
        os.environ["BINC_HOME"] = str(base / "home")
        try:
            yield project, state_dir(project)
        finally:
            if old_home is None:
                os.environ.pop("BINC_HOME", None)
            else:
                os.environ["BINC_HOME"] = old_home


def run_pm(project: Path, *args: str) -> subprocess.CompletedProcess:
    """Run `binc pm` with args in project, with the BINC_HOME of comment_project."""
    return subprocess.run([sys.executable, str(PLUGIN_DIR / "tools" / "binc"), "pm", *args], cwd=project,
                          capture_output=True, text=True, timeout=60)


def comment_set(project: Path, plan: str, tracker: str, ticket: str, comment_id: str, body: str) -> Path:
    """Write body to a draft file, run `binc pm comment set`, and return the absolute path that it prints."""
    draft = project / "drafts" / f"{comment_id}.md"
    draft.parent.mkdir(exist_ok=True)
    draft.write_text(body)
    result = run_pm(project, "comment", "set", plan, tracker, ticket, comment_id, str(draft))
    assert result.returncode == 0, f"comment set {tracker} {ticket}: exit {result.returncode}, {result.stderr.strip()}"
    assert draft.read_text() == body, "comment set changed or moved the body file that it got"
    return Path(result.stdout.strip())


def comment_get(project: Path, plan: str, tracker: str, ticket: str) -> dict:
    """Run `binc pm comment get`, check that it prints one line, and return the parsed JSON."""
    result = run_pm(project, "comment", "get", plan, tracker, ticket)
    assert result.returncode == 0, f"comment get {tracker} {ticket}: exit {result.returncode}, {result.stderr.strip()}"
    lines = result.stdout.splitlines()
    assert len(lines) == 1, f"comment get {tracker} {ticket} must print one line of JSON, not {result.stdout!r}"
    return json.loads(lines[0])


def assert_record(found: dict, comment_id: str, stored: Path, body: str) -> None:
    """Check a parsed `comment get` result against the expected ID, stored path, and body text."""
    assert found.get("comment_id") == comment_id, f"comment_id is {found.get('comment_id')!r}, expected {comment_id!r}"
    path = Path(found.get("body") or "")
    assert path.is_absolute(), f"body must be an absolute path, not {found.get('body')!r}"
    assert path.resolve() == stored.resolve(), f"body is {path}, expected {stored}"
    assert path.read_text() == body, f"the stored body is {path.read_text()!r}, expected {body!r}"


def comment_store_params_test() -> None:
    assert CommentStoreParams().state == state_dir("."), "the default state of CommentStoreParams is not state_dir('.')"


def comment_no_record_test() -> None:
    with comment_project() as (project, _state):
        result = run_pm(project, "comment", "get", "demo_plan.md", "github", "41")
        assert result.returncode == 0, f"comment get with no record: exit {result.returncode}, {result.stderr.strip()}"
        assert result.stdout.splitlines() == [NO_RECORD], \
            f"comment get with no record must print {NO_RECORD}, not {result.stdout!r}"


def comment_first_set_test() -> None:
    with comment_project() as (project, state):
        record = state / "pm" / "demo_plan"
        stored = record / "github-41.md"
        body = "\n".join([HEADLINE, "", *SUMMARY, "", *STAGE_LIST[:2]]) + "\n"
        printed = comment_set(project, "docs/demo_plan.md", "github", "41", "2190000123", body)
        assert printed.resolve() == stored.resolve(), f"comment set printed {printed}, expected {stored}"
        assert stored.read_text() == body, "the stored body is not a copy of the body file"
        index = json.loads((record / "comments.json").read_text())
        expected = {"github:41": {"comment_id": "2190000123", "body": "github-41.md"}}
        assert index == expected, f"comments.json is {index}, expected {expected}"
        # Only the plan's file name counts, so another folder gives the same record.
        assert_record(comment_get(project, str(project / "elsewhere" / "demo_plan.md"), "github", "41"),
                      "2190000123", stored, body)
        (project / "drafts" / "2190000123.md").write_text("A later draft.\n")
        assert stored.read_text() == body, "the stored body follows the draft file: it is not a copy"


def comment_second_set_test() -> None:
    with comment_project() as (project, state):
        record = state / "pm" / "demo_plan"
        stored = record / "jira-DEMO-1.md"
        first, second, third = (f"{HEADLINE}\n\n{line}\n" for line in STAGE_LIST[:3])
        comment_set(project, "demo_plan.md", "jira", "DEMO-1", "10042", first)
        comment_set(project, "demo_plan.md", "jira", "DEMO-1", "10042", second)
        assert_record(comment_get(project, "demo_plan.md", "jira", "DEMO-1"), "10042", stored, second)
        comment_set(project, "demo_plan.md", "jira", "DEMO-1", "10077", third)
        assert_record(comment_get(project, "demo_plan.md", "jira", "DEMO-1"), "10077", stored, third)
        index = json.loads((record / "comments.json").read_text())
        expected = {"jira:DEMO-1": {"comment_id": "10077", "body": "jira-DEMO-1.md"}}
        assert index == expected, f"after three sets, comments.json is {index}, expected {expected}"
        files = sorted(p.name for p in record.iterdir())
        assert files == ["comments.json", "jira-DEMO-1.md"], f"the record holds {files}, expected one body file"


def comment_two_tickets_test() -> None:
    with comment_project() as (project, state):
        record = state / "pm" / "demo_plan"
        github, jira = f"{HEADLINE}\n\n{STAGE_LIST[0]}\n", f"{HEADLINE}\n\n{STAGE_LIST[1]}\n"
        comment_set(project, "demo_plan.md", "github", "my_org/my.repo#41", "2190000123", github)
        comment_set(project, "demo_plan.md", "jira", "DEMO-1", "10042", jira)
        assert_record(comment_get(project, "demo_plan.md", "github", "my_org/my.repo#41"), "2190000123",
                      record / "github-my_org-my.repo-41.md", github)
        assert_record(comment_get(project, "demo_plan.md", "jira", "DEMO-1"), "10042", record / "jira-DEMO-1.md", jira)
        index = json.loads((record / "comments.json").read_text())
        expected = {"github:my_org/my.repo#41": {"comment_id": "2190000123", "body": "github-my_org-my.repo-41.md"},
                    "jira:DEMO-1": {"comment_id": "10042", "body": "jira-DEMO-1.md"}}
        assert index == expected, f"comments.json is {index}, expected {expected}"
        other = comment_get(project, "demo_plan.md", "github", "42")
        assert other == json.loads(NO_RECORD), f"a ticket with no record in a plan with records gives {other}"


def comment_two_plans_test() -> None:
    with comment_project() as (project, state):
        first, second = f"{HEADLINE}\n\n{STAGE_LIST[0]}\n", f"{HEADLINE}\n\n{STAGE_LIST[1]}\n"
        comment_set(project, "plan_a.md", "github", "41", "111", first)
        comment_set(project, "plan_b.md", "github", "41", "222", second)
        assert_record(comment_get(project, "plan_a.md", "github", "41"), "111",
                      state / "pm" / "plan_a" / "github-41.md", first)
        assert_record(comment_get(project, "plan_b.md", "github", "41"), "222",
                      state / "pm" / "plan_b" / "github-41.md", second)


def comment_tracker_test() -> None:
    with comment_project() as (project, state):
        got = run_pm(project, "comment", "get", "demo_plan.md", "gitlab", "41")
        assert got.returncode == 1 and got.stderr.strip(), \
            f"comment get with the tracker gitlab must exit 1 with a message on stderr: exit {got.returncode}, {got.stderr.strip()[-200:]!r}"
        draft = project / "body.md"
        draft.write_text(f"{HEADLINE}\n")
        put = run_pm(project, "comment", "set", "demo_plan.md", "gitlab", "41", "1", str(draft))
        assert put.returncode == 1 and put.stderr.strip(), \
            f"comment set with the tracker gitlab must exit 1 with a message on stderr: exit {put.returncode}, {put.stderr.strip()[-200:]!r}"
        stored = sorted(str(p.relative_to(state)) for p in state.glob("pm/**/*") if p.is_file())
        assert stored == [], f"comment set with the tracker gitlab stored {stored}"


def comment_same_body_test() -> None:
    with comment_project() as (project, state):
        stored = state / "pm" / "demo_plan" / "github-41.md"
        body = f"{HEADLINE}\n\n{STAGE_LIST[0]}\n"
        comment_set(project, "demo_plan.md", "github", "41", "111", body)
        result = run_pm(project, "comment", "set", "demo_plan.md", "github", "41", "222", str(stored))
        assert result.returncode == 0, f"set with the stored body as the body file: exit {result.returncode}, {result.stderr.strip()[-200:]!r}"
        assert_record(comment_get(project, "demo_plan.md", "github", "41"), "222", stored, body)


def selftest() -> None:
    failed: list[str] = []
    for case in (vet_limit_test, vet_stage_list_test, vet_lines_outside_list_test, vet_prose_on_list_test,
                 comment_store_params_test, comment_no_record_test, comment_first_set_test, comment_second_set_test,
                 comment_two_tickets_test, comment_two_plans_test, comment_tracker_test, comment_same_body_test):
        try:
            case()
        except (Exception, SystemExit) as error:  # noqa: BLE001  # report each failing case, then fail once
            failed.append(case.__name__)
            detail = str(error) if isinstance(error, AssertionError) else f"{type(error).__name__}: {error}"
            print(f"pm: FAIL {case.__name__}: {detail}", file=sys.stderr)
    if failed:
        sys.exit(f"pm: selftest failed: {', '.join(failed)}")
    print("pm: selftest passed")


if __name__ == "__main__":
    selftest()
