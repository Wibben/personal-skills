# binc themes

A theme renames binc's people, roles, crews, departments, and units. The roles
are only for fun, so a theme changes no behaviour. It changes only the
titles that the Client reads. The company name stays "binc", and the slogan
stays "One project. Forever hooked.", in every theme.

## The theme file

Each theme is one JSON file, `<key>.json`. Built-in themes and user themes
use the same format, which [`theme.schema.json`](theme.schema.json)
defines. Every theme must have every key, and no other key.

| Key | What it holds |
|---|---|
| `key` | The theme key, equal to the file name: lower-case letters, digits, and hyphens |
| `title` | The theme's name in `binc themes list` |
| `people` | `client`: a title. `chief-engineer`: a role entry |
| `roles` | A role entry for each of the 13 keys of [`roles.json`](../roles.json) |
| `lenses` | A singular title for each Tech Lead lens: `scheduler`, `auditor`, `pruner`, `new-hire` |
| `crews` | A plural title for `line` (the Line Inspectors) and for each QC specialty: `readability`, `docs`, `logic`, `errors`, `validation`, `concurrency`, `firmware`, `security`, `reuse`, `api`, `performance`, `observability`, `data`. Also one for `survey` (the Surveyor) and one for `history` (the Record Clerk) |
| `departments` | A name for `design`, `execution`, `qc`, `debug`, `pm`, `consulting`, `hr`, and `finance`, as written in a sentence |
| `units` | A singular title for each organizational unit. `tiger-team`: a small group that builds the stages of one line of a plan in its own worktree. It works at the same time as other tiger teams, and it merges back at a sync stage. It forms for one plan, and then it disbands. `shift`: one QC shift, where the inspectors review one change and the Chief Inspector judges their edits |

A role entry has two keys:

- `title`: the title, with no article. binc adds "the" where a sentence
  needs it.
- `form`: how the title combines with a personal name. It is
  `<title> <name>` or `<name>, <title>`. Pick the form that reads naturally
  in the theme's world.

| Theme | `form` | Result |
|---|---|---|
| `binc` | `<title> <name>` | Chief Engineer Ada, Machinist Oswin |
| `kingdom` | `<title> <name>` | King Ada, Viscount Oswin |
| `mafia` | `<title> <name>` | Don Ada, Soldier Oswin |
| `mafia` | `<name>, <title>` | Oswin, Street Crew Capo |

A department name has no article, like every other title: "Treasury",
not "the Treasury". binc adds "the" where a sentence needs it.

Rules for the titles:

- **Short titles.** One word is best, two words are common, and three words
  are the limit. A hyphen breaks words, so "Man-at-Arms" has three words. A
  leading "the" does not count. `binc themes check` fails on a title of
  more than three words, and lists each title of two or three words.
- **Rank decides the title.** Map the org chart onto the real hierarchy of
  the theme's world. A title shows the role's rank and its job.
- **The Chief Engineer has the highest title** in the organization.
- **The Client is outside the organization.** The Client commissions the
  work, so the Client's title ranks outside the hierarchy. Never use a
  victim word, such as "mark".
- **The Consultant is outside the hierarchy too.** binc asks it for
  knowledge, and it gives no orders.
- **Each title is different** inside `people`, `roles`, and `lenses`
  together, inside `crews`, inside `departments`, and inside `units`. A
  title can be the same in two of these groups. If two roles share a
  rank, put the job before the rank: "Street Crew Capo".
- Use no slurs, no real organizations, and no real people.

The Chief Engineer has a personal name, like the workers. binc picks it
once for each project, by the rules of a worker's name. The draw gives a
special name 25% of the time. The other 75% of the time, it gives a
generic name: a name from the theme's optional `names` list, when the
theme has one. binc keeps the name in the project's state folder. A
personal name never changes with the theme.

## The built-in themes

The built-in themes are in this folder: `binc` (the default), `kingdom`,
and `mafia`. Each hierarchy table goes from the top rank down. The Client
and the Consultant are outside the hierarchy.

### `binc`: the engineering company

| Rank | Role | Title |
|---|---|---|
| Outside | Client | Client |
| Outside | Consultant | Consultant |
| Head | Chief Engineer | Chief Engineer |
| Adviser | Architect | Architect |
| Lead | Chief Inspector, Principal, Foreman, Technician | the same as the role |
| Worker | Tech Lead, Toolmaker, Machinist, Inspector, Researcher, Project Manager, Process Engineer | the same as the role |

