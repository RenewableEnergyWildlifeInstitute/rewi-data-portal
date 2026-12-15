# encoding: utf-8
"""The rewi_warehouse plugin inside CKAN (pytest-ckan + PostGIS): the
catalog mirror hooks, promotion after package validation with write-back
and audit, retraction, the actions with their auth, the sysadmin pages and
the CLI."""
import uuid

import pytest

from . import helpers
from .conftest import role_url

pytest.importorskip('ckan')

CAMTRAP = 'camtrap_dp_1_0_2'
PLUGINS = ('rewi_warehouse rewi_access rewi_schemas scheming_datasets '
           'validation activity')


def _markers():
    from ckanext.rewi_schemas.tests.access import schema_fixture
    schemas, presets = schema_fixture.scheming_config()
    markers = [
        pytest.mark.ckan_config('ckan.plugins', PLUGINS),
        pytest.mark.ckan_config('scheming.dataset_schemas', schemas),
        pytest.mark.ckan_config('scheming.presets', presets),
        pytest.mark.ckan_config('ckanext.validation.run_on_create_async',
                                'true'),
        pytest.mark.ckan_config('ckanext.validation.run_on_update_async',
                                'true'),
        pytest.mark.ckan_config('rewi.warehouse.gbif_enabled', 'false'),
        pytest.mark.usefixtures('with_plugins', 'ckan_db', 'warehouse',
                                'no_redis'),
    ]
    for role in ('owner', 'loader', 'mart', 'dossier'):
        if role_url(role):
            markers.append(pytest.mark.ckan_config(
                'rewi.warehouse.{}_url'.format(role), role_url(role)))
    return markers


pytestmark = _markers()


@pytest.fixture
def ckan_db(clean_db, clean_index, migrate_db_for):
    from ckanext.rewi_schemas.tests.access.conftest import (
        run_access_migrations)
    migrate_db_for('activity')
    migrate_db_for('rewi_schemas')
    run_access_migrations()
    from ckanext.validation.model import create_tables
    create_tables()
    from ckanext.rewi_schemas import registry
    registry.load_registry(extra_paths=[], include_plugins=False)


@pytest.fixture
def no_redis(monkeypatch):
    """Jobs are recorded instead of going to Redis. Promotion (enqueued by
    the evidence worker itself) runs inline; retraction and hashing are
    enqueued from a commit hook, so tests run them explicitly, as the
    worker would."""
    from ckanext.rewi_schemas.packages import jobs as package_jobs
    from ckanext.rewi_schemas.warehouse import jobs
    calls = {'validate': [], 'promote': [], 'retract': [], 'hash': [],
             'withdraw': [], 'marts': 0}
    monkeypatch.setattr(package_jobs, 'enqueue_validation',
                        lambda pid, fp, attempt=0: calls['validate'].append(
                            (pid, fp)))

    def promote(pid, fp):
        calls['promote'].append((pid, fp))
        jobs.promote_package(pid, fp)

    def retract(pid):
        calls['retract'].append(pid)

    def blob(rid):
        calls['hash'].append(rid)

    def withdraw(pid, reason=None):
        calls['withdraw'].append((pid, reason))

    def marts():
        calls['marts'] += 1
        return True

    monkeypatch.setattr(jobs, 'enqueue_promotion', promote)
    monkeypatch.setattr(jobs, 'enqueue_retraction', retract)
    monkeypatch.setattr(jobs, 'enqueue_blob_hash', blob)
    monkeypatch.setattr(jobs, 'enqueue_withdrawal', withdraw)
    monkeypatch.setattr(jobs, 'enqueue_mart_refresh', marts)
    return calls


def site_context():
    from ckan.plugins import toolkit
    user = toolkit.get_action('get_site_user')({'ignore_auth': True}, {})
    return {'user': user['name'], 'ignore_auth': True}


def show(package_id):
    from ckan.tests import helpers as ckan_helpers
    return ckan_helpers.call_action('package_show', site_context(),
                                    id=package_id)


