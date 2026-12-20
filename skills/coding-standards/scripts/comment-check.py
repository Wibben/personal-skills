#!/usr/bin/env python3
"""Count the prose of a file, and find each comment block over the size limits.

Usage: comment-check.py [--json] <file>... | comment-check.py --selftest
Exit 1 when a block is over its limit, and 0 when none is.
"""

from __future__ import annotations

import argparse
import ast
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path

# The limits of "Size limits" in references/general.md.
DOC_LIMIT, MARGIN_LIMIT, INDENTED_LIMIT = 10, 10, 5
HASH, SLASH, STAR, DASH = ("#", False), ("//", True), (None, True), ("--", False)
SYNTAX_BY_NAME = {"Makefile": HASH, "makefile": HASH, "GNUmakefile": HASH, "CMakeLists.txt": HASH}
SYNTAX_BY_SUFFIX = {
    ".py": HASH, ".sh": HASH, ".bash": HASH, ".yml": HASH, ".yaml": HASH, ".toml": HASH, ".cmake": HASH,
    ".mk": HASH, ".c": SLASH, ".h": SLASH, ".cc": SLASH, ".cpp": SLASH, ".cxx": SLASH, ".hh": SLASH,
    ".hpp": SLASH, ".hxx": SLASH, ".js": SLASH, ".jsx": SLASH, ".mjs": SLASH, ".cjs": SLASH, ".ts": SLASH,
    ".tsx": SLASH, ".go": SLASH, ".rs": SLASH, ".java": SLASH, ".css": STAR, ".ld": STAR, ".lds": STAR,
    ".sql": DASH, ".lua": DASH,
}
MARKDOWN_SUFFIXES = {".md", ".markdown"}
DELIMITERS = {"/*", "/**", "*/", '"""', "'''"}
DOC_PREFIXES = ('"""', "'''", "///", "/**", "*")
PARAMETER_TAGS = ("@param", "@return", "@returns")
DOCSTRING_SECTIONS = {"Args:", "Attributes:", "Returns:", "Raises:"}


@dataclass
class CommentCheckParams:
    """Inputs of CommentCheck.

    Attributes:
        files: The files to check.
        json: Print one JSON object with the counts of each file, and no other line.
    """

    files: list[Path] = field(default_factory=list)
    json: bool = False


class CommentCheck:
    def __init__(self, params: CommentCheckParams | None = None) -> None:
        self.params = params if params is not None else CommentCheckParams()

    def run(self) -> int:
        """Print the blocks over their limits, or the JSON counts. Return the exit code."""
        entries = [self.check_text(str(path), path.read_text(encoding="utf-8", errors="replace"))
                   for path in self.params.files]
        if self.params.json:
            print(json.dumps({"files": entries}))
        else:
            for entry in entries:
                for block in entry["over_limit"]:
                    print(f"{entry['file']}:{block['line']}: a comment block of {block['lines']} lines, "
                          f"the limit is {block['limit']}")
        return 1 if any(entry["over_limit"] for entry in entries) else 0

    def check_text(self, name: str, text: str) -> dict:
        """Count the lines and the prose of one file, and find its blocks over a limit."""
        lines = text.splitlines()
        path = Path(name)
        syntax = SYNTAX_BY_NAME.get(path.name) or SYNTAX_BY_SUFFIX.get(path.suffix.lower())
        if path.suffix.lower() in MARKDOWN_SUFFIXES:
            return {"file": name, "lines": len(lines), "prose": sum(1 for line in lines if line.strip()),
                    "over_limit": []}
        docstrings = self.docstrings(text) if path.suffix.lower() == ".py" else {}
        blocks = self.blocks(lines, syntax, docstrings) if syntax else []
        return {"file": name, "lines": len(lines), "prose": sum(block["prose"] for block in blocks),
                "over_limit": [{key: block[key] for key in ("line", "lines", "limit")}
                               for block in blocks if block["lines"] > block["limit"]]}

    def blocks(self, lines: list[str], syntax: tuple, docstrings: dict[int, int]) -> list[dict]:
        """Find each comment block: the docstrings that ast found, and the blocks that the markers start."""
        marker, star = syntax
        found = []
        index = 0
        while index < len(lines):
            text = lines[index].strip()
            if index in docstrings:
                end, doc = docstrings[index], True
            elif star and text.startswith("/*"):
                end = index if "*/" in text[2:] else next(
                    (other for other in range(index + 1, len(lines)) if "*/" in lines[other]), len(lines) - 1)
                doc = text.startswith("/**") and not text.startswith("/**/")
            elif marker and text.startswith(marker) and not (index == 0 and text.startswith("#!")):
                end = index
                while (end + 1 < len(lines) and end + 1 not in docstrings
                       and lines[end + 1].strip().startswith(marker)):
                    end += 1
                doc = text.startswith("///")
            else:
                index += 1
                continue
            found.append(self.measure(index, lines[index:end + 1], doc))
            index = end + 1
        return found

    def docstrings(self, text: str) -> dict[int, int]:
        """Map the first line index of each docstring to its last line index."""
        try:
            tree = ast.parse(text)
        except (SyntaxError, ValueError):
            return {}
        spans = {}
        for node in ast.walk(tree):
            if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.body:
                first = node.body[0]
                if (isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant)
                        and isinstance(first.value.value, str)):
                    spans[first.lineno - 1] = first.end_lineno - 1
        return spans

    def measure(self, start: int, block: list[str], doc: bool) -> dict:
        """Count the lines of one block against its limit. A line with only a delimiter does not count."""
        counted = [line for line in block if line.strip() not in DELIMITERS]
        size = len(counted) - (self.parameter_lines(counted) if doc else 0)
        limit = DOC_LIMIT if doc else (INDENTED_LIMIT if block[0][:1].isspace() else MARGIN_LIMIT)
        return {"line": start + 1, "lines": size, "limit": limit, "prose": len(counted)}

    def parameter_lines(self, block: list[str]) -> int:
        """Count the lines of parameters and return values in a doc comment, continuation lines included."""
        count, in_tag, section_indent = 0, False, None
        for line in block:
            text = line.strip()
            prefix = next((prefix for prefix in DOC_PREFIXES if text.startswith(prefix)), "")
            text = text[len(prefix):].strip()
            indent = len(line) - len(line.lstrip())
            if section_indent is not None and (not text or indent > section_indent):
                count += 1
                continue
            section_indent = None
            if text in DOCSTRING_SECTIONS:
                section_indent = indent
            elif text.startswith(PARAMETER_TAGS):
                in_tag = True
            elif not (in_tag and text and not text.startswith("@")):
                in_tag = False
                continue
            count += 1
        return count


