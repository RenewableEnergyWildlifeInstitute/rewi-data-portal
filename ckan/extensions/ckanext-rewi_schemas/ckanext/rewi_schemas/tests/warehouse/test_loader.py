# encoding: utf-8
"""Promotion into the Warehouse (architecture.md 1.6, 5.3), against a real
PostGIS database but without CKAN."""
import dataclasses
import os
import shutil

import pytest

from . import helpers, mapping_fixtures

CAMTRAP = 'camtrap_dp_1_0_2'


def _load(warehouse, request, settings, fetch=None):
    from ckanext.rewi_schemas.warehouse import loader
    helpers.mirror_request(warehouse['loader'], request)
    return loader.run_load(warehouse['loader'], request, settings, fetch)


def _counts(engine, package_id):
    return helpers.rows(
        engine,
        'SELECT (SELECT count(*) FROM camtrap.deployment WHERE package_id = '
        'CAST(:p AS uuid)), (SELECT count(*) FROM camtrap.media WHERE '
        'package_id = CAST(:p AS uuid)), (SELECT count(*) FROM '
        'camtrap.observation WHERE package_id = CAST(:p AS uuid))',
        p=package_id)[0]


def _matches(engine, package_id):
    return dict(helpers.rows(
        engine, 'SELECT deployment_id, facility_match FROM camtrap.deployment '
        'WHERE package_id = CAST(:p AS uuid)', p=package_id))


def _groups(value):
    def change(rows):
        for row in rows:
            row['deploymentGroups'] = value
        return rows
    return change


# -- the Camtrap example ---------------------------------------------------------

def test_camtrap_example_loads_2_5_6_rows(warehouse, registry_types,
                                          settings, boundaries):
    fid = helpers.add_facility(warehouse['loader'], 'SOL-TX-0042',
                               -100.44, 31.453)
    request = helpers.make_request(registry_types, CAMTRAP)
    result = _load(warehouse, request, settings)

    assert result.status == 'succeeded', result.error
    assert result.row_counts == {'core.site': 2, 'camtrap.deployment': 2,
                                 'camtrap.media': 5, 'camtrap.observation': 6}
    assert _counts(warehouse['loader'], request.package.id) == (2, 5, 6)
    assert result.facility_matches == {'deployments': {
        'explicit': 2, 'alias': 0, 'spatial': 0, 'none': 0}}
    assert {r[0] for r in helpers.rows(
        warehouse['loader'], 'SELECT facility_id::text FROM '
        'camtrap.deployment')} == {fid}
    # Write-back summary (architecture.md 5.3 step 7).
    assert result.states == ['TX']
    assert (result.temporal_start, result.temporal_end) == (
        '2024-03-01', '2024-04-12')
    assert set(result.taxa) == {'Sylvilagus floridanus',
                                'Odocoileus virginianus', 'Canis latrans'}
    assert '"Polygon"' in result.extent
    # Lineage on every row, and the run itself.
    assert helpers.rows(warehouse['loader'],
                        'SELECT DISTINCT load_id FROM camtrap.observation'
                        ) == [(result.load_id,)]
    assert helpers.rows(
        warehouse['loader'], 'SELECT min(src_row), max(src_row) FROM '
        'camtrap.observation') == [(1, 6)]
    run = helpers.rows(warehouse['loader'],
                       'SELECT status, package_type, fingerprint, '
                       'mapping_version FROM lineage.load_run')
    assert run == [('succeeded', CAMTRAP, 'f' * 40, '1')]
    # Sites come from locationID with the site_role tag.
    assert sorted(helpers.rows(
        warehouse['loader'], 'SELECT site_key, site_role FROM core.site')) \
        == [('loc-a1', 'inside'), ('loc-c1', 'control')]
    # Staging tables are gone.
    assert helpers.scalar(warehouse['owner'], "SELECT count(*) FROM "
                          "pg_tables WHERE schemaname = 'staging'") == 0


def test_inputs_are_archived_with_their_sha256(warehouse, registry_types,
                                               settings):
    from ckanext.rewi_schemas.warehouse import archive
    request = helpers.make_request(registry_types, CAMTRAP)
    result = _load(warehouse, request, settings)
    versions = helpers.rows(
        warehouse['loader'], 'SELECT role, sha256, size, archive_uri, '
        'schema_key FROM lineage.resource_version WHERE load_id = :l '
        'ORDER BY role', l=result.load_id)
    assert [v[0] for v in versions] == ['deployments', 'media',
                                        'observations']
    for role, sha, size, uri, key in versions:
        assert uri.startswith(os.path.join(
            settings.archive_root, request.package.id, str(result.load_id)))
        assert archive.sha256_of(uri) == sha
        assert os.path.getsize(uri) == size
        assert key == '{}/{}'.format(CAMTRAP, role)


