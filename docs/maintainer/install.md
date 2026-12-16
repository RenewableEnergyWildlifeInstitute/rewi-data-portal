# Installation

This page describes how to install the portal on a new server, start it
for the first time, and change a setting. The
[Services](index.md#services) table lists the containers.

## Environments

`REWI_ENV` selects the environment. Every `make` target and
`deploy/bin/compose.sh` default to production.

| `REWI_ENV` | Compose files | Differences |
|---|---|---|
| `prod`, the default | `compose.yaml` | None |
| `staging` | `compose.yaml` and `compose.staging.yaml` | Merges `deploy/config/staging/90-staging.ini`, which enables `rewi_seed` for `make seed` |
| `dev` | `compose.yaml` and `compose.dev.yaml` | The `ckan/ckan-dev` image with the extension bind-mounted for live edits, `deploy/config/dev/90-dev.ini`, and the test databases |

Pass the environment to each command, or export it once:

```sh
make up REWI_ENV=staging
make seed REWI_ENV=staging    # demo organizations, users and data
```

## Configuration files

The configuration is in two places:

- `deploy/.env` holds every secret and every value that differs between
  deployments. Compose passes them to the containers as environment
  variables.
- The fragments `ckan/config/ckan.ini.d/NN-<component>.ini` hold CKAN's
  settings, and are part of the `rewi/ckan` image.

When a CKAN container starts, `ckan/docker-entrypoint.d/10-rewi-config.sh`
merges the fragments into `/srv/app/ckan.ini` with `ckan config-tool`, in
lexical order, so a later fragment wins on a duplicate key. In dev and
staging, `deploy/config/<env>/90-*.ini` is merged last. A per-deployment
value is written as a `%(CKAN_...)s` placeholder, which CKAN fills from
the container's environment. No secret is built into the image.

| Fragment | Contents |
|---|---|
| `00-base.ini` | Plugins, site URL, storage, and the database, Solr and Redis URLs |
| `10-packages.ini` | Scheming schemas and presets, ckanext-validation, `rewi.validation.*` and `rewi.package_types.*` |
| `20-access.ini` | Sign-up, `ckan.auth.*`, licences and `rewi.access.*` |
| `30-research.ini` | Project and paper schemas, Crossref and `rewi.research.*` |
| `40-warehouse.ini` | `rewi.warehouse.*` |
| `50-dcat.ini` | DCAT profiles, harvesting and `rewi.dcat.*` |
| `60-theme.ini` | Site title, logo and `rewi.theme.*` |
| `70-insights.ini` | `rewi.insights.*`, including the 5/3 rule |
| `80-apps.ini` | `rewi.apps.registry` |

The [Configuration reference](config-reference.md) lists every setting.

!!! warning
    Never pass a setting from the fragments as a `CKAN___...` environment
    variable. ckanext-scheming reads `scheming.dataset_schemas` and
    `scheming.presets` when the plugin loads, before environment overrides
    apply. If they are missing then, it silently falls back to CKAN's stock
    dataset form, and the portal runs without tiers, package types or
    projects. For this reason ckanext-envvars is not loaded, and the
    entrypoint refuses to start when a `CKAN___SCHEMING__*` variable is
    set.

## Preparing the host

Prepare a production host as follows:

1. Install Ubuntu 24.04 LTS on a VM with 8 vCPU, 32 GB of RAM and about
   256 GB of block storage. 16 GB of RAM works at launch if
   `app-spatcovext` stays off ([Hosting costs](costs.md)).
2. Configure ufw to allow only ports 22, 80 and 443, allow only key-based
   SSH logins, and enable `unattended-upgrades`.
3. Install Docker Engine with the Compose plugin, and cap the container
   logs in `/etc/docker/daemon.json`:

    ```json
    {"log-driver": "json-file", "log-opts": {"max-size": "20m", "max-file": "5"}}
    ```

4. Point a DNS `A` or `AAAA` record for the portal's domain at the host.
   Caddy needs it to get the TLS certificate.

## Creating `deploy/.env`

Clone the repository and create `deploy/.env` with fresh secrets:

```sh
sudo mkdir -p /opt/rewi-data-portal && sudo chown "$USER" /opt/rewi-data-portal
git clone https://github.com/RenewableEnergyWildlifeInstitute/rewi-data-portal /opt/rewi-data-portal
cd /opt/rewi-data-portal
deploy/bin/init-env.sh data.rewi.org ops@rewi.org
```

`init-env.sh` takes the portal's domain and a contact address for Let's
Encrypt, which also becomes the first sysadmin's email. It copies
`deploy/.env.example` to `deploy/.env` with mode 600, and fills every
`CHANGE_ME_*` with a random hex secret. It refuses to overwrite an
existing file; there, `make secrets` fills any `CHANGE_ME_*` that is left.

Then set these variables by hand. `deploy/.env.example` documents them
all.

| Variables | Purpose |
|---|---|
| `CKAN_SMTP_SERVER`, `CKAN_SMTP_USER`, `CKAN_SMTP_PASSWORD`, `CKAN_SMTP_MAIL_FROM` | Account activation, membership and access-request emails. **Required in production:** new accounts cannot log in until they open their activation email (`rewi.access.email_verification`). |
| `CKAN_RECAPTCHA_PUBLICKEY`, `CKAN_RECAPTCHA_PRIVATEKEY` | The sign-up captcha, off without keys |
| `RESTIC_REPOSITORY`, `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_DEFAULT_REGION` | [Off-site backups](backups.md#setting-up-backups) |
| `HC_URL_*` | Optional healthchecks.io ping URLs, one per job ([Monitoring](monitoring.md#what-to-watch)) |
| `ACME_CA` | Let's Encrypt's staging CA, on a new staging VM |

Follow these rules for `deploy/.env`:

- Never commit it. Git ignores it.
- Make every secret hex, for example with `openssl rand -hex 24`. Secrets
  are embedded in `postgresql://` URLs and in `ckan.ini` interpolation,
  where `%`, `@`, `/` and `:` break parsing. The database refuses
  passwords shorter than 16 characters.
- Database passwords take effect once, when the `db` volume is first
  initialised. To change one later, change it in `deploy/.env` and run
  `make db-bootstrap`. The volume outlives `deploy/.env`, so never recreate
  the file with `init-env.sh` while the volume exists. If you do, `make up`
  stops at its password check (see [Troubleshooting](#troubleshooting)).
- Keep a copy of `RESTIC_PASSWORD` in REWI's password manager. Without
  it, no backup can be read.

## Starting the portal

Start the portal for the first time from the checkout in
`/opt/rewi-data-portal`:

1. Build and start every service:

    ```sh
    make up
    ```

    `make up` builds the images, waits until every service is healthy,
    applies the DataStore permissions with
    `deploy/bin/datastore-permissions.sh`, and runs `deploy/bin/smoke.sh`.
    The smoke checks test every service's health, CKAN's `status_show`
    inside its container and through Caddy, and PostGIS in
    `rewi_evidence`. The last line is `[smoke.sh] all checks passed`.

2. Pin the image tag in `deploy/.env`, where `deploy/bin/compose.sh` and
   the systemd timers read it:

    ```sh
    sed -i "s/^REWI_IMAGE_TAG=.*/REWI_IMAGE_TAG=$(git rev-parse --short=12 HEAD)/" deploy/.env
    ```

3. Install the backup and R batch timers. The target uses sudo, and ends
   by listing the `rewi-*` timers.

    ```sh
    make install-systemd
    ```

4. Set up the backups, as in
   [Setting up backups](backups.md#setting-up-backups).
5. Build this documentation site into `site/`, which Caddy serves at
   `/docs/`:

    ```sh
    make docs
    ```

6. Log in as the first sysadmin and change the password. Then delete
   `CKAN_SYSADMIN_PASSWORD` from `deploy/.env`.
7. As that sysadmin, create the organizations, and
   [load the Warehouse's reference data](warehouse.md#loading-reference-data).

Each time the `ckan` service starts, it does the following:

- It merges the configuration fragments into `ckan.ini`.
- It runs the migrations, in this order: `ckan db upgrade`,
  `ckan validation init-db`, `ckan db upgrade -p rewi_schemas`,
  `ckan db upgrade -p rewi_access` and `ckan rewi-warehouse upgrade`.
- It builds missing or stale insights marts with
  `ckan rewi-insights refresh-marts --if-stale`, so that a new portal
  does not show "being prepared". `REWI_BUILD_MARTS_ON_START=false` skips
  this.
- If `CKAN_SYSADMIN_NAME`, `CKAN_SYSADMIN_PASSWORD` and
  `CKAN_SYSADMIN_EMAIL` are all set, it creates that sysadmin, unless the
  user exists.

To give an analyst read access to the Warehouse, see
[Giving analysts access](warehouse.md#giving-analysts-access).

## Changing a setting

To change a CKAN setting, edit its fragment, then rebuild the image and
restart the stack:

```sh
make upgrade SKIP_BACKUP=1    # or make up
```

On a server, make the change in a pull request and deploy it as in
[Deploying apps](apps.md#deploying), so that what runs is always a commit.
After a change to `deploy/.env`, run `make up`, which recreates the
containers whose values changed.

!!! note
    `ckan config-tool` replaces a key and never appends to it. For this
    reason `30-research.ini` restates `scheming.dataset_schemas` in full,
    with the project and paper schemas added. To add a schema, edit the
    last fragment that sets the key.

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `make up` stops with `FATAL: the database rejects the passwords in deploy/.env`, or `ckan` loops on `password authentication failed for user "ckan"` | `deploy/.env` was recreated with new secrets after the `pg_data` volume was initialised, for example by `init-env.sh` after a fresh clone or `git clean -fdx` | To keep the data, run `make db-bootstrap`, which sets every role's password, `postgres` included, from `deploy/.env`. Then run `make up`. On a dev machine you can instead run `make down REWI_ENV=dev` and `docker volume rm rewi_pg_data` to start empty. |
| `ckan` stops at start with `FATAL: scheming keys must be set in ckan.ini.d fragments, not env vars` | A `CKAN___SCHEMING__*` variable is set | Remove the variable, and put the setting in a fragment. |
| `ckan` stops at start with `FATAL: ckan config-tool failed on <fragment>` | The fragment does not parse | Fix the fragment. |
| `ckan` stops at start with `FATAL: migration step failed: ckan <command>` | A migration failed | Read `make logs SERVICE=ckan`. After an upgrade, see [Rolling back](apps.md#rolling-back). |
| `make up` fails building `ckan` with `10-rewi-config.sh: line 29: $'\r': command not found` | The files were checked out with Windows (CRLF) line endings, by a clone made before `.gitattributes` existed and with `core.autocrlf=true` | In the repository: `git pull`, then `git stash` if you have local changes, then `git rm -r --cached -q .` and `git reset --hard`. That checks every file out again with LF endings. `file ckan/docker-entrypoint.d/10-rewi-config.sh` should no longer say CRLF. Then run `make up` again. |
| The dataset form has no tiers, package types or projects | ckanext-scheming fell back to CKAN's stock form | Check that the `scheming.*` keys are set in the fragments, and nowhere else. |