def check(name: str, lines: list[str]) -> dict:
    """Check the text of the lines in memory, as the file name gives its language."""
    return CommentCheck(CommentCheckParams()).check_text(name, "\n".join(lines) + "\n")


def over(result: dict) -> list[dict]:
    return result["over_limit"]


def indented_hash_block_case() -> None:
    result = check("a.py", ["def f():"] + ["    # step"] * 6 + ["    return 1"])
    assert over(result) == [{"line": 2, "lines": 6, "limit": 5}], \
        f"a # block of 6 lines inside a function is not over the limit of 5: {result}"
    assert result["prose"] == 6 and result["lines"] == 8, f"prose is not 6 of 8 lines: {result}"


def margin_hash_block_case() -> None:
    result = check("a.py", ["# note"] * 6 + ["def f():", "    return 1"])
    assert over(result) == [], f"a # block of 6 lines at the left margin is over a limit: {result}"
    assert result["prose"] == 6, f"a block at the left margin does not count as prose: {result}"
    result = check("a.py", ["# note"] * 11 + ["X = 1"])
    assert over(result) == [{"line": 1, "lines": 11, "limit": 10}], \
        f"a # block of 11 lines at the left margin is not over the limit of 10: {result}"


def limits_are_maximums_case() -> None:
    result = check("a.py", ["def f():"] + ["    # step"] * 5 + ["    return 1"])
    assert over(result) == [], f"an indented block of 5 lines is over the limit of 5: {result}"
    result = check("a.py", ["# note"] * 10 + ["X = 1"])
    assert over(result) == [], f"a block of 10 lines at the left margin is over the limit of 10: {result}"


def class_member_block_case() -> None:
    result = check("a.py", ["class A:"] + ["    # note"] * 6 + ["    def m(self):", "        return 1"])
    assert over(result) == [{"line": 2, "lines": 6, "limit": 5}], \
        f"an indented block before a class member does not get the limit of 5: {result}"


def docstring_args_case() -> None:
    args = ["    Args:"]
    for name in "abcde":
        args += [f"        {name}: The value {name}.", "            More text on it."]
    args += ["        g: The last value."]
    lines = (["def f(a, b, c, d, e, g):", '    """One.', "    Two.", "    Three.", "    Four.", ""]
             + args + ['    """', "    return 1"])
    result = check("a.py", lines)
    assert over(result) == [], \
        f"a docstring with 4 prose lines and an Args: section of 12 lines is over a limit: {result}"
    assert result["prose"] >= 4, f"a docstring does not count as prose: {result}"


def long_docstring_case() -> None:
    body = [f"    Line {number}." for number in range(2, 12)]
    result = check("a.py", ["def f():", '    """Line 1.'] + body + ['    Line 12."""', "    return 1"])
    assert over(result) == [{"line": 2, "lines": 12, "limit": 10}], \
        f"a docstring of 12 prose lines is not over the limit of 10: {result}"


def doc_block_case() -> None:
    result = check("a.c", ["/**"] + [" * text"] * 11 + [" */", "int f(void);"])
    blocks = over(result)
    assert len(blocks) == 1 and blocks[0]["line"] == 1 and blocks[0]["limit"] == 10 \
        and blocks[0]["lines"] >= 11, f"a /** */ block of 11 prose lines is not over the limit of 10: {result}"


