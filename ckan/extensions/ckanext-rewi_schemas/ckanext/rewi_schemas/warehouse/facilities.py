# encoding: utf-8
"""Facility resolution (architecture.md 1.6).

Each row that can be linked to a facility (a camera deployment, a tag
deployment, an effort or operations row) is resolved by trying, in order:

1. ``explicit``: the manifest's ``facility_resolution.explicit`` field
   matched by its ``pattern`` (e.g. Camtrap ``deploymentGroups`` holding
   ``facility:SOL-TX-0042``) names a known ``core.facility.facility_code``;
2. ``alias``: that value (or the code it yields) is a known
   ``core.facility_alias``, or the dataset's ``rewi_facilities`` names the
   facility by code or alias (the only one listed, or the nearest listed
   one to the row);
3. ``spatial``: the row's point lies within ``spatial_match_m`` (manifest,
   else ``rewi.warehouse.spatial_match_m``, default 2000 m) of a facility
   footprint (or its centroid when there is no footprint); the nearest wins;
4. ``none``: the value is recorded in ``lineage.unresolved_facility`` for
   the org dashboard's review queue, with the nearest facility within ten
   times the match distance as a suggestion.

EIA plant codes are aliases of the form ``EIA-<code>`` (written by
seeding and by a facility package's ``eia_plant_code``), so a reference
names a facility by its EIA plant code as ``EIA-65511`` (``facility:EIA-65511``
in Camtrap ``deploymentGroups``) and resolves at the alias step. A bare
number is not read as an EIA code: digits alone are also a valid facility
code and a common site or plot id.

The decision per row lands in a temporary table the mapping joins on
``_src_row``; ``facility_match`` records which step matched.
"""
import re
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

import sqlalchemy as sa

EXPLICIT, ALIAS, SPATIAL, NONE = 'explicit', 'alias', 'spatial', 'none'
METHODS = (EXPLICIT, ALIAS, SPATIAL, NONE)
SUGGESTION_FACTOR = 10


@dataclass
class Candidate:
    """One row to resolve."""
    src_row: int
    value: Optional[str] = None
    lon: Optional[float] = None
    lat: Optional[float] = None
    code: Optional[str] = None
    facility_id: Optional[str] = None
    method: str = NONE


@dataclass
class Resolution:
    """Result for one staging table."""
    table: str
    rows: List[Candidate] = field(default_factory=list)

    def counts(self) -> Dict[str, int]:
        result = {method: 0 for method in METHODS}
        for row in self.rows:
            result[row.method] += 1
        return result

    def unresolved(self) -> List[Candidate]:
        return [row for row in self.rows if row.method == NONE]


def extract_code(value: Optional[str], pattern: Optional[str]
                 ) -> Optional[str]:
    """The facility code a field value names, per the manifest pattern.

    The pattern's named group ``code`` (or its first group, or the whole
    match) is the code. Codes are upper-cased, as ``rewi_facilities`` codes
    are. Python syntax is used, so ``(?P<code>...)`` works as documented.
    """
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    if not pattern:
        return text.upper()
    match = re.search(pattern, text)
    if not match:
        return None
    if 'code' in match.groupdict():
        code = match.group('code')
    elif match.groups():
        code = match.group(1)
    else:
        code = match.group(0)
    return code.strip().upper() if code else None


def _float(value) -> Optional[float]:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number == number else None  # NaN -> None


def _codes_to_ids(conn, codes: Iterable[str]) -> Dict[str, str]:
    codes = sorted({c for c in codes if c})
    if not codes:
        return {}
    rows = conn.execute(sa.text(
        'SELECT facility_code, facility_id::text FROM core.facility '
        'WHERE facility_code = ANY(:codes)'), {'codes': codes})
    return {code: fid for code, fid in rows}


def _aliases_to_ids(conn, values: Iterable[str]) -> Dict[str, str]:
    """upper(alias) -> facility_id, ignoring aliases that name several
    facilities (ambiguous)."""
    values = sorted({v.strip().upper() for v in values if v and v.strip()})
    if not values:
        return {}
    rows = conn.execute(sa.text(
        'SELECT upper(alias), min(facility_id::text), '
        'count(DISTINCT facility_id) FROM core.facility_alias '
        'WHERE upper(alias) = ANY(:values) GROUP BY upper(alias)'),
        {'values': values})
    return {alias: fid for alias, fid, n in rows if n == 1}


