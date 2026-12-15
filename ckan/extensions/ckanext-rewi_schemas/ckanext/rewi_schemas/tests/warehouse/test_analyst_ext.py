# encoding: utf-8
"""Outside analysts in the Warehouse (architecture.md 1.4, 6.7; client
decisions 2026-12-15): the gatekeeper functions and what a wh_analyst_ext
login with a scoped grant can read.

Needs the wh_provisioner test URL (``CKAN_TEST_REWI_WH_PROVISIONER_URL`` in
deploy/compose.dev.yaml, promoted by rewi-test). Logins are cluster-wide:
every test uses unique ``wha_t<hex>`` names and drops them afterwards.

The datasets:

- A (camtrap) and AM (movement, Private), organization 1: contributed,
  loaded, in scope;
- B (camtrap), organization 1: loaded, then put under embargo (the
  withdrawal has not run yet);
- C, organization 1: never contributed, its rows inserted directly;
- D (camtrap), organization 2: contributed and loaded, outside the scope
  (the grant covers organization 1 only).
"""
import datetime
import os
import uuid

import pytest
import sqlalchemy as sa

from . import helpers

CAMTRAP = 'camtrap_dp_1_0_2'
MOVEMENT = 'rewi_movement_v1'
PASSWORD = 'correct horse battery staple 42'


def _provisioner_url():
    for key in ('REWI_WH_PROVISIONER_URL', 'CKAN_REWI_WH_PROVISIONER_URL'):
        if os.environ.get(key):
            return os.environ[key]
    return None


@pytest.fixture(scope='module')
def provisioner():
    url = _provisioner_url()
    if not url:
        pytest.skip('No wh_provisioner test URL (CKAN_TEST_REWI_WH_'
                    'PROVISIONER_URL, see deploy/compose.dev.yaml)')
    assert url.rsplit('/', 1)[-1].endswith('_test')
    engine = sa.create_engine(url, poolclass=sa.pool.NullPool)
    yield engine
    engine.dispose()


@pytest.fixture
def logins(provisioner):
    """Names to use; whatever exists at the end is dropped."""
    made = []

    def new():
        name = 'wha_t{}'.format(uuid.uuid4().hex[:12])
        made.append(name)
        return name
    yield new
    from ckanext.rewi_schemas.warehouse.analysts import gatekeeper
    for name in made:
        try:
            gatekeeper.drop_login(provisioner, name)
        except Exception:
            pass


def _future(days=30):
    return datetime.datetime.now(datetime.timezone.utc) + \
        datetime.timedelta(days=days)


def _login_engine(name, password=PASSWORD):
    url = sa.engine.make_url(_provisioner_url()).set(
        username=name, password=password)
    return sa.create_engine(url, poolclass=sa.pool.NullPool)


def _create(provisioner, name, scope, days=30, password=PASSWORD):
    from ckanext.rewi_schemas.warehouse.analysts import gatekeeper
    gatekeeper.create_login(provisioner, name,
                            gatekeeper.scram_verifier(password),
                            _future(days), scope, 'grant-' + name)


def _refused(engine, sql, **params):
    with pytest.raises(sa.exc.DBAPIError) as info:
        with engine.connect() as conn:
            conn.execute(sa.text(sql), params).fetchall()
    return info.value


# -- the gatekeeper ---------------------------------------------------------------

def test_scram_verifier_has_postgres_format():
    from ckanext.rewi_schemas.warehouse.analysts import gatekeeper
    verifier = gatekeeper.scram_verifier(PASSWORD, salt=b'0123456789abcdef')
    assert verifier.startswith('SCRAM-SHA-256$4096:MDEyMzQ1Njc4OWFiY2RlZg==$')
    assert PASSWORD not in verifier
    assert gatekeeper.scram_verifier(PASSWORD) != gatekeeper.scram_verifier(
        PASSWORD)  # a fresh salt each time
    for bad in ('short', 'x' * 14, 'pässwörd-with-umlauts'):
        assert gatekeeper.password_problem(bad)
        with pytest.raises(ValueError):
            gatekeeper.scram_verifier(bad)