@pytest.fixture
def people():
    from ckan.tests import factories
    member = factories.User()
    outsider = factories.User()
    sysadmin = factories.Sysadmin()
    org = factories.Organization(users=[{'name': member['name'],
                                         'capacity': 'member'}])
    tokens = {name: factories.APIToken(user=user['name'])['token']
              for name, user in (('member', member), ('outsider', outsider),
                                 ('sysadmin', sysadmin))}
    return {'member': member, 'outsider': outsider, 'sysadmin': sysadmin,
            'org': org, 'tokens': tokens}


def make_dataset(org_id, package_type=CAMTRAP, tier='public', **kwargs):
    from ckan.tests import helpers as ckan_helpers
    data = {'name': 'wh-' + uuid.uuid4().hex[:8], 'title': 'Warehouse test',
            'owner_org': org_id, 'rewi_package_type': package_type,
            'rewi_access_tier': tier, 'rewi_location_precision': 'county'}
    if tier == 'public':
        data['license_id'] = 'cc-by-sa'
    if package_type == 'unvalidated':
        data['rewi_unvalidated_ack'] = 'true'
    data.update(kwargs)
    return ckan_helpers.call_action('package_create', site_context(), **data)


@pytest.fixture
def camtrap_dataset(create_with_upload, people):
    def factory(**kwargs):
        dataset = make_dataset(people['org']['id'], **kwargs)
        for role in ('deployments', 'media', 'observations'):
            with open(helpers.example_path(CAMTRAP, role), 'rb') as fh:
                create_with_upload(
                    fh.read(), role + '.csv', context=site_context(),
                    package_id=dataset['id'], name=role, url=role + '.csv',
                    format='CSV',
                    validation_template='{}/{}'.format(CAMTRAP, role))
        return show(dataset['id'])
    return factory


def validate(package_id):
    from ckanext.rewi_schemas.packages import jobs as package_jobs
    from ckanext.rewi_schemas.packages.fingerprint import compute_fingerprint
    fingerprint = compute_fingerprint(show(package_id))
    report = package_jobs.validate_package(package_id, fingerprint)
    assert report and report['status'] == 'success', report
    return fingerprint


# -- promotion ---------------------------------------------------------------------

def test_successful_validation_promotes_and_writes_back(
        camtrap_dataset, warehouse, boundaries, no_redis):
    helpers.add_facility(warehouse['loader'], 'SOL-TX-0042', -100.44, 31.453)
    dataset = camtrap_dataset()
    assert {r['validation_status'] for r in dataset['resources']} == {
        'success'}
    fingerprint = validate(dataset['id'])

    assert no_redis['promote'] == [(dataset['id'], fingerprint)]
    runs = helpers.rows(warehouse['loader'], 'SELECT load_id, status, '
                        'fingerprint, row_counts FROM lineage.load_run')
    assert len(runs) == 1 and runs[0][1] == 'succeeded'
    assert runs[0][2] == fingerprint
    assert runs[0][3]['camtrap.observation'] == 6

    pkg = show(dataset['id'])
    assert pkg['rewi_warehouse_load_id'] == str(runs[0][0])
    assert pkg['rewi_states'] == ['TX']
    assert 'Canis latrans' in pkg['rewi_taxa']
    assert (pkg['temporal_start'], pkg['temporal_end']) == (
        '2024-03-01', '2024-04-12')
    # The data extent became the (generalised) study area.
    assert pkg['spatial'] and pkg['rewi_spatial_exact']
    # The write-back did not change the data or trigger a re-validation.
    from ckanext.rewi_schemas.packages.fingerprint import compute_fingerprint
    assert compute_fingerprint(pkg) == fingerprint
    assert pkg['rewi_package_validation_status'] == 'success'
    # The catalog mirror followed, and the marts were asked to refresh.
    assert helpers.rows(
        warehouse['loader'], 'SELECT warehouse_load_id, state_fips, '
        'technology FROM catalog.package WHERE id = CAST(:i AS uuid)',
        i=dataset['id']) == [(runs[0][0], ['48'], 'solar_pv')]
    assert no_redis['marts'] >= 1
    # R12: the load is in the governance trail.
    from ckanext.rewi_schemas.access.model import Audit
    import ckan.model as model
    audit = model.Session.query(Audit).filter_by(
        action='warehouse.load', object_id=dataset['id']).one()
    assert audit.detail['load_id'] == runs[0][0]

    # Validating the same data again does not promote again.
    from ckanext.rewi_schemas.packages import jobs as package_jobs
    package_jobs.notify(dataset['id'], 'success', fingerprint,
                        {'package_type': CAMTRAP})
    assert len(no_redis['promote']) == 1


