# Commits

- **Commit only with the user's permission.** A green check or a stage
  boundary is not permission. Leave finished work uncommitted, and say that
  it is ready.
- **Message format.** A one-line summary, then bullets. If the branch or the
  task has a ticket ID, prefix the summary with it
  (`#41 Hide prices on viewer share links`).
  - The summary says what the commit does, in the imperative. It does not
    name the files. "Ask before a force push in coding-standards", not
    "Update general.md".
  - At most about 4 bullets.
  - A bullet says what changed, not how it works. The mechanism is in the
    code and the design doc. "Add day-move handling to
    `PATCH /activities/:id`", not a paragraph on the algorithm.
  - Scale the detail to the size of the commit. A small commit can name
    its one change exactly. In a large commit, each bullet names one
    main topic in one or two lines. The docs and the code hold the
    options, the refusals, and the exit codes.
  - Each bullet is at most 2 to 3 lines, wrapped at 80 columns. Indent each
    continuation line by two spaces, so it lines up with the text after
    "- ".
- **The ticket prefix names the ticket whose scope covers the change.** A
  new effort gets its own ticket.
- **Each commit covers one topic area, and passes the checks alone.** The
  history reads in the order that the design makes sense.
- **An MR or PR description describes the change against its target branch only.**
  Each claim in it is true for the final diff, and a bullet is at most 2
  lines.
- **Fold fixes into the most recent commit that touched the file**, with
  `git commit --fixup` and `git rebase --autosquash`. That commit must be
  one you can rewrite (see the next rule). Do not add a standalone "fix"
  or "update" commit. Do not reach past later commits to the original one:
  that causes a cascade of rebase conflicts for no benefit. Batch small fixes
  into one fold where convenient.
- **Rewrite only history that you own.** You can rewrite a commit that is
  not pushed. You can also rewrite a pushed commit that a stage of the
  current plan made, on a branch that exists only for that plan. Ask before
  you push the result with `git push --force-with-lease`. On any other
  pushed branch, never rewrite history. Use a plain fix commit instead.
- **Fold interim code away.** Code that exists only so that each commit of
  a staged change can be tested is folded into its stage before the change
  ships. No commit in the final history adds a file that a later commit
  deletes. "Rewrite only history that you own" limits this rule.
- **Save finished but unwanted work as a patch.** Do not leave it in the
  working tree. `git format-patch` it, clean the tree, and apply it later
  with `git am -3`, which survives small changes where plain `git am` fails.
- **To amend an older commit while a build or test reads the working tree**,
  use a temporary worktree. Amend there, cherry-pick the later commits onto
  it, then `git reset --mixed` the main tree to the result.
- **Run the formatter when you prepare a commit**, not before each build.
  If the project is not fully formatted, format only what you changed.