def doc_comment_indented_case() -> None:
    result = check("a.js", ["class A {", "  /**"] + ["   * text"] * 6 + ["   */", "  m() {}", "}"])
    assert over(result) == [], f"an indented /** */ doc comment of 6 prose lines is over a limit: {result}"
    result = check("a.rs", ["impl A {"] + ["    /// text"] * 6 + ["    fn m() {}", "}"])
    assert over(result) == [], f"an indented /// doc comment of 6 lines is over a limit: {result}"
    result = check("a.c", ["int f(void) {"] + ["    // step"] * 6 + ["    return 1;", "}"])
    assert over(result) == [{"line": 2, "lines": 6, "limit": 5}], \
        f"an indented // block of 6 lines is not over the limit of 5: {result}"


def param_lines_case() -> None:
    params = [f" * @param {name} The value {name}." for name in "abcdefgh"]
    result = check("a.js", ["/**", " * One.", " * Two.", " * Three.", " * Four."] + params
                   + [" * @returns The sum.", " */", "function f(a, b, c, d, e, f, g, h) {}"])
    assert over(result) == [], f"@param and @returns lines count against the limit of a doc comment: {result}"


def trailing_comment_case() -> None:
    result = check("a.c", ["int f(int x) {"] + ["    x++; // step"] * 6 + ["    return x;", "}"])
    assert over(result) == [] and result["prose"] == 0, f"a // after code on the same line starts a block: {result}"


def markdown_case() -> None:
    result = check("a.md", ["# Title", "", "One.", "Two."])
    assert result["prose"] == 3 and result["lines"] == 4, \
        f"a Markdown text of 3 lines that are not empty does not have a prose of 3: {result}"
    result = check("a.md", ["Text."] * 12)
    assert over(result) == [], f"a Markdown paragraph has a limit: {result}"


def markers_case() -> None:
    hash_lines, slash_lines = ["# a", "# b", "x = 1"], ["// a", "// b", "int x;"]
    star_lines, dash_lines = ["/* a", "   b */", "x {}"], ["-- a", "-- b", "x = 1"]
    texts = {"a.sh": hash_lines, "a.yml": hash_lines, "a.yaml": hash_lines, "a.toml": hash_lines,
             "Makefile": hash_lines, "CMakeLists.txt": hash_lines, "a.cmake": hash_lines,
             "a.c": slash_lines, "a.h": star_lines, "a.cpp": slash_lines, "a.js": slash_lines,
             "a.ts": slash_lines, "a.go": slash_lines, "a.rs": slash_lines, "a.java": slash_lines,
             "a.css": star_lines, "a.ld": star_lines, "a.sql": dash_lines, "a.lua": dash_lines}
    wrong = {name: check(name, lines)["prose"] for name, lines in texts.items()}
    wrong = {name: prose for name, prose in wrong.items() if prose != 2}
    assert not wrong, f"a block of 2 comment lines does not give a prose of 2, by file name: {wrong}"
    result = check("a.c", ["#include <stdio.h>", "#define X 1", "int x;"])
    assert result["prose"] == 0, f"a # line of the preprocessor counts as prose in C: {result}"


def other_kind_case() -> None:
    result = check("notes.txt", ["# note"] * 12)
    assert result["lines"] == 12 and result["prose"] == 0 and over(result) == [], \
        f"a file of another kind does not give its line count only: {result}"


def selftest() -> None:
    failed: list[str] = []
    for case in (indented_hash_block_case, margin_hash_block_case, limits_are_maximums_case,
                 class_member_block_case, docstring_args_case, long_docstring_case, doc_block_case,
                 doc_comment_indented_case, param_lines_case, trailing_comment_case, markdown_case,
                 markers_case, other_kind_case):
        try:
            case()
        except Exception as error:  # noqa: BLE001  # report each failing case, then fail once
            failed.append(case.__name__)
            detail = str(error) if isinstance(error, AssertionError) else f"{type(error).__name__}: {error}"
            print(f"comment-check: FAIL {case.__name__}: {detail}", file=sys.stderr)
    if failed:
        sys.exit(f"comment-check: selftest failed: {', '.join(failed)}")
    print("comment-check: selftest passed")


def main() -> None:
    if sys.argv[1:] == ["--selftest"]:
        selftest()
        return
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0], argument_default=argparse.SUPPRESS)
    parser.add_argument("files", nargs="+", type=Path, help="The files to check.")
    parser.add_argument("--json", action="store_true",
                        help="Print one JSON object with the counts of each file, and no other line.")
    args = parser.parse_args()
    missing = [str(path) for path in args.files if not path.is_file()]
    if missing:
        parser.error(f"no such file: {', '.join(missing)}")
    sys.exit(CommentCheck(CommentCheckParams(**vars(args))).run())


if __name__ == "__main__":
    main()
