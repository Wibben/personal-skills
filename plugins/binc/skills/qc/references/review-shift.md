# A review shift

This file is a part of [`SKILL.md`](../SKILL.md) of `/binc:qc`. `$qc` and
each step of "Run a shift" are in that file.

A review shift reviews a change of another author, and returns its
findings to the Client as comments. It follows "Run a shift", with these
differences:

- **Intake.** Ask the Client once for every source: the ticket, each MR
  or PR description, the plan, and each page of notes. For a stack, also
  ask for the branches in order, and for the target branch. Start no
  worker before the Client answers.
- **The trees** of step 1. For one branch, step 1 applies. For a stack,
  create one detached worktree for each branch:

  ```bash
  git worktree add --detach "$qc/trees/<branch slug>" <branch>
  ```

  `<branch slug>` is the branch name with / replaced by -, as the
  `<slug>` of "Run a shift". `repo` is the tree of the top branch. For a
  stack, `<slug>` is the slug of the top branch.
- **The base** of step 2. In a stack, the base of a branch is the tip of
  the branch under it. The base of the first branch is the merge base
  with the target branch.
- **The scope** of step 3. Add the heading "Commands", with the exact
  commands that a Reviewer runs: the tests, the hooks, and the inputs
  that must pass and must fail. Under "Extension points", write "None.",
  unless the Client says that the Client approved the plan.
- **Check the tools** before step 5. Run each command of "Commands" once
  in each tree, before you staff the shift. One branch has one tree. A
  stack has one tree for each branch, and the commands of the scope of a
  branch run in the tree of that branch.
  - When a tool is missing, install it, or ask the Client.
  - Write each command the way that it works on this host.
  - Do not start the workflow while a command fails for a reason that is
    not the change.

  After the check, run `git status --porcelain` in each tree. It must
  print nothing. Remove each file that the commands made before you start
  the workflow. So the tree check of step 7 shows only what the shift
  changed.
- **The parts** of step 4. A stack has one or more parts for each branch,
  in the order of the stack. Each entry of `parts` gets `branch`, `repo`,
  and `base`. `binc qc parts` takes one base and one tree. So for a
  stack, write the part folders of each branch by hand, each with its
  `change.diff` and its `scope.md`.
- **The staff** of step 5. The count of Inspectors is the count of a
  normal shift without the Record Clerk, plus 1 for the Stack Reviewer of
  a stack. Each Inspector works from the card `binc:reviewer`. The size
  rule of step 5 applies. For a stack, also turn off `docs` and `reuse`,
  unless the Client asks for more crews. The Wiring Inspectors work in
  each review shift. The crew key of the Stack Reviewer is `stack`, so
  `inspector:stack` gives it its own model.
- **The workflow** of step 6. Give `mode: "review"`. Give no
  `commitsFile` and no `green`. Give `survey` only for one branch. For a
  stack, `base` is the base of the first branch, and each entry of
  `parts` gives its own `base`.
- **The tree check** of step 7. No Green check runs. `git status
  --porcelain` must print nothing in each tree. Revert each tracked file
  that it prints, delete each other file, and name each one in the
  report. The proof folder of each part is outside each tree, and it
  stays.
- **The findings file.** Run
  `binc qc findings new <run folder> binc-out/<slug>_findings.json`. In a
  secondary instance, the file and the review report go in
  `binc-out/<name>/`, as the patch of "Run a shift" does: run
  `mkdir -p binc-out/<name>` first. The tool prints two counts. Compare
  them with `findings` and `rejected` of the result. When they differ,
  stop, and tell the Client.
- **The report** of step 8. Run `binc qc findings report` on the findings
  file, and write its output to `binc-out/<slug>_review.md`, or to
  `binc-out/<name>/<slug>_review.md` in a secondary instance. Give the
  Client the path, the table of counts, and each blocker. Take each count
  and each status from the output of the tool. Never count by hand. Use a
  finding ID only for a finding of the file. Add no finding in the
  report: a problem that you see goes to the Client as a note outside the
  findings. Also report `change_verdict`, each `fact_conflicts` note, and
  each Reviewer that returned nothing.
- **The record** of step 9. A Reviewer's task has the `metrics` of its
  entry: `edit_taken`. A crew that reports no finding gets no verifying
  call, and each of its Reviewers has `edit_taken` of `[0, 0]`. A
  Reviewer's task has no metric only when the verifying call of its crew
  ran and returned nothing. The findings call runs in each review, so the
  Chief Inspector has one entry for the run, with `metrics: {}` and no
  `commit`. Its tokens are the sum of each label
  that holds `Chief Inspector`.
- **Patches.** Make a patch only when the Client asks, and only for the
  findings that the Client chooses. Run a normal shift on the branch of
  the findings. Its scope gets the heading "Chosen findings", with the
  path of the findings file, and the ID and the title of each chosen
  finding. Turn off `docs` and `reuse`. After the shift, set the status
  of each chosen finding with `binc qc findings set`:
  - `patched` when the shift applied each edit for it
  - `partly-patched` when the shift applied one edit for it and dropped
    another
  - no change when the shift applied no edit for it

  Then make the report again.