def test_failed_validation_never_promotes(camtrap_dataset, no_redis):
    from ckanext.rewi_schemas.packages import jobs as package_jobs
    dataset = camtrap_dataset()
    package_jobs.notify(dataset['id'], 'failure', 'a' * 40,
                        {'package_type': CAMTRAP})
    assert no_redis['promote'] == []


def test_promote_skips_data_that_changed_since_validation(
        camtrap_dataset, warehouse, no_redis):
    from ckanext.rewi_schemas.warehouse import jobs
    dataset = camtrap_dataset()
    validate(dataset['id'])
    assert jobs.promote_package(dataset['id'], '0' * 40) is None


def test_deleting_a_dataset_retracts_its_rows(camtrap_dataset, warehouse,
                                              no_redis):
    from ckan.tests import helpers as ckan_helpers
    dataset = camtrap_dataset()
    validate(dataset['id'])
    assert helpers.scalar(warehouse['loader'], 'SELECT count(*) FROM '
                          'camtrap.observation') == 6

    ckan_helpers.call_action('package_delete', site_context(),
                             id=dataset['id'])

    assert no_redis['retract'] == [dataset['id']]
    from ckanext.rewi_schemas.warehouse import jobs
    jobs.retract_package(dataset['id'])
    assert helpers.scalar(warehouse['loader'], 'SELECT count(*) FROM '
                          'camtrap.observation') == 0
    assert helpers.scalar(warehouse['loader'], 'SELECT count(*) FROM '
                          'catalog.package') == 0
    assert helpers.scalar(warehouse['loader'], 'SELECT status FROM '
                          'lineage.load_run') == 'retracted'
    from ckanext.rewi_schemas.access.model import Audit
    import ckan.model as model
    assert model.Session.query(Audit).filter_by(
        action='warehouse.retract', object_id=dataset['id']).count() == 1



def test_purging_a_dataset_removes_it_from_the_catalog(camtrap_dataset,
                                                       warehouse, no_redis):
    """dataset_purge fires no plugin hook; the chained action takes the
    record out of the catalog at once, so the home page's stat cards never
    count a purged dataset (they did until the nightly sync, 2026-12-15)."""
    from ckan.tests import helpers as ckan_helpers
    dataset = camtrap_dataset()
    validate(dataset['id'])
    assert helpers.scalar(warehouse['loader'], 'SELECT count(*) FROM '
                          'catalog.package') == 1

    ckan_helpers.call_action('dataset_purge', site_context(),
                             id=dataset['name'])

    assert helpers.scalar(warehouse['loader'], 'SELECT count(*) FROM '
                          'catalog.package') == 0
    assert no_redis['retract'] == [dataset['id']]
    assert no_redis['marts'] >= 1
    from ckanext.rewi_schemas.warehouse import jobs
    jobs.retract_package(dataset['id'])
    assert helpers.scalar(warehouse['loader'], 'SELECT count(*) FROM '
                          'camtrap.observation') == 0

# -- contribution (architecture.md 6.7) ------------------------------------------------

def _patch(package_id, **fields):
    from ckan.tests import helpers as ckan_helpers
    # The validation fork's chained package_patch returns None: read back.
    ckan_helpers.call_action('package_patch', site_context(), id=package_id,
                             **fields)
    return show(package_id)


