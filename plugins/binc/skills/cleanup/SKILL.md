---
name: cleanup
description: "binc cleanup. Removes the old files that binc left behind: worktrees, branches, scratch folders, shift folders, handoffs, bindings, and files in binc-out. It shows the Client the report, asks one question, and removes the listed items after a yes. Use when the Client asks to clean up binc files, or types /binc:cleanup. To clean up the commits of a branch, use /binc:qc. Trigger words: clean up binc files, binc clutter, the state folder, old shift folders, or stale worktrees."
argument-hint: "[days]"
---

# binc cleanup

`/binc:cleanup` removes the old files that binc left behind. Follow the
company policy in [`policy.md`](../../policy.md).

The skill has no role card. When the Chief Engineer runs, it does each
step. When `/binc:cleanup` runs alone, the main session does each step.

## What is old

An item is old when both of these conditions are true:

1. Its last change is `N` days ago or more. `N` is the `--days` option of
   `binc cleanup`, and the default is 7.
2. No period is open, or the last change is before the start of the open
   period.

The last change of a file is its modification time. The last change of a
folder is the newest modification time of the folder itself or of anything under it. The last change
of a binding is the time when HR bound the worker.

The worktrees, the recorded branches, and the scratch folders do not
follow this rule. For them, `binc cleanup` uses the rules of
`binc qc cleanup --sweep`, and the report gives a reason only for an item that the sweep keeps.
A binc branch that HEAD or a remote holds, and a binding whose worker file
or tree is gone, are items at any age. A file of `binc-out` is an item
only when its period ended.

## What the command never removes

- A personnel file, and an alumni file.
- A log file.
- A Consultant store.
- A ledger file, when you do not give `--ledgers`.

A removed ledger file takes its periods out of `binc finance payroll`. So
the report lists the ledger files only with `--ledgers`.

## The steps

1. Check that no Workflow tool call of this session is still open. A
   workflow can use a folder of the list. When a call is open, tell the
   Client to run `/binc:cleanup` again after it ends, and stop. The skill
   needs no check for a worker: `binc cleanup --apply` exits 1 when a
   bound worker runs.
2. Run `binc cleanup`.
   - Add `--days <N>` when the Client gives `N`, the age in days.
   - Add `--ledgers` only when the Client asks to remove the ledger files.
3. Show the report to the Client:
   - A table with the count of items of each kind. Take the kinds from
     `items` in `cleanup-list.json`.
   - Each `ledger` line, each `binc-out file` line, and each line that
     starts with `qc_cleanup: would keep`, in full.
   - The path of `cleanup-list.json` for the other lines.

   When the report has no item, tell the Client, and stop.
4. Ask one question with `AskUserQuestion`: remove each listed item, or
   remove nothing. One yes covers each item of the list and no other
   item. Do not ask about each item. A Client who wants to keep an item
   says no. Then the Client can give other options, and you start again
   at step 2.
5. After a yes, run `binc cleanup --apply`. After a no, remove nothing.
   When `--apply` exits 1, show its message to the Client, and stop.
6. Report the count of removed items, and each `kept` line.
