# encoding: utf-8
"""Actions, data-package import, helpers and pages (pytest-ckan)."""
import io
import json
import zipfile

import pytest

pytest.importorskip('ckan.tests.factories')

import ckan.model as model  # noqa: E402
import ckan.plugins.toolkit as tk  # noqa: E402
from ckan.tests import factories, helpers  # noqa: E402
from werkzeug.datastructures import FileStorage  # noqa: E402

from ckanext.rewi_schemas import helpers as rewi_helpers  # noqa: E402
from ckanext.rewi_schemas import registry  # noqa: E402
from ckanext.rewi_schemas.packages import jobs  # noqa: E402
from ckanext.rewi_schemas.packages.fingerprint import (  # noqa: E402
    compute_fingerprint)

from .conftest import camtrap_zip, ckan_markers  # noqa: E402

pytestmark = ckan_markers()

WARNING = ('these files have not been checked against a REWI data-package '
           'schema. They are stored as files only and are not included in '
           'the Wildlife Evidence Warehouse.')


def _anon():
    return {'user': '', 'ignore_auth': False}


# -- actions -----------------------------------------------------------------

class TestTypeActions(object):

    def test_list_is_anonymous(self):
        assert helpers.call_auth('rewi_package_type_list', _anon())
        types = helpers.call_action('rewi_package_type_list', _anon())
        assert {t['key'] for t in types} == set(registry.REGISTRY)
        with_unvalidated = helpers.call_action(
            'rewi_package_type_list', _anon(), include_unvalidated=True)
        assert with_unvalidated[-1]['key'] == 'unvalidated'

    def test_show_is_anonymous_and_complete(self):
        assert helpers.call_auth('rewi_package_type_show', _anon(),
                                 id='camtrap_dp_1_0_2')
        result = helpers.call_action('rewi_package_type_show', _anon(),
                                     id='camtrap_dp_1_0_2')
        roles = {r['role']: r for r in result['resources']}
        assert set(roles) == {'deployments', 'media', 'observations'}
        assert roles['observations']['template_key'] == \
            'camtrap_dp_1_0_2/observations'
        assert roles['observations']['schema']['fields']
        assert 'Camtrap' in result['readme']

    def test_show_unknown_type(self):
        with pytest.raises(tk.ObjectNotFound):
            helpers.call_action('rewi_package_type_show', id='../x')


class TestValidationShow(object):

    def test_reports_pending_then_the_verdict(self, camtrap_package,
                                              validation_hook):
        dataset = camtrap_package()
        before = helpers.call_action('rewi_package_validation_show',
                                     id=dataset['id'])
        assert before['status'] == 'pending'
        assert before['validation'] is None

        jobs.validate_package(dataset['id'], before['current_fingerprint'])
        after = helpers.call_action('rewi_package_validation_show',
                                    id=dataset['name'], history=True)
        assert after['status'] == 'success'
        assert after['stale'] is False
        assert after['validation']['report']['status'] == 'success'
        assert len(after['history']) == 1

    def test_auth_follows_dataset_visibility(self, make_dataset, enqueued):
        private = make_dataset('camtrap_dp_1_0_2', private=True)
        with pytest.raises(tk.NotAuthorized):
            helpers.call_auth('rewi_package_validation_show', _anon(),
                              id=private['id'])

    def test_unvalidated_reports_unvalidated(self, make_dataset, enqueued):
        dataset = make_dataset('unvalidated')
        result = helpers.call_action('rewi_package_validation_show',
                                     id=dataset['id'])
        assert result['status'] == 'unvalidated'


# -- import (R32) ------------------------------------------------------------