def test_valid_data_that_is_not_contributed_is_not_loaded(
        camtrap_dataset, warehouse, boundaries, no_redis):
    """Restricted Access, not contributed: validated, mirrored, listed,
    but never loaded; contributing promotes it, stopping withdraws it."""
    from ckanext.rewi_schemas.warehouse import jobs
    helpers.add_facility(warehouse['loader'], 'SOL-TX-0042', -100.44, 31.453)
    dataset = camtrap_dataset(tier='meta_only',
                              rewi_allow_aggregate_use=False)
    fingerprint = validate(dataset['id'])
    assert no_redis['promote'] == []
    assert helpers.scalar(warehouse['loader'], 'SELECT count(*) FROM '
                          'lineage.load_run') == 0
    assert helpers.rows(warehouse['loader'], 'SELECT validation_status, '
                        'allow_aggregate_use FROM catalog.package') == [
        ('success', False)]
    # Even run by hand, the promotion job refuses it.
    assert jobs.promote_package(dataset['id'], fingerprint) is None

    # The owner contributes it: the save hook queues its promotion (run
    # here as the evidence worker would: the hook fires after the commit).
    _patch(dataset['id'], rewi_allow_aggregate_use=True,
           rewi_contribution_consent=True)
    assert no_redis['promote'] == [(dataset['id'], fingerprint)]
    assert jobs.promote_package(dataset['id'], fingerprint)['status'] == \
        'succeeded'
    assert helpers.scalar(warehouse['loader'], 'SELECT count(*) FROM '
                          'camtrap.observation') == 6

    # ...and stops: the withdrawal is queued directly by the save hook.
    _patch(dataset['id'], rewi_allow_aggregate_use=False)
    assert no_redis['withdraw'] == [(dataset['id'], 'not_contributed')]
    jobs.withdraw_package(dataset['id'], 'not_contributed')
    assert helpers.scalar(warehouse['loader'], 'SELECT count(*) FROM '
                          'camtrap.observation') == 0
    assert helpers.rows(warehouse['loader'], 'SELECT status FROM '
                        'lineage.load_run') == [('withdrawn',)]
    # The dataset is still mirrored (it still exists).
    assert helpers.rows(warehouse['loader'], 'SELECT allow_aggregate_use, '
                        'warehouse_load_id FROM catalog.package') == [
        (False, None)]
    from ckanext.rewi_schemas.access.model import Audit
    import ckan.model as model
    audit = model.Session.query(Audit).filter_by(
        action='warehouse.withdraw', object_id=dataset['id']).one()
    assert audit.detail['reason'] == 'not_contributed'
    assert audit.detail['deleted']['camtrap.observation'] == 6
    # A save that changes nothing about contribution queues nothing more.
    _patch(dataset['id'], notes='Edited.')
    assert len(no_redis['withdraw']) == 1
    assert len(no_redis['promote']) == 1


def test_setting_and_lifting_an_embargo_withdraws_and_promotes(
        camtrap_dataset, warehouse, boundaries, no_redis):
    """Saving an embargo on a loaded Public dataset queues its withdrawal
    (the save hook, jobs.follow_eligibility); clearing the date queues its
    promotion again (architecture.md 6.7)."""
    import datetime
    from ckanext.rewi_schemas.access import embargo
    from ckanext.rewi_schemas.warehouse import jobs
    helpers.add_facility(warehouse['loader'], 'SOL-TX-0042', -100.44, 31.453)
    dataset = camtrap_dataset()
    fingerprint = validate(dataset['id'])
    assert no_redis['promote'] == [(dataset['id'], fingerprint)]
    assert helpers.scalar(warehouse['loader'], 'SELECT count(*) FROM '
                          'camtrap.observation') == 6

    until = (embargo.today_utc() + datetime.timedelta(days=30)).isoformat()
    _patch(dataset['id'], rewi_embargo_until=until,
           rewi_embargo_reason='Paper under review')
    assert no_redis['withdraw'] == [(dataset['id'], 'embargoed')]
    assert helpers.rows(warehouse['loader'], 'SELECT embargo_until::text '
                        'FROM catalog.package') == [(until,)]
    jobs.withdraw_package(dataset['id'], 'embargoed')
    assert helpers.scalar(warehouse['loader'], 'SELECT count(*) FROM '
                          'camtrap.observation') == 0
    # While embargoed, a promotion run by hand refuses it.
    assert jobs.promote_package(dataset['id'], fingerprint) is None

    _patch(dataset['id'], rewi_embargo_until='')
    assert helpers.rows(warehouse['loader'], 'SELECT embargo_until FROM '
                        'catalog.package') == [(None,)]
    assert no_redis['promote'][-1] == (dataset['id'], fingerprint)
    # Run here as the evidence worker would (the hook fires after commit).
    assert jobs.promote_package(dataset['id'], fingerprint)['status'] == \
        'succeeded'
    assert helpers.scalar(warehouse['loader'], 'SELECT count(*) FROM '
                          'camtrap.observation') == 6


