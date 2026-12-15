"""Template helpers registered by ``RewiThemePlugin``.

Thin CKAN-facing wrappers: the logic lives in ``badges``, ``nav`` and
``stats`` so it can be tested without an app. Everything here degrades
quietly when an optional collaborator plugin (insights, research, apps) is
not loaded, because the theme is listed first in ``ckan.plugins`` and must
render on a bare CKAN too.
"""
import datetime
import logging

import ckan.plugins.toolkit as tk
from markupsafe import Markup

from ckanext.rewi_schemas.theme import badges, nav, stats, texts

log = logging.getLogger(__name__)

# Config keys (declared in plugin.RewiThemePlugin.declare_config_options and
# set in ckan/config/ckan.ini.d/60-theme.ini).
TYPEKIT_ENABLED = 'rewi.theme.typekit_enabled'
TYPEKIT_KIT = 'rewi.theme.typekit_kit'
ABOUT_URL = 'rewi.theme.about_url'
CONTACT_URL = 'rewi.theme.contact_url'
HERO_IMAGE_URL = 'rewi.theme.hero_image_url'

#: Anonymous insights action behind the home stat cards (section 10.3).
STATS_ACTION = 'rewi_stats_public'

#: REWI's Typekit kit (URW Form / URW Form Condensed). Off by default until
#: REWI adds the portal domain to the kit; Typekit refuses unlisted domains
#: and the browser would fall back to Barlow anyway, after a wasted request.
DEFAULT_TYPEKIT_KIT = 'ojg7ehg'
DEFAULT_CONTACT_URL = 'https://rewi.org/contact-us/'
DEFAULT_HERO_IMAGE_URL = ('https://rewi.org/wp-content/uploads/2022/01/'
                          'Untitled-design-3-1500x844.png')
DEFAULT_LOGO_URL = ('https://rewi.org/wp-content/uploads/2022/01/'
                    'rewi-logo.svg')
#: CKAN's declared default for ``ckan.site_logo``; treated as "not set".
CKAN_DEFAULT_LOGO = '/base/images/ckan-logo.png'

#: Favicons as published on rewi.org, so the portal tab matches the site.
FAVICONS = (
    {'rel': 'icon', 'sizes': '32x32',
     'href': 'https://rewi.org/wp-content/uploads/2022/01/'
             'cropped-favicon-32x32.png'},
    {'rel': 'icon', 'sizes': '192x192',
     'href': 'https://rewi.org/wp-content/uploads/2022/01/'
             'cropped-favicon-192x192.png'},
    {'rel': 'apple-touch-icon', 'sizes': '180x180',
     'href': 'https://rewi.org/wp-content/uploads/2022/01/'
             'cropped-favicon-180x180.png'},
)

#: Footer identity block, copied from the rewi.org footer.
ORGANISATION = {
    'name': 'Renewable Energy Wildlife Institute',
    'short_name': 'REWI',
    'address_lines': ('700 12th Street, NW Suite 700',
                      'Washington, DC 20005'),
    'website': 'https://rewi.org/',
}


def _translate(text):
    """``toolkit._`` when a request is active, the text itself otherwise.

    Helpers can run outside a request (CLI renders, unit tests), where
    flask-babel raises.
    """
    try:
        return tk._(text)
    except Exception:  # noqa: BLE001
        return text


def _url_for(target):
    return tk.h.url_for(target)


def _current_path():
    try:
        return tk.request.path
    except Exception:  # noqa: BLE001 - no request context
        return ''


def _logged_in():
    try:
        return bool(tk.current_user.is_authenticated)
    except Exception:  # noqa: BLE001
        return bool(getattr(tk.g, 'userobj', None))


def _optional_helper(name):
    """Another plugin's helper, or None when that plugin is not loaded.

    ``h`` is a dict that raises on missing keys via ``__missing__``;
    ``dict.get`` bypasses that.
    """
    return tk.h.get(name)


def rewi_record_header(pkg):
    """The header band's meta line and chips (research's
    ``rewi_page_header``), or none when rewi_research is not loaded."""
    page_header = _optional_helper('rewi_page_header')
    if page_header is None:
        return {'meta': [], 'chips': []}
    return page_header(pkg)


