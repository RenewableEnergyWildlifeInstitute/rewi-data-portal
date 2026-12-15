# encoding: utf-8
"""The Warehouse schema: alembic round trip, the unvalidated CHECK, roles,
grants and row security (architecture.md 1.3-1.4, 4.6)."""
import pytest

import sqlalchemy as sa

from . import helpers

#: The newest built-in Warehouse revision.
HEAD = 'wh0007_analyst_ext'

FACT_TABLES = (
    'core.facility', 'core.site', 'camtrap.deployment', 'camtrap.media',
    'camtrap.observation', 'movement.animal', 'movement.tag',
    'movement.tag_deployment', 'movement.gps_fix',
    'facility.characteristics', 'facility.infrastructure_unit',
    'operations.schedule', 'renewable_wildlife_obs.site', 'renewable_wildlife_obs.sampling_location',
    'renewable_wildlife_obs.sampling_location_habitat', 'renewable_wildlife_obs.sampling_location_management',
    'renewable_wildlife_obs.sampling_location_group', 'renewable_wildlife_obs.taxon', 'renewable_wildlife_obs.survey',
    'renewable_wildlife_obs.survey_covariate', 'renewable_wildlife_obs.observation')
SCHEMAS = ('catalog', 'core', 'camtrap', 'movement', 'facility', 'operations',
           'effort', 'literature', 'lineage', 'staging', 'covariates', 'mart',
           'sim', 'renewable_wildlife_obs')


def _schemas(engine):
    return {r[0] for r in helpers.rows(
        engine, 'SELECT nspname FROM pg_namespace')}


def test_upgrade_downgrade_round_trip(wh_schema, wh_engines):
    from ckanext.rewi_schemas.warehouse import migrate
    url = wh_schema['owner']
    owner = wh_engines['owner']
    assert migrate.current_heads(url) == migrate.script_heads(False)

    migrate.downgrade('base', url, include_types=False)
    assert migrate.current_heads(url) == []
    assert not set(SCHEMAS) & _schemas(owner)

    migrate.upgrade(url, include_types=False)
    assert set(SCHEMAS) <= _schemas(owner)
    assert migrate.current_heads(url) == [HEAD]
    # The data revision loaded the covariate definitions from the CSV.
    assert helpers.scalar(owner, 'SELECT count(*) FROM covariates.definition'
                          ) == 67
    assert helpers.scalar(
        owner, "SELECT unit FROM covariates.definition WHERE variable = "
               "'elevation'") == 'meters'

    # wh0004 added the embargo column and the eligibility views; going back
    # removes them again.
    assert helpers.scalar(owner, "SELECT to_regclass("
                          "'catalog.v_loadable_package')") is not None
    migrate.downgrade('wh0003_plot_surveys', url, include_types=False)
    assert helpers.scalar(owner, "SELECT to_regclass("
                          "'catalog.v_loadable_package')") is None
    assert helpers.scalar(
        owner, "SELECT count(*) FROM information_schema.columns WHERE "
               "table_schema = 'catalog' AND table_name = 'package' AND "
               "column_name = 'embargo_until'") == 0

    # wh0003 replaced effort.survey_effort with the solar_obs schema (now
    # renewable_wildlife_obs); going back restores the (empty) table and
    # drops it.
    assert helpers.scalar(owner, "SELECT to_regclass('effort.survey_effort')"
                          ) is None
    migrate.downgrade('wh0002_reference_data', url, include_types=False)
    assert helpers.scalar(owner, "SELECT to_regclass('effort.survey_effort')"
                          ) is not None
    assert not {'solar_obs', 'renewable_wildlife_obs'} & _schemas(owner)
    assert helpers.scalar(owner, 'SELECT count(*) FROM effort.v_all_effort'
                          ) == 0

    migrate.downgrade('wh0001_initial', url, include_types=False)
    assert helpers.scalar(owner, 'SELECT count(*) FROM covariates.definition'
                          ) == 0
    migrate.upgrade(url, include_types=False)
    assert migrate.current_heads(url) == [HEAD]