def test_sync_catalog_full_reconciles_both_ways(
        camtrap_dataset, warehouse, boundaries, no_redis):
    """The nightly repair: a loaded dataset that is no longer contributed
    (its withdrawal was lost) is withdrawn; an eligible dataset with no
    load (its promotion was lost) is queued. --dry-run only counts."""
    from ckanext.rewi_schemas.warehouse import jobs
    helpers.add_facility(warehouse['loader'], 'SOL-TX-0042', -100.44, 31.453)
    loaded = camtrap_dataset()
    validate(loaded['id'])
    unloaded = camtrap_dataset(tier='meta_only',
                               rewi_allow_aggregate_use=False)
    validate(unloaded['id'])
    # Contribution changes whose follow-up jobs never ran.
    no_redis['promote'].clear()
    import ckan.model as model
    for package_id, value in ((loaded['id'], 'false'),
                              (unloaded['id'], 'true')):
        pkg = model.Package.get(package_id)
        if package_id == loaded['id']:
            # Public data are always contributed: make it Restricted Access
            # in CKAN's tables only, as if the save hook had never run.
            pkg.extras['rewi_access_tier'] = 'meta_only'
            pkg.license_id = 'rewi-restricted-grant'
        pkg.extras['rewi_allow_aggregate_use'] = value
    model.Session.commit()

    plan = jobs.sync_catalog(full=True, dry_run=True)
    assert (plan['withdraw'], plan['promote'], plan['retract']) == (1, 1, 0)
    assert helpers.scalar(warehouse['loader'], 'SELECT count(*) FROM '
                          'camtrap.observation') == 6  # nothing done

    stats = jobs.sync_catalog(full=True)
    assert (stats['withdrawn'], stats['promotions_queued']) == (1, 1)
    assert [p for p, _ in no_redis['promote']] == [unloaded['id']]
    status = dict(helpers.rows(warehouse['loader'], 'SELECT package_id::text,'
                               ' status FROM lineage.load_run WHERE status '
                               "IN ('succeeded', 'withdrawn')"))
    assert status == {loaded['id']: 'withdrawn',
                      unloaded['id']: 'succeeded'}
    # Converged: a second run has nothing to do.
    plan = jobs.sync_catalog(full=True, dry_run=True)
    assert (plan['withdraw'], plan['promote']) == (0, 0)


def test_rebuild_replays_from_the_archive(camtrap_dataset, warehouse,
                                          no_redis):
    from ckanext.rewi_schemas.warehouse import jobs
    dataset = camtrap_dataset()
    validate(dataset['id'])
    outcome = jobs.rebuild(dataset['id'])
    assert outcome == {dataset['id']: 'succeeded'}
    assert helpers.rows(warehouse['loader'], 'SELECT status, triggered_by '
                        'FROM lineage.load_run ORDER BY load_id') == [
        ('superseded', 'validation'), ('succeeded', 'rebuild')]
    assert helpers.scalar(warehouse['loader'], 'SELECT count(*) FROM '
                          'camtrap.observation') == 6


# -- catalog mirror ------------------------------------------------------------------

