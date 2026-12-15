# encoding: utf-8
"""The mart SQL against PostGIS: tier rules, the 5/3 rule with secondary
suppression, grants, idempotent application and the sim_training_set
contract (architecture.md 10.2; R15, R23, R24, R25)."""
import uuid

import pytest
import sqlalchemy as sa

from . import helpers
from .helpers import TX, WY

MART_VIEWS = [
    'mart.deployment_base', 'mart.detection_base', 'mart.package_effort',
    'mart.project_effort', 'mart.coverage_state', 'mart.coverage_hex50k',
    'mart.public_stats', 'mart.state_summary_registered',
    'mart.species_by_region_registered', 'mart.sim_training_set']
#: The columns component simapp reads (rewicov::sim_prepare_training and
#: apps/jobs/*.R), in the contract's order.
SIM_COLUMNS = [
    'deployment_pk', 'package_id', 'study_id', 'owner_org_id', 'facility_id',
    'technology', 'state_fips', 'bcr', 'eco_l3', 'scientific_name',
    'taxon_id', 'detections', 'camera_days', 'camera_height', 'panel_mount',
    'panel_height_min_m', 'row_spacing_m', 'fence_type',
    'wildlife_permeable_fence', 'vegetation_cover', 'vegetation_mgmt',
    'lighting', 'capacity_mw', 'total_area_ha', 'lon', 'lat']


def orgs(n):
    return [str(uuid.uuid4()) for _ in range(n)]


def _objects(engine):
    """Every mart object with its grants, for comparing two applies."""
    return helpers.rows(engine, """
        SELECT c.relname, c.relkind::text AS kind,
               coalesce(array_to_string(c.relacl, ','), '') AS acl,
               (SELECT count(*) FROM pg_index i WHERE i.indrelid = c.oid
                 AND i.indisunique) AS unique_indexes
          FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
         WHERE n.nspname = 'mart' AND c.relkind IN ('r', 'm', 'v')
         ORDER BY c.relname""")


def _functions(engine):
    return helpers.rows(engine, """
        SELECT p.proname, p.prosecdef,
               coalesce(array_to_string(p.proacl, ','), '') AS acl
          FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
         WHERE n.nspname = 'mart' ORDER BY p.proname""")


# -- application -----------------------------------------------------------------

def test_mart_sql_applies_twice_idempotently(marts, settings):
    from ckanext.rewi_schemas.insights import marts as mart_sql
    owner = marts.engines['owner']
    first = (_objects(owner), _functions(owner))
    names = {row['relname'] for row in first[0] if row['kind'] == 'm'}
    assert {v.split('.')[1] for v in MART_VIEWS} == names
    # Every materialized view has the unique index CONCURRENTLY needs.
    assert all(row['unique_indexes'] >= 1 for row in first[0]
               if row['kind'] == 'm')
    assert {f['proname'] for f in first[1]} == {
        'org_load_status', 'org_row_counts', 'org_unresolved_facility'}
    assert all(f['prosecdef'] for f in first[1])

    helpers.add_study(marts.engines['loader'], orgs(1)[0])
    mart_sql.apply(owner, settings)
    assert (_objects(owner), _functions(owner)) == first
    # Built data matches the second apply as well.
    assert helpers.scalar(owner, 'SELECT datasets FROM mart.public_stats'
                          ) == 1

    # A refresh of unchanged SQL refreshes concurrently, in file order.
    result = marts.refresh()
    assert result.action == 'refresh'
    assert result.views == MART_VIEWS
    assert helpers.scalar(owner, 'SELECT sql_hash FROM mart.build_info') == \
        mart_sql.template_hash(mart_sql.load_templates(), settings)


def test_changed_thresholds_rebuild_the_marts(marts):
    from ckanext.rewi_schemas.insights.config import Settings
    result = marts.refresh(settings=Settings(min_studies=2, min_owners=2))
    assert result.action == 'recreate'
    assert result.reason == 'SQL or thresholds changed'
    info = helpers.rows(marts.engines['owner'],
                        'SELECT min_studies, min_owners FROM mart.build_info')
    assert info == [{'min_studies': 2, 'min_owners': 2}]


