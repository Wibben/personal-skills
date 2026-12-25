#!/usr/bin/env python3
"""Find the binc state folder for a project.

binc keeps its state outside every repository, in $BINC_HOME/<project>/.
BINC_HOME defaults to ~/.claude/binc. <project> is the folder name of the
main worktree, a hyphen, and the first 6 hex digits of the SHA-1 of its
absolute path. A linked worktree gives the same folder as the main one, and
a path inside $BINC_HOME gives the state folder that holds it.

That folder is the folder of the primary instance. A session can use a
secondary instance <name> instead: its folder is <project>-<name>, next to
the primary folder, and holds instance.json. The file
sessions/<session ID> in the primary folder has two lines: the name of the
instance that the session uses, and the tree of the session, "tree: own"
or "tree: shared". The tree belongs to the session, so a --use from
another worktree does not change the tree of another session. The session
comes from --session, or from BINC_SESSION, which the SessionStart hook
sets.

Usage: binc_state.py [PATH] [--session ID] [--use NAME | --primary] | --selftest
"""

from __future__ import annotations

import argparse
import contextlib
import fcntl
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

INSTANCE_NAME = re.compile(r"^[a-z][a-z0-9-]{0,23}$")
PRIMARY = "primary"  # This name selects the primary instance. It is not the name of a secondary instance.


def binc_home() -> Path:
    """Return the folder that holds the state of every project."""
    return Path(os.environ.get("BINC_HOME", Path.home() / ".claude" / "binc"))


def claude_config_dir() -> Path:
    """Return the config folder of Claude Code: CLAUDE_CONFIG_DIR, or else ~/.claude."""
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")


def find_skill(name: str, repo_skills: Path | None = None) -> Path | None:
    """Return the folder of an installed skill, wherever Claude Code keeps it.

    The places, in order: the skills/ folder of binc's own repository, the
    user's skills folder, skills that claude.ai syncs, and skills inside
    installed or synced plugins.
    """
    config = claude_config_dir()
    repo = repo_skills if repo_skills is not None else Path(__file__).resolve().parents[3] / "skills"
    candidates = [repo / name, config / "skills" / name]
    candidates += sorted(config.glob(f"skills/synced/*/{name}"))
    candidates += sorted(config.glob(f"plugins/synced/*/{name}*/skills/{name}"))
    candidates += sorted(config.glob(f"plugins/cache/*/*/*/skills/{name}"))
    return next((c for c in candidates if (c / "SKILL.md").is_file()), None)


def git(tree: Path, *args: str, env: dict[str, str] | None = None, stdin: str | None = None) -> str:
    """Run git in tree, and return its stripped stdout. A failure raises CalledProcessError."""
    return subprocess.run(["git", "-C", str(tree), *args], env=env, input=stdin, capture_output=True, text=True,
                          check=True).stdout.strip()


def git_probe(tree: Path, *args: str) -> str | None:
    """Run git in tree, and return its stripped stdout, or None when git fails."""
    try:
        return git(tree, *args)
    except subprocess.CalledProcessError:
        return None


def git_names(tree: Path, *args: str) -> list[str]:
    """Run git in tree, and return each entry of its stdout, which -z separates with NUL.

    A failure raises CalledProcessError.
    """
    stdout = subprocess.run(["git", "-C", str(tree), *args], capture_output=True, text=True, check=True).stdout
    return [name for name in stdout.split("\0") if name]


def changed_paths(tree: Path) -> list[str]:
    """Return each changed or untracked path of tree one time, in the order of git status, relative to its root.

    A rename or a copy, in the index or in the worktree, gives its new path and its old path. A failure raises
    CalledProcessError, with the text of stderr.
    """
    result = subprocess.run(["git", "-C", str(tree), "status", "--porcelain=v1", "-z", "-uall"], capture_output=True)
    if result.returncode != 0:
        raise subprocess.CalledProcessError(result.returncode, result.args, result.stdout,
                                            result.stderr.decode(errors="replace"))
    fields, paths = result.stdout.split(b"\0"), []
    index = 0
    while index < len(fields) and fields[index]:
        entry = fields[index]
        paths.append(os.fsdecode(entry[3:]))
        index += 1
        # With -z, the old path of a rename or a copy is the next field.
        if b"R" in entry[:2] or b"C" in entry[:2]:
            paths.append(os.fsdecode(fields[index]))
            index += 1
    # The old path of a rename can also be an entry of its own, such as a new untracked file at that path.
    # The source of a copy is also an entry of its own when it changed.
    return list(dict.fromkeys(paths))