@pytest.mark.parametrize('username,login', [
    ('alice', 'wha_alice'), ('Dr.Bob-Smith', 'wha_dr_bob_smith'),
    ('42cats', 'wha_u42cats'), ('a' * 60, 'wha_' + 'a' * 40),
    ("x'; DROP ROLE wh_owner; --", 'wha_x_drop_role_wh_owner'),
])
def test_login_names(username, login):
    from ckanext.rewi_schemas.warehouse.analysts import gatekeeper
    assert gatekeeper.login_name_for(username) == login
    assert gatekeeper.valid_login_name(login)


def test_login_is_created_with_its_limits_and_dropped(warehouse, provisioner,
                                                      logins):
    from ckanext.rewi_schemas.warehouse.analysts import gatekeeper
    name = logins()
    until = _future(20)
    _create(provisioner, name, {'org_ids': []}, days=20)
    row = helpers.rows(
        provisioner, 'SELECT rolcanlogin, rolconnlimit, rolvaliduntil, '
        'rolconfig, rolsuper, rolcreaterole FROM pg_roles WHERE rolname = :n',
        n=name)[0]
    assert row[0] is True and row[1] == 2
    assert abs((row[2] - until).total_seconds()) < 60
    assert set(row[3]) == {'default_transaction_read_only=on',
                           'statement_timeout=15min',
                           'idle_in_transaction_session_timeout=15min'}
    assert row[4] is False and row[5] is False
    assert [r for r in gatekeeper.list_logins(provisioner)
            if r['role_name'] == name]
    assert helpers.scalar(warehouse['loader'], 'SELECT scope FROM '
                          'catalog.ext_grant_scope WHERE role_name = :n',
                          n=name) == {'org_ids': []}

    login = _login_engine(name)
    with login.connect() as conn:
        assert conn.execute(sa.text('SELECT current_user')).scalar() == name
        assert conn.execute(sa.text(
            "SELECT pg_has_role('wh_analyst_ext', 'MEMBER')")).scalar()
        assert conn.execute(sa.text(
            "SHOW transaction_read_only")).scalar() == 'on'
    # No temporary tables, no writes, no DDL, even with read-only off.
    for sql in ('CREATE TEMP TABLE t (x int)', 'CREATE TABLE public.t (x int)',
                "INSERT INTO catalog.ext_grant_scope VALUES ('wha_x', 'g', "
                "'{}', NULL, now(), now())",
                "SELECT gatekeeper.wha_drop('wha_test_staff')"):
        _refused(login, sql)
        with pytest.raises(sa.exc.DBAPIError) as info:
            with login.connect() as conn:
                conn.execute(sa.text('SET default_transaction_read_only = '
                                     'off'))
                conn.execute(sa.text('COMMIT'))
                conn.execute(sa.text(sql))
        assert 'permission denied' in str(info.value), sql
    login.dispose()

    # A new password replaces the old one.
    gatekeeper.set_password(provisioner, name,
                            gatekeeper.scram_verifier(PASSWORD + '!'),
                            _future(10))
    with pytest.raises(sa.exc.OperationalError):
        _login_engine(name).connect()
    _login_engine(name, PASSWORD + '!').connect().close()

    assert gatekeeper.drop_login(provisioner, name) == 'dropped'
    assert not helpers.rows(provisioner, 'SELECT 1 FROM pg_roles WHERE '
                            'rolname = :n', n=name)
    assert helpers.scalar(warehouse['loader'], 'SELECT count(*) FROM '
                          'catalog.ext_grant_scope WHERE role_name = :n',
                          n=name) == 0
    assert gatekeeper.drop_login(provisioner, name) == 'absent'


