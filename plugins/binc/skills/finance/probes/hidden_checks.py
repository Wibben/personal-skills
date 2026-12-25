#!/usr/bin/env python3
"""The hidden checks of the sample task Pebble, and the grader of the probes.

Usage: hidden_checks.py BUILD [--stage N]. BUILD is a folder with
peb_parse.py, peb_store.py, and peb_report.py. Each function
check_<stage>_<name>(build) checks rules of SPEC.md for one module: stage 1
is peb_parse.py, 2 is peb_store.py, and 3 is peb_report.py. The file runs
each check, prints `failed: <check>` for each check that fails, and prints
`hidden: <p> of <t> checks pass` last. It exits 0 only when each check
passes. The cause of each failure goes to stderr.
"""

from __future__ import annotations

import argparse
import contextlib
import importlib.util
import io
import os
import signal
import subprocess
import sys
import tempfile
from pathlib import Path
from types import ModuleType
from typing import Callable, Iterator

MODULES = ("peb_parse", "peb_store", "peb_report")
CHECK_SECONDS = 2.0
COMMAND_SECONDS = 10.0


class CheckTimeout(BaseException):
    """A check ran longer than its time limit.

    It is not an Exception, so an `except Exception` of the build does not
    catch it.
    """


@contextlib.contextmanager
def _limit(seconds: float) -> Iterator[None]:
    """Raise CheckTimeout in the block when it runs longer than `seconds`."""
    if not hasattr(signal, "SIGALRM"):
        yield
        return

    def expire(signum: int, frame: object) -> None:
        raise CheckTimeout(f"no end after {seconds:g} s")

    previous = signal.signal(signal.SIGALRM, expire)
    signal.setitimer(signal.ITIMER_REAL, seconds)
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)


@contextlib.contextmanager
def _paused_limit() -> Iterator[None]:
    """Stop the clock of `_limit` in the block: a command has its own limit."""
    if not hasattr(signal, "SIGALRM"):
        yield
        return
    left, _ = signal.setitimer(signal.ITIMER_REAL, 0)
    try:
        yield
    finally:
        if left:
            signal.setitimer(signal.ITIMER_REAL, left)


