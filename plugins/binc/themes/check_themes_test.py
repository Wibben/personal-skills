#!/usr/bin/env python3
"""Self-test of check_themes.py, which `binc themes --selftest` runs."""

from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_themes import THEMES_DIR, word_count, ThemesParams, Themes  # noqa: E402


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


VALID_NAMES = [f"Name{letter}" for letter in "ABCDEFGHIJKLMNOPQRSTUVWXY"]

# The units: a tiger team builds one line of a plan in its own worktree, and a shift is one QC shift.
UNIT_KEYS = ["shift", "tiger-team"]
BINC_UNITS = {"tiger-team": "Tiger Team", "shift": "Shift"}
UNIT_CASES = {
    "top level: missing key 'units'": lambda t: t.pop("units", None),
    "units: missing key 'tiger-team'": lambda t: t.update(units={"shift": "Shift"}),
    "units: missing key 'shift'": lambda t: t.update(units={"tiger-team": "Tiger Team"}),
    "units: extra key 'squad'": lambda t: t.update(units={**BINC_UNITS, "squad": "Squad"}),
    "units.tiger-team: 'Small Fast Strike Team' has more than 3 words":
        lambda t: t.update(units={**BINC_UNITS, "tiger-team": "Small Fast Strike Team"}),
    "units.shift: 'Hand-Picked Night Crew' has more than 3 words":
        lambda t: t.update(units={**BINC_UNITS, "shift": "Hand-Picked Night Crew"}),
    "units: repeated title Crew": lambda t: t.update(units={"tiger-team": "Crew", "shift": "Crew"}),
}


def check_builtin_units() -> None:
    """Each built-in theme has units with exactly the two unit keys."""
    for key in ("binc", "kingdom", "mafia"):
        units = json.loads((THEMES_DIR / f"{key}.json").read_text()).get("units")
        assert isinstance(units, dict) and sorted(units) == UNIT_KEYS, f"{key}.json: units is {units!r}"


def check_binc_units() -> None:
    """The binc theme titles the units Tiger Team and Shift."""
    units = json.loads((THEMES_DIR / "binc.json").read_text()).get("units")
    assert units == BINC_UNITS, f"binc.json: units is {units!r}, expected {BINC_UNITS!r}"


def check_unit_long_titles() -> None:
    """check lists a unit title of two words with the other long titles."""
    themes = Themes()
    themes.check([THEMES_DIR / "binc.json"])
    listed = themes.long_titles.get(THEMES_DIR / "binc.json", [])
    assert "Tiger Team" in listed, f"Tiger Team is not in the long titles {listed}"


def check_units_own_group(broken: Path, good: dict) -> None:
    """A unit title can equal a title of another group, because units is a group of its own."""
    for units in ({"tiger-team": good["roles"]["machinist"]["title"], "shift": good["departments"]["design"]},
                  {"tiger-team": good["crews"]["line"], "shift": good["lenses"]["scheduler"]}):
        broken.write_text(json.dumps({**good, "units": units}))
        themes = Themes()
        themes.check([broken])
        assert not themes.problems, f"units {units} has problems: {themes.problems}"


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
        # Step 4b: a theme's names are 20 or more different names, each a capital and then letters.
        "'zed' does not match ^[A-Z][A-Za-z]*$": lambda t: t.update(names=[*VALID_NAMES[:19], "zed"]),
        f"names: repeated name {VALID_NAMES[0]}": lambda t: t.update(names=[*VALID_NAMES[:20], VALID_NAMES[0]]),
        "names: fewer than 20 items": lambda t: t.update(names=VALID_NAMES[:19]),
        # Step 6c: each theme names the crews validation, survey, and history, and they are QC crews.
        "crews: missing key 'validation'": lambda t: t["crews"].pop("validation", None),
        "crews: missing key 'survey'": lambda t: t["crews"].pop("survey", None),
        "crews: missing key 'history'": lambda t: t["crews"].pop("history", None),
        "crews: repeated title Calibrators": lambda t: t["crews"].update(survey=t["crews"]["logic"]),
        **UNIT_CASES,
    }
    assert [word_count(t) for t in ("Don", "Tech Lead", "the Treasury", "Man-at-Arms",
                                    "Shipping and Receiving", "the")] == [1, 2, 1, 3, 3, 1]
    themes = Themes()
    themes.check([THEMES_DIR / "binc.json"])
    assert "Shipping and Receiving" in themes.long_titles[THEMES_DIR / "binc.json"]
    assert "Machinist" not in themes.long_titles[THEMES_DIR / "binc.json"]
    check_builtin_units()
    check_binc_units()
    check_unit_long_titles()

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

    # Step 4b: a theme with 20 good names is valid.
    theme = json.loads(json.dumps(good))
    theme["names"] = VALID_NAMES[:20]
    broken.write_text(json.dumps(theme))
    themes = Themes()
    themes.check([broken])
    assert not themes.problems, f"a theme with 20 good names has problems: {themes.problems}"
    check_units_own_group(broken, good)

    roles_file = home / "roles.json"
    roles = json.loads((THEMES_DIR.parent / "roles.json").read_text())
    roles["janitor"] = roles["machinist"]
    roles_file.write_text(json.dumps(roles))
    themes = Themes(ThemesParams(roles_file=roles_file))
    themes.check()
    assert any("roles must equal" in p for p in themes.problems), "a new role in roles.json passed"


if __name__ == "__main__":
    selftest()