@pytest.mark.parametrize('name', [
    'postgres', 'wh_owner', 'wh_analyst', 'wh_analyst_ext', 'wh_gatekeeper',
    'wha_', 'wha_X', 'wha_1abc', "wha_x'; DROP ROLE wh_owner; --",
    'wha_x"; DROP ROLE wh_owner; --', 'wha_a b', 'WHA_abc', 'wha_' + 'a' * 41,
    'wha_abc\n',
])
def test_gatekeeper_refuses_bad_names(warehouse, provisioner, name):
    from ckanext.rewi_schemas.warehouse.analysts import gatekeeper
    verifier = gatekeeper.scram_verifier(PASSWORD)
    with pytest.raises(sa.exc.DBAPIError):
        gatekeeper.create_login(provisioner, name, verifier, _future(), {},
                                'g')
    with pytest.raises(sa.exc.DBAPIError):
        gatekeeper.drop_login(provisioner, name)
    with pytest.raises(sa.exc.DBAPIError):
        gatekeeper.set_password(provisioner, name, verifier, _future())
    for role in ('postgres', 'wh_owner', 'wh_analyst', 'wh_analyst_ext'):
        assert helpers.scalar(provisioner, 'SELECT count(*) FROM pg_roles '
                              'WHERE rolname = :n', n=role) == 1


def test_staff_logins_and_existing_roles_are_refused(warehouse, provisioner,
                                                     logins):
    """wha_test_staff (40_test_databases.sql) stands in for a REWI staff
    login made by add-analyst.sh: a member of wh_analyst."""
    from ckanext.rewi_schemas.warehouse.analysts import gatekeeper
    staff = 'wha_test_staff'
    assert helpers.scalar(provisioner, 'SELECT count(*) FROM pg_roles WHERE '
                          'rolname = :n', n=staff) == 1
    verifier = gatekeeper.scram_verifier(PASSWORD)
    with pytest.raises(sa.exc.DBAPIError) as info:
        gatekeeper.drop_login(provisioner, staff)
    assert 'not an outside analyst login' in str(info.value)
    with pytest.raises(sa.exc.DBAPIError):
        gatekeeper.set_password(provisioner, staff, verifier, _future())
    with pytest.raises(sa.exc.DBAPIError):  # already exists
        gatekeeper.create_login(provisioner, staff, verifier, _future(), {},
                                'g')
    assert staff not in {r['role_name'] for r in
                         gatekeeper.list_logins(provisioner)}
    assert helpers.scalar(provisioner, 'SELECT count(*) FROM pg_roles WHERE '
                          'rolname = :n', n=staff) == 1

    name = logins()
    _create(provisioner, name, {})
    with pytest.raises(sa.exc.DBAPIError):  # twice
        _create(provisioner, name, {})


def test_gatekeeper_checks_verifier_and_expiry(warehouse, provisioner,
                                               logins):
    from ckanext.rewi_schemas.warehouse.analysts import gatekeeper
    name = logins()
    for verifier in ('plain text password', 'md5' + 'a' * 32,
                     "SCRAM-SHA-256$4096:x$y:z' VALID UNTIL 'infinity"):
        with pytest.raises(sa.exc.DBAPIError):
            gatekeeper.create_login(provisioner, name, verifier, _future(),
                                    {}, 'g')
    verifier = gatekeeper.scram_verifier(PASSWORD)
    for until in (_future(-1), _future(500), None):
        with pytest.raises(sa.exc.DBAPIError):
            gatekeeper.create_login(provisioner, name, verifier, until, {},
                                    'g')
    assert not helpers.rows(provisioner, 'SELECT 1 FROM pg_roles WHERE '
                            'rolname = :n', n=name)


def test_provisioner_can_do_nothing_else(warehouse, provisioner):
    for sql in ('SELECT * FROM catalog.package', 'SELECT * FROM '
                'camtrap.deployment', 'SELECT gatekeeper.is_ext_login(:n)',
                'CREATE ROLE wha_evil LOGIN',
                "SELECT gatekeeper.check_name('wha_x')"):
        _refused(provisioner, sql, n='wha_test_staff')


# -- what a scoped login reads ------------------------------------------------------