def test_if_stale_leaves_current_marts_alone(marts, settings):
    """`refresh-marts --if-stale` (run at container start) builds nothing
    when the marts match the SQL and thresholds."""
    from ckanext.rewi_schemas.insights import marts as mart_sql
    owner = marts.engines['owner']
    before = helpers.scalar(owner, 'SELECT refreshed_at FROM mart.build_info')
    result = mart_sql.refresh(owner, settings, only_if_stale=True)
    assert result.action == 'none'
    assert result.views == []
    assert helpers.scalar(
        owner, 'SELECT refreshed_at FROM mart.build_info') == before


def test_if_stale_builds_missing_marts(warehouse, boundaries, settings):
    from ckanext.rewi_schemas.insights import marts as mart_sql
    with warehouse['owner'].begin() as conn:
        conn.execute(sa.text('DROP TABLE IF EXISTS mart.build_info'))
    result = mart_sql.refresh(warehouse['owner'], settings,
                              only_if_stale=True)
    assert result.action == 'recreate'
    assert result.reason == 'marts not built yet'


def test_missing_marts_are_built_by_a_refresh(warehouse, boundaries,
                                              settings):
    from ckanext.rewi_schemas.insights import marts as mart_sql
    with warehouse['owner'].begin() as conn:
        conn.execute(sa.text('DROP MATERIALIZED VIEW IF EXISTS '
                             'mart.deployment_base CASCADE'))
        conn.execute(sa.text('DROP TABLE IF EXISTS mart.build_info'))
    result = mart_sql.refresh(warehouse['owner'], settings)
    assert result.action == 'recreate'
    assert result.reason == 'marts not built yet'
    assert helpers.scalar(warehouse['owner'],
                          "SELECT to_regclass('mart.sim_training_set')")


# -- grants ------------------------------------------------------------------------

def _can(engine, role, obj, privilege='SELECT'):
    return helpers.scalar(engine, 'SELECT has_table_privilege(:r, :o, :p)',
                          r=role, o=obj, p=privilege)


def test_wh_app_cannot_select_sim_training_set(marts, wh_urls):
    owner = marts.engines['owner']
    assert not _can(owner, 'wh_app', 'mart.sim_training_set')
    assert not _can(owner, 'wh_mart', 'mart.sim_training_set')
    assert _can(owner, 'wh_trainer', 'mart.sim_training_set')
    # The roles that could connect really are refused.
    for role in ('app', 'mart'):
        if not wh_urls.get(role):
            continue
        engine = sa.create_engine(wh_urls[role])
        try:
            with engine.connect() as conn:
                with pytest.raises(sa.exc.ProgrammingError) as error:
                    conn.execute(sa.text(
                        'SELECT * FROM mart.sim_training_set LIMIT 1'))
                assert 'permission denied' in str(error.value)
        finally:
            engine.dispose()


def test_grants_follow_the_audiences(marts):
    owner = marts.engines['owner']
    public = ('mart.public_stats', 'mart.coverage_state',
              'mart.coverage_hex50k', 'mart.state_summary_registered',
              'mart.species_by_region_registered')
    for view in public:
        assert _can(owner, 'wh_mart', view), view
        assert _can(owner, 'wh_app', view), view
    for view in ('mart.package_effort', 'mart.project_effort'):
        assert _can(owner, 'wh_mart', view), view
        assert not _can(owner, 'wh_app', view), view
    for view in ('mart.deployment_base', 'mart.detection_base'):
        assert not _can(owner, 'wh_mart', view), view
        assert not _can(owner, 'wh_app', view), view
    for fn in ('mart.org_load_status(uuid)', 'mart.org_row_counts(uuid)',
               'mart.org_unresolved_facility(uuid)'):
        assert helpers.scalar(owner, "SELECT has_function_privilege("
                              "'wh_mart', :f, 'EXECUTE')", f=fn)
        assert not helpers.scalar(owner, "SELECT has_function_privilege("
                                  "'wh_app', :f, 'EXECUTE')", f=fn)
    # wh_trainer reads the training set and nothing else of mart.
    assert not _can(owner, 'wh_trainer', 'mart.public_stats')


# -- the 5/3 rule (R25) -------------------------------------------------------------

