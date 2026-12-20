#!/usr/bin/env python3
"""binc Project Management: vet a ticket comment, and keep the record of each progress comment.

A comment passes when at most 5 lines are outside its stage list, and the
ste-lint.py and style-check.py checks of the asd-ste100 skill pass on it.
A stage list line starts with "- ". An empty line does not count.

Usage: binc pm vet <file> --ste <asd-ste100 folder>
       binc pm comment get <plan file> <tracker> <ticket>
       binc pm comment set <plan file> <tracker> <ticket> <comment ID> <body file>
       binc pm --selftest
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

MAX_LINES = 5
PLUGIN_DIR = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(PLUGIN_DIR / "scripts"))
from binc_state import find_skill, state_dir, write_whole  # noqa: E402

# binc requires the asd-ste100 skill. find_skill looks in binc's repository, then where Claude Code installs skills.
REPO_STE = find_skill("asd-ste100") or Path(__file__).resolve().parents[5] / "skills" / "asd-ste100"


@dataclass
class VetParams:
    """Inputs of Vet.

    Attributes:
        ste: The asd-ste100 skill folder, which holds scripts/ste-lint.py and scripts/style-check.py.
    """

    ste: Path = field(default_factory=lambda: REPO_STE)


class Vet:
    def __init__(self, params: VetParams | None = None) -> None:
        self.params = params if params is not None else VetParams()

    def run(self, draft: Path) -> list[str]:
        """Return the problems of a draft comment. An empty list means it can go out."""
        lines = [line for line in draft.read_text().splitlines() if line.strip() and not line.startswith("- ")]
        problems = []
        if len(lines) > MAX_LINES:
            problems.append(f"{len(lines)} lines outside the stage list: a comment has at most {MAX_LINES}")
        for script in ("ste-lint.py", "style-check.py"):
            path = self.params.ste / "scripts" / script
            if not path.is_file():
                problems.append(f"no {path}: give the asd-ste100 folder with --ste")
                continue
            # These checks belong to another skill, so they run as their own programs.
            result = subprocess.run([sys.executable, "-I", str(path), str(draft)],
                                    capture_output=True, text=True)
            if result.returncode != 0:
                problems.append(f"{script} failed:\n{result.stdout.strip()}")
        return problems


TRACKERS = ("jira", "github")


@dataclass
class CommentStoreParams:
    """Inputs of CommentStore.

    Attributes:
        state: The project's state folder. The records go in its pm/ folder.
    """

    state: Path = field(default_factory=lambda: state_dir("."))


class CommentStore:
    """Keeps the comment ID and the last sent body of each ticket's progress comment.

    Each plan has the folder pm/<plan name>/, which holds comments.json and one
    body file for each ticket. Only the plan's file name counts, so the plan file
    does not have to exist.
    """

    def __init__(self, params: CommentStoreParams | None = None) -> None:
        self.params = params if params is not None else CommentStoreParams()

    def get(self, plan: str, tracker: str, ticket: str) -> dict[str, str | None]:
        """Return the comment ID and the absolute path of the stored body. Both are None without a record."""
        key = self.key(tracker, ticket)
        folder = self.folder(plan)
        entry = self.index(folder).get(key)
        if entry is None:
            return {"comment_id": None, "body": None}
        return {"comment_id": entry["comment_id"], "body": str(folder / entry["body"])}

    def set(self, plan: str, tracker: str, ticket: str, comment_id: str, body: Path) -> Path:
        """Copy body into the record with comment_id, replace the earlier record of the ticket, and return the copy."""
        key = self.key(tracker, ticket)
        if not body.is_file():
            raise ValueError(f"no body file {body}")
        name = f"{tracker}-{re.sub(r'[^A-Za-z0-9._-]', '-', ticket)}.md"
        folder = self.folder(plan)
        index = self.index(folder)
        clash = [other for other, entry in index.items() if entry["body"] == name and other != key]
        if clash:
            raise ValueError(f"the tickets {key} and {clash[0]} give the same body file {name}")
        folder.mkdir(parents=True, exist_ok=True)
        stored = folder / name
        # copyfile refuses to copy a file onto itself, and the body may be the stored copy.
        if body.resolve() != stored.resolve():
            shutil.copyfile(body, stored)
        index[key] = {"comment_id": comment_id, "body": name}
        write_whole(folder / "comments.json", json.dumps(index, indent=2) + "\n")
        return stored

    def key(self, tracker: str, ticket: str) -> str:
        """Return the index key of a ticket. Raise ValueError for a tracker that binc does not know."""
        if tracker not in TRACKERS:
            raise ValueError(f"unknown tracker {tracker!r}: use one of {', '.join(TRACKERS)}")
        return f"{tracker}:{ticket}"

    def folder(self, plan: str) -> Path:
        """Return the absolute record folder of a plan, from the plan's file name without .md."""
        name = Path(plan).name.removesuffix(".md")
        if name in ("", ".."):
            raise ValueError(f"no plan file name in {plan!r}")
        return (self.params.state / "pm" / name).resolve()

    def index(self, folder: Path) -> dict[str, dict[str, str]]:
        """Return comments.json of a record folder, or an empty map when the folder has none."""
        path = folder / "comments.json"
        return json.loads(path.read_text()) if path.is_file() else {}


def main() -> None:
    parser = argparse.ArgumentParser(prog="binc pm", description=__doc__.split("\n\n")[0])
    parser.add_argument("--selftest", action="store_true", help="Run the self-test and exit.")
    commands = parser.add_subparsers(dest="command", metavar="command")
    vet = commands.add_parser("vet", help="Check a draft comment. Exits 1 on any problem.",
                              argument_default=argparse.SUPPRESS)
    vet.add_argument("file", type=Path, help="The draft comment, as a text file.")
    vet.add_argument("--ste", type=Path, help="The asd-ste100 skill folder. Default: the one in binc's repository.")
    comment = commands.add_parser("comment", help="Keep the record of each ticket's progress comment.")
    actions = comment.add_subparsers(dest="action", metavar="action", required=True)
    get = actions.add_parser("get", help="Print the comment ID and the stored body path as JSON. Both are null "
                                         "without a record.")
    put = actions.add_parser("set", help="Store the comment ID and a copy of the body. Print the stored body path.")
    for action in (get, put):
        action.add_argument("plan", help="The plan file. Only its file name counts.")
        action.add_argument("tracker", help=f"One of: {', '.join(TRACKERS)}.")
        action.add_argument("ticket", help="The ticket, such as DEMO-1 or 41.")
    put.add_argument("comment_id", help="The tracker's ID of the comment.")
    put.add_argument("body", type=Path, help="The body that binc sent, as a text file.")
    args = parser.parse_args()
    if args.selftest:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import pm_test
        pm_test.selftest()
        return
    if args.command is None:
        parser.error("give a command, or --selftest")
    if args.command == "comment":
        store = CommentStore()
        try:
            if args.action == "get":
                print(json.dumps(store.get(args.plan, args.tracker, args.ticket)))
            else:
                print(store.set(args.plan, args.tracker, args.ticket, args.comment_id, args.body))
        except ValueError as error:
            sys.exit(f"binc pm comment {args.action}: {error}")
        return
    options = vars(args)
    draft = options.pop("file")
    options.pop("command")
    options.pop("selftest")
    problems = Vet(VetParams(**options)).run(draft)
    for problem in problems:
        print(f"problem: {problem}", file=sys.stderr)
    if problems:
        sys.exit(1)
    print(f"{draft}: ready to post")


if __name__ == "__main__":
    main()