def worktree_entries(repo: Path) -> list[dict[str, str]]:
    """Return each entry of git worktree list --porcelain, the main worktree first, with each line as a key and its
    value. A failure raises CalledProcessError."""
    return [dict((line.split(" ", 1) + [""])[:2] for line in block.splitlines())
            for block in git(repo, "worktree", "list", "--porcelain").split("\n\n")]


def worktree_top(path: Path) -> Path | None:
    """Return the root folder of the worktree that holds path, as git gives it, or None outside git."""
    top = git_probe(path, "rev-parse", "--show-toplevel")
    return Path(top) if top else None


def git_common_dir(path: Path) -> Path | None:
    """Return the absolute common git folder of the repository that holds path, or None outside git."""
    result = subprocess.run(
        ["git", "-C", str(path), "rev-parse", "--path-format=absolute", "--git-common-dir"],
        capture_output=True, text=True)
    if result.returncode != 0:
        return None
    return Path(result.stdout.strip()).resolve()


def main_worktree(path: Path) -> Path:
    """Return the main worktree of the git repository that holds path.

    The main worktree is the parent of the common git folder, so a linked
    worktree and a subfolder both resolve to it. Outside git, path itself.
    """
    common = git_common_dir(path)
    return path.resolve() if common is None else common.parent


def tree_of(path: Path) -> str:
    """Return "own" for a path in a linked worktree, and "shared" for the main worktree or outside git."""
    top = worktree_top(path)
    if top is None:
        return "shared"
    return "own" if top.resolve() != main_worktree(path) else "shared"


def instance_info(state: Path) -> dict | None:
    """Return the content of instance.json in a state folder, or None for a primary or a broken one."""
    try:
        info = json.loads((Path(state) / "instance.json").read_text())
    except (OSError, ValueError):
        return None
    primary = info.get("primary") if isinstance(info, dict) else None
    return info if isinstance(primary, str) and primary not in ("", ".", "..") and "/" not in primary else None


def primary_of(state: Path) -> Path:
    """Return the folder of the primary instance of a state folder: itself, except for a secondary instance."""
    info = instance_info(state)
    return Path(state).parent / info["primary"] if info else Path(state)


def project_dir(path: Path | str) -> Path:
    """Return the primary state folder of the project that holds path, a path outside BINC_HOME."""
    root = main_worktree(Path(path))
    digest = hashlib.sha1(str(root).encode()).hexdigest()[:6]
    return binc_home() / f"{root.name}-{digest}"


def folder_in_home(path: Path | str) -> Path | None:
    """Return the state folder that holds path, for a path inside BINC_HOME, or None.

    The result starts with BINC_HOME as set, also when BINC_HOME is a link.
    """
    home, target = binc_home(), Path(path).resolve()
    if target != home.resolve() and target.is_relative_to(home.resolve()):
        return home / target.relative_to(home.resolve()).parts[0]
    return None


def primary_dir(path: Path | str = ".") -> Path:
    """Return the folder of the primary instance of the project that holds path."""
    inside = folder_in_home(path)
    return primary_of(inside) if inside is not None else project_dir(path)


def stray_project(path: Path | str, session: str | None) -> Path | None:
    """Return the primary state folder of the project that a session works for, when path is outside it.

    Only a path outside git and outside BINC_HOME can be stray. The session's
    project holds ledger/<session>.jsonl in a state folder of BINC_HOME.
    Return None when there is no session, when no project other than the
    project of path holds the ledger, or when the project of path holds it
    too (the own project wins).
    """
    if not session or folder_in_home(path) is not None or git_common_dir(Path(path)) is not None:
        return None
    home, own = binc_home(), project_dir(path).resolve()
    holders = [primary_of(folder) for folder in (sorted(home.iterdir()) if home.is_dir() else [])
               if (folder / "ledger" / f"{session}.jsonl").is_file()]
    if any(holder.resolve() == own for holder in holders):
        return None
    return holders[0] if holders else None


def session_record(primary: Path, session: str | None) -> Path | None:
    """Return the record file of a session in a primary folder, or None for no session or an unsafe ID."""
    if not session or session in (".", "..") or "/" in session or "\0" in session:
        return None
    return primary / "sessions" / session


def instance_folder(primary: Path, name: str) -> Path:
    return primary.with_name(f"{primary.name}-{name}")


def read_record(primary: Path, session: str | None) -> tuple[str, str] | None:
    """Return the instance name and the tree of the record of a session, or None for no record.

    The session is the argument, or else BINC_SESSION. The first line is the
    name. The tree is "own" only for the second line "tree: own", and
    "shared" for another second line or for none. An unsafe session ID or a
    failed read also gives None.
    """
    record = session_record(primary, session if session is not None else os.environ.get("BINC_SESSION"))
    if record is None:
        return None
    try:
        lines = record.read_text().splitlines()
    except OSError:  # No record, or a concurrent --use primary deleted it.
        return None
    name = lines[0].strip() if lines else ""
    return name, "own" if lines[1:2] == ["tree: own"] else "shared"