def _seed_six_and_four(loader):
    """Texas: 6 studies from 3 owners. Wyoming: 4 studies from 3 owners."""
    tx_orgs, wy_orgs = orgs(3), orgs(3)
    for i in range(6):
        helpers.add_study(loader, tx_orgs[i % 3], TX,
                          species=('Canis latrans', 'Lynx rufus'))
    for i in range(4):
        helpers.add_study(loader, wy_orgs[i % 3], WY,
                          species=('Antilocapra americana',), days=10)
    return tx_orgs, wy_orgs


def test_state_with_fewer_than_5_studies_is_suppressed_and_not_totalled(marts):
    _seed_six_and_four(marts.engines['loader'])
    marts.refresh()
    owner = marts.engines['owner']
    rows = helpers.rows(owner, 'SELECT * FROM mart.state_summary_registered')
    by_level = {}
    for row in rows:
        by_level.setdefault(row['level'], []).append(row)
    assert [r['state_fips'] for r in by_level['state']] == [TX]
    assert by_level['state'][0]['n_studies'] == 6
    assert by_level['state'][0]['n_owners'] == 3
    assert [r['state_fips'] for r in by_level['detail']] == [TX]
    # No row of any level for Wyoming...
    assert not [r for r in rows if r['state_fips'] == WY]
    # ...and the national total is Texas alone (secondary suppression).
    national = by_level['national'][0]
    assert (national['state_fips'], national['n_studies'],
            national['n_datasets'], national['n_deployments']) == (
        'US', 6, 6, 6)
    assert float(national['camera_days']) == 180.0

    species = helpers.rows(owner, 'SELECT region_type, region_id, '
                           'scientific_name, n_studies, '
                           'detections_per_100_days FROM '
                           'mart.species_by_region_registered')
    assert {(s['region_id'], s['scientific_name']) for s in species} == {
        (TX, 'Canis latrans'), (TX, 'Lynx rufus')}
    # Detections per 100 camera-days: 6 detections over 180 days.
    assert {float(s['detections_per_100_days']) for s in species} == {
        round(100 * 6 / 180, 3)}

    # The public map still shows Wyoming's (public) coverage: the 5/3 rule
    # is for the logged-in dashboards.
    wy = helpers.rows(owner, "SELECT n_datasets, n_species FROM "
                      "mart.coverage_state WHERE state_fips = :s AND "
                      "package_type = 'all' AND technology = 'all' AND "
                      "year = 0", s=WY)
    assert wy == [{'n_datasets': 4, 'n_species': 1}]


def test_five_studies_from_two_owners_stay_suppressed(marts):
    loader = marts.engines['loader']
    two = orgs(2)
    for i in range(5):
        helpers.add_study(loader, two[i % 2], TX)
    marts.refresh()
    assert helpers.scalar(marts.engines['owner'], 'SELECT count(*) FROM '
                          'mart.state_summary_registered WHERE level <> '
                          "'national'") == 0
    # One more owner releases the state.
    helpers.add_study(loader, orgs(1)[0], TX)
    marts.refresh()
    assert helpers.scalar(marts.engines['owner'], 'SELECT n_studies FROM '
                          "mart.state_summary_registered WHERE level = "
                          "'state'") == 6


def test_a_project_is_one_study(marts):
    loader = marts.engines['loader']
    owners = orgs(3)
    project = str(uuid.uuid4())
    # Five datasets, but three belong to one project: 3 studies.
    for _ in range(3):
        helpers.add_study(loader, owners[0], TX, project_id=project)
    helpers.add_study(loader, owners[1], TX)
    helpers.add_study(loader, owners[2], TX)
    marts.refresh()
    assert helpers.scalar(marts.engines['owner'], 'SELECT count(*) FROM '
                          "mart.state_summary_registered WHERE level = "
                          "'state'") == 0


# -- tier rules -----------------------------------------------------------------------

