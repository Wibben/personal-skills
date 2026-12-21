#!/usr/bin/env python3
"""Self-test of qc_parts.py, which `binc qc parts --selftest` runs."""

from __future__ import annotations

import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts"))
from test_support import CASE_TIMEOUT, case_commit, case_env, case_git, case_refusal, case_show  # noqa: E402

# Each case makes its own git repository and its own BINC_HOME in a temporary folder, and runs qc_parts.py as a
# command in a folder that is not in a repository, so the cases do not depend on how the code is split. No case
# reads or changes the project repository or a real state folder.

CASE_SCRIPT = Path(__file__).resolve().with_name("qc_parts.py")
CASE_NAME = "QC Parts Tester"
CASE_EMAIL = "qc-parts@example.com"
CASE_HEAD = "# Scope of the case\n\nThe stage adds the files of the case.\n"

# The files of one part, and its changed lines.
Part = tuple[list[str], int]


def case_raw(tree: Path, *args: str) -> str:
    """Run git in tree, and return its stdout as it is."""
    return subprocess.run(["git", "-C", str(tree), *args], env=case_env(), capture_output=True, text=True,
                          check=True).stdout


def case_bytes(tree: Path, *args: str) -> bytes:
    """Run git in tree, and return its stdout as bytes, with no decode and no change of the line ends."""
    return subprocess.run(["git", "-C", str(tree), *args], env=case_env(), capture_output=True, check=True).stdout


def case_text(tag: str, count: int) -> str:
    """Return count lines that each name tag and their number."""
    return "".join(f"{tag} line {number}\n" for number in range(1, count + 1))


def case_repo(folder: Path, files: dict[str, str | bytes | None] | None = None) -> tuple[Path, str]:
    """Make the repository <folder>/repo with the commit Base of README.md and files, and return it and Base."""
    repo = folder / "repo"
    repo.mkdir(parents=True)
    case_git(repo, "init", "-q")
    case_git(repo, "config", "user.name", CASE_NAME)
    case_git(repo, "config", "user.email", CASE_EMAIL)
    return repo, case_commit(repo, "Base", {"README.md": "start\n", **(files or {})})


def case_sized(folder: Path, sizes: dict[str, int]) -> tuple[Path, str]:
    """Make a repository whose one commit after Base adds each file of sizes with its count of lines."""
    repo, base = case_repo(folder)
    case_commit(repo, "Add the files", {name: case_text(name, count) for name, count in sizes.items()})
    return repo, base


def case_run(folder: Path, repo: Path, base: str, out: Path | str, head: Path | str | None = None,
             ) -> subprocess.CompletedProcess:
    """Run qc_parts.py in folder, which is not in a repository. Without head, write CASE_HEAD and give that file."""
    assert CASE_SCRIPT.is_file(), f"{CASE_SCRIPT} does not exist, so the command `qc parts` is missing"
    if head is None:
        head = folder / "scope-head.md"
        head.write_text(CASE_HEAD)
    command = [sys.executable, str(CASE_SCRIPT), "--base", base, "--scope-head", str(head), "--out", str(out),
               "--repo", str(repo)]
    return subprocess.run(command, cwd=folder, capture_output=True, text=True, timeout=CASE_TIMEOUT,
                          env=case_env(GIT_CEILING_DIRECTORIES=str(folder.parent),
                                       BINC_HOME=str(folder / "binc-home")))


def case_list(result: subprocess.CompletedProcess, what: str) -> list[dict]:
    """Assert that the run exits 0 and that stdout is one JSON list, and return the list."""
    assert result.returncode == 0, f"{what}: qc_parts.py does not exit 0: {case_show(result)}"
    try:
        parts = json.loads(result.stdout)
    except ValueError as error:
        raise AssertionError(f"{what}: stdout is not one JSON list ({error}): {case_show(result)}") from None
    assert isinstance(parts, list), f"{what}: stdout is JSON, but not a list: {case_show(result)}"
    return parts


def case_diffs(repo: Path, base: str, files: list[str]) -> set[str]:
    """Return the diff of files from base to HEAD, with the rename detection of git and without it."""
    return {case_raw(repo, "--literal-pathspecs", "diff", *options, base, "HEAD", "--", *files).strip("\n")
            for options in ([], ["--no-renames"])}


