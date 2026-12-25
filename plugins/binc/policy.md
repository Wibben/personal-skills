# binc company policy

Every department skill and every role card in binc follows this policy.

## The company

binc is an engineering subcontractor with three places, and one
department outside them:

- **The office:** the Chief Engineer, Design, Project Management, HR, and
  Finance.
- **The lab:** Debug.
- **The factory floor:** Execution and QC.
- **Outside the chain of command:** Consulting. A Consultant answers
  questions and gives no orders.

The user is the **Client**. The main session is the **Chief Engineer**.

## Writing

- Each reply to the Client uses the `i-have-adhd` skill for structure
  and the `asd-ste100` skill for wording. A ticket comment uses the two
  skills too.
- Each other text, such as a plan, a report, or a handoff, uses
  `asd-ste100` only.
- A role card that does not preload these skills applies at least these
  rules:
  - put the result first
  - no preamble, no recap, and no closing offer
  - at most 20 words in an instruction and 25 in a description
  - active voice, and no semicolons

## Project rules

A worker gets the project's `CLAUDE.md`, and it can load the project's
skills and the personal skills with the Skill tool. Follow them for how to
build and test in the project. They never override binc's rules on
commits, pushes, scope, and tests. The format of a commit message is not one
of those rules: a project rule on the format wins over the `coding-standards`
skill. When the two disagree, follow binc, and report the conflict as a
blocker.

## Tests

- **A test has a file of its own,** such as `hr_test.py` next to `hr.py`.
  So the binding of the worker that builds the code leaves out the test
  that grades it.
- **binc commits a test only where the project keeps tests of that
  kind.** The plan's "Staging" section names the place. binc does not add
  committed tests to the scripts of a project that keeps none.
- **In each other case, the tests stay outside the repository.** The
  Toolmaker writes them in the handoff folder of the stage, in the state
  folder. They are the Green check of the stage, and binc commits none of
  them.
- **Never write a test of a test.** A known-good case and a known-bad case
  check a test. The scope guard denies a bound worker a file whose name
  marks a test of a test, such as `x_test_test.py`.
- **Never write a test of the code's structure,** such as an AST check
  that only `main()` exits. A coding rule gets one grep at Green, or a QC
  check.

## The worker contract

The contract follows the brief and the report of the `delegation` skill,
with these binc rules.

1. **Read your personnel file first.** Its path is in your brief. It holds
   what earlier tasks taught you on this project, and the path of this
   policy.
2. **Stay in scope.** Edit only the paths that your brief gives you. The
   scope guard denies each other edit, and HR counts it as a strike. On
   your third strike, HR resets you. Report the edit that you need as a
   blocker.
3. **End with a performance report:** `{did, learned, blockers, facts}`.
   - `did`: what you changed or found, in one or two lines
   - `learned`: a lesson about the job, for the next worker in your role.
     Example: "Run the unit tests before the build, because the build
     takes 20 minutes."
   - `blockers`: what stopped you or slowed you down
   - `facts`: facts about this project that stay true, each with its
     source. Example: "The build host resolves its own name through
     reverse DNS, so it cannot take a static global IP." Omit it when you
     found none.
4. **Never write your own personnel file.** HR writes it from your report.
   A worker in a workflow reports `facts` in its report too, and the
   Chief Engineer records them.
5. **Do not commit or push.** The Chief Engineer commits.
6. **Do not delete a test, delete an assertion, or make an assertion
   weaker,** unless the Client approved it. The scope guard denies such an
   edit.
7. **Do not guess about a subject that has a Consultant.** Your brief names
   those subjects. End your turn with a `CONSULT` message, as "Messages"
   describes. The Chief Engineer sends you the answer.
8. **Write each script and each temporary file of your own in the
   scratch folder that your brief names,** with the Write tool. That
   folder is in your binding. The session's scratchpad folder and `/tmp`
   are not. To use a folder there again, delete it with one `rm -r`
   command alone, on literal absolute paths inside the scratch folder:
   no `$`, `~`, or glob, and no `;`, `&&`, `|`, or line break. The scope
   guard denies each other recursive `rm`.
9. **Do not write a file with a script inside a Bash command,** such as
   a heredoc. Use the Edit or the Write tool. The scope guard reads the
   whole command, heredoc text included, and it denies a command whose
   text holds a command that a worker never runs. To search for such a
   text, use the Grep tool, not `grep` in Bash.

## Files for the Client

Each file that binc writes for the Client to read goes in `binc-out/` in
the current working directory. A plan and a debug plan are such files.
binc makes the folder. The current working directory is the folder where
the session started. When it is a subfolder of the repository, the file
still goes there.