def rewi_tier_badge(tier):
    """Markup badge for ``rewi_access_tier`` (PUBLIC / META-ONLY / PRIVATE)."""
    return badges.tier_badge(tier, translate=_translate)


def rewi_type_badge(dataset_type, package_type=None, validation_status=None):
    """Markup DATASET/PROJECT/PAPER badge plus the validation badge."""
    return badges.type_badge(dataset_type, package_type, validation_status,
                             translate=_translate)


def _package_field(pkg, name):
    """``pkg[name]``, falling back to CKAN's ``extras`` list.

    With ckanext-scheming loaded the REWI fields are top-level keys. Without
    it (a bare CKAN, or a record harvested before the schema applied) they
    arrive as ``extras`` entries, and the badges should still show.
    """
    value = pkg.get(name)
    if value not in (None, ''):
        return value
    for extra in pkg.get('extras') or ():
        if isinstance(extra, dict) and extra.get('key') == name:
            return extra.get('value')
    return None


def rewi_package_badges(pkg):
    """All badges for one package dict, in display order (type, tier, state,
    embargo).

    A dataset with no ``rewi_access_tier`` (e.g. indexed before the field
    existed) still gets PRIVATE when CKAN's own ``private`` flag is set. A
    non-private one without a tier gets no tier badge: the schema default is
    META-ONLY (architecture.md 6.1), so claiming PUBLIC would overstate it.
    """
    if not pkg:
        return Markup('')
    tier = _package_field(pkg, 'rewi_access_tier')
    if not tier and pkg.get('private'):
        tier = 'private'
    type_markup = rewi_type_badge(
        pkg.get('type'),
        _package_field(pkg, 'rewi_package_type'),
        _package_field(pkg, 'rewi_package_validation_status'))
    embargo_markup = badges.embargo_badge(
        _package_field(pkg, 'rewi_embargo_until'), translate=_translate)
    return Markup('').join([type_markup, rewi_tier_badge(tier),
                            embargo_markup])


def rewi_nav_items():
    """Header navigation model; see ``nav.build_nav_items``."""
    insights = []
    insight_list = _optional_helper('rewi_insight_list')
    if insight_list is not None:
        try:
            insights = insight_list() or []
        except Exception:  # a broken plugin must not 500 every page
            log.exception('rewi_insight_list() failed; Explore shows apps only')
    return nav.build_nav_items(
        _url_for,
        insights=insights,
        current_path=_current_path(),
        logged_in=_logged_in(),
        about_path=tk.config.get(ABOUT_URL) or nav.DEFAULT_ABOUT_PATH,
        contribute_url=rewi_contribute_url(),
        contribute_urls={'project': rewi_contribute_url(
                             'project.new', nav.PROJECT_NEW_PATH),
                         'dataset': rewi_contribute_url()},
        translate=_translate,
    )


#: The home page's Browse row: (tab key, label), in tab order.
HOME_BROWSE = (
    ('datasets', 'Datasets'),
    ('projects', 'Projects'),
    ('papers', 'Papers'),
    ('organizations', 'Organizations'),
)


def _browse_counts():
    """research's ``rewi_browse_counts`` for this request ({} without it or
    when it fails), worked out once: the Browse row and the note under the
    stat cards both use it."""
    from flask import g, has_request_context
    if has_request_context() and hasattr(g, 'rewi_browse_counts'):
        return g.rewi_browse_counts
    counts = {}
    browse_counts = _optional_helper('rewi_browse_counts')
    if browse_counts is not None:
        try:
            counts = browse_counts() or {}
        except Exception:  # noqa: BLE001 - a number must not 500 the home page
            log.exception('rewi_browse_counts() failed; Browse shows no counts')
    if has_request_context():
        g.rewi_browse_counts = counts
    return counts


