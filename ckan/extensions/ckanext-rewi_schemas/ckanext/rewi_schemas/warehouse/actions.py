# encoding: utf-8
"""API actions and auth functions of the rewi_warehouse plugin.

==============================  =============================  ===========
action                          reads (role)                   who
==============================  =============================  ===========
rewi_warehouse_load_list        lineage.load_run (wh_loader)   org members
                                                                and sysadmins
rewi_facility_autocomplete      core.v_facility_public          anyone
                                (wh_mart)
rewi_facility_dossier           core.facility_dossier*          sysadmins
                                (wh_dossier)
==============================  =============================  ===========

``rewi_warehouse_load_list`` feeds component access's governance tab
(R12) and the org dashboard; ``rewi_facility_autocomplete`` feeds the
facility-code inputs and project maps (component research). Facilities
marked ``location_confidential`` never appear in the autocomplete.
"""
import json
from typing import Any, Dict, List

import sqlalchemy as sa

import ckan.authz as authz
import ckan.model as model
from ckan.plugins import toolkit

from ckanext.rewi_schemas.warehouse import config as wh_config
from ckanext.rewi_schemas.warehouse import db, dossier

MAX_AUTOCOMPLETE = 50
MAX_LOADS = 200


def _package(ref: str) -> model.Package:
    pkg = model.Package.get(ref) if ref else None
    if pkg is None:
        raise toolkit.ObjectNotFound(toolkit._('Dataset not found'))
    return pkg


def _int(data_dict, key, default, maximum):
    try:
        value = int(data_dict.get(key, default))
    except (TypeError, ValueError):
        raise toolkit.ValidationError(
            {key: [toolkit._('Must be a number')]}) from None
    return max(1, min(value, maximum))


def _engine(name: str):
    try:
        return db.get_engine(name)
    except db.WarehouseNotConfigured:
        raise toolkit.ValidationError({'warehouse': [toolkit._(
            'The Wildlife Evidence Warehouse is not configured.')]}) from None


def _jsonable(row: Dict[str, Any]) -> Dict[str, Any]:
    return json.loads(json.dumps(row, default=str))


# -- actions ---------------------------------------------------------------------

@toolkit.side_effect_free
def rewi_warehouse_load_list(context, data_dict):
    """Warehouse load runs of one dataset, newest first.

    :param package_id: dataset id or name
    :param limit: at most this many runs (default 50, max 200)
    :param include_resources: also list each run's archived inputs
        (resource id, role, sha256, size) (default False)
    :returns: list of load runs (load_id, status, fingerprint, row_counts,
        warnings, triggered_by, started_at, finished_at, ckan_activity_id...)
    """
    package_id = toolkit.get_or_bust(data_dict, 'package_id')
    pkg = _package(package_id)
    toolkit.check_access('rewi_warehouse_load_list', context,
                         {'package_id': pkg.id})
    limit = _int(data_dict, 'limit', 50, MAX_LOADS)
    include = toolkit.asbool(data_dict.get('include_resources', False))
    with _engine('loader').connect() as conn:
        runs = [dict(row) for row in conn.execute(sa.text(
            'SELECT load_id, package_id::text AS package_id, package_type, '
            'type_version, mapping_version, fingerprint, status, started_at, '
            'finished_at, row_counts, warnings, triggered_by, '
            'ckan_activity_id FROM lineage.load_run WHERE package_id = '
            'CAST(:p AS uuid) ORDER BY load_id DESC LIMIT :n'),
            {'p': pkg.id, 'n': limit}).mappings()]
        if include and runs:
            versions: Dict[int, List[Dict[str, Any]]] = {}
            for row in conn.execute(sa.text(
                    'SELECT load_id, resource_id::text AS resource_id, role, '
                    'sha256, size, validation_status, schema_key FROM '
                    'lineage.resource_version WHERE load_id = ANY(:ids) '
                    'ORDER BY role'),
                    {'ids': [r['load_id'] for r in runs]}).mappings():
                item = dict(row)
                versions.setdefault(item.pop('load_id'), []).append(item)
            for run in runs:
                run['resources'] = versions.get(run['load_id'], [])
    return [_jsonable(run) for run in runs]