@pytest.mark.parametrize('method', ['explicit', 'alias', 'dataset', 'spatial',
                                    'none'])
def test_deployment_facility_resolved_by_each_method(
        warehouse, registry_types, settings, tmp_path, method):
    import sqlalchemy as sa
    fid = helpers.add_facility(
        warehouse['loader'], 'SOL-TX-0042', -100.4413, 31.4521,
        footprint_wkt='POLYGON((-100.445 31.448,-100.437 31.448,'
                      '-100.437 31.456,-100.445 31.456,-100.445 31.448))')
    kwargs = {}
    if method == 'explicit':
        groups = 'facility:SOL-TX-0042'
    elif method == 'alias':
        with warehouse['loader'].begin() as conn:
            conn.execute(sa.text(
                "INSERT INTO core.facility_alias (facility_id, alias) VALUES "
                "(CAST(:f AS uuid), 'CONCHO-PV')"), {'f': fid})
        groups = 'facility:CONCHO-PV'
    elif method == 'dataset':
        groups = ''
        kwargs['facility_codes'] = ['SOL-TX-0042']
    elif method == 'spatial':
        groups = ''  # dep-control-01 is 3 km east: outside 2000 m
    else:
        groups = 'facility:NOT-A-FACILITY'
    paths = {'deployments': helpers.variant(tmp_path, CAMTRAP, 'deployments',
                                            _groups(groups))}
    request = helpers.make_request(registry_types, CAMTRAP, paths=paths,
                                   **kwargs)
    result = _load(warehouse, request, settings)
    assert result.status == 'succeeded', result.error
    matches = _matches(warehouse['loader'], request.package.id)
    expected = {
        'explicit': {'dep-inside-01': 'explicit',
                     'dep-control-01': 'explicit'},
        'alias': {'dep-inside-01': 'alias', 'dep-control-01': 'alias'},
        'dataset': {'dep-inside-01': 'alias', 'dep-control-01': 'alias'},
        'spatial': {'dep-inside-01': 'spatial', 'dep-control-01': 'none'},
        'none': {'dep-inside-01': 'spatial', 'dep-control-01': 'none'},
    }[method]
    assert matches == expected
    unresolved = helpers.rows(
        warehouse['loader'], 'SELECT role, value, n_rows, '
        'suggested_facility_id::text, status FROM '
        'lineage.unresolved_facility ORDER BY value')
    if method in ('spatial', 'none'):
        assert len(unresolved) == 1
        role, value, n_rows, suggestion, status = unresolved[0]
        assert (role, n_rows, status) == ('deployments', 1, 'open')
        assert suggestion == fid  # 3 km away, within 10 x 2000 m
        if method == 'none':
            assert value == 'facility:NOT-A-FACILITY'
        else:
            assert value.startswith('dep-control-01')
    else:
        assert unresolved == []


def test_reloading_replaces_the_slice(warehouse, registry_types, settings,
                                      tmp_path):
    helpers.add_facility(warehouse['loader'], 'SOL-TX-0042', -100.44, 31.453)
    first = helpers.make_request(registry_types, CAMTRAP)
    assert _load(warehouse, first, settings).status == 'succeeded'

    fewer = helpers.variant(tmp_path, CAMTRAP, 'observations',
                            lambda rows: rows[:-1])
    second = helpers.make_request(
        registry_types, CAMTRAP, package_id=first.package.id,
        paths={'observations': fewer}, fingerprint='e' * 40)
    result = _load(warehouse, second, settings)
    assert result.status == 'succeeded', result.error

    assert _counts(warehouse['loader'], first.package.id) == (2, 5, 5)
    assert helpers.rows(warehouse['loader'], 'SELECT DISTINCT load_id FROM '
                        'camtrap.observation') == [(result.load_id,)]
    assert helpers.rows(warehouse['loader'], 'SELECT load_id, status FROM '
                        'lineage.load_run ORDER BY 1') == [
        (1, 'superseded'), (2, 'succeeded')]
    assert helpers.scalar(warehouse['loader'],
                          'SELECT count(*) FROM core.site') == 2


