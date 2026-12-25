# Pebble: the stock ledger of a mountain hut

Pebble reads a ledger file, keeps the stock of each shelf, and prints a
report. It has three modules, and it uses only the Python standard
library. Each rule has a label, such as P3 or S4.

## Words

- An **amount** is a count of grams: an integer of 1 or more.
- A **shelf** is one capital letter and one digit, such as `B2`.
- An **item** is a name, such as `oat-meal`.
- A **level** is the stock of one item on one shelf.

## Module 1: `peb_parse.py`

`parse(text)` takes the text of a ledger file, and returns a list of
`Entry` in file order. The module defines these two names:

```python
class Entry(NamedTuple):
    line: int               # the line number, from 1
    kind: str               # "+", "-", "=", or ">"
    item: str               # "" for a move
    grams: int              # 0 for a move
    shelf: str              # for a move: the target shelf
    tags: tuple[str, ...]   # for a move: the source shelf, as one text


class PebbleError(Exception):
    line: int
    code: str               # "E1" to "E7"
```

`PebbleError(line, code)` makes an error. `str(error)` is
`line <line>: <code>`, such as `line 4: E2`.

- **P1.** The text splits into lines at each `\n`. The first line has the
  number 1. Each line counts, also a line that gives no entry.
- **P2.** A line of only spaces and tabs gives no entry. A line is a
  comment when its first character that is not a space or a tab starts
  the text `;;`. A comment gives no entry. The text `;;` at each other
  place is not a comment.
- **P3.** Each other line splits into fields at each run of spaces and
  tabs. Spaces and tabs at the two ends of the line make no field.
- **P4.** An entry line has the form
  `<sign> <amount> <item> [@<shelf>] [#<tag>]...`. The sign is `+` for a
  delivery, `-` for a use, or `=` for a count. A first field that is none
  of these, and is not `>`, is the fault E1.
- **P5.** The amount field is a number and a unit, with nothing between
  them. The units are `g` (1 gram), `h` (a handful, 40 grams), `k`
  (1000 grams), and `s` (a sack, 12500 grams). The number has 1 to 4
  digits, and its first digit is not `0`. Only with the unit `k`, the
  number can end with a point and exactly one digit, as in `1.5k`, which
  is 1500 grams. Before a point, the number can also be the one digit
  `0`, as in `0.5k`. An amount of 0 grams, a field of each other form,
  and a missing field are the fault E2.
- **P6.** The item starts with a lower-case letter. Each other character
  is a lower-case letter, a digit, or a hyphen. The item has at most 16
  characters, and its last character is not a hyphen. An item of each
  other form, and a missing item, are the fault E3.
- **P7.** Each field after the item starts with `@` or with `#`. A field
  that starts with another character is the fault E6.
- **P8.** A shelf field is `@` and a shelf, such as `@B2`. An entry has at
  most one. A shelf field of another form, a second shelf field, and a
  shelf field after a tag field are the fault E4. An entry with no shelf
  field has the shelf `A0`.
- **P9.** A tag field is `#` and 1 to 8 lower-case letters. A tag field of
  another form is the fault E5. A tag field on a `=` line is the fault
  E5. A tag that the line holds already gives no second tag: the tags
  keep the order of their first use.
- **P10.** A move line has the form `> <shelf> <shelf>`: the source shelf,
  and then the target shelf, each without `@`. A move line with fewer or
  more than three fields is the fault E6, and the parser checks this
  count first. A field that is not a shelf is the fault E4. Two equal
  shelves are the fault E4. The entry of a move has the kind `>`, the
  item `""`, 0 grams, the target as its shelf, and the source as its one
  tag.
- **P11.** The parser reads the fields of a line from left to right. It
  raises `PebbleError` for the first fault, with the number of the line.
  It reads no line after a line with a fault.

## Module 2: `peb_store.py`

`apply(entries)` takes the list that `parse` returns. It returns a `dict`
that maps each `(shelf, item)` pair to its `Level`. The module imports
`PebbleError` from `peb_parse`, and defines this name:

```python
class Level(NamedTuple):
    grams: int              # the stock
    short: int              # the grams that a use asked for and did not get
    tags: tuple[str, ...]
```

- **S1.** `apply` takes the entries in order. A level that the result
  does not hold counts as 0 grams, 0 short, and no tags.
- **S2.** A delivery (`+`) pays the short first. It takes the smaller of
  the short and its grams away from the two of them. Then it adds the
  grams that stay to the level. Each tag of the entry that the level
  lacks goes to the end of the tags of the level.
- **S3.** A use (`-`) takes its grams away from the level. When the level
  has fewer grams, the level goes to 0 grams, and the short grows by the
  difference. A use with the tag `spoil` never changes the short. No tag
  of a use goes to the level.
- **S4.** A count (`=`) sets the grams of the level to its amount, and
  the short to 0. The tags of the level stay.
- **S5.** A move (`>`) takes each level of the source shelf to the same
  item on the target shelf. The grams add, and the short adds. The move
  pays no short. The tags of the target come first, and then each tag of
  the source that the target lacks. The source level goes. A move from a
  shelf with no level changes nothing.
- **S6.** One shelf holds at most 20000 grams, as the sum of its levels.
  When a delivery, a count, or a move makes one shelf hold more, `apply`
  raises `PebbleError(entry.line, "E7")`. For a delivery, only the grams
  that stay after rule S2 count. Exactly 20000 grams are not a fault.
- **S7.** After each entry, a level with 0 grams and 0 short goes from
  the result, with its tags.

## Module 3: `peb_report.py`

`report(store, low=500)` takes the result of `apply`, and returns a list
of lines.

- **R1.** The text of an amount: 0 grams is `none`. Fewer than 1000 grams
  is the grams and `g`, such as `640g`. Each other amount is in `k`, cut
  down to one decimal and never rounded up: 1999 grams is `1.9k`. A
  decimal of 0 is left out: 2040 grams is `2k`.
- **R2.** Each level gives one line: `<shelf> <item> <amount>`. Then come
  these words, each after one space, in this order: `LOW` when the grams
  are more than 0 and fewer than `low`. `SHORT <amount>` when the short
  is more than 0. Each tag as `#<tag>`, in alphabetical order.
- **R3.** The lines are in the order of the shelf digit, and then of the
  shelf letter: `B1` comes before `A2`. On one shelf, each level with a
  short comes first. Then the order is the order of the item names as
  Python compares two `str` values.
- **R4.** The last line is `total <amount> on <n> shelves`. The amount is
  the sum of the grams of each level. `<n>` is the count of the shelves
  that have a level. The word is `shelves` for each count. The report of
  an empty store is the one line `total none on 0 shelves`.
- **R5.** `python3 peb_report.py <file> [--low <n>]` reads the file,
  and prints the lines of the report to stdout. It exits with the status
  0, or with 1 when a line holds `SHORT`. On a `PebbleError`, it prints
  nothing to stdout, prints `error: line <line>: <code>` to stderr, and
  exits with the status 2. When it cannot read the file, it prints
  `error: no file <file>` to stderr, and exits with the status 3.
