# encoding: utf-8
"""Fields filled from the data inside CKAN (pytest-ckan): package
validation fills blanks, keeps the owner's values with notes, refreshes
untouched derived values, marks them on the form and the dataset page, and
an import pre-fills them. The facility lookup is replaced by a dict (the
Warehouse side is tested in tests/warehouse/test_derive_writeback.py)."""
import csv
import io
import json
import os
import zipfile

import pytest

pytest.importorskip('ckan.tests.factories')

from ckan.tests import factories, helpers  # noqa: E402
from werkzeug.datastructures import FileStorage  # noqa: E402

from ckanext.rewi_schemas import registry  # noqa: E402
from ckanext.rewi_schemas.packages import derive, jobs  # noqa: E402
from ckanext.rewi_schemas.packages.fingerprint import (  # noqa: E402
    compute_fingerprint)

from .conftest import (CAMTRAP_EXAMPLE, TYPES_DIR, broken_observations,  # noqa: E402,E501
                       camtrap_zip, ckan_markers)

#: The theme renders the dataset page's Additional Info table.
pytestmark = ckan_markers() + [pytest.mark.ckan_config(
    'ckan.plugins', 'rewi_schemas rewi_theme scheming_datasets validation')]

SOLAR_OBS = 'rewi_solar_observational_1_0_0'
SOLAR_EXAMPLE = os.path.join(TYPES_DIR, SOLAR_OBS, 'example')
KNOWN = {'SOL-TX-0042': 'SOL-TX-0042', 'EIA-65511': 'SOL-CA-0001'}
CAMTRAP_FIELDS = ['temporal_start', 'temporal_end', 'rewi_facilities',
                  'rewi_taxa', 'rewi_states']


@pytest.fixture(autouse=True)
def facility_lookup(monkeypatch):
    def lookup(references):
        return {r.upper(): KNOWN[r.upper()] for r in references
                if r.upper() in KNOWN}
    monkeypatch.setattr(derive, 'warehouse_lookup', lookup)


def show(package_id):
    return helpers.call_action('package_show', jobs.internal_context(),
                               id=package_id)


def validate(package_id):
    fingerprint = compute_fingerprint(show(package_id))
    report = jobs.validate_package(package_id, fingerprint)
    return report, show(package_id)


def edit(user, package_id, **fields):
    helpers.call_action('package_patch', {'user': user['name'],
                                          'ignore_auth': False},
                        id=package_id, **fields)
    return show(package_id)


def solar_bytes(role, eia=None):
    with open(os.path.join(SOLAR_EXAMPLE, role + '.csv'),
              encoding='utf-8') as fh:
        text = fh.read()
    if eia and role == 'site_facilities':
        rows = list(csv.DictReader(io.StringIO(text)))
        rows[0].update(eiaStatus='assigned', eiaPlantCode=str(eia))
        out = io.StringIO()
        writer = csv.DictWriter(out, list(rows[0]), lineterminator='\n')
        writer.writeheader()
        writer.writerows(rows)
        text = out.getvalue()
    return text.encode('utf-8')