def test_failed_mapping_leaves_the_previous_load_current(
        warehouse, registry_types, settings):
    first = helpers.make_request(registry_types, CAMTRAP)
    good = _load(warehouse, first, settings)
    assert good.status == 'succeeded'

    broken = dataclasses.replace(registry_types.get_type(CAMTRAP), warehouse={
        'mapping': '{}:failing_load'.format(mapping_fixtures.__name__),
        'targets': {'deployments': 'camtrap.deployment'}})
    second = helpers.make_request(registry_types, CAMTRAP,
                                  package_id=first.package.id,
                                  fingerprint='e' * 40)
    second.ptype = broken
    result = _load(warehouse, second, settings)

    assert result.status == 'failed'
    assert 'mapping exploded' in result.error
    assert _counts(warehouse['loader'], first.package.id) == (2, 5, 6)
    assert helpers.rows(warehouse['loader'], 'SELECT DISTINCT load_id FROM '
                        'camtrap.observation') == [(good.load_id,)]
    runs = helpers.rows(warehouse['loader'], 'SELECT load_id, status, '
                        'warnings::text FROM lineage.load_run ORDER BY 1')
    assert [(r[0], r[1]) for r in runs] == [(1, 'succeeded'), (2, 'failed')]
    assert 'mapping exploded' in runs[1][2]
    assert helpers.scalar(warehouse['owner'], "SELECT count(*) FROM "
                          "pg_tables WHERE schemaname = 'staging'") == 0


def test_unvalidated_resources_fail_the_load(warehouse, registry_types,
                                             settings):
    request = helpers.make_request(registry_types, CAMTRAP,
                                   statuses={'media': 'failure'})
    result = _load(warehouse, request, settings)
    assert result.status == 'failed'
    assert 'media (failure)' in result.error
    assert _counts(warehouse['loader'], request.package.id) == (0, 0, 0)


def test_missing_required_role_fails_the_load(warehouse, registry_types,
                                              settings):
    request = helpers.make_request(registry_types, CAMTRAP)
    request.files = [f for f in request.files if f.role != 'media']
    result = _load(warehouse, request, settings)
    assert result.status == 'failed'
    assert 'media' in result.error


def test_unvalidated_packages_are_refused_by_code(warehouse, registry_types,
                                                  settings):
    from ckanext.rewi_schemas.warehouse import loader
    request = helpers.make_request(registry_types, CAMTRAP)
    request.package.package_type = 'unvalidated'
    with pytest.raises(loader.LoadRefused):
        _load(warehouse, request, settings)
    request = helpers.make_request(registry_types, 'unvalidated')
    with pytest.raises(loader.LoadRefused):
        _load(warehouse, request, settings)
    # A type with `warehouse: null` is validated, never loaded.
    not_warehoused = helpers.make_request(registry_types, CAMTRAP)
    not_warehoused.ptype = dataclasses.replace(not_warehoused.ptype,
                                               warehouse=None)
    with pytest.raises(loader.LoadRefused):
        _load(warehouse, not_warehoused, settings)
    assert helpers.scalar(warehouse['loader'],
                          'SELECT count(*) FROM lineage.load_run') == 0


def test_retract_deletes_the_rows(warehouse, registry_types, settings):
    from ckanext.rewi_schemas.warehouse import loader
    helpers.add_facility(warehouse['loader'], 'SOL-TX-0042', -100.44, 31.453)
    keep = helpers.make_request(registry_types, CAMTRAP)
    gone = helpers.make_request(registry_types, CAMTRAP)
    assert _load(warehouse, keep, settings).status == 'succeeded'
    assert _load(warehouse, gone, settings).status == 'succeeded'

    deleted = loader.retract(warehouse['loader'], gone.package.id,
                             gone.ptype)

    assert deleted['camtrap.observation'] == 6
    assert _counts(warehouse['loader'], gone.package.id) == (0, 0, 0)
    assert _counts(warehouse['loader'], keep.package.id) == (2, 5, 6)
    assert helpers.scalar(
        warehouse['loader'], 'SELECT status FROM lineage.load_run WHERE '
        'package_id = CAST(:p AS uuid)', p=gone.package.id) == 'retracted'
    assert helpers.scalar(
        warehouse['loader'], 'SELECT count(*) FROM core.site WHERE '
        'package_id = CAST(:p AS uuid)', p=gone.package.id) == 0


def _set_catalog(engine, package_id, **values):
    import sqlalchemy as sa
    with engine.begin() as conn:
        for column, value in values.items():
            conn.execute(sa.text(
                'UPDATE catalog.package SET {} = :v WHERE id = '
                'CAST(:p AS uuid)'.format(column)), {'v': value,
                                                     'p': package_id})


