# Releases

How backend versions are numbered, checked and published.

The TOSCA backend uses [Semantic Versioning](https://semver.org/). A release is a Git tag `vX.Y.Z` (or `vX.Y.Z-rc.N` for a pre-release) on a commit of `main`. The release workflow publishes the image `ghcr.io/digitalcityscience/tosca-backend:X.Y.Z` and creates a GitHub Release.

A component release is the first step of a platform release. A platform release pins this image by version and digest in `versions.env` of the [TOSCA repository](https://github.com/digitalcityscience/TOSCA), which also describes the steps in [Releasing TOSCA](https://github.com/digitalcityscience/TOSCA/blob/main/docs/releasing.md).

| Workflow | Runs on | Does |
|---|---|---|
| [`ci.yml`](../../.github/workflows/ci.yml) | pull requests, pushes to `main` | secret scan, production image build, ruff, pytest against PostGIS and Garage, production-mode [smoke test](../../scripts/ci/run.sh) of the image; pushes nothing |
| [`release.yml`](../../.github/workflows/release.yml) | a `v*` tag, or manual dispatch with an existing tag | checks the tag and refuses a version whose image exists, builds amd64 and arm64 once, runs ruff (report only), pytest and the smoke test on the amd64 image of that build, pushes exactly that build as `tosca-backend:X.Y.Z`, creates the GitHub Release |

The same checks run locally against any image built from `docker/django/Dockerfile.prod`:

```bash
docker build -f docker/django/Dockerfile.prod -t tosca-backend:dev .
scripts/ci/run.sh lint  tosca-backend:dev
scripts/ci/run.sh test  tosca-backend:dev
scripts/ci/run.sh smoke tosca-backend:dev
```

## Release the backend

1. Through a pull request to `main`, set `version` in `pyproject.toml` and add a `## [X.Y.Z]` section to [CHANGELOG.md](../../CHANGELOG.md).
2. On the merged `main`, run `make release VERSION=X.Y.Z`. It checks that the checkout is clean and exactly `origin/main` and that `pyproject.toml` and the changelog name this version, then creates the annotated tag `vX.Y.Z` and pushes it. The TOSCA repository describes the same step as `git tag -a` and `git push`; `make release` runs those commands after its checks.

The release workflow re-checks the tag: it must match `vX.Y.Z` or `vX.Y.Z-rc.N`, point at a commit on `main`, match `version` in `pyproject.toml`, and have a `## [X.Y.Z]` section in the changelog. If the push run fails before publishing, start `release.yml` manually with the existing tag.

`make image` builds the production image on your machine with the same Dockerfile and build arguments as CI (`IMAGE=name:tag` to choose the tag). Neither `make image` nor `make release` needs an environment file.

A published version is never overwritten: the release workflow stops if the image tag already exists. A `-rc.N` tag creates a GitHub pre-release. The release notes and the workflow summary show the image digest, which the platform release needs. `/api/version` reports the version and commit of the running image.

## Related

- [Backend image and start-up](../guides/deployment.md)
- [Glossary](../../GLOSSARY.md)
