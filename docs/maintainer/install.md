# Installation

## 1. The host

- **Ubuntu 24.04 LTS**, 8 vCPU and 32 GB RAM for production (16 GB works at
  launch with `app-spatcovext` off), plus about 256 GB of block storage. See
  [Hosting costs](costs.md).
- **ufw** allows only 22, 80 and 443. SSH is key-only. Enable
  `unattended-upgrades`.
- **Docker Engine** with the Compose plugin. Cap container logs in
  `/etc/docker/daemon.json`:

    ```json
    {"log-driver": "json-file", "log-opts": {"max-size": "20m", "max-file": "5"}}
    ```

- A DNS `A`/`AAAA` record for the portal domain pointing at the host, so
  Caddy can get its certificate.

## 2. The repository and `deploy/.env`

```sh
sudo mkdir -p /opt/rewi-data-portal && sudo chown "$USER" /opt/rewi-data-portal
git clone https://github.com/rewi/rewi-data-portal /opt/rewi-data-portal
cd /opt/rewi-data-portal
deploy/bin/init-env.sh data.rewi.org ops@rewi.org
```

`init-env.sh` copies `deploy/.env.example` to `deploy/.env` (mode 600) and
fills every `CHANGE_ME_*` with a random hex secret. It refuses to overwrite
an existing file. (`make secrets` fills any `CHANGE_ME_*` left in an
existing file.) Then edit `deploy/.env` by hand for:

| Variable(s) | Why |
|---|---|
| `CKAN_SMTP_SERVER`, `CKAN_SMTP_USER`, `CKAN_SMTP_PASSWORD`, `CKAN_SMTP_MAIL_FROM` | Membership and access-request emails. Empty server = no mail. |
| `CKAN_RECAPTCHA_PUBLICKEY`, `CKAN_RECAPTCHA_PRIVATEKEY` | Captcha on sign-up. Empty = no captcha. |
| `RESTIC_REPOSITORY`, `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_DEFAULT_REGION` | Off-site backups. See [Backups](backups.md). |
| `HC_URL_*` | healthchecks.io ping URLs, one per job (optional). |
| `ACME_CA` | Use Let's Encrypt staging on a brand-new staging VM. |

Every variable is documented in `deploy/.env.example`. Rules worth
repeating:

- **Never commit `deploy/.env`.** It is git-ignored.
- **Secrets are hex.** They are embedded in `postgresql://` URLs and in
  `ckan.ini` interpolation, where `%`, `@`, `/` and `:` would break.
- **Database passwords are applied once**, when the `db` volume is first
  initialised. To rotate one later, change it here and run
  `make db-bootstrap`.
- Keep a copy of `RESTIC_PASSWORD` in REWI's password manager. Without it
  the backups cannot be read.

## 3. Start

```sh
make up            # build images, start, wait for healthy, smoke-test
make install-systemd    # backup and R batch timers (uses sudo)
make backup-init        # once: create the restic repository
make docs               # build this site into site/, served at /docs/
```

`make up` builds the base R image, starts every service with
`docker compose up -d --build --wait`, applies the DataStore permissions as
the database superuser (`deploy/bin/datastore-permissions.sh`) and runs
`deploy/bin/smoke.sh`. The smoke test checks that every service is healthy,
that `status_show` answers inside the container and through Caddy, and that
PostGIS answers in `rewi_evidence`.

On the first start, the `ckan` service:

1. merges the configuration fragments into `ckan.ini` (below);
2. runs the migrations: `ckan db upgrade`, `ckan db upgrade -p
   rewi_schemas`, `ckan db upgrade -p rewi_access` and `ckan
   rewi-warehouse upgrade`;
3. creates the static pages `/pages/about` and `/pages/tiers` with `ckan
   rewi-theme ensure-pages`, from
   `ckanext/rewi_schemas/theme/pages/*.md`. A sysadmin's later edits to
   those pages are kept;
