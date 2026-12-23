# Third-party notices

This repository is MIT-licensed (see `LICENSE`). It includes or adapts the
following third-party work. `manifest.json` records the exact commit or page
each one was taken from.

## asd-ste100-skill

- Source: https://github.com/danyuchn/asd-ste100-skill
- Copyright (c) 2026 Dustin Yuchen Teng
- Licence: MIT. The full text is in `skills/asd-ste100/LICENSE-asd-ste100`.
- Used in: `skills/asd-ste100`. These files are copied with small edits:
  `SKILL.md`, `references/writing-rules.md`, `examples/`, and
  `scripts/ste-lint.py`.

## i-have-adhd

- Source: https://github.com/ayghri/i-have-adhd
- Copyright (c) 2026 Ayoub Ghriss
- Licence: MIT. The full text is in `skills/i-have-adhd/LICENSE-i-have-adhd`.
- Used in: `skills/i-have-adhd`. `SKILL.md` is copied with small edits.

## andrej-karpathy-skills

- Source: https://github.com/multica-ai/andrej-karpathy-skills
- Author: forrestchang. Based on Andrej Karpathy's observations of LLM coding
  mistakes.
- Licence: MIT, as declared in the source repository.
- Used in: `skills/coding-standards/references/general.md`, section "Before
  and while coding". The text is adapted.

## claude-code-best-practice

- Source: https://github.com/shanraisshan/claude-code-best-practice
- Copyright (c) 2025-2026 Shayan Rais
- Licence: MIT.
- Used in: ideas adapted into `skills/staged-plan` (fresh-context plan
  review, context hygiene), `skills/config-cleanup` (checks for settings,
  `CLAUDE.md` size, and unscoped rules), and `skills/update-skills` (the
  skill-authoring checklist).

## pstack

- Source: https://github.com/cursor/plugins (the `pstack` folder)
- Copyright (c) 2026 Lauren Tan
- Licence: MIT.
- Used in, as paraphrased ideas:
  - `skills/asd-ste100/scripts/style-check.py`: a list of 21 words, for
    the advisory `ai-words` rule
  - `skills/coding-standards`: the shape first, then the smallest diff,
    and test proofs
  - `skills/staged-plan`: extension points
  - `skills/debugging`: three rules of the lab
  - `plugins/binc`: the small-change route

## deepseek-and-destroy

- Source: https://github.com/frozenpepper/deepseek-and-destroy
- Copyright (c) 2026 FrozenPepper
- Licence: MIT.
- Used in: ideas paraphrased into `plugins/binc`. They are the
  wrong-build question in QA, the audit after a plan's last stage, and the
  partial work that a firing keeps.

## mattpocock-skills

- Source: https://github.com/mattpocock/skills
- Copyright (c) 2026 Matt Pocock
- Licence: MIT.
- Used in: ideas, in other words. No text is copied.
  - `skills/debugging`: a feedback loop that fails, a smaller
    reproduction, ranked hypotheses, and tagged debug logs, from
    `diagnosing-bugs`
  - `skills/staged-plan`: expand-contract, "prefactor first", and
    blocking edges, from `to-tickets`
  - `.claude/skills/update-skills`: the guide for writing skills, from
    `writing-for-agents`

## gstack

- Source: https://github.com/garrytan/gstack
- Copyright (c) 2026 Garry Tan
- Licence: MIT.
- Used in: ideas, in other words. No text is copied.
  - `.claude/skills/update-skills`: the guide for writing skills, from
    `write-skill`
  - `plugins/binc`: the test value card of QC, from
    `docs/test-value-bar.md`. That file names the `openclaw/openclaw`
    repository as the source of the card.
  - `.claude/rules/earn-its-place.md` and `TRIALS.md`: a new part earns
    its place, from principle 9 of `ETHOS.md`

## ecc

- Source: https://github.com/affaan-m/ecc
- Copyright (c) 2026 Affaan Mustafa
- Licence: MIT.
- Used in: ideas, in other words. No text is copied.
  - `skills/config-cleanup`: the reports of hook scripts, permission
    rules, and cache entries, and the cleanup log, from `config-gc`

## dictionary-of-colour-combinations

- Source: https://github.com/mattdesl/dictionary-of-colour-combinations
- Copyright (c) 2020 Matt DesLauriers. The data was first compiled by Dain
  M. Blodorn Kim (dblodorn/sanzo-wada), from Sanzo Wada's *A Dictionary of
  Colour Combinations* (1933–34).
- Licence: MIT. The full text is in
  `skills/colour-scheme/LICENSE-dictionary-of-colour-combinations`.
- Used in: `skills/colour-scheme/data/colors.json`, copied without changes.

## Google Developer Documentation Style Guide

- Source: https://developers.google.com/style
- Copyright Google. Licence: CC BY 4.0
  (https://creativecommons.org/licenses/by/4.0/).
- Used in: `skills/asd-ste100/references/google-style.md`, an adapted and
  shortened summary with stated departures.

## Other references

- William Zinsser, *On Writing Well*: four short quotations with attribution
  in `skills/asd-ste100/references/zinsser.md`.
- ASD-STE100 (Simplified Technical English): the rule categories are
  paraphrased. The ASD dictionary is not reproduced. ASD-STE100 is a
  specification of the AeroSpace and Defence Industries Association of
  Europe, and this repository is not affiliated with ASD.