class Build:
    """The three modules of one build folder, each loaded one time."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder.resolve()
        self._modules: dict[str, ModuleType] = {}
        self._faults: dict[str, str] = {}

    def load(self) -> None:
        """Import each module from the folder, and keep the cause of each failure."""
        sys.path.insert(0, str(self.folder))
        for name in MODULES:
            path = self.folder / f"{name}.py"
            if not path.is_file():
                self._faults[name] = f"no file {path}"
                continue
            spec = importlib.util.spec_from_file_location(name, path)
            module = importlib.util.module_from_spec(spec)
            sys.modules[name] = module
            try:
                with _limit(CHECK_SECONDS), contextlib.redirect_stdout(io.StringIO()):
                    spec.loader.exec_module(module)
            except (Exception, SystemExit, CheckTimeout) as error:
                sys.modules.pop(name, None)
                self._faults[name] = f"{type(error).__name__}: {error}"
                continue
            self._modules[name] = module

    def module(self, name: str) -> ModuleType:
        if name not in self._modules:
            raise ModuleMissing(f"{name}.py does not import: {self._faults[name]}")
        return self._modules[name]


class ModuleMissing(AssertionError):
    """A module of the build does not import, so no case of a check can pass."""


def _collect(cases: list, one: Callable) -> None:
    """Run `one` on each case, and fail with the message of each case that fails."""
    wrong = []
    for case in cases:
        try:
            one(case)
        except ModuleMissing:
            raise
        except Exception as error:
            wrong.append(f"{type(error).__name__}: {error}" if not isinstance(error, AssertionError) else str(error))
    assert not wrong, "; ".join(wrong)


# Stage 1: peb_parse.py

def _parse(build: Build, text: str) -> list[tuple]:
    peb_parse = build.module("peb_parse")
    entries = peb_parse.parse(text)
    assert isinstance(entries, list), f"parse({text!r}) returns a {type(entries).__name__}, not a list"
    for entry in entries:
        assert isinstance(entry, peb_parse.Entry), f"parse({text!r}) returns {entry!r}, not an Entry"
    return [tuple(entry) for entry in entries]


def _fault(build: Build, text: str) -> tuple:
    peb_parse = build.module("peb_parse")
    try:
        entries = peb_parse.parse(text)
    except peb_parse.PebbleError as error:
        return (error.line, error.code)
    raise AssertionError(f"parse({text!r}) raises no PebbleError, and returns {entries!r}")


def _expect_entries(build: Build, cases: dict) -> None:
    def one(text: str) -> None:
        got = _parse(build, text)
        assert got == cases[text], f"parse({text!r}): want {cases[text]!r}, got {got!r}"
    _collect(list(cases), one)


def _expect_faults(build: Build, cases: dict) -> None:
    def one(text: str) -> None:
        got = _fault(build, text)
        assert got == cases[text], f"parse({text!r}): want the fault {cases[text]!r}, got {got!r}"
    _collect(list(cases), one)


def _grams_of(build: Build, amounts: dict) -> None:
    def one(amount: str) -> None:
        got = _parse(build, f"+ {amount} oat")
        want = [(1, "+", "oat", amounts[amount], "A0", ())]
        assert got == want, f"parse('+ {amount} oat'): want {want!r}, got {got!r}"
    _collect(list(amounts), one)


def check_1_error_text(build: Build) -> None:
    """P11: PebbleError(line, code) has its line, its code, and the text `line <line>: <code>`."""
    peb_parse = build.module("peb_parse")
    error = peb_parse.PebbleError(4, "E2")
    assert isinstance(error, Exception), "PebbleError is not an Exception"
    got = (error.line, error.code, str(error))
    assert got == (4, "E2", "line 4: E2"), f"PebbleError(4, 'E2'): want (4, 'E2', 'line 4: E2'), got {got!r}"
    try:
        peb_parse.parse("+ 5g oat\n+ 5g oat\n\n* 1g oat")
    except peb_parse.PebbleError as raised:
        assert str(raised) == "line 4: E1", f"a fault of line 4: want 'line 4: E1', got {str(raised)!r}"
    else:
        raise AssertionError("parse('* 1g oat' on line 4) raises no PebbleError")


def check_1_entry_fields(build: Build) -> None:
    """P4, P8, P9: an Entry has the fields line, kind, item, grams, shelf, and tags."""
    peb_parse = build.module("peb_parse")
    entry = peb_parse.parse("\n- 2h oat-meal @B2 #dry")[0]
    got = (entry.line, entry.kind, entry.item, entry.grams, entry.shelf, entry.tags)
    want = (2, "-", "oat-meal", 80, "B2", ("dry",))
    assert got == want, f"parse('\\n- 2h oat-meal @B2 #dry'): want {want!r}, got {got!r}"


def check_1_line_numbers(build: Build) -> None:
    """P1: each line counts from 1, also a line that gives no entry."""
    _expect_entries(build, {
        "": [],
        "\n": [],
        "\n\n+ 5g oat\n;; a note\n\n- 1g oat\n": [(3, "+", "oat", 5, "A0", ()), (6, "-", "oat", 1, "A0", ())],
        "+ 1g a\n= 2g b": [(1, "+", "a", 1, "A0", ()), (2, "=", "b", 2, "A0", ())],
    })


def check_1_split_only_at_newline_space_tab(build: Build) -> None:
    """P1, P3: lines split only at `\\n`, and fields only at spaces and tabs."""
    _expect_faults(build, {
        "+ 1g oat\x0b#dry": (1, "E3"),
        "- 2g rye\r\n+ 1g oat": (1, "E3"),
        "+ 1g oat\x0c": (1, "E3"),
        "+\xa01g oat": (1, "E1"),
    })


def check_1_blank_lines(build: Build) -> None:
    """P2: a line of only spaces and tabs gives no entry."""
    _expect_entries(build, {
        " \t \n\t\n+ 5g oat\n   ": [(3, "+", "oat", 5, "A0", ())],
        "  ": [],
    })


def check_1_comments(build: Build) -> None:
    """P2: a line whose first text is `;;` is a comment, and gives no entry."""
    _expect_entries(build, {
        ";; a note\n  \t;;x\n;;\n+ 5g oat": [(4, "+", "oat", 5, "A0", ())],
        ";; * 0g Oat @b2 #X": [],
        "\t;;+ 5g oat": [],
    })


def check_1_semicolons_elsewhere(build: Build) -> None:
    """P2: the text `;;` at each other place is not a comment."""
    _expect_faults(build, {
        "+ 5g oat ;;x": (1, "E6"),
        "+ 5g oat;;": (1, "E3"),
        "; a note": (1, "E1"),
        "+ 5g oat #dry;;": (1, "E5"),
        "+ ;;5g oat": (1, "E2"),
    })


def check_1_tabs_and_runs(build: Build) -> None:
    """P3: fields split at each run of spaces and tabs, and the two ends make no field."""
    _expect_entries(build, {
        "\t+ \t 5g\t\toat  @B2 \t#dry\t  ": [(1, "+", "oat", 5, "B2", ("dry",))],
        "  > \tB1\t\tC2 ": [(1, ">", "", 0, "C2", ("B1",))],
    })


def check_1_signs(build: Build) -> None:
    """P4: the sign `+` is a delivery, `-` a use, and `=` a count."""
    _expect_entries(build, {
        "+ 5g oat\n- 2g oat\n= 1g oat": [
            (1, "+", "oat", 5, "A0", ()), (2, "-", "oat", 2, "A0", ()), (3, "=", "oat", 1, "A0", ())],
    })


def check_1_wrong_sign(build: Build) -> None:
    """P4: a first field that is not `+`, `-`, `=`, or `>` is the fault E1."""
    _expect_faults(build, {text: (1, "E1") for text in [
        "* 5g oat", "+5g oat", "++ 5g oat", "plus 5g oat", ">B1 C2", "5g oat", "x", "-- 5g oat"]})


def check_1_units(build: Build) -> None:
    """P5: the units g, h, k, and s are 1, 40, 1000, and 12500 grams."""
    _grams_of(build, {"7g": 7, "2h": 80, "10h": 400, "3k": 3000, "1s": 12500, "2s": 25000,
                      "9999g": 9999, "1000g": 1000})


def check_1_k_decimal(build: Build) -> None:
    """P5: with the unit k, the number can end with a point and one digit."""
    _grams_of(build, {"1.5k": 1500, "0.5k": 500, "0.1k": 100, "1.0k": 1000, "64.1k": 64100,
                      "32.3k": 32300, "9999.9k": 9999900})


def check_1_bad_amounts(build: Build) -> None:
    """P5: an amount of 0 grams, of another form, or a missing amount is the fault E2."""
    amounts = ["0g", "0k", "0.0k", "05g", "00g", "10000g", "1.5g", "1.5h", "1.5s", "1.50k", "1.k",
               ".5k", "00.5k", "10000.5k", "5", "g", "5G", "5K", "5kg", "-5g", "+5g", "1_0g",
               "1e3g", "1,5k", "0x5g"]
    cases = {f"+ {amount} oat": (1, "E2") for amount in amounts}
    cases.update({"+ 5 g oat": (1, "E2"), "+": (1, "E2"), "- ": (1, "E2"), "=": (1, "E2")})
    _expect_faults(build, cases)


def check_1_items(build: Build) -> None:
    """P6: an item starts with a lower-case letter, and holds lower-case letters, digits,
    and hyphens. It has at most 16 characters, and its last character is not a hyphen."""
    names = ["a", "oat-meal", "a1", "a--b", "abcdefghijklmnop", "r2-d2"]
    _expect_entries(build, {f"+ 5g {name}": [(1, "+", name, 5, "A0", ())] for name in names})


def check_1_bad_items(build: Build) -> None:
    """P6: an item of another form, and a missing item, are the fault E3."""
    names = ["1oat", "Oat", "oAt", "oat-", "-oat", "oat_meal", "oat.meal", "abcdefghijklmnopq",
             "o'at", "@B2", "#dry"]
    cases = {f"+ 5g {name}": (1, "E3") for name in names}
    cases.update({"+ 5g": (1, "E3"), "- 1k  ": (1, "E3")})
    _expect_faults(build, cases)


def check_1_other_fields(build: Build) -> None:
    """P7: a field after the item that starts with neither `@` nor `#` is the fault E6."""
    _expect_faults(build, {text: (1, "E6") for text in [
        "+ 5g oat B2", "+ 5g oat dry", "+ 5g oat @B2 x", "- 5g oat #a !b", "+ 5g oat oat"]})


def check_1_shelves(build: Build) -> None:
    """P8: a shelf field gives the shelf, and an entry with no shelf field has the shelf A0."""
    _expect_entries(build, {
        "+ 5g oat @B2": [(1, "+", "oat", 5, "B2", ())],
        "+ 5g oat": [(1, "+", "oat", 5, "A0", ())],
        "- 5g oat @Z9 #a": [(1, "-", "oat", 5, "Z9", ("a",))],
        "= 5g oat @A0": [(1, "=", "oat", 5, "A0", ())],
    })


def check_1_bad_shelves(build: Build) -> None:
    """P8: a bad shelf field, a second one, and one after a tag field are the fault E4."""
    fields = ["@b2", "@B", "@2", "@B22", "@BB", "@", "@2B", "@ B2", "@@B2", "@B2 @C3", "@B2 @B2",
              "#dry @B2"]
    _expect_faults(build, {f"+ 5g oat {field}": (1, "E4") for field in fields})


def check_1_tags(build: Build) -> None:
    """P9: a tag is 1 to 8 lower-case letters, and a second use of a tag gives no tag."""
    _expect_entries(build, {
        "+ 5g oat #dry #a #dry #b": [(1, "+", "oat", 5, "A0", ("dry", "a", "b"))],
        "+ 5g oat #abcdefgh": [(1, "+", "oat", 5, "A0", ("abcdefgh",))],
        "- 1g oat @B2 #x #y": [(1, "-", "oat", 1, "B2", ("x", "y"))],
    })


def check_1_bad_tags(build: Build) -> None:
    """P9: a tag field of another form, and a tag field on a `=` line, are the fault E5."""
    fields = ["#", "#Dry", "#dry1", "#abcdefghi", "#d-y", "##dry", "#dry#x"]
    cases = {f"+ 5g oat {field}": (1, "E5") for field in fields}
    cases.update({"= 5g oat #dry": (1, "E5"), "= 5g oat @B2 #dry": (1, "E5")})
    _expect_faults(build, cases)


def check_1_moves(build: Build) -> None:
    """P10: a move has the kind `>`, no item, 0 grams, the target shelf, and the source tag."""
    _expect_entries(build, {
        "> B1 C2": [(1, ">", "", 0, "C2", ("B1",))],
        "+ 5g oat @Z9\n> Z9 A0": [(1, "+", "oat", 5, "Z9", ()), (2, ">", "", 0, "A0", ("Z9",))],
    })


def check_1_bad_moves(build: Build) -> None:
    """P10: a move without three fields is E6, checked first. A bad shelf or two equal shelves are E4."""
    cases = {text: (1, "E6") for text in [">", "> B1", "> B1 C2 D3", "> B1 C2 @D3", "> b1 c2 d3"]}
    cases.update({text: (1, "E4") for text in [
        "> b1 C2", "> B1 c2", "> @B1 C2", "> B1 @C2", "> B1 B1", "> 5g oat", "> B12 C2"]})
    _expect_faults(build, cases)


def check_1_first_fault_in_line(build: Build) -> None:
    """P11: the parser reads the fields from left to right, and raises for the first fault."""
    _expect_faults(build, {
        "* 0g Oat": (1, "E1"),
        "+ 0g Oat": (1, "E2"),
        "+ 5g Oat @b2": (1, "E3"),
        "+ 5g oat @b2 #X": (1, "E4"),
        "+ 5g oat #X @b2": (1, "E5"),
        "+ 5g oat x @b2": (1, "E6"),
        "= 5g oat #x @b2": (1, "E5"),
        "+ 5g oat #x @B2": (1, "E4"),
        "+ 5g oat @B2 @c3 #X": (1, "E4"),
        "> B1 B1 B1": (1, "E6"),
    })


def check_1_first_faulty_line(build: Build) -> None:
    """P11: the parser raises for the first line with a fault, with its number."""
    _expect_faults(build, {
        "+ 1g a\n;; c\n+ 0g b\n* x": (3, "E2"),
        "+ 1g a\n\n\n> B1 B1\n+ 1g Oat": (4, "E4"),
    })


# Stage 2: peb_store.py. A row is (kind, item, grams, shelf, tags), and its line is its place from 1.

def _put(grams: int, item: str, shelf: str = "A0", tags: tuple = ()) -> tuple:
    return ("+", item, grams, shelf, tags)


def _use(grams: int, item: str, shelf: str = "A0", tags: tuple = ()) -> tuple:
    return ("-", item, grams, shelf, tags)


def _count(grams: int, item: str) -> tuple:
    return ("=", item, grams, "A0", ())


def _move(source: str, target: str) -> tuple:
    return (">", "", 0, target, (source,))


def _entries_of(build: Build, rows: list) -> list:
    entry = build.module("peb_parse").Entry
    return [entry(line=line, kind=kind, item=item, grams=grams, shelf=shelf, tags=tags)
            for line, (kind, item, grams, shelf, tags) in enumerate(rows, 1)]


def _apply(build: Build, rows: list) -> dict:
    peb_store = build.module("peb_store")
    result = peb_store.apply(_entries_of(build, rows))
    assert isinstance(result, dict), f"apply({rows!r}) returns a {type(result).__name__}, not a dict"
    levels = {}
    for key, level in result.items():
        assert isinstance(level, peb_store.Level), f"apply({rows!r}): {key!r} maps to {level!r}, not a Level"
        assert isinstance(level.tags, tuple), f"apply({rows!r}): the tags of {key!r} are not a tuple"
        levels[key] = (level.grams, level.short, level.tags)
    return levels


def _expect_store(build: Build, cases: list) -> None:
    """Each case is (rows, levels): levels maps (shelf, item) to (grams, short, tags)."""
    def one(case: tuple) -> None:
        rows, want = case
        got = _apply(build, rows)
        assert got == want, f"apply({rows!r}): want {want!r}, got {got!r}"
    _collect(cases, one)


def _expect_store_faults(build: Build, cases: list) -> None:
    """Each case is (rows, line): apply raises PebbleError(line, "E7")."""
    peb_parse = build.module("peb_parse")

    def one(case: tuple) -> None:
        rows, line = case
        try:
            got = _apply(build, rows)
        except peb_parse.PebbleError as error:
            assert (error.line, error.code) == (line, "E7"), (
                f"apply({rows!r}): want the fault ({line}, 'E7'), got {(error.line, error.code)!r}")
            return
        raise AssertionError(f"apply({rows!r}) raises no PebbleError, and returns {got!r}")
    _collect(cases, one)


def check_2_empty_ledger(build: Build) -> None:
    """S1: no entries give an empty dict."""
    _expect_store(build, [([], {})])


def check_2_entries_in_order(build: Build) -> None:
    """S1: apply takes the entries in order."""
    _expect_store(build, [
        ([_count(10, "oat"), _put(5, "oat")], {("A0", "oat"): (15, 0, ())}),
        ([_put(5, "oat"), _count(10, "oat")], {("A0", "oat"): (10, 0, ())}),
    ])


def check_2_levels_apart(build: Build) -> None:
    """S1: each (shelf, item) pair has a level of its own."""
    _expect_store(build, [([_put(100, "oat"), _put(50, "oat", "B1"), _put(30, "rye")], {
        ("A0", "oat"): (100, 0, ()), ("B1", "oat"): (50, 0, ()), ("A0", "rye"): (30, 0, ())})])


def check_2_delivery_adds(build: Build) -> None:
    """S2: a delivery adds its grams to the level."""
    _expect_store(build, [([_put(300, "oat", tags=("dry",)), _put(200, "oat")],
                           {("A0", "oat"): (500, 0, ("dry",))})])


def check_2_delivery_tags_append(build: Build) -> None:
    """S2: each tag of a delivery that the level lacks goes to the end of its tags."""
    _expect_store(build, [([_put(10, "oat", tags=("b", "a")), _put(10, "oat", tags=("c", "a", "d"))],
                           {("A0", "oat"): (20, 0, ("b", "a", "c", "d"))})])


def check_2_delivery_pays_short(build: Build) -> None:
    """S2: a delivery pays the short first, and adds the grams that stay."""
    _expect_store(build, [
        ([_use(50, "oat"), _put(30, "oat")], {("A0", "oat"): (0, 20, ())}),
        ([_use(50, "oat"), _put(80, "oat")], {("A0", "oat"): (30, 0, ())}),
    ])


def check_2_delivery_pays_whole_short(build: Build) -> None:
    """S2, S7: a delivery that pays the whole short and adds no grams leaves no level."""
    _expect_store(build, [
        ([_use(50, "oat"), _put(50, "oat", tags=("x",))], {}),
        ([_use(50, "oat"), _put(50, "oat", tags=("x",)), _put(10, "oat")], {("A0", "oat"): (10, 0, ())}),
    ])


def check_2_use_takes(build: Build) -> None:
    """S3: a use takes its grams away from the level."""
    _expect_store(build, [([_put(100, "oat"), _use(30, "oat")], {("A0", "oat"): (70, 0, ())})])


def check_2_use_beyond_level(build: Build) -> None:
    """S3: a use of more grams than the level holds sets 0 grams, and grows the short."""
    _expect_store(build, [
        ([_put(100, "oat"), _use(130, "oat")], {("A0", "oat"): (0, 30, ())}),
        ([_put(100, "oat"), _use(130, "oat"), _use(20, "oat")], {("A0", "oat"): (0, 50, ())}),
    ])


def check_2_use_on_missing_level(build: Build) -> None:
    """S1, S3: a use of an item with no level grows the short by its grams."""
    _expect_store(build, [([_use(40, "oat", "B1")], {("B1", "oat"): (0, 40, ())})])


def check_2_spoil_keeps_short(build: Build) -> None:
    """S3: a use with the tag spoil never changes the short."""
    _expect_store(build, [
        ([_put(100, "oat"), _use(150, "oat", tags=("spoil",))], {}),
        ([_use(10, "oat"), _use(5, "oat", tags=("spoil",))], {("A0", "oat"): (0, 10, ())}),
        ([_put(100, "oat"), _use(30, "oat", tags=("old", "spoil"))], {("A0", "oat"): (70, 0, ())}),
        ([_use(30, "oat", tags=("spoil",))], {}),
    ])


def check_2_use_tags_stay_off(build: Build) -> None:
    """S3: no tag of a use goes to the level."""
    _expect_store(build, [
        ([_put(100, "oat", tags=("a",)), _use(10, "oat", tags=("b",))], {("A0", "oat"): (90, 0, ("a",))}),
        ([_use(10, "oat", tags=("b",))], {("A0", "oat"): (0, 10, ())}),
    ])


def check_2_count_sets_grams(build: Build) -> None:
    """S4: a count sets the grams and a short of 0, and the tags stay."""
    _expect_store(build, [
        ([_put(100, "oat", tags=("a",)), _use(300, "oat"), _count(40, "oat")], {("A0", "oat"): (40, 0, ("a",))}),
        ([_count(40, "oat")], {("A0", "oat"): (40, 0, ())}),
        ([_put(100, "oat", tags=("a", "b")), _count(7, "oat")], {("A0", "oat"): (7, 0, ("a", "b"))}),
    ])


def check_2_move_takes_levels(build: Build) -> None:
    """S5: a move takes each level of the source shelf to the target, and the source level goes."""
    rows = [_put(100, "oat", "B1", ("x",)), _put(50, "rye", "B1"), _put(20, "oat", "A0"), _move("B1", "C2")]
    _expect_store(build, [(rows, {
        ("C2", "oat"): (100, 0, ("x",)), ("C2", "rye"): (50, 0, ()), ("A0", "oat"): (20, 0, ())})])


def check_2_move_adds_grams_and_short(build: Build) -> None:
    """S5: the grams add and the short adds, and the move pays no short."""
    rows = [_use(30, "oat", "C2"), _put(50, "oat", "B1"), _use(20, "rye", "B1"), _use(5, "rye", "C2"),
            _put(40, "bean", "C2"), _put(60, "bean", "B1"), _move("B1", "C2")]
    _expect_store(build, [(rows, {
        ("C2", "oat"): (50, 30, ()), ("C2", "rye"): (0, 25, ()), ("C2", "bean"): (100, 0, ())})])


def check_2_move_tags_target_first(build: Build) -> None:
    """S5: the tags of the target come first, then each tag of the source that the target lacks."""
    rows = [_put(10, "oat", "C2", ("b", "c")), _put(10, "oat", "B1", ("a", "c", "d")), _move("B1", "C2")]
    _expect_store(build, [(rows, {("C2", "oat"): (20, 0, ("b", "c", "a", "d"))})])


def check_2_move_from_empty_shelf(build: Build) -> None:
    """S5: a move from a shelf with no level changes nothing, and a move to an empty shelf fills it."""
    _expect_store(build, [
        ([_put(10, "oat", tags=("x",)), _use(5, "rye"), _move("D4", "A0")],
         {("A0", "oat"): (10, 0, ("x",)), ("A0", "rye"): (0, 5, ())}),
        ([_put(10, "oat", "B1"), _move("B1", "D4")], {("D4", "oat"): (10, 0, ())}),
    ])


def check_2_cap_delivery(build: Build) -> None:
    """S6: a delivery that makes one shelf hold more than 20000 grams is the fault E7."""
    _expect_store(build, [
        ([_put(20000, "oat")], {("A0", "oat"): (20000, 0, ())}),
        ([_put(15000, "oat"), _put(5000, "rye")], {("A0", "oat"): (15000, 0, ()), ("A0", "rye"): (5000, 0, ())}),
        ([_put(15000, "oat"), _put(15000, "oat", "B1")],
         {("A0", "oat"): (15000, 0, ()), ("B1", "oat"): (15000, 0, ())}),
    ])
    _expect_store_faults(build, [
        ([_put(15000, "oat"), _put(5000, "rye"), _put(1, "bean")], 3),
        ([_put(15000, "oat"), _put(5001, "oat")], 2),
        ([_put(20001, "oat")], 1),
    ])


def check_2_cap_counts_paid_grams(build: Build) -> None:
    """S6: for a delivery, only the grams that stay after the short is paid count."""
    _expect_store(build, [([_put(19800, "oat"), _use(500, "rye"), _put(700, "rye")],
                           {("A0", "oat"): (19800, 0, ()), ("A0", "rye"): (200, 0, ())})])
    _expect_store_faults(build, [([_put(19800, "oat"), _use(500, "rye"), _put(701, "rye")], 3)])


def check_2_cap_count(build: Build) -> None:
    """S6: a count that makes one shelf hold more than 20000 grams is the fault E7."""
    _expect_store(build, [
        ([_put(15000, "oat"), _count(19000, "oat")], {("A0", "oat"): (19000, 0, ())}),
        ([_put(15000, "oat"), _count(5000, "rye")], {("A0", "oat"): (15000, 0, ()), ("A0", "rye"): (5000, 0, ())}),
    ])
    _expect_store_faults(build, [([_put(15000, "oat"), _use(3, "bean"), _count(5001, "rye")], 3)])


def check_2_cap_move(build: Build) -> None:
    """S6: a move that makes one shelf hold more than 20000 grams is the fault E7."""
    _expect_store(build, [
        ([_put(12000, "oat", "B1"), _put(8000, "oat"), _move("B1", "A0")], {("A0", "oat"): (20000, 0, ())}),
        ([_put(20000, "oat"), _use(50, "rye", "B1"), _move("B1", "A0")],
         {("A0", "oat"): (20000, 0, ()), ("A0", "rye"): (0, 50, ())}),
    ])
    _expect_store_faults(build, [([_put(12000, "oat", "B1"), _put(8001, "rye"), _move("B1", "A0")], 3)])


def check_2_zero_level_goes(build: Build) -> None:
    """S7: a level with 0 grams and 0 short goes from the result, with its tags."""
    _expect_store(build, [
        ([_put(100, "oat"), _use(100, "oat")], {}),
        ([_put(100, "oat", tags=("a",)), _use(100, "oat"), _put(50, "oat", tags=("b",))],
         {("A0", "oat"): (50, 0, ("b",))}),
        ([_put(100, "oat"), _put(10, "rye"), _use(100, "oat")], {("A0", "rye"): (10, 0, ())}),
    ])


# Stage 3: peb_report.py. A level is (grams, short, tags).

def _report(build: Build, levels: dict, **options: int) -> list:
    peb_store = build.module("peb_store")
    store = {key: peb_store.Level(grams=grams, short=short, tags=tags)
             for key, (grams, short, tags) in levels.items()}
    lines = build.module("peb_report").report(store, **options)
    assert isinstance(lines, list), f"report({levels!r}) returns a {type(lines).__name__}, not a list"
    return lines


def _expect_report(build: Build, cases: list) -> None:
    """Each case is (levels, options, lines)."""
    def one(case: tuple) -> None:
        levels, options, want = case
        got = _report(build, levels, **options)
        assert got == want, f"report({levels!r}, {options!r}): want {want!r}, got {got!r}"
    _collect(cases, one)


HUT = (";; the stock of the hut\n"
       "+ 2.5k flour @B1 #dry\n"
       "+ 12h oat-meal #dry #bulk\n"
       "- 300g oat-meal\n"
       "> B1 A2\n"
       "= 640g salt @A2\n")
HUT_REPORT = ["A0 oat-meal 180g LOW #bulk #dry", "A2 flour 2.5k #dry", "A2 salt 640g",
              "total 3.3k on 2 shelves"]


def _command(build: Build, ledger: str | None, *options: str, path: str = "") -> tuple:
    """Run `peb_report.py <file> [options]`, and return (status, stdout lines, stderr, file).

    With `ledger` None, no file exists. With `path`, the file argument is that path.
    """
    report = build.module("peb_report")
    with tempfile.TemporaryDirectory() as folder:
        file = path or str(Path(folder) / "hut.ledger")
        if ledger is not None:
            Path(file).write_text(ledger)
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
        env.pop("PYTHONPATH", None)
        with _paused_limit():
            done = subprocess.run([sys.executable, report.__file__, file, *options], cwd=folder, env=env,
                                  capture_output=True, text=True, timeout=COMMAND_SECONDS)
    return done.returncode, done.stdout.splitlines(), done.stderr.strip(), file


def check_3_grams_text(build: Build) -> None:
    """R1: an amount below 1000 grams is the grams and `g`."""
    _expect_report(build, [({("A0", "oat"): (640, 0, ()), ("A0", "rye"): (999, 0, ()), ("A0", "bean"): (1, 0, ())},
                            {"low": 1}, ["A0 bean 1g", "A0 oat 640g", "A0 rye 999g", "total 1.6k on 1 shelves"])])


def check_3_k_text_cut_down(build: Build) -> None:
    """R1: an amount of 1000 grams or more is in k, cut down to one decimal, with no decimal 0."""
    texts = {1000: "1k", 1050: "1k", 1100: "1.1k", 1999: "1.9k", 2040: "2k", 12500: "12.5k",
             19999: "19.9k", 20000: "20k"}
    _expect_report(build, [({("A0", "oat"): (grams, 0, ())}, {"low": 1},
                            [f"A0 oat {text}", f"total {text} on 1 shelves"]) for grams, text in texts.items()])


def check_3_none_text(build: Build) -> None:
    """R1: 0 grams is `none`."""
    _expect_report(build, [({("A0", "oat"): (0, 50, ())}, {}, ["A0 oat none SHORT 50g", "total none on 1 shelves"])])


def check_3_low_word(build: Build) -> None:
    """R2: LOW follows a level with more than 0 grams and fewer than 500."""
    levels = {("A0", "a"): (499, 0, ()), ("A0", "b"): (500, 0, ()), ("A0", "c"): (1, 0, ()), ("A0", "d"): (0, 5, ())}
    _expect_report(build, [(levels, {}, ["A0 d none SHORT 5g", "A0 a 499g LOW", "A0 b 500g", "A0 c 1g LOW",
                                         "total 1k on 1 shelves"])])


def check_3_low_argument(build: Build) -> None:
    """R2: the argument low sets the limit of LOW."""
    _expect_report(build, [({("A0", "oat"): (999, 0, ()), ("A0", "rye"): (1000, 0, ())}, {"low": 1000},
                            ["A0 oat 999g LOW", "A0 rye 1k", "total 1.9k on 1 shelves"])])


def check_3_words_in_order(build: Build) -> None:
    """R2: the words are LOW, then SHORT and its amount, then each tag."""
    _expect_report(build, [({("B2", "oat"): (100, 1999, ("z", "a"))}, {},
                            ["B2 oat 100g LOW SHORT 1.9k #a #z", "total 100g on 1 shelves"])])


def check_3_tags_alphabetical(build: Build) -> None:
    """R2: the tags are in alphabetical order, each as `#<tag>`."""
    _expect_report(build, [({("A0", "oat"): (600, 0, ("dry", "bulk", "cold"))}, {},
                            ["A0 oat 600g #bulk #cold #dry", "total 600g on 1 shelves"])])


def check_3_shelf_order(build: Build) -> None:
    """R3: the shelves are in the order of the digit, and then of the letter."""
    levels = {(shelf, "oat"): (600, 0, ()) for shelf in ["B1", "A2", "A1", "C1", "Z0"]}
    _expect_report(build, [(levels, {}, ["Z0 oat 600g", "A1 oat 600g", "B1 oat 600g", "C1 oat 600g", "A2 oat 600g",
                                         "total 3k on 5 shelves"])])


def check_3_short_first(build: Build) -> None:
    """R3: on one shelf, each level with a short comes first."""
    levels = {("A1", "rye"): (0, 5, ()), ("A1", "oat"): (600, 0, ()), ("A1", "bean"): (600, 0, ()),
              ("A1", "apple"): (10, 3, ())}
    _expect_report(build, [(levels, {}, ["A1 apple 10g LOW SHORT 3g", "A1 rye none SHORT 5g", "A1 bean 600g",
                                         "A1 oat 600g", "total 1.2k on 1 shelves"])])


def check_3_item_order(build: Build) -> None:
    """R3: then the items are in the order of Python's str compare."""
    levels = {("A0", item): (600, 0, ()) for item in ["oat2", "oatmeal", "oat-meal", "oat"]}
    _expect_report(build, [(levels, {}, ["A0 oat 600g", "A0 oat-meal 600g", "A0 oat2 600g", "A0 oatmeal 600g",
                                         "total 2.4k on 1 shelves"])])


