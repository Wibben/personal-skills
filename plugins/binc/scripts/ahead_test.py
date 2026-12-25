#!/usr/bin/env python3
"""Self-test of ahead.py, which `binc ahead --selftest` runs."""

from __future__ import annotations

import contextlib
import io
import os
import re
import runpy
import subprocess
import sys
import tempfile
import unicodedata
from collections.abc import Iterator
from pathlib import Path
from unittest import mock

from test_support import CASE_TIMEOUT, case_commit, case_git, case_probe, case_refusal, case_show, case_tool_env

# Each case makes its own git repository and its own BINC_HOME in a temporary folder, and runs ahead.py as a
# command, so the cases do not depend on how the code is split. One case runs ahead.py in this process, so that
# git merge-file can fail. No case reads or changes the project repository or a real state folder.

CASE_SCRIPT = Path(__file__).resolve().with_name("ahead.py")
CASE_TOOL = Path(__file__).resolve().parents[1] / "tools" / "binc"
CASE_NAME = "Ahead Tester"
CASE_EMAIL = "ahead@example.com"
CASE_PLAN_NAME = "demo_plan.md"
CASE_SUMMARY = re.compile(r"ahead: landed (\d+) files?, merged (\d+), (\d+) conflicts?")
CASE_PATH_LINE = re.compile(r"(landed|merged|conflict): (.+)")
# Ten lines, so that changes on lines 1, 4, and 9 merge with no conflict.
CASE_LINES = "".join(f"line {k}\n" for k in range(1, 11))
# The same for a text that is not UTF-8: Latin-1 bytes, and no NUL byte, so git merges it as text.
CASE_LATIN = b"caf\xe9 1\n" + b"".join(b"line %d\n" % k for k in range(2, 11))


def case_edit(text: str, changes: dict[int, str]) -> str:
    """Return text with line k, from 1, replaced by changes[k] for each k."""
    lines = text.splitlines(keepends=True)
    for k, line in changes.items():
        lines[k - 1] = line + "\n"
    return "".join(lines)


def case_repo(folder: Path, files: dict[str, str | bytes]) -> Path:
    """Make the main tree <folder>/main with HEAD on main, and the commit Base with files."""
    repo = folder / "main"
    repo.mkdir(parents=True)
    case_git(repo, "init", "-q")
    case_git(repo, "symbolic-ref", "HEAD", "refs/heads/main")
    case_git(repo, "config", "user.name", CASE_NAME)
    case_git(repo, "config", "user.email", CASE_EMAIL)
    case_commit(repo, "Base", {"README.md": "start\n", **files})
    return repo


def case_plan(folder: Path, name: str = CASE_PLAN_NAME) -> Path:
    """Write a plan file <folder>/<name>, which is outside the main tree, and return its path."""
    plan = folder / name
    plan.write_text("# demo: a plan\n\n### Stage 2 — Tests\n\n### Stage 3 — More tests\n")
    return plan


def case_run(folder: Path, *args: str, cwd: Path | None = None, tool: bool = False) -> subprocess.CompletedProcess:
    """Run ahead.py with args, in cwd or else in folder, which is not in a repository. With tool, run binc ahead."""
    if tool:
        command = [sys.executable, "-I", str(CASE_TOOL), "ahead", *args]
    else:
        assert CASE_SCRIPT.is_file(), f"{CASE_SCRIPT} does not exist, so the command `ahead {args[0]}` is missing"
        command = [sys.executable, str(CASE_SCRIPT), *args]
    result = subprocess.run(command, cwd=cwd or folder, capture_output=True, text=True, timeout=CASE_TIMEOUT,
                            env=case_tool_env(folder))
    assert f"invalid choice: '{args[0]}'" not in result.stderr, f"ahead has no command {args[0]}: {case_show(result)}"
    return result


def case_tree(repo: Path, stage: str | int) -> Path:
    """Return the ahead worktree of stage: binc/qc/binc-demo-ahead-<stage>/worktree in the common git folder."""
    common = case_git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir")
    return Path(common).resolve() / "binc" / "qc" / f"binc-demo-ahead-{stage}" / "worktree"


def case_worktrees(repo: Path) -> dict[Path, list[str]]:
    """Return the lines of each entry of git worktree list --porcelain, by the resolved path of the worktree."""
    entries = {}
    for block in case_git(repo, "worktree", "list", "--porcelain").split("\n\n"):
        lines = block.splitlines()
        if lines and lines[0].startswith("worktree "):
            entries[Path(lines[0].split(" ", 1)[1]).resolve()] = lines
    return entries