class TestValidationFillsBlanks(object):

    def test_valid_package_fills_and_records_blank_fields(
            self, camtrap_package):
        dataset = camtrap_package()
        fingerprint = compute_fingerprint(show(dataset['id']))
        report, pkg = validate(dataset['id'])
        assert report['status'] == 'success'
        # Writing the fields changed no data: no second validation is due.
        assert compute_fingerprint(pkg) == fingerprint
        assert pkg['rewi_states'] == ['TX']
        assert pkg['rewi_taxa'] == ['Canis latrans',
                                    'Odocoileus virginianus',
                                    'Sylvilagus floridanus']
        assert (pkg['temporal_start'], pkg['temporal_end']) == (
            '2024-03-01', '2024-04-12')
        assert pkg['rewi_facilities'] == ['SOL-TX-0042']
        assert sorted(derive.derived_fields(pkg)) == sorted(CAMTRAP_FIELDS)
        assert json.loads(pkg['rewi_derived_fields'])['rewi_states'] == [
            'TX']

    def test_failed_validation_fills_nothing(self, camtrap_package):
        dataset = camtrap_package(observations=broken_observations())
        report, pkg = validate(dataset['id'])
        assert report['status'] == 'failure'
        assert not pkg.get('rewi_states')
        assert not pkg.get('rewi_derived_fields')

    def test_owner_values_are_kept_with_notes(self, camtrap_package,
                                              make_dataset, editor_user):
        dataset = camtrap_package()
        edit(editor_user, dataset['id'], rewi_states=['NM'],
             temporal_start='2024-03-10')
        _report, pkg = validate(dataset['id'])
        assert pkg['rewi_states'] == ['NM']
        assert pkg['temporal_start'] == '2024-03-10'
        assert pkg['temporal_end'] == '2024-04-12'
        assert 'rewi_states' not in derive.derived_fields(pkg)
        notes = json.loads(pkg['rewi_derived_notes'])
        assert {'field': 'rewi_states', 'kind': 'also',
                'values': ['TX']} in notes
        assert {'field': 'temporal_start', 'kind': 'earlier',
                'values': ['2024-03-01']} in notes

    def test_untouched_values_refresh_and_edited_ones_stay(
            self, camtrap_package, editor_user, create_with_upload):
        dataset = camtrap_package()
        validate(dataset['id'])
        pkg = edit(editor_user, dataset['id'], rewi_taxa=['Coyote'])
        assert 'rewi_taxa' not in derive.derived_fields(pkg)

        # New deployments: a later start, the same taxa file.
        with open(os.path.join(CAMTRAP_EXAMPLE, 'deployments.csv'),
                  encoding='utf-8') as fh:
            text = fh.read().replace('2024-03-01T09:15', '2024-02-20T09:15')
        deployments = next(r for r in pkg['resources']
                           if r['name'] == 'deployments')
        helpers.call_action('resource_delete', id=deployments['id'])
        create_with_upload(
            text.encode('utf-8'), 'deployments.csv',
            package_id=dataset['id'], name='deployments',
            url='deployments.csv', format='CSV',
            validation_template='camtrap_dp_1_0_2/deployments')
        report, pkg = validate(dataset['id'])
        assert report['status'] == 'success'
        assert pkg['temporal_start'] == '2024-02-20'       # refreshed
        assert pkg['rewi_taxa'] == ['Coyote']               # the owner's
        assert 'temporal_start' in derive.derived_fields(pkg)

    def test_record_cannot_be_forged_through_the_api(self, camtrap_package,
                                                     editor_user):
        dataset = camtrap_package()
        validate(dataset['id'])
        before = show(dataset['id'])['rewi_derived_fields']
        pkg = edit(editor_user, dataset['id'], rewi_derived_fields='{}',
                   rewi_derived_notes='[]')
        assert pkg['rewi_derived_fields'] == before

    def test_solar_observational_without_the_warehouse(self, make_dataset,
                                             create_with_upload, enqueued):
        ptype = registry.get_type(SOLAR_OBS)
        dataset = make_dataset(SOLAR_OBS)
        for role in ptype.resources:
            create_with_upload(
                solar_bytes(role, eia=65511), role + '.csv',
                package_id=dataset['id'], name=role, url=role + '.csv',
                format='CSV', validation_template='{}/{}'.format(SOLAR_OBS,
                                                                 role))
        report, pkg = validate(dataset['id'])
        assert report['status'] == 'success', report['errors']
        assert pkg['rewi_states'] == ['CA']
        assert pkg['rewi_taxa'] == ['Gopherus agassizii']
        assert (pkg['temporal_start'], pkg['temporal_end']) == (
            '2023-03-02', '2023-03-02')
        # EIA-65511 is SOL-CA-0001's alias, but eiaPlantCode is
        # rewi:sensitive: the facility is suggested to the owner, not filled.
        assert not pkg.get('rewi_facilities')
        assert {'field': 'rewi_facilities', 'kind': 'suggested_facility',
                'values': ['SOL-CA-0001']} in json.loads(
                    pkg['rewi_derived_notes'])
        assert sorted(derive.derived_fields(pkg)) == sorted(
            f for f in CAMTRAP_FIELDS if f != 'rewi_facilities')