def _schema_state(engine, schema, locations='sampling_locations'):
    """What the rename must carry over: the row, the dossier functions,
    the effort views (with security_invoker) and the row security."""
    return (
        helpers.rows(engine, 'SELECT site_id FROM {}.site'.format(schema)),
        helpers.scalar(engine, "SELECT value FROM core.facility_dossier("
                       "'00000000-0000-0000-0000-000000000001') "
                       "WHERE measure = 'plot_surveys'"),
        helpers.scalar(engine, "SELECT count(*) FROM core.facility_dossier_detail("
                       "'00000000-0000-0000-0000-000000000001', :d)", d=locations),
        schema + '.survey' in helpers.scalar(
            engine, "SELECT pg_get_viewdef('effort.v_all_effort'::regclass)"),
        helpers.rows(engine, "SELECT relname, reloptions FROM pg_class WHERE relname "
                     "IN ('v_plot_effort', 'v_all_effort') ORDER BY 1"),
        helpers.scalar(engine, 'SELECT count(*) FROM pg_policies WHERE schemaname = '
                       ':s', s=schema))


def test_wh0005_renames_solar_obs_and_keeps_the_data(wh_schema, warehouse):
    from ckanext.rewi_schemas.warehouse import migrate
    url, owner = wh_schema['owner'], warehouse['owner']
    with warehouse['loader'].begin() as conn:
        conn.execute(sa.text(
            "INSERT INTO renewable_wildlife_obs.site (site_id, package_id, load_id) "
            "VALUES ('SITE-KEEP', '00000000-0000-0000-0000-0000000000aa', 1)"))
    try:
        renamed = _schema_state(owner, 'renewable_wildlife_obs')
        assert renamed[0] == [('SITE-KEEP',)]
        assert renamed[3] is True and renamed[4] == [
            ('v_all_effort', ['security_invoker=true']),
            ('v_plot_effort', ['security_invoker=true'])]
        assert renamed[5] == 27  # three policies on each of the nine tables
        assert 'renewable_wildlife_obs.' in helpers.scalar(
            owner, "SELECT pg_get_functiondef('core.facility_dossier(uuid)'"
                   "::regprocedure)")

        migrate.downgrade('wh0004_contribution', url, include_types=False)
        assert 'renewable_wildlife_obs' not in _schemas(owner)
        back = _schema_state(owner, 'solar_obs', 'plot_locations')
        assert back[0] == [('SITE-KEEP',)] and back[1:5] == renamed[1:5]
        assert back[5] == 18  # wh0007's analyst_ext_read went with it
        assert 'renewable_wildlife_obs' not in helpers.scalar(
            owner, "SELECT pg_get_viewdef('effort.v_all_effort'::regclass)")

        migrate.upgrade(url, include_types=False)
        assert _schema_state(owner, 'renewable_wildlife_obs') == renamed
        assert 'solar_obs' not in _schemas(owner)
    finally:
        migrate.upgrade(url, include_types=False)
        with warehouse['loader'].begin() as conn:
            conn.execute(sa.text(
                "DELETE FROM renewable_wildlife_obs.site WHERE site_id = 'SITE-KEEP'"))


FENCE_COLUMNS = ['fence_gap_comments', 'fence_gap_height_m', 'fence_gap_width_m',
                 'fence_gaps', 'fence_height_m', 'fence_type']
RENAMED = {'location': 'sampling_location', 'location_habitat': 'sampling_location_habitat',
           'location_management': 'sampling_location_management',
           'location_group': 'sampling_location_group'}


def _obs_names(engine):
    """Tables, columns, constraints, indexes and sequences of
    renewable_wildlife_obs whose names mention a location."""
    return {
        'tables': [r[0] for r in helpers.rows(
            engine, "SELECT relname FROM pg_class c JOIN pg_namespace n ON n.oid = "
                    "c.relnamespace WHERE nspname = 'renewable_wildlife_obs' AND relkind IN "
                    "('r', 'i', 'S') AND relname LIKE '%location%' ORDER BY 1")],
        'columns': [tuple(r) for r in helpers.rows(
            engine, "SELECT table_name, column_name FROM information_schema.columns "
                    "WHERE table_schema = 'renewable_wildlife_obs' AND column_name LIKE "
                    "'%location%' ORDER BY 1, 2")],
        'constraints': [r[0] for r in helpers.rows(
            engine, "SELECT conname FROM pg_constraint c JOIN pg_namespace n ON n.oid = "
                    "c.connamespace WHERE nspname = 'renewable_wildlife_obs' AND conname "
                    "LIKE '%location%' ORDER BY 1")]}