def case_refs(repo: Path) -> str:
    return case_git(repo, "for-each-ref", "--format=%(refname) %(objectname)")


def case_files(tree: Path) -> dict[str, bytes]:
    """Return the bytes of each file under tree, by its path relative to tree in NFC form, with no file of .git."""
    files = {}
    for path in sorted(tree.rglob("*")) if tree.is_dir() else []:
        relative = path.relative_to(tree)
        if relative.parts[0] != ".git" and path.is_file():
            files[unicodedata.normalize("NFC", relative.as_posix())] = path.read_bytes()
    return files


def case_main(repo: Path) -> tuple[str, str, str]:
    """Return HEAD, the branch of HEAD or an empty text, and the status of the main tree."""
    return (case_git(repo, "rev-parse", "HEAD"), case_probe(repo, "symbolic-ref", "-q", "HEAD"),
            case_git(repo, "status", "--porcelain"))


def case_started(folder: Path, repo: Path, stage: int, cwd: Path | None = None) -> Path:
    """Run start of stage, and assert that it made the detached ahead worktree at HEAD and printed its path last.

    Without cwd, the run gives --repo and runs in folder. With cwd, it gives no --repo and runs in cwd.
    The start must change no ref and no state of the main tree.

    Returns:
        The ahead worktree.
    """
    before, refs = case_main(repo), case_refs(repo)
    result = case_run(folder, "start", *([] if cwd else ["--repo", str(repo)]), str(folder / CASE_PLAN_NAME),
                      str(stage), cwd=cwd)
    tree = case_tree(repo, stage)
    assert result.returncode == 0, f"start {stage} does not exit 0: {case_show(result)}"
    lines = result.stdout.splitlines()
    assert lines and ((cwd or folder) / lines[-1].strip()).resolve() == tree, \
        f"the last line of the stdout of start {stage} is not the ahead worktree {tree}: {case_show(result)}"
    entry = case_worktrees(repo).get(tree)
    assert entry is not None, f"start {stage} made no worktree {tree}: {case_git(repo, 'worktree', 'list')}"
    assert "detached" in entry, f"the ahead worktree {tree} is not detached, git lists {entry}"
    state = (case_git(tree, "rev-parse", "HEAD"), case_git(tree, "status", "--porcelain"))
    assert state == (before[0], ""), \
        f"the ahead worktree has (HEAD, status) {state}, expected ({before[0]!r}, '') with no change"
    assert case_refs(repo) == refs, f"start {stage} changed the refs from {refs!r} to {case_refs(repo)!r}"
    assert case_main(repo) == before, f"start {stage} changed the main tree from {before} to {case_main(repo)}"
    return tree


def case_land(folder: Path, repo: Path, stage: int | str, out: Path, plan: str = CASE_PLAN_NAME,
              cwd: Path | None = None, tool: bool = False) -> subprocess.CompletedProcess:
    """Run land of stage with --out out. Without cwd, the run gives --repo and runs in folder."""
    return case_run(folder, "land", *([] if cwd else ["--repo", str(repo)]), "--out", str(out), str(folder / plan),
                    str(stage), cwd=cwd, tool=tool)


def case_landing(result: subprocess.CompletedProcess, expected: dict[str, str], what: str) -> None:
    """Assert the exit status, one result line for each path of expected, and the last line with the counts.

    expected gives the result of each path: landed, merged, or conflict. land exits 1 when a conflict exists.
    """
    code = 1 if "conflict" in expected.values() else 0
    assert result.returncode == code and "Traceback" not in result.stderr, \
        f"{what}: land does not exit {code} with no traceback: {case_show(result)}"
    found: dict[str, list[str]] = {}
    for line in result.stdout.splitlines():
        match = CASE_PATH_LINE.fullmatch(line)
        if match:
            found.setdefault(unicodedata.normalize("NFC", match[2]), []).append(match[1])
    assert found == {path: [kind] for path, kind in expected.items()}, \
        f"{what}: land printed the results {found}, expected one line for each path of {expected}: " \
        f"{case_show(result)}"
    counts = tuple(str(list(expected.values()).count(kind)) for kind in ("landed", "merged", "conflict"))
    lines = result.stdout.splitlines()
    match = CASE_SUMMARY.fullmatch(lines[-1]) if lines else None
    assert match is not None and match.groups() == counts, \
        f"{what}: the last line of stdout is not 'ahead: landed {counts[0]} files, merged {counts[1]}, " \
        f"{counts[2]} conflicts': {case_show(result)}"


