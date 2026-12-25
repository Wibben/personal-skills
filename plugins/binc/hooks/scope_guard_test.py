#!/usr/bin/env python3
"""Self-test of scope_guard.py, which `python3 plugins/binc/hooks/scope_guard.py --selftest` runs."""

from __future__ import annotations

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from scope_guard import ScopeGuardParams, ScopeGuard, main  # noqa: E402
import hr  # noqa: E402
from binc_state import state_dir  # noqa: E402


def unbound_binc_case(bash, ledger: Path, unsafe_commands: tuple[str, ...]) -> None:  # noqa: ANN001
    """Step 8e: a binc agent that no binding claims is denied each unsafe command, with a ledger line and no worker.

    bash(command, agent_id, agent_type) sends one PreToolUse event of the Bash tool to the guard.
    """
    def foreman(command: str) -> dict | None:
        return bash(command, agent_id="f1", agent_type="binc:foreman")

    for command in unsafe_commands:
        denial = foreman(command)
        assert denial and denial["hookSpecificOutput"]["permissionDecision"] == "deny", \
            f"an unbound binc:foreman agent was allowed {command}: {denial}"
    lines = len(ledger.read_text().splitlines())
    assert foreman("git status") is None, "an unbound binc:foreman agent was denied git status"
    assert len(ledger.read_text().splitlines()) == lines, "an allowed command of an unbound agent wrote a ledger line"
    bound = bash("git clean -n")["hookSpecificOutput"]["permissionDecisionReason"]
    unbound = foreman("git clean -n")["hookSpecificOutput"]["permissionDecisionReason"]
    assert unbound == bound, f"an unbound binc agent reads another reason: {unbound!r}, not {bound!r}"
    records = [json.loads(line) for line in ledger.read_text().splitlines()]
    last = records[-1]
    assert len(records) == lines + 2, \
        f"a denial of an unbound binc agent does not add one ledger line: {records[lines:]}"
    expected = {"event": "ScopeDenied", "agent_id": "f1", "agent_type": "binc:foreman", "worker": None,
                "tool": "Bash", "unsafe": ["git clean"], "command": "git clean -n"}
    assert {key: last.get(key) for key in expected} == expected and "worker" in last, \
        f"the last ledger line is not a ScopeDenied line with worker None and unsafe ['git clean']: {last}"
    assert hr.Watcher().feed(last) == [], f"the watch prints a line for a denial with no worker: {last}"


def test_of_test_case(state: Path, repo: Path, decide) -> None:  # noqa: ANN001
    """Stage 3: the guard denies a bound worker a file whose name marks a test of a test.

    decide(path, agent_id, **tool_input) sends an Edit of session s1 in repo, whose binc state folder is state.
    """
    boss = hr.Hr(hr.HrParams(state=state, session="s1"))
    worker = str(boss.hire("machinist"))
    target = "src/x_test_test.py"
    for allow_test_changes in (False, True):
        boss.bind(worker, "binc:machinist", ["src/**"], allow_test_changes=allow_test_changes)
        hr.claim_binding(state, "t1", "binc:machinist")
        denial = decide(target, agent_id="t1", old_string="x = 1\n", new_string="x = 2\n")
        assert denial and denial["hookSpecificOutput"]["permissionDecision"] == "deny", \
            f"an Edit of {target} by a worker bound to src/**, allow_test_changes={allow_test_changes}, " \
            f"was allowed: {denial}"
        reason = " ".join(denial["hookSpecificOutput"]["permissionDecisionReason"].split())
        assert "a test of a test" in reason, f"the reason does not say 'a test of a test': {reason!r}"
        last = json.loads((state / "ledger" / "s1.jsonl").read_text().splitlines()[-1])
        path = str((repo / target).resolve())
        assert last.get("event") == "ScopeDenied" and last.get("worker") == worker \
            and last.get("test_of_test") == [path], \
            f"the last ledger line is not a ScopeDenied line of {worker} with test_of_test [{path}]: {last}"
        assert hr.Watcher().feed(last) == [], f"the watch prints a line for the denial: {hr.Watcher().feed(last)}"
    assert decide("src/x_test.py", agent_id="t1", old_string="x = 1\n", new_string="x = 2\n") is None, \
        "an Edit of src/x_test.py, a test of a script, by a worker bound to src/** was denied"
    assert decide(target, agent_id=None, old_string="x = 1\n", new_string="x = 2\n") is None, \
        f"an Edit of {target} by the main session was denied"


def tree_binding_case(base: Path, decide) -> None:  # noqa: ANN001
    """Stage 2: the cwd of the agent is tree A, and its binding has the tree B, a linked worktree of A.

    The guard reads the globs of the binding relative to B. A binding with no tree
    reads them relative to the worktree root of the cwd. decide(path, agent_id,
    session_id, cwd, **tool_input) sends an Edit.
    """
    import subprocess

    def git(*args: str, cwd: Path) -> None:
        subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)

    def denied(result: dict | None) -> bool:
        return bool(result) and result["hookSpecificOutput"]["permissionDecision"] == "deny"

    tree_a, tree_b = base / "bind-a", base / "bind-b"
    (tree_a / "src").mkdir(parents=True)
    (tree_a / "src" / "a.py").write_text("x = 1\n")
    git("init", "-q", cwd=tree_a)
    git("add", "-A", cwd=tree_a)
    git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "x", cwd=tree_a)
    git("worktree", "add", "-q", "--detach", str(tree_b), cwd=tree_a)
    state = state_dir(tree_a)
    ledger = state / "ledger" / "s1.jsonl"
    boss = hr.Hr(hr.HrParams(state=state, session="s1"))
    worker = str(boss.hire("machinist"))
    boss.bind(worker, "binc:machinist", ["src/**"], tree=tree_b)
    hr.claim_binding(state, "g1", "binc:machinist")

    for path, cwd in ((tree_b / "src" / "a.py", tree_a), (tree_b / "src" / "new" / "b.py", tree_a),
                      (tree_b / "src" / "a.py", tree_a / "src")):
        result = decide(str(path), agent_id="g1", cwd=cwd)
        assert result is None, \
            f"an Edit of {path}, inside src/** of the tree B, by a worker bound to B, with the cwd {cwd}, was " \
            f"denied: {result}"
    assert not ledger.exists() or not ledger.read_text(), "an allowed edit of a worker bound to B wrote a ledger line"

    same = tree_a / "src" / "a.py"
    denial = decide("src/a.py", agent_id="g1", cwd=tree_a)
    assert denied(denial), \
        f"an Edit of src/a.py with the cwd {tree_a}, by a worker bound to src/** of the tree B, was allowed: {denial}"
    last = json.loads(ledger.read_text().splitlines()[-1]) if ledger.is_file() else {}
    assert last.get("event") == "ScopeDenied" and last.get("worker") == worker and last.get("outside") == [str(same)], \
        f"the last ledger line is not a ScopeDenied line of {worker} with outside [{same}]: {last}"
    for path in (same, tree_b / "notes.md"):
        assert denied(decide(str(path), agent_id="g1", cwd=tree_a)), \
            f"an Edit of {path} by a worker bound to src/** of the tree B was allowed"

    plain = str(boss.hire("machinist"))
    boss.bind(plain, "binc:machinist", ["src/**"])
    hr.claim_binding(state, "g2", "binc:machinist")
    result = decide("a.py", agent_id="g2", cwd=tree_a / "src")
    assert result is None, \
        f"an Edit of a.py with the cwd {tree_a / 'src'}, by a worker bound to src/** with no tree, was denied: {result}"
    assert denied(decide("../notes.md", agent_id="g2", cwd=tree_a / "src")), \
        f"an Edit of ../notes.md with the cwd {tree_a / 'src'}, by a worker bound to src/** with no tree, was allowed"

    # The tree can be given through a symbolic link. The guard resolves each path, so it resolves the tree too.
    link = base / "bind-link"
    link.symlink_to(tree_b, target_is_directory=True)
    through = str(boss.hire("machinist"))
    boss.bind(through, "binc:machinist", ["src/**"], tree=link)
    hr.claim_binding(state, "g3", "binc:machinist")
    for path in (tree_b / "src" / "a.py", link / "src" / "a.py"):
        result = decide(str(path), agent_id="g3", cwd=tree_a)
        assert result is None, \
            f"an Edit of {path} by a worker bound to src/** of the tree {link}, a symbolic link to {tree_b}, was " \
            f"denied: {result}"
    assert denied(decide("src/a.py", agent_id="g3", cwd=tree_a)), \
        f"an Edit of src/a.py with the cwd {tree_a}, by a worker bound to the tree {link}, was allowed"