def _fence_columns(engine):
    return [r[0] for r in helpers.rows(
        engine, "SELECT column_name FROM information_schema.columns WHERE "
                "table_schema = 'renewable_wildlife_obs' AND table_name = 'sampling_location' "
                "AND column_name LIKE 'fence%' ORDER BY 1")]


def test_wh0006_renames_to_sampling_locations_and_back(wh_schema, warehouse):
    """Every name follows the standard's sampling locations, the dossier
    function too; a sampling location may be in two groups of one type; the
    downgrade restores every original name."""
    from ckanext.rewi_schemas.warehouse import migrate
    url, owner = wh_schema['owner'], warehouse['owner']
    package = '00000000-0000-0000-0000-0000000000ab'
    insert = ("INSERT INTO renewable_wildlife_obs.{t} ({c}, group_type, group_id, "
              "package_id, load_id) VALUES ('LOC-1', 'pair', :g, '{p}', 1)")
    new = insert.format(t='sampling_location_group', c='sampling_location_id', p=package)
    try:
        after = _obs_names(owner)
        assert _fence_columns(owner) == FENCE_COLUMNS
        assert not [n for n in after['tables'] + after['constraints']
                    if 'location' in n and 'sampling_location' not in n]
        assert not [c for c in after['columns'] if 'sampling_location' not in c[1]]
        assert 'sampling_location_natural_key' in after['constraints']
        body = helpers.scalar(owner, "SELECT pg_get_functiondef('core.facility_dossier_detail"
                                     "(uuid, text, integer)'::regprocedure)")
        assert 'renewable_wildlife_obs.sampling_location l' in body
        assert "'sampling_locations'" in body and "'plot_locations'" not in body
        with warehouse['loader'].begin() as conn:
            conn.execute(sa.text(new), {'g': 'PAIR-1'})
            conn.execute(sa.text(new), {'g': 'PAIR-2'})
        with warehouse['loader'].begin() as conn:
            conn.execute(sa.text(
                "DELETE FROM renewable_wildlife_obs.sampling_location_group WHERE "
                "package_id = '{}'".format(package)))

        migrate.downgrade('wh0005_renewable_wildlife_obs', url, include_types=False)
        before = _obs_names(owner)
        assert not [n for n in before['tables'] + before['constraints']
                    if 'sampling_location' in n]
        assert set(RENAMED) <= set(before['tables'])
        assert 'location_group_package_id_location_id_group_type_key' in before['constraints']
        assert "'plot_locations'" in helpers.scalar(
            owner, "SELECT pg_get_functiondef('core.facility_dossier_detail"
                   "(uuid, text, integer)'::regprocedure)")
        old = insert.format(t='location_group', c='location_id', p=package)
        with warehouse['loader'].begin() as conn:
            conn.execute(sa.text(old), {'g': 'PAIR-1'})
        with pytest.raises(sa.exc.IntegrityError):
            with warehouse['loader'].begin() as conn:
                conn.execute(sa.text(old), {'g': 'PAIR-2'})
        with warehouse['loader'].begin() as conn:
            conn.execute(sa.text(
                "DELETE FROM renewable_wildlife_obs.location_group WHERE package_id = "
                "'{}'".format(package)))

        migrate.upgrade(url, include_types=False)
        assert _obs_names(owner) == after
    finally:
        migrate.upgrade(url, include_types=False)
        with warehouse['loader'].begin() as conn:
            conn.execute(sa.text(
                "DELETE FROM renewable_wildlife_obs.sampling_location_group WHERE "
                "package_id = '{}'".format(package)))

