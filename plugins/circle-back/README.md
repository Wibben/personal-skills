# circle-back

A Claude Code mod that keeps each decision that waits for you. One row above
the prompt shows the count. On the terminal, that band expands to one tab for
each decision. On the other surfaces, one pane lists the decisions when you
open it.

A hook sees a tool call, but not the text of a reply. So the model records
each decision with a tool, and two rule lines tell it to. The mod records
each `AskUserQuestion` dialog itself.

## What it does

- **The model records a decision** with `decision_open`, and closes it with
  `decision_close`. The mod keeps each such decision in its store, with the
  root folder of the project, unless it is blocking. A later session in the
  same project shows it again.
- **A blocking decision** stops the work until you answer it. The model
  records it with `blocking: true`. When the model's turn ends, the mod
  sends the model one request to ask it in the question dialog, with no key
  press. The mod keeps it for its session only, and never stores it. When
  the session ends, also with `/clear`, the decision ends too.
- **Each question of an `AskUserQuestion` dialog counts** while the dialog
  waits. The mod removes the questions when the dialog ends, and never
  stores them.
- **The band** above the prompt shows the count. It shows nothing when no
  decision is open.
- **The model asks the open decisions** in the question dialog when you
  type `/circle-back` or press `ctrl+x c` on the terminal, the blocking
  decisions first. A decision that is not blocking waits in the band until
  you do. When the model can ask none of them, the band expands to a list
  of the decisions.
  `/circle-back list` expands the list at any time.
- **The decisions of the other projects** show on the terminal band too,
  read-only. You answer such a decision in a session of its project.
- **The pane** opens only on the other surfaces, when you ask for it: with
  `/circle-back` or the **Open** Button. It opens in the full window.

## The tools

| Tool | Input | Result |
|---|---|---|
| `decision_open` | `title` and `question`. Optional: `context`, `recommendation`, `options`, and `blocking`. Each option has a `label` and an optional `description`. Only `blocking: true` makes a blocking decision | `Opened decision <id>. <n> pending.`, where `<id>` is the id of the new decision and `<n>` is the count of open decisions. The id of a blocking decision starts with `b` |
| `decision_close` | `id`, from `decision_open`, and `answer`, the answer of the user | `Closed decision <id>. <n> pending.` |

The pane shows the first 40 characters of a title. `decision_close` refuses
an id that is not open, and lists the open decisions.

The mod answers both tools before the permission check. So no permission
prompt stops the model while you are away. Each tool writes only the store
of the mod.

The transcript shows one short row for each call:

- `⟲ Circle back · opened: <title>` for `decision_open`.
- `⟲ Circle back · closed: <answer>` for `decision_close`.

The full view of the transcript (`ctrl+o`), a failed call, and an
interrupted call show the usual row.

## The band

The band is one row above the prompt, in a round border. On the terminal, it
shows `⟲ N to circle back on · ctrl+x c`, with no Button. On the other
surfaces, it shows `⟲ N to circle back on` and an **Open** Button.

When B of the open decisions are blocking, the count reads
`⟲ N to circle back on (B blocking)`. The answer of `/circle-back` shows the
same count.

On the terminal, the band also counts the open decisions of the other
projects, as in `⟲ 4 to circle back on · 2 in other projects · ctrl+x c`.
When only the other projects have open decisions, it shows
`⟲ 2 in other projects · ctrl+x c`. The mod reads the store again at each
`ctrl+x c` and each `/circle-back`. Between two reads, this count can be
old.

On the terminal, the band expands above the prompt, and the prompt box stays
in view. The expanded band shows these rows:

1. One tab for each open decision. The selected tab is inverse.
2. The title, the age, and the source of the selected decision. For a
   blocking decision, the source reads `by the model, blocking`.
3. Its question, its recommendation, and its context.
4. Its options, numbered from 1. The band shows the first nine.
5. **Done**, with the number 0, and a hint of the keys.

The band cuts each text to fit in 20 rows, or fewer on a short terminal.
A question of an `AskUserQuestion` dialog shows its options with no number
and no **Done**, because the dialog takes the answer.

The tabs of the other projects come after the tabs of this project. Each
one is dim, and reads `<folder>: <title>`. Such a tab is read-only. It shows
the full path of its project, its options with no number, and no **Done**.
This session cannot answer it, because the model of this session cannot
close that decision.

While the model asks an open decision in the question dialog, rows above
the dialog show what the dialog does not. For each asked decision, one row
shows `<title>: Recommendation: <recommendation>`, and one dim row shows
`<title>: <context>`. A decision with no recommendation or no context has
no row for it.

| Key | What it does |
|---|---|
| `ctrl+x c` at the prompt, on the terminal | Collapses the expanded band. Else, does what `/circle-back` does on the terminal. With no open decision in any project, shows `Nothing to circle back on.` |
| `ctrl+x n` and `ctrl+x p` at the prompt | Select the next and the previous tab of the expanded band. They go around at each end |
| A digit from 1 to 9, in an empty prompt box | Puts `Decision <id> (<title>): <label>` of that option in the prompt box, and collapses the band. When you send the prompt, the model closes the decision |
| 0, in an empty prompt box | **Done**: closes the selected decision with no answer |
| Click a tab | Selects that decision |
| Click **Open**, on the other surfaces | Opens the pane |
| `ctrl+x ctrl+a` | Collapses the band. This key is Claude Code's own key for the band, not a key of the mod |

