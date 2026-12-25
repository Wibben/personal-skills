# Tiger teams

This file is a part of [`SKILL.md`](../SKILL.md) of `/binc:execute`. The
build loop and each section that this file names are in that file.

A plan can put independent stages in tiger teams, as the `staged-plan`
skill describes. Each tiger team builds its stages in its own worktree,
at the same time as each other tiger team of its group. At the sync stage,
the tiger teams merge into the main tree. The main tree is the worktree
of the session. The main branch is the branch that is checked out there.
The main line is the stages with no `**Tiger team:**` line.

1. **When.** The mode is `independent`, the instance is the primary
   instance, and the plan has a `**Tiger team:**` line. In each other
   case, build the stages in number order. Then a sync stage is only its
   **Green:** check.
2. **Start the tiger teams of a group** when the first tiger team stage
   of the group is next. The main tree is clean. For each tiger team of
   the group, run `binc teams start <plan file> <team>` in the main tree.
   Each tiger team starts from the same HEAD.

   `<plan stem>` is the plan's file name without `_plan.md`, and `<team>`
   is the name on the `**Tiger team:**` line. `$qc` is the parent folder
   of the worktree path that the command prints. It is also the shift
   folder of the QC shifts of the tiger team.
3. **Staff** one Toolmaker and one Machinist for each tiger team. The QC
   workers serve each tiger team.
4. **Build** each tiger team with the [build loop](../SKILL.md#build-loop), one stage
   after the other. The tiger teams run at the same time. In a tiger
   team, each step of the loop uses the worktree of the tiger team:
   - Each `git` command runs with `-C <worktree>`, and
     `binc commit amend` runs with `--repo <worktree>`.
   - Each binding has `--tree <worktree>`.
   - The Machinist's paths are the globs of the stage's `**Touches:**`
     line.
   - Each brief names the worktree, and tells the worker to start each
     Bash command with `cd <worktree>`.
   - The QC shift gets the worktree as `repo`.
   - A Green script names each file outside the repository, such as the
     plan, by its absolute path. A worktree does not hold `binc-out/`.
5. **One at a time.** Bind and start workers of one type one at a time,
   as `/binc:hr` describes. End and start a period only on the main line,
   never while a tiger team is open.
6. **A tiger team that stops.** When a stage of one tiger team stops for
   the Client, each other tiger team of its group continues to its last
   stage. Then ask the Client.
7. **Sync** at the sync stage, when each tiger team recorded its last
   stage. Do these steps in order:
   1. Run
      `binc teams sync --repo <main tree> --map <map file> <branch>...`,
      with the branches in the order of the `**Sync:**` line. The map
      file is `<state>/handoffs/<stage>/teams-map.json`, in the handoff
      folder of the sync stage.
   2. Run `binc hr remap <map file>`.
   3. Run the **Green:** check of the sync stage in the main tree.
   4. Run `binc qc cleanup --sweep --repo <main tree>`.
8. **A sync that fails** is a pause for the Client: a conflict, or a
   failed **Green:** check. When a rebase stops, `binc teams sync`
   changes no branch.

These limits apply:

- A tiger team stage does not split into parts.
- No QC shift runs at a sync stage, because the integration shift
  reviews the whole plan.
- Only the primary instance runs tiger teams. A secondary instance has
  its shift folders in `binc/qc-<instance name>/`. With `tree: shared`,
  each of its shifts removes `$qc/worktree` and makes it again.
