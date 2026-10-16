# encoding: utf-8
"""Opt-in seeding of core.facility from the USGS facility databases.

``ckan rewi-warehouse seed-facilities --uswtdb --uspvdb`` (architecture.md
1.6). Both databases are published by the U.S. Geological Survey as public
domain data (USWTDB: Hoen et al., United States Wind Turbine Database;
USPVDB: Fujita et al., United States Large-Scale Solar Photovoltaic
Database); cite them when results built on these locations are published.
Nothing is seeded unless an operator asks for it.

- USWTDB lists turbines: they are grouped into one facility per project
  (EIA plant id, else project name) and state, located at the turbines'
  centre, with the turbines' convex hull plus 250 m as the footprint.
- USPVDB lists one row per solar facility, located at its centroid.

Codes are ``WND-<ST>-E<eia_id>`` / ``SOL-<ST>-E<eia_id>``, or ``...-U<id>``
without an EIA id, and the EIA and USGS ids become aliases (``EIA-65511``,
``USPVDB-400011``), so packages that cite them resolve (alias step). Rows a
REWI facility package registered are never overwritten.
"""
import csv
import hashlib
import io
import logging
import os
import tempfile
import urllib.request
import zipfile
from typing import Dict, Iterable, Iterator, List, Optional

import sqlalchemy as sa

log = logging.getLogger(__name__)

BUFFER_M = 250
LICENCE_NOTE = ('USGS public-domain data (USWTDB / USPVDB). Cite the '
                'databases when publishing results based on them.')


def download(url: str, timeout: int = 300) -> str:
    """Fetch ``url`` to a temporary file and return its path; the sha256 is
    logged so the vintage that was loaded is on record."""
    handle, path = tempfile.mkstemp(suffix='.zip', prefix='rewi-seed-')
    digest = hashlib.sha256()
    request = urllib.request.Request(url, headers={
        'User-Agent': 'rewi-data-portal'})
    with os.fdopen(handle, 'wb') as out, \
            urllib.request.urlopen(request, timeout=timeout) as response:
        for chunk in iter(lambda: response.read(1 << 20), b''):
            digest.update(chunk)
            out.write(chunk)
    log.info('Downloaded %s (sha256 %s)', url, digest.hexdigest())
    return path


def csv_rows(zip_path: str) -> Iterator[Dict[str, str]]:
    """Rows of the (first) CSV inside a zip, BOM-tolerant."""
    with zipfile.ZipFile(zip_path) as archive:
        names = sorted(n for n in archive.namelist()
                       if n.lower().endswith('.csv'))
        if not names:
            raise ValueError('{} holds no CSV file'.format(zip_path))
        with archive.open(names[0]) as raw:
            reader = csv.DictReader(io.TextIOWrapper(raw, 'utf-8-sig'))
            for row in reader:
                yield {k.strip(): (v or '').strip() for k, v in row.items()
                       if k}


def _float(value: str) -> Optional[float]:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number == number else None


def _int(value: str) -> Optional[int]:
    number = _float(value)
    return int(number) if number is not None else None


def _code(prefix: str, state: str, eia_id: Optional[int],
          fallback: str) -> str:
    state = (state or 'XX').upper()[:2]
    if eia_id:
        return '{}-{}-E{}'.format(prefix, state, eia_id)
    return '{}-{}-U{}'.format(prefix, state, fallback)


def uswtdb_facilities(rows: Iterable[Dict[str, str]],
                      states: Optional[List[str]] = None) -> List[Dict]:
    """One facility per (state, EIA plant id or project name)."""
    groups: Dict[tuple, Dict] = {}
    for row in rows:
        state = row.get('t_state', '').upper()
        if states and state not in states:
            continue
        lon, lat = _float(row.get('xlong')), _float(row.get('ylat'))
        if lon is None or lat is None:
            continue
        eia_id = _int(row.get('eia_id'))
        name = row.get('p_name') or 'Unnamed wind project'
        key = (state, eia_id or name.lower())
        group = groups.setdefault(key, {
            'state': state, 'eia_id': eia_id, 'name': name,
            'capacity_mw': None, 'offshore': False, 'case_ids': [],
            'points': [], 'project_ids': set()})
        group['case_ids'].append(_int(row.get('case_id')))
        group['points'].append((lon, lat))
        group['offshore'] = group['offshore'] or row.get('t_offshore') == '1'
        if row.get('usgs_pr_id'):
            group['project_ids'].add(row['usgs_pr_id'])
        cap = _float(row.get('p_cap'))
        if cap is not None:
            group['capacity_mw'] = cap
    facilities = []
    for group in groups.values():
        case_ids = sorted(c for c in group['case_ids'] if c is not None)
        fallback = (sorted(group['project_ids']) or [str(case_ids[0])
                                                    if case_ids else '0'])[0]
        aliases = ['USWTDB-PR-{}'.format(p) for p in sorted(
            group['project_ids'])]
        if group['eia_id']:
            aliases.append('EIA-{}'.format(group['eia_id']))
        facilities.append({
            'facility_code': _code('WND', group['state'], group['eia_id'],
                                   fallback),
            'name': group['name'],
            'technology': 'wind_offshore' if group['offshore']
            else 'wind_onshore',
            'capacity_mw': group['capacity_mw'],
            'lons': [p[0] for p in group['points']],
            'lats': [p[1] for p in group['points']],
            'uswtdb_ids': case_ids,
            'uspvdb_id': None,
            'source': 'uswtdb',
            'aliases': aliases,
        })
    return facilities


