#!/usr/bin/env python3
"""Self-test of scope_guard.py, which `python3 plugins/binc/hooks/scope_guard.py --selftest` runs."""

from __future__ import annotations

import contextlib
import io
import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from scope_guard import ScopeGuardParams, ScopeGuard  # noqa: E402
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

        test = "src/test_stats.py"
        weaker = decide(test, old_string="    assert a\n    assert b\n", new_string="    assert a\n")
        assert weaker and "fewer tests" in weaker["hookSpecificOutput"]["permissionDecisionReason"], weaker
        assert decide(test, old_string="    assert a\n", new_string="    assert a\n    assert b\n") is None
        assert decide("src/stats.py", old_string="assert a", new_string="") is None, "a non-test file was guarded"
        printed = io.StringIO()
        with contextlib.redirect_stdout(printed):
            boss.watch(follow=False)
        assert printed.getvalue().splitlines()[-1].startswith(f"BREACH {worker} tests "), printed.getvalue()
        boss.bind(worker, "binc:machinist", ["src/**"], allow_test_changes=True)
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
                           "binc hr send w.md note.txt", "python3 plugins/binc/tools/binc hr send w.md -")
        for command in unsafe_commands:
            assert bash(command), f"{command} was allowed"
        for command in ("ls -la", "git status", "rm notes.txt", "python3 -m unittest", "git reset HEAD file"):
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
    if failed:
        sys.exit(f"scope_guard: selftest failed: {', '.join(failed)}")
    print("scope_guard: selftest passed")


if __name__ == "__main__":
    selftest()