def commit_tree(folder: Path) -> None:
    """Make folder a git repository, with one commit that holds each file in it."""
    for args in (("init", "-q"), ("add", "-A"),
                 ("-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", "commit", "-q", "-m",
                  "x")):
        subprocess.run(["git", *args], cwd=folder, check=True, capture_output=True)


def head_marker_case(base: Path) -> list[str]:
    """binc_enforce Stage 1: the guard protects only the asserts that a test file holds at HEAD.

    Each case sends an Edit or a Write of a bound worker to a test file. The repository head has one commit. On
    disk, each file can differ from HEAD, as after the earlier edits of the worker. The folder head-plain is no git
    repository, and the repository head-empty has no commit. Return the failed cases.
    """
    repo, plain, empty = base / "head", base / "head-plain", base / "head-empty"
    failed: list[str] = []
    committed = {
        "test_sum.py": "def test_sum():\n    assert add(1, 2) == 3\n    assert add(2, 2) == 4\n"
                       "    assert add(0, 0) == 0\n",
        "test_mean.py": "def test_mean():\n    assert mean([1]) == 1\n",
        "test_ok.py": "def test_ok():\n    assert ok\n    assert done\n    assert ok\n",
        "test_max.py": "def test_max():\n    assert top([1, 2]) == 2\n    assert top([3]) == 3\n",
        "test_min.py": "def test_min():\n    assert low([1, 2]) == 1\n    assert low([4]) == 4\n",
        "test_len.py": "def test_len():\n    assert size(\"ab\") == 2\n    assert size(\"\") == 0\n",
        "test_join.py": "def test_join():\n    assert join([\"a\"]) == \"a\"\n    assert join([]) == \"\"\n",
    }
    on_disk = {
        "test_mean.py": "def test_mean():\n    assert mean([2, 4]) == 3\n    assert mean([1]) == 1\n"
                        "    assert mean([5]) == 5\n",
        "test_ok.py": "def test_ok():\n    assert ok\n    assert ok\n    assert done\n    assert okay\n"
                      "    assert ok\n",
        "test_max.py": "def test_max():\n    assert top([1, 2]) >= 2\n    assert top([3]) == 3\n"
                       "    assert top([5]) == 5\n",
        "test_min.py": committed["test_min.py"] + "    assert low([5, 6]) == 5\n    assert low([7]) == 7\n",
        "test_len.py": committed["test_len.py"] + "    assert size(\"ab\") == 2\n",
        "test_join.py": "def test_join():\n    assert join([\"a\"]) == \"a\"\n"
                        "    assert join([\"a\", \"b\"]) == \"ab\"\n    assert join([]) == \"\"\n",
        "test_bytes.py": "# cafe\ndef test_bytes():\n    assert one() == 1\n    assert two() == 2\n"
                         "    assert three() == 3\n",
    }
    new = "def test_new():\n    assert new(1)\n    assert new(2)\n"
    for folder in (repo, plain, empty):
        (folder / "src").mkdir(parents=True)
    for name, text in committed.items():
        (repo / "src" / name).write_text(text)
    (repo / "src" / "test_bytes.py").write_bytes(b"# caf\xe9\ndef test_bytes():\n    assert one() == 1\n"
                                                 b"    assert two() == 2\n")
    commit_tree(repo)
    for name, text in on_disk.items():
        (repo / "src" / name).write_text(text)
    for folder in (repo, plain, empty):
        (folder / "src" / "test_new.py").write_text(new)
    (repo / "src" / "test_staged.py").write_text(new)
    subprocess.run(["git", "add", "src/test_staged.py"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "init", "-q"], cwd=empty, check=True, capture_output=True)
    workers = {}
    for folder in (repo, plain, empty):
        state = state_dir(folder)
        boss = hr.Hr(hr.HrParams(state=state, session="s1"))
        workers[folder] = str(boss.hire("machinist"))
        boss.bind(workers[folder], "binc:machinist", ["src/**"])
        hr.claim_binding(state, "h1", "binc:machinist")

    def check(allowed: bool, why: str, tool: str, name: str, folder: Path = repo, **tool_input: object) -> None:
        """Send the call, and check the verdict and the ledger: one tests line for a denial, and none otherwise."""
        ledger = state_dir(folder) / "ledger" / "s1.jsonl"
        count = len(ledger.read_text().splitlines()) if ledger.is_file() else 0
        event = {"session_id": "s1", "cwd": str(folder), "hook_event_name": "PreToolUse", "tool_name": tool,
                 "tool_input": {"file_path": f"src/{name}", **tool_input}, "agent_id": "h1",
                 "agent_type": "binc:machinist"}
        result = ScopeGuard(ScopeGuardParams(event=event)).decide()
        added = ledger.read_text().splitlines()[count:] if ledger.is_file() else []
        if allowed:
            assert result is None and not added, \
                f"{why}: the guard must allow it, and it gives {result} and the ledger lines {added}"
            return
        output = (result or {}).get("hookSpecificOutput", {})
        assert output.get("permissionDecision") == "deny" \
            and "fewer tests or assertions" in " ".join(output.get("permissionDecisionReason", "").split()), \
            f"{why}: the guard must deny it for fewer tests or assertions, and it gives {result}"
        path = str((folder / "src" / name).resolve())
        expected = {"event": "ScopeDenied", "worker": workers[folder], "tool": tool, "tests": [path], "paths": [path]}
        records = [json.loads(line) for line in added]
        assert len(records) == 1 and {key: records[0].get(key) for key in expected} == expected, \
            f"{why}: the denial must add one ledger line {expected}, and it adds {records}"

    def committed_case() -> None:
        check(False, "an Edit removes the committed assert add(2, 2) in the middle of the file", "Edit",
              "test_sum.py", old_string="    assert add(2, 2) == 4\n", new_string="")
        check(False, "an Edit whose old_string starts inside the word assert removes the committed assert "
              "add(0, 0) at the end of the file", "Edit", "test_sum.py", old_string="sert add(0, 0) == 0\n",
              new_string="")

    def missing_old_case() -> None:
        # The file does not hold old_string, so the guard reads no change: after equals before.
        check(True, "an Edit whose old_string the file does not hold", "Edit", "test_sum.py",
              old_string="    assert add(9, 9) == 18\n", new_string="")

    def uncommitted_case() -> None:
        check(True, "an Edit removes the uncommitted assert mean([2, 4]) in the middle of the file", "Edit",
              "test_mean.py", old_string="    assert mean([2, 4]) == 3\n", new_string="")
        check(True, "an Edit removes the uncommitted assert mean([5]) at the end of the file", "Edit",
              "test_mean.py", old_string="    assert mean([5]) == 5\n", new_string="")

    def copies_case() -> None:
        # HEAD holds `assert ok` 2 times, and the disk 3 times. `assert okay` is no copy of `assert ok`.
        check(True, "an Edit removes 1 of the 3 copies of assert ok, and HEAD holds 2", "Edit", "test_ok.py",
              old_string="    assert ok\n", new_string="")
        check(False, "an Edit removes 2 of the 3 copies of assert ok, and HEAD holds 2", "Edit", "test_ok.py",
              old_string="    assert ok\n    assert ok\n", new_string="")

    def changed_case() -> None:
        # An earlier edit changed the committed assert top([1, 2]) == 2 to top([1, 2]) >= 2.
        check(True, "an Edit removes the uncommitted assert top([5]), and the file keeps as many markers as HEAD",
              "Edit", "test_max.py", old_string="    assert top([5]) == 5\n", new_string="")
        (repo / "src" / "test_max.py").write_text("def test_max():\n    assert top([1, 2]) >= 2\n"
                                                  "    assert top([3]) == 3\n")
        check(False, "an Edit deletes the line of the changed committed assert top([1, 2])", "Edit", "test_max.py",
              old_string="    assert top([1, 2]) >= 2\n", new_string="")

    def mixed_case() -> None:
        check(True, "an Edit removes the 2 uncommitted asserts low([5, 6]) and low([7]), and adds low([0])", "Edit",
              "test_min.py", old_string="    assert low([5, 6]) == 5\n    assert low([7]) == 7\n",
              new_string="    assert low([0]) == 0\n")
        check(False, "an Edit removes the 2 committed asserts low([1, 2]) and low([4]), and adds low([0])", "Edit",
              "test_min.py", old_string="    assert low([1, 2]) == 1\n    assert low([4]) == 4\n",
              new_string="    assert low([0]) == 0\n")
        check(True, "an Edit changes the committed assert low([4]) and keeps the count", "Edit", "test_min.py",
              old_string="    assert low([4]) == 4\n", new_string="    assert low([4, 9]) == 4\n")

    def replace_all_case() -> None:
        # HEAD holds `assert size("ab") == 2` 1 time, and the disk 2 times.
        check(True, "an Edit with no replace_all removes the first of 2 copies of the committed assert size(\"ab\")",
              "Edit", "test_len.py", old_string="    assert size(\"ab\") == 2\n", new_string="")
        check(False, "an Edit with replace_all removes each copy of the committed assert size(\"ab\")", "Edit",
              "test_len.py", old_string="    assert size(\"ab\") == 2\n", new_string="", replace_all=True)

    def write_case() -> None:
        kept = "def test_join():\n    with context():\n        assert join([\"a\"]) == \"a\"\n" \
               "        assert join([]) == \"\"\n"
        check(True, "a Write keeps each marker line of HEAD, indented, and drops the uncommitted assert "
              "join([\"a\", \"b\"])", "Write", "test_join.py", content=kept)
        dropped = "def test_join():\n    assert join([\"a\"]) == \"a\"\n    assert join([\"a\", \"b\"]) == \"ab\"\n"
        check(False, "a Write drops the committed assert join([])", "Write", "test_join.py", content=dropped)

    def undecodable_case() -> None:
        # At HEAD the file holds a byte that is not UTF-8.
        check(True, "an Edit removes the uncommitted assert three(), and HEAD is not UTF-8", "Edit", "test_bytes.py",
              old_string="    assert three() == 3\n", new_string="")
        check(False, "an Edit removes the committed assert one(), and HEAD is not UTF-8", "Edit", "test_bytes.py",
              old_string="    assert one() == 1\n", new_string="")

    def untracked_case() -> None:
        for name, kind in (("test_new.py", "a file that git does not track"),
                           ("test_staged.py", "a file that git stages and HEAD does not hold")):
            check(True, f"an Edit removes an assert of {kind}", "Edit", name, old_string="    assert new(2)\n",
                  new_string="")
            check(True, f"a Write removes the asserts of {kind}", "Write", name, content="def test_new():\n    pass\n")
        check(True, "an Edit removes an assert in a repository with no commit", "Edit", "test_new.py", folder=empty,
              old_string="    assert new(2)\n", new_string="")
        check(True, "a Write removes the asserts in a repository with no commit", "Write", "test_new.py",
              folder=empty, content="def test_new():\n    pass\n")

    def no_git_case() -> None:
        check(True, "an Edit removes an assert in a folder that is no git repository", "Edit", "test_new.py",
              folder=plain, old_string="    assert new(2)\n", new_string="")
        check(True, "a Write removes the asserts in a folder that is no git repository", "Write", "test_new.py",
              folder=plain, content="def test_new():\n    pass\n")

    for case in (committed_case, missing_old_case, uncommitted_case, copies_case, changed_case, mixed_case,
                 replace_all_case, write_case, undecodable_case, untracked_case, no_git_case):
        try:
            case()
        except Exception as error:  # noqa: BLE001  # report each failing case, then fail once
            failed.append(f"{head_marker_case.__name__}.{case.__name__}")
            detail = str(error) if isinstance(error, AssertionError) else f"{type(error).__name__}: {error}"
            print(f"scope_guard: FAIL {head_marker_case.__name__}.{case.__name__}: {detail}", file=sys.stderr)
    return failed


