# encoding: utf-8
"""Template helpers for projects, papers and unified search (ITemplateHelpers).

Every lookup that lists other records runs as the current user through
package_search, so a page never shows the title of a record the viewer may
not see; hidden records are only ever counted.

Helpers that read another component's action (``rewi_facility_autocomplete``
from warehouse, ``rewi_stats_project_effort`` from insights) return None when
that plugin is not loaded, and the page leaves the section out.
"""
import json
import logging
from typing import Any, Dict, List, Optional

import ckan.model as model
from ckan.plugins import toolkit
from markupsafe import Markup, escape

from ckanext.rewi_schemas import registry
from ckanext.rewi_schemas.research import config as cfg
from ckanext.rewi_schemas.research import links, org_listing, search_params
from ckanext.rewi_schemas.research.actions import datasets_fq, papers_fq
from ckanext.rewi_schemas.research.citation import format_citation
from ckanext.rewi_schemas.research.doi import doi_url
from ckanext.rewi_schemas.research.indexing import as_list, as_records

log = logging.getLogger(__name__)

TYPE_LABELS = {cfg.DATASET: 'Dataset', cfg.PROJECT: 'Project',
               cfg.PAPER: 'Paper'}
TIER_LABELS = {'public': 'Public', 'meta_only': 'Restricted Access',
               'private': 'Private'}
VALIDATION_LABELS = {'pending': 'Validation pending', 'success': 'Valid',
                     'failure': 'Failed validation',
                     'unvalidated': 'Unvalidated'}
FACET_TITLES = {
    'dataset_type': 'Type',
    'organization': 'Organizations',
    'rewi_access_tier': 'Access',
    'rewi_package_type': 'Data package type',
    'rewi_package_validation_status': 'Validation',
    'research_project': 'Research projects',
    'rewi_taxa': 'Taxa',
    'rewi_taxon_groups': 'Taxon groups',
    'rewi_states': 'States',
    'res_format': 'Formats',
    'tags': 'Tags',
    'year': 'Year',
}


# -- the viewer ---------------------------------------------------------------

def _viewer() -> Optional[model.User]:
    return links.current_user()


def _context(ignore_auth: bool = False) -> Dict[str, Any]:
    user = _viewer()
    context: Dict[str, Any] = {'model': model, 'session': model.Session,
                               'user': user.name if user else '',
                               'auth_user_obj': user}
    if ignore_auth:
        context['ignore_auth'] = True
    return context


def _search(fq: str, rows: int, sort: str = 'title_string asc',
            fl: Optional[List[str]] = None, ignore_auth: bool = False,
            q: str = '') -> Dict[str, Any]:
    data_dict: Dict[str, Any] = {'q': q, 'fq': fq, 'rows': rows,
                                 'sort': sort, 'include_private': True}
    if fl:
        data_dict['fl'] = fl
    try:
        return toolkit.get_action('package_search')(
            _context(ignore_auth), data_dict)
    except (toolkit.ValidationError, toolkit.NotAuthorized) as exc:
        log.warning('Search %r failed: %s', fq, exc)
    except Exception:  # Solr down: degrade the page, do not break it
        log.exception('Search %r failed', fq)
    return {'count': 0, 'results': []}


def _view_args() -> Dict[str, Any]:
    try:
        return dict(toolkit.request.view_args or {})
    except (RuntimeError, AttributeError, TypeError):
        return {}


def _route_package() -> Optional[model.Package]:
    """The dataset, project or paper whose page or form is being shown."""
    ref = _view_args().get('id')
    return model.Package.get(ref) if ref else None


# -- form choices -------------------------------------------------------------

def _visible(package_id: str) -> bool:
    try:
        toolkit.check_access('package_show', _context(), {'id': package_id})
        return True
    except (toolkit.NotAuthorized, toolkit.ObjectNotFound):
        return False