4. builds the insights summary tables if they are missing or stale
   (`ckan rewi-insights refresh-marts --if-stale`), so a fresh portal is not
   stuck on "being prepared". `REWI_BUILD_MARTS_ON_START=false` skips this;
5. creates the first sysadmin from `CKAN_SYSADMIN_NAME`,
   `CKAN_SYSADMIN_PASSWORD` and `CKAN_SYSADMIN_EMAIL`. Log in, change the
   password, then delete `CKAN_SYSADMIN_PASSWORD` from `deploy/.env`.

Then, as that sysadmin, create the organizations and load the reference
data for the Warehouse (see [Evidence Warehouse](warehouse.md#reference-data)).

### Environments

| `REWI_ENV` | Compose files | Differences |
|---|---|---|
| `prod` (default) | `compose.yaml` | |
| `staging` | + `compose.staging.yaml` | Merges `deploy/config/staging/90-staging.ini`: enables `rewi_seed`, so `make seed` can load demo data |
| `dev` | + `compose.dev.yaml` | `ckan/ckan-dev` image, the extension bind-mounted for live edits, `deploy/config/dev/90-dev.ini`, test databases |

```sh
make up REWI_ENV=staging
make seed REWI_ENV=staging    # demo organizations, users and data
```

## How configuration works

CKAN's settings live in **fragments**, `ckan/config/ckan.ini.d/NN-<component>.ini`:

| Fragment | Owner | Contents |
|---|---|---|
| `00-base.ini` | infra | Plugins, site URL, storage, database, Solr and Redis URLs |
| `10-packages.ini` | packages | Scheming schemas and presets, ckanext-validation, `rewi.validation.*`, `rewi.package_types.*` |
| `20-access.ini` | access | Sign-up, `ckan.auth.*`, licences, `rewi.access.*` |
| `30-research.ini` | research | Project and paper schemas, Crossref, `rewi.research.*` |
| `40-warehouse.ini` | warehouse | `rewi.warehouse.*` |
| `50-dcat.ini` | dcat | DCAT profiles, harvesting, `rewi.dcat.*` |
| `60-theme.ini` | theme | Site title, logo, `rewi.theme.*` |
| `70-insights.ini` | insights | `rewi.insights.*` (the 5/3 rule) |
| `80-apps.ini` | apps-platform | `rewi.apps.registry` |

The image entrypoint (`ckan/docker-entrypoint.d/10-rewi-config.sh`) applies
them to `/srv/app/ckan.ini` with `ckan config-tool`, in lexical order. A
later fragment wins on a duplicate key, and `deploy/config/<env>/90-*.ini`
is merged last in dev and staging. Per-deployment values are written as
`%(CKAN_...)s` placeholders, which CKAN resolves from the containers'
environment, set from `deploy/.env` by compose. Nothing secret is baked into
the image.

To change a setting: edit the fragment, rebuild and restart
(`make upgrade SKIP_BACKUP=1`, or `make up`).

!!! danger "The scheming envvar pitfall"
    **Never** set `scheming.*` keys, or any other setting from the
    fragments, as `CKAN___...` environment variables. ckanext-scheming reads
    `scheming.dataset_schemas` and `scheming.presets` when the plugin loads,
    before environment overrides are applied. When they are missing at that
    point, scheming silently falls back to CKAN's stock dataset form. The
    portal then runs without tiers, package types or projects, and nothing
    in the logs says so.

    For that reason ckanext-envvars is not loaded, the entrypoint refuses to
    start if any `CKAN___SCHEMING__*` variable is set, and the Docker image
    asserts that its plugin list equals `00-base.ini`'s. Put settings in a
    fragment.

Also note that `30-research.ini` **restates** `scheming.dataset_schemas` in
full, with the project and paper schemas added. `config-tool` replaces a
key and never appends to it. If you add a schema, edit the last fragment
that sets the key.

The full list of REWI settings is in the
[Configuration reference](config-reference.md).

## Adding a Warehouse analyst

See [Evidence Warehouse → Analyst access](warehouse.md#analyst-access-r3).