def instance_guard_cases(base: Path, repo: Path, decide, bash) -> list[str]:  # noqa: ANN001
    """Steps 10b and 10d: the guard of a session that uses a secondary instance. Return the failed cases.

    repo is the self-test folder, which is no git repository. decide(path, agent_id, session_id, cwd,
    **tool_input) sends an Edit; bash(command, agent_id, agent_type, session_id) sends a Bash command.
    The cases of Step 10d make the repository tree, with one commit, and its linked worktree tree-own.
    """
    import subprocess

    failed: list[str] = []

    def git(*args: str, cwd: Path) -> None:
        subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)

    from binc_state import primary_dir, use_instance

    def denied(result: dict | None) -> bool:
        return bool(result) and result["hookSpecificOutput"]["permissionDecision"] == "deny"

    def reason(result: dict | None) -> str:
        return result["hookSpecificOutput"]["permissionDecisionReason"] if result else ""

    def last_line(state: Path, session: str) -> dict:
        ledger = state / "ledger" / f"{session}.jsonl"
        return json.loads(ledger.read_text().splitlines()[-1]) if ledger.is_file() else {}

    def line_count(state: Path, session: str) -> int:
        ledger = state / "ledger" / f"{session}.jsonl"
        return len(ledger.read_text().splitlines()) if ledger.is_file() else 0

    primary = state_dir(repo)
    tree, own = base / "tree", base / "tree-own"
    (tree / "src").mkdir(parents=True)
    (tree / "src" / "a.py").write_text("x = 1\n")
    git("init", "-q", cwd=tree)
    git("add", "-A", cwd=tree)
    git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "x", cwd=tree)
    git("worktree", "add", "-q", "--detach", str(own), cwd=tree)
    target = str(tree / "src" / "a.py")
    review = shared = None

    def binding_case() -> None:
        # Step 10b: the binding of a worker of the review instance guards the agent of session s2 only.
        boss = hr.Hr(hr.HrParams(state=review, session="s2"))
        worker = str(boss.hire("machinist"))
        boss.bind(worker, "binc:machinist", ["docs/**"])
        hr.claim_binding(review, "b1", "binc:machinist")
        denial = decide("src/x.py", agent_id="b1", session_id="s2")
        assert denied(denial), f"an Edit of src/x.py by b1 of session s2, bound to docs/**, was allowed: {denial}"
        assert decide("src/x.py", agent_id="b1", session_id="s1") is None, \
            "the same Edit with session s1 was denied: the primary instance has no binding for b1"
        last = last_line(review, "s2")
        assert last.get("event") == "ScopeDenied" and last.get("worker") == worker, \
            f"the last line of ledger/s2.jsonl of the review instance is not the denial of {worker}: {last}"
        assert not (primary / "ledger" / "s2.jsonl").exists(), "the denial of session s2 went to the primary folder"

    def command_case() -> None:
        # Step 10b: the unsafe-command check of a bound agent also finds the binding of its session's instance.
        assert bash("git push", agent_id="b1", agent_type="general-purpose", session_id="s1") is None, \
            "git push of b1 with session s1 was denied: b1 has no binding in the primary folder"
        denial = bash("git push", agent_id="b1", agent_type="general-purpose", session_id="s2")
        assert denied(denial), f"git push of b1, bound in the review instance, with session s2, was allowed: {denial}"
        last = last_line(review, "s2")
        assert last.get("unsafe") == ["git push"] and last.get("worker"), \
            f"the last line of ledger/s2.jsonl of the review instance is not the unsafe line of b1: {last}"

    def no_git_case() -> None:
        # Step 10d: outside a git repository the instance rule denies nothing.
        assert decide("src/x.py", agent_id="u2", session_id="s2") is None, \
            "an Edit of an unbound agent of review, outside a git repository, was denied"

    def shared_tree_case() -> None:
        # Step 10d: an agent with no binding, of an instance in the main worktree, edits a file of that worktree.
        denial = decide("src/a.py", agent_id="u1", session_id="s2", cwd=tree)
        assert denied(denial), f"an Edit of src/a.py by an agent of the shared review instance was allowed: {denial}"
        assert "binc-out/review/" in reason(denial), f"the reason does not name binc-out/review/: {reason(denial)!r}"
        last = last_line(shared, "s2")
        assert last.get("event") == "ScopeDenied" and "worker" in last and last["worker"] is None \
            and last.get("tree") == [target] and last.get("tool") == "Edit", \
            f"the last line of ledger/s2.jsonl of the instance is not a ScopeDenied line, worker None, tree " \
            f"[{target}]: {last}"
        assert hr.Watcher().feed(last) == [], f"the watch prints a line for the denial: {hr.Watcher().feed(last)}"

    def tools_case() -> None:
        # Step 10d: Write and NotebookEdit are edits too.
        for tool, key, name in (("Write", "file_path", "src/b.py"), ("NotebookEdit", "notebook_path", "src/n.ipynb")):
            event = {"session_id": "s2", "cwd": str(tree), "hook_event_name": "PreToolUse", "tool_name": tool,
                     "tool_input": {key: name, "content": "x", "new_source": "x"},
                     "agent_id": "u1", "agent_type": "general-purpose"}
            result = ScopeGuard(ScopeGuardParams(event=event)).decide()
            assert denied(result), f"a {tool} of {name} by an agent of the shared review instance was allowed"

    def allowed_case() -> None:
        before = line_count(shared, "s2")
        allowed = {"binc-out/review/x_plan.md": tree, "docs/binc-out/review/y_plan.md": tree,
                   ".git/binc/qc-review/b/worktree/src/a.py": tree, str(base / "tree-side" / "y.md"): tree}
        wrong = {path: decide(path, agent_id="u1", session_id="s2", cwd=cwd) for path, cwd in allowed.items()}
        assert not any(wrong.values()), f"the guard denies {[path for path, result in wrong.items() if result]}"
        assert line_count(shared, "s2") == before, "an allowed edit wrote a ledger line"

    def other_folder_case() -> None:
        # Only binc-out/<name>/ of its own name: not binc-out/ itself, and not a folder whose name starts with it.
        paths = ("binc-out/x_plan.md", "binc-out/other/x_plan.md", "binc-out/reviewer/x_plan.md", "README.md")
        allowed = [path for path in paths if not denied(decide(path, agent_id="u1", session_id="s2", cwd=tree))]
        assert not allowed, f"the guard allows {allowed} for the instance review in the main worktree"

    def primary_case() -> None:
        assert decide("src/a.py", agent_id="u1", session_id="s1", cwd=tree) is None, \
            "an Edit of src/a.py by an agent of the primary instance was denied"
        assert decide("src/a.py", agent_id=None, session_id="s2", cwd=tree) is None, \
            "an Edit of src/a.py by the main session of the review instance was denied"

    def own_tree_case() -> None:
        build, tree_kind = use_instance(own, "s3", "build")
        assert tree_kind == "own", f"use_instance(tree-own) gives {tree_kind}"
        assert decide("src/a.py", agent_id="u3", session_id="s3", cwd=own) is None, \
            "an Edit of src/a.py in tree-own by an agent of the instance build (tree own) was denied"
        assert decide(target, agent_id="u3", session_id="s3", cwd=own) is None, \
            "an instance whose tree is own was denied an Edit in the main worktree: the guard denies nothing new for it"

    def bound_worker_case() -> None:
        # Step 10d: the rule comes before the binding, so it also covers a bound worker inside its scope.
        boss = hr.Hr(hr.HrParams(state=shared, session="s2"))
        worker = str(boss.hire("machinist"))
        boss.bind(worker, "binc:machinist", ["src/**"])
        hr.claim_binding(shared, "c1", "binc:machinist")
        denial = decide("src/a.py", agent_id="c1", session_id="s2", cwd=tree)
        assert denied(denial) and "binc-out/review/" in reason(denial), \
            f"a bound worker of the shared review instance was allowed an Edit of src/a.py in its scope: {denial}"
        last = last_line(shared, "s2")
        assert last.get("worker") == worker and last.get("tree") == [target], \
            f"the denial line of the bound worker does not give its worker and the tree list: {last}"
        assert hr.Watcher().feed(last) == [], f"the watch prints a line for the tree key: {hr.Watcher().feed(last)}"

    def cwd_case() -> None:
        # Step 10d: the guard reads the tree from the record of the session, and the two folders from
        # instance.json, so the cwd of the agent does not change its result.
        for cwd, path in ((own, target), (tree / "src", "a.py")):
            assert denied(decide(path, agent_id="u1", session_id="s2", cwd=cwd)), \
                f"an Edit of {target} by an agent of the shared review instance, with the cwd {cwd}, was allowed"

    def old_record_case() -> None:
        # A record of one line, with no tree line, gives the tree shared.
        (primary_dir(tree) / "sessions" / "s5").write_text("review\n")
        denial = decide("src/a.py", agent_id="u5", session_id="s5", cwd=tree)
        assert denied(denial), \
            f"an Edit of src/a.py by an agent of s5, whose record is the one line 'review', was allowed: {denial}"
        assert "binc-out/review/" in reason(denial), f"the reason does not name binc-out/review/: {reason(denial)!r}"

    def two_sessions_case() -> None:
        # The tree belongs to the session: s4 uses review from the linked worktree, and s2 stays shared.
        _, tree_kind = use_instance(own, "s4", "review")
        assert tree_kind == "own", f"use_instance(tree-own, 's4', 'review') gives {tree_kind}"
        denial = decide("src/a.py", agent_id="u1", session_id="s2", cwd=tree)
        assert denied(denial), \
            f"after s4 uses review from tree-own, an Edit of src/a.py by an agent of s2 was allowed: {denial}"
        before = line_count(shared, "s4")
        allowed = {"in tree-own": ("src/a.py", own), "in the main worktree, from tree-own": (target, own),
                   "in the main worktree, from the main worktree": ("src/a.py", tree)}
        wrong = [where for where, (path, cwd) in allowed.items()
                 if decide(path, agent_id="u4", session_id="s4", cwd=cwd) is not None]
        assert not wrong, f"the guard denies an Edit of an agent of s4, whose tree is own: {wrong}"
        assert line_count(shared, "s4") == before, "an allowed edit of an agent of s4 wrote a ledger line"

    cases = (binding_case, command_case, no_git_case, shared_tree_case, tools_case, allowed_case,
             other_folder_case, primary_case, own_tree_case, bound_worker_case, cwd_case, old_record_case,
             two_sessions_case)
    review, _ = use_instance(repo, "s2", "review")
    shared, _ = use_instance(tree, "s2", "review")
    for case in cases:
        try:
            case()
        except Exception as error:  # noqa: BLE001  # report each failing case, then fail once
            failed.append(case.__name__)
            detail = str(error) if isinstance(error, AssertionError) else f"{type(error).__name__}: {error}"
            print(f"scope_guard: FAIL {case.__name__}: {detail}", file=sys.stderr)
    return failed