def case_gone(repo: Path, tree: Path, what: str) -> None:
    """Assert that the ahead worktree is no worktree of repo, and that its folder does not exist."""
    assert tree not in case_worktrees(repo), f"{what}: land did not remove the ahead worktree {tree} from git"
    assert not tree.exists(), f"{what}: land left the folder of the ahead worktree {tree}"


def case_write(tree: Path, files: dict[str, str | bytes | None]) -> None:
    """Write each file with its text or bytes, and delete each file with None. Commit nothing."""
    for name, content in files.items():
        path = tree / name
        if content is None:
            path.unlink()
        elif isinstance(content, bytes):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content)


def case_expect(files: dict[str, bytes], changes: dict[str, str | bytes | None]) -> dict[str, bytes]:
    """Return files with each change: text or bytes for a new content, None for a deleted file."""
    result = dict(files)
    for name, content in changes.items():
        if content is None:
            result.pop(name, None)
        else:
            result[name] = content.encode() if isinstance(content, str) else content
    return result


def case_snapshot(repo: Path, trees: tuple[Path, ...] = ()) -> dict[str, object]:
    """Return the state of the main tree, its files, the refs, the worktrees, the shift folders, and each tree."""
    common = Path(case_git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir")).resolve()
    shifts = common / "binc" / "qc"
    snapshot: dict[str, object] = {
        "the main tree": case_main(repo), "the files of the main tree": case_files(repo), "the refs": case_refs(repo),
        "the worktrees": case_git(repo, "worktree", "list", "--porcelain"),
        f"the entries of {shifts}": sorted(str(path.relative_to(shifts)) for path in shifts.rglob("*")
                                           if ".git" not in path.relative_to(shifts).parts[2:3])
        if shifts.is_dir() else []}
    snapshot.update({f"the files of {tree}": case_files(tree) for tree in trees})
    return snapshot


def case_refused(folder: Path, repo: Path, args: list[str], what: str, pattern: str,
                 trees: tuple[Path, ...] = ()) -> None:
    """Assert that ahead with args exits 1 with one line 'ahead: <reason>' on stderr, and changes nothing.

    pattern must find the reason in that line. trees are ahead worktrees that must stay as they are.
    """
    before = case_snapshot(repo, trees)
    result = case_run(folder, *args)
    case_refusal(result, "ahead", pattern, what)
    lines = [line for line in result.stderr.splitlines() if line.startswith("ahead: ")]
    assert len(lines) == 1 and re.search(pattern, lines[0]), \
        f"{what}: stderr does not hold exactly one line 'ahead: <reason>' that {pattern!r} finds: {case_show(result)}"
    after = case_snapshot(repo, trees)
    changed = [f"{key} was {before[key]!r} and is {after[key]!r}" for key in before if before[key] != after[key]]
    assert not changed, f"{what}: the refusal changed {'; '.join(changed)}"


@contextlib.contextmanager
def case_environ(folder: Path) -> Iterator[None]:
    """Give this process the environment of case_run, and restore the old environment at the end."""
    old, new = dict(os.environ), case_tool_env(folder)
    os.environ.clear()
    os.environ.update(new)
    try:
        yield
    finally:
        os.environ.clear()
        os.environ.update(old)


def start_test(folder: Path) -> None:
    repo = case_repo(folder, {"lib.py": "def f():\n    return 1\n"})
    case_git(repo, "checkout", "-q", "-b", "work")
    head = case_commit(repo, "Work 1", {"work.txt": "work\n"})
    case_plan(folder)
    two = case_started(folder, repo, 2)
    assert case_main(repo) == (head, "refs/heads/work", ""), \
        f"after start 2, the main tree is {case_main(repo)}, expected HEAD {head} on work with no change"
    # The ahead worktree of another stage is a tree of its own, and the start of stage 3 keeps the tree of stage 2.
    three = case_started(folder, repo, 3, cwd=repo)
    assert three != two and two in case_worktrees(repo), \
        f"start 3 did not keep the ahead worktree of stage 2 {two} next to its own {three}"
    assert case_files(two) == case_files(repo), "the ahead worktree of stage 2 does not hold the files of HEAD"


def start_refusal_test(folder: Path) -> None:
    for kind, name in (("changed", "README.md"), ("untracked", "new_test.py")):
        sub = folder / kind
        sub.mkdir()
        repo = case_repo(sub, {})
        case_plan(sub)
        (repo / name).write_text("changed\n")
        case_refused(sub, repo, ["start", "--repo", str(repo), str(sub / CASE_PLAN_NAME), "2"],
                     f"the {kind} file {name} in the main tree", r"uncommitted")
    sub = folder / "name"
    sub.mkdir()
    repo = case_repo(sub, {})
    case_plan(sub, "demo.md")
    case_refused(sub, repo, ["start", "--repo", str(repo), str(sub / "demo.md"), "2"],
                 "a plan whose name does not end with _plan.md", r"_plan\.md")
    case_plan(sub)
    for stage in ("two", "2b"):
        case_refused(sub, repo, ["start", "--repo", str(repo), str(sub / CASE_PLAN_NAME), stage],
                     f"the stage {stage}, which is no number", r"(?i)\b(?:number|integer|digits?)\b")
    tree = case_started(sub, repo, 2)
    case_write(tree, {"tests/new_test.py": "new\n"})
    case_refused(sub, repo, ["start", "--repo", str(repo), str(sub / CASE_PLAN_NAME), "2"],
                 "a second start of stage 2, whose ahead worktree holds a new test", r"(?i)exists|already",
                 trees=(tree,))


def land_landed_test(folder: Path) -> None:
    repo = case_repo(folder, {"lib.py": "def f():\n    return 1\n", "tests/old_test.py": "old\n",
                              "same.txt": "base\n"})
    case_plan(folder)
    tree = case_started(folder, repo, 2)
    head = case_commit(repo, "QC edits", {"lib.py": "def f():\n    return 2\n", "same.txt": "both\n",
                                          "shared_new.txt": "shared\n"})
    theirs: dict[str, str | bytes | None] = {
        "tests/new/deep_test.py": "deep\n", "notes dir/t\u00e9st file.txt": "noted\n",
        "fixture.bin": b"\x89PNG\r\n\x1a\n\x00\xff\xfe\x01", "tests/old_test.py": "old\nnew case\n",
        "same.txt": "both\n", "shared_new.txt": "shared\n"}
    case_write(tree, theirs)
    before, refs, out = case_files(repo), case_refs(repo), folder / "out"
    what = "new files, a file in a new folder, a name with a space and an accent, a binary file, " \
           "a file that the main tree did not change, and two files that the main tree holds with the same bytes"
    result = case_land(folder, repo, 2, out)
    case_landing(result, {unicodedata.normalize("NFC", name): "landed" for name in theirs}, what)
    expected = case_expect(before, theirs)
    after = case_files(repo)
    assert after == expected, \
        f"{what}: the main tree holds {after}, expected {expected}, with lib.py of the main tree kept"
    assert case_files(out) == {}, f"{what}: land wrote {sorted(case_files(out))} to --out with no conflict"
    assert case_git(repo, "rev-parse", "HEAD") == head and case_refs(repo) == refs, \
        f"{what}: land made a commit or changed a ref"
    case_gone(repo, tree, what)


def land_merged_test(folder: Path) -> None:
    repo = case_repo(folder, {"story.txt": CASE_LINES, "latin.txt": CASE_LATIN})
    case_plan(folder)
    tree = case_started(folder, repo, 2)
    theirs: dict[str, str | bytes | None] = {
        "story.txt": case_edit(CASE_LINES, {9: "line 9 test"}),
        "latin.txt": CASE_LATIN.replace(b"line 10\n", b"line 10 th\xe9\n"),
        "tests/a_test.py": "a\n"}
    case_write(tree, theirs)
    # The QC shift amends the stage commit, and step 1 of the next stage leaves a change that is not committed.
    case_write(repo, {"story.txt": case_edit(CASE_LINES, {1: "line 1 qc"}),
                      "latin.txt": CASE_LATIN.replace(b"caf\xe9 1\n", b"CAF\xc9 1\n")})
    case_git(repo, "commit", "-q", "-a", "--amend", "--no-edit")
    case_write(repo, {"story.txt": case_edit(CASE_LINES, {1: "line 1 qc", 4: "line 4 work"})})
    what = "two files that the main tree and the ahead worktree changed on other lines, one not in UTF-8"
    result = case_land(folder, repo, 2, folder / "out")
    case_landing(result, {"story.txt": "merged", "latin.txt": "merged", "tests/a_test.py": "landed"}, what)
    merged = {"story.txt": case_edit(CASE_LINES, {1: "line 1 qc", 4: "line 4 work", 9: "line 9 test"}).encode(),
              "latin.txt": b"CAF\xc9 1\n" + b"".join(b"line %d\n" % k for k in range(2, 10)) + b"line 10 th\xe9\n",
              "tests/a_test.py": b"a\n"}
    after = case_files(repo)
    wrong = {name: after.get(name) for name in merged if after.get(name) != merged[name]}
    assert not wrong, f"{what}: the main tree holds {wrong}, expected {merged}: the base of a merge is the file " \
                      "at HEAD of the ahead worktree, and ours is the file in the main tree"
    case_gone(repo, tree, what)


def land_conflict_test(folder: Path) -> None:
    clash = "a\nb\nc\nd\ne\nf\ng\nh\ni\n"
    repo = case_repo(folder, {"gone.txt": "gone\n", "clash.txt": clash, "data/image.bin": b"\x00base\n",
                              "dropped.txt": "dropped\n"})
    case_plan(folder)
    tree = case_started(folder, repo, 2)
    case_commit(repo, "QC edits", {"clash.txt": case_edit(clash, {2: "b main", 8: "h main"}),
                                   "data/image.bin": b"\x00ours\n", "taken.txt": "ours\n", "dropped.txt": None})
    theirs: dict[str, str | bytes | None] = {
        "gone.txt": None, "clash.txt": case_edit(clash, {2: "b test", 8: "h test"}),
        "data/image.bin": b"\x00theirs\n", "taken.txt": "theirs\n", "dropped.txt": "dropped\nmore\n",
        "tests/fresh_test.py": "fresh\n"}
    case_write(tree, theirs)
    before, out = case_files(repo), folder / "out" / "conflicts"
    what = "a deleted file, a merge with two conflicts, a binary merge, a new file that the main tree holds with " \
           "other bytes, and a changed file that the main tree deleted"
    result = case_land(folder, repo, 2, out)
    case_landing(result, {"gone.txt": "conflict", "clash.txt": "conflict", "data/image.bin": "conflict",
                          "taken.txt": "conflict", "dropped.txt": "conflict", "tests/fresh_test.py": "landed"}, what)
    expected = case_expect(before, {"tests/fresh_test.py": "fresh\n"})
    after = case_files(repo)
    assert after == expected, f"{what}: the main tree holds {after}, expected {expected}: a conflict changes no " \
                              "file of the main tree, and land never deletes one"
    copies = case_expect({}, {name: theirs[name] for name in ("clash.txt", "data/image.bin", "taken.txt",
                                                              "dropped.txt")})
    assert case_files(out) == copies, f"{what}: --out holds {case_files(out)}, expected the copies of theirs " \
                                      f"{copies}, and no copy of the deleted gone.txt"
    case_gone(repo, tree, what)


def land_rename_test(folder: Path) -> None:
    repo = case_repo(folder, {"tests/old_name_test.py": "x\n"})
    case_plan(folder)
    tree = case_started(folder, repo, 2)
    case_git(tree, "mv", "tests/old_name_test.py", "tests/new_name_test.py")
    case_write(tree, {"README.md": "start\nmore\n"})
    case_git(tree, "add", "README.md")
    before, out = case_files(repo), folder / "out"
    what = "a rename and a change that the Toolmaker staged"
    result = case_land(folder, repo, 2, out)
    case_landing(result, {"tests/old_name_test.py": "conflict", "tests/new_name_test.py": "landed",
                          "README.md": "landed"}, what)
    expected = case_expect(before, {"tests/new_name_test.py": "x\n", "README.md": "start\nmore\n"})
    assert case_files(repo) == expected, f"{what}: the main tree holds {case_files(repo)}, expected {expected}"
    assert case_files(out) == {}, f"{what}: --out holds {case_files(out)}, expected no copy of a deleted file"
    case_gone(repo, tree, what)


def land_empty_test(folder: Path) -> None:
    repo = case_repo(folder, {"lib.py": "x = 1\n"})
    case_plan(folder)
    for start in ("the first start", "a new start after the land"):
        tree = case_started(folder, repo, 2)
        before = case_snapshot(repo)
        what = f"an ahead worktree with no change, after {start}"
        result = case_land(folder, repo, 2, folder / "out")
        case_landing(result, {}, what)
        case_gone(repo, tree, what)
        after = case_snapshot(repo)
        changed = [key for key in ("the main tree", "the files of the main tree", "the refs")
                   if before[key] != after[key]]
        assert not changed, f"{what}: land changed {', '.join(changed)}"


def land_refusal_test(folder: Path) -> None:
    sub = folder / "none"
    sub.mkdir()
    repo = case_repo(sub, {})
    case_plan(sub)
    case_refused(sub, repo, ["land", "--repo", str(repo), "--out", str(sub / "out"), str(sub / CASE_PLAN_NAME), "2"],
                 "a land with no ahead worktree", r"(?i)worktree")
    sub = folder / "other"
    sub.mkdir()
    repo = case_repo(sub, {})
    case_plan(sub)
    case_plan(sub, "other_plan.md")
    two = case_started(sub, repo, 2)
    case_write(two, {"tests/kept_test.py": "kept\n"})
    for plan, stage, what in ((CASE_PLAN_NAME, "3", "a land of stage 3 when only stage 2 has an ahead worktree"),
                              ("other_plan.md", "2", "a land of stage 2 of another plan")):
        case_refused(sub, repo, ["land", "--repo", str(repo), "--out", str(sub / "out"), str(sub / plan), stage],
                     what, r"(?i)worktree", trees=(two,))
    three = case_started(sub, repo, 3)
    what = "a land of stage 3 next to the ahead worktree of stage 2"
    case_landing(case_land(sub, repo, 3, sub / "out"), {}, what)
    case_gone(repo, three, what)
    assert two in case_worktrees(repo) and case_files(two).get("tests/kept_test.py") == b"kept\n", \
        f"{what}: land removed or changed the ahead worktree of stage 2 {two}"


def land_before_write_test(folder: Path) -> None:
    repo = case_repo(folder, {"a.txt": "a\n", "b.txt": CASE_LINES, "c.txt": "c\n"})
    case_plan(folder)
    tree = case_started(folder, repo, 2)
    case_commit(repo, "QC edits", {"b.txt": case_edit(CASE_LINES, {1: "line 1 qc"})})
    theirs: dict[str, str | bytes | None] = {"a.txt": "a test\n", "b.txt": case_edit(CASE_LINES, {9: "line 9 test"}),
                                             "c.txt": "c test\n"}
    case_write(tree, theirs)
    before, tree_files, out = case_files(repo), case_files(tree), folder / "out"
    what = "a git merge-file for b.txt that raises FileNotFoundError, with a.txt and c.txt to land around it"
    calls: list[str] = []
    popen = subprocess.Popen

    class Popen(popen):  # type: ignore[misc, valid-type]
        def __init__(self, args: object, *rest: object, **kwargs: object) -> None:
            text = " ".join(map(str, args)) if isinstance(args, (list, tuple)) else str(args)
            if re.search(r"\bmerge-file\b", text):
                calls.append(text)
                raise FileNotFoundError(2, "No such file or directory", "git")
            super().__init__(args, *rest, **kwargs)

    assert CASE_SCRIPT.is_file(), f"{CASE_SCRIPT} does not exist, so the command `ahead land` is missing"
    argv = [str(CASE_SCRIPT), "land", "--repo", str(repo), "--out", str(out), str(folder / CASE_PLAN_NAME), "2"]
    stdout, error = io.StringIO(), None
    with case_environ(folder), mock.patch.object(sys, "argv", argv), mock.patch.object(subprocess, "Popen", Popen), \
            mock.patch.object(sys, "path", [str(CASE_SCRIPT.parent), *sys.path]), contextlib.redirect_stdout(stdout), \
            contextlib.redirect_stderr(io.StringIO()):
        try:
            runpy.run_path(str(CASE_SCRIPT), run_name="__main__")
        except BaseException as caught:  # noqa: BLE001  # the case checks the state after each error
            error = caught
    assert calls, f"{what}: land ran no git merge-file, so b.txt got no three-way merge: stdout {stdout.getvalue()!r}"
    after = case_files(repo)
    # Either land stopped before its first write and kept the ahead worktree, or it took b.txt as a conflict.
    kept = after == before and tree in case_worktrees(repo) and case_files(tree) == tree_files
    lines = sorted(line for line in stdout.getvalue().splitlines() if CASE_PATH_LINE.fullmatch(line))
    conflict = isinstance(error, SystemExit) and error.code == 1 \
        and lines == ["conflict: b.txt", "landed: a.txt", "landed: c.txt"] \
        and after == case_expect(before, {"a.txt": "a test\n", "c.txt": "c test\n"}) \
        and case_files(out) == {"b.txt": theirs["b.txt"].encode()} and tree not in case_worktrees(repo)
    changed = sorted(name for name in set(before) | set(after) if before.get(name) != after.get(name))
    assert kept or conflict, \
        f"{what}: land ended with {error!r}, changed {changed} of the main tree, and printed {lines}. Expected no " \
        "change and the ahead worktree kept, or the whole land with b.txt as a conflict: land finds the result " \
        "of each file before it writes one file"
    # This check takes the first outcome: a refusal that names the path, before any write.
    code = error.code if isinstance(error, SystemExit) else None
    assert kept and not lines and case_files(out) == {} and isinstance(code, str) and len(code.splitlines()) == 1 \
        and re.match(r"ahead: cannot run git merge-file for b\.txt: ", code), \
        f"{what}: land ended with {error!r} and printed {lines}, expected the exit with one line 'ahead: cannot run " \
        "git merge-file for b.txt: ...', no result line, no write, and the ahead worktree kept"


def tool_test(folder: Path) -> None:
    repo = case_repo(folder, {})
    case_plan(folder)
    tree = case_tree(repo, 2)
    result = case_run(folder, "start", str(folder / CASE_PLAN_NAME), "2", cwd=repo, tool=True)
    assert result.returncode == 0 and result.stdout.splitlines()[-1:] and \
        (repo / result.stdout.splitlines()[-1].strip()).resolve() == tree, \
        f"`binc ahead start` does not exit 0 with the ahead worktree {tree} as its last line: {case_show(result)}"
    case_write(tree, {"tests/tool_test.py": "tool\n"})
    what = "`binc ahead land`"
    result = case_land(folder, repo, 2, folder / "out", cwd=repo, tool=True)
    case_landing(result, {"tests/tool_test.py": "landed"}, what)
    assert (repo / "tests" / "tool_test.py").read_bytes() == b"tool\n", f"{what} did not land tests/tool_test.py"
    case_gone(repo, tree, what)


def stage_number_test(folder: Path) -> None:
    repo = case_repo(folder, {})
    case_plan(folder)
    plan = str(folder / CASE_PLAN_NAME)
    case_refused(folder, repo, ["start", "--repo", str(repo), plan, "0"], "the stage 0",
                 r"(?i)\bpositive\b.*\bnumber\b")
    tree = case_tree(repo, 2)
    result = case_run(folder, "start", "--repo", str(repo), plan, "02")
    assert result.returncode == 0 and result.stdout.splitlines()[-1:] \
        and (folder / result.stdout.splitlines()[-1].strip()).resolve() == tree, \
        f"start 02 does not exit 0 with the ahead worktree of stage 2 {tree} as its last line: {case_show(result)}"
    case_refused(folder, repo, ["start", "--repo", str(repo), plan, "2"],
                 "a start of stage 2 after the start of stage 02", r"(?i)exists|already", trees=(tree,))
    case_write(tree, {"tests/two_test.py": "two\n"})
    what = "a land of stage 2 after the start of stage 02"
    case_landing(case_land(folder, repo, 2, folder / "out"), {"tests/two_test.py": "landed"}, what)
    case_gone(repo, tree, what)


def land_name_stage_test(folder: Path) -> None:
    repo = case_repo(folder, {})
    case_plan(folder)
    case_plan(folder, "demo.md")
    for plan, stage, what in (("demo.md", "2", "a plan whose name does not end with _plan.md"),
                              (CASE_PLAN_NAME, "0", "the stage 0"), (CASE_PLAN_NAME, "two", "the stage two"),
                              (CASE_PLAN_NAME, "2b", "the stage 2b")):
        start = case_run(folder, "start", "--repo", str(repo), str(folder / plan), stage)
        reasons = [line for line in start.stderr.splitlines() if line.startswith("ahead: ")]
        assert start.returncode == 1 and len(reasons) == 1, f"{what}: start does not refuse: {case_show(start)}"
        args = ["land", "--repo", str(repo), "--out", str(folder / "out"), str(folder / plan), stage]
        case_refused(folder, repo, args, f"{what}, land", re.escape(reasons[0]))


def land_copy_test(folder: Path) -> None:
    source = "".join(f"row {k}\n" for k in range(1, 31))
    repo = case_repo(folder, {"tests/a_test.py": source})
    case_git(repo, "config", "status.renames", "copies")
    case_plan(folder)
    tree = case_started(folder, repo, 2)
    case_write(tree, {"tests/b_test.py": source, "tests/a_test.py": source + "row 31\n"})
    case_git(tree, "add", "-A")
    status = case_git(tree, "status", "--porcelain=v1", "-uall").splitlines()
    assert "C  tests/a_test.py -> tests/b_test.py" in status, f"the fixture gives no copy entry: {status}"
    before, what = case_files(repo), "a staged copy of a staged changed file, with status.renames=copies"
    result = case_land(folder, repo, 2, folder / "out")
    case_landing(result, {"tests/a_test.py": "landed", "tests/b_test.py": "landed"}, what)
    expected = case_expect(before, {"tests/a_test.py": source + "row 31\n", "tests/b_test.py": source})
    assert case_files(repo) == expected, f"{what}: the main tree holds {case_files(repo)}, expected {expected}"
    case_gone(repo, tree, what)


def git_failure_test(folder: Path) -> None:
    repo = case_repo(folder, {})
    case_plan(folder)
    plan = str(folder / CASE_PLAN_NAME)
    stray = case_tree(repo, 2) / "stray.txt"
    stray.parent.mkdir(parents=True)
    stray.write_text("stray\n")
    case_refused(folder, repo, ["start", "--repo", str(repo), plan, "2"],
                 "a folder of the ahead worktree that is no worktree", r"^ahead: git .*\bworktree add\b.* failed: \S")
    assert stray.read_text() == "stray\n", f"the failed start changed {stray}"
    plain = folder / "plain"
    plain.mkdir()
    for args, what in ((["start", "--repo", str(plain), plan, "2"], "start"),
                       (["land", "--repo", str(plain), "--out", str(folder / "out"), plan, "2"], "land")):
        result = case_run(folder, *args)
        case_refusal(result, "ahead", r"\S", f"{what} with a --repo that is no git repository")
        assert len(result.stderr.splitlines()) == 1, \
            f"{what} with a --repo that is no git repository does not print one line on stderr: {case_show(result)}"


def land_kind_change_test(folder: Path) -> None:
    # Each direction runs in a repository of its own: a file that becomes a folder, and a folder that becomes a file.
    for kind, files, change, deleted, new in (
            ("file to folder", {"fixtures": "old\n"}, {"fixtures": None, "fixtures/one.txt": "one\n"},
             "fixtures", "fixtures/one.txt"),
            ("folder to file", {"cases/a.txt": "a\n"}, {"cases/a.txt": None, "cases": "flat\n"},
             "cases/a.txt", "cases")):
        sub = folder / kind.replace(" ", "-")
        sub.mkdir()
        repo = case_repo(sub, files)
        case_plan(sub)
        tree = case_started(sub, repo, 2)
        for name, content in change.items():
            case_write(tree, {name: content})
            if content is None and name.count("/"):
                (tree / name).parent.rmdir()
        case_write(tree, {"tests/fresh_test.py": "fresh\n"})
        # case_git strips the leading space of the first status line.
        status = case_git(tree, "status", "--porcelain=v1", "-uall").splitlines()
        assert {f"D {deleted}", f"?? {new}"} <= {line.strip() for line in status}, \
            f"{kind}: the fixture gives the status {status}"
        before, out = case_files(repo), sub / "out"
        what = f"a path that changes from a {kind} in the ahead worktree"
        result = case_land(sub, repo, 2, out)
        case_landing(result, {deleted: "conflict", new: "conflict", "tests/fresh_test.py": "landed"}, what)
        expected = case_expect(before, {"tests/fresh_test.py": "fresh\n"})
        assert case_files(repo) == expected, \
            f"{what}: the main tree holds {case_files(repo)}, expected {expected}: the main tree keeps the deleted " \
            f"{deleted}, and cannot take {new}"
        copies = {new: change[new].encode()}
        assert case_files(out) == copies, \
            f"{what}: --out holds {case_files(out)}, expected the copy {copies}, and no copy of the deleted {deleted}"
        case_gone(repo, tree, what)


def selftest() -> None:
    failed: list[str] = []
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp).resolve()
        for case in (start_test, start_refusal_test, land_landed_test, land_merged_test, land_conflict_test,
                     land_rename_test, land_empty_test, land_refusal_test, land_before_write_test, tool_test,
                     stage_number_test, land_name_stage_test, land_copy_test, git_failure_test,
                     land_kind_change_test):
            folder = root / case.__name__
            folder.mkdir()
            try:
                case(folder)
            except (Exception, SystemExit) as error:  # noqa: BLE001  # report each failing case, then fail once
                failed.append(case.__name__)
                detail = str(error) if isinstance(error, AssertionError) else f"{type(error).__name__}: {error}"
                print(f"ahead: FAIL {case.__name__}: {detail}", file=sys.stderr)
    if failed:
        sys.exit(f"ahead: selftest failed: {', '.join(failed)}")
    print("ahead: selftest passed")


if __name__ == "__main__":
    selftest()