def test_meta_only_without_aggregate_use_counts_as_metadata_only(marts):
    loader = marts.engines['loader']
    owners = orgs(4)
    for i in range(4):
        helpers.add_study(loader, owners[i % 3], TX)
    hidden = helpers.add_study(loader, owners[3], TX, tier='meta_only',
                               aggregate=False,
                               species=('Puma concolor',), days=50)
    marts.refresh()
    owner = marts.engines['owner']

    # Coverage map: its metadata counts, its rows do not.
    tx = helpers.rows(owner, "SELECT n_datasets, n_organizations, "
                      "n_deployments, camera_days, n_species FROM "
                      "mart.coverage_state WHERE state_fips = :s AND "
                      "package_type = 'all' AND technology = 'all' AND "
                      "year = 0", s=TX)[0]
    assert (tx['n_datasets'], tx['n_organizations']) == (5, 4)
    assert (tx['n_deployments'], float(tx['camera_days']),
            tx['n_species']) == (4, 120.0, 1)

    stats = helpers.rows(owner, 'SELECT * FROM mart.public_stats')[0]
    assert stats['datasets'] == 5
    assert stats['species'] == 1          # Canis latrans; no Puma concolor
    assert float(stats['trap_days']) == 120.0
    assert stats['datasets_by_tier'] == {'public': 4, 'meta_only': 1}

    # Registered marts: 4 public studies only, so Texas is suppressed, and
    # Puma concolor appears nowhere.
    assert helpers.scalar(owner, "SELECT count(*) FROM "
                          "mart.state_summary_registered WHERE level = "
                          "'state'") == 0
    assert helpers.scalar(owner, "SELECT count(*) FROM "
                          "mart.species_by_region_registered WHERE "
                          "scientific_name = 'Puma concolor'") == 0
    assert helpers.scalar(owner, 'SELECT count(*) FROM mart.sim_training_set'
                          ' WHERE package_id = CAST(:p AS uuid)',
                          p=hidden) == 0

    # The owner contributes it, and promotion loads it: the dataset now
    # counts as the fifth study.
    with loader.begin() as conn:
        conn.execute(sa.text('UPDATE catalog.package SET allow_aggregate_use'
                             ' = true WHERE id = CAST(:p AS uuid)'),
                     {'p': hidden})
    helpers.add_load(loader, hidden, owners[3])
    marts.refresh()
    assert helpers.scalar(owner, "SELECT n_studies FROM "
                          "mart.state_summary_registered WHERE level = "
                          "'state' AND state_fips = :s", s=TX) == 5
    assert helpers.scalar(owner, 'SELECT count(*) FROM mart.sim_training_set'
                          ' WHERE package_id = CAST(:p AS uuid)',
                          p=hidden) == 1
    # Still nothing of it in the public statistics.
    assert helpers.scalar(owner, 'SELECT species FROM mart.public_stats') == 1


def _four_public_studies(loader):
    owners = orgs(3)
    for i in range(4):
        helpers.add_study(loader, owners[i % 3], TX)
    return owners


def _texas_studies(owner):
    return helpers.scalar(owner, "SELECT n_studies FROM "
                          "mart.state_summary_registered WHERE level = "
                          "'state' AND state_fips = :s", s=TX)


def test_a_contributed_private_dataset_counts(marts):
    """Contribution is open to every tier (client decision 2026-12-14): a
    Private dataset that is contributed is the fifth study, in the logged-in
    aggregates and the training set, never in the public measures."""
    loader = marts.engines['loader']
    _four_public_studies(loader)
    private = helpers.add_study(loader, orgs(1)[0], TX, tier='private',
                                aggregate=True, species=('Puma concolor',))
    marts.refresh()
    owner = marts.engines['owner']
    assert _texas_studies(owner) == 5
    assert helpers.scalar(owner, 'SELECT count(*) FROM mart.sim_training_set'
                          ' WHERE package_id = CAST(:p AS uuid)',
                          p=private) == 1
    assert helpers.scalar(owner, "SELECT count(*) FROM "
                          "mart.species_by_region_registered WHERE "
                          "scientific_name = 'Puma concolor'") == 0  # 1 study
    stats = helpers.rows(owner, 'SELECT * FROM mart.public_stats')[0]
    assert stats['species'] == 1 and float(stats['trap_days']) == 120.0