def _copy_rows(engine, source_id, target_id):
    """Insert a copy of every fact row of ``source_id`` as ``target_id``
    (the "never contributed" dataset C: rows that reached the tables some
    other way)."""
    tables = [r[0] for r in helpers.rows(
        engine, "SELECT DISTINCT format('%I.%I', schemaname, tablename) "
        "FROM pg_policies WHERE policyname = 'analyst_read' AND "
        "schemaname <> 'catalog'")]
    copied = 0
    with engine.begin() as conn:
        for table in tables:
            schema, name = table.split('.')
            if conn.execute(sa.text(
                    'SELECT relispartition FROM pg_class WHERE oid = '
                    'CAST(:t AS regclass)'), {'t': table}).scalar():
                continue
            cols = [r[0] for r in conn.execute(sa.text(
                "SELECT column_name FROM information_schema.columns WHERE "
                "table_schema = :s AND table_name = :t AND is_identity = 'NO'"
                " AND is_generated = 'NEVER' AND column_name <> 'package_id'"
                ' ORDER BY ordinal_position'), {'s': schema, 't': name})]
            col_list = ', '.join('"{}"'.format(c) for c in cols)
            copied += conn.execute(sa.text(
                'INSERT INTO {t} ({c}, package_id) SELECT {c}, CAST(:dst AS '
                'uuid) FROM {t} WHERE package_id = CAST(:src AS uuid)'.format(
                    t=table, c=col_list)),
                {'src': source_id, 'dst': target_id}).rowcount
    return copied


@pytest.fixture
def world(warehouse, registry_types, settings, boundaries, provisioner,
          logins):
    from ckanext.rewi_schemas.warehouse import loader
    loader_engine = warehouse['loader']
    helpers.add_facility(loader_engine, 'SOL-TX-0042', -100.44, 31.453)
    org1, org2 = str(uuid.uuid4()), str(uuid.uuid4())
    ids = {}

    def load(key, type_key, org, tier='public'):
        request = helpers.make_request(registry_types, type_key, org_id=org,
                                       access_tier=tier)
        helpers.mirror_request(loader_engine, request)
        result = loader.run_load(loader_engine, request, settings)
        assert result.status == 'succeeded', result.error
        ids[key] = request.package.id

    load('A', CAMTRAP, org1)
    load('AM', MOVEMENT, org1, tier='private')
    load('B', CAMTRAP, org1)
    load('D', CAMTRAP, org2)
    with loader_engine.begin() as conn:
        conn.execute(sa.text(
            "UPDATE catalog.package SET embargo_until = current_date + 30, "
            "private = (access_tier = 'private') WHERE id IN (CAST(:b AS "
            "uuid), CAST(:am AS uuid)) "), {'b': ids['B'], 'am': ids['AM']})
        conn.execute(sa.text(
            "UPDATE catalog.package SET embargo_until = NULL WHERE id = "
            "CAST(:am AS uuid)"), {'am': ids['AM']})
        ids['C'] = str(uuid.uuid4())
        conn.execute(sa.text(
            "INSERT INTO catalog.package (id, name, title, type, owner_org_id, "
            "access_tier, allow_aggregate_use, study_id, package_type) VALUES "
            "(CAST(:c AS uuid), 'c', 'C', 'dataset', CAST(:o AS uuid), "
            "'meta_only', false, CAST(:c AS uuid), :t)"),
            {'c': ids['C'], 'o': org1, 't': CAMTRAP})
        for org, title in ((org1, 'Org One'), (org2, 'Org Two')):
            conn.execute(sa.text(
                'INSERT INTO catalog.organization (id, name, title) VALUES '
                '(CAST(:o AS uuid), :n, :n)'), {'o': org, 'n': title})
        conn.execute(sa.text(
            "UPDATE catalog.package SET title = 'Title ' || name WHERE "
            'title IS NULL'))
    assert _copy_rows(loader_engine, ids['A'], ids['C']) > 0
    name = logins()
    _create(provisioner, name, {'org_ids': [org1]})
    login = _login_engine(name)
    yield {'ids': ids, 'org1': org1, 'org2': org2, 'login': login,
           'name': name, 'owner': warehouse['owner'],
           'loader': loader_engine}
    login.dispose()


