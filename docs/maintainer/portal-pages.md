# Portal pages and FAQ

The portal's own pages, **About and Portal FAQ** (`/pages/about`) and
**Data sharing tiers** (`/pages/tiers`), are ckanext-pages pages that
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

## The About and Portal FAQ page

The header's **About and Portal FAQ** link opens `/pages/about`. Its
**Frequently asked questions** section shows each question as a row that
opens to show the answer.

To edit it, open the page as a sysadmin and select **Edit**. In the
Markdown, each question is a level-3 heading ending in a question mark,
followed by its answer:

```markdown
### How do I download data?

Log in, open the dataset ...
```

Any level-3 heading that ends in `?`, on any page, becomes a collapsible
question. Its answer runs to the next level-2 or level-3 heading. Other
headings stay as they are.

A portal installed before the FAQ existed keeps its old About page. To
bring in the FAQ, either paste the text of `theme/pages/about.md` into the
page's editor, or reset the shipped pages with the command above, which
also discards edits to the tiers page.