def _status(engine, package_id):
    return [r[0] for r in helpers.rows(
        engine, 'SELECT status FROM lineage.load_run WHERE package_id = '
        'CAST(:p AS uuid) ORDER BY load_id', p=package_id)]


@pytest.mark.parametrize('change', ['not_contributed', 'embargoed',
                                    'not_mirrored'])
def test_a_load_rechecks_eligibility_before_writing(
        warehouse, registry_types, settings, change):
    """The final transaction re-reads catalog.package under the package
    lock: a dataset switched off, put under embargo or never mirrored is
    not written, the load is 'refused' and the previous load stays."""
    import datetime
    from ckanext.rewi_schemas.warehouse import loader
    helpers.add_facility(warehouse['loader'], 'SOL-TX-0042', -100.44, 31.453)
    request = helpers.make_request(registry_types, CAMTRAP)
    assert _load(warehouse, request, settings).status == 'succeeded'
    engine = warehouse['loader']
    if change == 'not_contributed':
        _set_catalog(engine, request.package.id, allow_aggregate_use=False)
    elif change == 'embargoed':
        _set_catalog(engine, request.package.id, embargo_until=(
            datetime.date.today() + datetime.timedelta(days=30)))
    else:
        import sqlalchemy as sa
        with engine.begin() as conn:
            conn.execute(sa.text('DELETE FROM catalog.package'))
    request.fingerprint = 'e' * 40
    result = loader.run_load(engine, request, settings)
    assert result.status == 'refused'
    assert result.error.startswith('Not loaded: ')
    assert _status(engine, request.package.id) == ['succeeded', 'refused']
    assert _counts(engine, request.package.id) == (2, 5, 6)


def test_withdraw_deletes_the_rows_and_keeps_the_catalog_row(
        warehouse, registry_types, settings):
    from ckanext.rewi_schemas.warehouse import loader
    helpers.add_facility(warehouse['loader'], 'SOL-TX-0042', -100.44, 31.453)
    keep = helpers.make_request(registry_types, CAMTRAP)
    gone = helpers.make_request(registry_types, CAMTRAP)
    assert _load(warehouse, keep, settings).status == 'succeeded'
    assert _load(warehouse, gone, settings).status == 'succeeded'
    engine = warehouse['loader']

    deleted = loader.withdraw(engine, gone.package.id, gone.ptype,
                              'not_contributed')
    assert deleted['camtrap.observation'] == 6
    assert deleted['lineage.load_run(withdrawn)'] == 1
    assert _counts(engine, gone.package.id) == (0, 0, 0)
    assert _counts(engine, keep.package.id) == (2, 5, 6)
    assert _status(engine, gone.package.id) == ['withdrawn']
    assert helpers.rows(
        engine, 'SELECT warehouse_load_id, cardinality(facility_ids) FROM '
        'catalog.package WHERE id = CAST(:p AS uuid)',
        p=gone.package.id) == [(None, 0)]
    assert helpers.scalar(engine, 'SELECT count(*) FROM core.site WHERE '
                          'package_id = CAST(:p AS uuid)',
                          p=gone.package.id) == 0
    # Idempotent: nothing left to withdraw.
    again = loader.withdraw(engine, gone.package.id, gone.ptype)
    assert not any(again.values())
    # Contributing again promotes it afresh.
    gone.fingerprint = 'e' * 40
    assert _load(warehouse, gone, settings).status == 'succeeded'
    assert _status(engine, gone.package.id) == ['withdrawn', 'succeeded']


def test_withdrawing_a_facility_register_keeps_other_matches(
        warehouse, registry_types, settings, tmp_path):
    """Registers are always contributed, so only an embargo withdraws one.
    Its facilities and aliases stay: other contributors' rows point at
    them (and resolve through the aliases). Its characteristics go."""
    from ckanext.rewi_schemas.warehouse import loader
    engine = warehouse['loader']
    register = helpers.make_request(registry_types, 'rewi_facility_v1')
    assert _load(warehouse, register, settings).status == 'succeeded'
    paths = {'deployments': helpers.variant(
        tmp_path, CAMTRAP, 'deployments', _groups('facility:EIA-999042'))}
    data = helpers.make_request(registry_types, CAMTRAP, paths=paths)
    assert _load(warehouse, data, settings).status == 'succeeded'
    before = helpers.rows(engine, 'SELECT facility_id::text, facility_code '
                          'FROM core.facility ORDER BY 2')
    aliases = helpers.scalar(engine, 'SELECT count(*) FROM '
                             'core.facility_alias')

    deleted = loader.withdraw(engine, register.package.id, register.ptype,
                              'embargoed')
    assert deleted['facility.characteristics'] == 3
    assert 'core.facility' not in deleted
    assert helpers.rows(engine, 'SELECT facility_id::text, facility_code '
                        'FROM core.facility ORDER BY 2') == before
    assert helpers.scalar(engine, 'SELECT count(*) FROM '
                          'core.facility_alias') == aliases
    assert _matches(engine, data.package.id) == {
        'dep-inside-01': 'alias', 'dep-control-01': 'alias'}
    assert helpers.scalar(engine, 'SELECT count(*) FROM camtrap.deployment '
                          'WHERE facility_id IS NULL') == 0
    assert _status(engine, register.package.id) == ['withdrawn']


