"""Synthesis: topic pages that collect blog posts (architecture.md section 11).

Built on ckanext-pages, with no extra plugin. A topic is an ordinary page
(``/pages/<name>``, seeded from ``theme/pages/<name>.md`` like About); a
post is a ckanext-pages blog post (``/blog/<name>``) whose ``rewi_topic``
extra names the topic. The topics and their order come from
``rewi.theme.synthesis_topics``. ckanext-pages cannot filter on extras, so
:func:`filter_posts` does it in Python, which is fine for hundreds of posts.
"""
import logging
from typing import Any, Dict, List

import ckan.plugins.toolkit as tk

log = logging.getLogger(__name__)

#: The blog post extra holding its topic's page name.
TOPIC_FIELD = 'rewi_topic'
TOPICS_KEY = 'rewi.theme.synthesis_topics'


def configured_topics() -> List[str]:
    # aslist: a list once declared, but a plain string when set at runtime.
    return [name for name in tk.aslist(tk.config.get(TOPICS_KEY) or [])
            if name]


def topic_validator(value):
    """A post's topic is empty (no topic) or a configured topic."""
    if value and value not in configured_topics():
        raise tk.Invalid(tk._('Not a Synthesis topic: {}').format(value))
    return value


def filter_posts(posts: List[Dict[str, Any]], topic: str,
                 limit: int = 0) -> List[Dict[str, Any]]:
    """The blog posts tagged ``topic``, in the order given (newest first
    when listed with ``order_publish_date``)."""
    out = [p for p in posts if p.get('page_type') == 'blog'
           and p.get(TOPIC_FIELD) == topic]
    return out[:limit] if limit else out


def _context():
    return {'user': tk.g.user if getattr(tk.g, 'user', None) else ''}


def topics() -> List[Dict[str, str]]:
    """``[{'name', 'title', 'url'}]`` for each configured topic whose page
    exists and the current user may see (a private draft stays out)."""
    out = []
    for name in configured_topics():
        try:
            page = tk.get_action('ckanext_pages_show')(_context(),
                                                       {'page': name})
        except Exception:  # noqa: BLE001 - pages not loaded, or no access
            page = None
        if not page or (page.get('private') and not tk.h.check_access(
                'ckanext_pages_update')):
            continue
        out.append({'name': name, 'title': page['title'],
                    'url': tk.h.url_for('pages.show', page=name)})
    return out


def posts(topic: str, limit: int = 0) -> List[Dict[str, Any]]:
    """Public blog posts tagged ``topic``, newest first."""
    try:
        listed = tk.get_action('ckanext_pages_list')(_context(), {
            'page_type': 'blog', 'private': False,
            'order_publish_date': True})
    except Exception:  # noqa: BLE001 - a topic page must still render
        log.exception('ckanext_pages_list failed for topic %s', topic)
        return []
    return filter_posts(listed or [], topic, limit)
