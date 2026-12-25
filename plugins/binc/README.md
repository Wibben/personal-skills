<p align="center"><img src="assets/binc-logo.svg" alt="binc logo: One project. Forever hooked." width="360"></p>

# binc

binc (Bing Inc.) is an engineering subcontractor in one Claude Code
plugin. You are the **Client**. The main session is the **Chief
Engineer**. It routes each brief to the departments: Design, Execution,
QC, Debug, and Project Management. HR and Finance support them.
Consulting answers questions about a subject, outside the chain of
command. Each role starts from its own role card, the skills that the
card preloads, and the personnel file of the named worker that fills it.

Type `/binc:chief-engineer <brief>` to give binc a brief. The main session
loads the skill and becomes the Chief Engineer.

All departments follow the [company policy](policy.md). The
[org chart](docs/org-chart.md) shows who reports to whom, and how a brief
moves through the company.

## Status

Version 0.4.0.

## Install

Upload the `plugins/binc` folder to claude.ai, and it syncs to each
machine. Or install it from this repository:

```bash
ln -s <this repository>/plugins/binc ~/.claude/skills/binc   # loads as binc@skills-dir
claude --plugin-dir <this repository>/plugins/binc           # or for one session
```

`setup-session` makes the link for you when you answer yes to its binc
question, and it removes the link when binc arrives from claude.ai.

## Requires

binc requires these skills from the same repository. Its skills and role
cards name them, and `binc roles check` fails when one is missing:

| Skill | What binc takes from it |
|---|---|
| `asd-ste100` and `i-have-adhd` | The wording and the shape of every text that a person reads |
| `coding-standards` | How Machinists write code, and the evidence rules of each QC verdict |
| `staged-plan` | The plan template and its conventions |
| `debugging` | The debug plan and the rules of the lab |
| `delegation` | How the Chief Engineer briefs, runs, and judges workers |

Each skill works without binc, and none of them names binc. `setup-session`
installs them on each machine. binc looks for each skill in this
repository, in `~/.claude/skills/`, and in the plugins that claude.ai
syncs or that you installed.

binc also needs `git`, and Python 3.9 or newer for its hooks.
`hooks/run_python.sh` finds it, also when an active virtual environment
puts an older `python3` first on the `PATH`. `RUN_PYTHON_DIRS` overrides
the list of folders that it checks after the `PATH`. `binc qc metrics`
needs `uv`, or `lizard` on the path. GitHub tickets need the `gh` CLI.

## Options

Set them with `claude plugin configure binc`. A value that you give for
one task overrides the option for that task.

| Option | Values | Default |
|---|---|---|
| `execution_mode` | `staged`: binc stops after each stage, and waits for you. `independent`: the Chief Engineer builds each stage with its QC shift, and starts the next one | `staged` |
| `budget_profile` | `lean`, `standard`, or `max`: how Finance assigns models | `standard` |
| `trackers` | the trackers that the Project Manager may update | `jira,github` |
| `theme` | the titles that you read: `binc`, `kingdom`, `mafia`, or a theme of your own. See [themes](themes/README.md) | `binc` |

## The `binc` command

A SessionStart hook puts the `binc` command on the Bash `PATH`, in the
main session and in subagents. claude.ai refuses a plugin with a `bin/`
folder, so binc keeps the command in `tools/`. A plugin that claude.ai
syncs loses the executable bit, so the hook does not put `tools/` itself
on the `PATH`. It writes a launcher that runs `tools/binc` through
`hooks/run_python.sh`.
Skills and workers run every script through `binc`, never by path.