def message_guard_case(base: Path) -> None:
    """Stage 13: the guard denies a SendMessage of the main session to a bound worker that runs.

    The worker is bound and claimed for the agent m1. Each event is a PreToolUse event of SendMessage in the session
    s1, and each ledger line comes from hr.append_ledger. A denial adds no ledger line.
    """
    repo = base / "message"
    repo.mkdir()
    state = state_dir(repo)
    ledger = state / "ledger"
    boss = hr.Hr(hr.HrParams(state=state, session="s1"))
    worker = str(boss.hire("machinist"))
    boss.bind(worker, "binc:machinist", ["src/**"])
    hr.claim_binding(state, "m1", "binc:machinist")
    reason = (f"binc HR: the agent m1 is the bound worker {worker}, and it runs. Put the message in its inbox: "
              f"binc hr send {worker} <file>. The file holds a message of policy.md, \"Messages\". "
              "Use SendMessage after the worker ends its turn.")
    expected = {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                       "permissionDecisionReason": reason}}

    def send(to: str | None = "m1", agent_id: str | None = None) -> dict | None:
        tool_input = {"message": "Stop and report."} if to is None else {"to": to, "message": "Stop and report."}
        event = {"session_id": "s1", "cwd": str(repo), "hook_event_name": "PreToolUse", "tool_name": "SendMessage",
                 "tool_input": tool_input}
        if agent_id:
            event.update(agent_id=agent_id, agent_type="binc:machinist")
        return ScopeGuard(ScopeGuardParams(event=event)).decide()

    def line(event: str, agent_id: str = "m1", session: str = "s1") -> None:
        hr.append_ledger(state, session, {"event": event, "agent_id": agent_id, "agent_type": "binc:machinist"})

    def files() -> dict[str, str]:
        return {path.name: path.read_text() for path in sorted(ledger.iterdir())} if ledger.is_dir() else {}

    assert send() is None, "a SendMessage to m1, bound and claimed, with no ledger file, was denied"
    assert files() == {}, f"an allowed SendMessage with no ledger file wrote a ledger file: {files()}"
    line("SubagentStart")
    line("PostToolUse")
    # ledger/current names s9, so only the ledger of the event's session s1 shows that m1 runs.
    line("SubagentStart", agent_id="x9", session="s9")
    before = files()
    denial = send()
    assert denial == expected, f"a SendMessage to m1, which runs, does not give the denial {expected}: {denial}"
    assert files() == before, f"the denial of a SendMessage changed the ledger: {files()}"
    line("SubagentStop")
    assert send() is None, "a SendMessage to m1 after its SubagentStop line was denied"
    line("SubagentStart")
    assert send() == expected, "a SendMessage to m1 after a second SubagentStart line, a resume, was allowed"
    line("SubagentStart", agent_id="m2")
    assert send(to="m2") is None, "a SendMessage to m2, which runs and has no binding, was denied"
    assert send(agent_id="m3") is None, "a SendMessage to m1 by the subagent m3 was denied"
    assert send(to=None) is None, "a SendMessage with no to was denied"


