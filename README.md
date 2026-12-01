# TOSCA backend

[![CI](https://github.com/digitalcityscience/TOSCA-Backend/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/digitalcityscience/TOSCA-Backend/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/digitalcityscience/TOSCA-Backend?sort=semver)](https://github.com/digitalcityscience/TOSCA-Backend/releases)
[![Image](https://img.shields.io/badge/image-ghcr.io%2Fdigitalcityscience%2Ftosca--backend-blue?logo=docker)](https://github.com/digitalcityscience/TOSCA-Backend/pkgs/container/tosca-backend)
[![License: MIT](https://img.shields.io/github/license/digitalcityscience/TOSCA-Backend)](LICENSE)

The TOSCA backend is the Django and Django REST Framework API and the Django admin of the [TOSCA platform](https://github.com/digitalcityscience/TOSCA). It manages geodata engines and layers, serves the catalog, and stores campaigns, events, feedback, GeoStories and simulations.

To run the whole platform, start in the [TOSCA repository](https://github.com/digitalcityscience/TOSCA#run-tosca): it installs all components with Docker Compose and pins the versions that belong together. To work on the backend inside the whole platform, see [Develop TOSCA](https://github.com/digitalcityscience/TOSCA#develop-tosca). This README covers developing the backend on its own stack.

Domain terms are defined in [GLOSSARY.md](GLOSSARY.md). The documentation index is [docs/README.md](docs/README.md).

## Quick start

The development stack runs three containers: Django, PostgreSQL/PostGIS and GeoServer. Create the environment file, select it, then initialize the project:

```bash
cp .env.development.example .env.development
make set-env ENV=dev
make which-env
make initialize-project
```

`make initialize-project` builds the images, starts the containers, runs the Django migrations and restarts Django. Always run the migrations before you use the admin or the API; missing migrations cause errors such as missing columns in admin pages.

Create a Django admin user if you need one:

```bash
make django-createsuperuser
```

Then open:

- Django admin: `http://localhost:8000/admin/`
- GeoServer: `http://localhost:8080/geoserver/web/`

## Daily commands

```bash
make up              # start the containers
make down            # stop them
make logs            # follow all logs
make django-logs     # follow the Django logs
make ps              # list running containers
make rebuild         # rebuild after dependency, Dockerfile or image changes
make django-migrate  # apply migrations after pulling or switching branches
make help            # list every command
```

Database workflow and other setup tasks are in [Setup and configuration](docs/guides/setup-and-configuration.md).

## Environment selection

The Makefile remembers the active environment in `.make.env`.

```bash
make set-env ENV=dev
make which-env
```

- `ENV=dev` reads `.env.development` and uses `docker-compose-dev.yml`.
- `ENV=prod` reads `.env.production` and uses `docker-compose-prod.yml`.

The committed templates are `.env.development.example` and `.env.production.example`; your copies are never committed. Keep `ENV`, `ENV_TYPE`, `ENV_FILE`, ports, passwords and public URLs aligned in the selected file. Details are in [Setup and configuration](docs/guides/setup-and-configuration.md#set-up-the-environment-files).

## Tests

```bash
make django-test                          # normal suite
make django-test APP=geodata_providers    # one app
make django-test-integration              # needs live services
```

The tests need a `test_tosca` database. See [Testing](docs/development/testing.md).

## Destructive reset

This removes the local database and GeoServer volumes and all data in them:

```bash
make rmvolumes
make initialize-project
```

## Documentation

- [docs/README.md](docs/README.md): index of all pages
- [Setup and configuration](docs/guides/setup-and-configuration.md)
- [GeoSimulations setup](docs/guides/geosimulations-setup.md)
- [Backend image and start-up](docs/guides/deployment.md)
- [Testing](docs/development/testing.md)
- [Releases](docs/development/releases.md)
- [Contributing](.github/CONTRIBUTING.md) and [Git workflow](docs/development/git-workflow.md)
- [Glossary](GLOSSARY.md)