def test_a_restricted_dataset_that_is_not_contributed_does_not_count(marts):
    """Not contributed: not loaded, so not a study, even if rows of an
    earlier load have not been withdrawn yet."""
    loader = marts.engines['loader']
    _four_public_studies(loader)
    restricted = helpers.add_study(loader, orgs(1)[0], TX, tier='meta_only',
                                   aggregate=False)
    # Rows left behind as if the withdrawal had not run yet.
    helpers.add_load(loader, restricted, orgs(1)[0])
    marts.refresh()
    owner = marts.engines['owner']
    assert _texas_studies(owner) is None
    assert helpers.scalar(owner, 'SELECT count(*) FROM mart.deployment_base '
                          'WHERE aggregate_ok AND package_id = CAST(:p AS '
                          'uuid)', p=restricted) == 0
    assert helpers.scalar(owner, 'SELECT count(*) FROM mart.sim_training_set'
                          ' WHERE package_id = CAST(:p AS uuid)',
                          p=restricted) == 0


def test_an_embargoed_study_does_not_count_toward_the_5_3_rule(marts):
    """An embargoed dataset is contributed but not loaded (architecture.md
    6.7). Even with a current load (the embargo was set after it), it does
    not count until 00:00 UTC on the end date."""
    import datetime
    loader = marts.engines['loader']
    _four_public_studies(loader)
    tomorrow = (datetime.datetime.now(datetime.timezone.utc).date()
                + datetime.timedelta(days=1)).isoformat()
    embargoed = helpers.add_study(loader, orgs(1)[0], TX,
                                  embargo_until=tomorrow)
    helpers.add_load(loader, embargoed, orgs(1)[0])
    marts.refresh()
    owner = marts.engines['owner']
    assert _texas_studies(owner) is None
    stats = helpers.rows(owner, 'SELECT * FROM mart.public_stats')[0]
    assert float(stats['trap_days']) == 120.0  # its 30 days are not counted

    # The embargo ends today: released together with the data.
    today = datetime.datetime.now(datetime.timezone.utc).date().isoformat()
    with loader.begin() as conn:
        conn.execute(sa.text('UPDATE catalog.package SET embargo_until = '
                             'CAST(:d AS date) WHERE id = CAST(:p AS uuid)'),
                     {'d': today, 'p': embargoed})
    marts.refresh()
    assert _texas_studies(owner) == 5


def test_private_datasets_never_reach_public_counts(marts):
    loader = marts.engines['loader']
    org = orgs(1)[0]
    helpers.add_study(loader, org, TX)
    helpers.add_study(loader, org, TX, tier='private', aggregate=False,
                      species=('Ursus americanus',),
                      spatial_point=helpers.POINTS[TX])
    marts.refresh()
    owner = marts.engines['owner']
    stats = helpers.rows(owner, 'SELECT * FROM mart.public_stats')[0]
    assert stats['datasets'] == 1
    assert stats['datasets_by_tier'] == {'private': 1, 'public': 1}
    assert stats['species'] == 1
    assert helpers.scalar(owner, "SELECT max(n_datasets) FROM "
                          "mart.coverage_state") == 1
    assert helpers.scalar(owner, 'SELECT count(*) FROM '
                          'mart.coverage_hex50k') == 0


def test_coverage_filters_and_hexagons(marts):
    loader = marts.engines['loader']
    org = orgs(1)[0]
    point = helpers.POINTS[TX]
    helpers.add_study(loader, org, TX, spatial_point=point,
                      temporal=('2023-06-01', '2024-02-01'))
    helpers.add_study(loader, org, TX, technology='wind_onshore',
                      package_type='rewi_movement_v1', spatial_point=point,
                      temporal=('2024-01-01', '2024-12-31'))
    marts.refresh()
    owner = marts.engines['owner']

    def n(ptype='all', tech='all', year=0):
        return helpers.scalar(
            owner, 'SELECT n_datasets FROM mart.coverage_state WHERE '
                   'state_fips = :s AND package_type = :p AND technology = '
                   ':t AND year = :y', s=TX, p=ptype, t=tech, y=year)
    assert n() == 2
    assert n(tech='solar_pv') == 1
    assert n(ptype='rewi_movement_v1') == 1
    assert n(year=2023) == 1
    assert n(year=2024) == 2
    assert n(year=2022) is None

    hexes = helpers.rows(
        owner, "SELECT n_datasets, ST_Contains(geom, ST_SetSRID("
               "ST_MakePoint(:x, :y), 4326)) AS covers FROM "
               "mart.coverage_hex50k WHERE package_type = 'all' AND "
               "technology = 'all' AND year = 0", x=point[0], y=point[1])
    assert hexes and any(h['covers'] for h in hexes)
    assert max(h['n_datasets'] for h in hexes) == 2


