# Apps

The portal hosts visualisations and apps in three ways ([R29](../requirements.md#r29 "Room for new visualizations and apps")), described
in the architecture's
[App hosting and extensibility](../architecture.md#104-app-hosting-and-extensibility)
section. Deploying an app is a maintainer task:
[Deploying apps](../maintainer/apps.md).

| Kind | Where it runs | Added by |
|---|---|---|
| Insight page | Inside CKAN, as a Flask blueprint | A plugin implementing `IRewiInsight` |
| Container app, such as Shiny, Dash, Streamlit or a static site | Its own container behind Caddy, at `/apps/<slug>/` | An entry in `apps/registry.yaml`, plus a compose service |
| Resource view | Inside a resource's page | An `IResourceView` plugin, gated by E8 like every preview |

Insight pages and container apps appear in the `/apps` gallery, also at
`/insights/apps`, filtered to what the viewer may open. The header's
**Explore** menu lists the insight pages and one **Apps and insights** link
to the gallery.

![The apps gallery](../assets/screenshots/apps.png){ .screenshot }

## Insight pages

A plugin adds insight pages by implementing `IRewiInsight`:

```python
from ckan import plugins
from ckanext.rewi_schemas.apps.interfaces import IRewiInsight


class MyInsightsPlugin(plugins.SingletonPlugin):
    plugins.implements(IRewiInsight)
    plugins.implements(plugins.IBlueprint)

    def rewi_insights(self):
        return [{
            'slug': 'bat-fatalities',              # unique across plugins
            'title': 'Bat fatalities by region',
            'blueprint': 'my_insights.fatalities',  # Flask endpoint (or 'url')
            'access': 'logged_in',                  # public | logged_in | org_member
            'icon': 'chart-bar',
            'description': 'One or two sentences for the gallery card.',
        }]
```

`access` decides only who sees the card. The page's own view must enforce
access, for example with `toolkit.check_access` or a login check. Read
data only from `mart.*`, through the `wh_mart` engine
(`ckanext.rewi_schemas.warehouse.db.get_engine('mart')`). Apply the 5/3
rule, at least 5 studies from 3 owners, to anything that is not purely
PUBLIC. `rewi_insights` itself is built this way.

## Container apps

### The registry

`apps/registry.yaml` lists every container app. Its schema is
`ext/apps/registry.schema.json`:

```yaml
- slug: solar-camtrap-sim          # URL: /apps/solar-camtrap-sim/
  title: Solar facility camera-trap simulator
  description: >-
    ...
  upstream: app-solar-sim:3838     # compose service:port on the "web" network
  audience: logged_in              # public | logged_in | org_member
  db_role: wh_app                  # none | wh_app
  thumbnail: solar-camtrap-sim.svg # ext/apps/public/rewi-apps/thumbnails/
  healthcheck: /healthz            # answers 200 without a session
  docs: docs/user/simulation.md    # a page of this site, or an https URL
  icon: solar-panel                # optional
  enabled: true                    # optional, default true
```

Two things read it:

- `apps/tools/gen_caddy.py` generates `apps/generated/apps.caddy`, which
  the proxy imports. Run it after every registry change, and commit both
  files. CI runs `python3 apps/tools/gen_caddy.py --check`, which is also
  part of `make check-generated`.
- `rewi_apps` reads it at run time from `rewi.apps.registry`, which is
  `/srv/app/apps/registry.yaml`, bind-mounted read-only.

`rewi_apps` re-reads the file when its modification time or size changes.
On a dev stack, an edit made in place therefore updates gallery cards and
auth checks without a restart. A single-file bind mount does not follow a
file that is replaced, as `git pull` and some editors do. The container
then keeps the old copy until it is restarted or recreated. On staging and
production, follow [Deploying apps](../maintainer/apps.md#deploying).

An entry that is missing, invalid or disabled fails closed: its auth check
answers 404.

### How a request is authenticated

For every app that is not `public`, Caddy's `forward_auth` asks CKAN
before it proxies a request:

```mermaid
--8<-- "docs/diagrams/app-forward-auth-sequence.mmd"
```

`GET /rewi/app-auth/<slug>` reads the CKAN session and answers:

| Answer | When | Caddy then |
|---|---|---|
| 200, with `X-Rewi-User-Id`, `X-Rewi-User-Name` and `X-Rewi-Sysadmin` | The viewer meets the entry's `audience`. Sysadmins meet every audience. Caddy calls this endpoint only for non-public apps, so a `public` app receives no identity headers. | Proxies the request, copying those headers |
| 401 | Not logged in, and the audience is not `public` | Redirects to `/user/login?came_from=/apps/<slug>/` |
| 403 | Logged in, but `org_member` is required and the viewer has no membership | Returns 403 |
| 404 | Unknown, invalid or disabled slug | Returns 404 |

The Caddyfile strips every client-sent `X-Rewi-*` header, with
`request_header -X-Rewi-*`, before any handler. An app can trust those
headers only because Caddy alone sets them.

### The app contract

An app must meet these rules:

- It serves under `/apps/<slug>/`. Caddy strips that prefix, so the app
  uses relative URLs for its own assets. The prefix arrives in
  `X-Forwarded-Prefix`.
- It answers `GET /apps/<slug>/healthz` with 200 without a session. That
  path is proxied without auth, for uptime checks.
- It trusts only the Caddy-injected headers for identity, never a query
  parameter or a cookie of its own.
- It reads the Warehouse only as `wh_app`, which covers the marts,
  `sim.*`, `covariates.*` and the boundary tables, or it uses the public
  CKAN API. The role system stops `wh_app` from reading fact tables.
- It links `/rewi/tokens.css` for the REWI colours and fonts. Shiny apps
  build their `bslib::bs_theme()` from the same tokens.
- It publishes no ports. The container joins the `web` network, plus `db`
  if it uses `wh_app`, and has a memory limit.

Shiny apps run with plain `shiny::runApp(host = "0.0.0.0", port = 3838)`.
Shiny Server OSS does not pass request headers to the session, so the app
could not see who is logged in.

### Adding a container app

`apps/_template/` is a working starter: a Shiny app that serves `/healthz`,
reads the identity headers and links the tokens. Its README has the
details. To add an app on your dev stack:

1. Copy the template: `cp -r apps/_template apps/my-app`.
2. Build the app, then run `renv::snapshot()`.
3. Build the image `FROM rewi/r-geo:4.3.3`.
4. Add a service to `deploy/compose.yaml`, on the `web` network, with a
   memory limit and no ports.
5. Add the registry entry, and run `python3 apps/tools/gen_caddy.py`.
6. Start the app, then reload the proxy:

    ```sh
    REWI_ENV=dev deploy/bin/compose.sh up -d --build app-my-app
    REWI_ENV=dev deploy/bin/compose.sh exec proxy caddy reload --config /etc/caddy/Caddyfile
    ```

    The reload works on dev because `gen_caddy.py` rewrites `apps.caddy`
    in place. On a server it does not, as
    [Deploying apps](../maintainer/apps.md#deploying) explains.

7. Write a user page under `docs/user/`, and point the entry's `docs` at
   it.
8. Before you ask for a review, go through
   [Before merging](../maintainer/apps.md#before-merging): the service in
   `R_IMAGES`, the infra test lists, `restore.sh`'s `writers`,
   `deploy/.env.example`, the thumbnail and the lists of services. CI
   fails without the test lists, and never builds an image that is
   missing from `R_IMAGES`.

Check it in a private window. An anonymous visit to `/apps/my-app/`
redirects to the login page, and after you log in the app says who you
are.

A maintainer then puts the app on staging and production, as described
in [Deploying apps](../maintainer/apps.md).

## The shipped apps

| Slug | Image | Audience | Notes |
|---|---|---|---|
| `solar-camtrap-sim` | `rewi/solar-camtrap-sim`, from `apps/solar-camtrap-sim/` | `logged_in` | The [R25](../requirements.md#r25 "Dashboards and a simulation app for signed-in users") simulator. See [Simulation app](../user/simulation.md). Its help links to `REWI_SIM_DOCS_URL`, by default `/docs/user/simulation/`. |
| `covariates` | `rewi/spatcovext`, from `apps/spatcovext/inst/app` | `logged_in` | Disabled by default, with `enabled: false` and the compose profile `apps-extra`. See [Covariate extractor](../user/covariates.md). |

Both build on the R package `rewicov`, in `apps/spatcovext`. It holds
the covariate extraction functions, such as `generate_buffers`,
`extract_nlcd_area_covariates`, `extract_dem_covariates`,
`extract_climate_covariates`, `extract_hydro_area_covariates` and
`extract_region_covariates`, and the simulation model helpers
`sim_vocabulary`, `sim_predict`, `sim_extrapolation_flag` and
`sim_thresholds`.

The `r-batch` service fits the simulator's model offline:

| Job | When | Role | Reads | Writes |
|---|---|---|---|---|
| `apps/jobs/covariates_refresh.R` | Nightly, 00:30 UTC | `wh_trainer` | New training deployments and facilities, `apps/jobs/archetypes.csv` | `covariates.site_covariate`, `covariates.cache_index` |
| `apps/jobs/fit_sim_model.R` | Sundays, 05:00 UTC | `wh_trainer` | `mart.sim_training_set` | `sim.model_run`, `sim.model_species`, the model file on the `models` volume |

`fit_sim_model.R` releases a species only when its detections come from at
least `REWI_MIN_STUDIES` studies of `REWI_MIN_OWNERS` owners, 5 and 3 by
default. Keep these `r-batch` variables equal to
`rewi.insights.min_studies` and `rewi.insights.min_owners`.