def case_bullets(scope: str) -> list[str]:
    """Return each bullet under the heading ## This part, up to the next heading."""
    lines = scope.splitlines()
    if "## This part" not in lines:
        return []
    bullets = []
    for line in lines[lines.index("## This part") + 1:]:
        if line.startswith("#"):
            break
        if re.match(r"\s*[-*] ", line):
            bullets.append(line)
    return bullets


def case_names(bullet: str, name: str) -> bool:
    """Return whether bullet is a list marker and then name in code font, with no other text."""
    match = re.fullmatch(r"\s*[-*] `(.+)`\s*", bullet)
    return match is not None and match.group(1) == name


def case_summary(parts: list[dict]) -> list[object]:
    """Return diffLines and diffFiles of each part, for a failure message."""
    return [(part.get("diffLines"), part.get("diffFiles")) if isinstance(part, dict) else part for part in parts]


def case_part(repo: Path, base: str, out: Path, number: int, part: object, accepted: list[Part],
              what: str) -> Part:
    """Assert that part number is one of accepted, with its paths, its files, and its numbers, and return it."""
    folder = f"{number:02d}"
    keys = {"diffFile", "scopeFile", "diffLines", "diffFiles"}
    assert isinstance(part, dict) and keys <= part.keys(), f"{what}: part {folder} has no {sorted(keys)}: {part!r}"
    for key, name in (("diffFile", "change.diff"), ("scopeFile", "scope.md")):
        path = Path(str(part[key]))
        assert path.is_absolute(), f"{what}: {key} of part {folder} is {path}, which is not an absolute path"
        expected = out.resolve() / "parts" / folder / name
        assert path.resolve() == expected and path.is_file(), \
            f"{what}: {key} of part {folder} is {path}, expected the file {expected}"
    diff = Path(part["diffFile"]).read_text().strip("\n")
    matches = [entry for entry in accepted if diff in case_diffs(repo, base, entry[0])]
    headers = re.findall(r"^diff --git a/.+ b/(.+)$", diff, re.MULTILINE)
    assert matches, f"{what}: change.diff of part {folder} holds the files {headers}, expected the git diff of " \
                    f"{' or '.join(str(sorted(files)) for files, _ in accepted)}"
    files, lines = matches[0]
    numbers = (part["diffLines"], part["diffFiles"])
    assert numbers == (lines, len(files)), \
        f"{what}: (diffLines, diffFiles) of part {folder} is {numbers}, expected ({lines}, {len(files)}) for {files}"
    bullets = case_bullets(Path(part["scopeFile"]).read_text())
    missing = [name for name in files if not any(case_names(bullet, name) for bullet in bullets)]
    assert len(bullets) == len(files) and not missing, \
        f"{what}: scope.md of part {folder} has the bullets {bullets} under ## This part, expected one for each " \
        f"file of {files}"
    return matches[0]


def case_expect(repo: Path, base: str, out: Path, result: subprocess.CompletedProcess, expected: list[Part],
                what: str, ordered: bool = True) -> None:
    """Assert that the run wrote the parts of expected, in order, or in any order when ordered is False.

    Each part has its change.diff and its scope.md in <out>/parts/NN, and its entry in the JSON list.
    """
    parts = case_list(result, what)
    assert len(parts) == len(expected), \
        f"{what}: the run gives {len(parts)} parts (diffLines, diffFiles) {case_summary(parts)}, expected " \
        f"{len(expected)}: {[(lines, sorted(files)) for files, lines in expected]}"
    pool = list(expected)
    for number, part in enumerate(parts, 1):
        accepted = pool if not ordered else [expected[number - 1]]
        pool.remove(case_part(repo, base, out, number, part, accepted, what))
    found = sorted(path.name for path in (out / "parts").iterdir())
    assert found == [f"{number:02d}" for number in range(1, len(expected) + 1)], \
        f"{what}: {out / 'parts'} holds {found}, expected one folder for each part"


def case_refused(folder: Path, repo: Path, base: str, what: str, pattern: str) -> None:
    """Assert that the run with base exits 1 with a qc_parts: refusal line that pattern finds, and writes no part."""
    out = folder / "qc"
    result = case_run(folder, repo, base, out)
    case_refusal(result, "qc_parts", pattern, what)
    assert "diffFile" not in result.stdout, f"{what}: the refusal prints parts: {case_show(result)}"
    assert not (out / "parts" / "01").exists(), f"{what}: the refusal wrote the part folder {out / 'parts' / '01'}"


