#!/usr/bin/env python3
"""Self-test of freeze_tests.py, which `binc tests --selftest` runs."""

import json
import subprocess
import sys
import tempfile
from pathlib import Path

BINC = Path(__file__).resolve().parent.parent / "tools" / "binc"

# The blocks of the base file of closure_test. The cases join them in a new order, or change one block.
MAIN = 'import sys\n\n\ndef main():\n    if "--selftest" in sys.argv:\n        selftest()\n    only_main()\n    shared()\n'
ONLY_MAIN = "def only_main():\n    return 1\n"
SHARED = "def shared():\n    return 2\n"
HELPER = "def helper():\n    return 3\n"
CASE = "def one_case():\n    assert helper() == 3\n    assert shared() == 2\n"
SELFTEST = "def selftest():\n    for case in (one_case,):\n        case()\n"
ENTRY = 'if __name__ == "__main__":\n    main()\n'
BASE = (MAIN, ONLY_MAIN, SHARED, HELPER, CASE, SELFTEST, ENTRY)


def write(path: Path, *blocks: str) -> Path:
    path.write_text("\n\n".join(blocks))
    return path


def binc_tests(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(BINC), "tests", *args], capture_output=True, text=True, timeout=60)


def said(result: subprocess.CompletedProcess) -> str:
    """Name the command, its exit code, and its last error line, for a failure message."""
    errors = result.stderr.strip().splitlines()
    return f"`binc {' '.join(result.args[2:4])}` exit {result.returncode}, stderr ends {errors[-1] if errors else ''!r}"


def lines(result: subprocess.CompletedProcess, *prefixes: str) -> list[str]:
    return [line for line in result.stdout.splitlines() if line.startswith(prefixes)]


def last_line(result: subprocess.CompletedProcess) -> str:
    return (result.stdout.splitlines() or [""])[-1]


def freeze(script: Path, snapshot: Path, *options: str) -> subprocess.CompletedProcess:
    result = binc_tests("freeze", "--out", str(snapshot), *options, str(script))
    assert result.returncode == 0, f"freeze of {script.name}: {said(result)}, expected exit 0"
    return result


def frozen_base(folder: Path) -> tuple[Path, Path]:
    script = write(folder / "tool.py", *BASE)
    snapshot = folder / "tests.json"
    freeze(script, snapshot)
    return script, snapshot


def assert_check(result: subprocess.CompletedProcess, code: int, last: str, marks: list[str]) -> None:
    """Assert the exit code, the changed: and gone: lines, and the last line of a check run."""
    assert result.returncode == code, f"{said(result)}, expected exit {code}"
    got = lines(result, "changed: ", "gone: ")
    assert sorted(got) == sorted(marks), f"check printed {got}, expected {marks}"
    assert last_line(result) == last, f"check last line {last_line(result)!r}, expected {last!r}"


def assert_error(result: subprocess.CompletedProcess, message: str) -> None:
    assert result.returncode == 2, f"{said(result)}, expected exit 2"
    output = (result.stdout + result.stderr).splitlines()
    assert any(line.startswith(message) for line in output), f"{said(result)}, no line starts with {message!r}"


def closure_test(folder: Path) -> None:
    script = write(folder / "tool.py", *BASE)
    snapshot = folder / "missing" / "tests.json"
    result = freeze(script, snapshot)
    expected = [f"frozen: {script}: {name}" for name in ("helper", "one_case", "selftest")]
    assert lines(result, "frozen: ") == expected, f"freeze printed {lines(result, 'frozen: ')}, expected {expected}"
    last = "tests: froze 3 definitions in 1 files"
    assert last_line(result) == last, f"freeze last line {last_line(result)!r}, expected {last!r}"
    files = json.loads(snapshot.read_text())["files"]
    assert list(files) == [str(script)], f"snapshot files {list(files)}, expected [{str(script)!r}]"
    names = sorted(files[str(script)])
    assert names == ["helper", "one_case", "selftest"], f"snapshot names {names}, expected the 3 frozen names"


def equal_test(folder: Path) -> None:
    script, snapshot = frozen_base(folder)
    write(script, MAIN, ONLY_MAIN.replace("1", "10"), SHARED, "def added():\n    return 5\n",
          CASE.replace("    assert helper", "    # A comment.\n    assert helper"), SELFTEST, ENTRY, HELPER)
    assert_check(binc_tests("check", str(snapshot)), 0, "tests: 3 of 3 frozen definitions are equal", [])


def helper_test(folder: Path) -> None:
    script, snapshot = frozen_base(folder)
    write(script, MAIN, ONLY_MAIN, SHARED, HELPER.replace("3", "4"), CASE, SELFTEST, ENTRY)
    assert_check(binc_tests("check", str(snapshot)), 1, "tests: 2 of 3 frozen definitions are equal",
                 [f"changed: {script}: helper"])