def test_unvalidated_dataset_is_mirrored_as_metadata_and_blobs(
        create_with_upload, people, warehouse, no_redis):
    from ckan.tests import helpers as ckan_helpers
    dataset = make_dataset(people['org']['id'], 'unvalidated',
                           tier='meta_only', rewi_facilities=['SOL-TX-0042'])
    fid = helpers.add_facility(warehouse['loader'], 'SOL-TX-0042', -100.44,
                               31.45)
    resource = create_with_upload(b'%PDF-1.4 not really', 'report.pdf',
                                  context=site_context(),
                                  package_id=dataset['id'], name='report',
                                  url='report.pdf', format='PDF')

    assert helpers.rows(
        warehouse['loader'], 'SELECT access_tier, allow_aggregate_use, '
        'package_type, facility_codes FROM catalog.package') == [
        ('meta_only', False, 'unvalidated', ['SOL-TX-0042'])]
    assert no_redis['hash'] == [resource['id']]
    from ckanext.rewi_schemas.warehouse import jobs
    jobs.hash_blob(resource['id'])
    blob = helpers.rows(warehouse['loader'], 'SELECT resource_id::text, '
                        'sha256, facility_ids::text[] FROM '
                        'lineage.unvalidated_blob')
    assert blob[0][0] == resource['id']
    assert len(blob[0][1]) == 64  # hashed by the job
    assert blob[0][2] == [fid]
    # Never loaded (R10).
    assert helpers.scalar(warehouse['loader'], 'SELECT count(*) FROM '
                          'lineage.load_run') == 0

    marts_before = no_redis['marts']
    ckan_helpers.call_action('package_patch', site_context(),
                             id=dataset['id'], rewi_allow_aggregate_use=True,
                             rewi_contribution_consent=True)
    assert helpers.scalar(warehouse['loader'], 'SELECT allow_aggregate_use '
                          'FROM catalog.package') is True
    assert no_redis['marts'] == marts_before + 1
    # A metadata edit that changes nothing the marts count: no refresh.
    ckan_helpers.call_action('package_patch', site_context(),
                             id=dataset['id'], title='Renamed')
    assert no_redis['marts'] == marts_before + 1
    assert helpers.scalar(warehouse['loader'],
                          'SELECT title FROM catalog.package') == 'Renamed'


def test_sync_catalog_cli(cli, people, warehouse, no_redis):
    import sqlalchemy as sa
    from ckanext.rewi_schemas.warehouse import cli as wh_cli
    dataset = make_dataset(people['org']['id'], 'unvalidated')
    with warehouse['loader'].begin() as conn:
        conn.execute(sa.text(
            'DELETE FROM catalog.package'))
    result = cli.invoke(wh_cli.rewi_warehouse, ['sync-catalog', '--full'])
    assert result.exit_code == 0, result.output
    assert 'synced: 1' in result.output
    assert helpers.scalar(warehouse['loader'], 'SELECT id::text FROM '
                          'catalog.package') == dataset['id']
    result = cli.invoke(wh_cli.rewi_warehouse, ['prune-archive', '--dry-run'])
    assert result.exit_code == 0, result.output


# -- actions -------------------------------------------------------------------------

def test_load_list_is_for_org_members_and_sysadmins(camtrap_dataset, people,
                                                    no_redis):
    from ckan.plugins import toolkit
    from ckan.tests import helpers as ckan_helpers
    dataset = camtrap_dataset()
    validate(dataset['id'])
    for who in ('member', 'sysadmin'):
        runs = ckan_helpers.call_action(
            'rewi_warehouse_load_list',
            {'user': people[who]['name'], 'ignore_auth': False},
            package_id=dataset['name'], include_resources=True)
        assert [r['status'] for r in runs] == ['succeeded']
        assert {r['role'] for r in runs[0]['resources']} == {
            'deployments', 'media', 'observations'}
    for user in (people['outsider']['name'], ''):
        with pytest.raises(toolkit.NotAuthorized):
            ckan_helpers.call_action('rewi_warehouse_load_list',
                                     {'user': user, 'ignore_auth': False},
                                     package_id=dataset['id'])


