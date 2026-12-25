# Manifest fields

The fields of `manifest.json` and `manifest.local.json`, for
[`SKILL.md`](../SKILL.md).

| Field | Applies to | Meaning |
|---|---|---|
| `name` | all | Short ID, unique within the skill |
| `kind` | all | `git`, `local`, `web`, or `reference` |
| `mode` | all | `vendored` (files copied, merged three ways) or `derived` (content adapted by hand) |
| `repo`, `ref`, `commit` | git | Repository URL, branch, and the commit last synced |
| `files` | git, vendored | Map of upstream path to local path, relative to the skill folder |
| `paths` | git, derived | Upstream paths to watch |
| `path`, `sha256` | local | File path (`~` allowed) and its hash when last synced |
| `urls` | web | Pages the content came from |
| `citation` | reference | Book or standard |
| `synced` | git, local, web | Date of the last sync |
| `license`, `license_file` | git | Upstream licence, and the local copy of its text |
| `local_files` | derived | Local files that hold the derived content |
| `local_changes` | all | What the local version changed, kept, or left out |

`model_review` on each skill holds `model` (a model ID) and `date`.

Paths in `files` and `local_files` are relative to the skill folder,
`skills/<key>/`. The `binc` key is a plugin, so its paths are relative to
`plugins/binc/`.