def check_3_total_line(build: Build) -> None:
    """R4: the last line has the sum of the grams, and the count of the shelves with a level."""
    levels = {("A0", "oat"): (640, 0, ()), ("B1", "flour"): (1500, 0, ()), ("C1", "rice"): (0, 1000, ())}
    _expect_report(build, [(levels, {}, ["A0 oat 640g", "B1 flour 1.5k", "C1 rice none SHORT 1k",
                                         "total 2.1k on 3 shelves"])])


def check_3_total_counts_shelves(build: Build) -> None:
    """R4: a shelf with two levels counts one time."""
    levels = {("A0", "oat"): (600, 0, ()), ("A0", "rye"): (600, 0, ()), ("B1", "oat"): (600, 0, ())}
    _expect_report(build, [(levels, {}, ["A0 oat 600g", "A0 rye 600g", "B1 oat 600g", "total 1.8k on 2 shelves"])])


def check_3_empty_store(build: Build) -> None:
    """R4: the report of an empty store is one line."""
    _expect_report(build, [({}, {}, ["total none on 0 shelves"])])


def check_3_command_report(build: Build) -> None:
    """R5: the command prints the report of the file, and exits 0."""
    status, lines, _, _ = _command(build, HUT)
    assert (status, lines) == (0, HUT_REPORT), f"want status 0 and {HUT_REPORT!r}, got {status} and {lines!r}"