| Command | Does |
|---|---|
| `binc ahead start`, `binc ahead land` | `start` makes the ahead worktree of one stage at HEAD, and prints its path. There, the Toolmaker of that stage writes its tests while the QC shift of the stage before it runs. `start` refuses a main tree with an uncommitted change. `land` puts each file that changed in the ahead worktree into the main tree, and merges a file that the main tree also changed. Then it removes the ahead worktree. For a conflict, it leaves that file of the main tree as it was, copies the Toolmaker's file to the `--out` folder, and exits 1. It still lands the other files. `--selftest` runs its self-test. `--help` lists the options |
| `binc cleanup` | Reports each item that binc left behind and that is old. An item is a worktree, a branch, a scratch folder, a shift folder, a handoff, a binding, and a file of `binc-out`. It writes the list to the state folder, and removes nothing. `--days N` sets the age of an old item, and the default is 7. `--ledgers` also reports the old ledger files. `--apply` removes each item of the last report that a new report still holds. `--selftest` runs its self-test. `--help` lists the options |
| `binc commit amend` | Amends HEAD, and links each HR task record of the old commit to the new commit. `--all` stages each change of the worktree first, and `--message FILE` gives the new message. `--selftest` runs its self-test. `--help` lists the options |
| `binc consult <command>` | Keeps each subject's knowledge store: subjects, sources, facts, and the digest that workers read. `binc consult --help` lists the commands |
| `binc finance <command>` | Prints each role's tier and effort under a profile, checks a model assignment, and reports the tokens and the cost of each role for a period. `binc finance payroll` prints the tokens and the cost of each department, role, and model. `binc finance probe` proves the planted faults of the role probes, prepares and scores the probe runs, and picks the cheapest capable model of each role. `binc finance probe teams` prepares and compares the teams of the team check. `binc finance --help` and `binc finance probe --help` list the commands |
| `binc hr <command>` | Hires, binds, watches, reviews, and fires the named workers. Prints the roster, restaffs a team, and counts the restarts of a stage. Adds a project directive for a role, prints the correction for a strike, forgives a strike, resets a worker, and writes and sends the messages for a worker. Links the task records to the new commits after a cleanup. Moves the performance log of each old personnel file to its log file. `binc hr --help` lists the commands |
| `binc message check <file>` | Checks four length limits of a commit message: the summary, each other line, the number of bullets, and the lines of each bullet. It prints one `long:` line for each limit that the message breaks, and exits 1. `-` as the file reads the message from stdin. `--selftest` runs its self-test |
| `binc pm vet <file>` | Checks a draft ticket comment: at most 5 lines outside the stage list, and the prose checks of the `asd-ste100` skill |
| `binc pm comment get`, `binc pm comment set` | Keeps the comment ID and the last sent body of each ticket's progress comment, in one record folder for each plan. `get` prints both as JSON, and `set` stores them |
| `binc qc cleanup` | Folds each group of commits that are not pushed into one commit, and can put the groups in a new order. It keeps the final tree, refuses a range that it must not change, and writes the map of the hashes. `--check` runs a command on each new commit before the branch moves. It also removes the worktrees, the branches, and the scratch folders that binc made. `--sweep` only removes, `--made` records a worktree, and `--dry-run` changes nothing. `--selftest` runs its self-test. `--help` lists the options |
| `binc qc findings` | Keeps the findings file of a review shift. `new` writes it from the run folder of the shift, with an ID and the status `open` for each finding. `report` prints the report with each count. `set` changes the status of one finding. `--selftest` runs its self-test |
| `binc qc metrics` | Measures the complexity of each function that a change touches, before and after. Also counts the lines and the prose of each changed file, the comment blocks over a limit, and the lines of the diff. The prose counts come from `comment-check.py` of the `coding-standards` skill. `--selftest` runs its self-test. `--help` lists the options |
| `binc qc parts` | Splits the diff of a QC shift into parts of at most the size that the QC workflow takes. It writes the diff and the scope of each part, and prints the parts list of the workflow. `--selftest` runs its self-test. `--help` lists the options |
| `binc qc record` | Records with HR the report of each worker of a QC workflow run, with its metrics, its tokens, and its commit. `--selftest` runs its self-test. `--help` lists the options |
| `binc qc survey` | Prints a structure report of a change. It lists each changed file with its lines at the base and at HEAD, and the new files. For each new function, it names the existing functions that have its name, or its first and last word. It also lists each import or include line that the change adds. `--selftest` runs its self-test. `--help` lists the options |
| `binc roles check` | Checks `roles.json`, each role card against it, and the skills that each card preloads. It also checks the QC specialty table against `workflow.js`, each relative link in the plugin's Markdown, and the required skills. `--selftest` tests the check |
| `binc state [PATH]` | Prints the state folder of the session's instance. `--primary` prints the folder of the primary instance, and `--use NAME` gives the session a secondary instance |
| `binc teams start`, `binc teams sync` | `start` makes the branch and the worktree of one tiger team at HEAD, and prints the path of the worktree. `sync` puts the commits of each tiger team branch on the main branch, in the given order, with no merge commit. It rebases each branch in its worktree on the branches before it, and writes the map of the hashes. It refuses an uncommitted change and a branch with no worktree. A failure changes no branch. `--selftest` runs its self-test. `--help` lists the options |
| `binc tests freeze`, `binc tests check` | Freezes the test definitions of a Python file in a snapshot, and names each one that changed or went away since. Execution uses it when a stage's tests are in the file that the Machinist changes. `--selftest` runs its self-test. `--help` lists the options |
| `binc themes <command>` | Checks, lists, and creates themes. See [themes](themes/README.md) |

