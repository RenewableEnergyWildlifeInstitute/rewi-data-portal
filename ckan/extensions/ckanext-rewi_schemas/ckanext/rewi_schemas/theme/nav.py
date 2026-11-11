"""Main navigation model for the REWI header (architecture.md section 11).

The header shows: Search (a dropdown of Projects, Datasets and Papers),
Explore, Synthesis (topic pages, then all blog posts), About and Portal FAQ
and Contribute data. Explore is a dropdown of the insight pages (from ``rewi_insight_list()``,
component ``insights``, when that plugin is loaded) followed by the app
gallery at ``/apps`` (component ``apps-platform``).

The model is built here as plain dicts, with the URL builder injected, so the
ordering, active-state and access rules are unit-testable without a Flask
request. ``helpers.rewi_nav_items`` supplies CKAN's ``url_for`` and request
path.
"""

#: Fixed top-level entries: (key, label, path). Paths rather than endpoint
#: names, because ``/project`` and ``/paper`` only exist when component
#: ``research`` is loaded, and ``url_for`` raises for unknown endpoints but
#: passes paths through with ``root_path`` applied.
SEARCH_KEY = 'search'
SEARCH_LABEL = 'Search'
SEARCH_ITEMS = (
    ('projects', 'Projects', '/project'),
    ('datasets', 'Datasets', '/dataset'),
    ('papers', 'Papers', '/paper'),
)

EXPLORE_KEY = 'explore'
EXPLORE_LABEL = 'Explore'
APPS_PATH = '/apps'
APPS_LABEL = 'Apps and tools'
INSIGHTS_PATH = '/insights'

SYNTHESIS_KEY = 'synthesis'
SYNTHESIS_LABEL = 'Synthesis'
ALL_POSTS_LABEL = 'All articles'
ALL_POSTS_PATH = '/blog'

#: ckanext-pages page; static pages are managed there (section 11).
DEFAULT_ABOUT_PATH = '/pages/about'
ABOUT_LABEL = 'About and Portal FAQ'

#: Contribute data: the Create Dataset page (``helpers.rewi_contribute_url``
#: sends visitors through the login form first).
CONTRIBUTE_LABEL = 'Contribute data'
CONTRIBUTE_PATH = '/dataset/new'

#: IRewiInsight ``access`` values a signed-out visitor may see. Pages that
#: need a login are hidden from anonymous visitors rather than shown and
#: then bounced to the login form, which is the less surprising behaviour in
#: a menu.
ANONYMOUS_ACCESS = frozenset(['public'])
KNOWN_ACCESS = frozenset(['public', 'logged_in', 'org_member'])


def _identity(text):
    return text


def is_active(path, current_path):
    """True when ``current_path`` is ``path`` or below it.

    Compared on whole segments, so ``/paper`` is not active on
    ``/papers-archive``. Query strings are ignored.
    """
    if not current_path or not path or path.startswith('http'):
        return False
    current = current_path.split('?', 1)[0].rstrip('/') or '/'
    target = path.split('?', 1)[0].rstrip('/') or '/'
    return current == target or current.startswith(target + '/')


def _safe_url(url_for, target):
    try:
        return url_for(target)
    except Exception:  # noqa: BLE001 - a bad registry entry must not 500 the header
        return None


def _insight_url(entry, url_for):
    """Resolve an insight entry to a URL.

    Accepts an explicit ``url``, else the IRewiInsight ``blueprint`` endpoint
    name (``endpoint`` is the alias apps/interfaces.py also accepts), else
    ``/insights/<slug>``.
    """
    if entry.get('url'):
        return entry['url']
    endpoint = entry.get('blueprint') or entry.get('endpoint')
    if endpoint:
        url = _safe_url(url_for, endpoint)
        if url:
            return url
    if entry.get('slug'):
        return _safe_url(url_for, '{}/{}'.format(INSIGHTS_PATH,
                                                  entry['slug']))
    return None