def case_sized_runs(folder: Path, scenarios: dict[str, tuple[dict[str, int], list[Part], bool]]) -> None:
    """Run each scenario in a folder of its own: a commit of the files of sizes, and the expected parts."""
    for name, (sizes, expected, ordered) in scenarios.items():
        sub = folder / name
        sub.mkdir()
        repo, base = case_sized(sub, sizes)
        out = sub / "qc"
        what = f"{name}: the files (lines) {sizes}"
        case_expect(repo, base, out, case_run(sub, repo, base, out), expected, what, ordered)


def one_part_test(folder: Path) -> None:
    repo, base = case_repo(folder, {"m.txt": case_text("m", 50), "old.txt": case_text("old", 20)})
    case_commit(repo, "Add a.py and data.bin", {"a.py": case_text("a", 10), "data.bin": bytes(range(256)) * 4})
    changed = case_text("m", 50).replace(" line ", " line changed ", 10)
    case_commit(repo, "Change m.txt and rename old.txt", {"m.txt": changed, "old.txt": None,
                                                         "new.txt": case_text("old", 20)})
    # The paths are relative to the folder of the run, so the output must make them absolute. The binary file
    # counts 0 lines. Without rename detection, the rename counts the 20 deleted and the 20 added lines.
    (folder / "scope-head.md").write_text(CASE_HEAD)
    result = case_run(folder, repo, base, "qc", "scope-head.md")
    expected = [(["a.py", "data.bin", "m.txt", "new.txt", "old.txt"], 10 + 0 + 20 + 40)]
    case_expect(repo, base, folder / "qc", result, expected,
                "a diff of 70 lines with a binary file, a change, and a rename")


def split_test(folder: Path) -> None:
    case_sized_runs(folder, {
        "three": ({"a.txt": 300, "b.txt": 300, "c.txt": 300},
                  [(["a.txt"], 300), (["b.txt"], 300), (["c.txt"], 300)], True),
        # A part can hold exactly MAX_DIFF_LINES lines, and one more line opens a new part.
        "fill": ({"a.txt": 250, "b.txt": 150, "c.txt": 1}, [(["a.txt", "b.txt"], 400), (["c.txt"], 1)], True),
        # A unit joins only the open part, the last one, and not an earlier part with room.
        "order": ({"a.txt": 300, "b.txt": 300, "c.txt": 100}, [(["a.txt"], 300), (["b.txt", "c.txt"], 400)], True),
    })


def pair_test(folder: Path) -> None:
    def pair(code: str, test: str) -> tuple[dict[str, int], list[Part], bool]:
        return {code: 300, test: 150}, [([code, test], 450)], True

    case_sized_runs(folder, {
        "suffix": pair("core.py", "core_test.py"),
        "prefix": pair("src/util.py", "src/test_util.py"),
        "dot_test": pair("web/app.js", "web/app.test.js"),
        "dot_spec": pair("web/view.ts", "web/view.spec.ts"),
        # The file other.txt is between the code file and its test file in the diff.
        "apart": ({"core.py": 300, "other.txt": 50, "test_core.py": 100},
                  [(["core.py", "test_core.py"], 400), (["other.txt"], 50)], False),
        # A test file in another folder, and a file that is not a test file, pair with no file.
        "other_folder": ({"lib/core.py": 300, "tests/core_test.py": 150},
                         [(["lib/core.py"], 300), (["tests/core_test.py"], 150)], True),
        "no_affix": ({"con.py": 300, "contest.py": 150}, [(["con.py"], 300), (["contest.py"], 150)], True),
    })


def large_pair_test(folder: Path) -> None:
    case_sized_runs(folder, {
        "split": ({"core.py": 400, "core_test.py": 150, "z.txt": 100},
                  [(["core.py"], 400), (["core_test.py", "z.txt"], 250)], True),
        # A pair of exactly MAX_DIFF_LINES + PART_SLACK_LINES lines stays one unit.
        "limit": ({"core.py": 350, "core_test.py": 150, "z.txt": 10},
                  [(["core.py", "core_test.py"], 500), (["z.txt"], 10)], True),
    })


