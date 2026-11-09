# REWI app template

A minimal Shiny app that follows the portal's app contract. Copy it to start a
new container app (R29, architecture.md section 10.4).

## Files

| File | Purpose |
|---|---|
| `app.R` | The app. It serves `/healthz`, reads the identity headers and links `/rewi/tokens.css`. |
| `renv.lock` | Exact R package versions. It is restored into the image at build time. |
| `Dockerfile` | `FROM rewi/r-geo:4.3.3`. It runs `renv::restore()`, then plain `shiny::runApp` on port 3838. |

## Adding an app

1. **Copy the template.**
   ```sh
   cp -r apps/_template apps/my-app
   ```
   Build the app in `apps/my-app/app.R`. Then refresh the lockfile so the
   image installs exactly what you used. Inside the base image, or with R
   4.3.3 locally, run:
   ```r
   renv::snapshot(project = "apps/my-app", type = "implicit")
   ```
2. **Build the images.** Build the base image first if you don't have it.
   ```sh
   docker build -t rewi/r-geo:4.3.3 apps/r-geo
   docker build -t rewi/my-app apps/my-app
   ```
3. **Add a service** to `deploy/compose.yaml`. Put it on the `web` network, and
   on the `db` network too if it uses `wh_app`. Give it a memory limit, and do
   not publish any ports.
4. **Register the app** in `apps/registry.yaml`:
   ```yaml
   - slug: my-app
     title: My app
     description: One or two sentences for the gallery card.
     upstream: app-my-app:3838      # compose service name : port
     audience: logged_in            # public | logged_in | org_member
     db_role: none                  # none | wh_app
     thumbnail: my-app.svg          # in ckanext/rewi_schemas/apps/public/rewi-apps/thumbnails/
     healthcheck: /healthz
     docs: docs/user/my-app.md
   ```
5. **Regenerate the proxy routes** and commit them with the registry:
   ```sh
   python3 apps/tools/gen_caddy.py
   ```
   CI runs `python3 apps/tools/gen_caddy.py --check` and fails if
   `apps/generated/apps.caddy` is stale.
6. **Try it on your dev stack.** Run
   `REWI_ENV=dev deploy/bin/compose.sh up -d --build app-my-app`, then
   reload the proxy with
   `REWI_ENV=dev deploy/bin/compose.sh exec proxy caddy reload --config /etc/caddy/Caddyfile`.
   On dev, `gen_caddy.py` and your editor change the mounted files in
   place, so the reload and CKAN see them without a restart. Staging and
   production are different: a maintainer deploys the app as described in
   `docs/maintainer/apps.md`, and its "Before merging" checklist lists
   what the pull request must contain.

**Check it.** Open `/apps/my-app/` in a private window. An anonymous visitor
should be redirected to `/user/login?came_from=/apps/my-app/`. After logging
in, the app should load and say who you are. `/apps/my-app/healthz` answers
`ok` without logging in.

## The app contract

- **Serve under `/apps/<slug>/`.** Caddy strips the prefix, so the app sees
  requests at `/`. Use **relative** URLs for the app's own assets and
  endpoints (`img/logo.png`, not `/img/logo.png`). The original prefix
  arrives in `X-Forwarded-Prefix` if you need it.
- **Trust only the Caddy-injected identity headers.** Caddy deletes any
  `X-Rewi-*` header the browser sends. On non-public apps, it asks CKAN
  (`GET /rewi/app-auth/<slug>`) before every request and copies these headers
  from CKAN's answer:

  | Header | In Shiny | Value |
  |---|---|---|
  | `X-Rewi-User-Id` | `session$request$HTTP_X_REWI_USER_ID` | CKAN user id |
  | `X-Rewi-User-Name` | `session$request$HTTP_X_REWI_USER_NAME` | CKAN user name |
  | `X-Rewi-Sysadmin` | `session$request$HTTP_X_REWI_SYSADMIN` | `true` or `false` |

  Public apps receive no identity. Treat an empty or missing header as
  anonymous.
- **Run with plain `shiny::runApp`, not Shiny Server OSS.** Shiny Server does
  not pass request headers through to `session$request`.
- **Answer `GET /healthz` with 200** without a session, a database or network
  calls. Caddy proxies that one path without authentication, for uptime
  monitoring.
- **Data access.** Read the Wildlife Evidence Warehouse only as `wh_app`,
  which covers `mart.*` aggregates, `sim.*` and `covariates.*`. Otherwise use
  the public CKAN API (`/api/3/action/...`). Apps never read fact tables or
  row-level data, because only aggregates of public and opted-in data are
  safe to show (architecture.md sections 1.4 and 10.2).
- **Styling.** Link `/rewi/tokens.css` (an absolute path, because CKAN serves
  it) and use its `--rewi-*` custom properties. Shiny apps can also build a
  `bslib::bs_theme()` from the same values (see the theme README).
- **Audiences.** `audience` in the registry controls who gets through:

  | `audience` | Anonymous | Logged in, no organization | Organization member | Sysadmin |
  |---|---|---|---|---|
  | `public` | yes | yes | yes | yes |
  | `logged_in` | redirected to login | yes | yes | yes |
  | `org_member` | redirected to login | 403 | yes | yes |

- **Run as the unprivileged `rewi` user** (uid 10001, from the base image).
  Write only to `/cache` (the `r_cache` volume) or `/tmp`.
