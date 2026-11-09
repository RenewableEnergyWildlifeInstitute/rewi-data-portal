# Deploying apps

This page is for the maintainer who receives a finished app from a
developer. It describes how to put the app on staging and production,
check it, and update, disable, remove or roll it back. How to write an app
is in [Apps](../developer/apps.md).

The examples use the template's names: the slug `my-app`, served at
`/apps/my-app/`, the compose service `app-my-app` and the image
`rewi/my-app`.

## Kinds of app

The pull request shows which of three kinds of app it adds:

| The pull request adds | Kind | A deploy needs |
|---|---|---|
| A directory under `apps/`, an entry in `apps/registry.yaml` and a service in `deploy/compose.yaml` | Container app | Everything on this page |
| A plugin that implements `IRewiInsight` | Insight page | A [deploy](#deploying), which rebuilds the CKAN image |
| A plugin that implements `IResourceView` | Resource view | A deploy, then `ckan views create` |

Insight pages and resource views are code in the `rewi/ckan` image, so the
proxy steps of a deploy find nothing to do for them. A new plugin name
must be in both `ckan.plugins` in `ckan/config/ckan.ini.d/00-base.ini` and
`CKAN__PLUGINS` in `ckan/Dockerfile`, or the image build fails.

A new view type reaches no file by itself:
`ckan.views.default_views`, the views CKAN adds to each new file, holds
only `datatables_view`
([Configuration reference](config-reference.md#ckan-core-settings-the-portal-depends-on)).
Unless the pull request adds the type there, add the view after the
deploy, on staging first:

```sh
deploy/bin/compose.sh exec ckan ckan -c /srv/app/ckan.ini views create <view_type>
```

The command skips files that have the view, so run it again later for
files uploaded since.

## Route files on a server

The proxy reads its routes from `apps/generated/apps.caddy`, which
`deploy/caddy/Caddyfile` imports, and CKAN reads `apps/registry.yaml`.
Both are single-file bind mounts from the checkout. `git pull` replaces a
changed file, and a running container keeps the old one until it is
restarted or recreated, so `caddy reload` does not help after a pull.

`make upgrade` recreates `ckan`, but recreates the proxy only if its own
definition in `deploy/compose.yaml` changed. Steps 5 and 6 of the
[deploy](#deploying) check what the containers see, validate the new
files and recreate the proxy. A restart before then, such as a reboot or
`compose.sh restart`, loads the new files unvalidated. Caddy does not
start on an invalid file, and the proxy is the only way in, so the whole
portal goes down.

## Before merging

A container app touches more than its own directory, and some gaps show
only on a server. Check that the pull request has all of these:

- [ ] The app's Dockerfile starts `FROM rewi/r-geo:4.3.3`, and the app
      answers `GET /healthz` with 200 without a session
      ([the app contract](../developer/apps.md#the-app-contract)).
- [ ] `deploy/compose.yaml` has a service `app-my-app`, as shown below.
- [ ] The `Makefile` lists the service in `R_IMAGES`, or in
      `PULLED_IMAGES` for an app built on a registry image. CI builds no
      other images.
- [ ] `apps/registry.yaml` has the entry, with the `upstream`
      `app-my-app:3838`, and `apps/generated/apps.caddy` is regenerated in
      the same commit. A wrong upstream shows only as a 502.
- [ ] The thumbnail is in
      `ckan/extensions/ckanext-rewi_schemas/ckanext/rewi_schemas/apps/public/rewi-apps/thumbnails/`,
      or the entry gives an `https://` URL.
- [ ] A user page under `docs/user/` is in the `mkdocs.yml` nav and the
      table of `docs/user/index.md`, and the entry's `docs` points at it.
- [ ] `deploy/tests/` lists the service in `test_network_membership` in
      `test_compose.py`, and in `DEFAULT_SERVICES` in `conftest.py` if it
      has no profile. Otherwise the infra tests fail or leave the app out
      of the 16 GB budget.
- [ ] `deploy/bin/restore.sh` lists the service in `writers`, so that a
      restore stops it first.
- [ ] `deploy/.env.example` has every variable the service uses.
- [ ] The lists of services include the app: [Services](index.md#services),
      `docs/diagrams/containers-network.mmd`,
      [The shipped apps](../developer/apps.md#the-shipped-apps) and the
      Containers section of the [architecture](../architecture.md). An
      always-on app is also in the [memory budget](costs.md#memory-budget)
      and the 16 GB sizing in [Installation](install.md#preparing-the-host).
- [ ] An app with state worth keeping has a named volume. The `restore`
      service mounts it, the `backup` service mounts it read-only, and
      `deploy/backup/backup.sh`, `deploy/backup/restore.sh` and
      `test_volumes` include it. Backups do not cover `r_cache` or any new
      volume, and `wh_app` is read-only.
- [ ] A scheduled job has a service and a timer in `deploy/systemd/` that
      run it through `deploy/bin/hc-run.sh`, and an `HC_URL_<JOB>` in
      `deploy/.env.example`. The timer is also in the `systemctl enable`
      line of `make install-systemd`, `deploy/tests/test_scripts.py`,
      [Scheduled jobs](index.md#scheduled-jobs) and
      [Monitoring](monitoring.md#what-to-watch).

The compose service is modelled on `app-solar-sim` and has at least these
keys:

```yaml
app-my-app:
  build: {context: ../apps/my-app}   # plus target: <stage>, unless the stage to run is the last
  image: rewi/my-app:${REWI_IMAGE_TAG:-local}
  restart: unless-stopped
  logging: *logging
  healthcheck:
    test: ["CMD", "curl", "-fsS", "http://127.0.0.1:3838/healthz"]
  deploy:
    resources:
      limits:
        memory: <limit>
  networks: [web]                    # [web, db] for db_role: wh_app
```

An app with `db_role: wh_app` also gets the `PG*` variables and
`REWI_WH_APP_URL`. The service has no `ports`, no `depends_on` and nothing
in `compose.staging.yaml`.

CI must be green, including the `ckan` job for an insight page or a
resource view. CI neither runs a new app's R tests nor tests it behind the
proxy, so ask for the R test output in the pull request.

## Preparing the servers

Images are built on the server that runs them, because no registry holds
the `rewi/*` images. Before the first deploy of a new app, check staging
and production once:

| What | Check | Why |
|---|---|---|
| Disk | `df -h` and `docker system df` | `rewi/r-geo:4.3.3` takes about 2.3 GB and each R app image 2.4 to 3.2 GB, mostly shared layers. Every deploy adds a tag. |
| Network | HTTPS to Docker Hub and `packagemanager.posit.co`, and HTTP to `archive.ubuntu.com` and `security.ubuntu.com` | The build pulls `rocker/r-ver`, runs `apt-get` for `rewi/r-geo` and installs R packages. |
| Memory | `free -h` and `docker stats --no-stream` | An always-on app adds its memory limit. The infra tests cap limits at 16 GB for always-on services and 29 GB in all. Staging has 4 GB. |
| Builder | `docker buildx ls` shows `default`, with the driver `docker`, as current | A `docker-container` builder cannot see the local-only `rewi/r-geo:4.3.3`. |
| Host Python | `python3 -c 'import yaml, jsonschema'` | Needed by `gen_caddy.py`: `sudo apt install python3-yaml python3-jsonschema` |
| Database | Nothing to do | Apps share the read-only `wh_app` role, so `make db-bootstrap` is not needed. |

On staging, also install the Python packages for `make e2e` once. Ubuntu's
system Python refuses `pip install`, so put them in a virtual environment
in the git-ignored `.cache/`
([Testing](../developer/testing.md#end-to-end-tests-and-demo-data)):

```sh
python3 -m venv .cache/venv-e2e                    # needs: sudo apt install python3-venv
make e2e-deps PYTHON=.cache/venv-e2e/bin/python    # Playwright uses sudo for apt
```

### Removing old images

Every deploy leaves the previous images on the host, and
`docker image prune` removes only dangling ones. To free space, delete old
releases by tag:

```sh
docker image ls 'rewi/*'               # the tags on the host
docker image rm rewi/<image>:<sha>     # each release older than the previous one
```

Keep `rewi/r-geo:4.3.3` and the current and previous releases.
`docker builder prune` frees the build cache, which grows with every
`make upgrade`.

!!! warning
    Never run `docker image prune -a`. It deletes every image without a
    container: `rewi/r-geo:4.3.3`, the job images `rewi/backup` and
    `rewi/r-batch`, a profiled app that is not running, and the older
    images a [rollback](#rolling-back) needs. The nightly R jobs then fail
    until the next `make upgrade`.

## Deploying

Deploy on staging first, then on production, in a quiet hour. Every commit
changes the tag of every `rewi/*` image, so `make upgrade` recreates every
CKAN and app container. The portal is down until `ckan` is healthy, Shiny
users lose their sessions, and recreating the proxy in step 6 drops every
open connection.

Before you start, note these rules:

- Work in `/opt/rewi-data-portal` as the user that owns the checkout and
  `deploy/.env`, which has mode 600. Git refuses another user's checkout.
- On staging, run `export REWI_ENV=staging`. Every `make` and
  `deploy/bin/compose.sh` command defaults to production.
- Run steps 1 to 6 in one sitting
  ([Route files on a server](#route-files-on-a-server)).
- Never edit tracked files on a server. What runs must be a commit.

The steps are the same on both servers:

1. Note the running release, which a rollback needs, then update the
   checkout:

    ```sh
    git rev-parse --short=12 HEAD
    ```

    On staging, run `git pull`. On production, never run `git pull`,
    because `main` may have moved. Take exactly the commit that staging
    pinned in step 3, `<tag>`:

    ```sh
    git fetch && git merge --ff-only <tag>
    git rev-parse --short=12 HEAD             # must print <tag>
    ```

    Then check the result:

    ```sh
    python3 apps/tools/gen_caddy.py --check   # exit 0: routes match the registry
    comm -13 <(sed -n 's/^\([A-Z][A-Z0-9_]*\)=.*/\1/p' deploy/.env | sort -u) \
             <(sed -n 's/^\([A-Z][A-Z0-9_]*\)=.*/\1/p' deploy/.env.example | sort -u)
    make config                               # compose files are valid
    ```

    The `comm` command prints the names, never the values, of variables
    that `deploy/.env` lacks. Copy each missing line in by hand, run
    `make secrets` to fill any `CHANGE_ME_*`, and run `make config` again.
    Two names can print harmlessly: `CKAN_SYSADMIN_PASSWORD`, which
    [Installation](install.md#starting-the-portal) has you delete after
    the first login, and `REWI_SEED_PASSWORD` on production, if you
    deleted it there. Run `gen_caddy.py` only with `--check`, or it
    rewrites a tracked file.

2. Back up, build and start the stack:

    ```sh
    make upgrade        # backup, build every image, recreate the stack, smoke checks
    ```

    It recreates the stack with `--wait`, so the new app must turn
    healthy. If it does not, see
    [Recovering from a failed upgrade](#recovering-from-a-failed-upgrade).
    On a host without backups, set `SKIP_BACKUP=1`.

3. Pin the image tag in `deploy/.env`:

    ```sh
    sed -i "s/^REWI_IMAGE_TAG=.*/REWI_IMAGE_TAG=$(git rev-parse --short=12 HEAD)/" deploy/.env
    grep '^REWI_IMAGE_TAG=' deploy/.env       # the commit you deployed
    ```

    The systemd timers and a hand-run `deploy/bin/compose.sh` take the tag
    from `deploy/.env`. Pin it after every `make upgrade`, including the
    monthly ones in [Upgrades](upgrades.md).

4. If the app is enabled and has a compose profile, start it:

    ```sh
    deploy/bin/compose.sh up -d --no-deps --wait app-my-app
    ```

    `make upgrade` builds a profiled app but does not start it. Skip this
    step for a disabled app, such as `app-spatcovext`, and for an app you
    are disabling.

5. Compare what the proxy and CKAN see with the checkout:

    ```sh
    deploy/bin/compose.sh exec -T proxy cat /etc/caddy/apps.caddy | diff - apps/generated/apps.caddy
    deploy/bin/compose.sh exec -T proxy cat /etc/caddy/Caddyfile | diff - deploy/caddy/Caddyfile
    deploy/bin/compose.sh exec -T ckan cat /srv/app/apps/registry.yaml | diff - apps/registry.yaml
    ```

    No output means that the container sees the current file. After a
    pull that changed the routes, the proxy's `apps.caddy` differs.

6. If a proxy diff printed anything, validate the files and recreate the
   proxy:

    ```sh
    docker run --rm -e PORTAL_DOMAIN=localhost -e ACME_EMAIL=ci@example.org \
      -v "$PWD/deploy/caddy/Caddyfile:/etc/caddy/Caddyfile:ro" \
      -v "$PWD/apps/generated/apps.caddy:/etc/caddy/apps.caddy:ro" \
      caddy:2.10-alpine caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile \
      && deploy/bin/compose.sh up -d --no-deps --force-recreate --wait proxy
    ```

    `docker run` is CI's check of the files on disk and must print
    `Valid configuration`. Only then does `&&` recreate the proxy. Also run
    the command if the diffs were empty but `/apps/my-app/healthz` does
    not answer 200, because a diff shows the file, not what Caddy loaded.

    !!! warning
        If the validation fails, recreate nothing and
        [roll back the whole release](#the-whole-release). The invalid
        file is on disk, and any restart of the proxy would load it and
        take the portal down. Fix the file in a pull request.

    If the `ckan` diff printed anything, recreate `ckan` the same way,
    then repeat step 5:

    ```sh
    deploy/bin/compose.sh up -d --no-deps --force-recreate --wait ckan
    ```

7. Build the docs, which the card's **How to use it** link needs:

    ```sh
    make docs
    ```

    `site/` is not in git, and `make upgrade` does not rebuild it. If the
    pull added a unit under `deploy/systemd/`, also run
    `make install-systemd`, which uses sudo and lists the timers at the
    end.

8. Run the checks in [Checking that it works](#checking-that-it-works).
   On staging, also run `make seed` if staging was reset, and
   `make e2e PYTHON=.cache/venv-e2e/bin/python`. Then repeat from step 1
   on production.

!!! note
    While staging uses Let's Encrypt's staging CA (`ACME_CA`), its
    certificate is not trusted. `make upgrade` and `make smoke` then fail
    at the smoke check through Caddy, after everything else passed. Add
    `-k` to the `curl` commands, which otherwise print `000`, and set
    `REWI_E2E_VERIFY_TLS=false` for `make e2e`.

## Checking that it works

Run these checks after every deploy:

```sh
make ps                    # app-my-app is "healthy"
make smoke                 # the stack; it requests no /apps/ route
for path in /apps/my-app/healthz /apps/my-app/ /rewi/app-auth/my-app /rewi-apps/thumbnails/my-app.svg; do
  curl -s -o /dev/null -w "%{http_code} %{redirect_url}  $path\n" "https://<portal>$path"
done
make logs SERVICE=app-my-app    # follows the log; Ctrl-C to stop
```

The loop requests each path without logging in, and should print these
codes:

| Path | `public` app | `logged_in` or `org_member` app |
|---|---|---|
| `/apps/my-app/healthz` | 200 | 200 |
| `/apps/my-app/` | 200 | 302 to `/user/login?came_from=/apps/my-app/` |
| `/rewi/app-auth/my-app` | 200 | 401 |
| `/rewi-apps/thumbnails/my-app.svg` | 200 | 200 |

Before every request to an app that is not `public`, the proxy asks CKAN
at `/rewi/app-auth/my-app`. This is the login check. A 404 there means
that CKAN reads an old registry, or the entry is invalid or disabled.
`healthz` skips the login check, so its 200 proves only that the container
and the route work.

To test the login check, use an API token of a user that the `audience`
admits, from the user's **API Tokens** page. These commands keep the
token out of the shell history and the process list:

```sh
read -rsp 'API token: ' t; (umask 077; printf 'Authorization: %s\n' "$t" > ~/app-token); unset t; echo
curl -s -o /dev/null -w '%{http_code}\n' -H @"$HOME/app-token" https://<portal>/apps/my-app/   # 200
curl -s --http1.1 --max-time 3 -o /dev/null -w '%{http_code}\n' -H @"$HOME/app-token" \
  -H 'Connection: Upgrade' -H 'Upgrade: websocket' -H 'Sec-WebSocket-Version: 13' \
  -H 'Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==' https://<portal>/apps/my-app/websocket/   # 101
rm ~/app-token
```

The second request opens a Shiny app's WebSocket. Revoke the token
afterwards.

Then, in a private browser window, log in as a user that the `audience`
admits, but not as a sysadmin, who passes every audience. On staging, use
`viewer_alpha`, who belongs to an organization, or `outsider`, who does
not, with the password in `REWI_SEED_PASSWORD`. Check these points:

- `/apps` shows the card with its thumbnail, not a grey placeholder.
- The app opens and, if it reads the identity headers, says who you are. A
  `public` app receives no identity headers.
- For an `org_member` app, a user with no organization gets 403: "This
  app is available to members of a REWI partner organization."
- The card's **How to use it** link opens the user page.

Watch `docker stats --no-stream` for the first days. An app that reaches
its memory limit is killed and restarted.

If a check fails, see [Troubleshooting](#troubleshooting), or
[roll back](#rolling-back). On staging, do not go on to production.

## Finishing a first deploy

After an app's first production deploy, do two more things:

1. Add an uptime check on `https://<portal>/apps/my-app/healthz` that
   alerts when it does not return 200
   ([Monitoring](monitoring.md#what-to-watch)). Nothing adds it for you.
2. Record the deploy in the
   [verification log](verification-log.md#operational-checks), by pull
   request:

    ```markdown
    | <date> | ops | First production deploy of `my-app` at `<sha>`: `make smoke`, the curl checks, the card and its docs link in a private window | Passed: healthz 200, anonymous 302 to login, auth 401, thumbnail 200, card and "How to use it" link shown |
    ```

## Updating an app

Every change to an app, including a new `renv.lock`, compose service or
registry entry, goes through a pull request and a [deploy](#deploying).
`make upgrade` also rebuilds `rewi/r-geo` on the latest `rocker/r-ver`. A
profiled app keeps its old image until step 4. A registry change reaches
the proxy only in step 6, so a `public` app made stricter stays open until
then: public routes have no login check.

## Enabling a disabled app

A disabled app keeps its registry entry, and its compose service stays
under the `apps-extra` profile. The covariate extractor, `app-spatcovext`
with the slug `covariates`, ships this way. To enable such an app:

1. Check that each server has memory for the app's limit, as in
   [Preparing the servers](#preparing-the-servers).
2. In a pull request, set `enabled: true` in its registry entry, and
   regenerate `apps.caddy` with `python3 apps/tools/gen_caddy.py`.
3. [Deploy](#deploying) the pull request. Step 4 starts the container
   before step 6 opens the route, so the app never answers 502.

While the service keeps its profile, `make upgrade` does not start it, so
every deploy needs step 4. To run the app like the others, the same pull
request can remove the profile and add the service to `DEFAULT_SERVICES`.

## Disabling or removing an app

Close the route before the container goes, because a route without a
container answers 502. A disabled or unknown entry fails closed: its login
check answers 404, and the gallery drops the card. A `public` app has no
login check, so only the proxy closes it.

| Goal | How |
|---|---|
| Stop it now, in an incident | Run `deploy/bin/compose.sh stop app-my-app`. The route answers 502 and the card stays. The next `make up` or `make upgrade` starts the app again, so follow up with a pull request. |
| Disable it, but keep it documented | In a pull request, set `enabled: false`, regenerate `apps.caddy`, and move the service to `profiles: ["apps-extra"]` and out of `DEFAULT_SERVICES`, like `app-spatcovext`. [Deploy](#deploying), skipping step 4, then run `deploy/bin/compose.sh rm -sf app-my-app`. |
| Remove it | In a pull request, delete the registry entry, the service and every item from [Before merging](#before-merging), and regenerate `apps.caddy`. [Deploy](#deploying). Step 2 removes the container and step 6 the route. In between, a `public` app answers 502, so disable it in one release and remove it in a later one. |

After a removal, delete the uptime check. List the app's images with
`docker image ls rewi/my-app` and delete them with `docker image rm`. Keep
the `r_cache` volume, which other apps share.

## Rolling back

A rollback returns one app, or the whole release, to the release you
noted in step 1, `<previous sha>` below. `docker image ls rewi/ckan` lists
the release tags still on the host. The fastest way out is to stop the
app with `deploy/bin/compose.sh stop app-my-app`.

### One app

If the app's previous image is still on the host, start it in place of
the current one:

```sh
docker image ls rewi/my-app       # the tags still here
REWI_IMAGE_TAG=<previous sha> deploy/bin/compose.sh up -d --no-deps --no-build --wait app-my-app
docker ps --filter name=app-my-app --format '{{.Image}}'   # rewi/my-app:<previous sha>
```

The registry, the routes and the docs stay as they are. Anything that
next runs `up` for this service puts the current build back: `make up`,
`make upgrade`, `make restore`, or step 4 for a profiled app.

### The whole release

Check out the previous release and start its own images:

```sh
git checkout <previous sha>
sed -i "s/^REWI_IMAGE_TAG=.*/REWI_IMAGE_TAG=$(git rev-parse --short=12 HEAD)/" deploy/.env
deploy/bin/compose.sh up -d --no-build --wait --remove-orphans
deploy/bin/datastore-permissions.sh
make smoke
```

Then run steps 4 to 8 of the [deploy](#deploying). When the fix is
merged, run `git checkout main` and deploy as usual.

If `up` stops with `pull access denied` and `No such image`, an image of
that release is gone. Run `make up` in place of the `up` line. It rebuilds
the old commit, which is slow, on the current `rewi/r-geo:4.3.3`, so it
does not undo a change in the R base image.

If `up` stops at `--wait` and `make logs SERVICE=ckan` shows
`migration step failed`, the old code cannot read the migrated database.
Restore the backup that `make upgrade` took
([Backups](backups.md#restoring)).

!!! danger
    `make restore` replaces the databases and files. Everything written
    since that backup is lost.

Choose the run from just before the upgrade. It is not the default
`latest` if a nightly backup ran since.

```sh
make backups                   # lists the backup runs
make restore RUN=<run>         # the run from just before the upgrade
```

Then run steps 4 to 8 again.

!!! warning
    `REWI_IMAGE_TAG=<sha> make up` is not a rollback. It rebuilds every
    image from the files checked out now and stores the result under the
    old tag.

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `/apps/my-app/` shows CKAN's 404 page | The proxy has no route for the app | Run steps 5 and 6, even if step 5 printed nothing. |
| `/apps/my-app/` answers `No such app.` | CKAN reads an old `registry.yaml` or skipped the entry as invalid. Expected after a disable or removal until step 6. | Run step 5. If CKAN's copy is current, run step 6, and otherwise recreate `ckan`. Look for `Skipping app registry entry` in `deploy/bin/compose.sh logs --tail=500 ckan`. |
| Every non-public app answers `No such app.` | `registry.yaml` does not parse | Fix the file in a pull request. `gen_caddy.py --check` exits 2 on it. |
| 502 at `/apps/my-app/` | The container is not started or not healthy, the `upstream` is wrong, or the app is not on the `web` network | Run `make ps` and `make logs SERVICE=app-my-app`. Start a profiled app with step 4. |
| `pull access denied for rewi/...` | Compose looked for a missing image on Docker Hub | Nothing, if a build follows. If `up` stops with `Error response from daemon: pull access denied`, the service needs a `build:` section. |
| An R build cannot resolve `rewi/r-geo:4.3.3` | The base image is missing, the build used `--pull`, or the builder is not `default` | Run `make r-geo` and `docker buildx use default`. Never build R images with `--pull`. |
| The card shows the grey placeholder | The running CKAN image predates the thumbnail, or the file name differs | Check `/rewi-apps/thumbnails/<file>`. |
| **How to use it** answers 404 | `site/` was not rebuilt | Run `make docs`. |
| A hand-run `compose.sh up` starts `rewi/<image>:local` | The tag is not pinned in `deploy/.env` | Pin the tag (step 3). Use `--no-deps` for single services. |
| `docker compose` says `no configuration file provided` | The compose files are in `deploy/` | Use `deploy/bin/compose.sh`. |
| A profiled app is down after `make restore` or `make down` | The `up` that follows starts only services without a profile | Start it with step 4. |
| The proxy restarts in a loop, and the portal is down | `apps.caddy` or the Caddyfile is invalid | Read `make logs SERVICE=proxy`. Run `git checkout <previous sha>`, then `deploy/bin/compose.sh up -d --no-deps --force-recreate --wait proxy`. Then finish [the rollback](#the-whole-release). |

### Recovering from a failed upgrade

When a service never turns healthy, `make upgrade` stops at `--wait`. The
rest of the stack already runs the new images, but the DataStore
permissions and the smoke checks did not run. To recover, follow these
steps:

1. Run `make ps`. If the unhealthy service is not the app,
   [roll back the whole release](#the-whole-release).
2. Read `make logs SERVICE=app-my-app`.
3. Put an updated app's previous image back ([One app](#one-app)), or
   stop a new app with `deploy/bin/compose.sh stop app-my-app`.
4. Run `deploy/bin/datastore-permissions.sh`, then `make smoke`.
5. Continue with step 3 of the deploy. For a new app, skip step 6 until
   the fixed app is deployed, or its route would lead to a stopped
   container.
6. Fix or disable the app in a pull request.
