# encoding: utf-8
"""The catalog mirror: CKAN metadata in ``catalog.*`` and ``literature.*``.

``catalog.package`` mirrors every dataset, including unvalidated and
harvested ones (metadata only, R10): tier, contribution, embargo, location
precision, project, the study id the 5-studies/3-owners rule counts, the
package type, the *generalised* ``spatial`` (never ``rewi_spatial_exact``)
and the states it covers. Papers and projects go to ``catalog.paper`` /
``catalog.project`` and the ``literature.*`` link tables.

The functions here take plain dicts (``package_show`` output) and a
SQLAlchemy connection, so they are testable without CKAN. The rewi_warehouse
plugin calls them from its IPackageController hooks; ``ckan rewi-warehouse
sync-catalog --full`` replays them for every record.
"""
import json
import re
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

import sqlalchemy as sa

from ckanext.rewi_schemas.access import config as access_config

UUID_RE = re.compile(
    r'^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-'
    r'[0-9a-fA-F]{12}$')
#: Resource roles stored as files only (registry.BLOB_ROLES).
BLOB_ROLES = frozenset(['supplementary', 'blob'])
UNVALIDATED = 'unvalidated'
TIERS = ('public', 'meta_only', 'private')
#: Share of a dataset's (generalised) area a state must cover to count as
#: covered when the dataset has no rewi_states yet: the generalised area is
#: an envelope, which grazes neighbouring states.
STATE_MIN_SHARE = 0.10


def as_list(value: Any) -> List[str]:
    """A list of strings from a list, a JSON list or a comma string."""
    if value in (None, ''):
        return []
    if isinstance(value, (list, tuple, set)):
        items = list(value)
    else:
        text = str(value).strip()
        try:
            parsed = json.loads(text)
        except ValueError:
            parsed = None
        if isinstance(parsed, list):
            items = parsed
        elif isinstance(parsed, str):
            items = [parsed]
        else:
            items = text.strip('{}').split(',')
    out = []
    for item in items:
        if isinstance(item, dict):
            item = item.get('id') or item.get('name')
        text = str(item).strip() if item is not None else ''
        if text and text not in out:
            out.append(text)
    return out


def uuid_or_none(value: Any) -> Optional[str]:
    text = str(value).strip() if value not in (None, '') else ''
    return text.lower() if UUID_RE.match(text) else None


def as_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in ('true', '1', 'yes', 'on')


def geojson_or_none(value: Any) -> Optional[str]:
    """A GeoJSON geometry as text, or None when absent or not parseable."""
    if value in (None, ''):
        return None
    try:
        data = json.loads(value) if isinstance(value, str) else value
    except ValueError:
        return None
    if isinstance(data, dict) and data.get('type') == 'Feature':
        data = data.get('geometry')
    if not isinstance(data, dict) or 'type' not in data:
        return None
    return json.dumps(data)


def date_or_none(value: Any) -> Optional[str]:
    text = str(value).strip() if value not in (None, '') else ''
    match = re.match(r'^(\d{4})(-\d{2})?(-\d{2})?', text)
    if not match:
        return None
    year, month, day = match.group(1), match.group(2) or '-01', \
        match.group(3) or '-01'
    return year + month + day


def study_id(package_id: str, research_project_id: Optional[str]) -> str:
    """The 5/3 rule's study: the research project, else the dataset.

    Client-question default (architecture.md 15, Q2), decided by the lead:
    a study is a distinct research_project, or the dataset when it has none.
    """
    return research_project_id or package_id


