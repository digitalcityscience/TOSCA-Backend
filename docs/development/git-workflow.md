# Git workflow

How you contribute to the TOSCA backend: issues, branches, commits and pull requests. The short checklist is in [Contributing](../../.github/CONTRIBUTING.md).

## Issues

For a typo, a documentation fix or another small change, open a pull request directly. For a new feature, a large change or anything unclear, open an issue first at [TOSCA-Backend issues](https://github.com/digitalcityscience/TOSCA-Backend/issues) so the work is discussed before you spend time on it.

## Branches

- `main` is the only long-running branch. It is the branch that releases are tagged on.
- Create a short-lived branch from `main` for each change. Do not create long-running branches such as `develop`.
- Name the branch `<type>/<short-description>`. The repository uses these types: `feature/`, `fix/`, `bugfix/`, `chore/`, `docs/`, `ci/`, `hotfix/` and `security/`. A branch for an issue may start with the issue number, for example `feature/185-short-description`.

## Commits

Write a short summary line in the imperative, for example `Add init_storage command`. A [Conventional Commits](https://www.conventionalcommits.org/) prefix such as `fix(storage):` is accepted but not required, and nothing in the repository checks it. The changelog is written by hand for each release; see [Releases](releases.md).

Never commit an `.env*` file other than the two `.example` templates. A pre-commit hook blocks it; install the hook once per clone:

```bash
uv sync --group dev
uv run pre-commit install
```

## Pull requests

- Target `main`.
- Fill in the [pull request template](../../.github/PULL_REQUEST_TEMPLATE.md) and link the issue, for example `Closes #42`.
- Keep the pull request small and focused.
- The `CI` workflow runs on every pull request and must pass. It checks the commits for secrets, builds the production image, runs ruff and pytest, and smoke-tests the image.
- A maintainer approves before the merge.

## Example

1. Clone the repository and create a branch:

   ```bash
   git clone https://github.com/digitalcityscience/TOSCA-Backend.git
   cd TOSCA-Backend
   git submodule update --init --recursive
   git checkout -b feature/add-language-toggle
   ```

2. Make your change, run the tests ([Testing](testing.md)), then commit and push:

   ```bash
   git add path/to/changed-file
   git commit -m "Add language toggle to the admin header"
   git push origin feature/add-language-toggle
   ```

3. Open a pull request on GitHub.

## Related

- [Contributing](../../.github/CONTRIBUTING.md)
- [Testing](testing.md)
- [Releases](releases.md)
- [Writing documentation](writing-docs.md)
