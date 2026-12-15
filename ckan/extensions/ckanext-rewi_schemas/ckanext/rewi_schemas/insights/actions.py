# encoding: utf-8
"""API actions of the rewi_insights plugin (architecture.md 10.1-10.3).

==========================  ===========================  ===============
action                      reads (as wh_mart)           who
==========================  ===========================  ===============
rewi_stats_public           mart.public_stats            anyone (R24)
rewi_stats_coverage         mart.coverage_state /        anyone (R15)
                            mart.coverage_hex50k
rewi_stats_registered       mart.state_summary_          logged in (R25)
                            registered / mart.species_
                            by_region_registered
rewi_stats_project_effort   mart.project_effort          who may see the
                                                         project
rewi_org_dashboard          mart.org_* functions + CKAN  org members,
                            (dashboard.py)               sysadmins (R23)
==========================  ===========================  ===============

Mart reads are cached in Redis for ``rewi.insights.cache_seconds`` (cache.py),
keyed by action and parameters. When the Warehouse is not configured or the
marts are not built yet, the actions still answer, with ``available: false``
(and, for the public statistics, the dataset count from the search index),
so the home page and maps degrade instead of failing.
"""
import logging
import re
from typing import Any, Dict, Optional

from ckan.plugins import toolkit

from ckanext.rewi_schemas.insights import cache, dashboard, geo, queries
from ckanext.rewi_schemas.insights import config as cfg

log = logging.getLogger(__name__)

_TOKEN = re.compile(r'^[a-z0-9_]{1,64}$')
LEVELS = ('state', 'hex')
VIEWS = ('state_summary', 'species_by_region')
REGION_TYPES = ('state', 'bcr')
MAX_SPECIES_ROWS = 2000

#: Properties of a state with no coverage row (it has no data).
EMPTY_COVERAGE = {'n_datasets': 0, 'n_projects': 0, 'n_organizations': 0,
                  'n_facilities': 0, 'n_deployments': 0, 'camera_days': 0,
                  'n_species': 0}


def _error(key: str, message: str) -> toolkit.ValidationError:
    return toolkit.ValidationError({key: [message]})


def _choice(data_dict, key: str, allowed, default: str) -> str:
    value = (data_dict.get(key) or default)
    value = str(value).strip().lower()
    if value not in allowed:
        raise _error(key, toolkit._('Must be one of: {}').format(
            ', '.join(allowed)))
    return value


def _token(data_dict, key: str, default: Optional[str] = 'all'
           ) -> Optional[str]:
    """A package type / technology filter: 'all' or a lower-case key."""
    value = data_dict.get(key)
    if value in (None, ''):
        return default
    value = str(value).strip().lower()
    if not _TOKEN.match(value):
        raise _error(key, toolkit._('Not a valid value.'))
    return value


def _year(data_dict, key: str = 'year') -> int:
    value = data_dict.get(key)
    if value in (None, '', 'all', 0, '0'):
        return 0
    try:
        year = int(value)
    except (TypeError, ValueError):
        raise _error(key, toolkit._('Must be a year.')) from None
    if not 1900 <= year <= 2100:
        raise _error(key, toolkit._('Must be a year between 1900 and '
                                    '2100.'))
    return year


def _int(data_dict, key: str, default: int, maximum: int) -> int:
    try:
        value = int(data_dict.get(key, default))
    except (TypeError, ValueError):
        raise _error(key, toolkit._('Must be a number.')) from None
    return max(1, min(value, maximum))


def _available(value: Any) -> bool:
    """Cache only answers built from the marts."""
    if isinstance(value, dict):
        meta = value.get('rewi') if value.get('type') == \
            'FeatureCollection' else value
        return bool((meta or {}).get('available', True))
    return True