def large_file_test(folder: Path) -> None:
    case_sized_runs(folder, {
        "added": ({"a.txt": 10, "b.txt": 600, "c.txt": 10}, [(["a.txt"], 10), (["b.txt"], 600), (["c.txt"], 10)],
                  True),
    })
    sub = folder / "deleted"
    sub.mkdir()
    repo, base = case_repo(sub, {"b.txt": case_text("b", 600)})
    case_commit(repo, "Delete b.txt", {"a.txt": case_text("a", 10), "b.txt": None, "c.txt": case_text("c", 10)})
    case_expect(repo, base, sub / "qc", case_run(sub, repo, base, sub / "qc"),
                [(["a.txt"], 10), (["b.txt"], 600), (["c.txt"], 10)], "deleted: a.txt 10, b.txt deleted 600, c.txt 10")


def scope_test(folder: Path) -> None:
    repo, base = case_repo(folder)
    case_commit(repo, "Add the alpha file", {"a.txt": case_text("a", 300)}, "The alpha body line.")
    case_commit(repo, "Add the beta file", {"b.txt": case_text("b", 300)}, "The beta body line.")
    head = folder / "scope-head.md"
    head.write_text("# Scope head of the case\n\nThe stage adds alpha and beta.\n")
    out = folder / "qc"
    result = case_run(folder, repo, base, out, head)
    case_expect(repo, base, out, result, [(["a.txt"], 300), (["b.txt"], 300)], "two commits of 300 lines")
    log = case_git(repo, "log", "--format=%h %s%n%n%b", f"{base}..HEAD")
    for part in case_list(result, "two commits of 300 lines"):
        scope = Path(part["scopeFile"]).read_text()
        where = f"{part['scopeFile']} holds {scope!r}"
        assert scope.startswith(head.read_text().rstrip("\n")), f"scope.md does not start with the scope head: {where}"
        lines = scope.splitlines()
        headings = [line for line in lines if line.startswith("## ")]
        assert headings == ["## Commit messages", "## This part"], \
            f"scope.md has the headings {headings}, expected ## Commit messages, then ## This part: {where}"
        section = "\n".join(lines[lines.index("## Commit messages") + 1:lines.index("## This part")]).strip()
        assert section == log, f"the section ## Commit messages is {section!r}, expected the git log text " \
                               f"{log!r} of {base[:7]}..HEAD: {where}"


def stale_parts_test(folder: Path) -> None:
    repo, base = case_repo(folder)
    middle = case_commit(repo, "Add a, b, and c", {name: case_text(name, 300) for name in ("a.txt", "b.txt", "c.txt")})
    case_commit(repo, "Add d", {"d.txt": case_text("d", 10)})
    out = folder / "qc"
    for stale in (out / "parts" / "01" / "old.txt", out / "parts" / "07" / "change.diff"):
        stale.parent.mkdir(parents=True, exist_ok=True)
        stale.write_text("stale\n")
    head, keep = out / "scope-head.md", out / "keep.txt"
    head.write_text(CASE_HEAD)
    keep.write_text("keep\n")
    runs = ((base, [(["a.txt"], 300), (["b.txt"], 300), (["c.txt", "d.txt"], 310)]), (middle, [(["d.txt"], 10)]))
    for number, (start, expected) in enumerate(runs, 1):
        what = f"run {number}, with stale part folders in {out / 'parts'}"
        case_expect(repo, start, out, case_run(folder, repo, start, out, head), expected, what)
        assert not (out / "parts" / "01" / "old.txt").exists(), f"{what}: the stale file parts/01/old.txt stays"
        kept = [path.name for path in (head, keep) if path.is_file()]
        assert kept == ["scope-head.md", "keep.txt"], \
            f"{what}: {out} keeps only {kept} of scope-head.md and keep.txt, which are outside {out / 'parts'}"


def empty_diff_test(folder: Path) -> None:
    same = folder / "same"
    same.mkdir()
    repo, base = case_repo(same)
    case_refused(same, repo, base, "the base HEAD, an empty diff", rf"the diff from {base} to HEAD is empty")
    empty = folder / "empty-commit"
    empty.mkdir()
    repo, base = case_repo(empty)
    case_commit(repo, "An empty commit", {})
    case_refused(empty, repo, base, "an empty diff over one empty commit, with a base that is not HEAD",
                 rf"the diff from {base} to HEAD is empty")


