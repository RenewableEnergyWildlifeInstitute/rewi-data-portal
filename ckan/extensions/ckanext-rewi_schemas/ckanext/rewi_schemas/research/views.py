# encoding: utf-8
"""Pages: unified search and "My projects" (architecture.md 7.3, 8; R16).

- ``/search``: one relevance-ranked list of datasets, projects and papers,
  with All / Datasets / Projects / Papers tabs and the facets of
  architecture.md 8. It is the header's search target;
- ``/dashboard/projects``: the projects that list the current user as a
  member;
- ``/doi/<doi>``: where every DOI the portal minted resolves (minting.py),
  and ``/dataset/<id>/doi``, ``/paper/<id>/doi``: the sysadmins' DOI page.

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

    # Each tab switches the type and keeps the query and filters: the
    # current parameters without tab (it replaces, never adds) and page
    # (the new tab starts at its first page).
    kept = [(k, v) for k, v in args.items(multi=True)
            if k not in ('tab', 'page')]
    tab_urls = {}
    for key, _type in search_params.TABS:
        params = kept + ([('tab', key)] if key != 'all' else [])
        tab_urls[key] = toolkit.url_for('rewi_research.search') + (
            '?' + urlencode(params) if params else '')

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
        'tab_urls': tab_urls,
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


def _package_or_abort(id: str, dataset_type: str) -> Dict[str, Any]:
    """package_show as the viewer; 404 for a missing record, one of
    another type, or one hidden from the viewer (E1)."""
    try:
        pkg = toolkit.get_action('package_show')(_context(), {'id': id})
    except (toolkit.ObjectNotFound, toolkit.NotAuthorized):
        return toolkit.abort(404, toolkit._('Dataset not found'))
    if pkg.get('type') != dataset_type:
        return toolkit.abort(404, toolkit._('Dataset not found'))
    return pkg


@blueprint.route('/dataset/<id>/projects')
def dataset_projects(id: str):
    """A dataset's Research Projects tab (in place of CKAN's Groups)."""
    pkg = _package_or_abort(id, cfg.DATASET)
    return toolkit.render('rewi_research/dataset_projects.html', {
        'pkg_dict': pkg, 'pkg': pkg, 'dataset_type': cfg.DATASET,
        'projects': toolkit.h.rewi_dataset_projects(pkg),
    })


@blueprint.route('/project/<id>/datasets')
def project_datasets(id: str):
    """A project's Datasets tab."""
    pkg = _package_or_abort(id, cfg.PROJECT)
    return toolkit.render('rewi_research/project_datasets.html', {
        'pkg_dict': pkg, 'pkg': pkg, 'dataset_type': cfg.PROJECT,
        'datasets': toolkit.h.rewi_project_datasets(pkg),
        'summary': toolkit.h.rewi_project_summary(pkg) or {},
    })


@blueprint.route('/organization/<id>/projects')
def organization_projects(id: str):
    """An organization's Research Projects tab: projects it leads (owns)
    and projects it is a partner in, each marked which."""
    try:
        org = toolkit.get_action('organization_show')(
            _context(), {'id': id, 'include_datasets': False})
    except (toolkit.ObjectNotFound, toolkit.NotAuthorized):
        return toolkit.abort(404, toolkit._('Organization not found'))
    rows = cfg.search_rows()
    page = _page_number()
    org_id = search_params.quote_value(org['id'])
    result = toolkit.get_action('package_search')(_context(), {
        'fq': '+dataset_type:{} +(owner_org:{} OR {}:{})'.format(
            cfg.PROJECT, org_id, cfg.list_key('partner_org_ids'), org_id),
        'rows': rows, 'start': (page - 1) * rows,
        'sort': 'title_string asc', 'include_private': True})
    for project in result['results']:
        project['rewi_org_role'] = ('lead' if project.get('owner_org') ==
                                    org['id'] else 'partner')

    def pager_url(q=None, page=None):
        return toolkit.url_for('rewi_research.organization_projects',
                               id=org['name'], page=page)

    page_obj = Page(
        collection=result['results'], page=page, url=pager_url,
        item_count=result['count'], items_per_page=rows)
    page_obj.items = result['results']
    return toolkit.render('rewi_research/organization_projects.html', {
        'group_dict': org, 'group_type': 'organization',
        'projects': result['results'], 'count': result['count'],
        'page': page_obj,
    })


