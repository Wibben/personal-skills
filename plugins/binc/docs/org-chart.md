# binc org chart

binc (Bing Inc.) is an engineering subcontractor, built as one Claude Code
plugin. The user is the **Client**. The main session is the **Chief
Engineer**. Every other role is a subagent with its own role card, the
skills that its card preloads, and a personnel file. binc requires six
personal skills: `asd-ste100`, `i-have-adhd`, `coding-standards`,
`staged-plan`, `debugging`, and `delegation`.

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
| Foreman | Execution | Merges the parts of a split stage from the Machinists' worktrees, and runs Green |
| Toolmaker | Execution | Writes the failing tests and the fixtures of a stage before the build. So the worker who writes the code never writes the test that grades it |
| Machinist | Execution | Builds one stage or part to its **Green:** check, inside its scope |
| Chief Inspector | QC | Judges each crew's edits, applies what passes, and measures the code again. In a review shift, it checks the findings and applies nothing |
| Inspector | QC | Proposes edits as data, from the whole change or through one specialty. One Inspector, the Record Clerk, checks commit messages and proposes the groups for a cleanup. In a review shift, it is a Reviewer: it runs commands and returns findings |
| Technician | Debug | Reproduces a bug, tests one hypothesis at a time, and proves the root cause |
| Project Manager | Project Management | Keeps the plan's Jira and GitHub tickets current with one progress comment on each ticket. It posts the comment at the first milestone, and edits it at each later one |
| Consultant | Consulting | Knows one subject, and answers from its dated, sourced knowledge store. It stands outside the chain of command |
| Process Engineer | HR | After each plan, reads HR's records and proposes role-card changes, each with its evidence. The Client approves each one |

Read-only roles: Researcher, Tech Lead, Principal, Inspector, Process Engineer, Project
Manager, and Consultant. Their tools are Read, Grep, and Glob, and the
Skill tool, which loads text only. The Consultant also reads web pages and
wiki pages. In a review shift, an Inspector works from the card
`binc:reviewer`, which also has the Bash tool.

## How a brief moves

```mermaid
flowchart LR
    brief([Client: brief]) --> route{Chief Engineer:<br/>kind of brief}
    route -- feature --> design[Design:<br/>research, plan]
    route -- small change --> onestage[One-stage plan]
    route -- existing plan --> build
    route -- bug --> debug[Debug:<br/>debug plan]
    route -- review --> qc[QC shift or<br/>review shift]
    route -- fold --> history[QC history shift,<br/>then the cleanup]
    route -- question --> consult[Consultant]
    design --> answer([Client: answers<br/>the Questions])
    answer --> review[Design review]
    review --> build[Execution + QC,<br/>stage by stage or<br/>in tiger teams,<br/>then an integration shift<br/>and the cleanup]
    onestage --> build
    debug --> build
    build --> report([Report to the Client])
    qc --> report
    history --> report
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
    tools --> build[Build<br/>HR watches]
    build --> commit([Cold read, then<br/>commit by mode])
    commit --> shift[QC shift<br/>with Green]
    commit -.-> ahead[Toolmaker of the<br/>next stage: tests in<br/>its ahead worktree]
    ahead -. lands .-> tools
    shift --> green[Green again]
    green --> amend([Commit QC edits:<br/>by mode])
    amend --> ticket[Ticket update]
    ticket --> record[HR records each task:<br/>review at period end]
    record --> hire
```

The Client picks the mode when execution starts:

- **`staged`** (the default): the Chief Engineer builds one stage with
  its QC shift, and then waits for the Client before the next stage.
