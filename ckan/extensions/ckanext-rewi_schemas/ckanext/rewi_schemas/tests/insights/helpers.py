# encoding: utf-8
"""Seeding helpers for the mart tests (no CKAN, no pytest fixtures).

Rows are written as wh_loader, the role the loader and the catalog mirror
use; its ``loader_all`` policy lets it past the fact tables' row security.
Test states come from component warehouse's test boundaries: Texas (48)
and Wyoming (56).
"""
import datetime
import uuid
from typing import Iterable, Optional

import sqlalchemy as sa

TX = '48'
WY = '56'
#: A point inside each test state (and county).
POINTS = {TX: (-100.44, 31.45), WY: (-107.0, 41.5)}
CAMTRAP = 'camtrap_dp_1_0_2'


def new_id() -> str:
    return str(uuid.uuid4())


def add_package(engine, org_id: str, tier: str = 'public',
                aggregate: bool = False, project_id: Optional[str] = None,
                states: Iterable[str] = (TX,), package_type: str = CAMTRAP,
                technology: Optional[str] = 'solar_pv',
                spatial_point: Optional[tuple] = None,
                temporal: tuple = ('2024-03-01', '2024-04-30'),
                validation_status: str = 'success',
                package_id: Optional[str] = None,
                embargo_until: Optional[str] = None,
                loaded: Optional[bool] = None) -> str:
    """A catalog.package row as the mirror writes it: public datasets
    always contribute, the study is the project, else the dataset.

    ``loaded`` (default: a valid, typed dataset that may be loaded, i.e.
    contributed and not embargoed) also records a succeeded
    lineage.load_run, as promotion would: the marts count a dataset only
    with a current load (architecture.md 6.7)."""
    package_id = package_id or new_id()
    contributed = tier == 'public' or aggregate or \
        package_type == 'rewi_facility_v1'
    if loaded is None:
        embargoed = embargo_until is not None and \
            datetime.date.fromisoformat(embargo_until) > \
            datetime.datetime.now(datetime.timezone.utc).date()
        loaded = contributed and not embargoed and \
            validation_status == 'success' and package_type != 'unvalidated'
    with engine.begin() as conn:
        conn.execute(sa.text(
            'INSERT INTO catalog.package (id, name, title, type, owner_org_id,'
            ' state, private, access_tier, allow_aggregate_use, '
            'location_precision, research_project_id, study_id, package_type,'
            ' validation_status, technology, state_fips, spatial_public, '
            'temporal_start, temporal_end, embargo_until) VALUES ('
            'CAST(:id AS uuid), :name, '
            ":title, 'dataset', CAST(:org AS uuid), 'active', :private, :tier,"
            " :agg, 'county', CAST(:project AS uuid), CAST(:study AS uuid), "
            ':ptype, :vstatus, :tech, CAST(:states AS text[]), CASE WHEN '
            'CAST(:x AS float8) IS NULL THEN NULL ELSE ST_SetSRID(ST_MakePoint('
            'CAST(:x AS float8), CAST(:y AS float8)), 4326) END, '
            'CAST(:t0 AS date), CAST(:t1 AS date), CAST(:emb AS date))'),
            {'id': package_id, 'name': 'pkg-' + package_id[:8],
             'title': 'Package ' + package_id[:8], 'org': org_id,
             'private': tier == 'private', 'tier': tier,
             'agg': contributed, 'project': project_id,
             'study': project_id or package_id, 'ptype': package_type,
             'vstatus': validation_status, 'tech': technology,
             'states': list(states),
             'x': spatial_point[0] if spatial_point else None,
             'y': spatial_point[1] if spatial_point else None,
             't0': temporal[0], 't1': temporal[1], 'emb': embargo_until})
    if loaded:
        add_load(engine, package_id, org_id, package_type)
    return package_id


def add_load(engine, package_id: str, org_id: str,
             package_type: str = CAMTRAP) -> int:
    """A succeeded lineage.load_run for the package, as promotion records
    it (the previous one superseded)."""
    with engine.begin() as conn:
        conn.execute(sa.text(
            "UPDATE lineage.load_run SET status = 'superseded' WHERE "
            "package_id = CAST(:p AS uuid) AND status = 'succeeded'"),
            {'p': package_id})
        load_id = conn.execute(sa.text(
            'INSERT INTO lineage.load_run (package_id, owner_org_id, '
            "package_type, status, finished_at) VALUES (CAST(:p AS uuid), "
            "CAST(:o AS uuid), :t, 'succeeded', now()) RETURNING load_id"),
            {'p': package_id, 'o': org_id, 't': package_type}).scalar()
        conn.execute(sa.text(
            'UPDATE catalog.package SET warehouse_load_id = :l WHERE id = '
            'CAST(:p AS uuid)'), {'l': load_id, 'p': package_id})
    return load_id