def rewi_project_choices(field: Optional[Dict[str, Any]] = None
                         ) -> List[Dict[str, str]]:
    """Projects the viewer may link (the rule of links.can_link), plus the
    project(s) the record on screen already links to, so the form keeps
    them and the read page shows their titles.

    Linkable projects are listed even when private: the viewer is in their
    organizations or named on them. A linked project the viewer cannot see
    is labelled "Restricted project".
    """
    choices: Dict[str, str] = {}
    fq = links.linkable_projects_fq(_viewer())
    if fq:
        found = _search(fq, cfg.max_project_choices(), fl=['id', 'title'],
                        ignore_auth=True)
        for result in found.get('results') or []:
            choices[result['id']] = result.get('title') or result['id']

    pkg = _route_package()
    if pkg is not None:
        extras = pkg.extras or {}
        current = as_list(extras.get(cfg.DATASET_PROJECT_FIELD)) + \
            as_list(extras.get(cfg.PAPER_PROJECTS_FIELD))
        for ref in current:
            if ref in choices:
                continue
            project = links.get_project(ref)
            if project is None:
                continue
            choices[project.id] = project.title if _visible(project.id) \
                else toolkit._('Restricted project')
    return [{'value': value, 'label': label} for value, label in
            sorted(choices.items(), key=lambda item: item[1].lower())]


def _hidden_filter(ids: List[str]) -> List[str]:
    """``ids`` without the hidden organizations (access/hidden_orgs.py)
    the current viewer may not see. Without rewi_access, all of them."""
    try:
        from ckanext.rewi_schemas.access import hidden_orgs
    except ImportError:
        return ids
    viewer = _viewer()
    return hidden_orgs.visible_to(viewer.name if viewer else None, ids)


def rewi_organization_choices(field: Optional[Dict[str, Any]] = None
                              ) -> List[Dict[str, str]]:
    """Organizations offered as project collaborators: every active one,
    except hidden organizations (access/hidden_orgs.py) the editor is not
    a member of, so the dropdown cannot be used to find them."""
    rows = list(model.Session.query(model.Group.id, model.Group.title,
                                    model.Group.name).filter(
        model.Group.is_organization.is_(True),
        model.Group.state == 'active').order_by(model.Group.title))
    allowed = set(_hidden_filter([row.id for row in rows]))
    return [{'value': row.id, 'label': row.title or row.name}
            for row in rows if row.id in allowed]


def rewi_kept_partner_orgs(selected: Any) -> List[str]:
    """Already-selected collaborators the editor cannot see (a hidden
    organization added by one of its members): kept as hidden inputs so
    saving the form does not drop them, and never named."""
    ids = as_list(selected)
    visible = set(_hidden_filter(ids))
    return [i for i in ids if i not in visible]


def rewi_package_ref_lines(value: Any) -> str:
    """Stored dataset ids -> one dataset name per line for the textarea.

    A value that is not a list of known ids (the user's own text, shown
    again after a validation error) is returned as typed.
    """
    if not isinstance(value, (str, list, tuple)):
        return ''  # a new form: the field is jinja2's Undefined
    if isinstance(value, str) and not value.strip().startswith('['):
        return value
    names = []
    for ref in as_list(value):
        pkg = model.Package.get(ref)
        names.append(pkg.name if pkg is not None else ref)
    return '\n'.join(names)


# -- display ------------------------------------------------------------------

def rewi_paper_citation(pkg: Dict[str, Any]) -> str:
    """Citation for a paper dict, generated fresh (so it follows edits)."""
    if not pkg:
        return ''
    return format_citation(pkg)


def rewi_doi_url(doi: Optional[str]) -> str:
    return doi_url(doi)


def rewi_linked_packages(ids: Any, dataset_type: Optional[str] = None
                         ) -> Dict[str, Any]:
    """{'visible': [package dicts], 'restricted': n} for stored link ids.

    Only records the viewer can find through search are named; the rest of
    the linked records that still exist are counted. Deleted records are
    neither shown nor counted.
    """
    ids = [ref for ref in as_list(ids) if isinstance(ref, str)]
    if not ids:
        return {'visible': [], 'restricted': 0}
    query = model.Session.query(model.Package.id, model.Package.type).filter(
        model.Package.id.in_(ids), model.Package.state == 'active')
    if dataset_type:
        query = query.filter(model.Package.type == dataset_type)
    types = {row[0]: row[1] for row in query}
    active = set(types)
    if not active:
        return {'visible': [], 'restricted': 0}
    found = _search(links.ids_fq('id', sorted(active)), len(active),
                    fl=['id', 'name', 'title'])
    # The type comes from the database: search's field whitelist (E5)
    # leaves it out of the results, and templates link by it.
    visible = sorted((dict(pkg, type=types.get(pkg.get('id')))
                      for pkg in found.get('results') or []),
                     key=lambda pkg: (pkg.get('title') or '').lower())
    return {'visible': visible,
            'restricted': max(len(active) - len(visible), 0)}


