# encoding: utf-8
"""Builds the cards on the ``/apps`` gallery from both kinds of app.

Container apps come from apps/registry.yaml; insight pages come from plugins
implementing IRewiInsight. Both are reduced to one card shape so the template
does not care where an entry came from, and both are filtered through the same
``auth.allowed`` rule the forward_auth endpoint uses, so a card is shown
exactly when following it would succeed.

Like auth.py this module is free of Flask/CKAN imports; the plugin passes in
``url_for`` and the requester.
"""
import logging
import os
import posixpath

from ckanext.rewi_schemas.apps import auth
from ckanext.rewi_schemas.apps.registry import AUDIENCES

log = logging.getLogger(__name__)

#: Public directory registered by the plugin; thumbnails are served from
#: /rewi-apps/thumbnails/<file>. Not /apps/..., which Caddy owns per slug.
PUBLIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'public')
THUMBNAIL_URL_PREFIX = '/rewi-apps/thumbnails/'
PLACEHOLDER_THUMBNAIL = THUMBNAIL_URL_PREFIX + 'placeholder.svg'

#: Where MkDocs is served by Caddy (architecture.md section 14).
DOCS_URL_PREFIX = '/docs/'


def app_url(slug):
    """Trailing slash matters: Shiny emits relative asset URLs."""
    return '/apps/{}/'.format(slug)


def docs_url(docs):
    """Map a registry ``docs`` value to the URL MkDocs serves it at.

    MkDocs builds ``docs/user/simulation.md`` as ``/docs/user/simulation/``
    and ``docs/user/index.md`` as ``/docs/user/`` (use_directory_urls).
    """
    if not docs:
        return None
    if docs.startswith('https://'):
        return docs
    page = docs[len('docs/'):] if docs.startswith('docs/') else docs
    page = posixpath.normpath(page)
    if page.startswith('..'):
        return None
    stem = page[:-len('.md')] if page.endswith('.md') else page
    if stem == 'index':
        return DOCS_URL_PREFIX
    if stem.endswith('/index'):
        stem = stem[:-len('/index')]
    return '{}{}/'.format(DOCS_URL_PREFIX, stem)


def thumbnail_url(thumbnail):
    """URL for a registry thumbnail, falling back to a neutral placeholder.

    A missing file is a placeholder rather than a broken image, so adding an
    app does not *require* artwork on day one.
    """
    if not thumbnail:
        return PLACEHOLDER_THUMBNAIL
    if thumbnail.startswith('https://'):
        return thumbnail
    name = os.path.basename(thumbnail)
    path = os.path.join(PUBLIC_DIR, 'rewi-apps', 'thumbnails', name)
    if name != thumbnail or not os.path.isfile(path):
        log.debug('App thumbnail %s not found; using placeholder', thumbnail)
        return PLACEHOLDER_THUMBNAIL
    return THUMBNAIL_URL_PREFIX + name


def container_card(app):
    return {
        'kind': 'container',
        'slug': app['slug'],
        'title': app['title'],
        'description': app['description'],
        'url': app_url(app['slug']),
        'audience': app['audience'],
        'icon': app.get('icon') or 'cube',
        'thumbnail_url': thumbnail_url(app.get('thumbnail')),
        'docs_url': docs_url(app.get('docs')),
    }


def _is_safe_url(url):
    """A site-relative path or an https URL; never ``//host`` or ``javascript:``.

    The theme's Explore menu accepts the same explicit ``url`` key, so an
    insight can point at a page that is not a Flask endpoint (e.g. /docs/...).
    """
    if not isinstance(url, str):
        return False
    if url.startswith('/') and not url.startswith('//'):
        return True
    return url.startswith('https://')


def normalise_insight(entry, source='IRewiInsight'):
    """Validate one IRewiInsight entry; return a cleaned dict or None.

    A malformed entry from one plugin is logged and skipped rather than
    raised, so it cannot take the gallery (and the nav) down with it.
    """
    if not isinstance(entry, dict):
        log.error('%s returned a non-dict insight entry: %r', source, entry)
        return None
    endpoint = entry.get('blueprint') or entry.get('endpoint')
    url = entry.get('url')
    if url and not _is_safe_url(url):
        log.error('%s insight %r has an unsafe url %r; hiding it', source,
                  entry.get('slug'), url)
        return None
    missing = [k for k, v in (('slug', entry.get('slug')),
                              ('title', entry.get('title')),
                              ('blueprint', endpoint or url)) if not v]
    if missing:
        log.error('%s insight entry %r is missing %s', source,
                  entry.get('slug'), ', '.join(missing))
        return None
    access = entry.get('access') or 'public'
    if access not in AUDIENCES:
        log.error('%s insight %r has unknown access %r; hiding it', source,
                  entry['slug'], access)
        return None
    return {
        'kind': 'insight',
        'slug': entry['slug'],
        'title': entry['title'],
        'description': entry.get('description') or '',
        'endpoint': endpoint,
        'url': url or None,
        'audience': access,
        'icon': entry.get('icon') or 'chart-simple',
        'thumbnail_url': None,
        'docs_url': None,
    }


def insight_cards(providers, url_for):
    """Collect insight cards from ``[(plugin_name, plugin), ...]``.

    ``url_for(endpoint)`` resolves the page URL (an endpoint wins over an
    explicit ``url``); an endpoint that does not resolve (its blueprint is not
    registered) is skipped, not shown broken.
    First slug wins on duplicates, in plugin order.
    """
    cards, seen = [], set()
    for name, plugin in providers:
        try:
            entries = plugin.rewi_insights() or []
        except Exception:  # one broken plugin must not break the gallery
            log.exception('IRewiInsight plugin %s failed', name)
            continue
        for entry in entries:
            card = normalise_insight(entry, source=name)
            if card is None:
                continue
            if card['slug'] in seen:
                log.warning('Duplicate insight slug %r from %s ignored',
                            card['slug'], name)
                continue
            try:
                if card['endpoint']:
                    card['url'] = url_for(card['endpoint'])
            except Exception as exc:
                log.warning('Insight %r endpoint %r does not resolve: %s',
                            card['slug'], card['endpoint'], exc)
                continue
            seen.add(card['slug'])
            cards.append(card)
    return cards


def visible(cards, requester):
    """(cards the requester may use, number hidden from them)."""
    shown = [c for c in cards if auth.allowed(c['audience'], requester)]
    return shown, len(cards) - len(shown)
