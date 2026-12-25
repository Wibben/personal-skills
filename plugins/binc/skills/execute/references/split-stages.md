# Split stages

This file is a part of [`SKILL.md`](../SKILL.md) of `/binc:execute`. The
build loop and each section that this file names are in that file.

Some stages split into parts that can be built at the same time. A
subagent does not wait for the subagents that it starts, so the Chief
Engineer starts the parts itself:

1. Run the Tools step first, once for the whole stage. Then staff one
   Machinist for each part. Bind and start them one at a time,
   as `/binc:hr` describes, each in its own worktree. Add
   `<state>/handoffs/<stage>/**` and the scratch glob of step 3 of the
   build loop to each binding, each as an absolute glob. After each
   start, the new line of `git worktree list` is the worktree of that
   Machinist. Record it with `binc qc cleanup --made <path>`.
2. Each Machinist leaves its work uncommitted in its worktree. It writes
   its full report to `<state>/handoffs/<stage>/<worker file name>`, such
   as `MACHINIST-Oswin.md`. The report starts with a `DONE` or a `FAILED`
   message, as `policy.md` describes. It ends its turn with the same
   message.
3. When every Machinist has replied, staff the Foreman: keep one with a
   clean record, or run `binc hr hire foreman`. Bind it to the paths of
   the stage:
   ```sh
   binc hr bind <worker> binc:foreman --paths <glob>... '<state>/scratch/<stage>-merge/**'
   ```
   Give the path globs of each Machinist of the stage, without the
   handoff glob. Add `--allow-test-changes` only when a Machinist's
   binding has it. The last glob is the Foreman's scratch folder, as an
   absolute glob. Start the Foreman with the handoff paths, the paths
   of its binding, the path of its scratch folder, and its personnel
   file path. Run
   `binc hr bound <worker>`. Run `binc hr watch --once` when the Foreman
   reports, and act on each new line as `/binc:hr` describes. The Foreman
   reads the handoffs
   and merges the changes of each worktree into the main tree. Then it
   runs the stage's **Green:** check and reports.
4. After Green passes, run `binc qc cleanup --sweep`. It removes each
   recorded worktree whose changes the main tree holds, and its branch.
   It keeps and prints a worktree with a change that the Foreman did not
   merge.

The Chief Engineer's context holds only these messages and the
Foreman's report, never a Machinist's work. The Foreman's first Green
result is the `green_first_try` metric of the Foreman and of each
Machinist of the stage.
