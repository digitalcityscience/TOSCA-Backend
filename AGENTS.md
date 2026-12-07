# TOSCA backend: agent instructions

The Django API of the TOSCA platform. **Must** rules are binding. **Defaults** are how we normally work: deviate with a reason and say so.

## Must

- **Code rules.** Before changing anything under `tosca_api/`, read the Rules section of [docs/development/conventions.md](docs/development/conventions.md) and follow every rule in it.
- **Environment files.** Templates are `.env.development.example` and `.env.production.example`; local copies are `.env.development` and `.env.production` (`ENV=dev` and `ENV=prod` read them). Use only these four names in code, scripts and docs. A new variable goes into both templates and into [the configuration reference](docs/guides/configuration-reference.md).
- **Tests.** Run them in the dev container with `make django-test` (`APP=<app>` for one app), one run at a time: all runs share the `test_tosca` database.
- **After changing models:** create the migration with `make django-makemigrations` and include it.
- **After changing views or serializers:** `uv run python manage.py spectacular --validate --fail-on-warn` in the django container stays free of warnings.
- **Git.** Commit, push or open a pull request only when the user asks.
- **Docs.** `docs/` describes how the system works today. Plans, tickets, design notes and decisions go in the gitignored `docs-local/` or `.scratch/`.
- **Areas under rework** (remove this rule when done): the feedback app and authorization (`authentication`, `organizations`). Change them only when the task is about them. Known gaps: `.scratch/authorization-rework/findings.md`.

## Defaults

- Make the smallest change that fully solves the task. Reuse what the codebase, the standard library and installed dependencies already provide.
- Follow the Patterns section of the conventions page.
- For a new endpoint, format or protocol, use a standard the backend already speaks (OpenAPI, OGC API, JSON Schema, GeoJSON): see "API standards" on the conventions page.
- Use the terms in [GLOSSARY.md](GLOSSARY.md), in code comments, docs and replies.
- Keep plans and docs to about one page.
- Give implementation subtasks to subagents on a lighter model.
- Prefer generated reference over hand-written pages: the OpenAPI schema for fields, `make docs-schema` for the data model, `make help` for commands.
- Code navigation: use the jCodemunch MCP tools (repository id `digitalcityscience/TOSCA-Backend`) for callers, references and what a change breaks. Plain search is fine for a file or name you already know.

## Read when

| When | Read |
|---|---|
| Starting on an unfamiliar feature | [docs/architecture/overview.md](docs/architecture/overview.md), then that feature's page in `docs/architecture/` |
| Adding or changing an endpoint | [docs/api/getting-started.md](docs/api/getting-started.md) and the feature's page in `docs/api/` |
| Adding a setting or environment variable | [docs/guides/configuration-reference.md](docs/guides/configuration-reference.md) |
| Running or writing tests | [docs/development/testing.md](docs/development/testing.md) |
| Branching, committing, releasing | [docs/development/git-workflow.md](docs/development/git-workflow.md), [docs/development/releases.md](docs/development/releases.md) |
| Writing or editing a docs page | [docs/development/writing-docs.md](docs/development/writing-docs.md) |
| Setting up the dev stack | [README.md](README.md), [docs/guides/setup-and-configuration.md](docs/guides/setup-and-configuration.md) |
| Running the whole platform | The TOSCA repository: https://github.com/digitalcityscience/TOSCA |

## Skills

Use these when they are installed; the work is the same without them.

| When | Skill |
|---|---|
| Any code change | `ponytail` |
| Building a feature or fixing a bug | `tdd` |
| Something is broken, failing or slow | `diagnosing-bugs` |
| Before handing work back | `code-review`, `ponytail-review` |
| Stress-testing a plan | `grilling` |
| Turning a plan into a spec or tickets | `to-spec`, `to-tickets`, `triage` |
| A new domain term or a module boundary | `domain-modeling`, `codebase-design` |
| Editing this file or a skill | `writing-for-agents` |

## Agent skills

### Issue tracker

Issues and specs live as local markdown files under `.scratch/<feature>/`. See `docs/agents/issue-tracker.md`.

### Triage labels

Default vocabulary (`needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`), recorded as a `Status:` line in each issue file. See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: one `GLOSSARY.md` and `docs/adr/` at the repo root (created lazily). See `docs/agents/domain.md`.
