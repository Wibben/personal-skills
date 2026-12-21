#!/usr/bin/env python3
"""Amend HEAD, and link each HR task record of the old commit to the new commit.

Usage: commit_amend.py [--repo DIR] [--all] [--message FILE] | --selftest
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

PLUGIN_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN_DIR / "scripts"))
sys.path.insert(0, str(PLUGIN_DIR / "skills" / "hr" / "scripts"))
from binc_state import state_dir, write_whole  # noqa: E402
from hr import Hr, HrParams  # noqa: E402

# The map file of Hr.remap, relative to the state folder. Each amend writes it again.
MAP_FILE = Path("handoffs") / "amend-map.json"


@dataclass
class CommitAmendParams:
    """Inputs of CommitAmend.

    Attributes:
        repo: A worktree of the repository. The amend changes its HEAD.
        all: Stage each change of the worktree before the amend, as git add -A does.
        message: File of the new commit message. None keeps the old message.
    """

    repo: Path = field(default_factory=Path.cwd)
    all: bool = False
    message: Path | None = None


class CommitAmendError(Exception):
    """A failure of CommitAmend. Its text is the reason, without the commit_amend: prefix."""


class CommitAmend:
    def __init__(self, params: CommitAmendParams | None = None) -> None:
        self.params = params if params is not None else CommitAmendParams()

    def run(self) -> None:
        """Amend HEAD, write the map of the old hash to the new hash, and remap the task records of the old hash.

        A HEAD that a remote branch holds, or a message file that does not exist, raises CommitAmendError and changes
        nothing. A failed map write or remap raises CommitAmendError after the amend. After a failed remap, the map
        file stays for a new remap.
        """
        if not self.git("rev-list", "-1", "HEAD", "--not", "--remotes"):
            raise CommitAmendError("a remote branch holds HEAD, so the amend would change a pushed commit")
        message = self.params.message
        if message is not None and not message.is_file():
            raise CommitAmendError(f"the message file {message} does not exist")
        old = self.git("rev-parse", "HEAD")
        if self.params.all:
            self.git("add", "-A")
        self.git("commit", "-q", "--amend", *(["-F", str(message.resolve())] if message is not None else ["--no-edit"]))
        new = self.git("rev-parse", "HEAD")
        old_short, new_short = (self.git("rev-parse", "--short", commit) for commit in (old, new))
        print(f"commit_amend: {old_short} -> {new_short}", flush=True)
        state = state_dir(self.params.repo)
        map_file = state / MAP_FILE
        try:
            map_file.parent.mkdir(parents=True, exist_ok=True)
            write_whole(map_file, json.dumps({"map": {old: new}}, indent=2) + "\n")
        except OSError as error:
            raise CommitAmendError(f"HEAD is {new_short}, but the map file {map_file} cannot be written: "
                                   f"{error.strerror}. No task record moved") from error
        try:
            count = Hr(HrParams(state=state)).remap(map_file)[1]
        except (OSError, ValueError) as error:
            raise CommitAmendError(f"HEAD is {new_short}, but the remap of the task records failed: {error}. The map "
                                   f"file {map_file} stays for a new remap") from error
        print(f"commit_amend: remapped {count} task records")

    def git(self, *args: str) -> str:
        """Run git in the repo, and return its stripped stdout. A failure raises CalledProcessError."""
        return subprocess.run(["git", "-C", str(self.params.repo), *args], capture_output=True, text=True,
                              check=True).stdout.strip()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0], argument_default=argparse.SUPPRESS)
    parser.add_argument("--selftest", action="store_true", help="Run the self-test, and change no repository.")
    parser.add_argument("--repo", type=Path, help="A worktree of the repository. Default: the current folder.")
    parser.add_argument("--all", action="store_true", help="Stage each change of the worktree before the amend.")
    parser.add_argument("--message", type=Path, metavar="FILE",
                        help="File of the new commit message. Default: keep the old message.")
    args = vars(parser.parse_args())
    if args.pop("selftest", False):
        import commit_amend_test
        commit_amend_test.selftest()
        return
    try:
        CommitAmend(CommitAmendParams(**args)).run()
    except CommitAmendError as error:
        sys.exit(f"commit_amend: {error}")
    except subprocess.CalledProcessError as error:
        sys.exit(f"commit_amend: {' '.join(error.cmd)} failed: {error.stderr.strip()}")


if __name__ == "__main__":
    main()