def test_rebuild_from_the_archive_reproduces_the_counts(
        warehouse, registry_types, settings, tmp_path):
    import sqlalchemy as sa
    from ckanext.rewi_schemas.warehouse import loader
    helpers.add_facility(warehouse['loader'], 'SOL-TX-0042', -100.44, 31.453)
    # Load from copies, then delete them: the replay can only use the
    # archive (as after the filestore overwrote a re-uploaded file).
    paths = {}
    for role in ('deployments', 'media', 'observations'):
        paths[role] = str(tmp_path / (role + '.csv'))
        shutil.copy(helpers.example_path(CAMTRAP, role), paths[role])
    request = helpers.make_request(registry_types, CAMTRAP, paths=paths)
    first = _load(warehouse, request, settings)
    assert first.status == 'succeeded'
    for path in paths.values():
        os.unlink(path)
    loader.retract(warehouse['loader'], request.package.id, request.ptype)
    with warehouse['loader'].begin() as conn:
        # Undo the retraction status so the load counts as current again,
        # as for a Warehouse restored from an older backup.
        conn.execute(sa.text(
            "UPDATE lineage.load_run SET status = 'succeeded'"))

    last = loader.latest_load(warehouse['loader'], request.package.id)
    replay = loader.replay_request(warehouse['loader'], request.package,
                                   request.ptype, last)
    result = _load(warehouse, replay, settings)

    assert result.status == 'succeeded', result.error
    assert result.row_counts == first.row_counts
    assert _counts(warehouse['loader'], request.package.id) == (2, 5, 6)
    assert helpers.rows(warehouse['loader'], 'SELECT load_id, status, '
                        'triggered_by FROM lineage.load_run ORDER BY 1') == [
        (1, 'superseded', 'validation'), (2, 'succeeded', 'rebuild')]


def test_replay_refuses_a_tampered_archive(warehouse, registry_types,
                                           settings):
    from ckanext.rewi_schemas.warehouse import loader
    request = helpers.make_request(registry_types, CAMTRAP)
    assert _load(warehouse, request, settings).status == 'succeeded'
    last = loader.latest_load(warehouse['loader'], request.package.id)
    replay = loader.replay_request(warehouse['loader'], request.package,
                                   request.ptype, last)
    with open(replay.files[0].path, 'a') as fh:
        fh.write('\n')
    result = _load(warehouse, replay, settings)
    assert result.status == 'failed'
    assert 'changed' in result.error


def test_prune_keeps_the_current_and_previous_load(
        warehouse, registry_types, settings):
    from ckanext.rewi_schemas.warehouse import archive, loader
    request = helpers.make_request(registry_types, CAMTRAP)
    for n in range(3):
        request.fingerprint = str(n) * 40
        assert _load(warehouse, request, settings).status == 'succeeded'
    removed = loader.prune_archive(warehouse['loader'], settings)
    assert len(removed) == 1
    assert archive.archived_loads(settings.archive_root) == {
        request.package.id: {2, 3}}


def test_gbif_matches_are_cached(warehouse, registry_types, settings):
    calls = []

    def fetch(name):
        calls.append(name)
        if name == 'Canis latrans':
            return {'usageKey': 5219173, 'scientificName':
                    'Canis latrans Say, 1823', 'canonicalName':
                    'Canis latrans', 'rank': 'SPECIES', 'status': 'ACCEPTED',
                    'confidence': 99, 'matchType': 'EXACT',
                    'kingdom': 'Animalia', 'class': 'Mammalia',
                    'order': 'Carnivora', 'family': 'Canidae'}
        return {'matchType': 'NONE', 'confidence': 100}

    request = helpers.make_request(registry_types, CAMTRAP)
    assert _load(warehouse, request, settings, fetch).status == 'succeeded'
    assert sorted(calls) == ['Canis latrans', 'Odocoileus virginianus',
                             'Sylvilagus floridanus']
    linked = dict(helpers.rows(
        warehouse['loader'], 'SELECT o.scientific_name, t."order" FROM '
        'camtrap.observation o LEFT JOIN core.taxon t USING (taxon_id) '
        "WHERE o.observation_type = 'animal'"))
    assert linked['Canis latrans'] == 'Carnivora'
    assert linked['Sylvilagus floridanus'] is None

    calls.clear()
    request.fingerprint = 'e' * 40
    assert _load(warehouse, request, settings, fetch).status == 'succeeded'
    assert calls == []


