#!/usr/bin/env python3
"""Find the binc state folder for a project.

binc keeps its state outside every repository, in $BINC_HOME/<project>/.
BINC_HOME defaults to ~/.claude/binc. <project> is the folder name of the
main worktree, a hyphen, and the first 6 hex digits of the SHA-1 of its
absolute path. A linked worktree gives the same folder as the main one.

Usage: binc_state.py [PATH] | --selftest
"""

from __future__ import annotations

import argparse
import hashlib
import os
import subprocess
import sys
import tempfile
from pathlib import Path


def binc_home() -> Path:
    """Return the folder that holds the state of every project."""
    return Path(os.environ.get("BINC_HOME", Path.home() / ".claude" / "binc"))


def find_skill(name: str, repo_skills: Path | None = None) -> Path | None:
    """Return the folder of an installed skill, wherever Claude Code keeps it.

    The places, in order: the skills/ folder of binc's own repository, the
    user's skills folder, skills that claude.ai syncs, and skills inside
    installed or synced plugins.
    """
    config = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
    repo = repo_skills if repo_skills is not None else Path(__file__).resolve().parents[3] / "skills"
    candidates = [repo / name, config / "skills" / name]
    candidates += sorted(config.glob(f"skills/synced/*/{name}"))
    candidates += sorted(config.glob(f"plugins/synced/*/{name}*/skills/{name}"))
    candidates += sorted(config.glob(f"plugins/cache/*/*/*/skills/{name}"))
    return next((c for c in candidates if (c / "SKILL.md").is_file()), None)


def main_worktree(path: Path) -> Path:
    """Return the main worktree of the git repository that holds path.

    The main worktree is the parent of the common git folder, so a linked
    worktree and a subfolder both resolve to it. Outside git, path itself.
    """
    result = subprocess.run(
        ["git", "-C", str(path), "rev-parse", "--path-format=absolute", "--git-common-dir"],
        capture_output=True, text=True)
    if result.returncode != 0:
        return path.resolve()
    return Path(result.stdout.strip()).resolve().parent


def state_dir(path: Path | str = ".") -> Path:
    """Return the state folder of the project that holds path."""
    root = main_worktree(Path(path))
    digest = hashlib.sha1(str(root).encode()).hexdigest()[:6]
    return binc_home() / f"{root.name}-{digest}"


def selftest() -> None:
    def git(*args: str, cwd: Path) -> None:
        subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)

    with tempfile.TemporaryDirectory() as temp:
        base = Path(temp).resolve()
        repo = base / "demo"
        (repo / "sub" / "deeper").mkdir(parents=True)
        git("init", "-q", cwd=repo)
        git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "x", cwd=repo)
        git("worktree", "add", "-q", str(base / "demo-linked"), cwd=repo)
        os.environ["BINC_HOME"] = str(base / "home")
        root = state_dir(repo)
        assert root.parent == base / "home", root
        assert root.name.startswith("demo-") and len(root.name) == len("demo-") + 6, root
        assert state_dir(repo / "sub" / "deeper") == root, "a subfolder gives another folder"
        assert state_dir(base / "demo-linked") == root, "a linked worktree gives another folder"
        os.environ["BINC_HOME"] = str(base / "other")
        assert state_dir(repo).parent == base / "other", "BINC_HOME does not move the folder"

        config = base / "config"
        synced = config / "plugins" / "synced" / "acct" / "debugging~g2" / "skills" / "debugging"
        synced.mkdir(parents=True)
        (synced / "SKILL.md").write_text("x")
        os.environ["CLAUDE_CONFIG_DIR"] = str(config)
        assert find_skill("debugging", base / "no-repo") == synced, "a synced skill was not found"
        assert find_skill("staged-plan", base / "no-repo") is None, "a missing skill was found"
    print("binc_state: selftest passed")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("path", nargs="?", default=".", help="A path inside the project. Default: the current folder.")
    parser.add_argument("--selftest", action="store_true", help="Run the self-test and exit.")
    args = parser.parse_args()
    if args.selftest:
        selftest()
        return
    print(state_dir(args.path))


if __name__ == "__main__":
    main()
