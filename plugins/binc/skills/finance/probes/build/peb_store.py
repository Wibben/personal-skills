"""Apply the entries of a Pebble ledger to the stock of each shelf, by rules S1 to S7 of SPEC.md."""

from __future__ import annotations

from typing import NamedTuple

from peb_parse import Entry, PebbleError

_SHELF_GRAMS = 20000


class Level(NamedTuple):
    grams: int
    short: int
    tags: tuple[str, ...]


_EMPTY = Level(0, 0, ())


def _joined(first: tuple[str, ...], second: tuple[str, ...]) -> tuple[str, ...]:
    """Return the tags of `first`, and then each tag of `second` that `first` lacks."""
    return first + tuple(tag for tag in second if tag not in first)


def _delivery(level: Level, entry: Entry) -> Level:
    """S2: pay the short first, then add the grams that stay, and add the new tags."""
    paid = min(level.short, entry.grams)
    return Level(level.grams + entry.grams - paid, level.short - paid, _joined(level.tags, entry.tags))


def _use(level: Level, entry: Entry) -> Level:
    """S3: take the grams away, and grow the short by the grams that the level lacks."""
    taken = min(level.grams, entry.grams)
    short = level.short if "spoil" in entry.tags else level.short + entry.grams - taken
    return Level(level.grams - taken, short, level.tags)


def _apply_one(levels: dict, entry: Entry) -> None:
    """Change `levels` by one entry."""
    if entry.kind == ">":
        source = entry.tags[0]
        for shelf, item in [key for key in levels if key[0] == source]:
            moved = levels.pop((shelf, item))
            there = levels.get((entry.shelf, item), _EMPTY)
            levels[(entry.shelf, item)] = Level(there.grams + moved.grams, there.short + moved.short,
                                                _joined(there.tags, moved.tags))
        return
    key = (entry.shelf, entry.item)
    level = levels.get(key, _EMPTY)
    if entry.kind == "+":
        levels[key] = _delivery(level, entry)
    elif entry.kind == "-":
        levels[key] = _use(level, entry)
    else:
        levels[key] = Level(entry.grams, 0, level.tags)


def apply(entries: list[Entry]) -> dict[tuple[str, str], Level]:
    """Return the level of each (shelf, item) pair after the entries, in order.

    Raises:
        PebbleError: E7 when an entry makes one shelf hold more than 20000 grams.
    """
    levels: dict[tuple[str, str], Level] = {}
    for entry in entries:
        _apply_one(levels, entry)
        if sum(level.grams for (where, _), level in levels.items() if where == entry.shelf) > _SHELF_GRAMS:
            raise PebbleError(entry.line, "E7")
        levels = {key: level for key, level in levels.items() if level.grams or level.short}
    return levels