def package_row(pkg: Dict[str, Any],
                resolve_id: Optional[Callable[[str], Optional[str]]] = None
                ) -> Dict[str, Any]:
    """catalog.package values from a ``package_show`` dict."""
    project = pkg.get('research_project')
    project_id = uuid_or_none(project)
    if project and not project_id and resolve_id is not None:
        project_id = resolve_id(project)
    tier = pkg.get('rewi_access_tier')
    if tier not in TIERS:
        tier = 'private' if pkg.get('private') else None
    precision = pkg.get('rewi_location_precision')
    return {
        'id': pkg['id'],
        'name': pkg.get('name') or pkg['id'],
        'title': pkg.get('title'),
        'type': pkg.get('type') or 'dataset',
        'owner_org_id': uuid_or_none(pkg.get('owner_org')),
        'state': pkg.get('state') or 'active',
        'private': as_bool(pkg.get('private')),
        'access_tier': tier,
        # "Contribute to the Evidence Warehouse" (client decision
        # 2026-12-14): forced for Public data and facility registers, the
        # owner's choice for every other tier, Private included
        # (rewi_aggregate_default; the same rule for records saved before).
        'allow_aggregate_use': access_config.aggregate_use_for(
            tier, as_bool(pkg.get('rewi_allow_aggregate_use')),
            pkg.get('rewi_package_type')),
        # rewi_embargo_until (architecture.md 6.7): no load until 00:00 UTC
        # on the date. Read when present; older records have none.
        'embargo_until': date_or_none(pkg.get('rewi_embargo_until')),
        'location_precision': precision if precision in (
            'exact', 'county', 'state') else None,
        'research_project_id': project_id,
        'study_id': study_id(pkg['id'], project_id),
        'package_type': pkg.get('rewi_package_type') or None,
        'validation_status': pkg.get('rewi_package_validation_status')
        or None,
        'harvest_source': pkg.get('rewi_harvest_source') or None,
        'facility_codes': [c.upper() for c in as_list(
            pkg.get('rewi_facilities'))],
        'taxa': as_list(pkg.get('rewi_taxa')),
        'states': [s.upper() for s in as_list(pkg.get('rewi_states'))],
        # The generalised geometry only: rewi_spatial_exact never leaves
        # CKAN (architecture.md 6.6).
        'spatial': geojson_or_none(pkg.get('spatial')),
        'temporal_start': date_or_none(pkg.get('temporal_start')),
        'temporal_end': date_or_none(pkg.get('temporal_end')),
        'metadata_modified': pkg.get('metadata_modified') or None,
    }


_GEOM = ('CASE WHEN CAST(:spatial AS text) IS NULL THEN NULL ELSE '
         'ST_SetSRID(ST_GeomFromGeoJSON(CAST(:spatial AS text)), 4326) END')

_STATE_FIPS = (
    'CASE WHEN cardinality(CAST(:states AS text[])) > 0 THEN ARRAY('
    '  SELECT state_fips::text FROM core.us_state '
    '   WHERE stusps = ANY(CAST(:states AS text[])) ORDER BY 1) '
    'WHEN g.geom IS NULL THEN CAST(ARRAY[] AS text[]) '
    'WHEN ST_Area(g.geom) = 0 THEN ARRAY('
    '  SELECT state_fips::text FROM core.us_state s '
    '   WHERE ST_Intersects(s.geom, g.geom) ORDER BY 1) '
    'ELSE ARRAY('
    '  SELECT state_fips FROM ('
    '    SELECT s.state_fips::text, ST_Area(ST_Intersection(s.geom, g.geom)) '
    '           / ST_Area(g.geom) AS share, '
    '           rank() OVER (ORDER BY ST_Area(ST_Intersection(s.geom, '
    '           g.geom)) DESC) AS rnk '
    '      FROM core.us_state s WHERE ST_Intersects(s.geom, g.geom)) x '
    '   WHERE share >= :min_share OR rnk = 1 ORDER BY 1) END')

_TECHNOLOGY = (
    '(SELECT CASE count(DISTINCT f.technology) WHEN 0 THEN NULL '
    "WHEN 1 THEN min(f.technology) ELSE 'mixed' END FROM core.facility f "
    'WHERE f.facility_code = ANY(CAST(:codes AS text[])) '
    'OR f.facility_id = ANY({ids}))')