def test_network_failures_are_not_cached(warehouse, registry_types, settings):
    request = helpers.make_request(registry_types, CAMTRAP)
    result = _load(warehouse, request, settings, lambda name: None)
    assert result.status == 'succeeded'
    assert helpers.scalar(warehouse['loader'],
                          'SELECT count(*) FROM core.taxon_match') == 0


# -- the other built-in types ------------------------------------------------------

def test_facility_package_registers_facilities(warehouse, registry_types,
                                               settings, boundaries):
    request = helpers.make_request(registry_types, 'rewi_facility_v1',
                                   access_tier='meta_only')
    result = _load(warehouse, request, settings)
    assert result.status == 'succeeded', result.error
    assert result.row_counts == {
        'core.facility': 2, 'core.facility_alias': 3,
        'facility.characteristics': 3, 'facility.infrastructure_unit': 3}
    facilities = dict((r[0], r[1:]) for r in helpers.rows(
        warehouse['loader'], 'SELECT facility_code, technology, '
        'location_confidential, geom IS NOT NULL, state_fips FROM '
        'core.facility'))
    assert facilities['SOL-TX-0042'] == ('solar_pv', True, True, '48')
    assert facilities['WND-WY-0007'] == ('wind_onshore', True, False, '56')
    # Confidential facilities stay out of the public view.
    assert helpers.scalar(warehouse['owner'], 'SELECT count(*) FROM '
                          'core.v_facility_public') == 0

    facility_ids = dict(helpers.rows(
        warehouse['loader'], 'SELECT facility_code, facility_id::text FROM '
        'core.facility'))
    request.fingerprint = 'e' * 40
    assert _load(warehouse, request, settings).status == 'succeeded'
    # Upserted, not recreated: facility ids are stable join keys.
    assert dict(helpers.rows(
        warehouse['loader'], 'SELECT facility_code, facility_id::text FROM '
        'core.facility')) == facility_ids
    assert sorted(helpers.rows(
        warehouse['loader'], 'SELECT f.facility_code, a.alias FROM '
        'core.facility_alias a JOIN core.facility f USING (facility_id)')) == [
        ('SOL-TX-0042', 'Concho Valley PV'), ('SOL-TX-0042', 'EIA-999042'),
        ('SOL-TX-0042', 'USPVDB-48123')]


def test_another_package_cannot_take_over_a_facility(
        warehouse, registry_types, settings):
    first = helpers.make_request(registry_types, 'rewi_facility_v1')
    assert _load(warehouse, first, settings).status == 'succeeded'
    second = helpers.make_request(registry_types, 'rewi_facility_v1')
    result = _load(warehouse, second, settings)
    assert result.status == 'succeeded'
    assert any('already registered' in w for w in result.warnings)
    assert {r[0] for r in helpers.rows(
        warehouse['loader'], 'SELECT DISTINCT package_id::text FROM '
        'core.facility')} == {first.package.id}


# -- EIA plant codes (eia_plant_code -> alias EIA-<code>) ----------------------

EIA = 'EIA-999042'  # the example's eia_plant_code


def _alias(engine, facility_id, alias):
    import sqlalchemy as sa
    with engine.begin() as conn:
        conn.execute(sa.text(
            'INSERT INTO core.facility_alias (facility_id, alias) VALUES '
            '(CAST(:f AS uuid), :a)'), {'f': facility_id, 'a': alias})


def _seeded(engine, code, alias=EIA, source='uspvdb'):
    """A facility as seeding writes it: its own code, an EIA alias."""
    import sqlalchemy as sa
    fid = helpers.add_facility(engine, code, -100.44, 31.453)
    with engine.begin() as conn:
        conn.execute(sa.text(
            'UPDATE core.facility SET source = :s WHERE facility_id = '
            'CAST(:f AS uuid)'), {'s': source, 'f': fid})
    _alias(engine, fid, alias)
    return fid