def scratch_rm_case(base: Path) -> list[str]:
    """binc-next Stage 3: a bound worker can remove a folder in its own scratch folder. Return the failed cases.

    The worker r1 is bound to src/** and to the glob of its scratch folder mine. The worker r2 is bound to the
    scratch folder other. The guard allows one plain rm -r command of r1 on paths inside mine, with no ledger line.
    It denies each other recursive rm with one ScopeDenied line. Each case checks an allowed command
    first, so a guard that denies each recursive rm fails each case.
    """
    repo = base / "scratch-rm"
    (repo / "src" / "keep").mkdir(parents=True)
    state = state_dir(repo)
    mine, other = state / "scratch" / "mine", state / "scratch" / "other"
    sibling, third = state / "scratch" / "mine2", state / "scratch" / "third"
    for folder in (mine / "a", mine / "b", other / "c", sibling / "x", third / "x"):
        folder.mkdir(parents=True)
    (mine / "link").symlink_to(repo / "src", target_is_directory=True)
    (repo / "src" / "inlink").symlink_to(mine / "a", target_is_directory=True)
    ledger = state / "ledger" / "s1.jsonl"
    boss = hr.Hr(hr.HrParams(state=state, session="s1"))
    worker = str(boss.hire("machinist"))
    boss.bind(worker, "binc:machinist", ["src/**", f"{mine}/**"])
    hr.claim_binding(state, "r1", "binc:machinist")
    neighbour = str(boss.hire("machinist"))
    boss.bind(neighbour, "binc:machinist", ["src/**", f"{other}/**"])
    hr.claim_binding(state, "r2", "binc:machinist")
    # r3 has an absolute glob outside scratch/, and r4 has the glob of scratch/ itself, which is no scratch folder.
    absolute = str(boss.hire("machinist"))
    boss.bind(absolute, "binc:machinist", [f"{repo}/src/**", f"{third}/**"])
    hr.claim_binding(state, "r3", "binc:machinist")
    whole = str(boss.hire("machinist"))
    boss.bind(whole, "binc:machinist", [f"{state}/scratch/**"])
    hr.claim_binding(state, "r4", "binc:machinist")
    failed: list[str] = []

    def run(command: str, agent_id: str, cwd: Path) -> tuple[dict | None, list[dict]]:
        count = len(ledger.read_text().splitlines()) if ledger.is_file() else 0
        event = {"session_id": "s1", "cwd": str(cwd), "hook_event_name": "PreToolUse", "tool_name": "Bash",
                 "tool_input": {"command": command}, "agent_id": agent_id, "agent_type": "binc:machinist"}
        result = ScopeGuard(ScopeGuardParams(event=event)).decide()
        added = ledger.read_text().splitlines()[count:] if ledger.is_file() else []
        return result, [json.loads(line) for line in added]

    def allowed(command: str, why: str, cwd: Path = repo, agent_id: str = "r1") -> None:
        result, added = run(command, agent_id, cwd)
        assert result is None and not added, \
            f"{why}: the guard must allow {command!r} of {agent_id}, with the cwd {cwd}, and write no ledger line, " \
            f"and it gives {result} and the ledger lines {added}"

    def denied(command: str, why: str, agent_id: str = "r1", owner: str | None = worker, cwd: Path = repo) -> None:
        result, added = run(command, agent_id, cwd)
        output = (result or {}).get("hookSpecificOutput", {})
        reason = " ".join(output.get("permissionDecisionReason", "").split())
        assert output.get("permissionDecision") == "deny" and "holds `rm -r`" in reason, \
            f"{why}: the guard must deny {command!r} of {agent_id}, with the cwd {cwd}, for `rm -r`, and it gives " \
            f"{result}"
        hint = "To delete a folder inside your scratch folder" in reason
        assert hint == (owner is not None), \
            f"{why}: the denial must name the allowed rm -r form only for a bound worker, and its reason is {reason!r}"
        expected = {"event": "ScopeDenied", "agent_id": agent_id, "worker": owner, "tool": "Bash",
                    "unsafe": ["rm -r"], "command": command[:200]}
        assert len(added) == 1 and {key: added[0].get(key) for key in expected} == expected, \
            f"{why}: the denial of {command!r} must add one ledger line {expected}, and it adds {added}"

    def first_allowed() -> None:
        allowed(f"rm -r {mine / 'a'}", "rm -r on one folder in the scratch folder")

    def allowed_case() -> None:
        first_allowed()
        allowed(f"rm -rf {mine / 'a'}", "rm -rf on one folder in the scratch folder")
        allowed(f"rm -rf {mine / 'a'} {mine / 'b'}", "rm -rf on two folders in the scratch folder")
        allowed("rm -r a", "rm -r on a relative path, with the cwd in the scratch folder", cwd=mine)
        allowed(f"rm -r -- {mine / 'a'}", "rm -r -- on one folder in the scratch folder: -- ends the options")
        allowed(f"rm -f -r {mine / 'a'}", "rm -f -r on one folder in the scratch folder")
        allowed(f"rm {mine / 'a'} -r", "rm with -r after the path, on one folder in the scratch folder")

    def source_case() -> None:
        first_allowed()
        denied(f"rm -r {repo / 'src' / 'keep'}", "a path under src/, which is in the binding and not in the scratch "
               "folder")
        denied(f"rm -r -- {repo / 'src' / 'keep'}", "rm -r -- on a path under src/")
        denied(f"rm {repo / 'src' / 'keep'} -r", "rm with -r after a path under src/")
        for command in ("rm -r", "rm -r --"):
            denied(command, "rm -r with no path")
        allowed(f"rm -r {third / 'x'}", "rm -r on one folder in the scratch folder of r3", agent_id="r3")
        denied(f"rm -r {repo / 'src' / 'keep'}", "a path under the absolute glob src/** of r3, outside scratch/",
               agent_id="r3", owner=absolute)

    def folder_itself_case() -> None:
        first_allowed()
        for path in (str(mine), f"{mine}/", f"{mine}/a/.."):
            denied(f"rm -r {path}", "the scratch folder itself")
        denied(f"rm -r {mine}/a/../..", "a path with .. that leaves the scratch folder")

    def link_case() -> None:
        first_allowed()
        for path in (mine / "link", mine / "link" / "keep"):
            denied(f"rm -r {path}", "a link in the scratch folder that points to src/, outside it")
        denied(f"rm -r {repo / 'src' / 'inlink'}", "a link outside the scratch folder that points into it")

    def mixed_case() -> None:
        first_allowed()
        inside, outside = mine / "a", repo / "src" / "keep"
        denied(f"rm -r {inside} {outside}", "one path inside the scratch folder, then one path outside")
        denied(f"rm -r {outside} {inside}", "one path outside the scratch folder, then one path inside")
        denied("rm -r -", "a bare - is a path, outside the scratch folder")
        denied(f"rm -r - {inside}", "a bare - is a path outside the scratch folder, then one path inside")

    def other_worker_case() -> None:
        first_allowed()
        denied(f"rm -r {other / 'c'}", "a folder in the scratch folder of another worker")
        denied(f"rm -r {sibling / 'x'}", "a folder in mine2, whose name starts with the name of the scratch folder")
        denied(f"rm -r {other / 'c'}", "a folder in scratch/ of r4, bound to scratch/** and so to no scratch folder",
               agent_id="r4", owner=whole)

    def compound_case() -> None:
        allowed("rm -r a", "rm -r on a relative path, with the cwd in the scratch folder", cwd=mine)
        denied(f"cd {mine} && rm -r a", "a compound command: cd, and then rm -r")
        for command in ("rm -r a && rm -r b", "rm -r a; rm -r b", "rm -r a\nrm -r b", "rm -r a\rrm -r b"):
            denied(command, "a compound command of two rm -r on folders in the scratch folder", cwd=mine)

    def pattern_case() -> None:
        first_allowed()
        denied(f"rm -r {mine}/*", "a path with *")
        denied(f"rm -r {mine}/$NAME", "a path with a variable")
        denied(f"rm -r '{mine / 'a'}", "a text that shlex cannot split: an unbalanced quote")
        denied(f"rm -r {mine / 'a'}\0", "a path with a NUL byte, which Path.resolve cannot take")
        # Each word of these commands resolves inside mine, so only the character itself gives the deny.
        for char in "|<>`(){}?[]~\\":
            denied(f"rm -r a {char} b", f"a command with {char!r}, which the shell reads as no plain word", cwd=mine)

    def unbound_case() -> None:
        first_allowed()
        denied(f"rm -r {mine / 'a'}", "the allowed command of a binc agent with no binding", agent_id="f9",
               owner=None)

    for case in (allowed_case, source_case, folder_itself_case, link_case, mixed_case, other_worker_case,
                 compound_case, pattern_case, unbound_case):
        try:
            case()
        except Exception as error:  # noqa: BLE001  # report each failing case, then fail once
            failed.append(f"{scratch_rm_case.__name__}.{case.__name__}")
            detail = str(error) if isinstance(error, AssertionError) else f"{type(error).__name__}: {error}"
            print(f"scope_guard: FAIL {scratch_rm_case.__name__}.{case.__name__}: {detail}", file=sys.stderr)
    return failed


