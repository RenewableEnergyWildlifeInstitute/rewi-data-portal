"""Validation on upload and promotion (R11, R10, R32; architecture.md 5).

- A small file is validated synchronously: a bad CSV is refused with the
  report, and nothing is saved.
- A file above ``sync_validation_max_bytes`` (10 MB) is saved as
  ``pending`` and validated by ckan-worker, ending in ``success``.
- Package-level validation catches what per-file validation cannot: an
  observation pointing at a deployment that does not exist (foreign key).
- A valid package is promoted: the load appears in
  ``rewi_warehouse_load_list``.

Files come from tests/fixtures/generate_camtrap.py (deterministic seeds).
"""
import pytest

import generate_camtrap as camtrap
from conftest import scratch_name
from portal import PLAN, ActionError, async_timeout, wait_for

pytestmark = [pytest.mark.portal, pytest.mark.slow]

SYNC_LIMIT = 10 * 1024 * 1024


def _create_dataset(portal, names, prefix: str):
    name = scratch_name(prefix)
    names.append(name)
    portal.call(PLAN.MANAGER_ALPHA, 'package_create', {
        'name': name, 'title': 'E2E validation flow ' + name,
        'owner_org': PLAN.ALPHA, 'rewi_package_type': PLAN.CAMTRAP,
        'rewi_access_tier': PLAN.PUBLIC, 'license_id': PLAN.PUBLIC_LICENSE,
        'rewi_location_precision': 'county', 'rewi_states': ['TX'],
        'research_project': PLAN.PROJECT_PUBLIC,
        'notes': 'Created and purged by tests/e2e.'})
    return name


def _upload(portal, dataset: str, role: str, text: str):
    """resource_create as a multipart upload; returns the raw response."""
    content = text.encode('utf-8')
    return portal.action(PLAN.MANAGER_ALPHA, 'resource_create', {
        'package_id': dataset, 'name': role, 'format': 'CSV',
        'validation_template': '{}/{}'.format(PLAN.CAMTRAP, role),
        'url': role + '.csv',
    }, files={'upload': (role + '.csv', content, 'text/csv')})


def _uploaded(portal, dataset, role, text):
    response = _upload(portal, dataset, role, text)
    assert response.status_code == 200, response.text[:500]
    return response.json()['result']


def _resource_status(portal, resource_id):
    return portal.call(PLAN.MANAGER_ALPHA, 'resource_show',
                       {'id': resource_id}, get=True).get(
                           'validation_status')


def _package_status(portal, dataset):
    """The package-level status once it is current (not stale)."""
    shown = portal.call(PLAN.MANAGER_ALPHA, 'rewi_package_validation_show',
                        {'id': dataset}, get=True)
    if shown.get('stale') or shown.get('status') in (None, 'pending'):
        return None
    return shown


def test_bad_small_csv_is_refused_synchronously(portal, scratch_datasets):
    dataset = _create_dataset(portal, scratch_datasets, 'sync-bad')
    good = camtrap.generate_study('e2e-bad', 'TX')['deployments']
    lines = good.splitlines()
    header = lines[0].split(',')
    row = lines[1].split(',')
    row[header.index('latitude')] = 'north-ish'  # not a number
    row[header.index('deploymentStart')] = ''    # required
    bad = '\n'.join([lines[0], ','.join(row)] + lines[2:]) + '\n'
    assert len(bad) < SYNC_LIMIT

    response = _upload(portal, dataset, 'deployments', bad)
    assert response.status_code == 409, response.text[:500]
    error = response.json()['error']
    assert 'validation' in str(error).lower() or 'latitude' in str(error)
    shown = portal.call(PLAN.MANAGER_ALPHA, 'package_show', {'id': dataset},
                        get=True)
    assert shown['resources'] == []


@pytest.fixture(scope='module')
def valid_package(portal):
    """A complete Camtrap DP package whose media file is over the sync
    limit. Purged at the end of the module."""
    names = []
    dataset = _create_dataset(portal, names, 'async-ok')
    tables = camtrap.generate_study(
        'e2e-async', 'TX', extra_media_per_deployment=camtrap.
        large_media_rows_for(SYNC_LIMIT + 256 * 1024))
    assert len(tables['media'].encode('utf-8')) > SYNC_LIMIT
    resources = {}
    for role in PLAN.CAMTRAP_ROLES:
        resources[role] = _uploaded(portal, dataset, role, tables[role])
    yield dataset, resources
    for name in names:
        portal.action(PLAN.SYSADMIN, 'package_delete', {'id': name})
        portal.action(PLAN.SYSADMIN, 'dataset_purge', {'id': name})


def test_large_file_validates_async_to_success(portal, valid_package):
    _, resources = valid_package
    small = resources['deployments']
    assert small.get('validation_status') == 'success', small
    large = resources['media']
    # Saved straight away, validated later by ckan-worker.
    assert large.get('validation_status') in (None, '', 'created', 'pending',
                                              'running', 'success')
    status = wait_for(
        lambda: (lambda s: s if s in ('success', 'failure', 'error')
                 else None)(_resource_status(portal, large['id'])),
        async_timeout(), what='async validation of the large file')
    assert status == 'success'


def test_valid_package_is_promoted(portal, valid_package):
    dataset, _ = valid_package
    shown = wait_for(lambda: _package_status(portal, dataset),
                     async_timeout(), what='package validation')
    assert shown['status'] == 'success', shown.get('validation')

    def succeeded_load():
        loads = portal.call(PLAN.MANAGER_ALPHA, 'rewi_warehouse_load_list',
                            {'package_id': dataset}, get=True)
        return next((load for load in loads
                     if load['status'] == 'succeeded'), None)

    load = wait_for(succeeded_load, async_timeout(), what='promotion')
    assert load['package_type'] == PLAN.CAMTRAP
    counts = load.get('row_counts') or {}
    assert any(v for v in counts.values()), counts
    # Write-back from the Warehouse (architecture.md 5.3 step 7).
    pkg = portal.call(PLAN.MANAGER_ALPHA, 'package_show', {'id': dataset},
                      get=True)
    assert str(pkg.get('rewi_warehouse_load_id')) == str(load['load_id'])
    # Outsiders cannot read the load list (members and sysadmins only).
    with pytest.raises(ActionError) as excinfo:
        portal.call(PLAN.OUTSIDER, 'rewi_warehouse_load_list',
                    {'package_id': dataset}, get=True)
    assert excinfo.value.status == 403


def test_foreign_key_failure_at_package_level(portal, scratch_datasets):
    dataset = _create_dataset(portal, scratch_datasets, 'fk-fail')
    tables = camtrap.generate_study('e2e-fk', 'TX', orphan_observations=2)
    for role in PLAN.CAMTRAP_ROLES:
        resource = _uploaded(portal, dataset, role, tables[role])
        # Each file on its own is valid ...
        assert resource.get('validation_status') == 'success', resource
    # ... but the package is not.
    shown = wait_for(lambda: _package_status(portal, dataset),
                     async_timeout(), what='package validation')
    assert shown['status'] == 'failure'
    report = str((shown.get('validation') or {}).get('report'))
    assert 'foreign' in report.lower(), report[:500]
    loads = portal.call(PLAN.MANAGER_ALPHA, 'rewi_warehouse_load_list',
                        {'package_id': dataset}, get=True)
    assert not [load for load in loads if load['status'] == 'succeeded']
