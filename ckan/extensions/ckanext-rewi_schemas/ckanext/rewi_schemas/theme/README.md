# rewi_theme

rewi.org look and feel for the REWI Wildlife Data Portal (R7). It also puts the
public statistics cards on the home page (R24). The design is in
`docs/architecture.md` section 11.

Enable it as the **first** entry in `ckan.plugins`. Its templates then take
precedence, and each one calls `super()`, so the other plugins' blocks still
render.

## What is here

| Path | Purpose |
|---|---|
| `plugin.py` | `RewiThemePlugin`: template, public and webassets dirs, config declarations, helpers |
| `helpers.py` | `rewi_tier_badge`, `rewi_type_badge`, `rewi_package_badges`, `rewi_nav_items`, `rewi_home_stat_cards`, `rewi_theme_settings` |
| `badges.py`, `nav.py`, `stats.py`, `contrast.py` | Pure logic behind the helpers and the contrast test |
| `texts.py`, `content/` | The home page's About the portal text, an introduction and the frequently asked questions (`content/about.md`), which the documentation includes too |
| `views.py` | Permanent redirects from the retired `/pages/about`, `/pages/tiers` and `/pages/getting-started` |
| `assets/css/tokens.css` | Design tokens (source of truth) and the Barlow `@font-face` rules |
| `public/rewi/tokens.css` | A byte-for-byte copy served at `/rewi/tokens.css` for hosted apps. A test fails if the two copies differ |
| `assets/css/rewi.css` | Bootstrap 5 mapping, component styles and the local layout tokens (below) |
| `assets/js/rewi.js` | Mobile menu (the page behind it is inert, so focus stays in the menu; an outside click closes it), slide-down search, the click-to-open Explore and account dropdowns (shared disclosure code, Escape closes one layer at a time; Tab out closes them on desktop only, where they hang over the page), transparent home header, a fit check that gives the nav a second row when translated labels do not fit the one-row desktop bar (`.site-header--wrap`), and a tab stop for CKAN's htmx Follow button |
| `public/fonts/` | Barlow and Barlow Condensed 300/700 latin woff2 (SIL OFL 1.1, see `LICENSE`), from @fontsource 5.1.0 |
| `templates/` | `base.html`, `header.html`, `footer.html`, `home/index.html`, `snippets/package_item.html`, `package/read.html`, `package/resource_read.html`, `user/login.html`, `user/logout.html`, `user/snippets/login_form.html`, `user/edit.html`, `user/dashboard.html`, `user/read_base.html`, `admin/base.html`, `organization/confirm_delete.html`, `group/confirm_delete.html` (Cancel is a link: CKAN's submitted the delete form) |

The theme does **not** override `organization/members.html` or
`member_new.html`. Those belong to `rewi_access`.

`rewi.css` also declares some tokens of its own on `:root`: the header
heights, `--rewi-danger` and these layout tokens. They are not in
`tokens.css`, so they are not part of the `/rewi/tokens.css` contract that
apps link:

- `--rewi-container-max` (1200px) and `--rewi-gutter` (15px up to 1000px,
  25px from 1024px, fluid in between) set the one content column shared by
  the header, Bootstrap's `.container`, the home bands and the footer
  bands, so their left edges line up at every width;
- `--rewi-nav-pad-x` is the desktop nav item padding, capped at 1rem so
  the logged-in bar fits one row at 1024px in English, with no seeded name
  cut even beside a classic (non-overlay) scrollbar (longer translated
  labels get the second row described in the `rewi.js` row);
- `--rewi-header-scrim` is the navy gradient behind the transparent home
  header, which keeps its white text and focus ring readable over the
  photo.

## Helpers other components can use

- `h.rewi_tier_badge(tier)` returns Markup for `public`, `meta_only` or
  `private`. Any other value returns empty Markup.
- `h.rewi_type_badge(dataset_type, package_type=None, validation_status=None)`
  returns Markup for the DATASET, PROJECT or PAPER badge. For datasets it adds
  one more badge when needed:
  - UNVALIDATED when `rewi_package_type == 'unvalidated'` or the status is
    `unvalidated`;
  - VALIDATING when the status is `pending`;
  - VALIDATION FAILED when the status is `failure`.
- `h.rewi_package_badges(pkg)` returns all of the above for a package dict.
  It reads the REWI fields at the top level (scheming) or from `extras`.
  A non-private record with no `rewi_access_tier` gets no tier badge,
  because the schema default is Restricted Access.
- `h.rewi_home_stat_cards()` builds the home cards from `h.rewi_public_stats()`
  (component insights), or from the `rewi_stats_public` action when only
  the action is registered. With neither, or on error, the cards are hidden.
- Badges carry `data-testid="badge-tier"`, `badge-type` or `badge-validation`
  for the e2e suite. The header, footer and search elements carry
  `site-header`, `site-footer`, `site-search` and `home-search`. The
  logged-in account dropdown carries `account-menu`, and its "Logged in:
  NAME" button `account-menu-toggle`. The home page's "More statistics and
  maps" button carries `home-stats-more`.

## Configuration (`ckan/config/ckan.ini.d/60-theme.ini`)

| Key | Default | Meaning |
|---|---|---|
| `rewi.theme.typekit_enabled` | `false` | Load REWI's Typekit kit (URW Form). Turn it on only after REWI adds the portal domain to the kit |
| `rewi.theme.typekit_kit` | `ojg7ehg` | Kit id |
| `rewi.theme.about_url` | `/#about` | About link, the home page's About the portal block |
| `rewi.theme.contact_url` | `https://rewi.org/contact-us/` | Footer Contact link |
| `rewi.theme.hero_image_url` | rewi.org prairie-chicken photo | Home hero background |

`ckan.site_logo` is used for the header logo. It defaults to the rewi.org
SVG.

## Hosted apps: tokens and Shiny `bslib` values

Apps link the tokens and use the custom properties:

```html
<link rel="stylesheet" href="/rewi/tokens.css">
```

`/rewi/tokens.css` also declares the Barlow `@font-face` rules. The rules use
absolute `/fonts/...` URLs, which are served by CKAN on the same origin as the
apps.

For Shiny (component `simapp`), build the theme from the same values:

```r
rewi_theme <- bslib::bs_theme(
  version      = 5,
  primary      = "#dd7527",  # --rewi-orange (fills; white labels must be >= 18.66px bold)
  secondary    = "#425563",  # --rewi-slate-alt
  fg           = "#32394e",  # --rewi-navy-text
  bg           = "#ffffff",
  info         = "#1565c0",  # --rewi-focus
  base_font    = bslib::font_collection("Barlow", "Helvetica Neue", "Arial", "sans-serif"),
  heading_font = bslib::font_collection("Barlow", "Helvetica Neue", "Arial", "sans-serif"),
  "font-weight-base"     = 300,
  "headings-font-weight" = 300,
  "border-radius"        = "0",
  "border-radius-sm"     = "0",
  "border-radius-lg"     = "0",
  "link-color"           = "#a95510",  # --rewi-orange-text (5.26:1 on white)
  "input-bg"             = "#f7f8f8",  # --rewi-off-white
  "input-focus-border-color" = "#1565c0",
  "navbar-bg"            = "#f7f8f8"
)
```

Contrast rules from section 11 still apply inside apps:
- Small text and links use `#a95510`, never `#dd7527`.
- Small buttons fill with `#a95510`.
- Charts that need a categorical palette start with navy `#33394c`, orange
  `#dd7527` and slate `#425563`.

## Verifying

- Unit tests: `pytest ckanext/rewi_schemas/tests/theme`. These cover badges,
  nav, stats, the contrast ratios computed from `tokens.css`, and asset
  integrity.
- The rendering tests in the same folder need a CKAN test config:
  `pytest --ckan-ini=test.ini`.
- Visual check: run the dev compose stack and compare with rewi.org at 375 px
  and 1440 px wide.
