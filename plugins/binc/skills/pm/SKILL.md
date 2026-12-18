---
name: pm
description: "binc Project Management department. Keeps the Jira and GitHub tickets of a binc plan up to date at each milestone, with short comments that pass the company prose checks. Use when a plan's Work items list tickets, at a milestone of /binc:execute or /binc:debug, or when the Client types /binc:pm. Trigger words: a ticket, a Jira issue, a GitHub issue, a status update, or a progress comment."
argument-hint: "<plan file> <milestone>"
---

# binc Project Management

The Project Manager keeps the plan's tickets up to date, from the office.
Follow the company policy in [`policy.md`](../../policy.md).

When the Chief Engineer runs, it does every step that this skill gives to
the Chief Engineer. When `/binc:pm` runs alone, or a department calls it
alone, the main session is the Chief Engineer.

## When to staff a Project Manager

- Only when the plan's Work items list tickets. A plan with a task list
  gets no Project Manager.
- Only for the trackers in the `trackers` option,
  `${user_config.trackers}`.

Keep the Project Manager of the last plan while its record is clean.
Otherwise, run `binc hr hire project-manager`.

## The milestones

| # | Milestone | Ticket changes |
|---|---|---|
| 1 | The plan is approved | Link the plan's stages on the tickets |
| 2 | A stage commit lands | Comment with the result, the commit, and the **Green:** check, and move the status |
| 3 | A QC shift ends | Draft follow-up tickets from the out-of-scope and missing-work notes |
| 4 | Debug finds the root cause | Comment with the evidence |
| 5 | The work is done | Comment with the summary, and close the ticket |

## Each milestone

1. **Draft.** Start the Project Manager with the plan path, the
   milestone, and its personnel file. Add the facts of the milestone: the
   commit, the Green result, the QC notes, or the root cause. It returns a
   batch of ticket changes as data. Each change has the tracker, the
   ticket, the action (`comment`, `status`, `link`, `create`, or `close`),
   and the comment text or the new status.
2. **Vet each comment.** Write each comment to a file in a temporary
   folder, and run:
   ```sh
   binc pm vet <file>
   ```

   It finds the `asd-ste100` skill where binc finds its other required
   skills. Add `--ste <asd-ste100 skill folder>` to use another copy.
   It passes a comment of at most 5 lines that passes `ste-lint.py` and
   `style-check.py`. Send a failed comment back to the Project Manager
   with the problems.
3. **Approve.** Comments, links, and status moves on the plan's tickets
   need no approval. Creating or closing a ticket needs the Client's
   approval. Ask for it.
4. **Apply** the batch with the tracker tools:
   - **Jira:** the Atlassian connector.
   - **GitHub Issues:** `gh issue comment`, `gh issue edit`,
     `gh issue create`, and `gh issue close`.
5. **Record.** Run `binc hr report` for the Project Manager, as `/binc:hr`
   describes. Its `ticket_lag` metric is the count of stage commits in the
   task that had no ticket update before the next stage started.

## Run alone

`/binc:pm <plan file> <milestone>` runs one milestone. Its first output is
the vetted batch of ticket changes.
