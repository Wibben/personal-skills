"""Read the text of a Pebble ledger file into entries, by rules P1 to P11 of SPEC.md."""

from __future__ import annotations

import re
from typing import NamedTuple

_UNITS = {"g": 1, "h": 40, "k": 1000, "s": 12500}
_AMOUNT = re.compile(r"([1-9][0-9]{0,3})([ghks])|(0|[1-9][0-9]{0,3})\.([0-9])k")
_ITEM = re.compile(r"[a-z]([a-z0-9-]{0,14}[a-z0-9])?")
_SHELF = re.compile(r"[A-Z][0-9]")
_TAG = re.compile(r"#[a-z]{1,8}")
_FIELD_GAP = re.compile(r"[ \t]+")


class Entry(NamedTuple):
    line: int
    kind: str
    item: str
    grams: int
    shelf: str
    tags: tuple[str, ...]


class PebbleError(Exception):
    """A fault of a ledger: its text is `line <line>: <code>`."""

    def __init__(self, line: int, code: str) -> None:
        super().__init__(f"line {line}: {code}")
        self.line = line
        self.code = code


class _LineFault(Exception):
    """The code of a fault of one line, before `parse` adds the line number."""


def _grams(field: str) -> int | None:
    """Return the grams of an amount field, or None when the field has another form (P5)."""
    match = _AMOUNT.fullmatch(field)
    if match is None:
        return None
    number, unit, whole, tenth = match.groups()
    if unit:
        return int(number) * _UNITS[unit]
    return int(whole) * 1000 + int(tenth) * 100


def _move(fields: list[str]) -> tuple:
    """Read a move line `> <source> <target>` (P10)."""
    if len(fields) != 3:
        raise _LineFault("E6")
    source, target = fields[1], fields[2]
    if not _SHELF.fullmatch(source) or not _SHELF.fullmatch(target) or source == target:
        raise _LineFault("E4")
    return (">", "", 0, target, (source,))


def _entry(fields: list[str]) -> tuple:
    """Read an entry line `<sign> <amount> <item> [@<shelf>] [#<tag>]...` (P4 to P9)."""
    kind = fields[0]
    grams = _grams(fields[1]) if len(fields) > 1 else None
    if not grams:
        raise _LineFault("E2")
    if len(fields) < 3 or not _ITEM.fullmatch(fields[2]):
        raise _LineFault("E3")
    shelf = None
    tags: list[str] = []
    for field in fields[3:]:
        if field.startswith("@"):
            if tags or shelf is not None or not _SHELF.fullmatch(field[1:]):
                raise _LineFault("E4")
            shelf = field[1:]
        elif field.startswith("#"):
            if kind == "=" or not _TAG.fullmatch(field):
                raise _LineFault("E5")
            if field[1:] not in tags:
                tags.append(field[1:])
        else:
            raise _LineFault("E6")
    return (kind, fields[2], grams, shelf or "A0", tuple(tags))


def _read_line(text: str) -> tuple | None:
    """Return (kind, item, grams, shelf, tags) of one line, or None for a blank line or a comment.

    Raises:
        _LineFault: the code of the first fault of the line.
    """
    body = text.strip(" \t")
    if not body or body.startswith(";;"):
        return None
    fields = _FIELD_GAP.split(body)
    if fields[0] == ">":
        return _move(fields)
    if fields[0] not in ("+", "-", "="):
        raise _LineFault("E1")
    return _entry(fields)


def parse(text: str) -> list[Entry]:
    """Return the entries of a ledger text in file order.

    Raises:
        PebbleError: the first fault, with the number of its line.
    """
    entries = []
    for number, line in enumerate(text.split("\n"), 1):
        try:
            fields = _read_line(line)
        except _LineFault as fault:
            raise PebbleError(number, str(fault)) from None
        if fields is not None:
            entries.append(Entry(number, *fields))
    return entries
