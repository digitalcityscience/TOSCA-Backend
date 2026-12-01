# Glossary

The single list of domain terms for the TOSCA backend. Use the term in the first column and avoid the variants in the last.

## Platform

| Term | Meaning | Do not use |
|---|---|---|
| TOSCA | The platform: a set of components run together. | |
| TOSCA backend | This repository: the Django and DRF API and Django admin. The Python package is `tosca_api`. | TOSCA Django API, TOSCA-Web API |
| web app | The Vue application for the public, in the TOSCA-Frontend repository. | frontend, SPA, TOSCA UI, TOSCA-2, FE |
| component | One deployable part of the platform: backend, web app, GeoServer, PostgreSQL/PostGIS, object storage. | service, module |
| installation | One running copy of the platform. | instance, deployment |
| platform release | A tagged set of component versions that belong together, defined in the TOSCA repository. | version bundle |
| Django admin | The Django admin site where editors and operators manage content and geodata. | console, administration site |

## Content

| Term | Meaning | Do not use |
|---|---|---|
| campaign | The container of one organization for stories, events, event series and feedback. Has a status and a visibility. | project |
| GeoStory | A story with text and map scenes. | Geostory, story (as a formal term) |
| scene | A captured map state in a GeoStory: camera, layers, optional simulation result. | slide, step |
| event | A dated happening in a campaign, with a type, terms and a location. | activity |
| event series | A recurrence rule or list of dates that generates events. | recurring event |
| event type | The kind of an event. Can name a profile. | event category |
| event profile | Extra fields of an event for one type: public health, sports or culture. | event extension |
| taxonomy dimension | A named group of taxonomy terms, with single or multiple selection. | tag group |
| taxonomy term | One value in a dimension. Terms can nest. | tag |
| rich content | Text stored as an Editor.js document. The Django app that provides the editor is called `geocontext`. | EditorJS, WYSIWYG content |
| feedback | A feedback form of a campaign: ratings, form, drawings. | survey, poll |
| feedback submission | One answer sent to a feedback form. | response, vote |
| footer | The global footer with logos and documents, published as a snapshot. | page footer |
| feature link | A link from one GeoStory, event or feedback to another in the same campaign. | relation, cross-link |
| published / draft | Values of an item's status. Only published content is public, and only in a public campaign. | live, unpublished |
| visibility | A switch that decides who may read: public or private. Simulations also use organization and link. | privacy, access level |

## Geodata

| Term | Meaning | Do not use |
|---|---|---|
| engine | A registered GeoServer instance (`GeodataEngine`), with an internal URL, a public URL and encrypted credentials. Shown in the Django admin as **Geodata Providers**. | server, GeoServer instance |
| workspace | A GeoServer namespace for stores and layers, owned by an organization. | namespace |
| store | A data source in a workspace, mostly a PostGIS database. Shown in the Django admin as **Data Stores**. | datastore |
| layer | A published PostGIS table or view. | dataset, feature type |
| layer group | An ordered set of layers shown as one catalog item. | layer set |
| style | An SLD or MBStyle that defines how a layer looks. | stylesheet |
| sprite | A MapLibre sprite sheet of icons. | icon sheet |
| provider | The engine, as named in the catalog API: `{provider_id}` in `/api/v1/catalog/providers/{provider_id}/` is the id of an engine. The Django admin shows engines under the label **Geodata Providers**. Use "engine" in prose, and "provider" only when quoting a URL or that label. | data provider |
| catalog | The read-only API that lists layers, groups, styles and sprites of active engines. | registry |
| external catalog | The list of remote OGC API Features and SensorThings services, curated into categories. It stores no data. | remote catalog |
| external service | One remote service (`ExternalService`) in the external catalog. | external source, remote server |

## Simulations

| Term | Meaning | Do not use |
|---|---|---|
| GeoSimulations | The feature that publishes simulation models, runs and results. | Geosimulations, simulation module |
| simulation model | The catalog item that can be run (`SimulationModel`). | simulation, scenario |
| run | One execution of a model with parameters. | execution (as a noun) |
| comparison | Two runs of one model side by side. | diff |
| job | The queue entry for a started run or comparison. | task |
| runner | An external service that computes runs. Protocol `tosca-v1` or `ogc-api-processes`. | worker (a worker is TOSCA's own queue process) |
| simulation profile | The `x-ui` and `x-tosca` declarations of a process: input widgets, outputs, reference layers, data needs. | UI schema |
| data need | A process input that TOSCA fills from a PostGIS layer. | data requirement |
| result package | The zip a runner delivers; TOSCA imports it into outputs and assets. | result bundle |
| asset | A stored file of a run: tiles, replay, image or package. | artifact |
| queue worker | TOSCA's own process `run_simulation_worker` that dispatches queued jobs to runners and imports finished result packages. It is not a runner. | worker (alone), runner |
| process | An OGC API Processes term: one executable model. The process id is the model key. | |

## Access

| Term | Meaning | Do not use |
|---|---|---|
| organization | The owner of campaigns, workspaces and services, identified by a slug. | organisation, org, tenant |
| role | A Keycloak realm role, such as `ROLE_<ORG>_WRITER`, `DJANGO_STAFF`, `DJANGO_SUPERADMIN`. Django stores no role assignments. | group |
| capability | What a role level allows on a model: view, add, change, delete. Derived from the role at request time. | right, privilege |
| permission | A Django model permission, answered by `has_perm()` from role level and app entitlement. | ACL |
| staff | A user with `is_staff`: may enter the Django admin. | admin user |
| superuser | A user with `is_superuser`: sees all organizations. | superadmin (the role name only) |
| Keycloak | The identity provider that signs users in and holds their roles. | IdP, SSO server |

## Storage

| Term | Meaning | Do not use |
|---|---|---|
| object storage | S3-compatible storage for media and simulation files. Garage is used in development and by the platform. | S3 (as a product name), bucket store |
| storage alias | A Django storage name: `default` (private), `media_public`, `media_archive`. In S3 mode each is a bucket. | storage backend |
| media asset | The database row for one uploaded file (`MediaAsset`): owner, campaign, alias. | upload, attachment |
| derivative | A resized WebP or AVIF copy of an image, created on request. | thumbnail, variant |
| presigned URL | A time-limited link to an object, created by TOSCA. | signed link, temp URL |