UPSERT_PACKAGE = sa.text(
    'INSERT INTO catalog.package AS p (id, name, title, type, owner_org_id, '
    'state, private, access_tier, allow_aggregate_use, embargo_until, '
    'location_precision, research_project_id, study_id, package_type, validation_status, '
    'harvest_source, facility_codes, technology, taxa, state_fips, '
    'spatial_public, temporal_start, temporal_end, metadata_modified, '
    'synced_at) '
    'SELECT CAST(:id AS uuid), :name, :title, :type, '
    'CAST(:owner_org_id AS uuid), :state, :private, :access_tier, '
    ':allow_aggregate_use, CAST(:embargo_until AS date), '
    ':location_precision, '
    'CAST(:research_project_id AS uuid), CAST(:study_id AS uuid), '
    ':package_type, :validation_status, :harvest_source, '
    'CAST(:codes AS text[]), ' + _TECHNOLOGY.format(
        ids="coalesce((SELECT facility_ids FROM catalog.package "
            "WHERE id = CAST(:id AS uuid)), '{}')") + ', '
    'CAST(:taxa AS text[]), ' + _STATE_FIPS + ', g.geom, '
    'CAST(:temporal_start AS date), CAST(:temporal_end AS date), '
    'CAST(:metadata_modified AS timestamptz), now() '
    'FROM (SELECT ' + _GEOM + ' AS geom) g '
    'ON CONFLICT (id) DO UPDATE SET name = EXCLUDED.name, '
    'title = EXCLUDED.title, type = EXCLUDED.type, '
    'owner_org_id = EXCLUDED.owner_org_id, state = EXCLUDED.state, '
    'private = EXCLUDED.private, access_tier = EXCLUDED.access_tier, '
    'allow_aggregate_use = EXCLUDED.allow_aggregate_use, '
    'embargo_until = EXCLUDED.embargo_until, '
    'location_precision = EXCLUDED.location_precision, '
    'research_project_id = EXCLUDED.research_project_id, '
    'study_id = EXCLUDED.study_id, package_type = EXCLUDED.package_type, '
    'validation_status = EXCLUDED.validation_status, '
    'harvest_source = EXCLUDED.harvest_source, '
    'facility_codes = EXCLUDED.facility_codes, '
    'technology = EXCLUDED.technology, taxa = EXCLUDED.taxa, '
    'state_fips = EXCLUDED.state_fips, '
    'spatial_public = EXCLUDED.spatial_public, '
    'temporal_start = EXCLUDED.temporal_start, '
    'temporal_end = EXCLUDED.temporal_end, '
    'metadata_modified = EXCLUDED.metadata_modified, synced_at = now()')


def upsert_organization(conn, org: Dict[str, Any]) -> None:
    """Mirror an organization. ``rewi_hidden`` (bool, set by the caller
    from access/hidden_orgs.py; package_show's organization dict has no
    extras) updates ``hidden``, which outside analysts' catalog views
    withhold; without it the stored value stays."""
    if not org or not uuid_or_none(org.get('id')):
        return
    hidden = org.get('rewi_hidden')
    conn.execute(sa.text(
        'INSERT INTO catalog.organization AS o (id, name, title, state, '
        'hidden) VALUES (CAST(:id AS uuid), :name, :title, :state, '
        'coalesce(CAST(:hidden AS boolean), false)) ON CONFLICT (id) DO '
        'UPDATE SET name = EXCLUDED.name, title = EXCLUDED.title, '
        'state = EXCLUDED.state, hidden = coalesce(CAST(:hidden AS boolean), '
        'o.hidden), synced_at = now()'), {
            'id': org['id'], 'name': org.get('name') or org['id'],
            'title': org.get('title'), 'state': org.get('state') or 'active',
            'hidden': None if hidden is None else bool(hidden)})


