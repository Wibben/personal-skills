#!/usr/bin/env python3
"""Self-test of qc_survey.py, which `binc qc survey --selftest` runs."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from qc_survey import twins, added_imports  # noqa: E402


# Existing functions as (file, name). Each name near a match shares only part of the words.
EXISTING = [
    ("hr.py", "report"),
    ("io.py", "load_config"),
    ("io.py", "load_cache"),
    ("io.py", "save_config"),
    ("io.py", "user_config"),
    ("io.py", "config"),
    ("ui.js", "parseLines"),
    ("ui.js", "parseLinesFast"),
]


def matched(name: str) -> list[tuple[str, str]]:
    return sorted(twins(name, EXISTING))


def namesake_test() -> None:
    found = matched("report")
    assert found == [("hr.py", "report")], f"a new function report does not match only hr.py report: {found}"


def first_last_word_test() -> None:
    found = matched("load_user_config")
    assert found == [("io.py", "load_config")], \
        f"load_user_config does not match only load_config, which has its first and last word: {found}"


def camel_case_test() -> None:
    found = matched("parseDiffLines")
    assert found == [("ui.js", "parseLines")], \
        f"parseDiffLines does not match only parseLines, which has its first and last word: {found}"


def near_miss_test() -> None:
    found = {name: matched(name) for name in ("load_log", "save_user", "write_report_cache")}
    assert found == {"load_log": [], "save_user": [], "write_report_cache": []}, \
        f"a name that shares only its first word, or only its last word, matches: {found}"


def python_imports_test() -> None:
    before = "import os\nfrom pathlib import Path\n\nVALUE = 1\n"
    after = ("import os\nimport json\nfrom pathlib import Path\nfrom typing import Any\n\n"
             "VALUE = 1\nimported = True\nfrom_cache = None\n")
    found = [line.strip() for line in added_imports(before, after)]
    assert found == ["import json", "from typing import Any"], \
        f"the added Python import lines are not import json and from typing import Any: {found}"


def include_test() -> None:
    before = "#include <stdio.h>\n\nint main(void) { return 0; }\n"
    after = '#include <stdio.h>\n#include <stdint.h>\n#include "board.h"\n\nint main(void) { return 0; }\n'
    found = [line.strip() for line in added_imports(before, after)]
    assert found == ["#include <stdint.h>", '#include "board.h"'], \
        f"the added include lines are not stdint.h and board.h: {found}"
    before = "import fs from 'fs'\n"
    after = "import fs from 'fs'\nimport { join } from 'path'\nconst important = 1\n"
    found = [line.strip() for line in added_imports(before, after)]
    assert found == ["import { join } from 'path'"], f"the added JavaScript import line is not the path import: {found}"


def new_file_imports_test() -> None:
    found = [line.strip() for line in added_imports("", "import sys\n\nx = 1\n")]
    assert found == ["import sys"], f"a new file does not give its import line: {found}"


def selftest() -> None:
    failed: list[str] = []
    for case in (namesake_test, first_last_word_test, camel_case_test, near_miss_test,
                 python_imports_test, include_test, new_file_imports_test):
        try:
            case()
        except (Exception, SystemExit) as error:  # noqa: BLE001  # report each failing case, then fail once
            failed.append(case.__name__)
            detail = str(error) if isinstance(error, AssertionError) else f"{type(error).__name__}: {error}"
            print(f"qc_survey: FAIL {case.__name__}: {detail}", file=sys.stderr)
    if failed:
        sys.exit(f"qc_survey: selftest failed: {', '.join(failed)}")
    print("qc_survey: selftest passed")


if __name__ == "__main__":
    selftest()