def fail_closed_case(base: Path) -> None:
    """binc-next Stage 7: when the guard itself fails, main() denies the call of an agent.

    ScopeGuard.decide raises an error, and main() reads one event on stdin. With an agent_id, main() prints a
    denial whose reason holds the type and the text of the error, and tells the worker to report a blocker. With no
    agent_id, main() prints nothing on stdout and the error on stderr. A text on stdin that is no JSON gives a denial.
    """
    text = "the guard broke on purpose"

    def run_main(stdin: str, raised: BaseException | None = None) -> tuple[str, str]:
        def broken(self: ScopeGuard) -> dict | None:  # noqa: ARG001
            raise raised if raised is not None else RuntimeError(text)

        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(ScopeGuard, "decide", broken), mock.patch.object(sys, "argv", ["scope_guard.py"]), \
                mock.patch.object(sys, "stdin", io.StringIO(stdin)), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            try:
                main()
            except BaseException as error:  # noqa: BLE001  # an error that leaves main() is the failure under test
                raise AssertionError(f"main() lets {type(error).__name__}: {error} escape, and it must catch it "
                                     f"for the stdin {stdin!r}") from error
        return out.getvalue(), err.getvalue()

    def denial_reason(stdin: str, why: str, raised: BaseException | None = None) -> str:
        out, _ = run_main(stdin, raised)
        try:
            output = json.loads(out)["hookSpecificOutput"]
        except (ValueError, KeyError, TypeError) as error:
            raise AssertionError(f"{why}: main() must print a denial, and it prints {out!r}") from error
        reason = " ".join(output.get("permissionDecisionReason", "").split())
        assert output.get("permissionDecision") == "deny" and "blocker" in reason, \
            f"{why}: main() must print a denial that tells the worker to report a blocker, and it prints {output}"
        return reason

    event = {"session_id": "s1", "cwd": str(base), "hook_event_name": "PreToolUse", "tool_name": "Bash",
             "tool_input": {"command": "ls"}}
    agent_event = json.dumps({**event, "agent_id": "z1", "agent_type": "binc:machinist"})
    reason = denial_reason(agent_event, "decide() raises for an agent")
    assert "RuntimeError" in reason and text in reason, \
        f"the denial of a call after decide() raises must name RuntimeError and {text!r}, and it reads {reason!r}"
    # Hr.fail calls sys.exit(1), and a hook that exits 1 lets the call through.
    reason = denial_reason(agent_event, "decide() exits 1 for an agent, as Hr.fail does", SystemExit(1))
    assert "SystemExit" in reason, \
        f"the denial of a call after decide() exits 1 must name SystemExit, and it reads {reason!r}"
    out, err = run_main(json.dumps(event))
    assert out == "" and text in err, \
        f"decide() raises for the main session: main() must print nothing on stdout and the error on stderr, and " \
        f"it prints {out!r} on stdout and {err!r} on stderr"
    reason = denial_reason("{not json", "the event on stdin is no JSON")
    assert "JSONDecodeError" in reason, \
        f"the denial of an event that is no JSON must name JSONDecodeError, and it reads {reason!r}"