class TestImport(object):

    def test_zip_import_creates_one_resource_per_descriptor_resource(
            self, make_dataset, enqueued, ckan_config, monkeypatch, tmpdir,
            editor):
        monkeypatch.setitem(ckan_config, 'ckan.storage_path', str(tmpdir))
        dataset = make_dataset('camtrap_dp_1_0_2')
        result = helpers.call_action('rewi_package_import', editor,
                                     id=dataset['id'],
                                     upload=camtrap_zip('camtrap/'))
        roles = sorted(r['role'] for r in result['resources'])
        assert roles == ['deployments', 'media', 'observations',
                         'supplementary']
        pkg = helpers.call_action('package_show', id=dataset['id'])
        by_name = {r['name']: r for r in pkg['resources']}
        assert by_name['observations']['validation_template'] == \
            'camtrap_dp_1_0_2/observations'
        assert by_name['observations']['url_type'] == 'upload'
        assert by_name['datapackage.json']['rewi_resource_role'] == \
            'supplementary'
        # Package validation was queued for the imported files.
        assert enqueued and enqueued[-1][1] == compute_fingerprint(pkg)

    def test_import_needs_package_update(self, make_dataset, enqueued):
        dataset = make_dataset('camtrap_dp_1_0_2')
        stranger = factories.User()
        with pytest.raises(tk.NotAuthorized):
            helpers.call_auth('rewi_package_import',
                              {'user': stranger['name']}, id=dataset['id'])

    def test_unknown_resources_become_supplementary(
            self, make_dataset, enqueued, ckan_config, monkeypatch, tmpdir,
            editor):
        monkeypatch.setitem(ckan_config, 'ckan.storage_path', str(tmpdir))
        dataset = make_dataset('camtrap_dp_1_0_2')
        descriptor = {'name': 'x', 'resources': [
            {'name': 'notes', 'path': 'https://example.org/notes.pdf',
             'format': 'pdf'},
            {'name': 'deployments',
             'path': 'https://example.org/deployments.csv'}]}
        upload = FileStorage(stream=io.BytesIO(json.dumps(
            descriptor).encode('utf-8')), filename='datapackage.json')
        result = helpers.call_action('rewi_package_import', editor,
                                     id=dataset['id'], upload=upload)
        assert {r['name']: r['role'] for r in result['resources']} == {
            'notes': 'supplementary', 'deployments': 'deployments',
            'datapackage.json': 'supplementary'}
        assert result['warnings']

    @pytest.mark.parametrize('path', ['../evil.csv', '/etc/passwd',
                                      'missing.csv'])
    def test_paths_outside_the_archive_are_rejected(self, make_dataset,
                                                    enqueued, path, editor):
        dataset = make_dataset('camtrap_dp_1_0_2')
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, 'w') as archive:
            archive.writestr('datapackage.json', json.dumps({
                'resources': [{'name': 'deployments', 'path': path}]}))
            archive.writestr('evil.csv', 'a\n1\n')
        buffer.seek(0)
        with pytest.raises(tk.ValidationError) as exc:
            helpers.call_action('rewi_package_import', editor,
                                id=dataset['id'],
                                upload=FileStorage(stream=buffer,
                                                   filename='p.zip'))
        assert 'upload' in exc.value.error_dict
        assert helpers.call_action(
            'package_show', id=dataset['id'])['resources'] == []

    def test_unvalidated_datasets_cannot_import(self, make_dataset,
                                                enqueued, editor):
        dataset = make_dataset('unvalidated')
        with pytest.raises(tk.ValidationError):
            helpers.call_action('rewi_package_import', editor,
                                id=dataset['id'], upload=camtrap_zip())


# -- helpers -----------------------------------------------------------------

class TestHelpers(object):

    def test_template_choices_follow_the_dataset_in_the_route(
            self, make_dataset, enqueued, test_request_context):
        dataset = make_dataset('rewi_movement_v1')
        url = '/dataset/{}/resource/new'.format(dataset['name'])
        with test_request_context(url):
            values = [c['value'] for c in
                      rewi_helpers.rewi_validation_template_choices({})]
        assert values == ['rewi_movement_v1/reference-data',
                          'rewi_movement_v1/gps', 'supplementary']

    def test_package_type_choices_end_with_unvalidated(self):
        choices = rewi_helpers.rewi_package_type_choices()
        assert choices[-1]['value'] == 'unvalidated'

    def test_state_label(self):
        label = rewi_helpers.rewi_validation_state_label
        assert label({'rewi_package_type': 'unvalidated'}) == 'Unvalidated'
        assert label({'rewi_package_type': 'camtrap_dp_1_0_2'}) == \
            'Validation pending'
        assert label({'rewi_package_type': 'camtrap_dp_1_0_2',
                      'rewi_package_validation_status': 'failure'}) == \
            'Failed package validation'
        assert label({}) == ''


# -- pages -------------------------------------------------------------------

