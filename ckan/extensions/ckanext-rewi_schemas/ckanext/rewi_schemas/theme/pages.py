# encoding: utf-8
"""The static pages the header and footer link to (/pages/about,
/pages/tiers and the Synthesis topic pages, theme/synthesis.py), as
ckanext-pages pages (architecture.md section 11).

Their starting text ships with the theme in ``theme/pages/<name>.md`` (a
small front matter with ``title`` and ``order``, then Markdown, which is how
ckanext-pages renders page content). ``ckan rewi-theme ensure-pages``
creates every page that does not exist yet and leaves existing ones alone,
so sysadmins can edit them in the pages admin UI without the next container
start overwriting their changes; ``--overwrite`` resets them to the shipped
text. The ckan service runs it on every start (10-rewi-config.sh), so a
fresh deployment, production included, never links to a missing page.
"""
import logging
import os
import re
from dataclasses import dataclass
from typing import Dict, List, Optional

from markupsafe import Markup

log = logging.getLogger(__name__)

PAGES_DIR = os.path.join(os.path.dirname(__file__), 'pages')
_FRONT_MATTER = re.compile(r'\A---\n(?P<meta>.*?)\n---\n(?P<body>.*)\Z',
                           re.DOTALL)


@dataclass(frozen=True)
class ShippedPage:
    name: str
    title: str
    order: str
    content: str


def parse(name: str, text: str) -> ShippedPage:
    """A shipped page from its file text (front matter + Markdown)."""
    match = _FRONT_MATTER.match(text)
    if not match:
        raise ValueError('{}: missing front matter'.format(name))
    meta: Dict[str, str] = {}
    for line in match.group('meta').splitlines():
        key, sep, value = line.partition(':')
        if sep:
            meta[key.strip()] = value.strip()
    if not meta.get('title'):
        raise ValueError('{}: front matter has no title'.format(name))
    return ShippedPage(name=name, title=meta['title'],
                       order=meta.get('order', ''),
                       content=match.group('body').strip() + '\n')


def shipped_pages(directory: str = PAGES_DIR) -> List[ShippedPage]:
    pages = []
    for filename in sorted(os.listdir(directory)):
        if filename.endswith('.md'):
            with open(os.path.join(directory, filename),
                      encoding='utf-8') as fh:
                pages.append(parse(filename[:-3], fh.read()))
    return pages


def ensure_pages(overwrite: bool = False,
                 pages: Optional[List[ShippedPage]] = None) -> Dict[str, str]:
    """Create the shipped pages that are missing (or reset all of them).

    :returns: ``{page name: 'created' | 'updated' | 'kept'}``
    :raises RuntimeError: when ckanext-pages is not loaded
    """
    from ckan import plugins
    from ckan.plugins import toolkit
    if not plugins.plugin_loaded('pages'):
        raise RuntimeError('the ckanext-pages plugin "pages" is not loaded')
    site_user = toolkit.get_action('get_site_user')({'ignore_auth': True},
                                                    {})
    result = {}
    for page in pages if pages is not None else shipped_pages():
        context = {'user': site_user['name'], 'ignore_auth': True}
        existing = toolkit.get_action('ckanext_pages_show')(
            dict(context), {'page': page.name})
        if existing and not overwrite:
            result[page.name] = 'kept'
            continue
        toolkit.get_action('ckanext_pages_update')(dict(context), {
            'page': page.name, 'name': page.name, 'title': page.title,
            'content': page.content, 'order': page.order,
            'page_type': 'page', 'private': False,
        })
        result[page.name] = 'updated' if existing else 'created'
        log.info('rewi-theme: page /pages/%s %s', page.name,
                 result[page.name])
    return result


#: A level-3 heading whose text ends in "?" and everything after it up to
#: the next level-2 or level-3 heading. Matched in ckanext-pages' sanitised
#: output, which has no attributes on headings.
_QUESTION = re.compile(
    r'<h3>(?P<question>(?:(?!</h3>).)*\?)\s*</h3>(?P<answer>.*?)(?=<h[23][ >]|\Z)',
    re.DOTALL)


def collapse_questions(html: str) -> Markup:
    """Turn each "### Question?" section of a rendered page into a
    collapsible ``<details>`` (the About page's FAQ, or any page).

    ckanext-pages sanitises page Markdown and strips ``<details>``, so the
    sections are wrapped after sanitising. The question and answer are that
    sanitised HTML, unchanged. Without JavaScript the browser still opens
    and closes them.
    """
    return Markup(_QUESTION.sub(
        lambda m: ('<details class="rewi-faq"><summary class="rewi-faq__question">'
                   '{}</summary><div class="rewi-faq__answer">{}</div>'
                   '</details>\n').format(m.group('question').strip(),
                                          m.group('answer').strip()),
        str(html)))