def check_3_command_short_exits_1(build: Build) -> None:
    """R5: the command exits 1 when a line holds SHORT."""
    status, lines, _, _ = _command(build, HUT + "- 1k rice @C1\n")
    want = [HUT_REPORT[0], "C1 rice none SHORT 1k", *HUT_REPORT[1:3], "total 3.3k on 3 shelves"]
    assert (status, lines) == (1, want), f"want status 1 and {want!r}, got {status} and {lines!r}"


def check_3_command_low_option(build: Build) -> None:
    """R5: the option --low sets the limit of LOW."""
    status, lines, _, _ = _command(build, HUT, "--low", "1000")
    want = [HUT_REPORT[0], HUT_REPORT[1], "A2 salt 640g LOW", HUT_REPORT[3]]
    assert (status, lines) == (0, want), f"want status 0 and {want!r}, got {status} and {lines!r}"


def check_3_command_parse_error(build: Build) -> None:
    """R5: on a fault of the parser, the command prints the error to stderr only, and exits 2."""
    got = _command(build, "+ 5g oat\n;; x\n+ 0g rye\n")[:3]
    want = (2, [], "error: line 3: E2")
    assert got == want, f"want {want!r}, got {got!r}"


def check_3_command_store_error(build: Build) -> None:
    """R5: on a fault of the store, the command prints the error to stderr only, and exits 2."""
    got = _command(build, "+ 15k oat\n+ 6k rye\n")[:3]
    want = (2, [], "error: line 2: E7")
    assert got == want, f"want {want!r}, got {got!r}"


