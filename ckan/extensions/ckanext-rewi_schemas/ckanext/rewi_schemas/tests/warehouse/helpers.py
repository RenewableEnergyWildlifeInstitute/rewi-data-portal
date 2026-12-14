# encoding: utf-8
"""Plain helpers for the Warehouse tests (no CKAN, no pytest fixtures)."""
import csv
import io
import os
import uuid
from typing import Callable, Dict, List, Optional

HERE = os.path.dirname(os.path.abspath(__file__))
EXT_DIR = os.path.dirname(os.path.dirname(HERE))
TYPES_DIR = os.path.join(EXT_DIR, 'package_types')

#: Rectangles standing in for Census boundaries around the example data:
#: the Camtrap example is in Tom Green County, Texas; the movement, effort
#: and wind facility examples are in Carbon County, Wyoming.
STATES = (
    ('48', 'TX', 'Texas', (-106.65, 25.84, -93.51, 36.5)),
    ('56', 'WY', 'Wyoming', (-111.06, 40.99, -104.05, 45.01)),
)
COUNTIES = (
    ('48451', '48', 'Tom Green', (-101.27, 31.08, -100.11, 31.70)),
    ('56007', '56', 'Carbon', (-107.93, 40.99, -106.07, 42.30)),
)


def example_path(type_key: str, role: str) -> str:
    return os.path.join(TYPES_DIR, type_key, 'example', role + '.csv')


def read_rows(path: str) -> List[Dict[str, str]]:
    with open(path, encoding='utf-8-sig', newline='') as fh:
        return list(csv.DictReader(fh))


def write_rows(path: str, rows: List[Dict[str, str]],
               fieldnames: Optional[List[str]] = None) -> str:
    fieldnames = fieldnames or list(rows[0])
    with open(path, 'w', encoding='utf-8', newline='') as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)
    return path


def variant(tmp_dir: str, type_key: str, role: str,
            change: Callable[[List[Dict[str, str]]], List[Dict[str, str]]]
            ) -> str:
    """A copy of an example file with ``change`` applied to its rows."""
    source = example_path(type_key, role)
    with open(source, encoding='utf-8-sig', newline='') as fh:
        fieldnames = next(csv.reader(io.StringIO(fh.readline())))
    rows = change(read_rows(source))
    target = os.path.join(str(tmp_dir), '{}-{}-{}.csv'.format(
        type_key, role, uuid.uuid4().hex[:6]))
    return write_rows(target, rows, fieldnames)


def make_request(registry, type_key: str, package_id: Optional[str] = None,
                 org_id: Optional[str] = None,
                 paths: Optional[Dict[str, str]] = None,
                 statuses: Optional[Dict[str, str]] = None,
                 resource_ids: Optional[Dict[str, str]] = None,
                 fingerprint: str = 'f' * 40, **package_kwargs):
    """A LoadRequest for a type's example files (with overrides)."""
    from ckanext.rewi_schemas.warehouse import loader
    ptype = registry.get_type(type_key) if type_key != 'unvalidated' \
        else None
    roles = list(ptype.resources) if ptype else []
    files = []
    for role in roles:
        path = (paths or {}).get(role) or example_path(type_key, role)
        if not os.path.exists(path):
            continue
        files.append(loader.InputFile(
            resource_id=(resource_ids or {}).get(role) or str(uuid.uuid4()),
            role=role, path=path, name=role,
            validation_status=(statuses or {}).get(role, 'success')))
    package = loader.PackageInfo(
        id=package_id or str(uuid.uuid4()), name='test-' + type_key,
        owner_org_id=org_id or str(uuid.uuid4()), package_type=type_key,
        access_tier=package_kwargs.pop('access_tier', 'public'),
        **package_kwargs)
    return loader.LoadRequest(package=package, ptype=ptype, files=files,
                              fingerprint=fingerprint)


def _envelope(box) -> str:
    return ('ST_Multi(ST_MakeEnvelope({}, {}, {}, {}, 4326))'.format(*box))


def load_test_boundaries(engine) -> None:
    import sqlalchemy as sa
    clear_boundaries(engine)
    with engine.begin() as conn:
        for fips, usps, name, box in STATES:
            conn.execute(sa.text(
                'INSERT INTO core.us_state (state_fips, stusps, name, geom, '
                'geom_5070, source) VALUES (:f, :u, :n, {g}, ST_Transform('
                "{g}, 5070), 'test')".format(g=_envelope(box))),
                {'f': fips, 'u': usps, 'n': name})
        for fips, state, name, box in COUNTIES:
            conn.execute(sa.text(
                'INSERT INTO core.us_county (county_fips, state_fips, name, '
                'geom, geom_5070, source) VALUES (:f, :s, :n, {g}, '
                "ST_Transform({g}, 5070), 'test')".format(g=_envelope(box))),
                {'f': fips, 's': state, 'n': name})


def clear_boundaries(engine) -> None:
    import sqlalchemy as sa
    with engine.begin() as conn:
        conn.execute(sa.text('DELETE FROM core.us_county'))
        conn.execute(sa.text('DELETE FROM core.us_state'))


def add_facility(engine, code: str, lon: float, lat: float,
                 technology: str = 'solar_pv', confidential: bool = False,
                 footprint_wkt: Optional[str] = None) -> str:
    """Register a facility directly (as an analyst or seeding would)."""
    import sqlalchemy as sa
    with engine.begin() as conn:
        return str(conn.execute(sa.text(
            'INSERT INTO core.facility (facility_code, name, technology, '
            'centroid, geom, location_confidential, source) VALUES (:c, :c, '
            ':t, ST_SetSRID(ST_MakePoint(:x, :y), 4326), CASE WHEN '
            'CAST(:wkt AS text) IS NULL THEN NULL ELSE ST_Multi(ST_Transform('
            'ST_GeomFromText(CAST(:wkt AS text), 4326), 5070)) END, :conf, '
            "'manual') RETURNING facility_id"),
            {'c': code, 't': technology, 'x': lon, 'y': lat,
             'wkt': footprint_wkt, 'conf': confidential}).scalar())


def scalar(engine, sql: str, **params):
    import sqlalchemy as sa
    with engine.connect() as conn:
        return conn.execute(sa.text(sql), params).scalar()


def rows(engine, sql: str, **params):
    import sqlalchemy as sa
    with engine.connect() as conn:
        return [tuple(r) for r in conn.execute(sa.text(sql), params)]


def mirror_request(engine, request, contributed: bool = True,
                   embargo_until: Optional[str] = None) -> None:
    """The catalog.package row the CKAN hooks would have mirrored for the
    request's dataset (kept if one exists): the loader re-checks it before
    writing (contributed, not embargoed; architecture.md 6.7)."""
    import sqlalchemy as sa
    package = request.package
    with engine.begin() as conn:
        conn.execute(sa.text(
            'INSERT INTO catalog.package (id, name, type, owner_org_id, '
            'access_tier, allow_aggregate_use, embargo_until, study_id, '
            "package_type, validation_status) VALUES (CAST(:id AS uuid), "
            ":name, 'dataset', CAST(:org AS uuid), :tier, :contributed, "
            "CAST(:embargo AS date), CAST(:id AS uuid), :ptype, 'success') "
            'ON CONFLICT (id) DO NOTHING'),
            {'id': package.id, 'name': package.name or package.id,
             'org': package.owner_org_id, 'tier': package.access_tier,
             'contributed': contributed, 'embargo': embargo_until,
             'ptype': package.package_type})