def upsert_package(conn, row: Dict[str, Any]
                   ) -> Optional[Tuple[Optional[str], bool, Optional[str]]]:
    """Insert or update one catalog.package row.

    Returns the previous (access_tier, allow_aggregate_use, embargo_until
    as ISO text), or None for a new row, so the caller can tell whether
    the marts need refreshing.
    """
    previous = conn.execute(sa.text(
        'SELECT access_tier, allow_aggregate_use, embargo_until::text FROM '
        'catalog.package WHERE id = CAST(:id AS uuid) FOR UPDATE'),
        {'id': row['id']}).first()
    params = dict(row)
    params['codes'] = params.pop('facility_codes')
    params['min_share'] = STATE_MIN_SHARE
    params.setdefault('embargo_until', None)
    conn.execute(UPSERT_PACKAGE, params)
    return (previous[0], bool(previous[1]), previous[2]) if previous \
        else None


def aggregates_changed(previous: Optional[Tuple[Optional[str], bool,
                                                Optional[str]]],
                       row: Dict[str, Any]) -> bool:
    """True when what the marts may count changed (architecture.md 5.3,
    step 10): a new dataset, its tier, its contribution or its embargo."""
    if previous is None:
        return True
    return tuple(previous) != (row['access_tier'], row['allow_aggregate_use'],
                               row.get('embargo_until'))


def upsert_project(conn, pkg: Dict[str, Any]) -> None:
    conn.execute(sa.text(
        'INSERT INTO catalog.project (id, name, title, owner_org_id, '
        'partner_org_ids, state, private, access_tier, project_status, '
        'start_date, end_date, facility_codes, spatial_public, '
        'metadata_modified) SELECT CAST(:id AS uuid), :name, :title, '
        'CAST(:org AS uuid), CAST(:partners AS uuid[]), :state, :private, '
        ':tier, :status, CAST(:start AS date), CAST(:end AS date), '
        'CAST(:codes AS text[]), g.geom, CAST(:modified AS timestamptz) '
        'FROM (SELECT ' + _GEOM + ' AS geom) g '
        'ON CONFLICT (id) DO UPDATE SET name = EXCLUDED.name, title = '
        'EXCLUDED.title, owner_org_id = EXCLUDED.owner_org_id, '
        'partner_org_ids = EXCLUDED.partner_org_ids, state = EXCLUDED.state, '
        'private = EXCLUDED.private, access_tier = EXCLUDED.access_tier, '
        'project_status = EXCLUDED.project_status, start_date = '
        'EXCLUDED.start_date, end_date = EXCLUDED.end_date, facility_codes = '
        'EXCLUDED.facility_codes, spatial_public = EXCLUDED.spatial_public, '
        'metadata_modified = EXCLUDED.metadata_modified, synced_at = now()'),
        {
            'id': pkg['id'], 'name': pkg.get('name') or pkg['id'],
            'title': pkg.get('title'),
            'org': uuid_or_none(pkg.get('owner_org')),
            'partners': [p for p in (uuid_or_none(x) for x in as_list(
                pkg.get('partner_orgs'))) if p],
            'state': pkg.get('state') or 'active',
            'private': as_bool(pkg.get('private')),
            'tier': pkg.get('rewi_access_tier'),
            'status': pkg.get('project_status'),
            'start': date_or_none(pkg.get('start_date')),
            'end': date_or_none(pkg.get('end_date')),
            'codes': [c.upper() for c in as_list(pkg.get('rewi_facilities'))],
            'spatial': geojson_or_none(pkg.get('spatial')),
            'modified': pkg.get('metadata_modified') or None,
        })


def _year(value: Any) -> Optional[int]:
    match = re.match(r'^\s*(\d{4})', str(value or ''))
    return int(match.group(1)) if match else None


