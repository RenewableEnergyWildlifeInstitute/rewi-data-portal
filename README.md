# REWI Wildlife Data Portal

The REWI Wildlife Data Portal is where researchers, energy companies and
agencies publish, find and reuse wildlife data from renewable-energy sites.
It is built on [CKAN](https://ckan.org) 2.11, checks each upload against a
[Frictionless Data Package](https://datapackage.org) schema, and loads
validated data that their owners contribute into the REWI Wildlife
Evidence Warehouse (PostGIS), which
links camera-trap observations, movement tracks, survey effort, facility
characteristics, operations schedules and papers by facility.

This is a prototype. The demo data are synthetic.

## Run it locally

You need Docker with the Compose plugin (Docker Desktop on Windows/WSL2 or
macOS), about 16 GB of RAM for Docker and 60 GB of free disk.

```sh
git clone https://github.com/RenewableEnergyWildlifeInstitute/rewi-data-portal
cd rewi-data-portal
deploy/bin/init-env.sh localhost you@example.org   # writes deploy/.env with random secrets
make up REWI_ENV=dev      # build and start every service; ends with "all checks passed"
make seed REWI_ENV=dev    # demo organizations, users, projects and datasets
```

Run `init-env.sh` once. The first `make up` creates the database with the
passwords in `deploy/.env`, and the database volume keeps them after
`make down`, a fresh clone or `git clean -fdx`. So keep `deploy/.env`. Do not
delete it and run `init-env.sh` again. If it is lost anyway, `make up` stops
with "the database rejects the passwords in deploy/.env". Then run
`make db-bootstrap REWI_ENV=dev` and `make up REWI_ENV=dev` again to keep
the data. To start empty instead, run `make down REWI_ENV=dev` and
`docker volume rm rewi_pg_data`, then run `make up REWI_ENV=dev`.

On Linux and macOS this works as is. On Windows, clone inside WSL2 (for
example under `~/` in an Ubuntu shell) rather than on the Windows drive: builds
are much faster there. Either way, `.gitattributes` checks every text file out
with Unix (LF) line endings whatever git's `core.autocrlf` setting is. A clone
made before that file existed may still have Windows (CRLF) endings; see
[Troubleshooting](docs/maintainer/install.md#troubleshooting).

Then open <https://localhost> (Caddy's local certificate is self-signed).
The documentation is served at <https://localhost/docs/> after `make docs`.

Useful targets: `make test REWI_ENV=dev` (extension tests against the
`*_test` databases), `make test-infra`, `make e2e`, `make restart-workers`
(workers do not reload code), `make help` for the rest.

## Repository layout

| Path | Contents |
|---|---|
| `ckan/` | The CKAN image, config fragments (`config/ckan.ini.d/`) and the `ckanext-rewi_schemas` extension |
| `apps/` | Logged-in apps (solar camera-trap simulator, spatial covariate extraction), the app template, batch jobs and the shared R base image |
| `deploy/` | Compose files, Caddy, Postgres bootstrap, backups and helper scripts |
| `docs/` | MkDocs documentation for users, organization admins, maintainers and developers |
| `tests/` | End-to-end tests and fixture generators |

The data-package standards the portal validates against are maintained in
[rewi_portal-standards](https://github.com/RenewableEnergyWildlifeInstitute/rewi_portal-standards)
and vendored into `ckan/extensions/ckanext-rewi_schemas/ckanext/rewi_schemas/package_types/`
with `ckan/tools/vendor_rewi_standards.py`.

## Documentation

Start with `docs/index.md`, or `docs/developer/index.md` and
`docs/maintainer/install.md` for development and deployment.