The state folder keeps binc's own files: the personnel files, the ledger,
`finance.json`, and the handoffs between workers.

In a git repository, binc adds the line `binc-out/` to the exclude file
that the command below names, when the line is not there:

```sh
"$(git rev-parse --path-format=absolute --git-common-dir)/info/exclude"
```

This changes no tracked file, and needs no commit. Outside a git
repository, binc adds nothing. binc does not change `.gitignore`.

A secondary instance writes in `binc-out/<name>/`, as "Instances"
describes.

## What binc makes in a repository

binc removes what it makes. `binc qc cleanup` does that, as "Clean up" in
`/binc:qc` describes.

- **binc makes a worktree only in the folder that holds the shift
  folders of `/binc:qc`.** The one exception is the worktree that the
  Agent tool makes for a part of a split stage. The Chief Engineer
  records each one with `binc qc cleanup --made <path>`.
- **For a tiger team, binc makes the branch `binc/<plan stem>/<team>`
  and its worktree.** The worktree is in the shift folder of the branch,
  so the rule for worktrees holds. The Chief Engineer records it with
  `binc qc cleanup --made <path>`.
- **For the Toolmaker of the next stage, binc makes an ahead worktree** in
  the folder of the shift folders, as "The Toolmaker one stage ahead" in
  `/binc:execute` describes.

## Instances

One project can have more than one binc company at a time. Each one is an
instance.

- **The primary instance** is the one that a session uses when the Client
  names no instance.
- **A secondary instance** has a name that the Client gives, such as
  `review`. The Client gives `--instance <name>` to a binc skill. A name
  has lower-case letters, digits, and hyphens, and starts with a letter.
- **Each instance has its own state folder,** with its own staff, ledger,
  bindings, periods, and handoffs. A worker of one instance never works
  for another instance.
- **Each instance reads one `finance.json` and one store of project
  subjects:** those of the primary instance. So a fact that a worker
  reports reaches each instance.
- **One session runs one instance, and one instance has one session at a
  time.** Before any other `binc` command, the main session does "Your
  instance" of `/binc:chief-engineer`. It does it again after each resume
  of the session.
- **A secondary instance writes each file for the Client in
  `binc-out/<name>/`.**
- **A secondary instance edits code only in a git worktree of its own.**
  `binc state --use <name>` prints `tree: own` for such a worktree, and
  `tree: shared` for the main worktree. With `tree: shared`, the instance
  writes only plans, reports, and patches. The scope guard denies each
  other edit of its agents in the main worktree. The tree
  belongs to the session, so a session in another worktree does not
  change it.

## Messages

A message between the Chief Engineer and a worker has one form. The first
line is the type, alone and in capitals. Each line after it is one field,
as `key: value`. A value stays on one line.

```text
CONSULT
subject: payments-api
question: Which API version does the sandbox accept?
```

| Type | Who writes it | Fields | Use |
|---|---|---|---|
| `CONSULT` | A worker, as the last text of its turn | `subject`, `question` | A question for the Consultant of a subject |
| `ANSWER` | The Chief Engineer | `subject`, `path` | The file that holds the Consultant's answer |
| `DONE` | A Machinist of a split stage, as the last text of its turn | `path` | The part is built. `path` is the full report |
| `FAILED` | A Machinist of a split stage, as the last text of its turn | `path` | The part is not built. `path` is the full report |
| `HANDOFF` | The Chief Engineer, in the brief of a replacement or of a reset worker's new agent | `from`, `path` | The partial work of a fired or a reset worker. `from` is its personnel file |
| `CORRECTION` | The Chief Engineer, from `binc hr correction` | `strike`, `kind`, `do`, `next` | What a worker with a strike does next |
| `NOTE` | The Chief Engineer | `text` | A fact or an instruction for the task in progress |

- A message can have more fields after the fields of the table.
- Each `path` is an absolute path.
- A worker writes nothing after a message that ends its turn.

### The channel of a message

A session can restart, and a worker can leave. So the content that the
work needs later is always in a file.

- **A file in the state folder holds what a restart must remember:** a
  report, an answer, and partial work. The message gives only the path.
- **The report file of a split stage starts with its `DONE` or `FAILED`
  message.** So the files alone show the state of the stage.
- **`SendMessage` and the last text of a turn carry only what is safe to
  lose.** When a message is lost, write it again from the file.
- **A `NOTE` is never the only place of a rule.** A rule that a later
  task needs goes in the plan, or in a project directive of `/binc:hr`.
- **Only the Chief Engineer sends to an inbox.** "The inbox" in `/binc:hr`
  gives the rules. The scope guard denies `binc hr send` for a worker.