def rewi_home_counts_differ(cards):
    """True when the viewer's Browse row shows more datasets, projects or
    papers than the stat ``cards``: the cards count what everyone can find
    (Public and Restricted Access records), Browse what this viewer can,
    which for members includes their organizations' Private records. The
    home page then says so under the cards instead of showing two numbers
    with no reason (UX review, 2026-12-15)."""
    counts = _browse_counts()
    for card in cards or []:
        seen = counts.get(card.get('key'))
        try:
            shown = int(str(card.get('value')).replace(',', ''))
        except (TypeError, ValueError):
            continue
        if isinstance(seen, int) and seen > shown:
            return True
    return False


def rewi_home_browse():
    """[{key, label, url, count}] for the home page's Browse row: links to
    the tabs of /search, with what the viewer can find under each.

    The counts come from research's ``rewi_browse_counts`` when that plugin
    is loaded; without it, or if it fails, ``count`` is None and the links
    show no number.
    """
    counts = _browse_counts()
    return [{
        'key': key,
        'label': _translate(label),
        'url': tk.h.url_for(nav.SEARCH_PATH, tab=key),
        'count': counts.get(key),
    } for key, label in HOME_BROWSE]


def rewi_contribute_url(endpoint='dataset.new', fallback=None):
    """Where a "Contribute data" entry leads (header dropdown and footer
    CTA): the Create Dataset page by default, or another create page such
    as ``project.new``. CKAN answers a visitor there with a bare 403
    instead of the login form, so a visitor goes through the login form
    and lands on it afterwards."""
    try:
        new = _url_for(endpoint)
    except Exception:  # noqa: BLE001 - e.g. the research plugin is not loaded
        if fallback is None:
            raise
        new = _url_for(fallback)
    if _logged_in():
        return new
    return tk.h.url_for('user.login', came_from=new)


def _public_stats_source():
    """The callable that yields ``mart.public_stats``, or None.

    The template helper ``rewi_public_stats`` (component insights) is
    preferred. architecture.md section 10.3 names the anonymous action
    ``rewi_stats_public`` as the source of the home cards, so when only the
    action is registered (e.g. a helper renamed or not yet wired) it is used
    directly; both are Redis-cached by insights.
    """
    helper = _optional_helper('rewi_public_stats')
    if helper is not None:
        return helper
    try:
        action = tk.get_action(STATS_ACTION)
    except Exception:  # noqa: BLE001 - KeyError when insights is not loaded
        return None
    # Runs as the current visitor: the action is anonymous-safe by design.
    return lambda: action({}, {})


def rewi_home_stat_cards():
    """Stat cards for the home page, or [] to hide them.

    Data comes from ``rewi_public_stats()`` (component insights, reading
    ``mart.public_stats``). If that plugin is absent or the Warehouse is
    unreachable the home page still renders, just without the cards.
    """
    public_stats = _public_stats_source()
    if public_stats is None:
        return []
    try:
        cards = stats.stat_cards(public_stats())
    except Exception:  # Warehouse down: the home page must still render
        log.exception('rewi_public_stats() failed; hiding home stat cards')
        return []
    for card in cards:
        card['label'] = _translate(card['label'])
    return cards


#: How many datasets the home page's "Recently published" section lists.
RECENT_DATASETS = 3

def _visitor_context():
    """A context for read actions as the current visitor, so search
    permission labels and redaction apply exactly as on /dataset."""
    return {'user': tk.g.user if hasattr(tk.g, 'user') else None}


def rewi_recent_datasets(limit=RECENT_DATASETS):
    """The most recently published datasets the visitor can see."""
    try:
        result = tk.get_action('package_search')(_visitor_context(), {
            'q': '', 'fq': '+dataset_type:dataset',
            'sort': 'metadata_created desc', 'rows': limit})
    except Exception:  # Solr down: the home page must still render
        log.exception('package_search failed; hiding recent datasets')
        return []
    return result.get('results') or []


