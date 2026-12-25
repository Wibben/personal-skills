#!/usr/bin/env python3
"""Self-test of binc_state.py, which `binc state --selftest` runs."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from binc_state import (  # noqa: E402
    find_skill, git_common_dir, main_worktree, tree_of, instance_info, primary_of, primary_dir, state_dir,
    session_tree, use_instance,
)
from test_support import case_commit, case_git, case_init, end_selftest, run_cases  # noqa: E402

SCRIPT = Path(__file__).resolve().with_name("binc_state.py")


def state_folder_case(base: Path, root: Path) -> None:
    """A path inside a state folder gives that state folder.

    BINC_HOME is base/home, and root is the state folder of a project under it.
    """
    home = base / "home"
    inside = state_dir(root / "personnel" / "qc")
    assert inside.resolve() == root.resolve(), \
        f"a path inside the state folder {root} gives the state folder {inside}"
    assert state_dir(root).resolve() == root.resolve(), f"the state folder {root} gives {state_dir(root)}"
    itself = state_dir(home)
    assert itself.parent == home and itself.name.startswith("home-"), \
        f"BINC_HOME itself does not go through main_worktree: it gives {itself}"
    beside = state_dir(base / "home2" / "proj")
    assert beside.parent == home and beside.name.startswith("proj-"), \
        f"a folder next to BINC_HOME, with a name that starts with its name, gives {beside}"

    # BINC_HOME through a link: the result starts with BINC_HOME as the caller set it.
    (root / "personnel" / "qc").mkdir(parents=True)
    link = base / "home-link"
    link.symlink_to(home, target_is_directory=True)
    os.environ["BINC_HOME"] = str(link)
    try:
        through = state_dir(link / root.name / "personnel" / "qc")
        assert through == link / root.name, \
            f"with BINC_HOME {link}, a path inside {link / root.name} gives {through}, which BINC_HOME does not start"
        resolved = state_dir(home / root.name / "ledger")
        assert resolved == link / root.name, \
            f"with BINC_HOME {link}, the resolved path {home / root.name / 'ledger'} gives {resolved}"
        command = [sys.executable, str(SCRIPT), str(link / "demo-000000" / "personnel")]
        printed = subprocess.run(command, capture_output=True, text=True)
        assert printed.returncode == 0 and printed.stdout.strip() == str(link / "demo-000000"), \
            (f"binc_state.py $BINC_HOME/demo-000000/personnel prints {printed.stdout.strip()!r}, "
             f"not {str(link / 'demo-000000')!r}: {printed.stderr.strip()[-200:]}")
    finally:
        os.environ["BINC_HOME"] = str(home)


def instance_cases(base: Path, repo: Path, root: Path) -> list[str]:
    """The instances of one project. Return the names of the failed cases.

    repo is the main worktree, base / "demo-linked" its linked worktree, and root
    the state folder of the primary instance under BINC_HOME. The cases run in
    order, and each one reports its failure. No case leaves BINC_SESSION set.
    """
    linked = base / "demo-linked"
    review = root.with_name(root.name + "-review")
    build = root.with_name(root.name + "-build")
    os.environ.pop("BINC_SESSION", None)

    def record(session: str) -> Path:
        return root / "sessions" / session

    def raises(call, *args: str) -> bool:  # noqa: ANN001
        try:
            call(*args)
        except ValueError:
            return True
        return False

    def review_case() -> None:
        # A session that uses review gets its folder from each tree. Another session keeps the primary folder.
        folder, tree = use_instance(repo, "s1", "review")
        assert (folder, tree) == (review, "shared"), \
            f"use_instance(repo, 's1', 'review') returns {(folder, tree)}, not {(review, 'shared')}"
        for where in (repo, linked, repo / "sub" / "deeper"):
            got = state_dir(where, "s1")
            assert got == review, f"state_dir({where}, 's1') gives {got}, not the review folder {review}"
        assert state_dir(repo, "s2") == root, f"state_dir(repo, 's2') gives {state_dir(repo, 's2')}, not {root}"
        assert state_dir(repo) == root, f"state_dir(repo) with no session gives {state_dir(repo)}, not {root}"

    def record_case() -> None:
        # The two stored formats: instance.json in the secondary folder, and sessions/<id> in the primary folder.
        path = review / "instance.json"
        assert path.is_file(), f"the review folder {review} has no instance.json"
        info = json.loads(path.read_text())
        assert set(info) == {"name", "primary", "main_worktree", "git_dir"}, \
            f"instance.json does not have exactly the four keys name, primary, main_worktree, git_dir: {info}"
        assert (info["name"], info["primary"]) == ("review", root.name), \
            f"instance.json does not give the name review and the primary {root.name}: {info}"
        assert info["main_worktree"] and Path(info["main_worktree"]).resolve() == repo.resolve() \
            and Path(info["main_worktree"]).is_absolute(), f"main_worktree is not the absolute {repo}: {info}"
        assert info["git_dir"] and Path(info["git_dir"]).resolve() == (repo / ".git").resolve() \
            and Path(info["git_dir"]).is_absolute(), f"git_dir is not the absolute {repo / '.git'}: {info}"
        assert instance_info(review) == info, f"instance_info(review) gives {instance_info(review)}, not {info}"
        assert instance_info(root) is None, f"instance_info of the primary folder is {instance_info(root)}"
        assert not (root / "instance.json").exists(), "the primary folder has an instance.json"
        assert record("s1").is_file() and record("s1").read_text().splitlines() == ["review", "tree: shared"], \
            f"sessions/s1 in the primary folder is not the two lines 'review' and 'tree: shared': " \
            f"{record('s1').read_text() if record('s1').is_file() else 'no file'!r}"
        assert not record("s2").exists(), "a session of the primary instance has a record"

    def own_tree_case() -> None:
        folder, tree = use_instance(linked, "s3", "build")
        assert (folder, tree) == (build, "own"), \
            f"use_instance(demo-linked, 's3', 'build') returns {(folder, tree)}, not {(build, 'own')}"
        info = json.loads((build / "instance.json").read_text())
        assert "tree" not in info and Path(info["main_worktree"]).resolve() == repo.resolve() \
            and Path(info["git_dir"]).resolve() == (repo / ".git").resolve(), \
            f"instance.json of build has a tree key, or does not give the main worktree and the common git folder: " \
            f"{info}"
        assert record("s3").read_text().splitlines() == ["build", "tree: own"], \
            f"sessions/s3 is not the two lines 'build' and 'tree: own': {record('s3').read_text()!r}"

    def helpers_case() -> None:
        outside = base / "no-git"
        outside.mkdir(exist_ok=True)
        assert git_common_dir(linked) == (repo / ".git").resolve(), f"git_common_dir(demo-linked): {git_common_dir(linked)}"
        assert git_common_dir(outside) is None, f"git_common_dir outside a repository: {git_common_dir(outside)}"
        assert main_worktree(linked) == repo.resolve() and main_worktree(outside) == outside.resolve(), \
            "main_worktree changed its result"
        trees = {where: tree_of(where) for where in (repo, repo / "sub" / "deeper", linked, outside)}
        assert list(trees.values()) == ["shared", "shared", "own", "shared"], \
            f"tree_of gives {trees}, not shared, shared, own, shared"

    def primary_case() -> None:
        assert primary_of(review) == root, f"primary_of(review) gives {primary_of(review)}, not {root}"
        assert primary_of(root) == root, f"primary_of(root) gives {primary_of(root)}"
        for where in (review / "personnel", repo, linked):
            assert primary_dir(where) == root, f"primary_dir({where}) gives {primary_dir(where)}, not {root}"

    def inside_state_case() -> None:
        # The rule that a path inside a state folder gives that state folder comes first, and a path inside
        # BINC_HOME does not read the session.
        got = state_dir(review / "personnel", "s2")
        assert got == review, f"state_dir(<review>/personnel, 's2') gives {got}, not {review}"
        got = state_dir(root / "personnel", "s1")
        assert got == root, f"state_dir(<primary>/personnel, 's1') gives {got}, not {root}: it read the session"

    def second_session_case() -> None:
        # A second session of one instance: the folder exists, and each session writes only its own record.
        folder, _ = use_instance(repo, "s5", "review")
        assert folder == review, f"a second session of review gets {folder}"
        assert state_dir(repo, "s1") == review and state_dir(repo, "s5") == review, \
            f"after s5 uses review, s1 gives {state_dir(repo, 's1')} and s5 gives {state_dir(repo, 's5')}"

    def tree_update_case() -> None:
        # The tree belongs to the session: a call from another tree does not change the tree of another session.
        before = json.loads((review / "instance.json").read_text())
        _, tree = use_instance(linked, "s6", "review")
        info = json.loads((review / "instance.json").read_text())
        assert info == before and "tree" not in info, \
            f"a call from demo-linked changes instance.json from {before} to {info}, or leaves a tree key"
        trees = (session_tree(repo, "s6"), session_tree(repo, "s1"), session_tree(linked, "s1"))
        assert tree == "own" and trees == ("own", "shared", "shared"), \
            f"after s6 uses review from demo-linked, it returns {tree}, and session_tree of s6, of s1 from the " \
            f"main worktree, and of s1 from demo-linked give {trees}, not own, shared, shared"
        use_instance(repo, "s1", "review")
        trees = (session_tree(repo, "s1"), session_tree(repo, "s6"))
        assert trees == ("shared", "own"), \
            f"after a later call of s1 from the main worktree, session_tree of s1 and s6 give {trees}, not shared, own"
        empty = root.with_name(root.name + "-empty")
        empty.mkdir()
        folder, _ = use_instance(repo, "s7", "empty")
        assert folder == empty and (empty / "instance.json").is_file(), \
            "an empty folder with no instance.json did not get the file"

    def switch_case() -> None:
        use_instance(repo, "s5", "build")
        assert state_dir(repo, "s5") == build, f"after a second --use, s5 gives {state_dir(repo, 's5')}"
        assert record("s5").read_text().splitlines() == ["build", "tree: shared"], \
            f"the record of s5 is not the two lines 'build' and 'tree: shared': {record('s5').read_text()!r}"

    def back_to_primary_case() -> None:
        folder, tree = use_instance(repo, "s1", "primary")
        assert (folder, tree) == (root, "shared"), f"use_instance(repo, 's1', 'primary') returns {(folder, tree)}"
        assert state_dir(repo, "s1") == root, f"after primary, s1 gives {state_dir(repo, 's1')}"
        assert not record("s1").exists(), "the name primary left sessions/s1"
        assert not root.with_name(root.name + "-primary").exists(), "the name primary made a folder"
        assert use_instance(repo, "s8", "primary")[0] == root, "primary for a session with no record"
        assert session_tree(repo, "s6") == "own", \
            f"before primary, s6 has the tree {session_tree(repo, 's6')}, not own from tree_update_case"
        use_instance(repo, "s6", "primary")
        assert session_tree(repo, "s6") == "shared", \
            f"after s6 uses primary, session_tree(repo, 's6') gives {session_tree(repo, 's6')}, not shared"

    def refusal_case() -> None:
        refused = [name for name in ("Review", "-x", "", "a" * 25, "re_view", "../x", "x/y", "1x")
                   if raises(use_instance, repo, "s9", name)]
        assert len(refused) == 8, f"use_instance refuses only {refused} of the bad names"
        assert raises(use_instance, repo, "", "review"), "use_instance takes an empty session"
        assert not record("s9").exists() and not record("").is_file(), "a refused call wrote a record"
        longest = "a" + "0" * 23
        assert use_instance(repo, "s10", longest)[0] == root.with_name(f"{root.name}-{longest}"), \
            "a name of 24 characters is refused"
        taken = root.with_name(root.name + "-taken")
        taken.mkdir()
        (taken / "notes.txt").write_text("another project\n")
        assert raises(use_instance, repo, "s9", "taken"), "a folder with a file and no instance.json was taken"
        assert not (taken / "instance.json").exists(), "a refused folder got an instance.json"
        assert state_dir(repo, "s9") == root and not record("s9").exists(), "a refused folder wrote the record of s9"
        crashed = root.with_name(root.name + "-crashed")
        crashed.mkdir()
        (crashed / ".instance.json.4242").write_text("{}\n")
        assert use_instance(repo, "s11", "crashed")[0] == crashed, \
            "a temp file of an interrupted write blocks the instance folder"

    def env_session_case() -> None:
        os.environ["BINC_SESSION"] = "s3"
        try:
            assert state_dir(repo) == build, f"with BINC_SESSION s3, state_dir(repo) gives {state_dir(repo)}"
            assert state_dir(repo, "s2") == root, "the session argument does not win over BINC_SESSION"
        finally:
            os.environ.pop("BINC_SESSION", None)

    def session_tree_case() -> None:
        # session_tree reads the tree of the record of a session. Each record that does not say own gives shared.
        assert session_tree(repo, "t0") == "shared", \
            f"a session with no record gives the tree {session_tree(repo, 't0')}, not shared"
        record("t1").write_text("review\n")
        assert state_dir(repo, "t1") == review, \
            f"an old record of one line 'review' gives the folder {state_dir(repo, 't1')}, not {review}"
        assert session_tree(repo, "t1") == "shared", \
            f"an old record of one line 'review' gives the tree {session_tree(repo, 't1')}, not shared"
        record("t2").write_text("review\ntree: other\n")
        assert state_dir(repo, "t2") == review and session_tree(repo, "t2") == "shared", \
            f"a record with the second line 'tree: other' gives {state_dir(repo, 't2')} and the tree " \
            f"{session_tree(repo, 't2')}, not {review} and shared"
        record("t3").write_text("build\ntree: own\n")
        assert session_tree(review / "personnel", "t3") == "own", \
            f"a path inside a secondary state folder gives the tree {session_tree(review / 'personnel', 't3')} " \
            "for a record with 'tree: own': session_tree does not find the primary folder"
        os.environ["BINC_SESSION"] = "t3"
        try:
            assert session_tree(repo) == "own", \
                f"with BINC_SESSION t3 and no session argument, session_tree(repo) gives {session_tree(repo)}, not own"
            assert session_tree(repo, "t1") == "shared", "the session argument does not win over BINC_SESSION"
        finally:
            os.environ.pop("BINC_SESSION", None)
        (root / "x").write_text("build\ntree: own\n")  # The file that ../x names from the sessions folder.
        assert session_tree(repo, "../x") == "shared", \
            f"the session ID ../x gives the tree {session_tree(repo, '../x')}, not shared"

    def cli_case() -> None:
        home = base / "cli-home"
        env = {key: value for key, value in os.environ.items() if key != "BINC_SESSION"}
        env["BINC_HOME"] = str(home)

        def state(*args: str, cwd: Path = repo, session: str | None = None) -> subprocess.CompletedProcess:
            extra = {"BINC_SESSION": session} if session else {}
            return subprocess.run([sys.executable, str(SCRIPT), *args], cwd=cwd,
                                  env={**env, **extra}, capture_output=True, text=True, timeout=60)

        def lines(*args: str, **options: object) -> list[str]:
            out = state(*args, **options)
            assert out.returncode == 0, f"binc state {' '.join(args)} exits {out.returncode}: {out.stderr.strip()}"
            return out.stdout.splitlines()

        first = lines("--session", "c1")
        assert len(first) == 1 and first[0].startswith(f"{home}/"), f"binc state --session c1 prints {first}"
        primary = first[0]
        assert lines("--session", "c1", "--use", "review") == [f"{primary}-review", "tree: shared"], \
            f"--use review prints {lines('--session', 'c1', '--use', 'review')}"
        assert lines("--session", "c1") == [f"{primary}-review"], "--session c1 after --use review"
        assert lines("--session", "c2") == [primary], "--session c2 does not print the primary folder"
        assert lines("--session", "c1", "--primary") == [primary], "--primary does not print the primary folder"
        assert lines(session="c1") == [f"{primary}-review"], "BINC_SESSION is not the default of --session"
        assert lines("--use", "spare", session="c4") == [f"{primary}-spare", "tree: shared"], \
            "--use with BINC_SESSION and no --session"
        assert lines("--session", "c1", str(repo / "sub")) == [f"{primary}-review"], "a PATH with --session"
        assert lines("--session", "c3", "--use", "build", cwd=linked) == [f"{primary}-build", "tree: own"], \
            "--use build from the linked worktree"
        bad = state("--session", "c1", "--use", "Review")
        assert bad.returncode == 1 and len(bad.stderr.splitlines()) == 1 \
            and bad.stderr.startswith("binc state:"), \
            f"--use Review exits {bad.returncode} and prints {bad.stderr!r} on stderr"
        none = state("--use", "review")
        expected = ("binc state: no session ID. Start a new session, so that the SessionStart hook sets "
                    "BINC_SESSION")
        assert none.returncode == 1 and none.stderr.strip() == expected, \
            f"--use with no session exits {none.returncode} and prints {none.stderr!r}"
        assert lines("--session", "c1", "--use", "primary") == [primary, "tree: shared"], "--use primary"
        assert lines("--session", "c1") == [primary], "--session c1 after --use primary"

    def concurrent_case() -> None:
        # Two instances and ten sessions write files of one primary folder at the same time.
        command = [sys.executable, str(SCRIPT)]
        runs = [(f"r{k}", "race-a" if k % 2 else "race-b", linked if k % 3 == 0 else repo) for k in range(10)]
        procs = [subprocess.Popen([*command, "--session", session, "--use", name], cwd=cwd,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                 for session, name, cwd in runs]
        outputs = [proc.communicate(timeout=60) for proc in procs]
        problems = [f"{session}: exit {proc.returncode}, {err.strip()[-200:]}"
                    for (session, _, _), proc, (_, err) in zip(runs, procs, outputs) if proc.returncode != 0]
        assert not problems, f"{len(problems)} of 10 parallel --use calls failed, the first: {problems[0]}"
        for (session, name, cwd), (out, _) in zip(runs, outputs):
            folder = root.with_name(f"{root.name}-{name}")
            tree = "own" if cwd == linked else "shared"
            assert out.splitlines()[:1] == [str(folder)], f"{session} prints {out!r}, not {folder}"
            assert record(session).read_text().splitlines() == [name, f"tree: {tree}"], \
                f"the record of {session} is not its name and 'tree: {tree}': {record(session).read_text()!r}"
            assert state_dir(repo, session) == folder, f"{session} gives {state_dir(repo, session)}"
        for name in ("race-a", "race-b"):
            info = json.loads((root.with_name(f"{root.name}-{name}") / "instance.json").read_text())
            assert info["name"] == name and "tree" not in info, f"instance.json of {name}: {info}"

    failed = run_cases("binc_state", (review_case, record_case, own_tree_case, helpers_case, primary_case,
                                      inside_state_case, second_session_case, tree_update_case, switch_case,
                                      back_to_primary_case, refusal_case, env_session_case, session_tree_case,
                                      cli_case, concurrent_case))
    os.environ.pop("BINC_SESSION", None)
    return failed


def stray_folder_case(base: Path, repo: Path, root: Path) -> None:
    """A folder outside git, in a session whose ledger is in another project, gives that project.

    BINC_HOME is base/home. root is the primary state folder of repo, and
    root-review is its secondary instance from instance_cases.
    """
    from binc_state import project_dir, stray_project
    home = base / "home"
    stray = base / "stray"
    stray.mkdir()
    own = project_dir(stray)
    review = root.with_name(root.name + "-review")
    for folder, session in ((root, "s7"), (review, "s12"), (own, "s9")):
        (folder / "ledger").mkdir(parents=True, exist_ok=True)
        (folder / "ledger" / f"{session}.jsonl").write_text(json.dumps({"event": "SessionStart"}) + "\n")

    def gives(path: Path, session: str | None) -> Path | None:
        got = stray_project(path, session)
        return None if got is None else Path(got).resolve()

    def check(label: str) -> None:
        assert gives(stray, "s7") == root.resolve(), \
            f"{label}: stray_project(<stray>, 's7') gives {gives(stray, 's7')}, not {root}, which holds ledger/s7.jsonl"
        assert gives(stray, "s12") == root.resolve(), \
            f"{label}: stray_project(<stray>, 's12') gives {gives(stray, 's12')}, not the primary {root} of " \
            f"{review}, which holds ledger/s12.jsonl"
        for path, session, why in ((repo / "sub", "s7", "a path inside git"),
                                   (repo / "sub", "s9", "a path inside git, in a session of another project"),
                                   (root / "personnel", "s7", "a path inside BINC_HOME"),
                                   (stray, "s8", "a session with no ledger"),
                                   (stray, None, "no session"),
                                   (stray, "s9", "a session whose ledger is in the project of the path")):
            got = stray_project(path, session)
            assert got is None, f"{label}: stray_project({path}, {session!r}) gives {got}, not None for {why}"

    check(f"with BINC_HOME {home}")
    link = base / "stray-link"
    link.symlink_to(home, target_is_directory=True)
    os.environ["BINC_HOME"] = str(link)
    try:
        check(f"with BINC_HOME through the link {link}")
    finally:
        os.environ["BINC_HOME"] = str(home)

    binc = Path(__file__).resolve().parents[1] / "tools" / "binc"

    def run(session: str) -> subprocess.CompletedProcess:
        return subprocess.run(["python3", str(binc), "state"], cwd=stray, capture_output=True, text=True,
                              env={**os.environ, "BINC_HOME": str(home), "BINC_SESSION": session}, timeout=60)

    stopped, allowed = run("s7"), run("s8")
    assert stopped.returncode == 1, \
        f"binc state in <stray> with BINC_SESSION s7 exits {stopped.returncode}, not 1: {stopped.stderr.strip()[-300:]}"
    assert str(root) in stopped.stderr, \
        f"binc state in <stray> with BINC_SESSION s7 does not name {root} on stderr: {stopped.stderr.strip()[-300:]!r}"
    assert allowed.returncode == 0, \
        f"binc state in <stray> with BINC_SESSION s8 exits {allowed.returncode}, not 0: {allowed.stderr.strip()[-300:]}"


def stray_own_wins_case(base: Path, repo: Path, root: Path) -> None:
    """A session whose ledger is in the own project of a stray folder, and in others, gives None."""
    from binc_state import project_dir, stray_project
    home = base / "home"
    stray = base / "stray-own"
    stray.mkdir(exist_ok=True)
    own, later = project_dir(stray), home / "zz-later-000000"
    for folder in (root, own, later):
        (folder / "ledger").mkdir(parents=True, exist_ok=True)
        (folder / "ledger" / "s10.jsonl").write_text(json.dumps({"event": "SessionStart"}) + "\n")

    def check(label: str) -> None:
        got = stray_project(stray, "s10")
        assert got is None, \
            f"{label}: stray_project(<stray-own>, 's10') gives {got}, not None. ledger/s10.jsonl is in its own " \
            f"project {own}, which wins over {root} and {later}"

    check(f"with BINC_HOME {home}")
    link = base / "stray-own-link"
    link.symlink_to(home, target_is_directory=True)
    os.environ["BINC_HOME"] = str(link)
    try:
        check(f"with BINC_HOME through the link {link}")
    finally:
        os.environ["BINC_HOME"] = str(home)


def stray_help_case(base: Path, repo: Path, root: Path) -> None:
    """In a stray folder, binc with no command or an unknown command prints the help and exits 2."""
    home = base / "home"
    stray = base / "stray-help"
    stray.mkdir(exist_ok=True)
    (root / "ledger").mkdir(parents=True, exist_ok=True)
    (root / "ledger" / "s13.jsonl").write_text(json.dumps({"event": "SessionStart"}) + "\n")
    binc = Path(__file__).resolve().parents[1] / "tools" / "binc"

    def run(*args: str) -> subprocess.CompletedProcess:
        return subprocess.run(["python3", str(binc), *args], cwd=stray, capture_output=True, text=True,
                              env={**os.environ, "BINC_HOME": str(home), "BINC_SESSION": "s13"}, timeout=60)

    for args, why in (((), "with no command"), (("no-such-command",), "with an unknown command")):
        out = run(*args)
        assert out.returncode == 2 and "Commands:" in out.stderr and "not in a git repository" not in out.stderr, \
            f"binc {why} in <stray-help> with BINC_SESSION s13 exits {out.returncode}, not 2 with the help and " \
            f"no refusal: {out.stderr.strip()[-300:]!r}"
    stopped = run("state")
    assert stopped.returncode == 1 and str(root) in stopped.stderr, \
        f"binc state in <stray-help> with BINC_SESSION s13 exits {stopped.returncode}, not 1 with {root} on " \
        f"stderr: {stopped.stderr.strip()[-300:]!r}"


def config_dir_case(base: Path, repo: Path, root: Path) -> None:
    """claude_config_dir gives CLAUDE_CONFIG_DIR, or else ~/.claude, and find_skill looks there."""
    import binc_state

    claude_config_dir = vars(binc_state).get("claude_config_dir")
    assert callable(claude_config_dir), "binc_state.py has no function claude_config_dir"
    config, home = base / "config-dir-case", base / "config-dir-home"
    skills = {folder: folder / "skills" / "staged-plan" for folder in (config, home / ".claude")}
    for skill in skills.values():
        skill.mkdir(parents=True)
        (skill / "SKILL.md").write_text("x")
    saved = {key: os.environ.get(key) for key in ("CLAUDE_CONFIG_DIR", "HOME")}
    os.environ["HOME"] = str(home)
    try:
        for value, folder in ((str(config), config), (None, home / ".claude"), ("", home / ".claude")):
            if value is None:
                os.environ.pop("CLAUDE_CONFIG_DIR", None)
            else:
                os.environ["CLAUDE_CONFIG_DIR"] = value
            found, skill = claude_config_dir(), find_skill("staged-plan", base / "no-repo")
            assert found == folder and skill == skills[folder], \
                f"with CLAUDE_CONFIG_DIR {value!r} and HOME {home}, claude_config_dir gives {found}, and " \
                f"find_skill gives {skill}, not {folder} and {skills[folder]}"
    finally:
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def changed_paths_case(base: Path, repo: Path, root: Path) -> None:
    """changed_paths gives each changed path of a tree one time, and both paths of a rename.

    The tree has a changed file, an untracked file with a space in its name, a rename in the index, and a rename
    in the worktree after git add -N. An untracked file at the old path of the index rename gives that path two
    times in git status.
    """
    import binc_state

    changed_paths = vars(binc_state).get("changed_paths")
    assert callable(changed_paths), "binc_state.py has no function changed_paths"
    tree = case_init(base / "changed-paths")
    case_git(tree, "config", "status.renames", "true")
    case_commit(tree, "Base", {"a.txt": "a\n", "b.txt": "one\ntwo\nthree\nfour\n",
                               "c.txt": "five\nsix\nseven\neight\n"})
    assert changed_paths(tree) == [], f"changed_paths of a clean tree gives {changed_paths(tree)}, not []"
    (tree / "a.txt").write_text("a\nmore\n")
    case_git(tree, "mv", "b.txt", "b2.txt")
    (tree / "b.txt").write_text("new\n")
    (tree / "c.txt").rename(tree / "c2.txt")
    case_git(tree, "add", "-N", "c2.txt")
    (tree / "new").mkdir()
    (tree / "new" / "sp ace.txt").write_text("u\n")
    status = case_git(tree, "status", "--porcelain=v1", "-uall").splitlines()
    assert "R  b.txt -> b2.txt" in status and " R c.txt -> c2.txt" in status, \
        f"the fixture has no rename in the index and in the worktree: {status}"
    got = changed_paths(tree)
    expected = ["a.txt", "b2.txt", "b.txt", "c2.txt", "c.txt", "new/sp ace.txt"]
    assert isinstance(got, list) and all(isinstance(path, str) for path in got), \
        f"changed_paths does not give a list of str: {got!r}"
    assert sorted(got) == sorted(expected) and len(got) == len(expected), \
        f"changed_paths gives {got}, not each of {expected} one time. git status: {status}"


def write_whole_failure_case(base: Path, repo: Path, root: Path) -> None:
    """write_whole leaves no temporary file when the write or the rename into place fails.

    The error goes to the caller, and the file at the path keeps its old text.
    """
    from binc_state import write_whole

    folder = base / "write-whole"
    folder.mkdir()
    target = folder / "map.json"
    write_whole(target, "old\n")
    assert sorted(os.listdir(folder)) == ["map.json"] and target.read_text() == "old\n", \
        f"a write_whole that succeeds leaves {sorted(os.listdir(folder))}, or writes {target.read_text()!r}"

    blocked = folder / "blocked"
    (blocked / "inside").mkdir(parents=True)
    try:
        write_whole(blocked, "new\n")
    except OSError:
        pass
    else:
        raise AssertionError(f"write_whole to {blocked}, a folder that is not empty, raises no OSError")
    left = sorted(os.listdir(folder))
    assert left == ["blocked", "map.json"], \
        f"a write_whole whose rename into place fails leaves the files {left}, not only blocked and map.json"
    assert os.listdir(blocked) == ["inside"], f"the failed rename changed the folder blocked: {os.listdir(blocked)}"

    try:
        write_whole(target, "bad \udc80 text\n")
    except Exception:  # noqa: BLE001  # the encoder of write_text refuses the lone surrogate
        pass
    else:
        raise AssertionError("write_whole of a text that cannot be encoded raises no error")
    left = sorted(os.listdir(folder))
    assert left == ["blocked", "map.json"] and target.read_text() == "old\n", \
        f"a write_whole whose write fails leaves the files {left}, not only blocked and map.json, or changes " \
        f"map.json to {target.read_text()!r}"


def selftest() -> None:
    with tempfile.TemporaryDirectory() as temp:
        base = Path(temp).resolve()
        repo = base / "demo"
        (repo / "sub" / "deeper").mkdir(parents=True)
        case_init(repo)
        case_commit(repo, "x", {})
        case_git(repo, "worktree", "add", "-q", str(base / "demo-linked"))
        os.environ["BINC_HOME"] = str(base / "home")
        root = state_dir(repo)
        assert root.parent == base / "home", root
        assert root.name.startswith("demo-") and len(root.name) == len("demo-") + 6, root
        assert state_dir(repo / "sub" / "deeper") == root, "a subfolder gives another folder"
        assert state_dir(base / "demo-linked") == root, "a linked worktree gives another folder"
        state_folder_case(base, root)
        failed = instance_cases(base, repo, root)
        failed += run_cases("binc_state", (stray_folder_case, stray_own_wins_case, stray_help_case, config_dir_case,
                                           changed_paths_case, write_whole_failure_case),
                            base, repo, root)
        os.environ["BINC_HOME"] = str(base / "other")
        assert state_dir(repo).parent == base / "other", "BINC_HOME does not move the folder"

        config = base / "config"
        synced = config / "plugins" / "synced" / "acct" / "debugging~g2" / "skills" / "debugging"
        synced.mkdir(parents=True)
        (synced / "SKILL.md").write_text("x")
        os.environ["CLAUDE_CONFIG_DIR"] = str(config)
        assert find_skill("debugging", base / "no-repo") == synced, "a synced skill was not found"
        assert find_skill("staged-plan", base / "no-repo") is None, "a missing skill was found"
    end_selftest("binc_state", failed)


if __name__ == "__main__":
    selftest()
