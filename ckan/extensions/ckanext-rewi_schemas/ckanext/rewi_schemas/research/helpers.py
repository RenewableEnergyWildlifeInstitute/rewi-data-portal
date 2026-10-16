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
from ckanext.rewi_schemas.research import links, search_params
from ckanext.rewi_schemas.research.actions import datasets_fq, papers_fq
from ckanext.rewi_schemas.research.citation import format_citation
from ckanext.rewi_schemas.research.doi import doi_url
from ckanext.rewi_schemas.research.indexing import as_list, as_records

log = logging.getLogger(__name__)

ROLE_LABELS = {
    'PI': 'Principal investigator',
    'Co-I': 'Co-investigator',
    'Data Manager': 'Data manager',
    'Field Lead': 'Field lead',
    'Contributor': 'Contributor',
}

TYPE_LABELS = {cfg.DATASET: 'Dataset', cfg.PROJECT: 'Project',
               cfg.PAPER: 'Paper'}
TIER_LABELS = {'public': 'Public', 'meta_only': 'Metadata only',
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


def rewi_organization_choices(field: Optional[Dict[str, Any]] = None
                              ) -> List[Dict[str, str]]:
    """Every active organization (partner organizations of a project).

    Organization names and titles are public in CKAN, so listing them all
    reveals nothing.
    """
    rows = model.Session.query(model.Group.id, model.Group.title,
                               model.Group.name).filter(
        model.Group.is_organization.is_(True),
        model.Group.state == 'active').order_by(model.Group.title)
    return [{'value': row.id, 'label': row.title or row.name}
            for row in rows]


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
    query = model.Session.query(model.Package.id).filter(
        model.Package.id.in_(ids), model.Package.state == 'active')
    if dataset_type:
        query = query.filter(model.Package.type == dataset_type)
    active = {row[0] for row in query}
    if not active:
        return {'visible': [], 'restricted': 0}
    found = _search(links.ids_fq('id', sorted(active)), len(active),
                    fl=['id', 'name', 'title', 'type'])
    visible = sorted(found.get('results') or [],
                     key=lambda pkg: (pkg.get('title') or '').lower())
    return {'visible': visible,
            'restricted': max(len(active) - len(visible), 0)}


def rewi_org_list(ids: Any) -> List[Dict[str, str]]:
    """{name, title} of the organizations with these ids, in title order."""
    ids = as_list(ids)
    if not ids:
        return []
    rows = model.Session.query(model.Group.name, model.Group.title).filter(
        model.Group.id.in_(ids), model.Group.state == 'active').order_by(
        model.Group.title)
    return [{'name': row.name, 'title': row.title or row.name}
            for row in rows]


def rewi_project_people(pkg: Dict[str, Any]) -> List[Dict[str, Any]]:
    """People listed on a project, with their role labels.

    Users that no longer exist are left out. ``name`` is only for building
    a profile link; templates link it only for logged-in viewers, because
    user pages are not public (public_user_details = false).
    """
    people = []
    for record in as_records((pkg or {}).get(cfg.MEMBERS_FIELD)):
        user = links.get_user(str(record.get('user') or ''))
        if user is None:
            continue
        role = record.get('role') or ''
        people.append({
            'name': user.name,
            'display_name': user.display_name,
            'role': role,
            'role_label': toolkit._(ROLE_LABELS.get(role, role)) if role
            else '',
        })
    return people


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


def rewi_project_search_url(pkg: Dict[str, Any], tab: str) -> str:
    """/search filtered to one project's datasets or papers."""
    return toolkit.url_for('rewi_research.search', tab=tab,
                           research_project=pkg['id']) \
        if tab == 'datasets' else toolkit.url_for(
            'rewi_research.search', tab=tab,
            fq='{}:{}'.format(cfg.list_key('research_projects'),
                              search_params.quote_value(pkg['id'])))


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
        'rewi_project_people': rewi_project_people,
        'rewi_project_summary': rewi_project_summary,
        'rewi_project_datasets': rewi_project_datasets,
        'rewi_project_papers': rewi_project_papers,
        'rewi_project_search_url': rewi_project_search_url,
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