def _references_to_ids(conn, references: Iterable[str]) -> List[str]:
    """Distinct facility ids named by codes or (unambiguous) aliases, such
    as the dataset's ``rewi_facilities``; unknown references are skipped."""
    references = sorted({r.strip().upper() for r in references
                         if r and r.strip()})
    by_code = _codes_to_ids(conn, references)
    by_alias = _aliases_to_ids(
        conn, [r for r in references if r not in by_code])
    ids = list(by_code.values()) + list(by_alias.values())
    return sorted(set(ids))


def eia_alias(value) -> Optional[str]:
    """``EIA-<n>`` for an EIA plant number (``65511``, ``65511.0``), else
    None. Used where a column is declared to hold EIA numbers, such as
    solar observational ``site_facilities.eiaPlantCode``."""
    text = str(value).strip() if value is not None else ''
    if text.upper().startswith('EIA-'):
        text = text[4:]
    try:
        number = float(text)
    except ValueError:
        return None
    if number != number or number < 1 or number != int(number):
        return None
    return 'EIA-{:d}'.format(int(number))


def known_codes(conn, references: Iterable[str]) -> Dict[str, str]:
    """upper(reference) -> ``facility_code`` for every reference that is a
    known facility code or an unambiguous alias (``EIA-65511``). Unknown
    references are left out: ``rewi_facilities`` only holds known codes."""
    references = sorted({r.strip().upper() for r in references
                         if r and r.strip()})
    if not references:
        return {}
    result = {code: code for code in _codes_to_ids(conn, references)}
    by_alias = _aliases_to_ids(
        conn, [r for r in references if r not in result])
    if by_alias:
        codes = dict(conn.execute(sa.text(
            'SELECT facility_id::text, facility_code FROM core.facility '
            'WHERE facility_id = ANY(CAST(:ids AS uuid[]))'),
            {'ids': sorted(set(by_alias.values()))}).fetchall())
        for alias, fid in by_alias.items():
            if codes.get(fid):
                result[alias] = codes[fid]
    return result


_NEAREST = sa.text(
    'SELECT p.src_row, f.facility_id::text, f.dist '
    'FROM unnest(CAST(:rows AS bigint[]), CAST(:lons AS float8[]), '
    '            CAST(:lats AS float8[])) AS p(src_row, lon, lat) '
    'CROSS JOIN LATERAL ('
    '  SELECT c.facility_id, ST_Distance(c.match_geom, q.pt) AS dist '
    '    FROM core.facility c, '
    '         (SELECT ST_Transform(ST_SetSRID(ST_MakePoint(p.lon, p.lat), '
    '                 4326), 5070) AS pt) q '
    '   WHERE c.match_geom IS NOT NULL '
    '     AND ST_DWithin(c.match_geom, q.pt, :distance) '
    '     AND (CAST(:restrict AS uuid[]) IS NULL '
    '          OR c.facility_id = ANY(CAST(:restrict AS uuid[]))) '
    '   ORDER BY c.match_geom <-> q.pt, c.facility_code LIMIT 1) f')


def nearest(conn, rows: Sequence[Candidate], distance_m: float,
            restrict: Optional[Sequence[str]] = None
            ) -> Dict[int, Tuple[str, float]]:
    """src_row -> (facility_id, metres) of the nearest facility within
    ``distance_m``, optionally only among ``restrict`` ids."""
    points = [r for r in rows if r.lon is not None and r.lat is not None]
    if not points:
        return {}
    result = conn.execute(_NEAREST, {
        'rows': [r.src_row for r in points],
        'lons': [r.lon for r in points],
        'lats': [r.lat for r in points],
        'distance': float(distance_m),
        'restrict': list(restrict) if restrict is not None else None,
    })
    return {src_row: (fid, dist) for src_row, fid, dist in result}


