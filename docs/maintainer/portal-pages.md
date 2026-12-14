# Home page and FAQ

The portal has no pages of its own that are edited in the browser. The
text it shows about itself lives in the repository and reaches the portal
with a deploy, like code:

- **About the portal** and **Frequently asked questions**, on the home
  page, come from
  `ckan/extensions/ckanext-rewi_schemas/ckanext/rewi_schemas/theme/content/about.md`
  and `faq.md`. The documentation includes the same files as
  [About the portal](../about.md) and
  [Frequently asked questions](../user/faq.md).
- The **Access terms**, which the footer and the **Request access** form
  link to, are the documentation's [Access terms](../access-terms/index.md)
  section, in `docs/access-terms/`.

The header's **About** link goes to the home page's About section
(`rewi.theme.about_url`, `/#about` by default).

## Editing the text

Edit the Markdown file, open a pull request and deploy. The home page and
the documentation change together. In both files:

- Start each section with a `##` heading. The home page shows it one level
  lower, under its own section title.
- Use absolute links, such as `/docs/user/downloading/` or `/search`: the
  same text is served from `/` and from `/docs/`.
- Do not use tables; the portal renders the files without the tables
  extension.

In `faq.md`, every `##` heading is a question that ends in `?`, followed by
its answer:

```markdown
## How do I download data?

Log in, open the dataset ...
```

On the home page each question is a row that opens to show the answer. If
a file is missing or empty, the home page leaves its section out.

## Old addresses

Earlier versions served this text as ckanext-pages pages. Their addresses
redirect permanently: `/pages/about` to `/#about`, `/pages/getting-started`
to `/#faq`, and `/pages/tiers` to `/docs/access-terms/`. A database from
those versions keeps its unused `ckanext_pages` table; it does no harm.

## The rest of the home page

- **Recently published datasets**: the three newest datasets the visitor can
  see, newest first.
- **Contributing Organizations**, right above the footer: the logo of every
  organization with at least one public dataset (its name when it has no
  image), in one row that scrolls on its own and pauses on hover or
  keyboard focus. With reduced motion turned on in the browser, it stays
  still and scrolls by hand. Set an organization's logo with its **Image
  URL** in the organization's settings.
- **Banner image**: `rewi.theme.hero_image_url` in
  `ckan/config/ckan.ini.d/60-theme.ini`.

## Taxon groups

The **Taxa** filter on `/search` groups species by kind of organism or
topic. A record's taxa are sorted into the groups by
`ckan/extensions/ckanext-rewi_schemas/ckanext/rewi_schemas/research/taxon_groups.py`:

- A taxa value that is a group's name, or a topic such as `Vegetation`,
  `Biocrust` or `Microclimate`, goes to that group. Use these values for
  data that is not about one species.
- Any other value goes by its genus, or by a family, order or class named
  in it, looked up in the `RANKS` table.
- A name the table does not know is listed under **Unclassified**.

To file a new species correctly, add its genus (or family) to the right
group in `RANKS`. Then deploy, and rebuild the search index once:

```
deploy/bin/compose.sh exec ckan ckan -c /srv/app/ckan.ini search-index rebuild
```