def selftest() -> None:
    with tempfile.TemporaryDirectory() as temp:
        base = Path(temp).resolve()
        os.environ["BINC_HOME"] = str(base / "home")
        repo = base / "repo"
        repo.mkdir()
        state = state_dir(repo)
        boss = hr.Hr(hr.HrParams(state=state, session="s1"))
        worker = str(boss.hire("machinist"))
        boss.bind(worker, "binc:machinist", ["src/**"])
        hr.claim_binding(state, "a1", "binc:machinist")

        def decide(path: str, agent_id: str | None = "a1", session_id: str = "s1", cwd: Path | None = None,
                   **tool_input: str) -> dict | None:
            event = {"session_id": session_id, "cwd": str(cwd or repo), "hook_event_name": "PreToolUse",
                     "tool_name": "Edit", "tool_input": {"file_path": path, **tool_input}}
            if agent_id:
                event.update(agent_id=agent_id, agent_type="binc:machinist")
            return ScopeGuard(ScopeGuardParams(event=event)).decide()

        ledger = state / "ledger" / "s1.jsonl"
        assert decide("src/a/b.py") is None, "an edit inside the scope was denied"
        assert not ledger.exists(), "an allowed edit wrote a ledger line"
        denial = decide("README.md")
        assert denial and denial["hookSpecificOutput"]["permissionDecision"] == "deny", denial
        assert "src/**" in denial["hookSpecificOutput"]["permissionDecisionReason"], denial
        assert len(ledger.read_text().splitlines()) == 1, "a denial must add exactly one ledger line"
        assert decide("README.md", agent_id=None) is None, "a main-session edit was denied"
        assert decide("README.md", agent_id="unbound") is None, "an unbound agent's edit was denied"

        printed = io.StringIO()
        with contextlib.redirect_stdout(printed):
            boss.watch(follow=False)
        lines = printed.getvalue().splitlines()
        assert len(lines) == 1 and lines[0].startswith(f"STRIKE {worker} scope "), \
            f"the denied edit of README.md does not give one STRIKE scope line: {lines}"

        # The guard protects only the asserts that git holds at HEAD, and repo is no git repository. So the test
        # file is in the repository stats, and the worker is bound to src/** of that tree.
        stats = base / "stats"
        (stats / "src").mkdir(parents=True)
        (stats / "src" / "test_stats.py").write_text("    assert a\n    assert b\n")
        commit_tree(stats)
        boss.bind(worker, "binc:machinist", ["src/**"], tree=stats)
        hr.claim_binding(state, "a1", "binc:machinist")
        test = str(stats / "src" / "test_stats.py")
        weaker = decide(test, old_string="    assert a\n    assert b\n", new_string="    assert a\n")
        assert weaker and "fewer tests" in weaker["hookSpecificOutput"]["permissionDecisionReason"], weaker
        assert decide(test, old_string="    assert a\n", new_string="    assert a\n    assert b\n") is None
        assert decide(str(stats / "src" / "stats.py"), old_string="assert a", new_string="") is None, \
            "a non-test file was guarded"
        printed = io.StringIO()
        with contextlib.redirect_stdout(printed):
            boss.watch(follow=False)
        assert printed.getvalue().splitlines()[-1].startswith(f"BREACH {worker} tests "), printed.getvalue()
        boss.bind(worker, "binc:machinist", ["src/**"], allow_test_changes=True, tree=stats)
        hr.claim_binding(state, "a1", "binc:machinist")
        assert decide(test, old_string="assert a", new_string="") is None, "an allowed test change was denied"

        def bash(command: str, agent_id: str | None = "a1", agent_type: str | None = "binc:machinist",
                 session_id: str = "s1") -> dict | None:
            event = {"session_id": session_id, "cwd": str(repo), "hook_event_name": "PreToolUse",
                     "tool_name": "Bash", "tool_input": {"command": command}}
            if agent_id:
                event.update(agent_id=agent_id)
                if agent_type is not None:
                    event.update(agent_type=agent_type)
            return ScopeGuard(ScopeGuardParams(event=event)).decide()

        unsafe_commands = ("git push origin main", "git push --force", "git reset --hard HEAD~1",
                           "git clean -fdx", "rm -rf build", "cd x && rm -r y",
                           "binc hr send w.md note.txt", "python3 plugins/binc/tools/binc hr send w.md -",
                           "rm -f -r build", "rm build -r", "rm -f --recursive build", "rm build --rec",
                           "rm build 2>&1 -r", "rm build &>/dev/null -r", "rm>/dev/null -r build")
        for command in unsafe_commands:
            assert bash(command), f"{command} was allowed"
        for command in ("ls -la", "git status", "rm notes.txt", "rm -f notes.txt", "rm a & ls -r", "ls rm.txt -R",
                        "python3 -m unittest", "git reset HEAD file"):
            assert bash(command) is None, f"{command} was denied"
        assert bash("git push", agent_id=None) is None, "the main session was denied"
        # Step 8e: an agent that no binding claims is denied an unsafe command when its type starts with binc:.
        assert bash("git push", agent_id="unbound", agent_type="general-purpose") is None, \
            "an unbound general-purpose agent was denied git push"
        assert bash("git push", agent_id="unbound", agent_type=None) is None, \
            "an unbound agent with no agent_type was denied git push"

        # Step 3b: the guard denies binc hr send for each binc agent, as it denies a push, and the deny text
        # names the cause. A binc hr message whose text holds the word send stays allowed.
        def reason_of(command: str) -> str:
            denial = bash(command)
            assert denial and denial["hookSpecificOutput"]["permissionDecision"] == "deny", \
                f"{command!r} was allowed: {denial}"
            return " ".join(denial["hookSpecificOutput"]["permissionDecisionReason"].split())

        sends = ("binc hr send w.md note.txt", "python3 plugins/binc/tools/binc hr send w.md note.txt",
                 "python3 plugins/binc/skills/hr/scripts/hr.py send w.md -",
                 "binc hr --session s1 send w.md note.txt",
                 "python3 plugins/binc/skills/hr/scripts/hr.py --session s1 send w.md -",
                 "binc hr --ses s1 send w.md note.txt",
                 "binc hr --sessio=s1 send w.md note.txt",
                 "binc hr correction w.md stalled | binc hr send w.md -")
        for command in sends:
            reason = reason_of(command)
            assert "binc hr send" in reason, f"the reason for {command!r} does not name binc hr send: {reason!r}"
            last = json.loads(ledger.read_text().splitlines()[-1])
            assert last.get("event") == "ScopeDenied" and last.get("unsafe") == ["binc hr send"] \
                and last.get("command") == command and last.get("worker") == worker, \
                f"the last ledger line of the denial of {command!r} is not a ScopeDenied line of {worker} " \
                f"with unsafe ['binc hr send']: {last}"
        for command in unsafe_commands:
            reason = reason_of(command)
            assert "heredoc text included" in reason and "the Edit or the Write tool" in reason, \
                f"the reason for {command!r} does not say that the guard reads the heredoc text, and does not name " \
                f"the Edit or the Write tool: {reason!r}"
        heredoc = "cat > tidy.sh <<'EOF'\ngit clean -n\nEOF\nchmod +x tidy.sh"
        reason = reason_of(heredoc)
        assert "git clean" in reason, \
            f"the reason for a heredoc whose text holds a clean does not name git clean: {reason!r}"
        last = json.loads(ledger.read_text().splitlines()[-1])
        assert last.get("unsafe_data") == ["git clean"] and "unsafe" not in last, \
            f"the denial of the heredoc does not give unsafe_data ['git clean'] and no key unsafe: {last}"
        assert hr.Watcher().feed(last) == [f"NOTICE {worker} unsafe-data git clean"], \
            f"the first unsafe_data line of the worker is not a NOTICE: {hr.Watcher().feed(last)}"
        # Stage 2: each form of a heredoc marks its body as data, up to the line that holds only the word.
        for opener in ("<<EOF", "<<-EOF", "<<\"EOF\""):
            command = f"cat > tidy.sh {opener}\ngit clean -n\nEOF\nchmod +x tidy.sh"
            assert "git clean" in reason_of(command), f"the reason for {command!r} does not name git clean"
            last = json.loads(ledger.read_text().splitlines()[-1])
            assert last.get("unsafe_data") == ["git clean"] and "unsafe" not in last, \
                f"the denial of {command!r} does not give unsafe_data ['git clean'] and no key unsafe: {last}"
        for command in ("cat > tidy.sh <<EOF\ngit clean -n\nEOF\ngit push",
                        "git push && cat > tidy.sh <<'EOF'\ngit clean -n\nEOF\n"):
            reason = reason_of(command)
            assert "git push" in reason and "git clean" in reason, \
                f"the reason for {command!r} does not name git push and git clean: {reason!r}"
            last = json.loads(ledger.read_text().splitlines()[-1])
            assert sorted(last.get("unsafe") or []) == ["git clean", "git push"] and "unsafe_data" not in last, \
                f"the denial of {command!r}, with git push outside the heredoc, does not give unsafe with both " \
                f"labels and no key unsafe_data: {last}"
        command = "echo $((1<<2))\ngit push origin main"
        reason_of(command)
        last = json.loads(ledger.read_text().splitlines()[-1])
        assert last.get("unsafe") == ["git push"] and "unsafe_data" not in last, \
            f"the denial of {command!r}, with no end line for the opener, does not give unsafe ['git push'] " \
            f"and no key unsafe_data: {last}"

        def ledger_key(command: str, key: str, labels: list[str], why: str) -> None:
            """Deny command, and check that its ledger line has labels under key, and not the other key."""
            reason_of(command)
            last = json.loads(ledger.read_text().splitlines()[-1])
            other = "unsafe_data" if key == "unsafe" else "unsafe"
            assert sorted(last.get(key) or []) == labels and other not in last, \
                f"the denial of {command!r}, {why}, does not give {key} {labels} and no key {other}: {last}"

        # Stage 2 QC: the forms of a heredoc opener and of its end line.
        for opener in ("<< EOF", "<< 'EOF'"):
            ledger_key(f"cat > tidy.sh {opener}\ngit clean -n\nEOF\nchmod +x tidy.sh", "unsafe_data", ["git clean"],
                       "with a space after <<")
        ledger_key("cat > tidy.sh <<-EOF\n\tgit clean -n\n\tEOF\nchmod +x tidy.sh", "unsafe_data", ["git clean"],
                   "with white space before the end word")
        ledger_key("grep x <<< 'EOF'\ngit clean -n\nEOF", "unsafe", ["git clean"],
                   "where <<< is a here-string and not a heredoc")
        ledger_key("cat > tidy.sh <<EOF\ngit clean -n", "unsafe", ["git clean"], "with no end line for the opener")
        # Stage 2 QC: a << in an arithmetic $(( )) is a shift, never a heredoc opener. Keep these checks last.
        for shift in ("$((1<<n))", "$(( m << n ))"):
            ledger_key(f"x={shift}\ngit push origin main", "unsafe", ["git push"], "after a shift by a name")
            ledger_key(f"x={shift}\ngit push origin main\ncat > notes.txt <<n\ntext\nn", "unsafe", ["git push"],
                       "after a shift by a name, with a later heredoc that ends on that name")
        ledger_key("x=$(( (1 << n) + 1 ))\ncat > tidy.sh <<'EOF'\ngit clean -n\nEOF", "unsafe_data", ["git clean"],
                   "with a shift in nested parentheses before a heredoc")
        for command in ("binc hr message NOTE text=send",
                        "binc hr message CONSULT subject=binc 'question=Which worker may send to an inbox?'",
                        "binc hr --session s1 message NOTE text=send", "binc hr watch --once",
                        "python3 plugins/binc/skills/hr/scripts/hr.py --selftest"):
            assert bash(command) is None, f"{command!r} was denied: it sends no message"
        assert bash(sends[0], agent_id=None) is None, "the main session was denied binc hr send"
        assert bash(sends[0], agent_id="unbound", agent_type="general-purpose") is None, \
            "an unbound general-purpose agent was denied binc hr send"
        unbound_binc_case(bash, ledger, unsafe_commands)
        printed = io.StringIO()
        with contextlib.redirect_stdout(printed):
            hr.Hr(hr.HrParams(state=state, session="s1")).watch(follow=False)
        assert any(line.startswith(f"STRIKE {worker} unsafe") for line in printed.getvalue().splitlines()), \
            printed.getvalue()
        failed = instance_guard_cases(base, repo, decide, bash)
        try:
            test_of_test_case(state, repo, decide)
        except Exception as error:  # noqa: BLE001  # report the failing case with the cases above, then fail once
            failed.append(test_of_test_case.__name__)
            detail = str(error) if isinstance(error, AssertionError) else f"{type(error).__name__}: {error}"
            print(f"scope_guard: FAIL {test_of_test_case.__name__}: {detail}", file=sys.stderr)
        try:
            tree_binding_case(base, decide)
        except (Exception, SystemExit) as error:  # noqa: BLE001  # Hr.fail exits: report it with the cases above
            failed.append(tree_binding_case.__name__)
            detail = str(error) if isinstance(error, AssertionError) else f"{type(error).__name__}: {error}"
            print(f"scope_guard: FAIL {tree_binding_case.__name__}: {detail}", file=sys.stderr)
        try:
            failed += head_marker_case(base)
        except (Exception, SystemExit) as error:  # noqa: BLE001  # a failed fixture: report it with the cases above
            failed.append(head_marker_case.__name__)
            detail = str(error) if isinstance(error, AssertionError) else f"{type(error).__name__}: {error}"
            print(f"scope_guard: FAIL {head_marker_case.__name__}: {detail}", file=sys.stderr)
        try:
            message_guard_case(base)
        except (Exception, SystemExit) as error:  # noqa: BLE001  # Hr.fail exits: report it with the cases above
            failed.append(message_guard_case.__name__)
            detail = str(error) if isinstance(error, AssertionError) else f"{type(error).__name__}: {error}"
            print(f"scope_guard: FAIL {message_guard_case.__name__}: {detail}", file=sys.stderr)
        try:
            failed += scratch_rm_case(base)
        except (Exception, SystemExit) as error:  # noqa: BLE001  # a failed fixture: report it with the cases above
            failed.append(scratch_rm_case.__name__)
            detail = str(error) if isinstance(error, AssertionError) else f"{type(error).__name__}: {error}"
            print(f"scope_guard: FAIL {scratch_rm_case.__name__}: {detail}", file=sys.stderr)
        try:
            fail_closed_case(base)
        except (Exception, SystemExit) as error:  # noqa: BLE001  # report the failing case with the cases above
            failed.append(fail_closed_case.__name__)
            detail = str(error) if isinstance(error, AssertionError) else f"{type(error).__name__}: {error}"
            print(f"scope_guard: FAIL {fail_closed_case.__name__}: {detail}", file=sys.stderr)
    if failed:
        sys.exit(f"scope_guard: selftest failed: {', '.join(failed)}")
    print("scope_guard: selftest passed")


if __name__ == "__main__":
    selftest()