def upsert_paper(conn, pkg: Dict[str, Any],
                 resolve_id: Optional[Callable[[str], Optional[str]]] = None
                 ) -> None:
    """catalog.paper plus its literature.* links, replaced as a whole."""
    def ids(values):
        out = []
        for value in as_list(values):
            found = uuid_or_none(value) or (
                resolve_id(value) if resolve_id else None)
            if found and found not in out:
                out.append(found)
        return out

    paper_id = pkg['id']
    conn.execute(sa.text(
        'INSERT INTO catalog.paper (id, name, title, doi, year, journal, '
        'citation, open_access, owner_org_id, state, metadata_modified) '
        'VALUES (CAST(:id AS uuid), :name, :title, :doi, :year, :journal, '
        ':citation, :open_access, CAST(:org AS uuid), :state, '
        'CAST(:modified AS timestamptz)) ON CONFLICT (id) DO UPDATE SET '
        'name = EXCLUDED.name, title = EXCLUDED.title, doi = EXCLUDED.doi, '
        'year = EXCLUDED.year, journal = EXCLUDED.journal, citation = '
        'EXCLUDED.citation, open_access = EXCLUDED.open_access, '
        'owner_org_id = EXCLUDED.owner_org_id, state = EXCLUDED.state, '
        'metadata_modified = EXCLUDED.metadata_modified, synced_at = now()'),
        {'id': paper_id, 'name': pkg.get('name') or paper_id,
         'title': pkg.get('title'), 'doi': pkg.get('doi') or None,
         'year': _year(pkg.get('year')), 'journal': pkg.get('journal'),
         'citation': pkg.get('citation'),
         'open_access': as_bool(pkg.get('open_access')),
         'org': uuid_or_none(pkg.get('owner_org')),
         'state': pkg.get('state') or 'active',
         'modified': pkg.get('metadata_modified') or None})
    params = {'paper': paper_id}
    for table in ('paper_dataset', 'paper_project', 'paper_facility',
                  'paper_taxon'):
        conn.execute(sa.text('DELETE FROM literature.{} WHERE paper_id = '
                             'CAST(:paper AS uuid)'.format(table)), params)
    conn.execute(sa.text(
        'INSERT INTO literature.paper_dataset (paper_id, package_id) SELECT '
        'CAST(:paper AS uuid), x FROM unnest(CAST(:ids AS uuid[])) x '
        'ON CONFLICT DO NOTHING'),
        dict(params, ids=ids(pkg.get('related_datasets'))))
    conn.execute(sa.text(
        'INSERT INTO literature.paper_project (paper_id, project_id) SELECT '
        'CAST(:paper AS uuid), x FROM unnest(CAST(:ids AS uuid[])) x '
        'ON CONFLICT DO NOTHING'),
        dict(params, ids=ids(pkg.get('research_projects'))))
    conn.execute(sa.text(
        'INSERT INTO literature.paper_facility (paper_id, facility_code, '
        'facility_id) SELECT CAST(:paper AS uuid), c, f.facility_id FROM '
        'unnest(CAST(:codes AS text[])) c LEFT JOIN core.facility f ON '
        'f.facility_code = c ON CONFLICT DO NOTHING'),
        dict(params, codes=[c.upper() for c in as_list(
            pkg.get('rewi_facilities'))]))
    conn.execute(sa.text(
        'INSERT INTO literature.paper_taxon (paper_id, scientific_name, '
        'taxon_id) SELECT CAST(:paper AS uuid), n, coalesce(m.taxon_id, ('
        'SELECT min(t.taxon_id) FROM core.taxon t WHERE '
        'lower(t.scientific_name) = lower(n))) FROM unnest(CAST(:names AS '
        'text[])) n LEFT JOIN core.taxon_match m ON m.verbatim_name = n '
        'ON CONFLICT DO NOTHING'),
        dict(params, names=as_list(pkg.get('rewi_taxa'))))