def resolve(conn, candidates: List[Candidate], pattern: Optional[str],
            dataset_codes: Sequence[str], distance_m: float
            ) -> List[Candidate]:
    """Apply the four steps to ``candidates`` in place and return them."""
    for row in candidates:
        row.code = extract_code(row.value, pattern)

    # 1. explicit
    by_code = _codes_to_ids(conn, (r.code for r in candidates))
    for row in candidates:
        if row.code and row.code in by_code:
            row.facility_id, row.method = by_code[row.code], EXPLICIT

    # 2. alias: the value or its code in core.facility_alias ...
    pending = [r for r in candidates if r.facility_id is None]
    keys = [k for r in pending for k in (r.code, r.value) if k]
    by_alias = _aliases_to_ids(conn, keys)
    for row in pending:
        for key in (row.code, row.value):
            fid = by_alias.get((key or '').strip().upper())
            if fid:
                row.facility_id, row.method = fid, ALIAS
                break

    # ... or the dataset's own rewi_facilities.
    listed = _references_to_ids(conn, dataset_codes or [])
    pending = [r for r in candidates if r.facility_id is None]
    if listed and pending:
        if len(listed) == 1:
            for row in pending:
                row.facility_id, row.method = listed[0], ALIAS
        else:
            # Several facilities named: each row goes to the nearest of
            # them, however far (the owner has said it is one of these).
            found = nearest(conn, pending, 1e7, restrict=listed)
            for row in pending:
                if row.src_row in found:
                    row.facility_id, row.method = found[row.src_row][0], ALIAS

    # 3. spatial
    pending = [r for r in candidates if r.facility_id is None]
    if pending and distance_m > 0:
        found = nearest(conn, pending, distance_m)
        for row in pending:
            if row.src_row in found:
                row.facility_id, row.method = found[row.src_row][0], SPATIAL

    # 4. none (method stays NONE)
    return candidates


def unresolved_values(rows: Iterable[Candidate], key_of
                      ) -> Dict[str, List[Candidate]]:
    """Group unresolved rows by the value shown to reviewers: the explicit
    value when there was one, else the row's source key and point."""
    groups: Dict[str, List[Candidate]] = {}
    for row in rows:
        if row.method != NONE:
            continue
        if row.value and str(row.value).strip():
            label = str(row.value).strip()
        else:
            label = key_of(row)
        groups.setdefault(label, []).append(row)
    return groups


def write_temp_table(conn, name: str, rows: Sequence[Candidate]) -> str:
    """``pg_temp.<name>(src_row, facility_id, facility_match)``, dropped
    at commit; the mapping joins on src_row."""
    qualified = 'pg_temp.{}'.format(name)
    conn.execute(sa.text('DROP TABLE IF EXISTS {}'.format(qualified)))
    conn.execute(sa.text(
        'CREATE TEMP TABLE {} (src_row bigint PRIMARY KEY, facility_id uuid, '
        'facility_match text NOT NULL) ON COMMIT DROP'.format(name)))
    if rows:
        conn.execute(sa.text(
            'INSERT INTO {} SELECT * FROM unnest(CAST(:a AS bigint[]), '
            'CAST(:b AS uuid[]), CAST(:c AS text[]))'.format(qualified)), {
                'a': [r.src_row for r in rows],
                'b': [r.facility_id for r in rows],
                'c': [r.method for r in rows]})
    return qualified


def candidates_from(conn, table: str, value_column: Optional[str],
                    lat_column: Optional[str], lon_column: Optional[str]
                    ) -> List[Candidate]:
    """Read the resolution inputs of every row of a staging table."""
    def col(name):
        return 'CAST({} AS text)'.format('"{}"'.format(name)) if name \
            else 'NULL::text'
    rows = conn.execute(sa.text(
        'SELECT _src_row, {}, {}, {} FROM {} ORDER BY _src_row'.format(
            col(value_column), col(lon_column), col(lat_column), table)))
    return [Candidate(src_row=r[0], value=r[1], lon=_float(r[2]),
                      lat=_float(r[3])) for r in rows]
