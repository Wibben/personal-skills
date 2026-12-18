# binc org chart

binc (Bing Inc.) is an engineering subcontractor, built as one Claude Code
plugin. The user is the **Client**. The main session is the **Chief
Engineer**. Every other role is a subagent with its own role card, the
skills that its card preloads, and a personnel file. binc requires seven
personal skills: `asd-ste100`, `i-have-adhd`, `coding-standards`,
`staged-plan`, `debugging`, `delegation`, and `config-cleanup`.

The company has three places:

- **The office:** the Chief Engineer, Design, Project Management, HR, and
  Finance.
- **The lab:** Debug.
- **The factory floor:** Execution and QC.
- **Outside the chain of command:** Consulting. A Consultant answers
  questions and gives no orders.

## Who reports to whom

![binc org chart: the Client, the Chief Engineer, the support departments, and the five delivery departments with their workers](org-chart.svg)

| Role | Department | Job |
|---|---|---|
| Client | — | Gives the brief, answers the plan's Questions, and approves commits, pushes, and new or closed tickets |
| Chief Engineer | — | Routes each brief, starts every workflow, commits with the Client's permission, runs HR and Finance, and reports |
| Architect | Design | Writes the plan from the template, and folds in answers and findings |
| Researcher | Design and Debug | Answers one topic, with a file and line for every fact |
| Tech Lead | Design | Reviews the plan through one lens: the Scheduler, the Auditor, the Pruner, or the New Hire |
| Principal | Design | Checks every Tech Lead finding against the plan and the code, merges duplicates, and drops the rest |
| Foreman | Execution | Leads the Machinists when a stage splits into parts, merges their work, and runs Green |
| Toolmaker | Execution | Writes the failing tests and the fixtures of a stage before the build. So the worker who writes the code never writes the test that grades it |
| Machinist | Execution | Builds one stage or part to its **Green:** check, inside its scope |
| Chief Inspector | QC | Judges each crew's edits, applies what passes, and measures the code again |
| Inspector | QC | Proposes edits as data, from the whole change or through one specialty |
| Technician | Debug | Reproduces a bug, tests one hypothesis at a time, and proves the root cause |
| Project Manager | Project Management | Keeps the plan's Jira and GitHub tickets current, in 5 lines or fewer |
| Consultant | Consulting | Knows one subject, and answers from its dated, sourced knowledge store. It stands outside the chain of command |
| Process Engineer | HR | After each plan, reads HR's records and proposes role-card changes, each with its evidence. The Client approves each one |

Read-only roles: Researcher, Tech Lead, Principal, Inspector, Process Engineer, Project
Manager, and Consultant. Their tools are Read, Grep, and Glob, and the
Skill tool, which loads text only. The Consultant also reads web pages and
wiki pages.

## How a brief moves

```mermaid
flowchart LR
    brief([Client: brief]) --> route{Chief Engineer:<br/>kind of brief}
    route -- feature --> design[Design:<br/>research, plan]
    route -- small change --> onestage[One-stage plan]
    route -- existing plan --> build
    route -- bug --> debug[Debug:<br/>debug plan]
    route -- review --> qc[QC shift]
    route -- question --> consult[Consultant]
    design --> answer([Client: answers<br/>the Questions])
    answer --> review[Design review]
    review --> build[Execution + QC,<br/>stage by stage,<br/>then an integration shift]
    onestage --> build
    debug --> build
    build --> report([Report to the Client])
    qc --> report
    consult --> report
```

Before each department starts, Finance sets the models, and HR staffs the
roles. The Chief Engineer decides when a change is small enough for a
one-stage plan with no design crew.

The Project Manager updates the tickets at each milestone, when the plan's
Work items list tickets.

## Every stage loops through QC

```mermaid
flowchart LR
    hire[Hire or keep<br/>a Machinist] --> tools[Toolmaker:<br/>failing tests]
    tools --> build[Build + Green<br/>HR watches]
    build --> commit([Cold read, then<br/>commit by mode])
    commit --> shift[QC shift]
    shift --> green[Green again]
    green --> amend([Commit QC edits:<br/>by mode])
    amend --> ticket[Ticket update]
    ticket --> record[HR records each task:<br/>review at period end]
    record --> hire
```