class TestPages(object):

    def test_package_types_index(self, app):
        response = app.get('/package-types')
        assert response.status_code == 200
        assert 'Camera trap data package (Camtrap DP 1.0.2)' in response.body
        assert 'Other data' in response.body
        # the facility register is listed: false
        assert 'Facility register' not in response.body
        assert 'package-type-unlisted' not in response.body

    def test_package_types_index_shows_unlisted_to_sysadmins(self, app):
        sysadmin = factories.SysadminWithToken()
        response = app.get('/package-types',
                           headers={'Authorization': sysadmin['token']})
        assert 'Facility register' in response.body
        assert 'package-type-unlisted' in response.body

    def test_unlisted_type_page_is_still_reachable(self, app):
        assert app.get('/package-types/rewi_facility_v1').status_code == 200

    def test_package_type_page_renders_the_readme(self, app):
        response = app.get('/package-types/camtrap_dp_1_0_2')
        assert response.status_code == 200
        assert 'package-type-readme' in response.body
        assert 'observations' in response.body

    def test_unknown_type_page_is_404(self, app):
        assert app.get('/package-types/nope').status_code == 404
        assert app.get(
            '/package-types/camtrap_dp_1_0_2/schemas/..%2Fx.json'
        ).status_code == 404

    def test_schema_and_example_downloads(self, app):
        response = app.get(
            '/package-types/camtrap_dp_1_0_2/schemas/observations.json')
        assert json.loads(response.body)['fields'][0]['name'] == \
            'observationID'
        response = app.get('/package-types/camtrap_dp_1_0_2/example.zip')
        names = zipfile.ZipFile(io.BytesIO(response.data)).namelist()
        assert {'datapackage.json', 'deployments.csv', 'media.csv',
                'observations.csv'} <= set(names)

    def test_workbook_downloads(self, app):
        page = app.get('/package-types/rewi_solar_observational_1_0_0')
        assert 'package-type-workbook' in page.body
        assert 'Data-entry template (.xlsx)' in page.body
        response = app.get('/package-types/rewi_solar_observational_1_0_0/workbooks/'
                           'rewi-solar-observational-template.xlsx')
        assert response.status_code == 200
        assert response.headers['Content-Type'].startswith(
            'application/vnd.openxmlformats-officedocument.spreadsheetml')
        assert 'Start here' in zipfile.ZipFile(
            io.BytesIO(response.data)).read('xl/workbook.xml').decode()
        for bad in ('nope.xlsx', '..%2FSHA256SUMS', 'SHA256SUMS'):
            assert app.get('/package-types/rewi_solar_observational_1_0_0/workbooks/'
                           + bad).status_code == 404

    def test_type_without_workbooks_shows_none(self, app):
        page = app.get('/package-types/camtrap_dp_1_0_2')
        assert 'package-type-workbook"' not in page.body

    def test_unvalidated_dataset_page_shows_the_warning(
            self, app, make_dataset, enqueued):
        dataset = make_dataset('unvalidated')
        response = app.get('/dataset/{}'.format(dataset['name']))
        assert response.status_code == 200
        assert 'Unvalidated data:' in response.body
        assert WARNING in response.body

    def test_harvested_variant(self, app, make_dataset, enqueued):
        dataset = make_dataset(
            'unvalidated', rewi_unvalidated_ack='',
            rewi_harvest_source='https://data.example.gov/data.json')
        response = app.get('/dataset/{}'.format(dataset['name']))
        assert 'Harvested from' in response.body
        assert 'https://data.example.gov/data.json' in response.body

    def test_resource_page_shows_the_warning(self, app, make_dataset,
                                             enqueued):
        dataset = make_dataset('unvalidated')
        res = helpers.call_action('resource_create', package_id=dataset['id'],
                                  url='http://example.com/report.pdf',
                                  format='PDF')
        response = app.get('/dataset/{}/resource/{}'.format(
            dataset['name'], res['id']))
        assert response.status_code == 200
        assert WARNING in response.body

    def test_typed_dataset_page_has_no_warning(self, app, make_dataset,
                                               enqueued):
        dataset = make_dataset('camtrap_dp_1_0_2')
        response = app.get('/dataset/{}'.format(dataset['name']))
        assert WARNING not in response.body
        assert 'package-validation' in response.body

    @pytest.mark.usefixtures('clean_index')
    def test_search_card_shows_the_compact_warning(self, app, make_dataset,
                                                   enqueued):
        make_dataset('unvalidated', title='Unvalidated thing')
        response = app.get('/dataset/')
        assert 'Unvalidated thing' in response.body
        assert 'rewi-unvalidated-warning--compact' in response.body

    @pytest.mark.usefixtures('clean_index')
    def test_index_keys_support_facets(self, make_dataset, enqueued):
        make_dataset('unvalidated')
        make_dataset('camtrap_dp_1_0_2')
        result = helpers.call_action('package_search', **{
            'facet.field': json.dumps(['rewi_package_type',
                                       'rewi_package_validation_status'])})
        facets = result['facets']
        assert facets['rewi_package_validation_status'] == {
            'unvalidated': 1, 'pending': 1}
        assert facets['rewi_package_type'] == {
            'unvalidated': 1, 'camtrap_dp_1_0_2': 1}

    def test_resource_form_offers_only_the_dataset_roles(
            self, app, make_dataset, enqueued):
        sysadmin = factories.SysadminWithToken()
        dataset = make_dataset('rewi_operations_v1')
        response = app.get(
            '/dataset/{}/resource/new'.format(dataset['name']),
            headers={'Authorization': sysadmin['token']})
        assert response.status_code == 200
        assert 'value="rewi_operations_v1/schedule"' in response.body
        assert 'camtrap_dp_1_0_2/' not in response.body
        assert 'data-module="rewi-template-filter"' in response.body
        # What the JS needs to pre-select a role from the file name, and
        # the live status line it reports that in.
        assert 'data-role="schedule"' in response.body
        assert 'aria-describedby="field-validation_template-auto"' in \
            response.body
        assert 'id="field-validation_template-auto"' in response.body

    def test_dataset_form_has_no_visibility_select(self, app, org):
        sysadmin = factories.SysadminWithToken()
        response = app.get('/dataset/new',
                           headers={'Authorization': sysadmin['token']})
        assert response.status_code == 200
        assert 'id="field-private"' not in response.body
        assert 'rewi-package-type' in response.body
        assert 'id="field-rewi_unvalidated_ack"' in response.body