With text in the prompt box, a digit is text. When the prompt box does not
take an answer, a toast shows, and the band stays expanded.

## The pane

The pane opens on the surfaces other than the terminal. It asks for the full
window and the keyboard when it opens. The engine refuses that while the
prompt box has text or the band holds the focus. Then click the pane. Esc,
`ctrl+c`, or a chord that you bound returns the pane to its dock or inline
seat. For each decision, it shows the title, the age, the source, the
question, the context, the recommendation, and the options. For a blocking
decision, the source reads `by the model, blocking`.

- **An answer Button** for each option of a tool decision puts
  `Decision <id> (<title>): <label>` in the prompt box. When you send the
  prompt, the model closes the decision.
- **Done** closes a tool decision with no answer.
- **A question of an `AskUserQuestion` dialog** shows its options with no
  Button, because the dialog takes the answer.
- **Tab and the arrow keys** move between the Buttons. Esc closes the pane.

The pane closes itself when no decision stays open.

## The `/circle-back` command

`/circle-back` loads the decisions again, and answers with the count. On the
other surfaces, it opens the pane in the full window, and counts this
project only. When no decision is open, it opens no pane, and answers
`Nothing to circle back on.`

On the terminal, its answer also counts the decisions of the other
projects. It does the first of these that applies:

1. With no open decision in any project, it answers
   `Nothing to circle back on.`
2. When this project has no open tool decision, it expands the band.
3. Else, it collapses the band, and sends the model one request. The model
   asks each open tool decision of this project in the question dialog,
   the blocking decisions first, with the description of each option. For a decision with fewer than two
   options, the model writes options to 2 to 4 in total, and marks each
   option that it wrote with `(suggested)`. The dialog adds an Other field
   for a free answer. Then the model closes each decision that you answer.

`/circle-back list` expands the band in place of the request. With each
other word after it, the command runs as with no word.

The request names no question of a dialog that is open, because that
dialog takes its answer. A decision stays open until the model closes it
with `decision_close`. So after an Esc in the dialog, the next
`/circle-back` asks the same decisions again. To close a decision with no
answer, type `/circle-back list`, and press **Done**. When Claude Code does
not take the request, a toast shows the reason.

## Blocking decisions

When a turn of the model ends with an answer, the mod sends the model one
request. The model then asks each new blocking decision in the question
dialog. A turn of
a subagent, and a turn that ends with an interrupt, a refusal, or an error,
starts no request. The request works on each surface, opens no pane, and
collapses the band. It names no decision that is not blocking.

- **One request for each decision.** The mod asks a blocking decision at
  most one time by itself. When you press Esc in the dialog, the decision
  stays in the band, and `/circle-back` asks it again.
- **No second ask.** When the model already asked the decision with
  `AskUserQuestion`, or `/circle-back` or `ctrl+x c` asked it, the turn end
  sends no request for it.
- **The prompt box.** While the prompt box holds text, the mod sends no
  request, so no turn starts while you type. The next turn end with an
  empty prompt box sends the request.
- **The session.** A blocking decision ends with its session, also at
  `/clear`. A closed or ended decision gets no request.

When Claude Code does not take the request, a toast shows the reason, and
the decision stays in the band. A prompt that waits in the queue can enter
before the request. So the request tells the model to skip each decision
that is already closed.

## The rules

A hook does not see a question that the model asks in plain text. Two rule
lines tell the model to record such a question with `decision_open`:

- Step 8 of "The operating loop" in
  [`chief-engineer/SKILL.md`](../binc/skills/chief-engineer/SKILL.md), for
  the binc Chief Engineer.
- [`rules/decisions.md`](../setup-session/rules/decisions.md) of
  `setup-session`, for each session. `setup-session` installs it as
  `~/.claude/rules/setup-session-decisions.md`.

Each rule applies only when the tool is available, and names two kinds of
decision:

- **A blocking decision:** the work cannot continue before the user
  answers, such as the approval of a plan. The model sets `blocking: true`,
  and does not ask the decision itself, because the mod sends the request.
- **Each other decision:** the answer can wait, such as a list of proposals
  to review later. The model leaves `blocking` out, and does not ask the
  decision by itself. It asks the decision when a request of the mod lists
  it.

A question that the model asks with `AskUserQuestion` and does not record
needs no record.

## Install

Use one of these, in this order:

1. **Upload** the `plugins/circle-back` folder to claude.ai, and it syncs to
   each machine.
2. **Let `setup-session` make the link.** When you answer yes to its binc
   question, it links `~/.claude/skills/circle-back` to the clone's
   `plugins/circle-back`. It removes the link when Claude Code lists
   `circle-back@synced`, the copy from claude.ai.
3. **Make the link yourself:**

   ```bash
   ln -s <this repository>/plugins/circle-back ~/.claude/skills/circle-back
   ```

Do not keep a link beside an uploaded copy. Two copies load the hooks two
times, and register each tool name two times. Remove your own link before
you upload the folder.

## Commands

Run these from the repository root:

```bash
claude plugin validate plugins/circle-back   # check the manifest and the hooks, and list the tool names
claude plugin test plugins/circle-back       # run the tests in tests/
claude --plugin-dir plugins/circle-back      # try the mod in one session
```
