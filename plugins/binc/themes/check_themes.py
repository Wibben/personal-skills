#!/usr/bin/env python3
"""Check, list, and make binc themes.

Built-in themes live in this folder. User themes live in $BINC_HOME/themes/,
where BINC_HOME defaults to ~/.claude/binc. A user theme with the same key
as a built-in theme replaces it. Both use the format of theme.schema.json.

A small validator walks the schema. It supports only the keywords that the
schema uses, and stops with an error on any other keyword. The check also
needs the schema's role keys to equal the keys of roles.json, each theme's
key to equal its file name, each title to have three words or fewer, and
the titles in a group to be different. check also prints the titles of
two or three words, so a long title is easy to find.

Usage: binc themes check [FILE...] | list | new KEY [--from THEME] | --selftest
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

THEMES_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(THEMES_DIR.parent / "scripts"))
from binc_state import binc_home  # noqa: E402

SCHEMA_NAME = "theme.schema.json"
DEFAULT_THEME = "binc"
KEY_PATTERN = re.compile(r"^[a-z0-9][a-z0-9-]*$")
SUPPORTED = {"$schema", "$id", "$defs", "$ref", "title", "description", "type", "properties",
             "required", "additionalProperties", "minLength", "maxLength", "pattern", "enum"}
MAX_WORDS = 3
# Titles in one group must differ, so the Client can tell the holders apart.
UNIQUE_GROUPS = (("people", "roles", "lenses"), ("crews",), ("departments",))


def word_count(title: str) -> int:
    """Count the words of a title. A hyphen breaks words, and a leading "the" does not count."""
    words = re.split(r"[\s-]+", title.strip())
    return len(words) - (len(words) > 1 and words[0].lower() == "the")


@dataclass
class ThemesParams:
    """Inputs of Themes.

    Attributes:
        builtin_dir: Folder of the schema and the built-in themes.
        user_dir: Folder of the user themes.
        roles_file: The roles.json whose keys the schema's roles must match.
    """

    builtin_dir: Path = field(default_factory=lambda: THEMES_DIR)
    user_dir: Path = field(default_factory=lambda: binc_home() / "themes")
    roles_file: Path = field(default_factory=lambda: THEMES_DIR.parent / "roles.json")


class Themes:
    def __init__(self, params: ThemesParams | None = None) -> None:
        self.params = params if params is not None else ThemesParams()
        self.problems: list[str] = []
        self.long_titles: dict[Path, list[str]] = {}
        self.schema: dict[str, Any] = json.loads((self.params.builtin_dir / SCHEMA_NAME).read_text())

    def files(self) -> list[tuple[Path, str]]:
        """Return every theme file with its source, built-in files first."""
        found = [(p, "built-in") for p in sorted(self.params.builtin_dir.glob("*.json"))
                 if p.name != SCHEMA_NAME]
        return found + [(p, "user") for p in sorted(self.params.user_dir.glob("*.json"))]

    def effective(self) -> dict[str, tuple[Path, str]]:
        """Return the file and source of each theme key. A user file replaces a built-in one."""
        themes: dict[str, tuple[Path, str]] = {}
        for path, source in self.files():
            if path.stem in themes:
                source = "user, replaces built-in"
            themes[path.stem] = (path, source)
        return themes

    def check(self, paths: list[Path] | None = None) -> int:
        """Check the named theme files, or every theme file. Return the count of files."""
        self.check_schema_roles()
        if paths is None:
            paths = [path for path, _ in self.files()]
            if not (self.params.builtin_dir / f"{DEFAULT_THEME}.json").is_file():
                self.problems.append(f"the default theme {DEFAULT_THEME}.json is missing")
        for path in paths:
            self.check_file(path)
        return len(paths)

    def check_schema_roles(self) -> None:
        roles = json.loads(self.params.roles_file.read_text())
        if sorted(self.schema["properties"]["roles"]["required"]) != sorted(roles):
            self.problems.append(f"{SCHEMA_NAME}: the roles must equal the keys of {self.params.roles_file}")

    def check_file(self, path: Path) -> None:
        try:
            theme = json.loads(path.read_text())
        except (OSError, json.JSONDecodeError) as error:
            self.problems.append(f"{path}: cannot read the theme: {error}")
            return
        before = len(self.problems)
        self.validate(theme, self.schema, str(path), "")
        if len(self.problems) > before:
            return
        if theme["key"] != path.stem:
            self.problems.append(f"{path}: key: {theme['key']!r} must equal the file name {path.stem!r}")
        titles = self.titles(theme)
        self.long_titles[path] = [title for title in titles.values() if word_count(title) > 1]
        for where, title in titles.items():
            if word_count(title) > MAX_WORDS:
                self.problems.append(f"{path}: {where}: {title!r} has more than {MAX_WORDS} words")
        for group in UNIQUE_GROUPS:
            group_titles = [title for where, title in titles.items() if where.split(".")[0] in group]
            repeated = sorted({title for title in group_titles if group_titles.count(title) > 1})
            if repeated:
                self.problems.append(f"{path}: {', '.join(group)}: repeated title {', '.join(repeated)}")

    def titles(self, theme: dict[str, Any]) -> dict[str, str]:
        """Return every title that the Client reads, keyed by its key path."""
        titles = {"people.client": theme["people"]["client"],
                  "people.chief-engineer.title": theme["people"]["chief-engineer"]["title"]}
        titles.update({f"roles.{key}.title": role["title"] for key, role in theme["roles"].items()})
        for group in ("lenses", "crews", "departments"):
            titles.update({f"{group}.{key}": title for key, title in theme[group].items()})
        return titles

    def resolve(self, schema: dict[str, Any]) -> dict[str, Any]:
        """Follow a local $ref such as #/$defs/title."""
        if "$ref" not in schema:
            return schema
        node: Any = self.schema
        for part in schema["$ref"].removeprefix("#/").split("/"):
            node = node[part]
        return node

    def validate(self, value: Any, schema: dict[str, Any], path: str, where: str) -> None:
        schema = self.resolve(schema)
        unknown = set(schema) - SUPPORTED
        if unknown:
            raise ValueError(f"{SCHEMA_NAME}: unsupported keyword {', '.join(sorted(unknown))}")
        place = f"{path}: {where or 'top level'}"
        if "enum" in schema:
            if value not in schema["enum"]:
                self.problems.append(f"{place}: {value!r} is not one of {', '.join(map(repr, schema['enum']))}")
            return
        kind = schema.get("type")
        if kind == "object":
            if not isinstance(value, dict):
                self.problems.append(f"{place}: must be an object")
                return
            properties = schema.get("properties", {})
            for key in schema.get("required", []):
                if key not in value:
                    self.problems.append(f"{place}: missing key {key!r}")
            if schema.get("additionalProperties") is False:
                for key in value:
                    if key not in properties:
                        self.problems.append(f"{place}: extra key {key!r}")
            for key, item in value.items():
                if key in properties:
                    self.validate(item, properties[key], path, f"{where}.{key}" if where else key)
        elif kind == "string":
            if not isinstance(value, str):
                self.problems.append(f"{place}: must be a string")
                return
            if len(value) < schema.get("minLength", 0):
                self.problems.append(f"{place}: shorter than {schema['minLength']} characters")
            if len(value) > schema.get("maxLength", len(value)):
                self.problems.append(f"{place}: longer than {schema['maxLength']} characters")
            if "pattern" in schema and not re.search(schema["pattern"], value):
                self.problems.append(f"{place}: {value!r} does not match {schema['pattern']}")
        else:
            raise ValueError(f"{SCHEMA_NAME}: unsupported type {kind!r} at {place}")

    def rows(self) -> list[tuple[str, str, str]]:
        """Return key, title, and source for each theme."""
        rows = []
        for key, (path, source) in sorted(self.effective().items()):
            try:
                title = json.loads(path.read_text()).get("title", "(no title)")
            except (OSError, json.JSONDecodeError, AttributeError):
                title = "(cannot read: run check)"
            if key == DEFAULT_THEME:
                source += ", default"
            rows.append((key, title, source))
        return rows

    def new(self, key: str, source: str = DEFAULT_THEME) -> Path:
        """Write a user theme copied from the source theme. Return its path."""
        if not KEY_PATTERN.match(key):
            raise ValueError(f"key {key!r} must be lower-case letters, digits, and hyphens, "
                             "and must not start with a hyphen")
        target = self.params.user_dir / f"{key}.json"
        if target.exists():
            raise ValueError(f"{target} exists. Edit it, or delete it first")
        themes = self.effective()
        if source not in themes:
            raise ValueError(f"no theme {source!r}. Known themes: {', '.join(sorted(themes))}")
        theme = json.loads(themes[source][0].read_text())
        theme["key"] = key
        theme["title"] = key.replace("-", " ").capitalize()
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(theme, indent=2, ensure_ascii=False) + "\n")
        return target