def test_facilities_on_the_coverage_map(marts):
    from ckanext.rewi_schemas.tests.warehouse import helpers as wh
    loader = marts.engines['loader']
    wh.add_facility(loader, 'SOL-TX-0001', -100.5, 31.4)
    wh.add_facility(loader, 'WND-WY-0001', -107.1, 41.6,
                    technology='wind_onshore', confidential=True)
    marts.refresh()
    owner = marts.engines['owner']
    rows = helpers.rows(owner, "SELECT state_fips, technology, n_facilities "
                        "FROM mart.coverage_state WHERE package_type = 'all'"
                        " AND year = 0 ORDER BY 1, 2")
    assert {(r['state_fips'], r['technology'], r['n_facilities'])
            for r in rows} == {(TX, 'all', 1), (TX, 'solar_pv', 1),
                               (WY, 'all', 1), (WY, 'wind_onshore', 1)}
    assert helpers.scalar(owner, 'SELECT facilities FROM mart.public_stats'
                          ) == 2


# -- effort, detections and the training set ----------------------------------------

def test_media_level_duplicates_are_not_counted(marts):
    loader = marts.engines['loader']
    org = orgs(1)[0]
    pkg = helpers.add_package(loader, org)
    dep = helpers.add_deployment(loader, pkg, org)
    helpers.add_observation(loader, dep, pkg, org, 'Canis latrans')
    for _ in range(3):
        helpers.add_observation(loader, dep, pkg, org, 'Canis latrans',
                                level='media')
    helpers.add_observation(loader, dep, pkg, org, None,
                            observation_type='blank')
    marts.refresh()
    assert helpers.rows(marts.engines['owner'], 'SELECT scientific_name, '
                        'detections FROM mart.detection_base') == [
        {'scientific_name': 'Canis latrans', 'detections': 1}]


def test_sim_training_set_contract(marts):
    from ckanext.rewi_schemas.tests.warehouse import helpers as wh
    loader = marts.engines['loader']
    org = orgs(1)[0]
    facility = wh.add_facility(loader, 'SOL-TX-0042', -100.44, 31.453)
    pkg = helpers.add_package(loader, org)
    with_species = helpers.add_deployment(loader, pkg, org,
                                          facility_id=facility)
    helpers.add_observation(loader, with_species, pkg, org, 'Canis latrans')
    helpers.add_observation(loader, with_species, pkg, org, 'Canis latrans')
    helpers.add_observation(loader, with_species, pkg, org, 'Lynx rufus')
    empty = helpers.add_deployment(loader, pkg, org)
    helpers.add_deployment(loader, pkg, org, days=0)  # no effort: left out
    fac_pkg = helpers.add_package(loader, org, package_type='rewi_facility_v1')
    with loader.begin() as conn:
        conn.execute(sa.text(
            "INSERT INTO facility.characteristics (facility_id, facility_code,"
            " valid_from, panel_mount, panel_height_min_m, vegetation_cover, "
            "total_area_ha, package_id, owner_org_id, load_id) VALUES ("
            "CAST(:f AS uuid), 'SOL-TX-0042', '2020-01-01', 'single_axis_"
            "tracker', 0.9, 'native_grassland', 120, CAST(:p AS uuid), "
            "CAST(:o AS uuid), 1)"), {'f': facility, 'p': fac_pkg, 'o': org})
        conn.execute(sa.text(
            "INSERT INTO operations.schedule (event_id, facility_id, "
            "activity_type, start_ts, package_id, owner_org_id, load_id) "
            "VALUES ('mow-1', CAST(:f AS uuid), 'mowing', '2024-01-15', "
            "CAST(:p AS uuid), CAST(:o AS uuid), 1)"),
            {'f': facility, 'p': fac_pkg, 'o': org})
    marts.refresh()
    owner = marts.engines['owner']
    columns = [r['attname'] for r in helpers.rows(
        owner, "SELECT attname FROM pg_attribute WHERE attrelid = "
               "'mart.sim_training_set'::regclass AND attnum > 0 AND NOT "
               "attisdropped ORDER BY attnum")]
    assert columns == SIM_COLUMNS
    rows = helpers.rows(owner, 'SELECT * FROM mart.sim_training_set ORDER BY'
                        ' deployment_pk, scientific_name')
    assert [(r['deployment_pk'], r['scientific_name'], r['detections'])
            for r in rows] == [(with_species, 'Canis latrans', 2),
                               (with_species, 'Lynx rufus', 1),
                               (empty, None, 0)]
    assert all(float(r['camera_days']) == 30.0 for r in rows)
    first = rows[0]
    assert (first['technology'], first['panel_mount'],
            first['vegetation_mgmt'], float(first['total_area_ha']),
            first['state_fips'], round(first['lon'], 2)) == (
        'solar_pv', 'single_axis_tracker', 'mow', 120.0, TX, -100.44)
    assert rows[2]['technology'] is None and rows[2]['vegetation_mgmt'] is None