def _policy_tables(engine):
    return [r[0] for r in helpers.rows(
        engine, "SELECT DISTINCT format('%I.%I', schemaname, tablename) FROM "
        "pg_policies WHERE policyname = 'analyst_read' ORDER BY 1")]


def _packages(engine, table):
    column = 'id' if table == 'catalog.package' else 'package_id'
    return {str(r[0]) if r[0] else None for r in helpers.rows(
        engine, 'SELECT DISTINCT {} FROM {}'.format(column, table))}


def test_every_fact_table_shows_only_the_grants_packages(world):
    ids = world['ids']
    in_scope = {ids['A'], ids['AM']}
    tables = _policy_tables(world['owner'])
    assert 'movement.gps_fix' in tables and 'core.facility' in tables
    assert [t for t in tables if t.startswith('movement.gps_fix_')], \
        'the movement load creates a gps_fix partition'
    seen_any = set()
    for table in tables:
        everything = _packages(world['owner'], table)
        if table == 'catalog.package':
            visible = {str(r[0]) for r in helpers.rows(
                world['login'], 'SELECT id FROM catalog.package')}
        else:
            visible = _packages(world['login'], table)
        expected = everything & in_scope
        if table == 'core.facility':
            expected |= everything & {None}  # reference facilities
        assert visible == expected, table
        seen_any |= everything
    # The test means something: B, C and D have rows somewhere.
    assert {ids['B'], ids['C'], ids['D']} <= seen_any
    assert helpers.scalar(world['login'], 'SELECT count(*) FROM '
                          'camtrap.observation') == helpers.scalar(
        world['owner'], 'SELECT count(*) FROM camtrap.observation WHERE '
        'package_id = CAST(:a AS uuid)', a=ids['A'])


def test_precise_locations_are_visible(world):
    """Decision 1: no generalisation for this role."""
    exact = helpers.rows(world['owner'], 'SELECT ST_AsText(geom) FROM '
                         'camtrap.deployment WHERE package_id = CAST(:a AS '
                         'uuid) ORDER BY 1', a=world['ids']['A'])
    assert exact and helpers.rows(
        world['login'], 'SELECT ST_AsText(geom) FROM camtrap.deployment '
        'ORDER BY 1') == exact


def test_effort_views_follow_the_scope(world):
    ids = world['ids']
    visible = {str(r[0]) for r in helpers.rows(
        world['login'], 'SELECT DISTINCT package_id FROM effort.v_all_effort')}
    assert visible and visible <= {ids['A'], ids['AM']}


@pytest.mark.parametrize('sql', [
    'SELECT * FROM lineage.load_run',
    'SELECT * FROM lineage.unresolved_facility',
    'SELECT * FROM sim.model_run',
    'SELECT * FROM covariates.definition',
    'SELECT * FROM catalog.package',
    'SELECT title FROM catalog.package',
    'SELECT * FROM catalog.organization',
    'SELECT * FROM catalog.project',
    'SELECT * FROM catalog.ext_grant_scope',
    'SELECT * FROM literature.paper_dataset',
    'SELECT * FROM core.facility_alias',
    'SELECT * FROM mart.sim_training_set',
    'SELECT * FROM mart.deployment_base',
    "SELECT * FROM core.facility_dossier('SOL-TX-0042')",
    "SELECT catalog.ext_package_ids_for('{}')",
    "INSERT INTO camtrap.deployment (deployment_id, package_id, load_id) "
    "VALUES ('x', gen_random_uuid(), 1)",
])
def test_lineage_staging_sim_and_raw_catalog_are_refused(world, sql):
    error = str(_refused(world['login'], sql))
    assert 'permission denied' in error or 'does not exist' in error or \
        'read-only' in error, error


def test_staging_schema_is_not_usable(world):
    assert helpers.scalar(world['login'], "SELECT has_schema_privilege("
                          "'staging', 'USAGE')") is False
    for schema in ('lineage', 'sim', 'covariates', 'gatekeeper'):
        assert helpers.scalar(world['login'], 'SELECT has_schema_privilege('
                              ':s, :p)', s=schema, p='USAGE') is False, schema