def test_every_listed_table_and_view_exists(warehouse):
    expected = [
        'catalog.package', 'catalog.organization', 'catalog.project',
        'catalog.paper', 'core.facility', 'core.facility_alias', 'core.site',
        'core.taxon', 'core.us_state', 'core.us_county', 'core.bcr',
        'core.ecoregion_l3', 'camtrap.deployment', 'camtrap.media',
        'camtrap.observation', 'movement.animal', 'movement.tag',
        'movement.tag_deployment', 'movement.gps_fix',
        'facility.characteristics', 'facility.infrastructure_unit',
        'operations.schedule', 'renewable_wildlife_obs.site', 'renewable_wildlife_obs.sampling_location',
        'renewable_wildlife_obs.sampling_location_habitat', 'renewable_wildlife_obs.sampling_location_management',
        'renewable_wildlife_obs.sampling_location_group', 'renewable_wildlife_obs.taxon', 'renewable_wildlife_obs.survey',
        'renewable_wildlife_obs.survey_covariate', 'renewable_wildlife_obs.observation',
        'effort.v_camtrap_effort', 'effort.v_movement_effort',
        'effort.v_plot_effort', 'effort.v_all_effort',
        'literature.paper_dataset', 'literature.paper_project',
        'literature.paper_facility', 'literature.paper_taxon',
        'lineage.load_run', 'lineage.resource_version',
        'lineage.unvalidated_blob', 'lineage.external_identifier',
        'lineage.unresolved_facility', 'covariates.definition',
        'covariates.site_covariate', 'covariates.cache_index',
        'sim.model_run', 'sim.model_species', 'core.v_facility_public',
        'catalog.v_loadable_package', 'catalog.v_warehouse_package']
    for name in expected:
        assert helpers.scalar(warehouse['owner'], 'SELECT to_regclass(:n)',
                              n=name) is not None, name


def test_lineage_columns_and_package_unique_keys(warehouse):
    for table in FACT_TABLES:
        if table == 'core.facility':
            continue
        schema, name = table.split('.')
        columns = {r[0] for r in helpers.rows(
            warehouse['owner'],
            'SELECT column_name FROM information_schema.columns WHERE '
            'table_schema = :s AND table_name = :t', s=schema, t=name)}
        assert {'package_id', 'resource_id', 'owner_org_id', 'load_id',
                'src_row'} <= columns, table
        unique = helpers.rows(
            warehouse['owner'],
            "SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE "
            "conrelid = CAST(:t AS regclass) AND contype = 'u'", t=table)
        assert any('package_id' in r[0] for r in unique), table


def test_load_run_check_refuses_unvalidated(warehouse):
    import sqlalchemy as sa
    with pytest.raises(sa.exc.IntegrityError) as raised:
        with warehouse['loader'].begin() as conn:
            conn.execute(sa.text(
                "INSERT INTO lineage.load_run (package_id, package_type) "
                "VALUES (gen_random_uuid(), 'unvalidated')"))
    assert 'load_run_package_type_check' in str(raised.value)


def test_exactly_three_policies_on_every_fact_table(warehouse):
    for table in FACT_TABLES:
        forced = helpers.rows(
            warehouse['owner'], 'SELECT relrowsecurity, relforcerowsecurity '
            'FROM pg_class WHERE oid = CAST(:t AS regclass)', t=table)
        assert forced == [(True, True)], table
        policies = helpers.rows(
            warehouse['owner'], 'SELECT policyname, cmd, roles::text[] FROM '
            'pg_policies WHERE schemaname || \'.\' || tablename = :t '
            'ORDER BY 1', t=table)
        assert [p[0] for p in policies] == [
            'analyst_ext_read', 'analyst_read', 'loader_all'], table
        # Outside analysts (wh0007): read only, their grant's packages.
        assert (policies[0][1], policies[0][2]) == ('SELECT',
                                                    ['wh_analyst_ext'])
        assert policies[1][1] == 'SELECT'
        assert sorted(policies[1][2]) == ['wh_analyst', 'wh_owner']
        assert (policies[2][1], policies[2][2]) == ('ALL', ['wh_loader'])


def _load_camtrap(warehouse, registry_types, settings):
    from ckanext.rewi_schemas.warehouse import loader
    helpers.add_facility(warehouse['loader'], 'SOL-TX-0042', -100.44, 31.453)
    request = helpers.make_request(registry_types, 'camtrap_dp_1_0_2')
    helpers.mirror_request(warehouse['loader'], request)
    result = loader.run_load(warehouse['loader'], request, settings)
    assert result.status == 'succeeded', result.error
    return result


