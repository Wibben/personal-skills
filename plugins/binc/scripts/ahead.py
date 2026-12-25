#!/usr/bin/env python3
"""Make the ahead worktree for the tests of the Toolmaker of the next stage, or land those tests in the main tree.

Usage: ahead.py start [--repo DIR] PLAN STAGE | land [--repo DIR] --out DIR PLAN STAGE | --selftest
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from binc_state import git_common_dir


@dataclass
class AheadParams:
    """Inputs of Ahead.

    Attributes:
        repo: The main tree.
        plan: The plan file. Its name ends in _plan.md, and the name without _plan.md names the worktree.
        stage: The number of the stage whose tests the ahead worktree holds.
        out: The folder for a copy of theirs of each conflict. Land needs it. None for start.
    """

    repo: Path = field(default_factory=Path.cwd)
    plan: Path | None = None
    stage: str | None = None
    out: Path | None = None


class AheadError(Exception):
    """A refusal of Ahead. Its text is the reason, without the ahead: prefix."""


class Ahead:
    def __init__(self, params: AheadParams | None = None) -> None:
        self.params = params if params is not None else AheadParams()

    def start(self) -> None:
        """Make the ahead worktree of the stage, detached at the HEAD of the main tree. The last line of stdout is it.

        A refusal raises AheadError with its reason before the first write.
        """
        repo = self.params.repo
        if self.git(repo, "status", "--porcelain"):
            raise AheadError("the main tree has uncommitted changes")
        tree = self.tree()
        if self.listed(tree):
            raise AheadError(f"the ahead worktree {tree} already exists")
        tree.parent.mkdir(parents=True, exist_ok=True)
        self.git(repo, "worktree", "add", "-q", "--detach", str(tree), "HEAD")
        print(tree)

    def land(self) -> int:
        """Put each file that changed in the ahead worktree into the main tree, and remove the ahead worktree.

        Land finds the result of each path before its first write, so a refusal changes no file.

        Returns:
            The count of the conflicts.
        """
        tree = self.tree()
        if not self.listed(tree):
            raise AheadError(f"the ahead worktree {tree} does not exist")
        results = [(path, *self.result(tree, path)) for path in self.changed(tree)]
        for path, kind, content in results:
            if kind == "conflict":
                if content is not None:
                    self.write(self.params.out / path, content)
            else:
                self.write(self.params.repo / path, content)
            print(f"{kind}: {path}")
        kinds = [kind for _, kind, _ in results]
        print(f"ahead: landed {kinds.count('landed')} files, merged {kinds.count('merged')}, "
              f"{kinds.count('conflict')} conflicts")
        self.git(self.params.repo, "worktree", "remove", "--force", str(tree))
        return kinds.count("conflict")

    def tree(self) -> Path:
        """Return the ahead worktree of the plan and the stage. Raise AheadError for a bad plan name or stage."""
        name, stage = self.params.plan.name, self.params.stage
        if not name.endswith("_plan.md"):
            raise AheadError(f"the name of the plan {self.params.plan} does not end with _plan.md")
        if not (stage.isascii() and stage.isdigit() and int(stage) > 0):
            raise AheadError(f"the stage {stage} is not a positive number")
        common = git_common_dir(self.params.repo)
        if common is None:
            raise AheadError(f"the main tree {self.params.repo} is not in a git repository")
        stem = name[:-len("_plan.md")]
        return common / "binc" / "qc" / f"binc-{stem}-ahead-{int(stage)}" / "worktree"

    def listed(self, tree: Path) -> bool:
        """Return True when git lists tree as a worktree of the main tree."""
        lines = self.git(self.params.repo, "worktree", "list", "--porcelain").splitlines()
        return any(Path(line[len("worktree "):]).resolve() == tree for line in lines if line.startswith("worktree "))

    def changed(self, tree: Path) -> list[str]:
        """Return each changed path of tree once, in the order of git status. A rename gives its new and old path."""
        output = subprocess.run(["git", "-C", str(tree), "status", "--porcelain=v1", "-z", "-uall"],
                                capture_output=True, check=True).stdout
        fields, paths = output.split(b"\0"), []
        index = 0
        while index < len(fields) and fields[index]:
            entry = fields[index]
            paths.append(os.fsdecode(entry[3:]))
            index += 1
            # With -z, the old path of a rename or a copy is the next field.
            if b"R" in entry[:2] or b"C" in entry[:2]:
                paths.append(os.fsdecode(fields[index]))
                index += 1
        # The source of a copy is also an entry of its own when the Toolmaker changed it.
        return list(dict.fromkeys(paths))

    def result(self, tree: Path, path: str) -> tuple[str, bytes | None]:
        """Return the result of path, landed, merged, or conflict, and the bytes to write for it.

        The bytes are theirs for landed and conflict, the merged text for merged, and None when the Toolmaker
        deleted the file. A path that the main tree cannot take as a file is a conflict.
        """
        theirs, target = self.read(tree / path), self.params.repo / path
        if theirs is None:
            return "conflict", None
        if target.is_dir() or any((self.params.repo / parent).is_file() for parent in Path(path).parents):
            return "conflict", theirs
        ours = self.read(target)
        blob = subprocess.run(["git", "-C", str(tree), "cat-file", "blob", f"HEAD:{path}"], capture_output=True)
        base = blob.stdout if blob.returncode == 0 else None
        if ours in (base, theirs):
            return "landed", theirs
        if ours is None or base is None:
            return "conflict", theirs
        with tempfile.TemporaryDirectory() as temp:
            base_file = Path(temp) / "base"
            base_file.write_bytes(base)
            try:
                merge = subprocess.run(["git", "-C", str(self.params.repo), "merge-file", "-p",
                                        str(self.params.repo / path), str(base_file), str(tree / path)],
                                       capture_output=True)
            except OSError as error:
                raise AheadError(f"cannot run git merge-file for {path}: {error.strerror}. No file changed, and "
                                 f"the ahead worktree {tree} stays") from error
        # git merge-file exits 0 for a clean merge, with the count of the conflicts (at most 127), and with 255 on an
        # error such as a binary file. Sources: man git-merge-file, and a run with git 2.54.0.
        return ("merged", merge.stdout) if merge.returncode == 0 else ("conflict", theirs)

    def read(self, path: Path) -> bytes | None:
        """Return the bytes of the file at path, or None when no file is there, such as for a folder."""
        try:
            return path.read_bytes()
        except (FileNotFoundError, IsADirectoryError, NotADirectoryError):
            return None

    def write(self, path: Path, content: bytes) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)

    def git(self, tree: Path, *args: str) -> str:
        """Run git in tree, and return its stripped stdout. A failure raises CalledProcessError."""
        return subprocess.run(["git", "-C", str(tree), *args], capture_output=True, text=True,
                              check=True).stdout.strip()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0], argument_default=argparse.SUPPRESS)
    parser.add_argument("--selftest", action="store_true", help="Run the self-test, and change no repository.")
    commands = parser.add_subparsers(dest="command")
    start = commands.add_parser("start", argument_default=argparse.SUPPRESS,
                                help="Make the ahead worktree of a stage at HEAD, and print the worktree.")
    land = commands.add_parser("land", argument_default=argparse.SUPPRESS,
                               help="Put the changed files of the ahead worktree into the main tree, and remove "
                                    "the worktree.")
    land.add_argument("--out", type=Path, required=True,
                      help="Folder for a copy of the file of the ahead worktree for each conflict.")
    for command in (start, land):
        command.add_argument("--repo", type=Path, help="The main tree. Default: the current folder.")
        command.add_argument("plan", type=Path, metavar="PLAN", help="The plan file. Its name ends in _plan.md.")
        command.add_argument("stage", metavar="STAGE", help="The number of the stage whose tests the ahead "
                                                            "worktree holds.")
    args = vars(parser.parse_args())
    if args.pop("selftest", False):
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import ahead_test
        ahead_test.selftest()
        return
    command = args.pop("command", None)
    if command is None:
        parser.error("give start, land, or --selftest")
    try:
        conflicts = getattr(Ahead(AheadParams(**args)), command)()
    except AheadError as error:
        sys.exit(f"ahead: {error}")
    except subprocess.CalledProcessError as error:
        stderr = error.stderr.decode(errors="replace") if isinstance(error.stderr, bytes) else error.stderr
        sys.exit(f"ahead: {' '.join(error.cmd)} failed: {stderr.strip()}")
    if conflicts:
        sys.exit(1)


if __name__ == "__main__":
    main()