def add_deployment(engine, package_id: str, org_id: str, state: str = TX,
                   days: float = 30, start: str = '2024-03-01',
                   facility_id: Optional[str] = None,
                   point: Optional[tuple] = None, height: float = 0.8) -> int:
    lon, lat = point or POINTS[state]
    begin = datetime.datetime.fromisoformat(start).replace(
        tzinfo=datetime.timezone.utc)
    end = begin + datetime.timedelta(days=days)
    with engine.begin() as conn:
        return conn.execute(sa.text(
            'INSERT INTO camtrap.deployment (deployment_id, latitude, '
            'longitude, geom, deployment_start, deployment_end, camera_height,'
            ' facility_id, facility_match, package_id, owner_org_id, load_id)'
            ' VALUES (:did, :lat, :lon, ST_SetSRID(ST_MakePoint(:lon, :lat), '
            '4326), :s, :e, :h, CAST(:f AS uuid), CASE WHEN CAST(:f AS uuid) '
            "IS NULL THEN 'none' ELSE 'explicit' END, CAST(:p AS uuid), "
            'CAST(:o AS uuid), 1) RETURNING deployment_pk'),
            {'did': 'dep-' + uuid.uuid4().hex[:8], 'lat': lat, 'lon': lon,
             's': begin, 'e': end, 'h': height, 'f': facility_id,
             'p': package_id, 'o': org_id}).scalar()


def add_observation(engine, deployment_pk: int, package_id: str, org_id: str,
                    name: str, count: int = 1, level: str = 'event',
                    observation_type: str = 'animal') -> None:
    with engine.begin() as conn:
        conn.execute(sa.text(
            'INSERT INTO camtrap.observation (observation_id, deployment_pk, '
            'deployment_id, event_start, observation_level, observation_type,'
            ' scientific_name, count, package_id, owner_org_id, load_id) '
            "SELECT :oid, d.deployment_pk, d.deployment_id, d.deployment_start"
            ', :lvl, :otype, :name, :n, CAST(:p AS uuid), CAST(:o AS uuid), 1 '
            'FROM camtrap.deployment d WHERE d.deployment_pk = :d'),
            {'oid': 'obs-' + uuid.uuid4().hex[:10], 'd': deployment_pk,
             'lvl': level, 'otype': observation_type, 'name': name,
             'n': count, 'p': package_id, 'o': org_id})


def add_study(engine, org_id: str, state: str = TX, species=('Canis latrans',),
              tier: str = 'public', aggregate: bool = False,
              project_id: Optional[str] = None, days: float = 30,
              **package_kwargs) -> str:
    """One dataset with one deployment that detected ``species``."""
    package_id = add_package(engine, org_id, tier=tier, aggregate=aggregate,
                             project_id=project_id, states=[state],
                             **package_kwargs)
    dep = add_deployment(engine, package_id, org_id, state=state, days=days)
    for name in species:
        add_observation(engine, dep, package_id, org_id, name)
    return package_id


def add_plot_survey(engine, package_id: str, org_id: str,
                    person_minutes: float, status: str = 'completed',
                    point: tuple = POINTS[TX],
                    start: str = '2024-03-02T07:30:00+00:00') -> None:
    """One REWI Observational survey at a new location, with its derived
    person-minutes, as the rewi_observational mapping writes them."""
    key = uuid.uuid4().hex[:8]
    with engine.begin() as conn:
        location = conn.execute(sa.text(
            'INSERT INTO renewable_wildlife_obs.sampling_location (sampling_location_id, site_id, latitude, '
            'longitude, geom, package_id, owner_org_id, load_id) VALUES '
            "(:l, 'SITE', :lat, :lon, ST_SetSRID(ST_MakePoint(:lon, :lat), "
            '4326), CAST(:p AS uuid), CAST(:o AS uuid), 1) '
            'RETURNING sampling_location_pk'),
            {'l': 'loc-' + key, 'lat': point[1], 'lon': point[0],
             'p': package_id, 'o': org_id}).scalar()
        conn.execute(sa.text(
            'INSERT INTO renewable_wildlife_obs.survey (survey_id, sampling_location_pk, sampling_location_id, '
            "event_start, event_end, survey_status, search_minutes, "
            'observers, person_minutes, package_id, owner_org_id, load_id) '
            "VALUES (:s, :lp, :l, CAST(:t AS timestamptz), CAST(:t AS "
            "timestamptz) + interval '1 hour', :st, :pm, 1, :pm, "
            'CAST(:p AS uuid), CAST(:o AS uuid), 1)'),
            {'s': 'surv-' + key, 'lp': location, 'l': 'loc-' + key,
             't': start, 'st': status, 'pm': person_minutes,
             'p': package_id, 'o': org_id})


def rows(engine, sql: str, **params):
    with engine.connect() as conn:
        return [dict(r) for r in conn.execute(sa.text(sql), params).mappings()]


def scalar(engine, sql: str, **params):
    with engine.connect() as conn:
        return conn.execute(sa.text(sql), params).scalar()