def state_dir(path: Path | str = ".", session: str | None = None) -> Path:
    """Return the state folder of the instance that a session uses, in the project that holds path.

    A path inside a state folder gives that state folder, so a command that
    runs there makes no second one, and the session does not count. For each
    other path, the session, as `read_record` reads it, selects the
    instance that its record in the primary folder names. With no record,
    the result is the primary folder. The result starts with BINC_HOME as set.
    """
    inside = folder_in_home(path)
    if inside is not None:
        return inside
    primary = project_dir(path)
    found = read_record(primary, session)
    if found is None:
        return primary
    name = found[0]
    return instance_folder(primary, name) if INSTANCE_NAME.fullmatch(name) and name != PRIMARY else primary


def session_tree(path: Path | str = ".", session: str | None = None) -> str:
    """Return the tree of a session, "own" or "shared", from its record in the primary folder of path.

    The session is as `read_record` reads it. A session with no record gives
    "shared", as tree_of does outside git.
    """
    found = read_record(primary_dir(path), session)
    return found[1] if found is not None else "shared"


def write_whole(path: Path, text: str) -> None:
    """Write a file in one write_text call, and rename it into place, so that a reader never sees a part.

    When the write or the rename fails, the temporary file goes, and the error goes to the caller.
    """
    part = path.with_name(f".{path.name}.{os.getpid()}")
    try:
        part.write_text(text)
        os.replace(part, path)
    except BaseException:
        with contextlib.suppress(OSError):
            part.unlink()
        raise


def use_instance(path: Path | str, session: str, name: str) -> tuple[Path, str]:
    """Make a session use the instance name, and return its folder and the tree of path.

    The name "primary" deletes the record of the session. Each other name makes
    the folder, writes its instance.json again, and writes the record with the
    name and the tree. Raises
    ValueError for an empty session, a bad name, or a folder of another project.
    """
    path = Path(path)
    primary = primary_dir(path)
    record = session_record(primary, session)
    if record is None:
        raise ValueError(f"the session ID {session!r} is empty, or is not a file name")
    if not INSTANCE_NAME.fullmatch(name):
        raise ValueError(f"the instance name {name!r} is not valid: give a lowercase letter, and then 0 to 23 "
                         "lowercase letters, digits, or hyphens")
    tree = tree_of(path)
    if name == PRIMARY:
        record.unlink(missing_ok=True)
        return primary, tree
    folder = instance_folder(primary, name)
    common = git_common_dir(path)
    info = {"name": name, "primary": primary.name,
            "main_worktree": str(common.parent) if common is not None else None,
            "git_dir": str(common) if common is not None else None}
    primary.mkdir(parents=True, exist_ok=True)
    with open(primary / ".lock", "w") as lock:  # The lock of the state folder, as hr.locked() holds it.
        fcntl.flock(lock, fcntl.LOCK_EX)
        if folder.is_dir() and not (folder / "instance.json").is_file() \
                and any(child.name[0] != "." for child in folder.iterdir()):
            raise ValueError(f"the folder {folder} has files and no instance.json: it belongs to another project")
        folder.mkdir(exist_ok=True)
        write_whole(folder / "instance.json", json.dumps(info, indent=2) + "\n")
        record.parent.mkdir(exist_ok=True)
        write_whole(record, f"{name}\ntree: {tree}\n")
    return folder, tree


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("path", nargs="?", default=".", help="A path inside the project. Default: the current folder.")
    parser.add_argument("--session", metavar="ID", help="The session ID. Default: BINC_SESSION.")
    choice = parser.add_mutually_exclusive_group()
    choice.add_argument("--use", metavar="NAME",
                        help="Make the session use the instance NAME, or 'primary'. Prints its folder and its tree.")
    choice.add_argument("--primary", action="store_true", help="Print the folder of the primary instance.")
    choice.add_argument("--selftest", action="store_true", help="Run the self-test and exit.")
    args = parser.parse_args()
    if args.selftest:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import binc_state_test
        binc_state_test.selftest()
        return
    session = args.session if args.session is not None else os.environ.get("BINC_SESSION")
    if args.primary:
        print(primary_dir(args.path))
    elif args.use is not None:
        if not session:
            sys.exit("binc state: no session ID. Start a new session, so that the SessionStart hook sets BINC_SESSION")
        try:
            folder, tree = use_instance(args.path, session, args.use)
        except ValueError as error:
            sys.exit(f"binc state: {error}")
        print(folder)
        print(f"tree: {tree}")
    else:
        print(state_dir(args.path, session))


if __name__ == "__main__":
    main()