def test_catalog_views_show_the_grant_with_private_ones_withheld(world):
    ids = world['ids']
    rows = {str(r[0]): r[1:] for r in helpers.rows(
        world['login'], 'SELECT package_id, withheld, title, name, '
        'organization FROM catalog.v_ext_package')}
    assert set(rows) == {ids['A'], ids['AM']}
    assert rows[ids['A']][0] is False and rows[ids['A']][1].startswith(
        'Title')
    assert rows[ids['AM']][:3] == (True, 'Withheld', None)
    assert rows[ids['A']][3] == 'Org One'
    orgs = helpers.rows(world['login'], 'SELECT org_id, withheld, title '
                        'FROM catalog.v_ext_organization')
    assert [(str(o), w, t) for o, w, t in orgs] == [
        (world['org1'], False, 'Org One')]
    citations = {str(r[0]): r[1:] for r in helpers.rows(
        world['login'], 'SELECT package_id, title, package_type, '
        'type_version, mapping_version, loaded_at FROM catalog.v_ext_citation'
    )}
    assert set(citations) == {ids['A'], ids['AM']}
    assert citations[ids['AM']][0] == 'Withheld'
    assert all(c[4] is not None for c in citations.values())

    # A hidden organization is withheld too, in both views.
    with world['loader'].begin() as conn:
        conn.execute(sa.text('UPDATE catalog.organization SET hidden = true '
                             'WHERE id = CAST(:o AS uuid)'),
                     {'o': world['org1']})
    assert {r[0] for r in helpers.rows(
        world['login'], 'SELECT title FROM catalog.v_ext_package')} == {
        'Withheld'}
    assert helpers.rows(world['login'], 'SELECT title, name FROM '
                        'catalog.v_ext_organization') == [('Withheld', None)]


def test_scope_filters(world, provisioner, logins):
    """Types, organizations, states, species and years; empty = all."""
    ids = world['ids']
    loader_engine = world['loader']
    with loader_engine.begin() as conn:
        conn.execute(sa.text(
            "UPDATE catalog.package SET state_fips = '{48}', taxa = "
            "'{\"Canis latrans\"}', temporal_start = '2020-03-01', "
            "temporal_end = '2021-05-01' WHERE id = CAST(:a AS uuid)"),
            {'a': ids['A']})

    def scoped(scope):
        from ckanext.rewi_schemas.warehouse.analysts import extract
        with loader_engine.connect() as conn:
            return set(extract.package_ids(conn, scope))

    everything = {ids['A'], ids['AM'], ids['D']}
    assert scoped({}) == everything
    assert scoped({'package_types': [MOVEMENT]}) == {ids['AM']}
    assert scoped({'org_ids': [world['org2']]}) == {ids['D']}
    assert scoped({'state_fips': ['48']}) == {ids['A']}
    assert scoped({'state_fips': ['56']}) == set()
    assert scoped({'taxa': ['canis LATRANS']}) == {ids['A']}
    assert scoped({'year_from': 2021, 'year_to': 2030}) == {ids['A']}
    assert scoped({'year_from': 2022}) == set()
    assert scoped({'year_to': 2019}) == set()
    assert scoped({'org_ids': [world['org1']], 'package_types': [CAMTRAP],
                   'state_fips': [], 'taxa': []}) == {ids['A']}

    # The login's policies use the same function.
    name = logins()
    _create(provisioner, name, {'taxa': ['Canis latrans']})
    login = _login_engine(name)
    assert _packages(login, 'camtrap.deployment') == {ids['A']}
    login.dispose()


def test_an_expired_scope_shows_nothing(world):
    owner_scope = helpers.scalar(world['loader'], 'SELECT count(*) FROM '
                                 'catalog.ext_grant_scope WHERE role_name = '
                                 ':n', n=world['name'])
    assert owner_scope == 1
    # wh_loader may read the scopes but never change them.
    _refused(world['loader'], 'UPDATE catalog.ext_grant_scope SET '
             "expires_at = now() WHERE role_name = :n", n=world['name'])
    with world['owner'].begin() as conn:
        conn.execute(sa.text(
            "UPDATE catalog.ext_grant_scope SET expires_at = now() - "
            "interval '1 minute' WHERE role_name = :n"), {'n': world['name']})
    assert _packages(world['login'], 'camtrap.deployment') == set()


