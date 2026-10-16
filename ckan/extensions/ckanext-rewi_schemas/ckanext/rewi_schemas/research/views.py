# encoding: utf-8
"""Pages: unified search and "My projects" (architecture.md 7.3, 8; R16).

- ``/search``: one relevance-ranked list of datasets, projects and papers,
  with All / Datasets / Projects / Papers tabs and the facets of
  architecture.md 8. It is the header's search target;
- ``/dashboard/projects``: the projects that list the current user as a
  member.

Both go through the ``rewi_search`` action, so the page and the API return
the same results. The stock per-type pages (/dataset, /project, /paper)
remain as filtered views.
"""
from typing import Any, Dict, List, Tuple
from urllib.parse import urlencode

import ckan.model as model
from ckan.lib.helpers import Page
from ckan.lib.search import SearchError, SearchQueryError
from ckan.plugins import toolkit
from flask import Blueprint

from ckanext.rewi_schemas.research import config as cfg
from ckanext.rewi_schemas.research import links, search_params

blueprint = Blueprint('rewi_research', __name__)

#: Facets with more values than this show a "Show more" link (CKAN's own
#: facet_list behaviour); the request asks Solr for this many.
FACET_LIMIT = 50


def _context() -> Dict[str, Any]:
    user = links.current_user()
    return {'model': model, 'session': model.Session,
            'user': user.name if user else '', 'auth_user_obj': user,
            'for_view': True}


def _page_number() -> int:
    try:
        return max(int(toolkit.request.args.get('page', 1)), 1)
    except ValueError:
        return 1


def _filters() -> List[Tuple[str, str]]:
    return search_params.facet_filters(toolkit.request.args.items(multi=True))


def _sort() -> str:
    """Only the offered sort orders; anything else falls back to
    relevance."""
    sort = toolkit.request.args.get('sort') or ''
    allowed = [value for value, _label in search_params.SORT_OPTIONS]
    return sort if sort in allowed else search_params.DEFAULT_SORT


def _project_titles(search_facets: Dict[str, Any]) -> None:
    """Replace project ids in the research_project facet by titles.

    Titles come from a search as the viewer, so a project the viewer cannot
    see keeps a neutral label instead of its title.
    """
    facet = search_facets.get('research_project') or {}
    items = facet.get('items') or []
    ids = [item['name'] for item in items if item.get('name')]
    if not ids:
        return
    found = toolkit.get_action('package_search')(_context(), {
        'fq': '+dataset_type:{} {}'.format(cfg.PROJECT,
                                           links.ids_fq('id', ids)),
        'rows': len(ids), 'fl': ['id', 'title'], 'include_private': True})
    titles = {r['id']: r.get('title') or r['id']
              for r in found.get('results') or []}
    for item in items:
        item['display_name'] = titles.get(item['name'],
                                          toolkit._('Restricted project'))


def _readable_facets(search_facets: Dict[str, Any]) -> None:
    helpers = toolkit.h
    for field, facet in search_facets.items():
        if field in ('organization', 'research_project'):
            continue
        for item in facet.get('items') or []:
            item['display_name'] = helpers.rewi_facet_label(
                field, item['name'])


@blueprint.route('/search')
def search():
    """Unified search page."""
    args = toolkit.request.args
    rows = cfg.search_rows()
    page = _page_number()
    tab = search_params.normalize_tab(args.get('tab'))
    filters = _filters()
    filter_dict: Dict[str, List[str]] = {}
    for field, value in filters:
        filter_dict.setdefault(field, []).append(value)
    data_dict = {
        'q': args.get('q', ''), 'tab': tab, 'fq': args.get('fq', ''),
        'rows': rows, 'start': (page - 1) * rows, 'sort': _sort(),
        'ext_bbox': args.get('ext_bbox', ''), 'filters': filter_dict,
    }
    try:
        result = toolkit.get_action('rewi_search')(_context(), data_dict)
        error = None
    except (toolkit.ValidationError, SearchQueryError, SearchError) as exc:
        # A malformed query (e.g. unbalanced quotes) is reported on the
        # page, as CKAN's own dataset search does, not as a 500.
        result = {'count': 0, 'results': [], 'search_facets': {},
                  'type_counts': search_params.type_counts({}), 'tab': tab}
        error = getattr(exc, 'error_summary', None) or str(exc)
    except toolkit.NotAuthorized:
        return toolkit.abort(403, toolkit._('Not authorized to search'))

    search_facets = result.get('search_facets') or {}
    _project_titles(search_facets)
    _readable_facets(search_facets)

    def pager_url(q=None, page=None):
        params = [(k, v) for k, v in args.items(multi=True) if k != 'page']
        params.append(('page', page))
        return toolkit.url_for('rewi_research.search') + '?' + \
            urlencode(params)

    page_obj = Page(
        collection=result.get('results') or [], page=page, url=pager_url,
        item_count=result.get('count', 0), items_per_page=rows)
    page_obj.items = result.get('results') or []

    def remove_field(key, value=None, replace=None):
        return toolkit.h.remove_url_param(
            key, value=value, replace=replace,
            alternative_url=toolkit.url_for('rewi_research.search'))

    # Kept as hidden inputs, so a new query keeps the tab and filters.
    hidden = [('tab', tab)] + list(filters)
    if args.get('fq'):
        hidden.append(('fq', args.get('fq')))

    return toolkit.render('rewi/search.html', {
        'remove_field': remove_field,
        'fields': hidden,
        'q': args.get('q', ''),
        'tab': tab,
        'tabs': search_params.TABS,
        'type_counts': result.get('type_counts') or {},
        'page': page_obj,
        'count': result.get('count', 0),
        'results': result.get('results') or [],
        'search_facets': search_facets,
        'facet_fields': search_params.FACET_FIELDS,
        'facet_titles': {f: toolkit.h.rewi_facet_title(f)
                         for f in search_params.FACET_FIELDS},
        'fields_grouped': filter_dict,
        'sort_by_selected': _sort(),
        'sort_options': search_params.SORT_OPTIONS,
        'query_error': error,
        'fq': args.get('fq', ''),
    })


@blueprint.route('/dashboard/projects')
def dashboard_projects():
    """'My projects': projects that list the current user as a member."""
    user = links.current_user()
    if user is None:
        return toolkit.redirect_to(toolkit.url_for(
            'user.login', came_from=toolkit.url_for(
                'rewi_research.dashboard_projects')))
    rows = cfg.search_rows()
    page = _page_number()
    result = toolkit.get_action('package_search')(_context(), {
        'fq': '+dataset_type:{} +{}:{}'.format(
            cfg.PROJECT, cfg.list_key('project_member_ids'),
            search_params.quote_value(user.id)),
        'rows': rows, 'start': (page - 1) * rows,
        'sort': 'title_string asc', 'include_private': True})

    def pager_url(q=None, page=None):
        return toolkit.url_for('rewi_research.dashboard_projects', page=page)

    page_obj = Page(
        collection=result['results'], page=page, url=pager_url,
        item_count=result['count'], items_per_page=rows)
    page_obj.items = result['results']
    # Same template variables as the core dashboard tabs (user_dict,
    # is_myself, ...), which user/dashboard.html relies on.
    from ckan.views.user import _extra_template_variables
    extra_vars = _extra_template_variables(
        _context(),
        {'user_obj': toolkit.current_user})
    extra_vars.update({
        'projects': result['results'],
        'count': result['count'],
        'page': page_obj,
    })
    return toolkit.render('rewi_research/dashboard_projects.html',
                          extra_vars)


def get_blueprints():
    return [blueprint]