def bad_base_test(folder: Path) -> None:
    repo, base = case_repo(folder)
    case_commit(repo, "Add a.txt", {"a.txt": case_text("a", 10)})
    case_refused(folder, repo, "no-such-ref", "the base no-such-ref, which does not exist",
                 r"the base no-such-ref is not a commit")
    tree = case_git(repo, "rev-parse", f"{base}^{{tree}}")
    case_refused(folder, repo, tree, f"the base {tree}, the tree of Base, which is not a commit",
                 rf"the base {tree} is not a commit")


def odd_names_test(folder: Path) -> None:
    # A space, a glob star, and a glob class: each name stays one pathspec of the diff and one bullet.
    case_sized_runs(folder, {
        "odd": ({"my file.txt": 10, "a*.txt": 10, "b[1].txt": 10}, [(["my file.txt", "a*.txt", "b[1].txt"], 30)],
                True),
    })


def literal_pathspec_test(folder: Path) -> None:
    # As a glob, a*.txt also matches ab.txt, and b[1].txt also matches b1.txt.
    names = ["a*.txt", "ab.txt", "b1.txt", "b[1].txt"]
    case_sized_runs(folder, {"globs": ({name: 300 for name in names}, [([name], 300) for name in names], True)})


def no_renames_test(folder: Path) -> None:
    # With rename detection, git counts a rename as 0 lines, and the diff of a rename holds rename from. The rename
    # of 300 lines splits into the add of new.txt and the delete of old.txt.
    runs = {"small": (20, [(["new.txt", "old.txt"], 40)]), "large": (300, [(["new.txt"], 300), (["old.txt"], 300)])}
    for name, (count, expected) in runs.items():
        sub = folder / name
        sub.mkdir()
        repo, base = case_repo(sub, {"old.txt": case_text("old", count)})
        case_commit(repo, "Rename old.txt", {"old.txt": None, "new.txt": case_text("old", count)})
        out = sub / "qc"
        what = f"{name}: a commit renames old.txt of {count} lines to new.txt"
        result = case_run(sub, repo, base, out)
        case_expect(repo, base, out, result, expected, what)
        for part in case_list(result, what):
            renames = [line for line in Path(part["diffFile"]).read_text().splitlines()
                       if line.startswith(("rename from", "rename to", "similarity index"))]
            assert not renames, f"{what}: {part['diffFile']} holds the rename lines {renames}, expected none"


def diff_bytes_test(folder: Path) -> None:
    content = b"".join(b"caf\xe9 line %d\r\n" % number for number in range(1, 11))
    repo, base = case_repo(folder)
    case_commit(repo, "Add cafe.txt", {"cafe.txt": content})
    out = folder / "qc"
    what = "a file of 10 lines that are not UTF-8 and end with CRLF"
    parts = case_list(case_run(folder, repo, base, out), what)
    assert case_summary(parts) == [(10, 1)], \
        f"{what}: the run gives the parts (diffLines, diffFiles) {case_summary(parts)}, expected [(10, 1)]"
    expected = case_bytes(repo, "--literal-pathspecs", "diff", "--no-renames", base, "HEAD", "--", "cafe.txt")
    # Without the raw line in the reference, git took the file as binary, and the case checks no text bytes.
    assert b"+caf\xe9 line 5\r\n" in expected, f"{what}: the git diff has no raw line of cafe.txt: {expected!r}"
    diff = Path(parts[0]["diffFile"]).read_bytes()
    assert diff == expected, \
        f"{what}: change.diff holds the bytes {diff!r}, expected the bytes of the git diff {expected!r}"


def selftest() -> None:
    failed: list[str] = []
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp).resolve()
        for case in (one_part_test, split_test, pair_test, large_pair_test, large_file_test, scope_test,
                     stale_parts_test, empty_diff_test, bad_base_test, odd_names_test, literal_pathspec_test,
                     no_renames_test, diff_bytes_test):
            folder = root / case.__name__
            folder.mkdir()
            try:
                case(folder)
            except (Exception, SystemExit) as error:  # noqa: BLE001  # report each failing case, then fail once
                failed.append(case.__name__)
                detail = str(error) if isinstance(error, AssertionError) else f"{type(error).__name__}: {error}"
                print(f"qc_parts: FAIL {case.__name__}: {detail}", file=sys.stderr)
    if failed:
        sys.exit(f"qc_parts: selftest failed: {', '.join(failed)}")
    print("qc_parts: selftest passed")


if __name__ == "__main__":
    selftest()