The Chief Engineer is the top title. "Chief Inspector" leads only QC, and
"Principal" leads only the design review. The departments are Design,
Execution, QC, Debug, Project Management, Consulting, HR, and Finance.

| Unit | Name | Why |
|---|---|---|
| `tiger-team` | Tiger Team | A small team that forms for one job and works apart from the rest, as in engineering companies |
| `shift` | Shift | One work period of the QC inspectors, as on a factory floor |

### `kingdom`: a medieval kingdom

The kingdom uses the peerage ranks in their real order: King, Duke,
Marquis, Earl, Viscount, Baron, and Knight. The common ranks come below
them. The adviser and the department leads hold the high ranks, and the
workers hold the low ranks.

| Rank | Role | Title | Why |
|---|---|---|---|
| Outside | Client | Patron | A noble from outside the realm who commissions the work and pays for it |
| Outside | Consultant | Sage | A learned elder whom the court asks for counsel, and who gives no orders |
| King | Chief Engineer | King | Rules the realm and gives every order |
| Duke | Architect | Duke | The highest peer and the King's chief adviser, who plans the campaign |
| Marquis | Chief Inspector | Marquis | Guards the border, the march, so every stage must pass its QC shift |
| Earl | Principal | Earl | Sits at the head of the council and decides which findings stand |
| Viscount | Foreman | Viscount | The count's deputy, who runs the work on the ground, stage by stage |
| Baron | Technician | Baron | Holds a small domain of its own, the lab, and answers for it |
| Knight | Tech Lead | Knight | Serves on the council and reviews the plan through one lens |
| Common | Toolmaker | Armourer | Forges the tools that the Squires use and that judge their work |
| Common | Machinist | Squire | Does the hands-on work of one stage |
| Common | Inspector | Guard | Stands watch in one crew and reports what is wrong |
| Common | Researcher | Scholar | Finds the answer to one question in the records |
| Common | Project Manager | Herald | Carries the news to the world outside, in the tickets |
| Common | Process Engineer | Chamberlain | Studies how the Household works, and proposes better ways to the King |

| Department | Name | Why |
|---|---|---|
| `design` | Council | The Duke, the Earl, and the Knights plan and review here |
| `execution` | Forge | The Squires build here, under the Viscount |
| `qc` | Watch | The Guards, under the Marquis |
| `debug` | Infirmary | The Baron finds the cause of each illness here |
| `pm` | Heralds | The Heralds, who carry the news |
| `consulting` | Library | Where the Sages keep what the realm knows |
| `hr` | Household | The office that takes on and dismisses the King's servants |
| `finance` | Treasury | The royal accounts |

| Unit | Name | Why |
|---|---|---|
| `tiger-team` | Fellowship | A small band of Squires sworn together for one quest. It goes its own road, and it parts when the quest ends |
| `shift` | Vigil | One night of the Watch: the Guards keep watch over one change, and the Marquis judges what they report |

### `mafia`: a mafia family

| Rank | Role | Title | Why |
|---|---|---|---|
| Outside | Client | Backer | An outsider who funds the job and is not in the family |
| Outside | Consultant | Contact | An outsider who knows one trade, and whom the family asks before a job |
| Boss | Chief Engineer | Don | Heads the family and gives every order |
| Adviser | Architect | Consigliere | The Don's adviser, who plans the job |
| Second in command | Chief Inspector | Underboss | Runs daily operations: every stage passes through its QC shift, and it directs the most workers |
| Capo | Principal | Blessing Capo | Leads the Wiseguys' review and gives each finding its blessing or not, as nothing goes ahead in the films without the boss's blessing |
| Capo | Foreman | Street Crew Capo | Leads the Soldiers who do the hands-on work, stage by stage |
| Capo | Technician | Chop Shop Capo | Runs Debug, where a broken thing comes apart until the cause shows |
| Soldier | Tech Lead | Wiseguy | A made member who reviews the plan through one lens |
| Soldier | Machinist | Soldier | A made member who carries out one stage of the job |
| Associate | Toolmaker | Fixer | Gets the tools ready before the Soldiers start the job |
| Associate | Inspector | Appraiser | Values each change and proposes edits, but is not a made member |
| Associate | Researcher | Scout | Cases one topic and reports the facts |
| Associate | Project Manager | Bookie | Keeps the book, the tickets, up to date |
| Associate | Process Engineer | Old Timer | Has seen every job go wrong, and tells the family how to do the next one better |