def selftest() -> None:
    saved = os.environ.get("BINC_HOME")
    with tempfile.TemporaryDirectory() as temp:
        os.environ["BINC_HOME"] = temp
        try:
            run_selftest(Path(temp))
        finally:
            if saved is None:
                os.environ.pop("BINC_HOME")
            else:
                os.environ["BINC_HOME"] = saved
    print("check_themes: selftest passed")


def run_selftest(home: Path) -> None:
    themes = Themes()
    assert themes.params.user_dir == home / "themes", "BINC_HOME does not move the user themes"
    assert themes.check() == 3 and not themes.problems, themes.problems
    assert [row[0] for row in themes.rows()] == ["binc", "kingdom", "mafia"]

    path = themes.new("my-shop")
    assert path == home / "themes" / "my-shop.json"
    theme = json.loads(path.read_text())
    assert theme["key"] == "my-shop" and theme["title"] == "My shop", theme
    assert theme["roles"] == json.loads((THEMES_DIR / "binc.json").read_text())["roles"]
    copied = Themes().new("royal", source="kingdom")
    assert json.loads(copied.read_text())["people"]["chief-engineer"]["title"] == "King"
    for key, source, expected in (("my-shop", "binc", "exists"), ("Bad_Key", "binc", "lower-case"),
                                  ("-x", "binc", "lower-case"), ("other", "pirates", "no theme")):
        try:
            Themes().new(key, source)
        except ValueError as error:
            assert expected in str(error), error
        else:
            raise AssertionError(f"new {key} --from {source} did not refuse")

    replaced = Themes().new("binc", source="mafia")
    rows = {row[0]: row for row in Themes().rows()}
    assert rows["my-shop"][2] == "user" and rows["binc"][2] == "user, replaces built-in, default", rows
    replaced.unlink()
    themes = Themes()
    assert themes.check() == 5 and not themes.problems, themes.problems

    good = json.loads((THEMES_DIR / "binc.json").read_text())
    cases = {
        "roles: missing key 'machinist'": lambda t: t["roles"].pop("machinist"),
        "roles: extra key 'janitor'": lambda t: t["roles"].update(janitor=t["roles"]["machinist"]),
        "top level: missing key 'crews'": lambda t: t.pop("crews"),
        "top level: missing key 'departments'": lambda t: t.pop("departments"),
        "departments: extra key 'places'": lambda t: t["departments"].update(places="Places"),
        "top level: extra key 'events'": lambda t: t.update(events={}),
        "roles.architect: missing key 'form'": lambda t: t["roles"]["architect"].pop("form"),
        "roles.foreman.form: '<name> the <title>' is not one of":
            lambda t: t["roles"]["foreman"].update(form="<name> the <title>"),
        "crews.line: shorter than 1": lambda t: t["crews"].update(line=""),
        "people.client: must be a string": lambda t: t["people"].update(client=3),
        "roles.principal.title: ' Principal' does not match":
            lambda t: t["roles"]["principal"].update(title=" Principal"),
        "key: 'other' must equal the file name": lambda t: t.update(key="other"),
        "repeated title Architect": lambda t: t["roles"]["principal"].update(title="Architect"),
        "repeated title Client": lambda t: t["people"]["chief-engineer"].update(title="Client"),
        "repeated title Design": lambda t: t["departments"].update(qc="Design"),
        "people.client: 'Out-of-Town Boss' has more than 3 words":
            lambda t: t["people"].update(client="Out-of-Town Boss"),
        "roles.principal.title: 'Lord President of the Council' has more than 3 words":
            lambda t: t["roles"]["principal"].update(title="Lord President of the Council"),
    }
    assert [word_count(t) for t in ("Don", "Tech Lead", "the Treasury", "Man-at-Arms",
                                    "Shipping and Receiving", "the")] == [1, 2, 1, 3, 3, 1]
    themes = Themes()
    themes.check([THEMES_DIR / "binc.json"])
    assert "Shipping and Receiving" in themes.long_titles[THEMES_DIR / "binc.json"]
    assert "Machinist" not in themes.long_titles[THEMES_DIR / "binc.json"]

    broken = home / "broken" / "binc.json"
    broken.parent.mkdir()
    for expected, change in cases.items():
        theme = json.loads(json.dumps(good))
        change(theme)
        broken.write_text(json.dumps(theme))
        themes = Themes()
        assert themes.check([broken]) == 1, "check FILE checked other files"
        assert any(p.startswith(f"{broken}: ") and expected in p for p in themes.problems), \
            f"{expected!r} not in {themes.problems}"

    roles_file = home / "roles.json"
    roles = json.loads((THEMES_DIR.parent / "roles.json").read_text())
    roles["janitor"] = roles["machinist"]
    roles_file.write_text(json.dumps(roles))
    themes = Themes(ThemesParams(roles_file=roles_file))
    themes.check()
    assert any("roles must equal" in p for p in themes.problems), "a new role in roles.json passed"


