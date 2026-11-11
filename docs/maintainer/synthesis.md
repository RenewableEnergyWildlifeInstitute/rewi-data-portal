# Portal pages and Synthesis

The portal's own pages, **About and Portal FAQ**, **Data sharing tiers**
and the Synthesis topics, are ckanext-pages pages that sysadmins edit in
the portal. This page covers the FAQ and Synthesis.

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

The page's shipped text is `theme/pages/about.md`. A portal installed
before the FAQ existed keeps its old About page, because the `ckan`
container never overwrites a page. To bring in the FAQ, either paste the
new text into the page's editor, or reset every shipped page with
`rewi-theme ensure-pages --overwrite` (below), which also discards edits
to the tiers and topic pages.

## Synthesis

The header's **Synthesis** menu lists topic pages, such as **Wind and
Wildlife** and **Solar and Biodiversity**, followed by **All articles**.
Each topic page has a short introduction and then lists its articles,
newest first. Each article page links back to its topic and lists the
topic's other articles.

Synthesis uses the ckanext-pages plugin the portal already runs: topics are
pages and articles are blog posts. No other plugin is involved. How it is
built is in [Synthesis (developers)](../developer/synthesis.md).

### Who can write

Only sysadmins can create, edit or delete topic pages and articles. This is
ckanext-pages' own rule. Logged-in users and visitors can read every public
topic and article.

### Writing an article

1. Log in as a sysadmin and open `/blog_edit` (or **All articles**, then
   **Add Article**).
2. Fill in the form:

    | Field | What to enter |
    |---|---|
    | **Title** | The article's headline |
    | **URL** | The address under `/blog/`, for example `bat-curtailment-evidence`. Use lowercase letters, digits and hyphens. |
    | **Publish Date** | Required. Topic pages sort by this date, newest first. A future date does not delay publication. |
    | **Synthesis topic** | The topic page that lists the article. **None** lists it only under **All articles**. An article has one topic. |
    | **Visibility** | **Private** keeps a draft hidden from everyone but sysadmins. **Public** publishes it. |
    | **Content** | The article, in Markdown. Link to the portal's projects, datasets and papers with their full URLs. |

3. Select **Save**.

To move an article to another topic, edit it and change **Synthesis topic**.
**Revisions** on an article shows its last three versions and can restore
one.

### Editing a topic page's introduction

Open the topic page and select **Edit**. Change the title or the text above
the article list and save. The title is also the topic's label in the
Synthesis menu.

The portal created each topic page from `theme/pages/<topic>.md` the first
time the `ckan` container started. It does not overwrite your edits. To
reset every shipped page (About, Data sharing tiers and the topics) to the
text in the repository, run:

```
deploy/bin/compose.sh exec ckan ckan -c /srv/app/ckan.ini rewi-theme ensure-pages --overwrite
```

### Adding, renaming or removing a topic

The topics and their order are the `rewi.theme.synthesis_topics` setting
in `ckan/config/ckan.ini.d/60-theme.ini`: page names separated by spaces.

To add a topic:

1. Add `ckan/extensions/ckanext-rewi_schemas/ckanext/rewi_schemas/theme/pages/<topic>.md`,
   with a `title:` front matter and an introduction. Copy
   `wind-and-wildlife.md`.
2. Add `<topic>` to `rewi.theme.synthesis_topics` where it should appear in
   the menu.
3. Deploy. The `ckan` container creates the page on start, and the menu
   shows it.

A topic in the setting whose page does not exist, or whose page is private,
is left out of the menu.

To remove a topic, take it out of the setting. Its page stays at
`/pages/<topic>` until a sysadmin deletes it. Its articles keep their topic
value but no longer appear on a topic page. Their editor shows
**Synthesis topic** as **None**, so the next save clears the old value.
Move them to another topic first.

Do not rename a topic's page name: articles store it. Change the page's
title instead.

### Limits

- Articles are not in the portal search or the DCAT catalog.
- Each article has one topic.
- Topic pages filter articles in Python on every view. This is fine for
  hundreds of articles.
- The editor is plain Markdown. ckanext-pages can switch to a WYSIWYG editor
  with `ckanext.pages.editor`, but its bundled CKEditor 4 is no longer
  maintained and its output is shown as unsanitised HTML, so the portal
  keeps the default.