def test_project_effort_separates_public_from_opt_in(marts):
    loader = marts.engines['loader']
    project = str(uuid.uuid4())
    org_a, org_b = orgs(2)
    helpers.add_study(loader, org_a, TX, project_id=project, days=10)
    helpers.add_study(loader, org_b, TX, project_id=project, days=20,
                      tier='meta_only', aggregate=True,
                      species=('Puma concolor',))
    helpers.add_study(loader, org_b, TX, project_id=project, days=40,
                      tier='private', aggregate=False)
    marts.refresh()
    row = helpers.rows(marts.engines['owner'], 'SELECT * FROM '
                       'mart.project_effort WHERE project_id = '
                       'CAST(:p AS uuid)', p=project)[0]
    assert (row['n_datasets'], float(row['camera_days']), row['n_species'],
            row['n_owners']) == (2, 30.0, 2, 2)
    assert (row['public_n_datasets'], float(row['public_camera_days']),
            row['public_n_species']) == (1, 10.0, 1)


def test_plot_surveys_count_as_survey_effort(marts):
    """REWI Observational surveys are the survey effort of their dataset and project
    (effort.v_plot_effort): aborted ones carry none, and only datasets that
    allow aggregate use reach the project."""
    loader = marts.engines['loader']
    project = str(uuid.uuid4())
    org_a, org_b = orgs(2)
    shared = helpers.add_package(loader, org_a, tier='meta_only',
                                 aggregate=True, project_id=project,
                                 package_type='rewi_observational_1_0_0')
    closed = helpers.add_package(loader, org_b, tier='private',
                                 project_id=project,
                                 package_type='rewi_observational_1_0_0')
    helpers.add_plot_survey(loader, shared, org_a, 28)
    helpers.add_plot_survey(loader, shared, org_a, 62)
    helpers.add_plot_survey(loader, shared, org_a, 30, status='aborted')
    helpers.add_plot_survey(loader, closed, org_b, 600)
    marts.refresh()
    owner = marts.engines['owner']
    effort = {r['package_id']: r for r in helpers.rows(
        owner, 'SELECT package_id::text, n_surveys, survey_person_hours, '
        'first_ts IS NOT NULL AS dated FROM mart.package_effort')}
    assert (effort[shared]['n_surveys'],
            float(effort[shared]['survey_person_hours']),
            effort[shared]['dated']) == (2, 1.5, True)
    assert effort[closed]['n_surveys'] == 1
    row = helpers.rows(owner, 'SELECT * FROM mart.project_effort WHERE '
                       'project_id = CAST(:p AS uuid)', p=project)[0]
    assert (row['n_datasets'], row['n_surveys'],
            float(row['survey_person_hours'])) == (1, 2, 1.5)
    assert (row['public_n_datasets'], row['public_n_surveys']) == (0, 0)


# -- organization functions (R23) -----------------------------------------------------

