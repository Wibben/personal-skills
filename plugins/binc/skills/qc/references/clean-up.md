# Clean up

This file is a part of [`SKILL.md`](../SKILL.md) of `/binc:qc`. `$qc` and
each step of "Run a shift" are in that file.

A cleanup folds each group of commits into one commit, and can put the
groups in a new order. It keeps the final tree, and it never changes a
pushed commit. It also removes what binc made for the work: its
worktrees, the branches of the recorded ones, and the scratch folders.
The Record Clerk proposes the groups. Before a cleanup, no worker runs,
the tree is clean, and the edits of the shift are committed, or the shift
applied none. The Chief Engineer does these steps:

1. **Permission.** At the end of a plan in `independent` mode, the
   Client's choice of the mode allows the cleanup of the plan's own
   commits, a new order included. In each other case, show the groups and
   ask the Client. In `staged` mode at the end of a plan, ask one question
   for both: the commit of the integration shift's edits, and the
   cleanup. Without that commit, change no commit, and do only step 8. A
   secondary instance with `tree: shared` never changes a commit. It
   reports the groups, and does only step 8.
2. **Base.** For a plan, the base is the commit before Stage 1, which is
   the base of the integration shift. For a branch, the base is the
   output of `binc qc cleanup --print-base --repo <tree>`. When
   `git rev-list --count <base>..HEAD` prints less than 2, do only step 8.
3. **Groups.** The result of the shift has `fold_groups`, in the order of
   the history. It can also have `reorder_groups`, where each group has
   its `paths`. Take `reorder_groups` when the result has them and the
   project has a check command. Otherwise, take `fold_groups`. With
   `parts`, take them from `shifts[0]`, because the Record Clerk works in
   the first part only. Write `{"groups": <groups>}` to
   `$qc/cleanup.json`. A commit of the integration shift's edits is newer
   than `commits.txt`. When the shift made that commit, add its hash to
   the last group of `fold_groups`. For `reorder_groups`, add its hash to
   the group whose `paths` hold most of its files. When one of its files
   is under the `paths` of no group, add the file to the `paths` of that
   group.
4. **Dry run.** Run this command. It prints one line for each group, and
   it removes nothing:

   ```bash
   binc qc cleanup --repo <tree> --base <base> --groups "$qc/cleanup.json" --dry-run
   ```

   - When it refuses a pushed commit, tell the Client, and do only
     step 8.
   - When it refuses `reorder_groups`, write `fold_groups` to
     `$qc/cleanup.json`, and run it again.
   - When it refuses the cover of `fold_groups`, run a history shift
     once, and use its groups. After a second refusal, tell the Client,
     and do only step 8.
   - When it prints a `long:` line, fix that message in
     `$qc/cleanup.json`, and run it again. The exception is project rules
     that give another commit format.
5. **Cold read.** Start one Inspector with each group's message and the
   diff of the group. For a group with `paths`, the diff is the output of
   `git diff <base> HEAD -- <paths>`. For each other group, it is the
   output of `git diff <range>`, for the range on the group's line of the
   dry run. The Inspector checks that each line of a message is true of
   the diff, and that the message leaves out no change. Fix each message
   in `$qc/cleanup.json` from its report.
6. **Clean up.** Run the command of step 4 with
   `--map "$qc/cleanup-map.json"` in place of `--dry-run`. For groups
   with `paths`, write the check command to `$qc/check.sh`, and add
   `--check "sh $qc/check.sh"`. The check command is the plan's full
   verification command, or the project's check command. Make the script
   exit with a status that is not 0 when a check fails. The tool runs it
   in a worktree of each new commit but the last one. It moves the branch
   only when each run passes. When a run fails, the tool changes nothing.
   Then write `fold_groups` to `$qc/cleanup.json`, and do steps 4 to 6
   again.

   The tool prints the old HEAD and the new HEAD. Then
   `git diff <old HEAD> HEAD` must print nothing. No other check runs
   after the cleanup, because the tree did not change. When the tool
   prints `qc_cleanup: no change`, it wrote no map. Then skip step 7.
7. **HR.** Run `binc hr remap "$qc/cleanup-map.json"`.
8. **Sweep.** The command of step 6 also removes what binc made. When
   step 6 did not run, run `binc qc cleanup --sweep --repo <tree>`. It
   removes these items, and prints one line for each item that it
   removes or keeps:
   - each worktree in the folder that holds the shift folders of the
     instance
   - each worktree that `binc qc cleanup --made` recorded, and its branch
   - the scratch folders in the state folder

   It keeps a worktree with a change that the tree of `--repo` does not
   hold. It never removes the tree of `--repo`, another worktree, or
   another branch. With `--dry-run`, it lists the items and removes
   nothing.
9. **Report.** Give the Client the groups, the old HEAD, the new HEAD,
   and each item that the tool removed or kept. binc makes no backup
   branch. To undo the cleanup, the Client runs
   `git reset --soft <old HEAD>`. The reflog of the branch keeps the old
   commits, for 30 days by default. binc never pushes the result.