def delete_record(conn, record_id: str) -> None:
    """Remove a deleted dataset, project or paper from the mirror."""
    params = {'id': record_id}
    for statement in (
            'DELETE FROM catalog.package WHERE id = CAST(:id AS uuid)',
            'DELETE FROM catalog.project WHERE id = CAST(:id AS uuid)',
            'DELETE FROM catalog.paper WHERE id = CAST(:id AS uuid)',
            'DELETE FROM literature.paper_dataset WHERE paper_id = '
            'CAST(:id AS uuid) OR package_id = CAST(:id AS uuid)',
            'DELETE FROM literature.paper_project WHERE paper_id = '
            'CAST(:id AS uuid) OR project_id = CAST(:id AS uuid)',
            'DELETE FROM literature.paper_facility WHERE paper_id = '
            'CAST(:id AS uuid)',
            'DELETE FROM literature.paper_taxon WHERE paper_id = '
            'CAST(:id AS uuid)',
            'DELETE FROM lineage.unvalidated_blob WHERE package_id = '
            'CAST(:id AS uuid)'):
        conn.execute(sa.text(statement), params)


# -- unvalidated blobs ---------------------------------------------------------

def blob_rows(pkg: Dict[str, Any]) -> List[Dict[str, Any]]:
    """lineage.unvalidated_blob values for a dataset's file-only resources:
    every resource of an ``unvalidated`` dataset and the supplementary
    files of typed ones (architecture.md 4.6)."""
    unvalidated = pkg.get('rewi_package_type') == UNVALIDATED
    rows = []
    for res in pkg.get('resources') or []:
        if res.get('state', 'active') != 'active':
            continue
        if not (unvalidated or res.get('rewi_resource_role') in BLOB_ROLES):
            continue
        size = res.get('size')
        try:
            size = int(size) if size not in (None, '') else None
        except (TypeError, ValueError):
            size = None
        rows.append({
            'resource_id': res['id'],
            'name': res.get('name') or None,
            'url_type': res.get('url_type') or None,
            'mimetype': res.get('mimetype') or (
                res.get('format') or '').lower() or None,
            'size': size,
            'last_modified': str(res.get('last_modified') or res.get(
                'created') or '') or None,
        })
    return rows


def sync_blobs(conn, pkg: Dict[str, Any]) -> List[str]:
    """Make the package's lineage.unvalidated_blob rows match its files.

    Returns the uploaded resources whose sha256 must be (re)computed: new
    files and files whose size or modification time changed.
    """
    rows = blob_rows(pkg)
    codes = [c.upper() for c in as_list(pkg.get('rewi_facilities'))]
    keep = [r['resource_id'] for r in rows]
    conn.execute(sa.text(
        'DELETE FROM lineage.unvalidated_blob WHERE package_id = '
        'CAST(:p AS uuid) AND NOT (resource_id = ANY(CAST(:keep AS uuid[])))'
    ), {'p': pkg['id'], 'keep': keep})
    to_hash = []
    for row in rows:
        before = conn.execute(sa.text(
            'SELECT size, last_modified, sha256 FROM lineage.unvalidated_blob '
            'WHERE resource_id = CAST(:r AS uuid)'),
            {'r': row['resource_id']}).first()
        changed = before is None or (before[0], before[1]) != (
            row['size'], row['last_modified']) or before[2] is None
        conn.execute(sa.text(
            'INSERT INTO lineage.unvalidated_blob (resource_id, package_id, '
            'owner_org_id, name, url_type, mimetype, size, last_modified, '
            'facility_codes, facility_ids) SELECT CAST(:r AS uuid), '
            'CAST(:p AS uuid), CAST(:org AS uuid), :name, :url_type, '
            ':mimetype, :size, :last_modified, CAST(:codes AS text[]), '
            'ARRAY(SELECT facility_id FROM core.facility WHERE facility_code '
            '= ANY(CAST(:codes AS text[])) ORDER BY 1) '
            'ON CONFLICT (resource_id) DO UPDATE SET package_id = '
            'EXCLUDED.package_id, owner_org_id = EXCLUDED.owner_org_id, '
            'name = EXCLUDED.name, url_type = EXCLUDED.url_type, mimetype = '
            'EXCLUDED.mimetype, size = EXCLUDED.size, last_modified = '
            'EXCLUDED.last_modified, facility_codes = EXCLUDED.facility_codes, '
            'facility_ids = EXCLUDED.facility_ids, sha256 = CASE WHEN :changed '
            'THEN NULL ELSE lineage.unvalidated_blob.sha256 END, hashed_at = '
            'CASE WHEN :changed THEN NULL ELSE '
            'lineage.unvalidated_blob.hashed_at END'), dict(
                row, r=row['resource_id'], p=pkg['id'],
                org=uuid_or_none(pkg.get('owner_org')), codes=codes,
                changed=changed))
        if changed and row['url_type'] == 'upload':
            to_hash.append(row['resource_id'])
    return to_hash