# -- DOIs (minting.py) -----------------------------------------------------------

@blueprint.route('/doi/<path:doi>')
def doi_landing(doi: str):
    """Where a minted DOI resolves: the record while the visitor can see
    it, otherwise its tombstone (410) from the metadata last sent to
    DataCite, never from the record's current fields."""
    from ckanext.rewi_schemas.research import minting
    row = minting.row_for_doi(doi)
    if row is None:
        return toolkit.abort(404, toolkit._('DOI not found'))
    pkg = model.Package.get(row.package_id)
    if row.state != minting.REGISTERED and pkg is not None and \
            pkg.state == 'active':
        try:
            toolkit.check_access('package_show', _context(), {'id': pkg.id})
            return toolkit.redirect_to(toolkit.url_for(
                '{}.read'.format(pkg.type or cfg.DATASET), id=pkg.name))
        except (toolkit.NotAuthorized, toolkit.ObjectNotFound):
            pass
    if row.state == minting.DRAFT:
        return toolkit.abort(404, toolkit._('DOI not found'))
    body = toolkit.render('rewi_research/doi_tombstone.html', {
        'row': row, 'tombstone': row.tombstone or {},
        'doi_url': 'https://doi.org/' + row.doi})
    return body, 410


def _doi_page(id: str, dataset_type: str):
    from ckanext.rewi_schemas.research import minting
    pkg = _package_or_abort(id, dataset_type)
    context = _context()
    try:
        toolkit.check_access('rewi_doi_reserve', dict(context),
                             {'id': pkg['id']})
    except toolkit.NotAuthorized:
        return toolkit.abort(403, toolkit._('Only sysadmins manage DOIs.'))
    errors: List[str] = []
    if toolkit.request.method == 'POST':
        op = toolkit.request.form.get('op')
        actions = {'reserve': 'rewi_doi_reserve',
                   'publish': 'rewi_doi_publish',
                   'delete_draft': 'rewi_doi_delete_draft',
                   'withdraw': 'rewi_doi_withdraw'}
        if op in actions:
            try:
                toolkit.get_action(actions[op])(dict(context), {
                    'id': pkg['id'],
                    'reason': toolkit.request.form.get('reason', '')})
                toolkit.h.flash_success({
                    'reserve': toolkit._('Draft DOI reserved.'),
                    'publish': toolkit._('DOI published.'),
                    'delete_draft': toolkit._('Draft DOI deleted.'),
                    'withdraw': toolkit._('DOI withdrawn.'),
                }[op])
                return toolkit.redirect_to(toolkit.url_for(
                    'rewi_research.{}_doi'.format(dataset_type),
                    id=pkg['name']))
            except toolkit.ValidationError as exc:
                for messages in (exc.error_dict or {}).values():
                    errors.extend(messages if isinstance(messages, list)
                                  else [messages])
    status = toolkit.get_action('rewi_doi_show')(dict(context),
                                                 {'id': pkg['id']})
    preview = None
    if not status.get('configuration') and (
            status.get('eligible') or (status.get('doi') or {}).get(
                'state') == minting.DRAFT):
        try:
            preview = toolkit.get_action('rewi_doi_preview')(
                dict(context), {'id': pkg['id']})
        except toolkit.ValidationError as exc:
            for messages in (exc.error_dict or {}).values():
                errors.extend(messages if isinstance(messages, list)
                              else [messages])
    return toolkit.render('rewi_research/doi_manage.html', {
        'pkg_dict': pkg, 'pkg': pkg, 'dataset_type': dataset_type,
        'status': status, 'preview': preview, 'errors': errors,
    })


@blueprint.route('/dataset/<id>/doi', methods=['GET', 'POST'])
def dataset_doi(id: str):
    return _doi_page(id, cfg.DATASET)


@blueprint.route('/paper/<id>/doi', methods=['GET', 'POST'])
def paper_doi(id: str):
    return _doi_page(id, cfg.PAPER)