| Department | Name | Why |
|---|---|---|
| `design` | Back Room | Where the Consigliere plans the job |
| `execution` | Street Crew | The Soldiers, under the Street Crew Capo |
| `qc` | Appraisers | The Appraisers, under the Underboss |
| `debug` | Chop Shop | Where the Chop Shop Capo takes things apart |
| `pm` | Books | The Bookie's records |
| `consulting` | Contacts | The people outside the family who know things |
| `hr` | Family Affairs | Who joins the family, and who leaves it |
| `finance` | Counting Room | Where the family counts its money |

| Unit | Name | Why |
|---|---|---|
| `tiger-team` | Racket | A few Soldiers that run one operation of their own. Each racket runs at the same time as the others, and the take comes back to the family at the sync |
| `shift` | Sitdown | A meeting where the Appraisers state their case on one change, and the Underboss decides |

## Make your own theme

User themes live outside the plugin, in `$BINC_HOME/themes/<key>.json`.
`BINC_HOME` defaults to `~/.claude/binc`. A plugin update never overwrites
a user theme, and a user theme works in every project. A user theme with
the same key as a built-in theme replaces it.

1. Copy a theme to a new user theme. `--from` is optional, and the default
   is `binc`:

   ```sh
   binc themes new pirates --from kingdom
   ```

2. Edit the titles and forms in `$BINC_HOME/themes/pirates.json`.
3. Check the theme:

   ```sh
   binc themes check
   ```

4. Set the `theme` option to the new key:

   ```sh
   echo '{"theme": "pirates"}' | claude plugin configure binc --values-stdin
   ```

The plugin's `tools/binc` command sends `binc themes ...` to
[`check_themes.py`](check_themes.py). The script has three commands:

| Command | What it does |
|---|---|
| `binc themes check [FILE...]` | Checks every built-in and user theme, or only the named files. Each problem names the file and the key. Lists the titles of two or three words in each file. Exits 1 on any problem |
| `binc themes list` | Prints each theme key, its title, and its source: built-in, user, or user that replaces a built-in theme. The default theme is marked |
| `binc themes new KEY [--from THEME]` | Writes `$BINC_HOME/themes/KEY.json`, copied from THEME, with `key` and `title` set. It refuses a file that exists, and a key with other characters than lower-case letters, digits, and hyphens |

`binc themes --selftest` tests the three commands with `BINC_HOME` in a
temporary folder, so it never changes your own themes.

## How binc applies a theme

### Themes are opt-in

The `binc` theme applies, with no message, until the Client sets the
`theme` option. binc never asks the Client to choose a theme. It does not
ask at install, at the start of a run, or when a theme is missing.

### The `theme` option

The Client sets the theme with a `userConfig` option in
`.claude-plugin/plugin.json`:

```json
"theme": {
  "type": "string",
  "title": "Theme",
  "description": "Titles for binc's people, roles, crews, departments, and units: binc, kingdom, mafia, or a theme of your own. Only the titles change.",
  "default": "binc"
}
```

A skill reads the option as `${user_config.theme}`. Then binc does these
steps:

1. Find the file: `$BINC_HOME/themes/<key>.json` first, then the built-in
   `<key>.json` in this folder.
2. Check the file with `binc themes check <file>`.
3. If the file is missing or fails the check, use `binc`, and tell the
   Client once in the session. This note is the only message about themes.

### Where binc uses the titles

The theme applies only to text that the Client alone reads:

- the Chief Engineer's replies to the Client
- the reports to the Client: stage reports, QC shift reports, HR events,
  and the Finance summary

### What never changes

These stay the same in every theme:

- The company name, "binc", and its slogan.
- The internal keys: role keys, lens keys, crew specialties, department
  keys, unit keys, and event names such as `STRIKE` and `BREACH` in the ledger.
- The names of the places: the office, the lab, and the factory floor.
- The words for events, such as a hire, a firing, or a commit.
- File and folder names: role cards (`agents/machinist.md`), personnel
  files (`personnel/execution/MACHINIST-Oswin.md`), and the state folder.
- Personal names, such as Ada and Oswin.
- Commands, subcommands, and arguments: `/binc:qc`, `binc hr hire machinist`.
- The text that other people read: commit messages, pull requests, Jira and
  GitHub tickets, ticket comments, and plan files. A theme never changes
  this text.
