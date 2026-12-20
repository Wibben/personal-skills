#!/usr/bin/env python3
"""Freeze the test definitions of Python files in a snapshot, and name each one that changed or went away since.

A test definition is a test root, such as selftest, or a definition that only the tests reach.

Usage: freeze_tests.py freeze --out SNAPSHOT [--exclude NAME]... FILE... | check SNAPSHOT [--split] | --selftest
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class FreezeTestsParams:
    """Inputs of FreezeTests.

    Attributes:
        snapshot: JSON file of the frozen definitions. freeze writes it, and check reads it.
        files: Python files whose test definitions freeze records.
        exclude: Names of definitions that freeze leaves out.
        split: check also looks for each name in the test file <stem>_test.py next to its file.
    """

    snapshot: Path
    files: list[Path] = field(default_factory=list)
    exclude: list[str] = field(default_factory=list)
    split: bool = False


class FreezeTestsError(Exception):
    """A refusal of FreezeTests. Its text is the reason, without the freeze_tests: prefix."""


class FreezeTests:
    def __init__(self, params: FreezeTestsParams | None = None) -> None:
        self.params = params if params is not None else FreezeTestsParams()

    def freeze(self) -> None:
        """Write the hash of each test definition of the files to the snapshot, and print each frozen name.

        Raise FreezeTestsError before any output when a file is not Python, a file has no test root, or an
        excluded name is no definition of any file.
        """
        modules = {path: self.parse(path) for path in (file.resolve() for file in self.params.files)}
        found = {path: self.definitions(module) for path, module in modules.items()}
        for name in self.params.exclude:
            if not any(name in definitions for definitions in found.values()):
                raise FreezeTestsError(f"no definition {name}")
        files = {}
        for path, module in modules.items():
            names = [name for name in self.frozen(path, module, found[path]) if name not in self.params.exclude]
            files[str(path)] = {name: self.digest(found[path][name]) for name in names}
        self.params.snapshot.parent.mkdir(parents=True, exist_ok=True)
        self.params.snapshot.write_text(json.dumps({"files": files}, indent=2) + "\n")
        for file, hashes in files.items():
            for name in hashes:
                print(f"frozen: {file}: {name}")
        count = sum(len(hashes) for hashes in files.values())
        print(f"tests: froze {count} definitions in {len(files)} files")

    def check(self) -> bool:
        """Print each frozen definition that changed or went away, and return True when each one is equal.

        Raise FreezeTestsError when the snapshot is missing or is not a snapshot.
        """
        try:
            files = json.loads(self.params.snapshot.read_text())["files"]
        except (OSError, ValueError, KeyError, TypeError) as error:
            raise FreezeTestsError(f"{self.params.snapshot}: not a snapshot: {error}") from error
        equal = 0
        for file, hashes in files.items():
            path = Path(file)
            modules = [self.parse(path)]
            test_file = path.with_name(f"{path.stem}_test.py")
            if self.params.split and test_file.exists():
                modules.append(self.parse(test_file))
            found = [self.definitions(module) for module in modules]
            for name, digest in hashes.items():
                digests = [self.digest(definitions[name]) for definitions in found if name in definitions]
                if digest in digests:
                    equal += 1
                else:
                    print(f"{'changed' if digests else 'gone'}: {file}: {name}")
        total = sum(len(hashes) for hashes in files.values())
        print(f"tests: {equal} of {total} frozen definitions are equal")
        return equal == total

    def parse(self, path: Path) -> ast.Module:
        try:
            return ast.parse(path.read_text())
        except OSError as error:
            raise FreezeTestsError(f"{path}: cannot read: {error.strerror}") from error
        except SyntaxError as error:
            raise FreezeTestsError(f"{path}: not Python: {error.msg} (line {error.lineno})") from error

    def bound_names(self, statement: ast.stmt) -> list[str]:
        """Return the names that a module-level def, class, or assignment to a plain name binds, else no name."""
        if isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            return [statement.name]
        if isinstance(statement, ast.Assign):
            return [target.id for target in statement.targets if isinstance(target, ast.Name)]
        if isinstance(statement, ast.AnnAssign) and isinstance(statement.target, ast.Name):
            return [statement.target.id]
        return []

    def definitions(self, module: ast.Module) -> dict[str, list[ast.stmt]]:
        """Map each defined name to its statements, in file order. Two statements that bind one name are one definition."""
        found: dict[str, list[ast.stmt]] = {}
        for statement in module.body:
            for name in self.bound_names(statement):
                found.setdefault(name, []).append(statement)
        return found

    def frozen(self, path: Path, module: ast.Module, definitions: dict[str, list[ast.stmt]]) -> list[str]:
        """Return the roots, and each definition that a root reaches and the code outside the tests does not.

        The names are in file order. Raise FreezeTestsError when the file has no test root.
        """
        roots = {name for name, statements in definitions.items() if any(
            isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef))
            and (name == "selftest" or name.startswith("test_"))
            or isinstance(statement, ast.ClassDef) and name.startswith("Test") for statement in statements)}
        if not roots:
            raise FreezeTestsError(f"{path}: no test root")
        uses = {name: self.names_in(statements, definitions) for name, statements in definitions.items()}
        others = [statement for statement in module.body
                  if not self.bound_names(statement) and not isinstance(statement, (ast.Import, ast.ImportFrom))]
        test_side = self.reach(roots, uses, set())
        code_side = self.reach(self.names_in(others, definitions), uses, roots)
        return [name for name in definitions if name in roots or name in test_side and name not in code_side]

    def names_in(self, statements: list[ast.stmt], definitions: dict[str, list[ast.stmt]]) -> set[str]:
        return {node.id for statement in statements for node in ast.walk(statement)
                if isinstance(node, ast.Name) and node.id in definitions}

    def reach(self, start: set[str], uses: dict[str, set[str]], stop: set[str]) -> set[str]:
        """Return each name that start reaches through uses. The walk does not go past a name of stop."""
        reached: set[str] = set()
        todo = list(start)
        while todo:
            name = todo.pop()
            if name not in reached:
                reached.add(name)
                if name not in stop:
                    todo.extend(uses[name])
        return reached

    def digest(self, statements: list[ast.stmt]) -> str:
        """Return the SHA-256 of the AST of the statements, which a move of a whole definition, a comment, or a blank line does not change."""
        return hashlib.sha256("\n".join(ast.dump(statement) for statement in statements).encode()).hexdigest()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0], argument_default=argparse.SUPPRESS)
    parser.add_argument("--selftest", action="store_true", help="Run the self-test, and freeze nothing.")
    commands = parser.add_subparsers(dest="command")
    freeze = commands.add_parser("freeze", argument_default=argparse.SUPPRESS,
                                 help="Record the test definitions of each file in a snapshot.")
    freeze.add_argument("--out", dest="snapshot", type=Path, required=True,
                        help="Snapshot file to write. Its folder is made when it does not exist.")
    freeze.add_argument("--exclude", action="append", metavar="NAME", help="Name of a definition to leave out. Give one for each name.")
    freeze.add_argument("files", nargs="+", type=Path, metavar="FILE", help="Python file to freeze.")
    check = commands.add_parser("check", argument_default=argparse.SUPPRESS,
                                help="Name each frozen definition that changed or went away. Exit 1 when one did.")
    check.add_argument("snapshot", type=Path, help="Snapshot file that freeze wrote.")
    check.add_argument("--split", action="store_true",
                       help="Also look for each name in <stem>_test.py next to its file.")
    args = vars(parser.parse_args())
    if args.pop("selftest", False):
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import freeze_tests_test
        freeze_tests_test.selftest()
        return
    command = args.pop("command", None)
    if command is None:
        parser.error("give freeze, check, or --selftest")
    try:
        tool = FreezeTests(FreezeTestsParams(**args))
        if command == "freeze":
            tool.freeze()
        elif not tool.check():
            sys.exit(1)
    except FreezeTestsError as error:
        parser.exit(2, f"freeze_tests: {error}\n")


if __name__ == "__main__":
    main()