def record_blob_hash(conn, resource_id: str, sha256: str,
                     size: Optional[int]) -> None:
    conn.execute(sa.text(
        'UPDATE lineage.unvalidated_blob SET sha256 = :sha, size = '
        'coalesce(:size, size), hashed_at = now() WHERE resource_id = '
        'CAST(:r AS uuid)'), {'sha': sha256, 'size': size, 'r': resource_id})


# -- links that depend on loaded rows -----------------------------------------

#: Facilities a package's loaded rows point at, across every domain.
PACKAGE_FACILITIES = (
    'SELECT facility_id FROM camtrap.deployment WHERE package_id = {p} '
    'UNION SELECT facility_id FROM movement.tag_deployment WHERE package_id '
    '= {p} UNION SELECT facility_id FROM renewable_wildlife_obs.sampling_location WHERE '
    'package_id = {p} UNION SELECT facility_id FROM operations.schedule '
    'WHERE package_id = {p} UNION SELECT facility_id FROM '
    'facility.characteristics WHERE package_id = {p} UNION SELECT '
    'facility_id FROM core.facility WHERE package_id = {p}').format(
        p='CAST(:p AS uuid)')


def refresh_load_links(conn, package_id: str, load_id: Optional[int]) -> None:
    """Record the current load and its facilities on catalog.package
    (architecture.md 5.3, step 5)."""
    conn.execute(sa.text(
        'UPDATE catalog.package p SET warehouse_load_id = coalesce(:l, '
        'p.warehouse_load_id), facility_ids = x.ids, technology = coalesce(('
        "SELECT CASE count(DISTINCT f.technology) WHEN 0 THEN NULL WHEN 1 "
        "THEN min(f.technology) ELSE 'mixed' END FROM core.facility f WHERE "
        'f.facility_id = ANY(x.ids)), p.technology), synced_at = now() '
        'FROM (SELECT coalesce(array_agg(DISTINCT facility_id ORDER BY '
        'facility_id) FILTER (WHERE facility_id IS NOT NULL), '
        "CAST('{}' AS uuid[])) AS ids FROM (" + PACKAGE_FACILITIES +
        ') f) x WHERE p.id = CAST(:p AS uuid)'),
        {'p': package_id, 'l': load_id})


def relink_facility_codes(conn, codes: Iterable[str]) -> None:
    """After facilities are (re)registered, point paper and blob links that
    named them by code at their facility_id."""
    codes = sorted({c.upper() for c in codes if c})
    if not codes:
        return
    conn.execute(sa.text(
        'UPDATE literature.paper_facility pf SET facility_id = f.facility_id '
        'FROM core.facility f WHERE pf.facility_code = f.facility_code AND '
        'f.facility_code = ANY(:codes) AND pf.facility_id IS DISTINCT FROM '
        'f.facility_id'), {'codes': codes})
    conn.execute(sa.text(
        'UPDATE lineage.unvalidated_blob b SET facility_ids = ARRAY(SELECT '
        'f.facility_id FROM core.facility f WHERE f.facility_code = '
        'ANY(b.facility_codes) ORDER BY 1) WHERE b.facility_codes && '
        'CAST(:codes AS text[])'), {'codes': codes})
