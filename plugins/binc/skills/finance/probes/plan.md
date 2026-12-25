# pebble: the stock ledger of a mountain hut

Three Python modules read a ledger file, keep the stock of each shelf,
and print a report. The work is done when the tests of each module pass
and the command of rule R5 prints the report of a ledger file.

## Work items

| Task | Title |
|---|---|
| T1 | `peb_parse.py`: the parser of rules P1 to P11 |
| T2 | `peb_store.py`: the stock of rules S1 to S7 |
| T3 | `peb_report.py`: the report and the command of rules R1 to R5 |

## Where we are

The repository holds `SPEC.md` only. `SPEC.md` gives each rule of the
three modules, and each name that a module defines. No code and no test
exists, so no check passes today.

## Staging

Each Green check runs in the root folder of the repository. The tests of
a module are in `<module>_test.py` next to it, and the stage commit holds
them. Run a test file with `python3 <file>`: it exits with the status 0
only when each test passes.

### Stage 1 — T1: the parser reads a ledger file

**Result:** `parse(text)` returns the entries of a ledger text, and raises
`PebbleError` for the first fault.

- **Depends on:** none

1. Write `peb_parse.py` with `Entry`, `PebbleError`, and `parse`, as rules
   P1 to P11 of `SPEC.md` describe.

**Green:** `python3 peb_parse_test.py` passes.

#### Additional context

- **Design.** One function reads one line, and returns an `Entry` or
  nothing. `parse` adds the line number.

### Stage 2 — T2: the store applies the entries

**Result:** `apply(entries)` returns the level of each item on each shelf.

- **Depends on:** Stage 1

1. Write `peb_store.py` with `Level` and `apply`, as rules S1 to S7 of
   `SPEC.md` describe.

**Green:** `python3 peb_store_test.py` passes, and
`python3 peb_parse_test.py` passes.

#### Additional context

- **Preconditions.** `peb_parse.py` of Stage 1 exists: `peb_store.py`
  imports `PebbleError` from it.
- **Design.** `apply` keeps the levels in one `dict`, and checks rule S6
  before it changes the `dict`.

### Stage 3 — T3: the report and the command

**Result:** `python3 peb_report.py <file>` prints the report of a ledger
file.

- **Depends on:** Stage 2

1. Write `report` in `peb_report.py`, as rules R1 to R4 of `SPEC.md`
   describe.
2. Add the command of rule R5 to `peb_report.py`.

**Green:** `python3 peb_report_test.py` passes,
`python3 peb_store_test.py` passes, and `python3 peb_parse_test.py`
passes.

#### Additional context

- **Preconditions.** `peb_parse.py` of Stage 1 and `peb_store.py` of
  Stage 2 exist: the command calls `parse` and `apply`.

## Verification

| Check | Pattern | Applies to |
|---|---|---|
| The tests of the parser | `python3 peb_parse_test.py` exits with 0 | Stages 1 to 3 |
| The tests of the store | `python3 peb_store_test.py` exits with 0 | Stages 2 and 3 |
| The tests of the report | `python3 peb_report_test.py` exits with 0 | Stage 3 |

## Files to reference

- `SPEC.md` — each rule, and each name that a module defines

## Coding practices

Follow `general.md` and `python.md` of the `coding-standards` skill. Use
only the Python standard library.