def test_org_functions_return_only_that_organization(marts, wh_urls):
    loader = marts.engines['loader']
    mine, theirs = orgs(2)
    # The load history is written below.
    pkg = helpers.add_package(loader, mine, loaded=False)
    other = helpers.add_package(loader, theirs, loaded=False)
    with loader.begin() as conn:
        for package_id, org, status, counts in (
                (pkg, mine, 'superseded', '{"camtrap.deployment": 1}'),
                (pkg, mine, 'succeeded',
                 '{"camtrap.deployment": 3, "camtrap.observation": 9, '
                 '"staging.deployments": 3}'),
                (other, theirs, 'succeeded', '{"camtrap.deployment": 7}')):
            conn.execute(sa.text(
                "INSERT INTO lineage.load_run (package_id, owner_org_id, "
                "package_type, status, finished_at, row_counts) VALUES ("
                "CAST(:p AS uuid), CAST(:o AS uuid), 'camtrap_dp_1_0_2', :s, "
                "now(), CAST(:c AS jsonb))"),
                {'p': package_id, 'o': org, 's': status, 'c': counts})
        conn.execute(sa.text(
            "INSERT INTO lineage.unresolved_facility (package_id, "
            "owner_org_id, role, value, n_rows) VALUES (CAST(:p AS uuid), "
            "CAST(:o AS uuid), 'deployments', 'SITE-9', 4)"),
            {'p': pkg, 'o': mine})
    engine = sa.create_engine(wh_urls['mart']) if wh_urls.get('mart') \
        else marts.engines['owner']
    try:
        loads = helpers.rows(engine, 'SELECT package_id::text AS package_id,'
                             ' status, current_load_id FROM '
                             'mart.org_load_status(CAST(:o AS uuid))', o=mine)
        assert [(r['package_id'], r['status']) for r in loads] == [
            (pkg, 'succeeded')]
        counts = helpers.rows(engine, 'SELECT measure, value FROM '
                              'mart.org_row_counts(CAST(:o AS uuid)) ORDER '
                              'BY measure', o=mine)
        assert counts == [{'measure': 'camtrap.deployment', 'value': 3},
                          {'measure': 'camtrap.observation', 'value': 9}]
        unresolved = helpers.rows(engine, 'SELECT value, n_rows FROM '
                                  'mart.org_unresolved_facility(CAST(:o AS '
                                  'uuid))', o=mine)
        assert unresolved == [{'value': 'SITE-9', 'n_rows': 4}]
        assert helpers.rows(engine, 'SELECT * FROM mart.org_unresolved_'
                            'facility(CAST(:o AS uuid))', o=theirs) == []
    finally:
        if engine is not marts.engines['owner']:
            engine.dispose()


def test_org_load_status_says_contribution_and_embargo(marts, wh_urls):
    """Phase 5: the dashboard tells "Not contributed" and "Embargoed until"
    from "Not loaded" (catalog.is_embargoed / catalog.loadable, wh0004)."""
    import datetime
    loader = marts.engines['loader']
    mine, = orgs(1)
    later = (datetime.date.today() + datetime.timedelta(days=400)).isoformat()
    loaded = helpers.add_package(loader, mine, tier='public')
    restricted = helpers.add_package(loader, mine, tier='meta_only')
    embargoed = helpers.add_package(loader, mine, tier='meta_only',
                                    aggregate=True, embargo_until=later)
    engine = sa.create_engine(wh_urls['mart']) if wh_urls.get('mart') \
        else marts.engines['owner']
    try:
        rows = {r['package_id']: r for r in helpers.rows(
            engine, 'SELECT package_id::text AS package_id, embargo_until, '
            'contributed, embargoed, loadable, in_warehouse FROM '
            'mart.org_load_status(CAST(:o AS uuid))', o=mine)}
    finally:
        if engine is not marts.engines['owner']:
            engine.dispose()
    assert rows[loaded]['contributed'] and rows[loaded]['in_warehouse']
    assert rows[loaded]['loadable'] and not rows[loaded]['embargoed']
    assert rows[restricted]['contributed'] is False
    assert rows[restricted]['loadable'] is False
    assert rows[restricted]['in_warehouse'] is False
    assert rows[embargoed]['contributed'] is True
    assert rows[embargoed]['embargoed'] is True
    assert rows[embargoed]['loadable'] is False
    assert rows[embargoed]['in_warehouse'] is False
    assert rows[embargoed]['embargo_until'].isoformat() == later