def test_staff_and_policies_unchanged(world):
    owner = world['owner']
    tables = _policy_tables(owner)
    ext = {r[0] for r in helpers.rows(
        owner, "SELECT DISTINCT format('%I.%I', schemaname, tablename) FROM "
        "pg_policies WHERE policyname = 'analyst_ext_read'")}
    assert set(tables) == ext
    for table in tables:
        policies = {r[0]: (r[1], r[2], r[3]) for r in helpers.rows(
            owner, 'SELECT policyname, roles::text[], cmd, qual FROM '
            "pg_policies WHERE format('%I.%I', schemaname, tablename) = :t",
            t=table)}
        assert policies['analyst_read'][0] in (['wh_analyst', 'wh_owner'],
                                               ['wh_analyst'])
        assert policies['analyst_read'][1:] == ('SELECT', 'true'), table
        assert policies['analyst_ext_read'][0] == ['wh_analyst_ext']
        assert policies['analyst_ext_read'][1] == 'SELECT'
        assert 'ext_package_ids()' in policies['analyst_ext_read'][2]
        assert helpers.scalar(owner, "SELECT has_table_privilege('wh_analyst'"
                              ", :t, 'SELECT')", t=table)
    # REWI staff are members of wh_analyst_ext and keep analyst_read.
    assert helpers.scalar(owner, "SELECT pg_has_role('wh_analyst', "
                          "'wh_analyst_ext', 'MEMBER')")
    # The owner (marts, dossier) still sees every row.
    assert _packages(owner, 'camtrap.deployment') >= {
        world['ids'][k] for k in ('A', 'B', 'C', 'D')}


#: The REWI tables wh0008 moved to core (shared by the REWI types).
SHARED_REWI_TABLES = ('core.rewi_site', 'core.sampling_location',
                      'core.sampling_location_habitat',
                      'core.sampling_location_management',
                      'core.sampling_location_group', 'core.package_taxon')


def _add_shared_rewi_rows(engine, package_id):
    """One row in each shared REWI table for ``package_id``."""
    p = {'p': package_id}
    with engine.begin() as conn:
        site = conn.execute(sa.text(
            "INSERT INTO core.rewi_site (site_id, package_id, load_id) VALUES "
            "('SITE-X', CAST(:p AS uuid), 1) RETURNING site_pk"), p).scalar()
        loc = conn.execute(sa.text(
            "INSERT INTO core.sampling_location (sampling_location_id, site_pk, "
            "site_id, package_id, load_id) VALUES ('LOC-X', :s, 'SITE-X', "
            "CAST(:p AS uuid), 1) RETURNING sampling_location_pk"),
            dict(p, s=site)).scalar()
        for sql in (
                "INSERT INTO core.sampling_location_habitat (sampling_location_pk, "
                "sampling_location_id, habitat_class, package_id, load_id) VALUES "
                "(:l, 'LOC-X', 'grassland', CAST(:p AS uuid), 1)",
                "INSERT INTO core.sampling_location_management (sampling_location_pk, "
                "sampling_location_id, valid_from, management_methods, package_id, "
                "load_id) VALUES (:l, 'LOC-X', '2024-01-01', '{mowing}', "
                "CAST(:p AS uuid), 1)",
                "INSERT INTO core.sampling_location_group (sampling_location_pk, "
                "sampling_location_id, group_type, group_id, package_id, load_id) "
                "VALUES (:l, 'LOC-X', 'block', 'B', CAST(:p AS uuid), 1)",
                "INSERT INTO core.package_taxon (scientific_name, package_id, "
                "load_id) VALUES ('Canis latrans', CAST(:p AS uuid), 1)"):
            conn.execute(sa.text(sql), dict(p, l=loc))


