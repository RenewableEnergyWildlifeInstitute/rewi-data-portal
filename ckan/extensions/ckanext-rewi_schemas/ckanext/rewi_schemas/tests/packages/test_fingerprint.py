# encoding: utf-8
"""The data fingerprint (architecture.md section 5.2, step 1), plain Python.

Package validation feeds the Warehouse, so it must re-run when the data
change and never because someone edited the description.
"""
import copy

from ckanext.rewi_schemas.packages.fingerprint import compute_fingerprint

PKG = {
    'id': 'pkg-1',
    'name': 'camtrap-2024',
    'title': 'Camera traps 2024',
    'notes': 'Original description',
    'rewi_package_type': 'camtrap_dp_1_0_2',
    'rewi_access_tier': 'public',
    'tags': [{'name': 'solar'}],
    'resources': [
        {'id': 'r1', 'name': 'deployments', 'description': 'd',
         'last_modified': '2024-05-01T10:00:00', 'size': 877,
         'validation_status': 'success',
         'validation_template': 'camtrap_dp_1_0_2/deployments',
         'url': 'deployments.csv', 'state': 'active'},
        {'id': 'r2', 'name': 'observations',
         'last_modified': '2024-05-01T10:01:00', 'size': 1649,
         'validation_status': 'success',
         'validation_template': 'camtrap_dp_1_0_2/observations',
         'url': 'observations.csv'},
    ],
}


def _changed(mutate):
    pkg = copy.deepcopy(PKG)
    mutate(pkg)
    return compute_fingerprint(pkg) != compute_fingerprint(PKG)


def test_fingerprint_is_a_sha1_hex_digest():
    fingerprint = compute_fingerprint(PKG)
    assert len(fingerprint) == 40
    int(fingerprint, 16)


def test_metadata_only_edits_do_not_change_it():
    def edit(pkg):
        pkg['title'] = 'New title'
        pkg['notes'] = 'Fixed a typo'
        pkg['tags'].append({'name': 'wind'})
        pkg['rewi_access_tier'] = 'meta_only'
        pkg['rewi_package_validation_status'] = 'success'
        pkg['metadata_modified'] = '2025-01-01T00:00:00'
        pkg['resources'][0]['name'] = 'Deployments (renamed)'
        pkg['resources'][0]['description'] = 'better words'
    assert not _changed(edit)


def test_resource_order_does_not_matter():
    assert not _changed(lambda pkg: pkg['resources'].reverse())


def test_new_upload_changes_it():
    def reupload(pkg):
        pkg['resources'][1]['last_modified'] = '2024-06-01T00:00:00'
        pkg['resources'][1]['size'] = 2000
    assert _changed(reupload)


def test_async_validation_finishing_changes_it():
    pending = copy.deepcopy(PKG)
    pending['resources'][1]['validation_status'] = ''
    assert compute_fingerprint(pending) != compute_fingerprint(PKG)


def test_role_change_changes_it():
    assert _changed(lambda pkg: pkg['resources'][1].update(
        validation_template='supplementary'))


def test_type_change_changes_it():
    assert _changed(lambda pkg: pkg.update(
        rewi_package_type='rewi_operations_v1'))


def test_added_and_deleted_resources_change_it():
    assert _changed(lambda pkg: pkg['resources'].append({'id': 'r3'}))
    assert _changed(lambda pkg: pkg['resources'].pop())


def test_deleted_state_resources_are_ignored():
    pkg = copy.deepcopy(PKG)
    pkg['resources'].append({'id': 'r9', 'state': 'deleted', 'size': 1})
    assert compute_fingerprint(pkg) == compute_fingerprint(PKG)


def test_changed_link_changes_it():
    assert _changed(lambda pkg: pkg['resources'][0].update(
        url='https://example.org/other.csv'))