## Run a department alone

Each department skill also runs alone. Then the main session does the
Chief Engineer's part.

| Skill | First output |
|---|---|
| `/binc:cleanup [days]` | A table with the count of the old items of each kind, and one question: remove each listed item, or remove nothing |
| `/binc:execute <plan> [stage N]` | The stage's **Result:** line and the Machinist that builds it |
| `/binc:finance` | A table of each role with its model, effort, and reason |
| `/binc:consult <subject> <question>` | The Consultant's answer, with the fact or source of each claim |
| `/binc:debug <symptom> [ticket] [files]` | The debug plan's Symptom and Reproduction sections |
| `/binc:design <goal> [tickets] [files]` | The stage outline and the research topics |
| `/binc:pm <plan> <milestone>` | The vetted batch of ticket changes |
| `/binc:qc [branch] [scope] [specialties]` | The QC shift report: the edits applied and dropped, per crew, and the metrics before and after |
| `/binc:qc --review [branch] [sources]` | The intake question, and then the table of counts and the path of the review report |
| `/binc:hr review <role>` | A `PASS`, `FAIL`, or `NOT JUDGED` line for each worker of the role and each KPI |

Give `--instance <name>` to a skill to run it in a secondary instance,
which has its own staff. "Instances" in `policy.md` has the rules.

## Roles

`roles.json` lists the 13 roles. For each one it gives:

- the department
- the model tier and effort that Finance starts from
- the KPIs that HR measures
- whether HR watches the role while it runs

binc keeps its state outside every repository, in
`~/.claude/binc/<project>/`. `<project>` is the repository's folder name
and a short hash of its path. Set `BINC_HOME` to move it. A secondary
instance uses `~/.claude/binc/<project>-<name>/`.

## Platform facts

binc relies on these Claude Code behaviours. Each one was checked in the
docs and in a live session on Claude Code 2.1.352.

| Fact | Source |
|---|---|
| A SessionStart hook sets the Bash `PATH` through `$CLAUDE_ENV_FILE`, in subagents too | [Hooks](https://code.claude.com/docs/en/hooks.md), and a live test |
| Skills and agents read options as `${user_config.KEY}` | [Plugin manifest reference](https://code.claude.com/docs/en/plugins/manifest-reference.md), and a live test |
| The Agent tool takes a per-call `model` and `effort` (v2.1.292 and later) | [Subagents](https://code.claude.com/docs/en/sub-agents.md) |
| A subagent can start subagents, each in a worktree, up to three levels deep. It does not wait for them by default | [Subagents](https://code.claude.com/docs/en/sub-agents.md), and a live test |
| A plugin linked into `~/.claude/skills/` loads as `<name>@skills-dir` | [Skills](https://code.claude.com/docs/en/skills.md), and a live test |
| A `PostToolUse` hook returns `additionalContext`, and the subagent that made the tool call reads it | [Hooks](https://code.claude.com/docs/en/hooks.md), and a live test |
| A SessionStart hook gets the session ID, and gives it to each Bash command of the session and of its subagents through `$CLAUDE_ENV_FILE` | [Hooks](https://code.claude.com/docs/en/hooks.md), and a live test |