def test_a_role_granted_a_fact_table_by_mistake_sees_no_rows(
        warehouse, registry_types, settings):
    """wh_app reads aggregates only; even an explicit GRANT on
    camtrap.observation shows it nothing (FORCE row security). Uses
    wh_mart when the test environment has no wh_app login."""
    import sqlalchemy as sa
    _load_camtrap(warehouse, registry_types, settings)
    role = 'app' if 'app' in warehouse else 'mart'
    engine = warehouse[role]
    with pytest.raises(sa.exc.ProgrammingError):  # not granted at all
        helpers.scalar(engine, 'SELECT count(*) FROM camtrap.observation')
    with warehouse['owner'].begin() as conn:
        conn.execute(sa.text('GRANT USAGE ON SCHEMA camtrap TO wh_{0}; '
                             'GRANT SELECT ON camtrap.observation TO '
                             'wh_{0}'.format(role)))
    try:
        assert helpers.scalar(engine,
                              'SELECT count(*) FROM camtrap.observation') == 0
        # The rows are there: the owner (analyst_read) and the loader see
        # all six.
        assert helpers.scalar(warehouse['owner'],
                              'SELECT count(*) FROM camtrap.observation') == 6
        assert helpers.scalar(warehouse['loader'],
                              'SELECT count(*) FROM camtrap.observation') == 6
    finally:
        with warehouse['owner'].begin() as conn:
            conn.execute(sa.text(
                'REVOKE SELECT ON camtrap.observation FROM wh_{0}; REVOKE '
                'USAGE ON SCHEMA camtrap FROM wh_{0}'.format(role)))


def test_web_roles_reach_only_what_they_are_granted(warehouse):
    import sqlalchemy as sa
    helpers.add_facility(warehouse['loader'], 'SOL-AA-0001', -100.0, 31.0)
    helpers.add_facility(warehouse['loader'], 'SOL-AA-0002', -100.0, 31.1,
                         confidential=True)
    mart = warehouse['mart']
    assert helpers.rows(mart, 'SELECT facility_code FROM '
                        'core.v_facility_public') == [('SOL-AA-0001',)]
    for sql in ('SELECT 1 FROM core.facility',
                'SELECT 1 FROM lineage.load_run',
                "SELECT * FROM core.facility_dossier('SOL-AA-0001')"):
        with pytest.raises(sa.exc.ProgrammingError):
            helpers.scalar(mart, sql)
    dossier = warehouse['dossier']
    assert helpers.scalar(
        dossier, "SELECT count(*) FROM core.facility_dossier('SOL-AA-0002')"
    ) == 10
    for sql in ('SELECT 1 FROM core.facility',
                'SELECT 1 FROM core.v_facility_public',
                'SELECT core.ensure_gps_partition(2030)'):
        with pytest.raises(sa.exc.ProgrammingError):
            helpers.scalar(dossier, sql)


def test_mart_objects_are_readable_by_mart_and_app(warehouse):
    """Component insights creates mart objects as wh_owner; the default
    privileges make them readable by wh_mart and wh_app."""
    import sqlalchemy as sa
    with warehouse['owner'].begin() as conn:
        conn.execute(sa.text('CREATE TABLE mart.rewi_wh_probe AS SELECT 1 '
                             'AS x'))
    try:
        assert helpers.scalar(warehouse['mart'],
                              'SELECT x FROM mart.rewi_wh_probe') == 1
        if 'app' in warehouse:
            assert helpers.scalar(warehouse['app'],
                                  'SELECT x FROM mart.rewi_wh_probe') == 1
    finally:
        with warehouse['owner'].begin() as conn:
            conn.execute(sa.text('DROP TABLE mart.rewi_wh_probe'))


