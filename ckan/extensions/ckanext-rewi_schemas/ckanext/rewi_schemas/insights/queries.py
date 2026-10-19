# encoding: utf-8
"""Reads of the ``mart.*`` views and functions as ``wh_mart``.

CKAN web only ever holds the wh_mart role here (architecture.md 1.4): it
can SELECT the marts (not ``mart.sim_training_set``) and EXECUTE the
``mart.org_*`` functions, nothing else. The statement timeout of that role
(``rewi.warehouse.statement_timeout_ms``) bounds every query.

Every function raises :class:`MartsUnavailable` when the Warehouse is not
configured or the marts have not been built yet, so callers can show "not
available yet" instead of an error page. Parameters are validated by the
actions; values only ever reach SQL as bind parameters.
"""
import logging
from typing import Any, Dict, List, Optional

import sqlalchemy as sa

log = logging.getLogger(__name__)

#: PostgreSQL SQLSTATEs that mean "the marts are not there (yet)".
_ABSENT = {'42P01',  # undefined_table
           '42883',  # undefined_function
           '3F000'}  # invalid_schema_name


class MartsUnavailable(RuntimeError):
    """The Warehouse is not configured, or the marts are not built yet."""


def _engine():
    from ckanext.rewi_schemas.warehouse import db
    try:
        return db.get_engine('mart')
    except db.WarehouseNotConfigured as exc:
        raise MartsUnavailable(str(exc)) from None


def _rows(sql: str, params: Optional[Dict[str, Any]] = None
          ) -> List[Dict[str, Any]]:
    try:
        with _engine().connect() as conn:
            return [dict(row) for row in
                    conn.execute(sa.text(sql), params or {}).mappings()]
    except sa.exc.DBAPIError as exc:
        code = getattr(getattr(exc, 'orig', None), 'pgcode', None)
        if code in _ABSENT:
            raise MartsUnavailable('The marts are not built yet: run `ckan '
                                   'rewi-insights refresh-marts`') from None
        raise


def _first(sql: str, params: Optional[Dict[str, Any]] = None
           ) -> Optional[Dict[str, Any]]:
    rows = _rows(sql, params)
    return rows[0] if rows else None


def build_info() -> Optional[Dict[str, Any]]:
    """Thresholds and freshness of the marts (``mart.build_info``)."""
    return _first('SELECT min_studies, min_owners, created_at, refreshed_at '
                  'FROM mart.build_info WHERE id = 1')


def public_stats() -> Dict[str, Any]:
    row = _first('SELECT * FROM mart.public_stats WHERE id = 1')
    if row is None:
        raise MartsUnavailable('mart.public_stats is empty')
    row.pop('id', None)
    return row


_FILTER = ('package_type = :package_type AND technology = :technology '
           'AND year = :year')


def coverage_state(package_type: str = 'all', technology: str = 'all',
                   year: int = 0) -> List[Dict[str, Any]]:
    return _rows(
        'SELECT state_fips, stusps, state, n_datasets, n_projects, '
        'n_organizations, n_facilities, n_deployments, camera_days, '
        'n_species FROM mart.coverage_state WHERE ' + _FILTER +
        ' ORDER BY state_fips',
        {'package_type': package_type, 'technology': technology,
         'year': year})


def coverage_hex(package_type: str = 'all', technology: str = 'all',
                 year: int = 0) -> List[Dict[str, Any]]:
    return _rows(
        'SELECT hex_i, hex_j, n_datasets, n_facilities, '
        'ST_AsGeoJSON(geom, 4) AS geom FROM mart.coverage_hex50k WHERE ' +
        _FILTER + ' ORDER BY hex_i, hex_j',
        {'package_type': package_type, 'technology': technology,
         'year': year})


def coverage_dimensions() -> Dict[str, List[Any]]:
    """The filter values that exist, for the map's select boxes."""
    rows = _rows(
        "SELECT 'package_type' AS dim, package_type AS value FROM "
        "mart.coverage_state WHERE package_type <> 'all' GROUP BY 2 "
        "UNION ALL SELECT 'technology', technology FROM mart.coverage_state "
        "WHERE technology <> 'all' GROUP BY 2 "
        "UNION ALL SELECT 'year', year::text FROM mart.coverage_state "
        "WHERE year <> 0 GROUP BY 2")
    out: Dict[str, List[Any]] = {'package_type': [], 'technology': [],
                                 'year': []}
    for row in rows:
        value = int(row['value']) if row['dim'] == 'year' else row['value']
        out[row['dim']].append(value)
    for values in out.values():
        values.sort()
    return out


def state_summary(package_type: Optional[str] = None,
                  technology: Optional[str] = None
                  ) -> List[Dict[str, Any]]:
    """Released rows of ``mart.state_summary_registered``: every level, or
    the detail rows of one package type / technology."""
    sql = ('SELECT level, state_fips, stusps, state, package_type, '
           'technology, n_studies, n_owners, n_datasets, n_deployments, '
           'camera_days FROM mart.state_summary_registered')
    params: Dict[str, Any] = {}
    clauses = []
    if package_type:
        clauses.append('package_type = :package_type')
        params['package_type'] = package_type
    if technology:
        clauses.append('technology = :technology')
        params['technology'] = technology
    if clauses:
        sql += ' WHERE ' + ' AND '.join(clauses)
    return _rows(sql + " ORDER BY level = 'national' DESC, state, "
                       "package_type, technology", params)


def species_by_region(region_type: str = 'state',
                      region_id: Optional[str] = None,
                      limit: int = 500) -> List[Dict[str, Any]]:
    sql = ('SELECT region_type, region_id, region_code, region_name, '
           'scientific_name, taxon_id, vernacular_en, taxon_class, '
           'n_studies, n_owners, n_deployments, detections, '
           'region_camera_days, detections_per_100_days FROM '
           'mart.species_by_region_registered WHERE region_type = :rt')
    params: Dict[str, Any] = {'rt': region_type, 'n': limit}
    if region_id:
        sql += ' AND region_id = :rid'
        params['rid'] = region_id
    return _rows(sql + ' ORDER BY region_name, detections DESC, '
                       'scientific_name LIMIT :n', params)


def project_effort(project_id: str) -> Optional[Dict[str, Any]]:
    return _first('SELECT * FROM mart.project_effort WHERE project_id = '
                  'CAST(:p AS uuid)', {'p': project_id})


def org_load_status(org_id: str) -> List[Dict[str, Any]]:
    return _rows('SELECT * FROM mart.org_load_status(CAST(:o AS uuid))',
                 {'o': org_id})


def org_row_counts(org_id: str) -> List[Dict[str, Any]]:
    return _rows('SELECT package_id::text AS package_id, measure, value '
                 'FROM mart.org_row_counts(CAST(:o AS uuid))', {'o': org_id})


def org_unresolved_facility(org_id: str) -> List[Dict[str, Any]]:
    return _rows('SELECT package_id::text AS package_id, package_name, '
                 'role, value, n_rows, suggested_facility_code, created_at '
                 'FROM mart.org_unresolved_facility(CAST(:o AS uuid))',
                 {'o': org_id})