The Client picks the mode when execution starts:

- **`staged`** (the default): each commit waits for the Client's approval.
- **`independent`**: the Chief Engineer commits each stage after its QC
  shift and second Green run, and starts the next stage. It never pushes.
  It pauses for the Client in four cases:
  - Green fails after QC, and reverting the QC edits does not fix it
  - a stage reaches a "stop and ask" assumption
  - HR reaches the firing limit
  - a ticket must be created or closed

## Consultants: one per subject

A Consultant knows one subject, such as a payments API, accessibility, or
the project's release process. Only the Chief Engineer starts one. A
worker reaches a Consultant in three ways:

- **A digest in the brief:** the Machinist, the Foreman, and QC read the
  subject's facts.
- **A research topic:** the Architect's research topic names the subject.
- **A consult request:** the worker ends its turn with a request, and the
  Chief Engineer sends it the answer.

Each fact has a source and the date that someone last checked it. A fact
goes under "Check before use" when it is old or its source changed. A
Debug root cause or a failed Green run retracts a fact that it disproves.
A Client fact outranks a Consultant's, and a Consultant's fact about the
Client waits for the Client's approval.

## HR: the personnel files

```mermaid
stateDiagram-v2
    [*] --> Hired: hire, random name,<br/>lessons as standing notes
    Hired --> Working: reads its file first
    Working --> Reported: did, learned, blockers,<br/>facts, metrics, tokens
    Reported --> Reviewed: KPIs at period end
    Reviewed --> Working: pass, keeps the role
    Reviewed --> Fired: fail
    Working --> Fired: BREACH
    Fired --> [*]: file to alumni/,<br/>lessons from passed periods kept
```

- A worker never writes its own file. The caller passes its performance
  report to `binc hr report`, with the metrics and the tokens it spent.
- KPIs count only at the end of a performance period: one plan, or every
  3 stages on a longer plan.
- The scope guard denies an edit outside a bound worker's scope. It also
  denies an edit that leaves a test file with fewer tests or assertions,
  unless the Client approved it. It blocks a bound worker's push,
  `git reset --hard`, `git clean`, and recursive `rm` before they run.
- HR watches the live roles (Machinist, Toolmaker, and Technician) for
  five events:
  - an edit outside the worker's scope is a `BREACH` at once
  - a weakened test, or a test file that a Bash command deletes, is a
    `BREACH` at once
  - the same command failing 3 times in a row is a `STRIKE`
  - 40 tool calls with no file change is a `STRIKE`
  - a command that the guard blocked is a `STRIKE`

  A second `STRIKE` in a period is a `BREACH`.
- After 3 firings for one role in one task, the Chief Engineer stops and
  asks the Client.
- A role's lessons file keeps at most 40 lessons, the most recently
  supported first. A lesson leaves after 3 ended periods with no report
  that repeats it, and a failed period supports none.
- A Debug root cause can trace a defect to a commit that binc made. Then
  HR charges it to the workers of that stage, with `binc hr escaped`.
- Workers report facts about the project. HR keeps each one in the
  `project-facts` subject until someone retracts it, and each brief gets
  its digest.

The company keeps its state outside every repository:

```text
~/.claude/binc/
├── finance.json              defaults for every project
├── themes/<key>.json         user themes
├── consultants/<subject>/    shared subjects, for every project
└── <repo>-<hash>/
    ├── finance.json
    ├── bindings.json
    ├── consultants.json          subject -> its Consultant
    ├── consultants/<subject>/    project subjects, and overlays
    ├── period.json
    ├── handoffs/                 fired/, consult/, and <stage>/
    ├── ledger/<session>.jsonl
    ├── ledger/current
    ├── personnel/
    │   ├── office/CHIEF-ENGINEER-Ada.md
    │   ├── design/ARCHITECT-Juniper.md
    │   ├── execution/MACHINIST-Oswin.md
    │   ├── execution/_lessons-MACHINIST.md
    │   └── qc/INSPECTOR-Wren.md
    └── alumni/
```

