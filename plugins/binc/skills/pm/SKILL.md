---
name: pm
description: "binc Project Management department. Keeps the Jira and GitHub tickets of a binc plan up to date at each milestone. It posts one progress comment on each ticket, edits it at each later milestone, and never changes a ticket's description. Each comment passes the company prose checks. Use when a plan's Work items list tickets, at a milestone of /binc:execute or /binc:debug, or when the Client types /binc:pm. Trigger words: a ticket, a Jira issue, a GitHub issue, a status update, or a progress comment."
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

| # | Milestone | Progress comment | Other ticket changes |
|---|---|---|---|
| 1 | The plan is approved | The headline, the plan summary, and one line for each stage of the ticket | None |
| 2 | A stage commit lands | The stage's line gets the commit and the **Green:** result | Move the status |
| 3 | A QC shift ends | The stage's line gets the QC result | Draft follow-up tickets from the out-of-scope and missing-work notes |
| 4 | Debug finds the root cause | The headline gets the root cause, and the summary gets the evidence | None |
| 5 | The work is done | The headline says that the work is done | Close the ticket |

A GitHub issue has no status. Move it only when the plan names a label
or a Projects field for the status.

## The progress comment

A **progress comment** is the one comment that binc keeps on a ticket for
one plan. binc posts it at the first milestone that the ticket sees, and
edits it at each later milestone. A second plan on the same ticket gets
its own progress comment.

A progress comment has three parts, with one empty line between them:

1. **The headline:** one line that states the latest result. It changes
   at each milestone.
2. **The summary:** at most 4 lines.
3. **The stage list:** one line for each stage whose heading names the
   ticket. Each line starts with `- `, and gives the stage number, what
   the stage delivers in the plan's words, and its state. For a debug
   plan, the stage list is the fix handoff.

The comment has no log of the milestones. A milestone of one stage
changes only that stage's line and the headline.

`binc pm` keeps the record of each progress comment in the project's
state folder: the comment ID, and the body that binc sent last. binc never
reads a progress comment back from a tracker. binc does not delete or edit
a comment that is not in the record. A ticket with no record gets a new
progress comment at its next milestone.

binc never changes the description or the title of a ticket that exists.
Do not pass `--body` or `--title` to `gh issue edit`. Do not send the
description field with `editJiraIssue`.

## Each milestone

1. **Draft.** For each ticket of the milestone, run:
   ```sh
   binc pm comment get <plan file> <tracker> <ticket>
   ```

   It prints `comment_id`, and `body`, the path of the body that binc sent
   last. Both are `null` when the ticket has no progress comment. Start
   the Project Manager with the plan path, the milestone, its personnel
   file, and each `body` path. Add the facts of the milestone: the commit,
   the Green result, the QC notes, or the root cause. It returns a batch
   of ticket changes as data. Each change has the tracker, the ticket, the
   action (`comment`, `status`, `create`, or `close`), and the text or the
   new status.
   - The text of a `comment` change is the whole new body of the ticket's
     progress comment.
   - A `create` change has a title and a description in place of the
     ticket and the text. The description says why the ticket exists, in
     at most 5 lines: the problem, why it matters, and the ticket that the
     work came from.
2. **Vet each comment and each description.** Write each text to a file
   in a temporary folder, and run:
   ```sh
   binc pm vet <file>
   ```

   It finds the `asd-ste100` skill where binc finds its other required
   skills. Add `--ste <asd-ste100 skill folder>` to use another copy.
   It passes a text with at most 5 lines outside the stage list, which
   passes `ste-lint.py` and `style-check.py`. A stage list line starts
   with `- `, and an empty line does not count. Send a failed text back
   to the Project Manager with the problems. Keep each vetted file for
   step 4.
3. **Approve.** The progress comment and a status move on the plan's
   tickets need no approval. Creating or closing a ticket needs the
   Client's approval. Ask for it.
4. **Apply** the batch with the tracker tools. For each `comment` change:
   1. When `comment_id` is `null`, post a new comment.
   2. Otherwise, edit the comment with that ID.
   3. When the edit fails because the tracker no longer has the comment,
      post a new comment. Name the ticket in the report to the Client.
   4. Before the next ticket, store the ID of the comment and the vetted
      file:
      ```sh
      binc pm comment set <plan file> <tracker> <ticket> <comment ID> <vetted file>
      ```

   The tracker calls:
   - **Jira:** `addOrEditJiraIssueComment` of the Atlassian connector
     takes `cloudId`, `issueIdOrKey`, and `commentBody`, which is
     Markdown. Without `commentId`, it posts a comment. With `commentId`,
     it replaces the whole body of that comment. It returns the
     `commentId`. Create, move, and close tickets with the Atlassian
     connector.
   - **GitHub Issues:** `gh issue comment <number> --body-file <file>`
     posts a comment, and prints its URL. The URL ends in
     `#issuecomment-<ID>`. This command edits the comment:
     ```sh
     gh api --method PATCH repos/{owner}/{repo}/issues/comments/<ID> -F body=@<file>
     ```

     Create, move, and close tickets with `gh issue create`,
     `gh issue edit`, and `gh issue close`.
   - Do not use `gh issue comment --edit-last`. It edits the last comment
     of the Client's `gh` login, which can be a comment that the Client
     wrote.
5. **Record.** Run `binc hr report` for the Project Manager, as `/binc:hr`
   describes. Its `ticket_lag` metric is the count of stage commits in the
   task that had no ticket update before the next stage started.

## Run alone

`/binc:pm <plan file> <milestone>` runs one milestone. Its first output is
the vetted batch of ticket changes.

With `--instance <name>`, do "Your instance" of `/binc:chief-engineer`
before any `binc` command.