def uspvdb_facilities(rows: Iterable[Dict[str, str]],
                      states: Optional[List[str]] = None) -> List[Dict]:
    facilities = []
    for row in rows:
        state = row.get('p_state', '').upper()
        if states and state not in states:
            continue
        lon, lat = _float(row.get('xlong')), _float(row.get('ylat'))
        case_id = _int(row.get('case_id'))
        if lon is None or lat is None or case_id is None:
            continue
        eia_id = _int(row.get('eia_id'))
        aliases = ['USPVDB-{}'.format(case_id)]
        if eia_id:
            aliases.append('EIA-{}'.format(eia_id))
        facilities.append({
            'facility_code': _code('SOL', state, eia_id, str(case_id)),
            'name': row.get('p_name') or 'Unnamed solar facility',
            'technology': 'solar_pv',
            'capacity_mw': _float(row.get('p_cap_ac')),
            'lons': [lon], 'lats': [lat],
            'uswtdb_ids': None, 'uspvdb_id': case_id,
            'source': 'uspvdb', 'aliases': aliases,
        })
    return facilities


_UPSERT = sa.text("""
    INSERT INTO core.facility AS f (facility_code, name, technology,
        capacity_mw, status, geom, centroid, uswtdb_ids, uspvdb_id, source)
    SELECT :facility_code, :name, :technology, :capacity_mw, 'operating',
           CASE WHEN cardinality(CAST(:lons AS float8[])) > 1 THEN
               ST_Multi(ST_Buffer(ST_ConvexHull(ST_Transform(ST_Collect(ARRAY(
                   SELECT ST_SetSRID(ST_MakePoint(x, y), 4326)
                     FROM unnest(CAST(:lons AS float8[]),
                                 CAST(:lats AS float8[])) AS p(x, y))), 5070)),
                   :buffer))
           END,
           ST_SetSRID(ST_MakePoint(
               (SELECT avg(x) FROM unnest(CAST(:lons AS float8[])) x),
               (SELECT avg(y) FROM unnest(CAST(:lats AS float8[])) y)), 4326),
           CAST(:uswtdb_ids AS integer[]), :uspvdb_id, :source
    ON CONFLICT (facility_code) DO UPDATE SET
        name = EXCLUDED.name, technology = EXCLUDED.technology,
        capacity_mw = EXCLUDED.capacity_mw, geom = EXCLUDED.geom,
        centroid = EXCLUDED.centroid,
        uswtdb_ids = coalesce(EXCLUDED.uswtdb_ids, f.uswtdb_ids),
        uspvdb_id = coalesce(EXCLUDED.uspvdb_id, f.uspvdb_id),
        source = EXCLUDED.source
    WHERE f.source <> 'package'
    RETURNING facility_id
""")


def upsert(conn, facilities: Iterable[Dict]) -> Dict[str, int]:
    """Write seeded facilities; returns counts. Package-registered codes
    are skipped (but get the USGS ids as aliases)."""
    stats = {'written': 0, 'skipped': 0}
    for item in facilities:
        params = dict(item, buffer=BUFFER_M)
        facility_id = conn.execute(_UPSERT, params).scalar()
        if facility_id is None:
            stats['skipped'] += 1
            facility_id = conn.execute(sa.text(
                'SELECT facility_id FROM core.facility WHERE facility_code = '
                ':c'), {'c': item['facility_code']}).scalar()
            if item.get('uswtdb_ids') or item.get('uspvdb_id'):
                conn.execute(sa.text(
                    'UPDATE core.facility SET uswtdb_ids = coalesce('
                    'CAST(:w AS integer[]), uswtdb_ids), uspvdb_id = '
                    'coalesce(:p, uspvdb_id) WHERE facility_id = :f'),
                    {'w': item.get('uswtdb_ids'), 'p': item.get('uspvdb_id'),
                     'f': facility_id})
        else:
            stats['written'] += 1
        for alias in item.get('aliases') or []:
            conn.execute(sa.text(
                'INSERT INTO core.facility_alias (facility_id, alias) VALUES '
                '(:f, :a) ON CONFLICT DO NOTHING'),
                {'f': facility_id, 'a': alias})
    return stats


def seed(engine, which: Iterable[str], urls: Dict[str, str],
         states: Optional[List[str]] = None,
         files: Optional[Dict[str, str]] = None) -> Dict[str, Dict[str, int]]:
    """Seed the requested sources (``uswtdb``, ``uspvdb``); ``files`` maps a
    source to an already-downloaded zip (tests, air-gapped hosts)."""
    builders = {'uswtdb': uswtdb_facilities, 'uspvdb': uspvdb_facilities}
    results = {}
    for source in which:
        path = (files or {}).get(source)
        downloaded = None
        if not path:
            path = downloaded = download(urls[source])
        try:
            facilities = builders[source](csv_rows(path), states)
            with engine.begin() as conn:
                results[source] = upsert(conn, facilities)
        finally:
            if downloaded:
                os.unlink(downloaded)
    return results