class TestMarkers(object):

    def _token(self, user):
        return {'Authorization': factories.APIToken(
            user=user['name'])['token']}

    def test_dataset_page_marks_derived_values(self, app, camtrap_package,
                                               editor_user):
        dataset = camtrap_package()
        validate(dataset['id'])
        edit(editor_user, dataset['id'], rewi_taxa=['Coyote'])
        body = app.get('/dataset/{}'.format(dataset['name'])).body
        for name in ('rewi_states', 'rewi_facilities', 'temporal_start'):
            assert 'data-testid="derived-{}"'.format(name) in body
        assert 'data-testid="derived-rewi_taxa"' not in body
        assert 'Filled from your data' in body

    def test_notes_are_shown_to_editors_only(self, app, camtrap_package,
                                             editor_user):
        dataset = camtrap_package()
        edit(editor_user, dataset['id'], rewi_states=['NM'])
        validate(dataset['id'])
        url = '/dataset/{}'.format(dataset['name'])
        body = app.get(url, headers=self._token(editor_user)).body
        assert 'data-testid="derived-notes"' in body
        assert 'Your data also covers TX.' in body
        body = app.get(url).body
        assert 'data-testid="derived-notes"' not in body
        assert 'Your data also covers' not in body

    def test_form_marks_derived_values(self, app, camtrap_package,
                                       editor_user):
        dataset = camtrap_package()
        validate(dataset['id'])
        edit(editor_user, dataset['id'], rewi_taxa=['Coyote'])
        body = app.get('/dataset/edit/{}'.format(dataset['name']),
                       headers=self._token(editor_user)).body
        assert 'id="field-rewi_states-derived"' in body
        assert 'id="field-temporal_end-derived"' in body
        assert 'id="field-rewi_taxa-derived"' not in body
        # The fields themselves still render.
        assert 'name="temporal_end"' in body
        assert 'Change it to use your own value' in body


class TestImportPrefill(object):

    def test_import_fills_blanks_at_once(self, make_dataset, enqueued,
                                         ckan_config, monkeypatch, tmpdir,
                                         editor):
        monkeypatch.setitem(ckan_config, 'ckan.storage_path', str(tmpdir))
        dataset = make_dataset('camtrap_dp_1_0_2', rewi_states=['NM'])
        result = helpers.call_action('rewi_package_import', editor,
                                     id=dataset['id'],
                                     upload=camtrap_zip('camtrap/'))
        assert result['filled'] == ['temporal_start', 'temporal_end',
                                    'rewi_facilities', 'rewi_taxa']
        pkg = show(dataset['id'])
        assert pkg['rewi_states'] == ['NM']
        assert pkg['rewi_facilities'] == ['SOL-TX-0042']
        assert 'rewi_taxa' in derive.derived_fields(pkg)
        assert {'field': 'rewi_states', 'kind': 'also', 'values': ['TX']} \
            in json.loads(pkg['rewi_derived_notes'])

    def test_solar_observational_zip(self, make_dataset, enqueued, ckan_config,
                           monkeypatch, tmpdir, editor):
        monkeypatch.setitem(ckan_config, 'ckan.storage_path', str(tmpdir))
        dataset = make_dataset(SOLAR_OBS)
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, 'w') as archive:
            for name in sorted(os.listdir(SOLAR_EXAMPLE)):
                if name.endswith('.csv'):
                    data = solar_bytes(name[:-4], eia=65511)
                else:
                    with open(os.path.join(SOLAR_EXAMPLE, name),
                              'rb') as fh:
                        data = fh.read()
                archive.writestr(name, data)
        buffer.seek(0)
        upload = FileStorage(stream=buffer, filename='solar_obs.zip',
                             content_type='application/zip')
        result = helpers.call_action('rewi_package_import', editor,
                                     id=dataset['id'], upload=upload)
        assert sorted(result['filled']) == sorted(
            f for f in CAMTRAP_FIELDS if f != 'rewi_facilities')
        assert not show(dataset['id']).get('rewi_facilities')