## Finance: models for each role

```mermaid
flowchart LR
    roles[roles.json:<br/>each role's tier and effort] --> rank
    models[Available models:<br/>the Client's, the session's,<br/>aliases] --> rank[Rank into tiers:<br/>deep, strong,<br/>standard, light]
    rank --> assign[Apply the profile:<br/>lean, standard, max]
    assign --> fj[finance.json:<br/>role, model, effort, reason]
```

No model is fixed in the plugin. Finance builds `finance.json` again when
the available models, the budget profile, or the roles change. A judge's
model ranks above its crew's model: the Chief Inspector above the
Inspectors, and the Principal above the Tech Leads. With one model, every
role uses it.

## QC: one Chief Inspector, called per crew

```mermaid
flowchart LR
    line[Line Inspectors x3] --> judge
    wiring[Wiring Inspectors x2] --> judge
    label[Labellers x2] --> judge
    pairs[Other specialist pairs] --> judge
    subgraph chief [Chief Inspector: one worker]
        judge[1. Judge each crew<br/>as soon as it reports] --> merge[2. Merge what passes,<br/>measure again]
    end
    merge --> green[Green check:<br/>Chief Engineer] --> report([Report to the Client])
```

There is one Chief Inspector, with one personnel file. The QC workflow
calls it once for each crew as soon as that crew reports, so it judges one
crew while the others still work. Then it merges what passes.

## QC: the verdict grid

A scope gate runs first: an edit to code that the change did not touch
becomes a note for the Client, never an edit. Then each edit gets two
ratings.

| | CLEANER | SAME | MESSIER |
|---|---|---|---|
| **BETTER** | take | take | take |
| **SAME** | take | drop | drop |
| **WORSE** | drop | drop | drop |

A deletion that keeps the behaviour is SAME and CLEANER. The Chief
Inspector takes it only with a command that passes before and after the
edit. A QC shift with N specialties uses 5 + 3N agents. The default
specialties are readability and docs.

- **Proof.** A BETTER edit needs a test that fails before it, with the
  failure that its reason predicts, or an active fact. A SAME and CLEANER
  edit needs a command that passes before and after it. The Chief
  Inspector runs each proof at the merge, and undoes an edit whose proof
  fails.
- **Extension points.** A structure that the scope names as an extension
  point stays.
- **The integration shift.** After the last stage, one shift reviews the
  whole plan's diff with the 3 Line Inspectors and no specialty crews.

## The QC crews

| Crew | Specialty | Looks at |
|---|---|---|
| Line Inspectors | the whole change (3, always) | the scope, the diff, and the callers |
| Wiring Inspectors | `readability` (default) | names, length, nesting, tangled control flow |
| Labellers | `docs` (default) | comments and docs that the change made wrong |
| Calibrators | `logic` | branches, boundaries, off-by-one errors, units |
| Pipefitters | `errors` | swallowed errors, cleanup on failure, leaks |
| Timekeepers | `concurrency` | races, shared state, re-entrancy, interrupts |
| Millwrights | `firmware` | `volatile`, registers, endianness, alignment, stack |
| Gate Guards | `security` | injection, secrets, untrusted input |
| Parts Clerks | `reuse` | helpers not used, copied blocks |
| Fitters | `api` | signatures, caller compatibility, unread fields |
| Efficiency Engineers | `performance` | hot-path allocations, quadratic loops, memory |
| Gauge Readers | `observability` | log and error messages, strings that scripts search for |
| Shipping and Receiving | `data` | migrations, serialized formats, config keys |

## The logo

| File | Use |
|---|---|
| [`binc-logo.svg`](../assets/binc-logo.svg) | The wordmark with the slogan, blue on light backgrounds |
| [`binc-logo-reversed.svg`](../assets/binc-logo-reversed.svg) | The same, white on dark backgrounds |
| [`binc-mark.svg`](../assets/binc-mark.svg) | The c and the fish hook alone, for icons |

The letters are monoline strokes with round ends, on a 60-unit x-height.
The hook is the only orange part. The slogan uses Barlow, so a machine
without that font shows a fallback sans-serif.
