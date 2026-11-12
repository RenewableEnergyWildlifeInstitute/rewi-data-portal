# Portal pages and FAQ

The portal's own pages, **About** (`/pages/about`), **Data sharing
tiers** (`/pages/tiers`) and **Getting started** (`/pages/getting-started`,
the questions shown on the home page), are ckanext-pages pages that
sysadmins edit in the portal.

## Where the pages come from

Each page's starting text is a file in
`ckan/extensions/ckanext-rewi_schemas/ckanext/rewi_schemas/theme/pages/`.
The `ckan` container creates any missing page from its file when it
starts, and never overwrites a page that exists, so edits made in the
portal are kept.

To reset every shipped page to the text in the repository, which discards
edits made in the portal, run:

```
deploy/bin/compose.sh exec ckan ckan -c /srv/app/ckan.ini rewi-theme ensure-pages --overwrite
```

## The Getting started questions

The home page's **Getting started** section shows the questions of the
`getting-started` page, each as a row that opens to show the answer.
About links to it (`/#getting-started`).

To edit them, open `/pages/getting-started` as a sysadmin and select
**Edit**. In the Markdown, each question is a level-3 heading ending in a
question mark, followed by its answer:

```markdown
### How do I download data?

Log in, open the dataset ...
```

Any level-3 heading that ends in `?`, on any page, becomes a collapsible
question. Its answer runs to the next level-2 or level-3 heading. Other
headings stay as they are. If the page is deleted or empty, the home page
leaves the section out.

A portal installed before this change gets the `getting-started` page on
the next start, but keeps its old About page, FAQ and title included. To
drop the questions from About, either paste the text of
`theme/pages/about.md` into the page's editor, or reset the shipped pages
with the command above, which also discards edits to the other pages.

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
