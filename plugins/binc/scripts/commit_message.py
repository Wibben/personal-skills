#!/usr/bin/env python3
"""Check the length limits of a commit message, and print one long: line for each limit that it breaks.

Usage: commit_message.py check FILE | check - | --selftest
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

# The same limits as the Record Clerk of workflow.js. A change to one changes the other.
SUMMARY_LIMIT = 72
LINE_LIMIT = 80
BULLET_LIMIT = 4
BULLET_LINES_LIMIT = 3


def message_faults(text: str) -> list[str]:
    """Return one fault text for each limit that the message breaks, or an empty list.

    A message that is empty, or that holds only white space, has the one fault "the message is empty".
    A bullet starts at a line that starts with "- ", and it ends before the next bullet or the next empty line.
    Line numbers and bullet numbers count from 1.
    """
    if not text.strip():
        return ["the message is empty"]
    lines = text.splitlines()
    faults: list[str] = []
    if len(lines[0]) > SUMMARY_LIMIT:
        faults.append(f"summary: {len(lines[0])} characters, limit {SUMMARY_LIMIT}")
    # The line count of each bullet, and whether the line before is in a bullet.
    bullets: list[int] = []
    in_bullet = False
    for number, line in enumerate(lines[1:], start=2):
        if len(line) > LINE_LIMIT:
            faults.append(f"line {number}: {len(line)} columns, limit {LINE_LIMIT}")
        if line.startswith("- "):
            bullets.append(1)
            in_bullet = True
        elif not line.strip():
            in_bullet = False
        elif in_bullet:
            bullets[-1] += 1
    if len(bullets) > BULLET_LIMIT:
        faults.append(f"bullets: {len(bullets)}, limit {BULLET_LIMIT}")
    for number, count in enumerate(bullets, start=1):
        if count > BULLET_LINES_LIMIT:
            faults.append(f"bullet {number}: {count} lines, limit {BULLET_LINES_LIMIT}")
    return faults


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0], argument_default=argparse.SUPPRESS)
    parser.add_argument("--selftest", action="store_true", help="Run the self-test, and read no message.")
    commands = parser.add_subparsers(dest="command")
    check = commands.add_parser("check", argument_default=argparse.SUPPRESS,
                                help="Print one long: line for each limit that the message breaks. Exit 1 when one "
                                     "breaks.")
    check.add_argument("file", metavar="FILE", help="File of the commit message, or - to read it from stdin.")
    args = vars(parser.parse_args())
    if args.pop("selftest", False):
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import commit_message_test
        commit_message_test.selftest()
        return
    if args.pop("command", None) is None:
        parser.error("give check or --selftest")
    file = args["file"]
    try:
        text = sys.stdin.read() if file == "-" else Path(file).read_text()
    except (OSError, UnicodeDecodeError):
        sys.exit(f"commit_message: cannot read {file}")
    faults = message_faults(text)
    for fault in faults:
        print(f"long: {fault}")
    if faults:
        sys.exit(1)
    print("commit_message: within the limits")


if __name__ == "__main__":
    main()
