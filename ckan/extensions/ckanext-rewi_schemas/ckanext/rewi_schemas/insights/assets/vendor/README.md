# Vendored front-end libraries

Architecture.md 10.1: Leaflet and Vega-Lite/vega-embed are vendored and
pinned exactly; nothing is loaded from a CDN. They are served through
CKAN's webassets as the `rewi_insights` library (`../webassets.yml`).

| Library | Version | npm tarball integrity (`dist.integrity`, checked on download, 2026-10-16) | Files kept |
|---|---|---|---|
| Leaflet | 1.9.4 | `sha512-nxS1ynzJOmOlHp+iL3FyWqK89GtNL8U8rvlMOsQdTTssxZwCXh8N2NB3GDQOL+YR3XnWyZAxwQixURb+FA74PA==` | `dist/leaflet.js`, `dist/leaflet.css`, `dist/images/*.png` |
| Vega | 5.33.0 | `sha512-jNAGa7TxLojOpMMMrKMXXBos4K6AaLJbCgGDOw1YEkLRjUkh12pcf65J2lMSdEHjcEK47XXjKiOUVZ8L+MniBA==` | `build/vega.min.js` |
| Vega-Lite | 5.23.0 | `sha512-l4J6+AWE3DIjvovEoHl2LdtCUkfm4zs8Xxx7INwZEAv+XVb6kR6vIN1gt3t2gN2gs/y4DYTs/RPoTeYAuEg6mA==` | `build/vega-lite.min.js` |
| vega-embed | 6.29.0 | `sha512-PmlshTLtLFLgWtF/b23T1OwX53AugJ9RZ3qPE2c01VFAbgt3/GSNI/etzA/GzdrkceXFma+FDHNXUppKuM0U6Q==` | `build/vega-embed.min.js` |

sha256 of the files in this folder:

```
dc71f8a6880bc3ca1bd9fa8dc5f1af48c702dc510b0a78240a07c5feed7ce935  leaflet-1.9.4/leaflet.js
a7837102824184820dfa198d1ebcd109ff6d0ff9a2672a074b9a1b4d147d04c6  leaflet-1.9.4/leaflet.css
6a6c1e9978bd78435dfbb51344d1d536319262e70f2c569ca9764ce5acc203da  vega-5.33.0/vega.min.js
594f554cecafe6b992d51b7c00f4c0e5fc5f92114c7e1a641d2cf150f21cc60d  vega-lite-5.23.0/vega-lite.min.js
dbd49aff8999dfb12983cbcefeefb355ae72af68d7556ddcec12193a0eb46450  vega-embed-6.29.0/vega-embed.min.js
```

Changes from the published files: the trailing `//# sourceMappingURL=...`
comment is removed from each JavaScript file (the maps are not shipped, and
browsers would request them from the webassets URL). Nothing else is
modified. Leaflet's images live in `insights/public/rewi-insights/leaflet/
images/` (served as static files), because webassets moves the CSS away
from the `images/` folder it refers to; `css/insights.css` repoints the
layer-control icons and `js/rewi-insights-common.js` sets
`L.Icon.Default.imagePath`.

Each library's licence is next to it: Leaflet BSD-2-Clause, Vega, Vega-Lite
and vega-embed BSD-3-Clause.

To update: download the tarball from `https://registry.npmjs.org/<name>/-/
<name>-<version>.tgz`, check its sha512 against `npm view <name>@<version>
dist.integrity`, copy the files above into a folder named
`<name>-<version>`, strip the sourceMappingURL comment, update
`../webassets.yml` and this README (versions and sha256), and keep the major
versions (Vega 5, Vega-Lite 5, vega-embed 6) unless the chart specs in
`js/` are updated too.