def test_shared_rewi_tables_in_core_follow_the_grant(world, provisioner, logins):
    """wh0008: sites, sampling locations and package taxa in core keep the
    three policies. Staff (analyst_read) see every package; an outside
    analyst sees the packages of the grant: all contributed, loaded ones
    without a scope, only organization 1's with one."""
    ids = world['ids']
    for key in ('A', 'B', 'C', 'D'):
        _add_shared_rewi_rows(world['loader'], ids[key])
    tables = _policy_tables(world['owner'])
    owner = world['owner']
    for table in SHARED_REWI_TABLES:
        assert table in tables
        policies = {r[0]: (r[1], r[2]) for r in helpers.rows(
            owner, 'SELECT policyname, roles::text[], qual FROM pg_policies '
            "WHERE format('%I.%I', schemaname, tablename) = :t", t=table)}
        assert sorted(policies) == ['analyst_ext_read', 'analyst_read',
                                    'loader_all']
        assert policies['analyst_read'] == (['wh_analyst', 'wh_owner'], 'true')
        for role in ('wh_analyst', 'wh_analyst_ext'):
            assert helpers.scalar(owner, 'SELECT has_table_privilege(:r, :t, '
                                  "'SELECT')", r=role, t=table), (role, table)
        # analyst_read (wh_analyst and the owner): every package.
        assert _packages(owner, table) == {ids[k] for k in 'ABCD'}, table
        # The scoped login (organization 1): A only (B embargoed, C never
        # contributed, D another organization).
        assert _packages(world['login'], table) == {ids['A']}, table

    name = logins()
    _create(provisioner, name, {})
    unscoped = _login_engine(name)
    try:
        for table in SHARED_REWI_TABLES:
            assert _packages(unscoped, table) == {ids['A'], ids['D']}, table
    finally:
        unscoped.dispose()


def test_extract_contains_only_the_scope(world, tmp_path):
    """The download (decision 9) applies the same package set; out-of-scope
    rows (B embargoed, C never contributed, D other organization) cannot be
    in it."""
    from ckanext.rewi_schemas.warehouse.analysts import extract
    ids = world['ids']
    path = str(tmp_path / 'x.zip')
    result = extract.build(world['loader'], {'org_ids': [world['org1']]},
                           path, readme='scope: org 1')
    assert set(result.package_ids) == {ids['A'], ids['AM']}
    import zipfile
    with zipfile.ZipFile(path) as zf:
        names = set(zf.namelist())
    assert {'datasets.csv', 'README.txt', 'camtrap.deployment.csv',
            'camtrap.observation.csv', 'movement.gps_fix.csv'} <= names
    assert result.excel == ('extract.xlsx' in names)
    for name in names:
        if not name.endswith('.csv') or name == 'datasets.csv':
            continue
        for row in extract.read_member(path, name):
            assert row['package_id'] in (ids['A'], ids['AM'], ''), name
            if row['package_id'] == '':
                assert name == 'core.facility.csv'
    datasets = {r['package_id']: r for r in extract.read_member(
        path, 'datasets.csv')}
    assert set(datasets) == {ids['A'], ids['AM']}
    assert datasets[ids['AM']]['title'] == 'Withheld'
    assert datasets[ids['AM']]['name'] == ''
    assert datasets[ids['A']]['loaded_at']
    deployments = extract.read_member(path, 'camtrap.deployment.csv')
    assert deployments and deployments[0]['geom'].startswith('POINT')
    assert result.tables['camtrap.observation'] == helpers.scalar(
        world['owner'], 'SELECT count(*) FROM camtrap.observation WHERE '
        'package_id = CAST(:a AS uuid)', a=ids['A'])

    # An empty scope match gives an extract with no data tables.
    empty = str(tmp_path / 'empty.zip')
    result = extract.build(world['loader'], {'org_ids': [str(uuid.uuid4())]},
                           empty)
    assert result.package_ids == [] and set(result.tables) == {'datasets'}

    with pytest.raises(extract.ExtractTooLarge):
        extract.build(world['loader'], {}, str(tmp_path / 'big.zip'),
                      max_bytes=2000)
    assert not os.path.exists(str(tmp_path / 'big.zip'))
