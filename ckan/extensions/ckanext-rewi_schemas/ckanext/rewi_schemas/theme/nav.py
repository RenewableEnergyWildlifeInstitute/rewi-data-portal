"""Main navigation model for the REWI header (architecture.md section 11).

The header shows: Browse (a plain link to /search, the one page that lists
and searches datasets, projects, papers and organizations), Explore, About,
and Contribute data. Contribute data is a dropdown with "Create a research
project" and "Add a dataset". Explore is a dropdown of the insight pages (from ``rewi_insight_list()``,
component ``insights``, when that plugin is loaded) followed by the app
gallery at ``/apps`` (component ``apps-platform``).

The model is built here as plain dicts, with the URL builder injected, so the
ordering, active-state and access rules are unit-testable without a Flask
request. ``helpers.rewi_nav_items`` supplies CKAN's ``url_for`` and request
path.
"""

#: Browse: the one listing and search page (/search, component research).
#: A path rather than an endpoint name: ``url_for`` raises for unknown
#: endpoints but passes paths through with ``root_path`` applied.
SEARCH_KEY = 'search'
SEARCH_LABEL = 'Browse'
SEARCH_PATH = '/search'
#: Browse is the current section on /search and on the pages of what it
#: lists (the old listing URLs only redirect to /search).
BROWSE_ACTIVE_PATHS = (SEARCH_PATH, '/dataset', '/project', '/paper',
                       '/organization')

EXPLORE_KEY = 'explore'
EXPLORE_LABEL = 'Explore'
APPS_PATH = '/apps'
APPS_LABEL = 'Apps and insights'
INSIGHTS_PATH = '/insights'

#: The home page's About the portal block, an introduction and the
#: frequently asked questions (theme/content/about.md; section 11).
DEFAULT_ABOUT_PATH = '/#about'
ABOUT_LABEL = 'About'

#: Contribute data: a dropdown of the two create pages (``helpers``
#: sends visitors through the login form first). CONTRIBUTE_PATH is the
#: dropdown's own fallback URL (Add a dataset).
CONTRIBUTE_KEY = 'contribute'
CONTRIBUTE_LABEL = 'Contribute data'
CONTRIBUTE_PATH = '/dataset/new'
PROJECT_NEW_PATH = '/project/new'
#: (key, label, default URL) of the Contribute data entries, in order.
CONTRIBUTE_CHILDREN = (
    ('project', 'Create a research project', PROJECT_NEW_PATH),
    ('dataset', 'Add a dataset', CONTRIBUTE_PATH),
)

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
                    contribute_url=CONTRIBUTE_PATH,
                    contribute_urls=None,
                    translate=_identity):
    """Ordered list of top-level nav dicts.

    Each item is ``{'key', 'label', 'url', 'active', 'current',
    'children'}``; ``children`` is a list (empty except for Explore and
    Contribute data); ``current`` is the aria-current value or None.
    ``contribute_urls`` maps a Contribute data entry key (``project``,
    ``dataset``) to its URL; ``contribute_url`` is the dataset entry's
    URL when the map does not give one.
    """
    items = []
    search_url = _safe_url(url_for, SEARCH_PATH) or SEARCH_PATH
    items.append({
        'key': SEARCH_KEY,
        'label': translate(SEARCH_LABEL),
        'url': search_url,
        'active': any(is_active(_safe_url(url_for, path) or path,
                                current_path)
                      for path in BROWSE_ACTIVE_PATHS),
        'children': [],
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

    about_url = (about_path if about_path.startswith('http')
                 else _safe_url(url_for, about_path) or about_path)
    items.append({
        'key': 'about',
        'label': translate(ABOUT_LABEL),
        'url': about_url,
        'active': is_active(about_url, current_path),
        'children': [],
    })
    urls = dict(contribute_urls or {})
    urls.setdefault('dataset', contribute_url)
    contribute_children = []
    for key, label, default in CONTRIBUTE_CHILDREN:
        url = urls.get(key) or default
        contribute_children.append({
            'key': key,
            'label': translate(label),
            'url': url,
            'icon': None,
            # Login URLs (visitors) carry the form as came_from; only a
            # form page itself makes its entry current.
            'active': is_exact(url, current_path),
        })
    contribute_active = any(child['active'] for child in contribute_children)
    if contribute_active:
        # /dataset/new is also below /dataset: one current item, not two.
        for item in items:
            item['active'] = False
            for child in item['children']:
                child['active'] = False
    items.append({
        'key': CONTRIBUTE_KEY,
        'label': translate(CONTRIBUTE_LABEL),
        'url': urls['dataset'],
        'active': contribute_active,
        'children': contribute_children,
    })
    # aria-current: "page" on the page a link opens; Browse is "true"
    # (the current section) on the record and organization pages below it.
    for item in items:
        item['current'] = None
        if item['active']:
            item['current'] = 'page'
            if item['key'] == SEARCH_KEY and not is_exact(item['url'],
                                                          current_path):
                item['current'] = 'true'
    return items


def is_exact(path, current_path):
    """True when ``current_path`` is ``path`` itself (ignoring a trailing
    slash and the query string)."""
    if not current_path or not path:
        return False
    current = current_path.split('?', 1)[0].rstrip('/') or '/'
    return current == (path.split('?', 1)[0].rstrip('/') or '/')