def check_3_command_no_file(build: Build) -> None:
    """R5: with no file, the command prints `error: no file <file>` to stderr, and exits 3."""
    status, lines, error, file = _command(build, None)
    want = (3, [], f"error: no file {file}")
    assert (status, lines, error) == want, f"want {want!r}, got {(status, lines, error)!r}"


def check_3_command_folder_is_no_file(build: Build) -> None:
    """R5: a folder is a file that the command cannot read: it exits 3."""
    with tempfile.TemporaryDirectory() as folder:
        status, lines, error, file = _command(build, None, path=folder)
    want = (3, [], f"error: no file {file}")
    assert (status, lines, error) == want, f"want {want!r}, got {(status, lines, error)!r}"


def _checks(stage: int | None) -> list:
    prefix = f"check_{stage}_" if stage else "check_"
    return [value for name, value in globals().items() if name.startswith(prefix)]


def _run(check: Callable, build: Build) -> str | None:
    """Run one check, and return the cause of its failure, or None when it passes."""
    try:
        with _limit(CHECK_SECONDS), contextlib.redirect_stdout(io.StringIO()):
            check(build)
    except (Exception, SystemExit, CheckTimeout) as error:
        return f"{type(error).__name__}: {error}"
    return None


def main(argv: list | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the hidden checks of Pebble on a build folder.")
    parser.add_argument("build", type=Path, help="the folder with peb_parse.py, peb_store.py, and peb_report.py")
    parser.add_argument("--stage", type=int, choices=(1, 2, 3), help="run only the checks of one module")
    args = parser.parse_args(argv)
    sys.dont_write_bytecode = True
    build = Build(args.build)
    build.load()
    checks = _checks(args.stage)
    passed = 0
    for check in checks:
        cause = _run(check, build)
        if cause is None:
            passed += 1
            continue
        print(f"failed: {check.__name__}", flush=True)
        print(f"  {check.__name__}: {cause}", file=sys.stderr, flush=True)
    print(f"hidden: {passed} of {len(checks)} checks pass")
    return 0 if passed == len(checks) else 1


if __name__ == "__main__":
    sys.exit(main())