def _eia_holders(engine, alias=EIA):
    return sorted(r[0] for r in helpers.rows(
        engine, 'SELECT f.facility_code FROM core.facility_alias a JOIN '
        'core.facility f USING (facility_id) WHERE a.alias = :a', a=alias))


def test_eia_code_of_a_seeded_facility_fails_the_load(
        warehouse, registry_types, settings):
    _seeded(warehouse['loader'], 'SOL-TX-E999042')
    request = helpers.make_request(registry_types, 'rewi_facility_v1')
    result = _load(warehouse, request, settings)

    assert result.status == 'failed'
    assert 'LoadError' in result.error
    assert 'row 1: SOL-TX-0042 has eia_plant_code 999042' in result.error
    assert 'EIA-999042 already belongs to SOL-TX-E999042 (seeded from ' \
        'USPVDB)' in result.error
    # Nothing of the package was written; the seeded facility is untouched.
    assert helpers.rows(warehouse['loader'], 'SELECT facility_code, source '
                        'FROM core.facility') == [('SOL-TX-E999042',
                                                   'uspvdb')]
    assert _eia_holders(warehouse['loader']) == ['SOL-TX-E999042']
    assert helpers.scalar(
        warehouse['loader'], 'SELECT status FROM lineage.load_run') == 'failed'


def test_eia_code_of_the_same_facility_is_not_a_conflict(
        warehouse, registry_types, settings):
    # The package registers the seeded facility under its own code, so it
    # takes the facility over, alias included.
    fid = _seeded(warehouse['loader'], 'SOL-TX-0042')
    request = helpers.make_request(registry_types, 'rewi_facility_v1')
    result = _load(warehouse, request, settings)
    assert result.status == 'succeeded', result.error
    assert _eia_holders(warehouse['loader']) == ['SOL-TX-0042']
    assert helpers.scalar(
        warehouse['loader'], "SELECT facility_id::text FROM core.facility "
        "WHERE facility_code = 'SOL-TX-0042'") == fid


def test_eia_code_of_another_package_fails_the_load(
        warehouse, registry_types, settings, tmp_path):
    first = helpers.make_request(registry_types, 'rewi_facility_v1')
    assert _load(warehouse, first, settings).status == 'succeeded'

    def recode(rows):
        for row in rows:
            row['facility_code'] = row['facility_code'] + '-B'
        return rows
    paths = {role: helpers.variant(tmp_path, 'rewi_facility_v1', role,
                                   recode)
             for role in ('facilities', 'characteristics', 'infrastructure')}
    second = helpers.make_request(registry_types, 'rewi_facility_v1',
                                  paths=paths)
    result = _load(warehouse, second, settings)
    assert result.status == 'failed'
    assert ('SOL-TX-0042-B has eia_plant_code 999042, but EIA-999042 '
            'already belongs to SOL-TX-0042 (registered by ') in result.error
    assert _eia_holders(warehouse['loader']) == ['SOL-TX-0042']
    assert helpers.scalar(
        warehouse['loader'], 'SELECT count(*) FROM core.facility WHERE '
        'package_id = CAST(:p AS uuid)', p=second.package.id) == 0


def test_eia_code_also_listed_on_another_row_fails_the_load(
        warehouse, registry_types, settings, tmp_path):
    def clash(rows):
        rows[1]['aliases'] = 'eia-999042'
        return rows
    paths = {'facilities': helpers.variant(tmp_path, 'rewi_facility_v1',
                                           'facilities', clash)}
    request = helpers.make_request(registry_types, 'rewi_facility_v1',
                                   paths=paths)
    result = _load(warehouse, request, settings)
    assert result.status == 'failed'
    assert 'already belongs to WND-WY-0007' in result.error
    assert helpers.scalar(warehouse['loader'],
                          'SELECT count(*) FROM core.facility') == 0


def test_reloading_and_moving_an_eia_code_within_the_package(
        warehouse, registry_types, settings, tmp_path):
    request = helpers.make_request(registry_types, 'rewi_facility_v1')
    assert _load(warehouse, request, settings).status == 'succeeded'
    request.fingerprint = 'e' * 40
    assert _load(warehouse, request, settings).status == 'succeeded'
    assert _eia_holders(warehouse['loader']) == ['SOL-TX-0042']

    def move(rows):
        rows[0]['eia_plant_code'], rows[1]['eia_plant_code'] = '', '999042'
        return rows
    moved = helpers.make_request(
        registry_types, 'rewi_facility_v1', package_id=request.package.id,
        paths={'facilities': helpers.variant(
            tmp_path, 'rewi_facility_v1', 'facilities', move)},
        fingerprint='d' * 40)
    result = _load(warehouse, moved, settings)
    assert result.status == 'succeeded', result.error
    assert _eia_holders(warehouse['loader']) == ['WND-WY-0007']