@toolkit.side_effect_free
def rewi_facility_autocomplete(context, data_dict):
    """Public facility locations for pickers and maps.

    :param q: text matched against facility code and name (optional)
    :param codes: facility codes to return (list or comma-separated)
    :param limit: default 10, max 50
    :returns: ``[{facility_code, name, technology, state, lon, lat}]``
        from ``core.v_facility_public``: confidential facilities are left
        out entirely, so no exact location of theirs is ever returned.
    """
    toolkit.check_access('rewi_facility_autocomplete', context, data_dict)
    query = (data_dict.get('q') or '').strip()
    codes = data_dict.get('codes') or []
    if isinstance(codes, str):
        codes = codes.split(',')
    codes = sorted({str(c).strip().upper() for c in codes if str(c).strip()})
    limit = _int(data_dict, 'limit', 10, MAX_AUTOCOMPLETE)
    if not query and not codes:
        return []
    where, params = [], {'n': limit}
    if codes:
        where.append('facility_code = ANY(:codes)')
        params['codes'] = codes
    if query:
        where.append('(facility_code ILIKE :pattern OR name ILIKE :pattern)')
        escaped = (query.replace('\\', '\\\\').replace('%', '\\%')
                   .replace('_', '\\_'))
        params['pattern'] = '%{}%'.format(escaped)
        params['prefix'] = '{}%'.format(escaped)
        params['q'] = query
    # Exact code first, then codes starting with the text, then the rest.
    order = ('CASE WHEN upper(facility_code) = upper(:q) THEN 0 WHEN '
             'facility_code ILIKE :prefix THEN 1 ELSE 2 END, '
             if query else '') + 'facility_code'
    with _engine('mart').connect() as conn:
        rows = conn.execute(sa.text(
            'SELECT facility_code, name, technology, state, lon, lat FROM '
            'core.v_facility_public WHERE {} ORDER BY {} LIMIT :n'.format(
                ' OR '.join(where), order)), params).mappings()
        return [{'facility_code': r['facility_code'], 'name': r['name'],
                 'technology': r['technology'], 'state': r['state'],
                 'lon': r['lon'], 'lat': r['lat']} for r in rows]


@toolkit.side_effect_free
def rewi_facility_dossier(context, data_dict):
    """Everything the Warehouse holds about one facility (R3).

    :param facility_code: the facility code (or facility id)
    :param domain: optional; also return the rows of one domain
        (``camtrap_observations``, ``camtrap_deployments``, ``gps_fixes``,
        ``tag_deployments``, ``characteristic_versions``,
        ``infrastructure_units``, ``operations_events``,
        ``plot_surveys``, ``plot_person_hours``, ``plot_observations``,
        ``sampling_locations``, ``papers``, ``unvalidated_blobs``)
    :param limit: rows of the domain (default rewi.warehouse.
        dossier_detail_limit)
    :returns: ``{facility, counts: [{measure, label, value}], rows?}``
    """
    toolkit.check_access('rewi_facility_dossier', context, data_dict)
    code = toolkit.get_or_bust(data_dict, 'facility_code')
    domain = data_dict.get('domain')
    default_limit = wh_config.int_option(wh_config.PREFIX +
                                         'dossier_detail_limit')
    limit = _int(data_dict, 'limit', default_limit, 5000)
    if domain and domain not in dossier.DOMAINS:
        raise toolkit.ValidationError({'domain': [toolkit._(
            'Unknown domain')]})
    with _engine('dossier').connect() as conn:
        counts = dossier.counts(conn, code)
        if counts is None:
            raise toolkit.ObjectNotFound(toolkit._('Facility not found'))
        facility = (dossier.detail(conn, code, 'facility', 1) or [None])[0]
        result = {'facility': facility, 'counts': counts}
        if domain:
            result['domain'] = domain
            result['rows'] = dossier.detail(conn, code, domain, limit)
    return _jsonable(result)


def get_actions():
    return {
        'rewi_warehouse_load_list': rewi_warehouse_load_list,
        'rewi_facility_autocomplete': rewi_facility_autocomplete,
        'rewi_facility_dossier': rewi_facility_dossier,
    }


# -- auth ------------------------------------------------------------------------

def _user(context):
    return context.get('auth_user_obj') or (
        model.User.get(context['user']) if context.get('user') else None)


def load_list_auth(context, data_dict):
    """Members of the owning organization, in any role (sysadmins pass
    before this runs)."""
    pkg = model.Package.get(data_dict.get('package_id') or
                            data_dict.get('id') or '')
    user = _user(context)
    if pkg is None or user is None or not pkg.owner_org:
        return {'success': False,
                'msg': toolkit._('Only members of the owning organization '
                                 'can see Warehouse loads.')}
    if authz.has_user_permission_for_group_or_org(pkg.owner_org, user.name,
                                                  'read'):
        return {'success': True}
    return {'success': False,
            'msg': toolkit._('Only members of the owning organization can '
                             'see Warehouse loads.')}


@toolkit.auth_allow_anonymous_access
def facility_autocomplete_auth(context, data_dict):
    return {'success': True}


def facility_dossier_auth(context, data_dict):
    # Sysadmins never reach an auth function; everyone else is refused.
    return {'success': False,
            'msg': toolkit._('Only sysadmins can open facility dossiers.')}


def get_auth_functions():
    return {
        'rewi_warehouse_load_list': load_list_auth,
        'rewi_facility_autocomplete': facility_autocomplete_auth,
        'rewi_facility_dossier': facility_dossier_auth,
    }