# -- "Request to Join" a project (join.py) -------------------------------------

def _project_or_404(id: str) -> Dict[str, Any]:
    try:
        return toolkit.get_action('package_show')(_context(), {'id': id})
    except (toolkit.ObjectNotFound, toolkit.NotAuthorized):
        toolkit.abort(404, toolkit._('Project not found'))


def _back_to(project: Dict[str, Any]):
    return toolkit.redirect_to('{}.read'.format(project.get('type') or
                                                cfg.PROJECT),
                               id=project['name'])


@blueprint.route('/project/<id>/request-join', methods=['GET', 'POST'])
def project_request_join(id: str):
    from ckanext.rewi_schemas.research import join
    user = links.current_user()
    if user is None:
        return toolkit.redirect_to('user.login',
                                   came_from=toolkit.request.path)
    project = _project_or_404(id)
    errors: Dict[str, Any] = {}
    form = toolkit.request.form
    if toolkit.request.method == 'POST':
        try:
            toolkit.get_action('rewi_project_join_request_create')(
                _context(), {'project_id': project['id'],
                             'requested_role': form.get('requested_role'),
                             'message': form.get('message')})
        except toolkit.ValidationError as exc:
            errors = exc.error_dict
        except toolkit.NotAuthorized:
            toolkit.abort(403)
        else:
            toolkit.h.flash_success(toolkit._(
                'Your request was sent to the Administrators of the lead '
                'organization.'))
            return _back_to(project)
    row = links.get_project(project['id'])
    return toolkit.render('rewi_research/project_request_join.html', {
        'pkg_dict': project, 'errors': errors, 'form': form,
        'roles': join.ROLES, 'default_role': join.DEFAULT_ROLE,
        'already': links.can_link(user, row),
        'pending': join.pending_for(user, row)})


@blueprint.route('/project/<id>/join-requests')
def project_join_requests(id: str):
    from ckanext.rewi_schemas.research import join
    if links.current_user() is None:
        return toolkit.redirect_to('user.login',
                                   came_from=toolkit.request.path)
    project = _project_or_404(id)
    status = toolkit.request.args.get('status') or 'pending'
    data = {'project_id': project['id']}
    if status != 'all':
        data['status'] = status
    try:
        requests = toolkit.get_action('rewi_project_join_request_list')(
            _context(), data)
    except toolkit.NotAuthorized:
        toolkit.abort(403, toolkit._(
            'Only Administrators of the lead organization can see these '
            'requests.'))
    return toolkit.render('rewi_research/project_join_requests.html', {
        'pkg_dict': project, 'requests': requests, 'status': status,
        'statuses': ('pending', 'approved', 'denied', 'withdrawn', 'all'),
        'roles': join.ROLES})


@blueprint.route('/project-join-request/<rid>/<verb>', methods=['POST'])
def project_join_request_act(rid: str, verb: str):
    form = toolkit.request.form
    action = {'decide': 'rewi_project_join_request_decide',
              'withdraw': 'rewi_project_join_request_withdraw'}.get(verb)
    if action is None:
        toolkit.abort(404)
    data = {'id': rid}
    if verb == 'decide':
        data.update(decision=form.get('decision'), role=form.get('role'),
                    note=form.get('note'))
    try:
        toolkit.get_action(action)(_context(), data)
    except toolkit.NotAuthorized:
        toolkit.abort(403)
    except toolkit.ObjectNotFound:
        toolkit.abort(404)
    except toolkit.ValidationError as exc:
        toolkit.h.flash_error(' '.join(
            ' '.join(v) if isinstance(v, list) else str(v)
            for v in exc.error_dict.values()))
    else:
        toolkit.h.flash_success({
            'approve': toolkit._('Approved: they are now on the project.'),
            'deny': toolkit._('Request denied.'),
        }.get(form.get('decision'), toolkit._('Request withdrawn.')))
    came_from = form.get('came_from') or '/'
    if not came_from.startswith('/') or came_from.startswith('//'):
        came_from = '/'
    return toolkit.redirect_to(came_from)


def get_blueprints():
    return [blueprint]