def thresholds(info: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """The 5/3 rule as the marts were built (``mart.build_info``), else as
    configured; with the label the pages show on suppressed cells."""
    settings = cfg.settings()
    studies = (info or {}).get('min_studies') or settings.min_studies
    owners = (info or {}).get('min_owners') or settings.min_owners
    return {'min_studies': int(studies), 'min_owners': int(owners),
            'label': toolkit._('Fewer than {studies} studies from {owners} '
                               'owners').format(studies=studies,
                                                owners=owners)}


def _freshness() -> Dict[str, Any]:
    info = queries.build_info() or {}
    return {'refreshed_at': info.get('refreshed_at'),
            'thresholds': thresholds(info)}


# -- public statistics (R24) --------------------------------------------------

def _search_count(**params) -> Optional[int]:
    """Discoverable datasets per the search index (no private ones)."""
    try:
        result = toolkit.get_action('package_search')(
            {'ignore_auth': True}, dict(
                {'rows': 0, 'include_private': False,
                 'fq': '+dataset_type:dataset'}, **params))
        return int(result.get('count') or 0)
    except Exception:  # noqa: BLE001 - no index either: say nothing
        log.debug('Search fallback for public stats failed', exc_info=True)
        return None


def _public_stats() -> Dict[str, Any]:
    try:
        stats = queries.public_stats()
    except queries.MartsUnavailable as exc:
        log.info('Public stats from the search index only: %s', exc)
        out: Dict[str, Any] = {'available': False}
        count = _search_count()
        if count is not None:
            out['datasets'] = count
        return out
    stats.update(_freshness())
    stats['available'] = True
    return stats


@toolkit.side_effect_free
def rewi_stats_public(context, data_dict):
    """Headline statistics of the portal (anonymous; R24).

    :returns: ``{available, datasets, datasets_by_tier, datasets_by_type,
        datasets_by_validation, organizations, projects, papers, states,
        facilities, species, trap_days, deployments, gps_fixes,
        refreshed_at, thresholds}``. Species, trap-days, deployments and
        GPS fixes count PUBLIC data only; the dataset numbers count PUBLIC
        and META-ONLY datasets, plus the national number of PRIVATE ones in
        ``datasets_by_tier``.
    """
    toolkit.check_access('rewi_stats_public', context, data_dict)
    return cache.cached('rewi_stats_public', {}, _public_stats,
                        cacheable=_available)


# -- coverage map (R15) -----------------------------------------------------------

def _coverage(level: str, package_type: str, technology: str, year: int,
              geometry: bool) -> Dict[str, Any]:
    meta: Dict[str, Any] = {
        'level': level,
        'filters': {'package_type': package_type, 'technology': technology,
                    'year': year},
        'available': True,
    }
    try:
        if level == 'hex':
            features = geo.hex_features(queries.coverage_hex(
                package_type, technology, year))
            if not geometry:
                for feature in features:
                    feature['geometry'] = None
        else:
            features = geo.state_features(
                queries.coverage_state(package_type, technology, year),
                empty=EMPTY_COVERAGE, include_all=True, geometry=geometry)
        meta['dimensions'] = queries.coverage_dimensions()
        meta.update(_freshness())
    except queries.MartsUnavailable as exc:
        log.info('Coverage map without data: %s', exc)
        meta['available'] = False
        features = geo.state_features([], empty=None, include_all=True,
                                      geometry=geometry) \
            if level == 'state' else []
    return geo.feature_collection(features, meta)


@toolkit.side_effect_free
def rewi_stats_coverage(context, data_dict):
    """Data coverage across the United States as GeoJSON (anonymous; R15).

    :param level: ``state`` (default; every state, with its Census 1:20m
        shape) or ``hex`` (50 km hexagons with data)
    :param package_type: a package type key, or ``all`` (default)
    :param technology: e.g. ``solar_pv``, ``wind_onshore``, or ``all``
    :param year: only data covering that year (default: all years)
    :param geometry: false to leave out the shapes (default true)
    :returns: a FeatureCollection. State properties: ``n_datasets``,
        ``n_projects``, ``n_organizations`` (PUBLIC and META-ONLY metadata),
        ``n_facilities`` (unfiltered view only), ``n_deployments``,
        ``camera_days``, ``n_species`` (PUBLIC data only). Hexagon
        properties: ``n_datasets``, ``n_facilities`` (presence). The
        ``rewi`` member holds the filters, the available filter values and
        when the data was refreshed.
    """
    toolkit.check_access('rewi_stats_coverage', context, data_dict)
    level = _choice(data_dict, 'level', LEVELS, 'state')
    package_type = _token(data_dict, 'package_type')
    technology = _token(data_dict, 'technology')
    year = _year(data_dict)
    geometry = toolkit.asbool(data_dict.get('geometry', True))
    params = {'level': level, 'package_type': package_type,
              'technology': technology, 'year': year, 'geometry': geometry}
    return cache.cached(
        'rewi_stats_coverage', params,
        lambda: _coverage(level, package_type, technology, year, geometry),
        cacheable=_available)


# -- logged-in dashboards (R25) -------------------------------------------------

def _state_summary(package_type: Optional[str], technology: Optional[str],
                   geometry: bool) -> Dict[str, Any]:
    out: Dict[str, Any] = {'view': 'state_summary', 'available': True}
    try:
        rows = queries.state_summary()
        out.update(_freshness())
    except queries.MartsUnavailable as exc:
        log.info('State summary unavailable: %s', exc)
        rows = []
        out.update(available=False, thresholds=thresholds())
    label = out['thresholds']['label']
    national = next((r for r in rows if r['level'] == 'national'), None)
    states = [r for r in rows if r['level'] == 'state']
    details = [r for r in rows if r['level'] == 'detail'
               and (not package_type or package_type == 'all'
                    or r['package_type'] == package_type)
               and (not technology or technology == 'all'
                    or r['technology'] == technology)]
    for row in states:
        row['released'] = True
    out.update(national=national, states=states, details=details)
    out['map'] = geo.feature_collection(geo.state_features(
        states, empty={'released': False, 'label': label},
        include_all=True, geometry=geometry))
    return out


def _species(region_type: str, region_id: Optional[str], limit: int
             ) -> Dict[str, Any]:
    out: Dict[str, Any] = {'view': 'species_by_region',
                           'region_type': region_type, 'available': True}
    try:
        out['rows'] = queries.species_by_region(region_type, region_id,
                                                limit)
        out.update(_freshness())
    except queries.MartsUnavailable as exc:
        log.info('Species by region unavailable: %s', exc)
        out.update(rows=[], available=False, thresholds=thresholds())
    return out


@toolkit.side_effect_free
def rewi_stats_registered(context, data_dict):
    """Dashboards for logged-in users, with the 5/3 rule (R25).

    Only PUBLIC data and data whose owners allowed aggregate use count. A
    cell is shown only when it holds at least ``min_studies`` studies from
    at least ``min_owners`` owning organizations (default 5 and 3); state
    and national totals add up released cells only.

    :param view: ``state_summary`` (default) or ``species_by_region``
    :param package_type, technology: filter the state summary's detail rows
    :param geometry: false leaves the state shapes out of ``map``
    :param region_type: ``state`` (default) or ``bcr`` (species_by_region)
    :param region_id: one state FIPS code or BCR number (species_by_region)
    :param limit: species rows, default 500, at most 2000
    :returns: state_summary: ``{view, available, thresholds, refreshed_at,
        national, states, details, map}`` where ``map`` is a
        FeatureCollection of every state with ``released`` true/false.
        species_by_region: ``{view, region_type, available, thresholds,
        refreshed_at, rows}``.
    """
    toolkit.check_access('rewi_stats_registered', context, data_dict)
    view = _choice(data_dict, 'view', VIEWS, 'state_summary')
    if view == 'state_summary':
        package_type = _token(data_dict, 'package_type', None)
        technology = _token(data_dict, 'technology', None)
        geometry = toolkit.asbool(data_dict.get('geometry', True))
        params = {'view': view, 'package_type': package_type,
                  'technology': technology, 'geometry': geometry}
        return cache.cached(
            'rewi_stats_registered', params,
            lambda: _state_summary(package_type, technology, geometry),
            cacheable=_available)
    region_type = _choice(data_dict, 'region_type', REGION_TYPES, 'state')
    region_id = data_dict.get('region_id')
    if region_id not in (None, ''):
        region_id = str(region_id).strip()
        if not re.match(r'^[0-9]{1,5}$', region_id):
            raise _error('region_id', toolkit._('Not a valid region.'))
        if region_type == 'state':
            region_id = region_id.zfill(2)
    else:
        region_id = None
    limit = _int(data_dict, 'limit', 500, MAX_SPECIES_ROWS)
    params = {'view': view, 'region_type': region_type,
              'region_id': region_id, 'limit': limit}
    return cache.cached('rewi_stats_registered', params,
                        lambda: _species(region_type, region_id, limit),
                        cacheable=_available)


# -- research projects ------------------------------------------------------------

#: What an anonymous visitor gets from mart.project_effort: PUBLIC datasets
#: only. Logged-in users get the unprefixed columns, which add datasets
#: whose owners allowed aggregate use (architecture.md 6.1: the opt-in
#: covers logged-in insights).
PROJECT_FIELDS = ('n_datasets', 'n_deployments', 'camera_days',
                  'n_detections', 'n_species', 'n_gps_fixes', 'n_surveys',
                  'survey_person_hours', 'first_ts', 'last_ts', 'state_fips')


def _project_measures(row: Optional[Dict[str, Any]], registered: bool
                      ) -> Dict[str, Any]:
    if row is None:
        return {name: (0 if name not in ('first_ts', 'last_ts', 'state_fips')
                       else ([] if name == 'state_fips' else None))
                for name in PROJECT_FIELDS}
    prefix = '' if registered else 'public_'
    return {name: row.get(prefix + name) for name in PROJECT_FIELDS}


@toolkit.side_effect_free
def rewi_stats_project_effort(context, data_dict):
    """Survey effort of one research project.

    :param project_id: the project's id or name (``id`` is accepted too)
    :returns: ``{project_id, available, audience, n_datasets,
        n_deployments, camera_days, n_detections, n_species, n_gps_fixes,
        n_surveys, survey_person_hours, first_ts, last_ts, state_fips}``
        (n_surveys and survey_person_hours: REWI Observational surveys). Anonymous visitors
        (``audience: public``) get PUBLIC datasets only; logged-in users
        (``audience: registered``) also get datasets whose owners allowed
        aggregate use. Datasets without that permission never count.
    """
    toolkit.check_access('rewi_stats_project_effort', context, data_dict)
    ref = data_dict.get('project_id') or data_dict.get('id')
    if not ref:
        raise _error('project_id', toolkit._('Missing value'))
    # The caller must be allowed to see the project (a private project is
    # its organization's business): package_show raises otherwise.
    project = toolkit.get_action('package_show')(
        {'user': context.get('user'),
         'auth_user_obj': context.get('auth_user_obj')}, {'id': ref})
    if project.get('type') != 'project':
        raise _error('project_id', toolkit._('Not a research project.'))
    registered = bool(context.get('user'))
    out: Dict[str, Any] = {'project_id': project['id'], 'available': True,
                           'audience': 'registered' if registered
                           else 'public'}

    def compute():
        try:
            return {'row': queries.project_effort(project['id'])}
        except queries.MartsUnavailable:
            return {'row': None, 'available': False}

    result = cache.cached('rewi_stats_project_effort',
                          {'project_id': project['id']}, compute,
                          cacheable=_available)
    out['available'] = result.get('available', True)
    out.update(_project_measures(result.get('row'), registered))
    return out


# -- organization dashboard (R23) -----------------------------------------------

@toolkit.side_effect_free
def rewi_org_dashboard(context, data_dict):
    """Everything an organization sees about its contributions (R23).

    :param org_id: organization id or name (``id`` is accepted too)
    :returns: see ``dashboard.build``: ``{organization, role, datasets,
        contribution, warehouse, requests, grants, downloads, page_views,
        activity, generated_at}``. Parts the caller's role may not see (the
        request queues for Viewers) are ``null``.
    """
    toolkit.check_access('rewi_org_dashboard', context, data_dict)
    ref = data_dict.get('org_id') or data_dict.get('id')
    org = toolkit.get_action('organization_show')(
        dict(context), {'id': ref, 'include_datasets': False,
                        'include_users': False, 'include_extras': False})
    return cache.jsonable(dashboard.build(context, org))


def get_actions() -> Dict[str, Any]:
    return {
        'rewi_stats_public': rewi_stats_public,
        'rewi_stats_coverage': rewi_stats_coverage,
        'rewi_stats_registered': rewi_stats_registered,
        'rewi_stats_project_effort': rewi_stats_project_effort,
        'rewi_org_dashboard': rewi_org_dashboard,
    }