def explore_children(insights, url_for, logged_in=False,
                     current_path='', translate=_identity):
    """Dropdown entries for Explore: visible insight pages, then Apps."""
    children = []
    seen = set()
    for entry in insights or ():
        if not isinstance(entry, dict) or not entry.get('title'):
            continue
        access = entry.get('access') or 'public'
        if access not in KNOWN_ACCESS:
            continue
        if not logged_in and access not in ANONYMOUS_ACCESS:
            continue
        url = _insight_url(entry, url_for)
        if not url or url in seen:
            continue
        seen.add(url)
        children.append({
            'key': entry.get('slug') or url,
            'label': translate(entry['title']),
            'url': url,
            'icon': entry.get('icon'),
            'active': is_active(url, current_path),
        })

    apps_url = _safe_url(url_for, APPS_PATH) or APPS_PATH
    if apps_url not in seen:
        children.append({
            'key': 'apps',
            'label': translate(APPS_LABEL),
            'url': apps_url,
            'icon': None,
            'active': is_active(apps_url, current_path),
        })
    return children


def build_nav_items(url_for, insights=None, current_path='',
                    logged_in=False, about_path=DEFAULT_ABOUT_PATH,
                    contribute_url=CONTRIBUTE_PATH, synthesis=None,
                    translate=_identity):
    """Ordered list of top-level nav dicts.

    Each item is ``{'key', 'label', 'url', 'active', 'children'}``;
    ``children`` is a list (empty except for the dropdowns). ``synthesis``
    is ``synthesis.topics()``: ``[{'name', 'title', 'url'}]``.
    """
    items = []
    search_children = []
    for key, label, path in SEARCH_ITEMS:
        url = _safe_url(url_for, path) or path
        search_children.append({
            'key': key,
            'label': translate(label),
            'url': url,
            'icon': None,
            'active': is_active(url, current_path),
        })
    items.append({
        'key': SEARCH_KEY,
        'label': translate(SEARCH_LABEL),
        'url': search_children[0]['url'],
        'active': any(child['active'] for child in search_children),
        'children': search_children,
    })

    children = explore_children(insights, url_for, logged_in=logged_in,
                                current_path=current_path,
                                translate=translate)
    # The top-level Explore link goes to the insights landing page when the
    # insights plugin contributed anything, otherwise to the app gallery.
    explore_url = children[0]['url']
    has_insights = any(child['key'] != 'apps' for child in children)
    if has_insights:
        explore_url = _safe_url(url_for, INSIGHTS_PATH) or INSIGHTS_PATH
    items.append({
        'key': EXPLORE_KEY,
        'label': translate(EXPLORE_LABEL),
        'url': explore_url,
        'active': any(child['active'] for child in children)
        or is_active(explore_url, current_path),
        'children': children,
    })

    topic_children = [{
        'key': topic['name'],
        'label': topic['title'],
        'url': topic['url'],
        'icon': None,
        'active': is_active(topic['url'], current_path),
    } for topic in synthesis or ()]
    all_posts = _safe_url(url_for, ALL_POSTS_PATH) or ALL_POSTS_PATH
    topic_children.append({
        'key': 'all-articles',
        'label': translate(ALL_POSTS_LABEL),
        'url': all_posts,
        'icon': None,
        'active': is_active(all_posts, current_path)
        and not any(child['active'] for child in topic_children),
    })
    items.append({
        'key': SYNTHESIS_KEY,
        'label': translate(SYNTHESIS_LABEL),
        'url': topic_children[0]['url'],
        'active': any(child['active'] for child in topic_children),
        'children': topic_children,
    })

    about_url = (about_path if about_path.startswith('http')
                 else _safe_url(url_for, about_path) or about_path)
    items.append({
        'key': 'about',
        'label': translate(ABOUT_LABEL),
        'url': about_url,
        'active': is_active(about_url, current_path),
        'children': [],
    })
    contribute_active = is_active(contribute_url, current_path)
    if contribute_active:
        # /dataset/new is also below /dataset: one current item, not two.
        for item in items:
            item['active'] = False
            for child in item['children']:
                child['active'] = False
    items.append({
        'key': 'contribute',
        'label': translate(CONTRIBUTE_LABEL),
        'url': contribute_url,
        'active': contribute_active,
        'children': [],
    })
    return items