def test_gps_partitions_are_protected_too(warehouse):
    import sqlalchemy as sa
    with warehouse['loader'].begin() as conn:
        name = conn.execute(sa.text(
            'SELECT core.ensure_gps_partition(2031)')).scalar()
        again = conn.execute(sa.text(
            'SELECT core.ensure_gps_partition(2031)')).scalar()
    assert name == again == 'movement.gps_fix_2031'
    assert helpers.rows(
        warehouse['owner'], 'SELECT relrowsecurity, relforcerowsecurity FROM '
        "pg_class WHERE oid = 'movement.gps_fix_2031'::regclass") == [
            (True, True)]
    assert helpers.scalar(
        warehouse['owner'], "SELECT count(*) FROM pg_policies WHERE "
        "schemaname = 'movement' AND tablename = 'gps_fix_2031'") == 3
    assert helpers.scalar(
        warehouse['owner'], "SELECT has_table_privilege('wh_analyst_ext', "
        "'movement.gps_fix_2031', 'SELECT')")
    with pytest.raises(sa.exc.InternalError):
        with warehouse['loader'].begin() as conn:
            conn.execute(sa.text('SELECT core.ensure_gps_partition(1066)'))


def test_facility_trigger_derives_locations(warehouse, boundaries):
    helpers.add_facility(warehouse['loader'], 'SOL-TX-9001', -100.44, 31.45)
    helpers.add_facility(warehouse['loader'], 'SOL-TX-9002', -100.44, 31.45,
                         confidential=True)
    rows = dict((r[0], r[1:]) for r in helpers.rows(
        warehouse['loader'],
        'SELECT facility_code, state_fips, county_fips, ST_X(geom_public), '
        "ST_Y(geom_public) FROM core.facility WHERE facility_code LIKE "
        "'SOL-TX-900%'"))
    assert rows['SOL-TX-9001'][:2] == ('48', '48451')
    assert rows['SOL-TX-9001'][2:] == (-100.44, 31.45)
    # Confidential: the county's interior point, not the facility.
    assert rows['SOL-TX-9002'][:2] == ('48', '48451')
    assert rows['SOL-TX-9002'][2:] != (-100.44, 31.45)
    assert -101.27 < rows['SOL-TX-9002'][2] < -100.11


THIRD_PARTY_REVISION = '''"""A drop-in package type's own Warehouse table (test fixture)."""
from alembic import op

revision = 'pt_bat_0001'
down_revision = None
branch_labels = ('rewi_pt_bat',)
depends_on = 'wh0001_initial'


def upgrade():
    op.execute('CREATE TABLE effort.bat_pass_test (id bigint PRIMARY KEY, '
               'package_id uuid NOT NULL)')
    op.execute('GRANT SELECT, INSERT, UPDATE, DELETE ON '
               'effort.bat_pass_test TO wh_loader')


def downgrade():
    op.execute('DROP TABLE effort.bat_pass_test')
'''


def test_third_party_package_types_add_their_own_migrations(
        wh_schema, tmp_path):
    """R13: a type outside this extension ships warehouse_migrations/ next
    to its package_type.yaml; `upgrade` applies it after the core schema."""
    from alembic import command
    from ckanext.rewi_schemas.warehouse import migrate

    class DropInType(object):
        source = 'config'
        base_dir = str(tmp_path)

    versions = tmp_path / migrate.TYPE_MIGRATIONS_DIR
    versions.mkdir()
    (versions / 'pt_bat_0001.py').write_text(THIRD_PARTY_REVISION)
    builtin = type('Builtin', (), {'source': 'builtin',
                                   'base_dir': str(tmp_path)})
    assert migrate.type_migration_dirs([DropInType(), builtin()]) == [
        str(versions)]

    cfg = migrate.alembic_config(wh_schema['owner'], [str(versions)])
    command.upgrade(cfg, 'heads')
    try:
        assert sorted(migrate.current_heads(wh_schema['owner'])) == [
            'pt_bat_0001', HEAD]
        owner = helpers.scalar(
            create_engine(wh_schema['owner']),
            "SELECT to_regclass('effort.bat_pass_test')::text")
        assert owner == 'effort.bat_pass_test'
    finally:
        command.downgrade(cfg, 'rewi_pt_bat@base')
    assert migrate.current_heads(wh_schema['owner']) == [HEAD]


def create_engine(url):
    import sqlalchemy as sa
    return sa.create_engine(url)