@pytest.mark.usefixtures('with_plugins', 'packages_db')
def test_migration_creates_the_history_table_and_index():
    import sqlalchemy as sa
    inspector = sa.inspect(model.Session.get_bind())
    assert inspector.has_table('rewi_package_validation')
    columns = {c['name'] for c in inspector.get_columns(
        'rewi_package_validation')}
    assert columns == {'id', 'package_id', 'fingerprint', 'package_type',
                       'type_version', 'status', 'report', 'activity_id',
                       'created'}
    indexes = {i['name'] for i in inspector.get_indexes(
        'rewi_package_validation')}
    assert 'rewi_package_validation_package_created_idx' in indexes


class TestResourceValidationShow(object):
    """The fork records a passed *sync* validation with report NULL; the
    chained resource_validation_show must return it, not fail."""

    def _record(self, resource_id, report):
        from ckanext.validation.validation_status_helper import (
            StatusTypes, ValidationStatusHelper)
        vsh = ValidationStatusHelper()
        record = vsh.createValidationJob(model.Session, resource_id)
        vsh.updateValidationJobStatus(
            session=model.Session, resource_id=resource_id,
            status=StatusTypes.success, report=report,
            validationRecord=record)

    def test_null_report_is_an_empty_dict(self, make_dataset, enqueued):
        dataset = make_dataset('unvalidated')
        res = helpers.call_action('resource_create', package_id=dataset['id'],
                                  url='http://example.com/a.pdf',
                                  format='PDF')
        self._record(res['id'], None)
        result = helpers.call_action('resource_validation_show',
                                     resource_id=res['id'])
        assert result['status'] == 'success'
        assert result['report'] == {}
        assert result['resource_id'] == res['id']
        assert result['finished']

    def test_stored_report_goes_through_the_original(self, make_dataset,
                                                     enqueued):
        dataset = make_dataset('unvalidated')
        res = helpers.call_action('resource_create', package_id=dataset['id'],
                                  url='http://example.com/a.pdf',
                                  format='PDF')
        self._record(res['id'], json.dumps({'valid': True, 'tasks': []}))
        result = helpers.call_action('resource_validation_show',
                                     resource_id=res['id'])
        assert result['report'] == {'valid': True, 'tasks': []}

    def test_missing_record_is_not_found(self, make_dataset, enqueued):
        dataset = make_dataset('unvalidated')
        res = helpers.call_action('resource_create', package_id=dataset['id'],
                                  url='http://example.com/a.pdf',
                                  format='PDF')
        # Unvalidated datasets are never validated (can_validate False), so
        # there is no row and the original's ObjectNotFound comes through.
        with pytest.raises(tk.ObjectNotFound):
            helpers.call_action('resource_validation_show',
                                resource_id=res['id'])