def rewi_org_list(ids: Any) -> List[Dict[str, str]]:
    """{name, title} of the organizations with these ids, in title order,
    leaving out hidden organizations the viewer may not see."""
    ids = _hidden_filter(as_list(ids))
    if not ids:
        return []
    rows = model.Session.query(model.Group.name, model.Group.title).filter(
        model.Group.id.in_(ids), model.Group.state == 'active').order_by(
        model.Group.title)
    return [{'name': row.name, 'title': row.title or row.name}
            for row in rows]


def rewi_text_list(value: Any) -> List[str]:
    """A multiple-text field (key questions, funding organizations) as a
    list of non-blank strings, whether stored as a list or JSON text."""
    return [item.strip() for item in as_list(value)
            if isinstance(item, str) and item.strip()]


def rewi_project_summary(pkg: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    try:
        return toolkit.get_action('rewi_project_summary')(
            _context(), {'id': pkg['id']})
    except (toolkit.ObjectNotFound, toolkit.NotAuthorized, KeyError):
        return None
    except Exception:
        log.exception('Project summary failed for %s', pkg.get('id'))
        return None


def rewi_project_datasets(pkg: Dict[str, Any],
                          rows: Optional[int] = None) -> Dict[str, Any]:
    """Datasets of a project the viewer can see (``count``, ``results``)."""
    return _search(datasets_fq(pkg['id']), rows or cfg.project_page_rows())


def rewi_project_papers(pkg: Dict[str, Any],
                        rows: Optional[int] = None) -> Dict[str, Any]:
    """Papers of a project, newest first."""
    return _search(papers_fq(pkg['id']), rows or cfg.project_page_rows(),
                   sort='year desc, title_string asc')


def rewi_project_rollup(pkg: Dict[str, Any]) -> Dict[str, List[str]]:
    """The project's focal taxa, states and methods, inherited from its
    datasets whose metadata is public (rollup.py)."""
    from ckanext.rewi_schemas.research import rollup
    try:
        return rollup.project_rollup(pkg['id'], pkg.get('taxa_focus') or [])
    except Exception:  # the page must render without it
        log.exception('Project roll-up failed for %s', pkg.get('id'))
        return {'taxa': as_list(pkg.get('taxa_focus')), 'states': [],
                'methods': []}


def rewi_dataset_projects(pkg: Dict[str, Any]) -> List[Dict[str, Any]]:
    """The research projects a dataset is used in, that the viewer can
    see: the project it belongs to, then the projects of papers that cite
    it. Each is the project's search dict plus ``via``: '' for its own
    project, otherwise the titles of the citing papers."""
    via: Dict[str, List[str]] = {}
    own = pkg.get(cfg.DATASET_PROJECT_FIELD)
    if own:
        via[own] = []
    papers = _search('+dataset_type:{} +{}:{}'.format(
        cfg.PAPER, cfg.list_key('related_datasets'),
        search_params.quote_value(pkg['id'])), 100)
    for paper in papers['results']:
        for project_id in as_list(paper.get(cfg.PAPER_PROJECTS_FIELD)):
            if project_id != own:
                via.setdefault(project_id, []).append(paper.get('title'))
    if not via:
        return []
    found = _search('+dataset_type:{} +id:({})'.format(
        cfg.PROJECT, ' OR '.join(search_params.quote_value(i)
                                 for i in via)), len(via))
    by_id = {p['id']: p for p in found['results']}
    return [dict(by_id[i], via=via[i]) for i in via if i in by_id]


def rewi_taxa_tree(search_facets: Dict[str, Any]) -> List[Dict[str, Any]]:
    """The Taxa checklist as a tree of taxon groups (taxon_groups.py):
    ``[{path, label, count, active, children, taxa}]`` in GROUPS order,
    ``children`` the subgroups (Mammals: Bats, Marine and Terrestrial
    Mammals), ``taxa`` the species of a group with ``name, count,
    active``. Only groups that have records in the current search."""
    from ckanext.rewi_schemas.research import taxon_groups as tg
    try:
        args = toolkit.request.args
        checked_groups = set(args.getlist('rewi_taxon_groups'))
        checked_taxa = set(args.getlist('rewi_taxa'))
    except (RuntimeError, AttributeError, TypeError):
        checked_groups, checked_taxa = set(), set()
    group_counts = {i['name']: i['count'] for i in
                    (search_facets.get('rewi_taxon_groups') or {}).get(
                        'items', [])}
    nodes: Dict[str, Dict[str, Any]] = {}
    for path in sorted(group_counts, key=tg.order_key):
        nodes[path] = {'path': path, 'label': toolkit._(tg.label(path)),
                       'count': group_counts[path],
                       'active': path in checked_groups,
                       'children': [], 'taxa': []}
    taxa = (search_facets.get('rewi_taxa') or {}).get('items', [])
    for item in sorted(taxa, key=lambda i: i['name'].lower()):
        path = tg.classify(item['name'])
        if path in nodes and not tg.is_topic(item['name']):
            nodes[path]['taxa'].append({
                'name': item['name'], 'count': item['count'],
                'active': item['name'] in checked_taxa})
    tree = []
    for path, node in nodes.items():
        parent = path.rsplit('/', 1)[0] if '/' in path else None
        if parent and parent in nodes:
            nodes[parent]['children'].append(node)
        else:
            tree.append(node)
    return tree


def _date(value: Any) -> str:
    text = str(value or '')[:10]
    return toolkit.h.render_datetime(text) if text else ''


def _link(pkg_type: str, ref: Optional[str]) -> Optional[Dict[str, str]]:
    """{text, url} for a dataset/project/organization the viewer can see."""
    if not ref:
        return None
    if pkg_type == 'organization':
        org = model.Group.get(ref)
        if org is None:
            return None
        return {'text': org.title or org.name,
                'url': toolkit.url_for('organization.read', id=org.name)}
    pkg = model.Package.get(ref)
    if pkg is None or pkg.state != 'active' or not _visible(pkg.id):
        return None
    return {'text': pkg.title or pkg.name,
            'url': toolkit.url_for('{}.read'.format(pkg.type), id=pkg.name)}


def rewi_page_header(pkg: Dict[str, Any]) -> Dict[str, Any]:
    """What the top of a dataset, project or paper page says about it:

    - ``meta``: one line of parts, each {text, url, kind}: the owning (or
      lead) organization, the project, the dates or project status;
    - ``chips``: [{label, kind, values}] for taxa, states and methods (a
      project's include its datasets', rollup.py; a dataset's method is
      its data-package type).
    """
    dataset_type = pkg.get('type') or cfg.DATASET
    meta: List[Dict[str, Any]] = []
    org = _link('organization', pkg.get('owner_org'))
    taxa: List[str] = []
    states: List[str] = []
    methods: List[str] = []
    if dataset_type == cfg.PROJECT:
        if org:
            meta.append(dict(org, kind='org', prefix=toolkit._('Lead')))
        status = pkg.get('project_status')
        if status:
            meta.append({'text': toolkit._(str(status).capitalize()),
                         'kind': 'status', 'status': status})
        start, end = _date(pkg.get('start_date')), _date(pkg.get('end_date'))
        if start and end:
            meta.append({'text': '{} – {}'.format(start, end)})
        elif start and status == 'active':
            meta.append({'text': toolkit._('Since {date}').format(date=start)})
        elif start:
            meta.append({'text': toolkit._('Started {date}').format(
                date=start)})
        rolled = rewi_project_rollup(pkg)
        taxa, states, methods = (rolled['taxa'], rolled['states'],
                                 rolled['methods'])
    else:
        if org:
            meta.append(dict(org, kind='org'))
        if dataset_type == cfg.DATASET:
            project = _link('project', pkg.get(cfg.DATASET_PROJECT_FIELD))
            if project:
                meta.append(dict(project, kind='project',
                                 prefix=toolkit._('Project')))
            start = _date(pkg.get('temporal_start'))
            end = _date(pkg.get('temporal_end'))
            if start:
                meta.append({'text': '{} – {}'.format(start, end)
                             if end else start})
            ptype = registry.get_type(pkg.get('rewi_package_type'))
            if ptype is not None:
                methods = [ptype.title]
        elif dataset_type == cfg.PAPER:
            parts = [pkg.get('journal'), pkg.get('year')]
            if any(parts):
                meta.append({'text': ', '.join(p for p in parts if p)})
        taxa = as_list(pkg.get('rewi_taxa'))
        states = as_list(pkg.get('rewi_states'))
    chips = [c for c in (
        {'label': toolkit._('Taxa'), 'kind': 'taxa', 'values': taxa},
        {'label': toolkit._('States'), 'kind': 'states', 'values': states},
        {'label': toolkit._('Methods'), 'kind': 'methods',
         'values': methods}) if c['values']]
    return {'meta': meta, 'chips': chips}


def rewi_effort_tiles(effort: Optional[Dict[str, Any]]
                      ) -> List[Dict[str, Any]]:
    """Headline numbers of a project's survey effort (rewi_project_effort):
    [{label, value}], zero counts left out."""
    if not effort or not effort.get('rows'):
        return []
    row = dict(zip(effort['columns'], effort['rows'][0]))
    tiles = []
    for key, label in (('n_datasets', 'Datasets'),
                       ('n_deployments', 'Deployments'),
                       ('camera_days', 'Camera-days'),
                       ('n_detections', 'Detections'),
                       ('n_species', 'Species'),
                       ('n_gps_fixes', 'GPS fixes'),
                       ('n_surveys', 'Plot surveys'),
                       ('survey_person_hours', 'Survey person-hours')):
        value = row.get(key)
        if value in (None, '', 0, 0.0):
            continue
        number = float(value)
        text = '{:,.0f}'.format(number) if number >= 10 or \
            number == int(number) else '{:,.1f}'.format(number)
        tiles.append({'label': toolkit._(label), 'value': text})
    return tiles


def rewi_org_stats(org: Dict[str, Any]) -> List[Dict[str, Any]]:
    """An organization's About tab stat strip: projects it leads or
    partners in, its datasets, and the species and states they cover, as
    the viewer can see them. [{label, value, url}]."""
    from ckanext.rewi_schemas.research import taxon_groups as tg
    org_id = search_params.quote_value(org['id'])
    projects = _search('+dataset_type:{} +(owner_org:{} OR {}:{})'.format(
        cfg.PROJECT, org_id, cfg.list_key('partner_org_ids'), org_id), 0)
    datasets = _search('+dataset_type:{} +owner_org:{}'.format(
        cfg.DATASET, org_id), 0)
    facets: Dict[str, Any] = {}
    try:
        facets = toolkit.get_action('package_search')(_context(), {
            'fq': '+dataset_type:{} +owner_org:{}'.format(cfg.DATASET,
                                                          org_id),
            'rows': 0, 'include_private': True, 'facet.limit': -1,
            'facet.field': [cfg.list_key('rewi_taxa'),
                            cfg.list_key('rewi_states')],
        }).get('search_facets') or {}
    except Exception:  # Solr down: the page still renders
        log.exception('Organization stats failed for %s', org.get('name'))
    species = [i for i in (facets.get(cfg.list_key('rewi_taxa')) or {}).get(
        'items', []) if not tg.is_topic(i['name'])]
    states = (facets.get(cfg.list_key('rewi_states')) or {}).get('items', [])
    return [
        {'label': toolkit._('Research projects'), 'value': projects['count'],
         'url': toolkit.url_for('rewi_research.organization_projects',
                                id=org['name'])},
        {'label': toolkit._('Datasets'), 'value': datasets['count'],
         'url': toolkit.url_for('organization.read', id=org['name'],
                                dataset_type='dataset')},
        {'label': toolkit._('Species'), 'value': len(species)},
        {'label': toolkit._('States'), 'value': len(states)},
    ]


def rewi_nav_replace(nav_html: Any, url: str, replacement: Any = '') -> Markup:
    """``nav_html`` (a page's tab bar) with the tab that links to ``url``
    replaced, or removed when ``replacement`` is empty. Lets a template
    rename, swap or drop one CKAN tab and keep the tabs other plugins add."""
    import re
    pattern = re.compile(
        r'<li[^>]*>\s*<a[^>]*href="{}"[^>]*>.*?</a>\s*</li>'.format(
            re.escape(url)), re.DOTALL)
    return Markup(pattern.sub(lambda _m: str(replacement), str(nav_html),
                              count=1))


def rewi_project_search_url(pkg: Dict[str, Any], tab: str) -> str:
    """/search filtered to one project's datasets or papers."""
    return toolkit.url_for('rewi_research.search', tab=tab,
                           research_project=pkg['id']) \
        if tab == 'datasets' else toolkit.url_for(
            'rewi_research.search', tab=tab,
            fq='{}:{}'.format(cfg.list_key('research_projects'),
                              search_params.quote_value(pkg['id'])))


def rewi_browse_counts() -> Dict[str, Optional[int]]:
    """{datasets, projects, papers, organizations} for the home page's
    Browse row: what anyone can find under each Browse tab (Public and
    Restricted Access records, visible organizations), the same for every
    visitor, so the row agrees with the home page's stat cards. Members see
    their organizations' Private records too once they open a tab; the row
    leaves them out (user decision, 2026-12-15). Each part is worked out on
    its own; one that fails is None (the link then shows no count) rather
    than breaking the home page."""
    counts: Dict[str, Optional[int]] = {
        'datasets': None, 'projects': None, 'papers': None,
        'organizations': None}
    # As an anonymous visitor: rewi_search and organization_list take the
    # viewer from the context (the hidden-org filter included).
    anonymous = {'model': model, 'session': model.Session, 'user': '',
                 'auth_user_obj': None}
    try:
        found = toolkit.get_action('rewi_search')(dict(anonymous),
                                                  {'rows': 0})
        for key in ('datasets', 'projects', 'papers'):
            counts[key] = (found.get('type_counts') or {}).get(key, 0)
    except Exception:  # noqa: BLE001 - a number on the home page
        log.exception('Browse counts: record search failed')
    try:
        counts['organizations'] = len(
            org_listing.visible_org_names(dict(anonymous)))
    except Exception:  # noqa: BLE001
        log.exception('Browse counts: organization list failed')
    return counts


def _optional_action(name: str):
    try:
        return toolkit.get_action(name)
    except KeyError:  # the providing plugin is not loaded
        return None


def rewi_project_facilities(pkg: Dict[str, Any]
                            ) -> Optional[List[Dict[str, Any]]]:
    """Mappable facilities of a project, from warehouse's public view.

    ``rewi_facility_autocomplete`` returns ``facility_code, name,
    technology, state, lon, lat`` from ``core.v_facility_public``, i.e.
    public (possibly generalised) locations only. Returns None when the
    warehouse plugin is not loaded or the project names no facilities.
    """
    codes = as_list((pkg or {}).get('rewi_facilities'))
    action = _optional_action('rewi_facility_autocomplete')
    if not codes or action is None:
        return None
    try:
        found = action(_context(), {'codes': codes, 'limit': len(codes)})
    except Exception:
        log.exception('Facility lookup failed for %s', pkg.get('id'))
        return None
    if isinstance(found, dict):
        found = found.get('results') or found.get('facilities') or []
    facilities = []
    for item in found or []:
        try:
            lon, lat = float(item['lon']), float(item['lat'])
        except (KeyError, TypeError, ValueError):
            continue
        facilities.append({
            'code': item.get('facility_code') or item.get('code') or '',
            'name': item.get('name') or '',
            'technology': item.get('technology') or '',
            'state': item.get('state') or '',
            'lon': lon, 'lat': lat,
        })
    return facilities


def rewi_facility_geojson(facilities: List[Dict[str, Any]]) -> str:
    """A FeatureCollection of facility points for the map module."""
    features = [{
        'type': 'Feature',
        'geometry': {'type': 'Point', 'coordinates': [f['lon'], f['lat']]},
        'properties': {key: f[key] for key in
                       ('code', 'name', 'technology', 'state')},
    } for f in facilities or []]
    return json.dumps({'type': 'FeatureCollection', 'features': features})


def rewi_project_map(pkg: Dict[str, Any],
                     facilities: Optional[List[Dict[str, Any]]] = None
                     ) -> Optional[Dict[str, Any]]:
    """The project page's map: its study area, its datasets' study areas
    and its facilities (access/study_area.project_map). The datasets come
    from a package_search as the viewer, so each one is already redacted
    for them; never use ignore_auth here."""
    from ckanext.rewi_schemas.access import study_area
    try:
        found = _search(datasets_fq(pkg['id']),
                        study_area.MAX_PROJECT_FEATURES + 200)
        points = json.loads(rewi_facility_geojson(facilities)) \
            if facilities else None
        return study_area.project_map(pkg, found['results'], points)
    except Exception:  # the page must render without the map
        log.exception('Project map failed for %s', pkg.get('id'))
        return None


def rewi_project_join_state(pkg: Dict[str, Any]) -> Dict[str, Any]:
    """What the project page offers the viewer for "Request to Join"
    (join.py): ``can_request``, ``pending`` (their open request),
    ``can_decide`` and ``pending_count`` (for the lead's Administrators)."""
    from ckanext.rewi_schemas.research import join
    state = {'can_request': False, 'pending': None, 'can_decide': False,
             'pending_count': 0, 'logged_in': False}
    project = links.get_project(pkg.get('id'))
    user = _viewer()
    if project is None:
        return state
    state['logged_in'] = user is not None
    try:
        state['pending'] = join.pending_for(user, project)
        state['can_request'] = state['pending'] is None and \
            join.can_request(user, project)
        state['can_decide'] = join.can_decide(user, project)
        if state['can_decide']:
            from ckanext.rewi_schemas.access import model as am
            state['pending_count'] = (
                model.Session.query(am.ProjectJoinRequest)
                .filter(am.ProjectJoinRequest.project_id == project.id,
                        am.ProjectJoinRequest.status == am.PENDING).count())
    except Exception:  # the page must render without it
        log.exception('Join state failed for %s', pkg.get('id'))
    return state


def rewi_map_available() -> bool:
    """ckanext-spatial's map assets and config helper are loaded."""
    return toolkit.h.get('get_common_map_config') is not None


def _table(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    columns: List[str] = []
    for row in rows:
        for key in row:
            if key not in columns:
                columns.append(key)
    return {'columns': columns,
            'rows': [[row.get(col) for col in columns] for row in rows]}


#: Effort columns not shown on the project page.
EFFORT_HIDDEN = ('project_id', 'available', 'audience')


def rewi_project_effort(pkg: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Survey effort from insights' ``rewi_stats_project_effort`` as a
    table ({columns, rows}), or None when there is none to show.

    The result's shape belongs to insights; a list of records, an object
    holding ``rows``/``results``, or one flat record are all accepted.
    """
    action = _optional_action('rewi_stats_project_effort')
    if action is None:
        return None
    try:
        result = action(_context(), {'project_id': pkg['id']})
    except (toolkit.ObjectNotFound, toolkit.NotAuthorized):
        return None
    except Exception:
        log.exception('Effort lookup failed for %s', pkg.get('id'))
        return None
    if isinstance(result, dict):
        rows = result.get('rows', result.get('results'))
        if rows is None:
            rows = [result]
    else:
        rows = result
    rows = [row for row in rows or [] if isinstance(row, dict)]
    # Internal columns (the project's id, the audience the mart row is
    # for) mean nothing to a reader; timestamps show as dates.
    rows = [{k: (str(v)[:10] if k.endswith('_ts') and v else v)
             for k, v in row.items() if k not in EFFORT_HIDDEN}
            for row in rows]
    return _table(rows) if rows else None


# -- search cards and facets --------------------------------------------------

def _plain_badge(kind: str, label: str) -> Markup:
    return Markup('<span class="rewi-badge rewi-badge--{}">{}</span>').format(
        kind, label)


def rewi_search_badges(pkg: Dict[str, Any]) -> Markup:
    """Type, tier and validation badges for a search card.

    Uses rewi_theme's ``rewi_type_badge``/``rewi_tier_badge`` when that
    plugin is loaded, plain text badges otherwise.
    """
    pkg = pkg or {}
    dataset_type = pkg.get('type') or cfg.DATASET
    tier = pkg.get(cfg.TIER_FIELD) or ('private' if pkg.get('private')
                                       else '')
    type_badge = toolkit.h.get('rewi_type_badge')
    tier_badge = toolkit.h.get('rewi_tier_badge')
    if type_badge is not None and tier_badge is not None:
        return Markup('').join([
            type_badge(dataset_type, pkg.get('rewi_package_type'),
                       pkg.get('rewi_package_validation_status')),
            tier_badge(tier)])
    parts = [_plain_badge('type', escape(toolkit._(
        TYPE_LABELS.get(dataset_type, dataset_type)).upper()))]
    if tier in TIER_LABELS:
        parts.append(_plain_badge('tier', escape(toolkit._(
            TIER_LABELS[tier]).upper())))
    if dataset_type == cfg.DATASET:
        status = 'unvalidated' if pkg.get('rewi_package_type') == \
            registry.UNVALIDATED else pkg.get('rewi_package_validation_status')
        if status in ('unvalidated', 'pending', 'failure'):
            parts.append(_plain_badge('validation', escape(toolkit._(
                VALIDATION_LABELS[status]).upper())))
    return Markup(' ').join(parts)


def rewi_facet_title(field: str) -> str:
    return toolkit._(FACET_TITLES.get(field, field))


def rewi_facet_label(field: str, value: str) -> str:
    """Readable facet value: type and tier names, package-type titles."""
    if field == 'dataset_type':
        return toolkit._(TYPE_LABELS.get(value, value))
    if field == 'rewi_access_tier':
        return toolkit._(TIER_LABELS.get(value, value))
    if field == 'rewi_package_validation_status':
        return toolkit._(VALIDATION_LABELS.get(value, value))
    if field == 'rewi_package_type':
        ptype = registry.get_type(value)
        if ptype is not None:
            return ptype.title
        if value == registry.UNVALIDATED:
            return toolkit._('Other data (not validated)')
    return value


def rewi_type_label(dataset_type: str) -> str:
    return toolkit._(TYPE_LABELS.get(dataset_type, dataset_type))


def rewi_tier_label(tier: str) -> str:
    return toolkit._(TIER_LABELS.get(tier, tier or ''))


def get_helpers():
    return {
        'rewi_project_choices': rewi_project_choices,
        'rewi_organization_choices': rewi_organization_choices,
        'rewi_package_ref_lines': rewi_package_ref_lines,
        'rewi_paper_citation': rewi_paper_citation,
        'rewi_doi_url': rewi_doi_url,
        'rewi_linked_packages': rewi_linked_packages,
        'rewi_org_list': rewi_org_list,
        'rewi_text_list': rewi_text_list,
        'rewi_project_summary': rewi_project_summary,
        'rewi_project_datasets': rewi_project_datasets,
        'rewi_project_map': rewi_project_map,
        'rewi_kept_partner_orgs': rewi_kept_partner_orgs,
        'rewi_project_join_state': rewi_project_join_state,
        'rewi_project_papers': rewi_project_papers,
        'rewi_project_search_url': rewi_project_search_url,
        'rewi_browse_counts': rewi_browse_counts,
        'rewi_project_rollup': rewi_project_rollup,
        'rewi_dataset_projects': rewi_dataset_projects,
        'rewi_nav_replace': rewi_nav_replace,
        'rewi_taxa_tree': rewi_taxa_tree,
        'rewi_page_header': rewi_page_header,
        'rewi_effort_tiles': rewi_effort_tiles,
        'rewi_org_stats': rewi_org_stats,
        'rewi_project_facilities': rewi_project_facilities,
        'rewi_facility_geojson': rewi_facility_geojson,
        'rewi_map_available': rewi_map_available,
        'rewi_project_effort': rewi_project_effort,
        'rewi_search_badges': rewi_search_badges,
        'rewi_facet_title': rewi_facet_title,
        'rewi_facet_label': rewi_facet_label,
        'rewi_type_label': rewi_type_label,
        'rewi_tier_label': rewi_tier_label,
    }