def case_list_test(folder: Path) -> None:
    script, snapshot = frozen_base(folder)
    write(script, MAIN, ONLY_MAIN, SHARED, HELPER, CASE, SELFTEST.replace("one_case,", ""), ENTRY)
    assert_check(binc_tests("check", str(snapshot)), 1, "tests: 2 of 3 frozen definitions are equal",
                 [f"changed: {script}: selftest"])
    cases = ("def a_test():\n    assert True\n", "def b_test():\n    assert True\n", "CASES = [a_test, b_test]\n",
             "def selftest():\n    for case in CASES:\n        case()\n")
    listed = write(folder / "cases.py", *cases)
    freeze(listed, folder / "cases.json")
    write(listed, *cases[:2], cases[2].replace(", b_test", ""), cases[3])
    assert_check(binc_tests("check", str(folder / "cases.json")), 1, "tests: 3 of 4 frozen definitions are equal",
                 [f"changed: {listed}: CASES"])


def gone_test(folder: Path) -> None:
    script, snapshot = frozen_base(folder)
    write(script, MAIN, ONLY_MAIN, SHARED, HELPER, SELFTEST, ENTRY)
    assert_check(binc_tests("check", str(snapshot)), 1, "tests: 2 of 3 frozen definitions are equal",
                 [f"gone: {script}: one_case"])


def rebind_test(folder: Path) -> None:
    script, snapshot = frozen_base(folder)
    write(script, *BASE, "selftest = print\n")
    assert_check(binc_tests("check", str(snapshot)), 1, "tests: 2 of 3 frozen definitions are equal",
                 [f"changed: {script}: selftest"])


def exclude_test(folder: Path) -> None:
    script = write(folder / "tool.py", *BASE)
    snapshot = folder / "tests.json"
    result = freeze(script, snapshot, "--exclude", "helper")
    expected = [f"frozen: {script}: one_case", f"frozen: {script}: selftest"]
    assert lines(result, "frozen: ") == expected, f"freeze printed {lines(result, 'frozen: ')}, expected {expected}"
    write(script, MAIN, ONLY_MAIN, SHARED, HELPER.replace("3", "4"), CASE, SELFTEST, ENTRY)
    assert_check(binc_tests("check", str(snapshot)), 0, "tests: 2 of 2 frozen definitions are equal", [])


def root_test(folder: Path) -> None:
    rootless = write(folder / "rootless.py", ONLY_MAIN, SHARED, "only_main()\n")
    assert_error(binc_tests("freeze", "--out", str(folder / "a.json"), str(rootless)),
                 f"freeze_tests: {rootless}: no test root")
    named = write(folder / "named.py", "def test_a():\n    assert True\n",
                  "class TestB:\n    def test_b(self):\n        assert True\n", "def other():\n    return 1\n")
    result = freeze(named, folder / "b.json")
    expected = [f"frozen: {named}: test_a", f"frozen: {named}: TestB"]
    assert lines(result, "frozen: ") == expected, f"freeze printed {lines(result, 'frozen: ')}, expected {expected}"


def split_test(folder: Path) -> None:
    script, snapshot = frozen_base(folder)
    assert_check(binc_tests("check", str(snapshot), "--split"), 0, "tests: 3 of 3 frozen definitions are equal", [])
    write(script, MAIN, ONLY_MAIN, SHARED, ENTRY)
    write(folder / "tool_test.py", HELPER, CASE, SELFTEST)
    assert_check(binc_tests("check", str(snapshot), "--split"), 0, "tests: 3 of 3 frozen definitions are equal", [])
    assert_check(binc_tests("check", str(snapshot)), 1, "tests: 0 of 3 frozen definitions are equal",
                 [f"gone: {script}: {name}" for name in ("helper", "one_case", "selftest")])


def error_test(folder: Path) -> None:
    broken = write(folder / "broken.py", "def broken(:\n")
    assert_error(binc_tests("freeze", "--out", str(folder / "a.json"), str(broken)),
                 f"freeze_tests: {broken}: not Python: ")
    typo = folder / "typo.py"
    assert_error(binc_tests("freeze", "--out", str(folder / "c.json"), str(typo)), f"freeze_tests: {typo}: cannot read: ")
    script = write(folder / "tool.py", *BASE)
    assert_error(binc_tests("freeze", "--out", str(folder / "b.json"), "--exclude", "nosuch", str(script)),
                 "freeze_tests: no definition nosuch")
    assert_error(binc_tests("check", str(folder / "none.json")), f"freeze_tests: {folder / 'none.json'}: not a snapshot")
    bad = write(folder / "bad.json", "{")
    assert_error(binc_tests("check", str(bad)), f"freeze_tests: {bad}: not a snapshot")


def selftest() -> None:
    failed: list[str] = []
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp).resolve()
        for case in (closure_test, equal_test, helper_test, case_list_test, gone_test, rebind_test, exclude_test,
                     root_test, split_test, error_test):
            folder = root / case.__name__
            folder.mkdir()
            try:
                case(folder)
            except Exception as error:  # noqa: BLE001  # report each failing case, then fail once
                failed.append(case.__name__)
                detail = str(error) if isinstance(error, AssertionError) else f"{type(error).__name__}: {error}"
                print(f"freeze_tests: FAIL {case.__name__}: {detail}", file=sys.stderr)
    if failed:
        sys.exit(f"freeze_tests: selftest failed: {', '.join(failed)}")
    print("freeze_tests: selftest passed")


if __name__ == "__main__":
    selftest()