@pytest.mark.parametrize('reference', ['explicit', 'dataset'])
def test_deployments_resolve_an_eia_reference(
        warehouse, registry_types, settings, tmp_path, reference):
    facility = helpers.make_request(registry_types, 'rewi_facility_v1')
    assert _load(warehouse, facility, settings).status == 'succeeded'
    kwargs = {}
    if reference == 'explicit':
        groups = 'facility:EIA-999042'
    else:
        groups = ''
        kwargs['facility_codes'] = ['EIA-999042']
    paths = {'deployments': helpers.variant(tmp_path, CAMTRAP, 'deployments',
                                            _groups(groups))}
    request = helpers.make_request(registry_types, CAMTRAP, paths=paths,
                                   **kwargs)
    result = _load(warehouse, request, settings)
    assert result.status == 'succeeded', result.error
    assert _matches(warehouse['loader'], request.package.id) == {
        'dep-inside-01': 'alias', 'dep-control-01': 'alias'}
    assert {r[0] for r in helpers.rows(
        warehouse['loader'], 'SELECT f.facility_code FROM camtrap.deployment '
        'd JOIN core.facility f USING (facility_id)')} == {'SOL-TX-0042'}


def test_a_bare_eia_number_is_not_a_reference(
        warehouse, registry_types, settings, tmp_path):
    facility = helpers.make_request(registry_types, 'rewi_facility_v1')
    assert _load(warehouse, facility, settings).status == 'succeeded'
    paths = {'deployments': helpers.variant(tmp_path, CAMTRAP, 'deployments',
                                            _groups('facility:999042'))}
    request = helpers.make_request(registry_types, CAMTRAP, paths=paths)
    result = _load(warehouse, request, settings)
    assert result.status == 'succeeded', result.error
    # Only the spatial fallback links the inside deployment.
    assert _matches(warehouse['loader'], request.package.id) == {
        'dep-inside-01': 'spatial', 'dep-control-01': 'none'}


def test_ambiguous_eia_alias_is_not_resolved(
        warehouse, registry_types, settings, tmp_path):
    # Seeding can give one EIA plant two facilities (a wind + solar hybrid,
    # or a plant across a state line); such an alias resolves to neither.
    _seeded(warehouse['loader'], 'SOL-TX-E5', alias='EIA-5')
    _seeded(warehouse['loader'], 'WND-TX-E5', alias='EIA-5',
            source='uswtdb')
    paths = {'deployments': helpers.variant(tmp_path, CAMTRAP, 'deployments',
                                            _groups('facility:EIA-5'))}
    request = helpers.make_request(registry_types, CAMTRAP, paths=paths)
    result = _load(warehouse, request, settings)
    assert result.status == 'succeeded', result.error
    assert 'alias' not in _matches(warehouse['loader'],
                                   request.package.id).values()


def test_movement_and_operations_link_to_facilities(
        warehouse, registry_types, settings):
    facility = helpers.make_request(registry_types, 'rewi_facility_v1')
    assert _load(warehouse, facility, settings).status == 'succeeded'

    movement = _load(warehouse, helpers.make_request(
        registry_types, 'rewi_movement_v1'), settings)
    assert movement.status == 'succeeded', movement.error
    assert movement.row_counts == {
        'movement.animal': 2, 'movement.tag': 2,
        'movement.tag_deployment': 2, 'movement.gps_fix': 5}
    assert movement.facility_matches['reference-data'] == {
        'explicit': 1, 'alias': 0, 'spatial': 1, 'none': 0}
    assert helpers.scalar(warehouse['owner'], 'SELECT count(*) FROM '
                          'movement.gps_fix_2023') == 5

    operations = _load(warehouse, helpers.make_request(
        registry_types, 'rewi_operations_v1'), settings)
    assert operations.row_counts == {'operations.schedule': 4}
    assert helpers.scalar(
        warehouse['loader'], 'SELECT count(*) FROM operations.schedule '
        "WHERE unit_id = 'WND-WY-0007-T001' AND unit_pk IS NOT NULL") == 1

    # Telemetry effort is derived from the finished tag deployments (one
    # of the two collars has a deploy-off date).
    assert helpers.rows(
        warehouse['loader'], 'SELECT method, effort_unit, count(*), '
        'bool_and(effort_value > 0) FROM effort.v_all_effort GROUP BY 1, 2'
    ) == [('telemetry', 'tag_days', 1, True)]
