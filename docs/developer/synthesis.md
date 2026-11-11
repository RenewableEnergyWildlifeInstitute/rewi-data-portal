# Synthesis

The Synthesis menu, topic pages and articles are built on ckanext-pages,
which the portal already runs for About and Data sharing tiers. Writing and
managing articles is in
[Portal pages and Synthesis](../maintainer/synthesis.md#synthesis).

## Why ckanext-pages

The requirement was topic pages that collect blog posts, with as little
custom code as possible. The installed ckanext-pages already has a blog
(`/blog`, `/blog/<post>`, `/blog_edit`) with revisions, sysadmin-only
editing and sanitised Markdown. It has no categories, but its documented
`IPagesSchema` interface lets a plugin add fields, which ckanext-pages
stores in the page's `extras`. One added field is enough to tag a post
with a topic.

Alternatives considered:

| Option | Why not |
|---|---|
| A scheming `article` package type | Articles would enter Solr, the DCAT catalog, the access tiers and the insights counts, each of which special-cases package types. More code and upgrade surface. |
| ckanext-showcase | A new plugin for showcasing datasets, not for writing articles. |
| CKAN groups as topics, with `ckanext.pages.group = true` | Posts sort by creation date, not publish date, sit in the dataset-oriented group layout, and the portal already moved projects off CKAN groups because of their limits ([architecture](../architecture.md#71-decision-projects-and-papers-are-scheming-dataset-types)). |

## Content model

| Thing | ckanext-pages object | URL |
|---|---|---|
| Topic | A page (`page_type` `page`), seeded from `theme/pages/<topic>.md` | `/pages/<topic>` |
| Article | A blog post (`page_type` `blog`) whose `rewi_topic` extra is the topic's page name | `/blog/<post>` |
| All articles | ckanext-pages' own blog index | `/blog` |

`rewi.theme.synthesis_topics` (`60-theme.ini`) lists the topic page names
in menu order.

## Code

Everything is in the theme component,
`ckan/extensions/ckanext-rewi_schemas/ckanext/rewi_schemas/theme/`:

| File | Role |
|---|---|
| `synthesis.py` | The topic list, the `rewi_topic` validator and the post filter. `topics()` and `posts()` are template helpers (`rewi_synthesis_topics`, `rewi_synthesis_posts`). |
| `plugin.py` | Declares `rewi.theme.synthesis_topics` and implements `IPagesSchema` to add `rewi_topic` to the pages schema. The import is guarded so the theme still loads without ckanext-pages. |
| `nav.py` | `build_nav_items(synthesis=...)` adds the Synthesis dropdown: one entry per topic, then **All articles**. The header renders it like Explore; `header.html` and `rewi.js` needed no change. |
| `templates/ckanext_pages/base_form.html` | Adds the **Synthesis topic** select to the blog form only (`type == 'blog'`), in ckanext-pages' empty `extra_pages_form` block. |
| `templates/ckanext_pages/page.html` | On a topic page, a "Synthesis / topic" breadcrumb and the topic's public posts, newest first, under the page text. |
| `templates/ckanext_pages/blog.html` | On an article, a "Synthesis / topic / article" breadcrumb and a "More in topic" sidebar instead of ckanext-pages' all-posts box. |
| `pages/<topic>.md` | The topics' starting text, created by `ckan rewi-theme ensure-pages` (`pages.py`). |

`posts()` calls `ckanext_pages_list` with `page_type='blog'`,
`private=False` and `order_publish_date=True`, then keeps the posts whose
`rewi_topic` matches. ckanext-pages cannot filter on extras itself.

## Tests

- `tests/theme/test_synthesis.py`: the filter, the validator and the nav
  dropdown, in plain Python.
- `tests/theme/test_pages.py`, class `TestSynthesis`: with ckanext-pages
  loaded, a topic page lists only its public posts, newest first; an
  article links back to its topic; an unknown topic is rejected; the
  header lists the topics.

## Upgrade contact points

ckanext-pages is pinned to a git commit (`ckan/requirements-ext.txt`).
When it is bumped, check that these still exist:

- `IPagesSchema.update_pages_schema` and the `extras` handling in
  `actions.py` (`_pages_update`, `_pages_list`) and `db.table_dictize`;
- the `extra_pages_form` block and the `type` variable in
  `ckanext_pages/base_form.html`;
- the `ckanext_pages_content` and `secondary_content` blocks in
  `ckanext_pages/page.html` and `blog.html`;
- the `pages.blog_index` and `pages.blog_show` endpoints.

`tests/theme/test_pages.py` fails if any of these break.