def test_facility_autocomplete_is_public_and_hides_confidential_sites(
        warehouse, app):
    helpers.add_facility(warehouse['loader'], 'SOL-TX-0042', -100.44, 31.45)
    helpers.add_facility(warehouse['loader'], 'SOL-TX-0043', -100.5, 31.5,
                         confidential=True)
    helpers.add_facility(warehouse['loader'], 'WND-WY-0007', -107.2, 41.7,
                         technology='wind_onshore')
    response = app.get('/api/3/action/rewi_facility_autocomplete',
                       query_string={'q': 'sol-tx'})
    assert response.status_code == 200
    result = response.json['result']
    assert [r['facility_code'] for r in result] == ['SOL-TX-0042']
    assert set(result[0]) == {'facility_code', 'name', 'technology', 'state',
                              'lon', 'lat'}
    by_codes = app.get('/api/3/action/rewi_facility_autocomplete',
                       query_string={'codes': 'WND-WY-0007,SOL-TX-0043'})
    assert [r['facility_code'] for r in by_codes.json['result']] == [
        'WND-WY-0007']


def test_dossier_action_is_sysadmin_only(warehouse, people):
    from ckan.plugins import toolkit
    from ckan.tests import helpers as ckan_helpers
    helpers.add_facility(warehouse['loader'], 'SOL-TX-0042', -100.44, 31.45)
    result = ckan_helpers.call_action(
        'rewi_facility_dossier', {'user': people['sysadmin']['name'],
                                  'ignore_auth': False},
        facility_code='SOL-TX-0042', domain='camtrap_observations')
    assert result['facility']['facility_code'] == 'SOL-TX-0042'
    assert [c['measure'] for c in result['counts']][0] == \
        'camtrap_observations'
    assert result['rows'] == []
    with pytest.raises(toolkit.NotAuthorized):
        ckan_helpers.call_action(
            'rewi_facility_dossier', {'user': people['member']['name'],
                                      'ignore_auth': False},
            facility_code='SOL-TX-0042')
    with pytest.raises(toolkit.ObjectNotFound):
        ckan_helpers.call_action(
            'rewi_facility_dossier', {'user': people['sysadmin']['name'],
                                      'ignore_auth': False},
            facility_code='NOPE-1')


def test_engines_are_exposed_for_component_dcat(warehouse):
    from ckanext.rewi_schemas.dcat import lineage
    engine = lineage.loader_engine()
    assert engine is not None
    written = lineage.replace_identifiers(
        str(uuid.uuid4()), [{'scheme': 'doi', 'value': '10.1/x'}])
    assert written == 1


# -- pages ---------------------------------------------------------------------------

def test_admin_pages_are_sysadmin_only(app, warehouse, people):
    helpers.add_facility(warehouse['loader'], 'SOL-TX-0042', -100.44, 31.45)
    sysadmin = {'Authorization': people['tokens']['sysadmin']}
    member = {'Authorization': people['tokens']['member']}

    page = app.get('/ckan-admin/warehouse', headers=sysadmin,
                   query_string={'q': 'SOL'})
    assert page.status_code == 200
    assert 'SOL-TX-0042' in page.body
    assert app.get('/ckan-admin/warehouse', headers=member).status_code \
        == 403
    assert app.get('/ckan-admin/warehouse').status_code in (302, 403)

    dossier = app.get('/ckan-admin/warehouse/facility/SOL-TX-0042',
                      headers=sysadmin,
                      query_string={'domain': 'characteristic_versions'})
    assert dossier.status_code == 200
    assert 'Camera-trap observations' in dossier.body
    assert app.get('/ckan-admin/warehouse/facility/SOL-TX-0042',
                   headers=member).status_code == 403
    assert app.get('/ckan-admin/warehouse/facility/NOPE-1',
                   headers=sysadmin).status_code == 404
    assert app.get('/ckan-admin/warehouse/facility/SOL-TX-0042',
                   headers=sysadmin, query_string={'domain': 'x'}
                   ).status_code == 400
