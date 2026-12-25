#!/usr/bin/env python3
"""Report each item that binc left behind and that is old, and write the list to the state folder.

The report removes nothing. --apply removes each item of the list that a new report still holds. Both work in the
current folder.

Usage: binc cleanup [--days N] [--ledgers] | --apply | --selftest
"""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import shutil
import sys
import time
from dataclasses import dataclass
from pathlib import Path

PLUGIN_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN_DIR / "scripts"))
sys.path.insert(0, str(PLUGIN_DIR / "skills" / "hr" / "scripts"))
sys.path.insert(0, str(PLUGIN_DIR / "skills" / "qc" / "scripts"))
from binc_state import git_common_dir, instance_info, state_dir, worktree_entries, write_whole  # noqa: E402
from hr import Hr, HrParams, load_bindings, locked, parse_timestamp, save_bindings  # noqa: E402
from qc_cleanup import QcCleanup, QcCleanupParams  # noqa: E402

# The folders of handoffs/ whose entries are each one item. Each other entry of handoffs/ is one item.
HANDOFF_GROUPS = ("fired", "reset", "consult")
# The kinds that QcCleanup.sweep finds and removes itself.
SWEEP_KINDS = ("worktree", "recorded branch", "scratch folder")


@dataclass
class BincCleanupParams:
    """Inputs of BincCleanup.

    Attributes:
        days: The age in days from which an item is old. See BincCleanup.old.
        ledgers: Also report the old ledger files, which binc finance payroll reads.
    """

    days: int = 7
    ledgers: bool = False