def rewi_org_dataset_count(org):
    """How many datasets (``dataset_type:dataset``; not research projects
    or papers) ``org`` owns that the visitor can see, Private ones
    included for its members: the number the organization's sidebar shows.

    CKAN's ``package_count`` counts every package type the organization
    owns, so the sidebar said "Datasets 24" where the About tab and the
    dashboard said 13 (UX review, 2026-12). This is the same search as
    theirs. Falls back to ``package_count`` when the search fails."""
    org_id = (org or {}).get('id')
    if not org_id:
        return (org or {}).get('package_count') or 0
    try:
        result = tk.get_action('package_search')(_visitor_context(), {
            'q': '', 'rows': 0, 'include_private': True,
            'fq': '+dataset_type:dataset +owner_org:"{}"'.format(org_id)})
    except Exception:  # Solr down: the page must still render
        log.exception('package_search failed; sidebar keeps package_count')
        return org.get('package_count') or 0
    return result.get('count') or 0


def rewi_contributing_organizations():
    """Organizations with at least one PUBLIC dataset, for the logo strip.

    The tier is indexed as ``rewi_access_tier`` (access/redaction.py), so one
    rows=0 faceted search finds them; the organizations themselves are
    public records.
    """
    try:
        result = tk.get_action('package_search')(_visitor_context(), {
            'q': '', 'rows': 0,
            'fq': '+dataset_type:dataset +rewi_access_tier:public',
            'facet.field': ['organization'], 'facet.limit': -1})
        names = [item['name'] for item in
                 result['search_facets'].get('organization', {}).get(
                     'items', [])]
        if not names:
            return []
        orgs = tk.get_action('organization_list')(_visitor_context(), {
            'organizations': names, 'all_fields': True})
    except Exception:  # Solr down: the home page must still render
        log.exception('contributing organizations lookup failed')
        return []
    return sorted(orgs, key=lambda o: (o.get('title') or o['name']).lower())


def _render_text(markdown_text):
    return texts.render(markdown_text, lambda text: tk.h.render_markdown(
        text, auto_link=False, allow_html=True))


def rewi_about():
    """The home page's About the portal block (theme/content/about.md, also
    in the docs as about.md): ``{'intro': html, 'questions': html}``, the
    questions as collapsible rows; both '' when the file is missing."""
    intro, questions = texts.split_intro(texts.read(texts.ABOUT))
    questions = _render_text(questions)
    return {'intro': _render_text(intro),
            'questions': (texts.collapse_questions(questions)
                          if questions else questions)}


def _logo_url():
    """``ckan.site_logo`` unless it is still CKAN's own logo."""
    logo = tk.config.get('ckan.site_logo')
    if not logo or logo == CKAN_DEFAULT_LOGO:
        return DEFAULT_LOGO_URL
    return logo


def rewi_theme_settings():
    """Theme configuration and fixed REWI identity values for templates."""
    kit = tk.config.get(TYPEKIT_KIT) or DEFAULT_TYPEKIT_KIT
    return {
        'typekit_enabled': tk.asbool(tk.config.get(TYPEKIT_ENABLED, False)),
        'typekit_url': f'https://use.typekit.net/{kit}.css',
        'logo_url': _logo_url(),
        'contact_url': tk.config.get(CONTACT_URL) or DEFAULT_CONTACT_URL,
        'about_url': tk.config.get(ABOUT_URL) or nav.DEFAULT_ABOUT_PATH,
        'hero_image_url': (tk.config.get(HERO_IMAGE_URL)
                           or DEFAULT_HERO_IMAGE_URL),
        'favicons': FAVICONS,
        'organisation': ORGANISATION,
        'current_year': datetime.date.today().year,
    }


def get_helpers():
    return {
        'rewi_tier_badge': rewi_tier_badge,
        'rewi_type_badge': rewi_type_badge,
        'rewi_package_badges': rewi_package_badges,
        'rewi_nav_items': rewi_nav_items,
        'rewi_home_browse': rewi_home_browse,
        'rewi_home_counts_differ': rewi_home_counts_differ,
        'rewi_contribute_url': rewi_contribute_url,
        'rewi_home_stat_cards': rewi_home_stat_cards,
        'rewi_recent_datasets': rewi_recent_datasets,
        'rewi_contributing_organizations': rewi_contributing_organizations,
        'rewi_about': rewi_about,
        'rewi_theme_settings': rewi_theme_settings,
        'rewi_record_header': rewi_record_header,
        'rewi_org_dataset_count': rewi_org_dataset_count,
    }
