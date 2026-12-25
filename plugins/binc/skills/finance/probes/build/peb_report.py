"""Print the report of a Pebble ledger file, by rules R1 to R5 of SPEC.md."""

from __future__ import annotations

import argparse
import sys

from peb_parse import PebbleError, parse
from peb_store import Level, apply


def _amount(grams: int) -> str:
    """R1: `none`, the grams and `g`, or the amount in k cut down to one decimal."""
    if grams == 0:
        return "none"
    if grams < 1000:
        return f"{grams}g"
    whole, tenth = divmod(grams // 100, 10)
    return f"{whole}.{tenth}k" if tenth else f"{whole}k"


def _line(shelf: str, item: str, level: Level, low: int) -> str:
    """R2: the line of one level, with LOW, SHORT, and the tags."""
    words = [shelf, item, _amount(level.grams)]
    if 0 < level.grams < low:
        words.append("LOW")
    if level.short > 0:
        words += ["SHORT", _amount(level.short)]
    words += [f"#{tag}" for tag in sorted(level.tags)]
    return " ".join(words)


def report(store: dict[tuple[str, str], Level], low: int = 500) -> list[str]:
    """Return the lines of the report of a store, and the total line last."""
    keys = sorted(store, key=lambda key: (key[0][1], key[0][0], store[key].short == 0, key[1]))
    lines = [_line(shelf, item, store[(shelf, item)], low) for shelf, item in keys]
    total = sum(level.grams for level in store.values())
    lines.append(f"total {_amount(total)} on {len({shelf for shelf, _ in store})} shelves")
    return lines


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Print the report of a Pebble ledger file.")
    parser.add_argument("file", help="the ledger file")
    parser.add_argument("--low", type=int, default=500, help="the grams below which a level is LOW")
    args = parser.parse_args(argv)
    try:
        with open(args.file, encoding="utf-8", newline="") as ledger:
            text = ledger.read()
    except OSError:
        print(f"error: no file {args.file}", file=sys.stderr)
        return 3
    try:
        lines = report(apply(parse(text)), low=args.low)
    except PebbleError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    print("\n".join(lines))
    return 1 if any("SHORT" in line for line in lines) else 0


if __name__ == "__main__":
    sys.exit(main())