def main() -> None:
    parser = argparse.ArgumentParser(prog="binc themes", description=__doc__.split("\n\n")[0])
    parser.add_argument("--selftest", action="store_true",
                        help="Run the self-test with BINC_HOME in a temporary folder, and exit.")
    commands = parser.add_subparsers(dest="command", metavar="COMMAND")
    check = commands.add_parser("check", help="Check every built-in and user theme, or only the named files.")
    check.add_argument("files", nargs="*", type=Path, metavar="FILE", help="A theme file to check.")
    commands.add_parser("list", help="Print each theme's key, title, and source.")
    new = commands.add_parser("new", help="Write a user theme in $BINC_HOME/themes/, copied from a theme.")
    new.add_argument("key", help="The new theme key: lower-case letters, digits, and hyphens.")
    new.add_argument("--from", dest="source", default=DEFAULT_THEME, metavar="THEME",
                     help="The theme to copy. Default: binc.")
    args = parser.parse_args()
    if args.selftest:
        selftest()
        return
    if args.command is None:
        parser.error("give a command: check, list, or new")
    themes = Themes()
    if args.command == "check":
        count = themes.check(args.files or None)
        for problem in themes.problems:
            print(f"problem: {problem}", file=sys.stderr)
        for path, titles in themes.long_titles.items():
            if titles:
                print(f"{path.name}: {len(titles)} titles of two or three words: {', '.join(titles)}")
        print(f"{count} theme{'' if count == 1 else 's'}, {len(themes.problems)} problems")
        sys.exit(1 if themes.problems else 0)
    if args.command == "list":
        rows = themes.rows()
        width = max(len(row[0]) for row in rows)
        title_width = max(len(row[1]) for row in rows)
        for key, title, source in rows:
            print(f"{key:<{width}}  {title:<{title_width}}  {source}")
        return
    try:
        path = themes.new(args.key, args.source)
    except ValueError as error:
        print(f"binc themes new: {error}", file=sys.stderr)
        sys.exit(1)
    print(f"wrote {path}")


if __name__ == "__main__":
    main()