class BincCleanup:
    def __init__(self, params: BincCleanupParams | None = None) -> None:
        self.params = params if params is not None else BincCleanupParams()
        self.start_timestamp: float | None = None

    def report(self) -> None:
        """Print a line for each old item, and write the list of the items to cleanup-list.json in the state folder.

        The sweep of qc_cleanup prints the line of each item that it finds itself.
        """
        state = state_dir(Path.cwd())
        items = self.items(state)
        for kind, path, reason in items:
            if reason is not None:
                print(f"binc cleanup: would remove {kind} {path}: {reason}")
        listed = state / "cleanup-list.json"
        state.mkdir(parents=True, exist_ok=True)
        write_whole(listed, json.dumps({"days": self.params.days, "ledgers": self.params.ledgers,
                                        "items": [{"kind": kind, "path": path} for kind, path, _ in items]},
                                       indent=2) + "\n")
        print(f"binc cleanup: report of {len(items)} items. The list is in {listed}")

    def apply(self) -> None:
        """Remove each item of cleanup-list.json that a new report still holds, and print a line for each list item.

        The new report uses the days and the ledgers of the list, and prints nothing. An item that the new report
        does not hold stays, so the list never removes a path of its own.
        """
        state = state_dir(Path.cwd())
        listed = state / "cleanup-list.json"
        if not listed.is_file():
            sys.exit("binc cleanup: no report. Run binc cleanup first")
        items = self.read_list(listed)
        hr = Hr(HrParams(state=state))
        if (state / "ledger" / "current").is_file():
            running = [binding["worker"] for binding in load_bindings(state)
                       if binding["agent_id"] is not None and hr.running(binding["agent_id"])]
            if running:
                sys.exit(f"binc cleanup: these bound workers run: {', '.join(running)}. Stop each one first")
        with contextlib.redirect_stdout(io.StringIO()):
            held = {(kind, path) for kind, path, _ in self.items(state)}
        going = [item for item in items if item in held]
        removed = 0
        linked: list[Path] = []
        if git_common_dir(Path.cwd()) is not None:
            cleanup = QcCleanup(QcCleanupParams(repo=Path.cwd()))
            only = {path for kind, path in going if kind in SWEEP_KINDS}
            if only:
                removed += len(cleanup.sweep(None, only))
            linked = [Path(entry["worktree"]).resolve() for entry in worktree_entries(Path.cwd())[1:]
                      if "prunable" not in entry]
        for kind, path in going:
            if kind in SWEEP_KINDS:
                continue
            target = Path(path)
            if kind == "shift folder" and any(each.is_relative_to(target.resolve()) for each in linked):
                print(f"binc cleanup: kept {kind} {path}: a worktree in it stays")
                continue
            if kind == "branch":
                cleanup.git("branch", "-D", path.removeprefix("refs/heads/"))
            elif kind == "binding":
                with locked(state):
                    save_bindings(state, [binding for binding in load_bindings(state)
                                          if binding["worker"] != path or self.binding_reason(binding) is None])
            elif target.is_dir() and not target.is_symlink():
                shutil.rmtree(target)
            else:
                target.unlink()
            print(f"binc cleanup: removed {kind} {path}")
            removed += 1
        for kind, path in items:
            if (kind, path) not in held:
                print(f"binc cleanup: kept {kind} {path}: the report does not hold it now")
        listed.unlink()
        print(f"binc cleanup: removed {removed} items, kept {len(items) - removed}")

    def read_list(self, listed: Path) -> list[tuple[str, str]]:
        """Take the days and the ledgers of the list file, and return the kind and the path of each of its items once.

        A list that binc cleanup did not write ends the run with exit status 1.
        """
        try:
            data = json.loads(listed.read_text())
            items = [(item["kind"], item["path"]) for item in data["items"]]
            days, ledgers = data["days"], data["ledgers"]
        except (ValueError, KeyError, TypeError) as error:
            sys.exit(f"binc cleanup: cannot read the list {listed}: {error!r}. Run binc cleanup again")
        if type(days) is not int or type(ledgers) is not bool \
                or not all(type(each) is str for item in items for each in item):
            sys.exit(f"binc cleanup: the list {listed} has a value of the wrong type. Run binc cleanup again")
        self.params = BincCleanupParams(days=days, ledgers=ledgers)
        return list(dict.fromkeys(items))

    def items(self, state: Path) -> list[tuple[str, str, str | None]]:
        """Return the kind, the path or the ref, and the reason of each old item. An item of the sweep has no reason."""
        period = Hr(HrParams(state=state)).current_period()
        open_period = period if period is not None and period["end_timestamp"] is None else None
        if open_period is not None:
            self.start_timestamp = parse_timestamp(open_period["start_timestamp"]).timestamp()
        items = self.git_items(state) if git_common_dir(Path.cwd()) is not None else []
        handoffs = self.entries(state / "handoffs")
        for path in [each for entry in handoffs
                     for each in (self.entries(entry) if entry.name in HANDOFF_GROUPS else [entry])]:
            days = self.old(self.last_change(path))
            if days is not None:
                items.append(("handoff", str(path), f"no change for {days} days"))
        for binding in load_bindings(state):
            reason = self.binding_reason(binding)
            if reason is not None:
                items.append(("binding", binding["worker"], reason))
        if self.params.ledgers:
            items += self.ledger_items(state / "ledger")
        info = instance_info(state)
        out = Path.cwd() / "binc-out" / (info["name"] if info is not None else "")
        ended = period.get("ended", []) if period is not None else []
        open_name = open_period["name"] if open_period is not None else ""
        for path in self.entries(out):
            name = next((name for name in ended if path.name.startswith((f"{name}_", f"{name}."))
                         and name != open_name and not open_name.startswith(f"{name}-")), None)
            days = self.old(self.last_change(path)) if path.is_file() and name is not None else None
            if days is not None:
                items.append(("binc-out file", str(path), f"no change for {days} days, and its period {name} ended"))
        return items

    def binding_reason(self, binding: dict) -> str | None:
        """Return the reason of a binding that is an item, or None for a binding that is not."""
        tree = binding["tree"]
        days = self.old(parse_timestamp(binding["bound_timestamp"]).timestamp())
        if not Path(binding["worker"]).exists():
            return "its worker file is gone"
        if tree is not None and not Path(tree).exists():
            return "its tree is gone"
        return None if days is None else f"bound {days} days ago"

    def git_items(self, state: Path) -> list[tuple[str, str, str | None]]:
        """Return the items of the sweep in a dry run, each old shift folder, and each binc branch whose commits HEAD or a
        remote holds."""
        cleanup = QcCleanup(QcCleanupParams(repo=Path.cwd(), dry_run=True))
        swept = cleanup.sweep(None)
        items: list[tuple[str, str, str | None]] = [(kind, path, None) for kind, path in swept]
        removable = {Path(path).resolve() for kind, path in swept if kind == "worktree"}
        worktrees = worktree_entries(Path.cwd())
        linked = [Path(entry["worktree"]).resolve() for entry in worktrees[1:] if "prunable" not in entry]
        for folder in self.entries(cleanup.shift_root()):
            days = self.old(self.last_change(folder))
            # A shift folder goes with its worktrees, so each of them must be an item of the sweep.
            if days is not None and all(path in removable for path in linked if path.is_relative_to(folder)):
                items.append(("shift folder", str(folder), f"no change for {days} days"))
        recorded = {entry.get("branch") for entry in cleanup.made_entries(state / "made.json")}
        used = {entry.get("branch") for entry in worktrees}
        for ref in cleanup.git("for-each-ref", "--format=%(refname)", "refs/heads/binc/").splitlines():
            if ref not in recorded and ref not in used \
                    and not cleanup.git("rev-list", "-1", ref, "--not", "HEAD", "--remotes"):
                items.append(("branch", ref, "HEAD or a remote holds each of its commits, and no worktree uses it"))
        return items

    def ledger_items(self, ledger: Path) -> list[tuple[str, str, str | None]]:
        """Return each old ledger file but the one of ledger/current, with the periods that payroll loses."""
        current = ledger / "current"
        session = current.read_text().strip() if current.is_file() else None
        items: list[tuple[str, str, str | None]] = []
        for path in self.entries(ledger):
            days = self.old(self.last_change(path)) if path.suffix == ".jsonl" and path.stem != session else None
            if days is None:
                continue
            periods = []
            for line in path.read_text().splitlines():
                try:
                    record = json.loads(line)
                except ValueError:  # A hook can be in the middle of its write.
                    continue
                if record.get("event") == "PeriodStart":
                    periods.append(record["period"])
            items.append(("ledger", str(path), f"no change for {days} days, and binc finance payroll loses the "
                                               f"tokens of its periods: {', '.join(periods) or 'none'}"))
        return items

    def entries(self, folder: Path) -> list[Path]:
        """Return each entry of a folder in name order, or [] for a link or a path that is not a folder."""
        return sorted(folder.iterdir()) if folder.is_dir() and not folder.is_symlink() else []

    def last_change(self, path: Path) -> float:
        """Return the newest modification time of path and of each path under it. It follows no link."""
        under = path.rglob("*") if path.is_dir() and not path.is_symlink() else []
        return max(each.lstat().st_mtime for each in [path, *under])

    def old(self, last_change: float) -> int | None:
        """Return the whole days since last_change for an old item, or None for an item that is not old.

        An item is old when last_change is --days days ago or more, and before the start of the open period.
        """
        if time.time() - last_change < self.params.days * 86400 \
                or (self.start_timestamp is not None and last_change >= self.start_timestamp):
            return None
        return int((time.time() - last_change) // 86400)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0], argument_default=argparse.SUPPRESS)
    parser.add_argument("--days", type=int, metavar="N",
                        help="An item is old when its last change is N days ago or more. Default: 7.")
    parser.add_argument("--ledgers", action="store_true",
                        help="Also report the old ledger files. binc finance payroll loses the periods in them.")
    parser.add_argument("--apply", action="store_true",
                        help="Remove each item of the last report that a new report with its options still holds.")
    parser.add_argument("--selftest", action="store_true", help="Run the self-test, and change no state folder.")
    args = vars(parser.parse_args())
    if args.pop("selftest", False):
        import binc_cleanup_test
        binc_cleanup_test.selftest()
        return
    if args.pop("apply", False):
        if args:
            parser.error("--apply takes --days and --ledgers from the list of the last report")
        BincCleanup().apply()
        return
    BincCleanup(BincCleanupParams(**args)).report()


if __name__ == "__main__":
    main()
