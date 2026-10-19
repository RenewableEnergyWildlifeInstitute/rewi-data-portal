# Apps

The portal hosts visualisations and apps in three ways (R29,
architecture.md 10.4):

| Kind | Where it runs | Add one by |
|---|---|---|
| **Insight page** | Inside CKAN, as a Flask blueprint | A plugin implementing `IRewiInsight` |
| **Container app** (Shiny, Dash, Streamlit, static) | Its own container behind Caddy at `/apps/<slug>/` | An entry in `apps/registry.yaml` plus a compose service |
| **Resource view** | Inside a dataset's file page | An `IResourceView` plugin, gated by E8 like every preview |

All three appear on the `/apps` gallery (also `/insights/apps`) and in the
header's **Explore** menu, filtered to what the viewer may open.

![The apps gallery](../assets/screenshots/apps.png){ .screenshot }

## Insight pages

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

`access` only decides who **sees the card**. The page's own view must
enforce access itself, for example with `toolkit.check_access` or a
login check. Read data only from `mart.*` through the `wh_mart` engine
(`ckanext.rewi_schemas.warehouse.db.get_engine('mart')`), and apply the 5/3
rule to anything that is not purely PUBLIC. `rewi_insights` is itself
implemented this way.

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
  files. CI runs `python3 apps/tools/gen_caddy.py --check` (also part of
  `make check-generated`);
- `rewi_apps`, at run time (`rewi.apps.registry =
  /srv/app/apps/registry.yaml`, bind-mounted read-only). It re-reads the
  file when it changes, so gallery cards and auth checks update without a
  restart. An entry that is missing, invalid or disabled **fails closed**:
  its auth check answers 404.

### How a request is authenticated

```mermaid
--8<-- "docs/diagrams/app-forward-auth-sequence.mmd"
```

`GET /rewi/app-auth/<slug>` reads the CKAN session and answers:

| Answer | When | Caddy then |
|---|---|---|
| 200 + `X-Rewi-User-Id`, `X-Rewi-User-Name`, `X-Rewi-Sysadmin` | The viewer meets the entry's `audience`. Anonymous visitors of a `public` app get the headers with empty values, so an app can tell "nobody logged in" from a misconfigured proxy. | Proxies the request, copying those headers |
| 401 | Not logged in, and the audience is not `public` | Redirects to `/user/login?came_from=/apps/<slug>/...` |
| 403 | Logged in, but `org_member` is required and the viewer has no membership | Returns 403 |
| 404 | Unknown, invalid or disabled slug | Returns 404 |

The Caddyfile strips every client-sent `X-Rewi-*` header
(`request_header -X-Rewi-*`) **before** any handler, so an app can trust
those headers only because Caddy alone sets them.

### The app contract

An app must:

1. **serve under `/apps/<slug>/`**, and answer `GET /apps/<slug>/healthz`
   with 200 without a session. That path is proxied without auth, for
   uptime checks;
2. **trust only the Caddy-injected headers** for identity, never a query
   parameter or a cookie of its own;
3. **read the Warehouse only as `wh_app`**: marts, `sim.*`, `covariates.*`
   and the boundary tables. Or use the public CKAN API. `wh_app` cannot read
   fact tables, and the role system enforces that;
4. **link `/rewi/tokens.css`** for the REWI colours and fonts. Shiny apps
   build their `bslib::bs_theme()` from the same tokens;
5. **not publish ports**: the container joins the `web` network, plus `db`
   if it uses `wh_app`, and has a memory limit.

Shiny apps run with plain `shiny::runApp(host = "0.0.0.0", port = 3838)`.
Shiny Server OSS does not pass request headers to the session, so the app
could not see who is logged in.

### Adding one

`apps/_template/` is a working starter: a Shiny app that serves `/healthz`,
reads the identity headers and links the tokens. Its README has the full
procedure:

1. `cp -r apps/_template apps/my-app`, build the app, then
   `renv::snapshot()`;
2. build the image `FROM rewi/r-geo:4.3.3`;
3. add a service to `deploy/compose.yaml` (web network, memory limit, no
   ports);
4. add the registry entry and run `python3 apps/tools/gen_caddy.py`;
5. `docker compose up -d app-my-app`, then reload the proxy:
   `deploy/bin/compose.sh exec proxy caddy reload --config /etc/caddy/Caddyfile`;
6. write a user page under `docs/user/` and point the entry's `docs` at it.

Check it in a private window: an anonymous visit to `/apps/my-app/`
should redirect to the login page, and after logging in the app should say
who you are.

## The shipped apps

| Slug | Image | Audience | Notes |
|---|---|---|---|
| `solar-camtrap-sim` | `rewi/solar-camtrap-sim` (`apps/solar-camtrap-sim/`) | logged_in | The R25 simulator. See [Simulation app](../user/simulation.md). It links its help to `REWI_SIM_DOCS_URL` (default `/docs/user/simulation/`). |
| `covariates` | `rewi/spatcovext` (`apps/spatcovext/inst/app`) | logged_in | **Disabled** by default (`enabled: false`, compose profile `apps-extra`). See [Covariate extractor](../user/covariates.md). |

Both build on the R package **`rewicov`** (`apps/spatcovext`): covariate
extraction (`generate_buffers`, `extract_nlcd_area_covariates`,
`extract_dem_covariates`, `extract_climate_covariates`,
`extract_hydro_area_covariates`, `extract_region_covariates`, ...), plus the
simulation model helpers (`sim_vocabulary`, `sim_predict`,
`sim_extrapolation_flag`, `sim_thresholds`).

The model behind the simulator is fitted offline by `r-batch`:

| Job | When | Role | Reads | Writes |
|---|---|---|---|---|
| `apps/jobs/covariates_refresh.R` | nightly 00:30 UTC | `wh_trainer` | new training deployments and facilities, `apps/jobs/archetypes.csv` | `covariates.site_covariate`, `covariates.cache_index` |
| `apps/jobs/fit_sim_model.R` | Sundays 05:00 UTC | `wh_trainer` | `mart.sim_training_set` | `sim.model_run`, `sim.model_species` (`released` only at 5 studies from 3 owners), the model file on the `models` volume |

Keep `REWI_MIN_STUDIES` / `REWI_MIN_OWNERS` for `r-batch` equal to
`rewi.insights.min_studies` / `min_owners`.