- **`independent`**: the Chief Engineer commits each stage when the
  Machinist reports, amends the QC edits into that commit, and starts the
  next stage. It never pushes.
  It pauses for the Client in the six cases of
  [Modes](../skills/execute/SKILL.md#modes).

In `independent` mode, the commit of a stage also starts the Toolmaker of
the next stage in its ahead worktree. Its tests land in the main tree at
the Tools step of that stage.
[The Toolmaker one stage ahead](../skills/execute/SKILL.md#the-toolmaker-one-stage-ahead)
has the conditions.

In `independent` mode, a plan can put independent stages in tiger teams.
A group has 2 or 3 tiger teams. Each tiger team builds its stages in its
own worktree, with its own Toolmaker and Machinist. It builds at the same
time as each other tiger team of its group. Each
stage of a tiger team goes through this loop, and the QC workers serve
each tiger team. At the sync stage, `binc teams sync` puts the commits
of the tiger team branches on the main branch, with no merge commit.
[Tiger teams](../skills/execute/SKILL.md#tiger-teams) has the procedure.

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
    Working --> Working: third strike, reset
    Fired --> [*]: file to alumni/,<br/>lessons from passed periods kept
```

- A worker never writes its own file. The caller passes its performance
  report to `binc hr report`, with the metrics. HR takes the tokens of a
  bound worker from the ledger.
  [Record each task](../skills/hr/SKILL.md#record-each-task) has the
  other cases.
- HR judges KPIs at the end of a performance period. Its scope guard and
  its watch keep each bound worker inside its scope.
  [Watch](../skills/hr/SKILL.md#watch) and
  [Review](../skills/hr/SKILL.md#review) hold the rules and the limits.
- HR watches the live roles (Architect, Machinist, Foreman, Toolmaker,
  and Technician). [Watch](../skills/hr/SKILL.md#watch) holds the
  events, the strikes, and the reset.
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
    ├── directives/<role>.md      project rules for one role
    ├── theme                     the theme key that names later hires
    ├── consultants.json          subject -> its Consultant
    ├── consultants/<subject>/    project subjects, and overlays
    ├── pm/<plan>/                comments.json, and the last body of each progress comment
    ├── period.json
    ├── made.json                 the worktrees that the cleanup removes
    ├── handoffs/                 fired/, reset/, consult/, and <stage>/
    ├── inbox/                    messages for bound workers
    ├── ledger/<session>.jsonl
    ├── ledger/current
    ├── personnel/
    │   ├── office/CHIEF-ENGINEER-Ada.md
    │   ├── design/ARCHITECT-Juniper.md
    │   ├── execution/MACHINIST-Oswin.md
    │   ├── execution/MACHINIST-Oswin.log.jsonl   its performance log
    │   ├── execution/_lessons-MACHINIST.md
    │   └── qc/INSPECTOR-Wren.md
    └── alumni/
```

A secondary instance with the name `<name>` has the folder
`<repo>-<hash>-<name>/` next to the folder of the primary instance. It has
the same files, and an `instance.json` with its name and the git folders
of the repository. It keeps no `finance.json` and no
`consultants/<subject>/`: it reads those of the primary instance. The
primary instance also keeps `sessions/<session>`, which names
the instance and the tree of each session that uses a secondary one.

## Finance: models for each role

```mermaid
flowchart LR
    roles[roles.json:<br/>each role's tier and effort] --> rank
    models[Available models:<br/>the Client's, the session's,<br/>aliases] --> rank[Rank into tiers:<br/>deep, strong,<br/>standard, light]
    rank --> assign[Apply the profile:<br/>lean, standard, max]
    assign --> fj[finance.json:<br/>role, model, effort, reason]
```

No model is fixed in the plugin. Finance builds `finance.json` again when
the available models, the budget profile, or the roles change. Finance
finds the prices again when `finance.json` has none, or when they are more
than 30 days old. A judge
ranks above its crew: a more capable model, or the
same model at a higher effort. The Chief Inspector ranks above the
Inspectors, and the Principal above the Tech Leads. With one model, every
role uses it.

Under `lean` and `standard`, the pick of the
[role probes](../skills/finance/SKILL.md#role-probes) replaces the model
of a role's tier, and only the Client starts the probes.

After each plan, Finance prints the payroll report: the tokens and the
cost of each department, role, and model. A `Stop` hook and
`binc hr period` write the Chief Engineer's tokens to the ledger, so the
report counts the Chief Engineer too.

## QC: one Chief Inspector, called per crew

```mermaid
flowchart LR
    line[Line Inspectors x3] --> judge
    wiring[Wiring Inspectors x2] --> judge
    label[Labellers x2] --> judge
    parts[Parts Clerks x2] --> judge
    pairs[Other specialist pairs] --> judge
    survey[Surveyor] --> judge
    subgraph chief [Chief Inspector: one worker]
        judge[1. Judge each crew<br/>as soon as it reports] --> merge[2. Merge what passes,<br/>measure again]
    end
    merge --> green[Green check:<br/>Chief Engineer] --> report([Report to the Client])
    clerk[Record Clerk] --> groups[Commit notes,<br/>cleanup groups] --> report
```

There is one Chief Inspector, with one personnel file. The QC workflow
calls it once for each crew that proposes an edit, a design finding, or a
missing-work note, as soon as that crew reports. So it judges one crew
while the others still work. Then it merges what passes.

The QC skill holds the rules of a shift:
[The crew](../skills/qc/SKILL.md#the-crew),
[Specialties](../skills/qc/SKILL.md#specialties),
[The verdict grid](../skills/qc/SKILL.md#the-verdict-grid),
[Evidence for each verdict](../skills/qc/SKILL.md#evidence-for-each-verdict),
[The integration shift](../skills/qc/SKILL.md#the-integration-shift),
[Clean up](../skills/qc/SKILL.md#clean-up),
[A review shift](../skills/qc/SKILL.md#a-review-shift).

## The logo

| File | Use |
|---|---|
| [`binc-logo.svg`](../assets/binc-logo.svg) | The wordmark with the slogan, blue on light backgrounds |
| [`binc-logo-reversed.svg`](../assets/binc-logo-reversed.svg) | The same, white on dark backgrounds |
| [`binc-mark.svg`](../assets/binc-mark.svg) | The c and the fish hook alone, for icons |

The letters are monoline strokes with round ends, on a 60-unit x-height.
The hook is the only orange part. The slogan uses Barlow, so a machine
without that font shows a fallback sans-serif.
