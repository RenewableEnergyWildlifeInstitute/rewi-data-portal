# encoding: utf-8
"""RewiSchemasPlugin hooks and validators against a real CKAN (pytest-ckan).

Run inside the ckan-dev image: ``pytest --ckan-ini=test.ini
ckanext/rewi_schemas/tests/packages``.
"""
import io
import json

import pytest

pytest.importorskip('ckan.tests.factories')

import ckan.model as model  # noqa: E402
import ckan.plugins as plugins  # noqa: E402
import ckan.plugins.toolkit as tk  # noqa: E402
from ckan.tests import helpers  # noqa: E402
from werkzeug.datastructures import FileStorage  # noqa: E402

from ckanext.rewi_schemas import registry  # noqa: E402
from ckanext.rewi_schemas.packages import jobs  # noqa: E402
from ckanext.rewi_schemas.packages.fingerprint import (  # noqa: E402
    compute_fingerprint)

from .conftest import ckan_markers, example_bytes  # noqa: E402

pytestmark = ckan_markers()

SCHEDULE = 'rewi_operations_v1/schedule'
SCHEMA_JSON = json.dumps({'fields': [{'name': 'a', 'type': 'string'}]})


def _plugin():
    return plugins.get_plugin('rewi_schemas')


def _resource(package_id, **kwargs):
    data = {'package_id': package_id, 'url': 'http://example.com/data.csv',
            'name': 'file'}
    data.update(kwargs)
    return helpers.call_action('resource_create', **data)


def _show(package_id):
    return helpers.call_action('package_show', id=package_id)


def _patch(context=None, **data):
    """package_patch, then package_show: the ckanext-validation fork's
    chained package_patch (ea14c1cbab50) drops the return value."""
    if context is None:
        helpers.call_action('package_patch', **data)
    else:
        tk.get_action('package_patch')(context, data)
    return _show(data['id'])


def _stored_resource(resource_id):
    res = model.Resource.get(resource_id)
    return dict(res.extras or {}, url=res.url, format=res.format)


# -- the original _apply_template contract -----------------------------------

class TestTemplateKeys(object):

    def test_absent_key_leaves_schema_alone(self, make_dataset, enqueued):
        dataset = make_dataset('rewi_operations_v1')
        res = _resource(dataset['id'], schema=SCHEMA_JSON)
        assert res['schema'] == json.loads(SCHEMA_JSON)
        assert 'validation_template' not in res or \
            not res['validation_template']

    def test_empty_key_clears_schema_and_marks_supplementary(
            self, make_dataset, enqueued):
        dataset = make_dataset('rewi_operations_v1')
        res = _resource(dataset['id'], schema=SCHEMA_JSON,
                        validation_template='')
        assert not res.get('schema')
        assert res['rewi_resource_role'] == 'supplementary'

    def test_unknown_key_raises_validation_error(self, make_dataset,
                                                 enqueued):
        dataset = make_dataset('rewi_operations_v1')
        with pytest.raises(tk.ValidationError) as exc:
            _resource(dataset['id'], validation_template='nope')
        assert 'validation_template' in exc.value.error_dict

    @pytest.mark.parametrize('key', ['../x', '../../setup',
                                     'rewi_operations_v1/../registry',
                                     '/etc/passwd'])
    def test_traversal_key_is_rejected(self, make_dataset, enqueued, key):
        dataset = make_dataset('rewi_operations_v1')
        with pytest.raises(tk.ValidationError) as exc:
            _resource(dataset['id'], validation_template=key)
        assert 'validation_template' in exc.value.error_dict

    def test_valid_key_sets_schema_and_role(self, make_dataset, enqueued):
        dataset = make_dataset('rewi_operations_v1')
        res = _resource(dataset['id'], validation_template=SCHEDULE)
        _ptype, _role, text = registry.resolve_template(SCHEDULE)
        assert res['schema'] == json.loads(text)
        assert res['rewi_resource_role'] == 'schedule'
        assert res['validation_template'] == SCHEDULE

    def test_bare_stem_is_rejected(self, make_dataset, enqueued):
        # The flat starter templates (legacy_table_v1) were removed; a key
        # without a type is now just unknown.
        dataset = make_dataset('rewi_operations_v1')
        with pytest.raises(tk.ValidationError) as exc:
            _resource(dataset['id'], validation_template='site_metadata_v1')
        assert 'validation_template' in exc.value.error_dict

    def test_role_of_another_type_is_rejected(self, make_dataset, enqueued):
        dataset = make_dataset('rewi_operations_v1')
        with pytest.raises(tk.ValidationError) as exc:
            _resource(dataset['id'],
                      validation_template='camtrap_dp_1_0_2/media')
        assert 'validation_template' in exc.value.error_dict

    def test_format_must_match_the_role(self, make_dataset, enqueued):
        dataset = make_dataset('camtrap_dp_1_0_2')
        with pytest.raises(tk.ValidationError) as exc:
            _resource(dataset['id'], format='XLSX',
                      validation_template='camtrap_dp_1_0_2/media')
        assert 'format' in exc.value.error_dict

    def test_update_without_key_keeps_the_resolved_schema(
            self, make_dataset, enqueued):
        dataset = make_dataset('rewi_operations_v1')
        res = _resource(dataset['id'], validation_template=SCHEDULE)
        patched = helpers.call_action('resource_patch', id=res['id'],
                                      description='metadata only')
        assert patched['schema'] == res['schema']
        assert patched['rewi_resource_role'] == 'schedule'


# -- role from the file name (registry.default_role) ------------------------

class TestRoleFromFileName(object):
    """resource_create sent without validation_template takes the role its
    file name names; anything explicit or unclear is left alone."""

    TYPE = 'rewi_observational_1_0_0'

    def _dataset(self, make_dataset):
        return make_dataset(self.TYPE, rewi_access_tier='meta_only')

    def test_url_names_the_role(self, make_dataset, enqueued):
        dataset = self._dataset(make_dataset)
        res = _resource(dataset['id'], url='http://example.com/Surveys.csv')
        assert res['validation_template'] == self.TYPE + '/surveys'
        assert res['rewi_resource_role'] == 'surveys'
        assert res['schema']

    def test_name_is_used_when_the_url_names_nothing(self, make_dataset,
                                                     enqueued):
        dataset = self._dataset(make_dataset)
        res = _resource(dataset['id'], url='http://example.com/export.csv',
                        name='Site facilities 2025')
        assert res['rewi_resource_role'] == 'site_facilities'

    def test_upload_without_url_uses_the_file_name(
            self, make_dataset, create_with_upload, enqueued):
        dataset = self._dataset(make_dataset)
        res = create_with_upload(
            _plot_example('taxa'), 'taxa_2025.csv',
            package_id=dataset['id'], format='CSV')
        assert res['rewi_resource_role'] == 'taxa'

    def test_explicit_role_is_kept(self, make_dataset, enqueued):
        dataset = self._dataset(make_dataset)
        res = _resource(dataset['id'], url='http://example.com/surveys.csv',
                        validation_template=self.TYPE + '/observations')
        assert res['rewi_resource_role'] == 'observations'

    def test_explicit_empty_role_stays_supplementary(self, make_dataset,
                                                     enqueued):
        dataset = self._dataset(make_dataset)
        res = _resource(dataset['id'], url='http://example.com/surveys.csv',
                        validation_template='')
        assert res['rewi_resource_role'] == 'supplementary'

    @pytest.mark.parametrize('url, fmt', [
        ('http://example.com/sites_and_surveys.csv', 'CSV'),  # ambiguous
        ('http://example.com/data.csv', 'CSV'),               # no match
        ('http://example.com/surveys.pdf', ''),               # wrong format
        ('http://example.com/surveys.csv', 'PDF'),
    ])
    def test_unclear_files_get_no_role(self, make_dataset, enqueued, url,
                                       fmt):
        dataset = self._dataset(make_dataset)
        res = _resource(dataset['id'], url=url, format=fmt, name='file')
        assert not res.get('rewi_resource_role')
        assert not res.get('schema')

    def test_supplied_schema_is_left_alone(self, make_dataset, enqueued):
        dataset = make_dataset('rewi_operations_v1')
        res = _resource(dataset['id'], url='http://example.com/schedule.csv',
                        schema=SCHEMA_JSON)
        assert res['schema'] == json.loads(SCHEMA_JSON)
        assert not res.get('rewi_resource_role')

    def test_unvalidated_datasets_still_get_blobs(self, make_dataset,
                                                  enqueued):
        dataset = make_dataset('unvalidated')
        res = _resource(dataset['id'], url='http://example.com/surveys.csv')
        assert res['rewi_resource_role'] == 'blob'
        assert not res.get('schema')

    def test_update_does_not_default(self, make_dataset, enqueued):
        dataset = self._dataset(make_dataset)
        res = _resource(dataset['id'], url='http://example.com/data.csv')
        patched = helpers.call_action(
            'resource_patch', id=res['id'],
            url='http://example.com/surveys.csv')
        assert not patched.get('rewi_resource_role')


# -- unvalidated data (R8-R10) -----------------------------------------------

class TestUnvalidated(object):

    def test_ack_is_required(self, make_dataset, enqueued):
        with pytest.raises(tk.ValidationError) as exc:
            make_dataset('unvalidated', rewi_unvalidated_ack='')
        assert 'rewi_unvalidated_ack' in exc.value.error_dict

    def test_unticked_ack_is_rejected(self, make_dataset, enqueued):
        with pytest.raises(tk.ValidationError) as exc:
            make_dataset('unvalidated', rewi_unvalidated_ack='false')
        assert 'rewi_unvalidated_ack' in exc.value.error_dict

    def test_ticked_ack_is_stored(self, make_dataset, enqueued):
        dataset = make_dataset('unvalidated')
        assert dataset['rewi_unvalidated_ack'] is True
        assert dataset['rewi_package_validation_status'] == 'unvalidated'

    def test_harvested_records_skip_the_ack(self, make_dataset, enqueued):
        dataset = make_dataset(
            'unvalidated', rewi_unvalidated_ack='',
            rewi_harvest_source='https://data.example.gov/data.json')
        assert dataset['rewi_package_type'] == 'unvalidated'

    def test_ack_not_needed_for_typed_datasets(self, make_dataset, enqueued):
        dataset = make_dataset('rewi_operations_v1')
        assert dataset['rewi_unvalidated_ack'] is False

    def test_resources_are_blobs_whatever_the_client_sends(
            self, make_dataset, enqueued):
        dataset = make_dataset('unvalidated')
        res = _resource(dataset['id'], format='CSV', schema=SCHEMA_JSON,
                        validation_template='camtrap_dp_1_0_2/deployments')
        assert not res.get('schema')
        assert res['rewi_resource_role'] == 'blob'
        assert not res.get('validation_template')

    def test_unvalidated_datasets_never_enqueue_package_validation(
            self, make_dataset, enqueued):
        dataset = make_dataset('unvalidated')
        _resource(dataset['id'], format='PDF')
        assert enqueued == []

    def test_can_upload_is_false_for_unvalidated_and_supplementary(
            self, make_dataset, enqueued):
        unvalidated = make_dataset('unvalidated')
        blob = _resource(unvalidated['id'], format='CSV')
        typed = make_dataset('camtrap_dp_1_0_2')
        supplementary = _resource(typed['id'], format='PDF',
                                  validation_template='supplementary')
        data = _resource(typed['id'], format='CSV',
                         validation_template='camtrap_dp_1_0_2/deployments')
        plugin = _plugin()
        assert plugin.can_upload(blob['id']) is False
        assert plugin.can_upload(supplementary['id']) is False
        assert plugin.can_upload(data['id']) is True

    def test_can_validate_is_false_for_unvalidated_and_supplementary(
            self, make_dataset, enqueued):
        plugin = _plugin()
        unvalidated = make_dataset('unvalidated')
        typed = make_dataset('camtrap_dp_1_0_2')
        assert plugin.can_validate({}, {'package_id': unvalidated['id'],
                                        'format': 'CSV'}) is False
        assert plugin.can_validate({}, {
            'package_id': typed['id'], 'format': 'CSV',
            'rewi_resource_role': 'supplementary'}) is False
        assert plugin.can_validate({}, {
            'package_id': typed['id'], 'format': 'CSV',
            'rewi_resource_role': 'deployments'}) is True
        assert plugin.can_validate({'rewi_internal': True}, {
            'package_id': typed['id'], 'format': 'CSV',
            'rewi_resource_role': 'deployments'}) is False

    def test_index_status_is_unvalidated(self, make_dataset, enqueued):
        dataset = make_dataset('unvalidated')
        indexed = _plugin().before_dataset_index(dict(dataset))
        assert indexed['rewi_package_type'] == 'unvalidated'
        assert indexed['rewi_package_validation_status'] == 'unvalidated'


# -- the type lock -----------------------------------------------------------

class TestTypeLock(object):

    def test_type_change_rejected_while_data_files_exist(
            self, make_dataset, enqueued):
        dataset = make_dataset('camtrap_dp_1_0_2')
        _resource(dataset['id'],
                  validation_template='camtrap_dp_1_0_2/deployments')
        with pytest.raises(tk.ValidationError) as exc:
            helpers.call_action('package_patch', id=dataset['id'],
                                rewi_package_type='rewi_operations_v1')
        assert 'rewi_package_type' in exc.value.error_dict

    def test_type_change_rejected_to_unvalidated_too(self, make_dataset,
                                                     enqueued):
        dataset = make_dataset('camtrap_dp_1_0_2')
        _resource(dataset['id'],
                  validation_template='camtrap_dp_1_0_2/deployments')
        with pytest.raises(tk.ValidationError):
            helpers.call_action('package_patch', id=dataset['id'],
                                rewi_package_type='unvalidated',
                                rewi_unvalidated_ack='true')

    def test_supplementary_files_do_not_block(self, make_dataset, enqueued):
        dataset = make_dataset('camtrap_dp_1_0_2')
        _resource(dataset['id'], format='PDF',
                  validation_template='supplementary')
        patched = _patch(id=dataset['id'], rewi_package_type='rewi_operations_v1')
        assert patched['rewi_package_type'] == 'rewi_operations_v1'

    def test_empty_dataset_can_change_type(self, make_dataset, enqueued):
        dataset = make_dataset('camtrap_dp_1_0_2')
        patched = _patch(id=dataset['id'],
                         rewi_package_type='rewi_movement_v1')
        assert patched['rewi_package_type'] == 'rewi_movement_v1'

    def test_same_type_is_not_a_change(self, make_dataset, enqueued):
        dataset = make_dataset('camtrap_dp_1_0_2')
        _resource(dataset['id'],
                  validation_template='camtrap_dp_1_0_2/deployments')
        helpers.call_action('package_patch', id=dataset['id'],
                            rewi_package_type='camtrap_dp_1_0_2',
                            notes='edited')

    def test_unknown_type_is_rejected(self, make_dataset, enqueued):
        with pytest.raises(tk.ValidationError) as exc:
            make_dataset('not_a_type')
        assert 'rewi_package_type' in exc.value.error_dict


# -- pipeline-owned fields ---------------------------------------------------

class TestPipelineFields(object):

    def test_users_cannot_forge_a_verdict(self, make_dataset, enqueued):
        dataset = make_dataset('camtrap_dp_1_0_2')
        patched = _patch(
            id=dataset['id'],
            rewi_package_validation_status='success',
            rewi_package_validated_at='2020-01-01T00:00:00',
            rewi_warehouse_load_id='42')
        assert patched['rewi_package_validation_status'] == 'pending'
        assert not patched.get('rewi_package_validated_at')
        assert not patched.get('rewi_warehouse_load_id')

    def test_internal_context_writes_a_verdict(self, make_dataset,
                                               enqueued):
        dataset = make_dataset('camtrap_dp_1_0_2')
        patched = _patch(jobs.internal_context(), **{
            'id': dataset['id'],
            'rewi_package_validation_status': 'failure',
            'rewi_package_validated_at': '2026-10-14T12:00:00'})
        assert patched['rewi_package_validation_status'] == 'failure'
        # ... and a later user edit keeps it.
        patched = _patch(id=dataset['id'], notes='typo fixed')
        assert patched['rewi_package_validation_status'] == 'failure'
        assert patched['rewi_package_validated_at'] == '2026-10-14T12:00:00'

    def test_facility_codes_are_normalised(self, make_dataset, enqueued):
        dataset = make_dataset('camtrap_dp_1_0_2',
                               rewi_facilities=[' sol-tx-0042', 'SOL-TX-0042',
                                                'WND-OK-7'])
        assert dataset['rewi_facilities'] == ['SOL-TX-0042', 'WND-OK-7']
        with pytest.raises(tk.ValidationError):
            make_dataset('camtrap_dp_1_0_2', rewi_facilities=['bad code!'])


# -- sync/async switch (R11) -------------------------------------------------

def _upload(size):
    return FileStorage(stream=io.BytesIO(b'x' * size), filename='f.csv')


class TestValidationMode(object):

    def test_type_threshold(self, make_dataset, enqueued):
        dataset = make_dataset('camtrap_dp_1_0_2')
        limit = registry.REGISTRY['camtrap_dp_1_0_2'].sync_validation_max_bytes
        plugin = _plugin()
        assert plugin.set_create_mode(
            {}, {'package_id': dataset['id'], 'size': limit}, 'async') == \
            'sync'
        assert plugin.set_create_mode(
            {}, {'package_id': dataset['id'], 'size': limit + 1}, 'sync') == \
            'async'
        assert plugin.set_update_mode(
            {}, {'package_id': dataset['id'], 'size': limit + 1}, 'sync') == \
            'async'

    @pytest.mark.ckan_config('rewi.validation.sync_max_bytes', '100')
    def test_config_fallback_threshold_and_upload_objects(
            self, make_dataset, enqueued, monkeypatch):
        dataset = make_dataset('camtrap_dp_1_0_2')
        ptype = registry.REGISTRY['camtrap_dp_1_0_2']
        monkeypatch.setattr(ptype, 'sync_validation_max_bytes', None)
        plugin = _plugin()
        resource = {'package_id': dataset['id']}
        assert plugin.set_create_mode(
            {}, dict(resource, upload=_upload(100)), 'async') == 'sync'
        assert plugin.set_create_mode(
            {}, dict(resource, upload=_upload(101)), 'sync') == 'async'

    def test_unknown_size_and_imports_are_async(self, make_dataset,
                                                enqueued):
        dataset = make_dataset('camtrap_dp_1_0_2')
        plugin = _plugin()
        assert plugin.set_create_mode(
            {}, {'package_id': dataset['id'],
                 'url': 'http://example.com/x.csv'}, 'sync') == 'async'
        assert plugin.set_create_mode(
            {'rewi_import': True},
            {'package_id': dataset['id'], 'size': 10}, 'sync') == 'async'

    def test_upload_stream_is_not_consumed(self, make_dataset, enqueued):
        dataset = make_dataset('camtrap_dp_1_0_2')
        upload = _upload(10)
        upload.stream.seek(3)
        _plugin().set_create_mode({}, {'package_id': dataset['id'],
                                       'upload': upload}, 'async')
        assert upload.stream.tell() == 3

    def test_small_bad_file_fails_synchronously(self, make_dataset,
                                                create_with_upload,
                                                enqueued):
        """The 'see sync errors for a bad small CSV' check (R11)."""
        dataset = make_dataset('camtrap_dp_1_0_2')
        with pytest.raises(tk.ValidationError) as exc:
            create_with_upload(
                b'deploymentID,latitude\nd1,not-a-number\n', 'bad.csv',
                package_id=dataset['id'], url='bad.csv', format='CSV',
                validation_template='camtrap_dp_1_0_2/deployments')
        assert 'validation' in exc.value.error_dict


# -- the resource form's upload: dataset name, no format ---------------------

DEPLOYMENTS = 'camtrap_dp_1_0_2/deployments'
BAD_DEPLOYMENTS = b'deploymentID,latitude\nd1,not-a-number\n'


def _stored_bytes(resource):
    from ckan.lib import uploader
    path = uploader.get_resource_uploader(resource).get_path(resource['id'])
    with open(path, 'rb') as fh:
        return fh.read()


@pytest.mark.parametrize('filename,expected', [
    ('sites.csv', 'CSV'),
    ('SITES.CSV', 'CSV'),
    ('book.xlsx', 'XLSX'),
    ('book.xls', 'XLS'),
    ('notes', None),
    ('data.nosuchformat', None),
])
def test_guess_format(filename, expected):
    from ckanext.rewi_schemas.plugin import guess_format
    assert guess_format(filename) == expected


class TestFormUpload(object):
    """"Add data" posts to /dataset/<name>/resource/new, so ``package_id``
    is the dataset's name, and Format is often left blank. The file must
    still be validated itself, before it is stored: before the fix the
    fork's after_dataset_update hook missed its lock (taken under the
    name) and validated the not yet written stored path, "No such file
    or directory", leaving a resource without a file."""

    def test_valid_file_is_validated_and_stored(
            self, make_dataset, create_with_upload, enqueued):
        dataset = make_dataset('camtrap_dp_1_0_2')
        data = example_bytes('deployments.csv')
        resource = create_with_upload(
            data, 'deployments.csv', package_id=dataset['name'],
            url='deployments.csv', format='',
            validation_template=DEPLOYMENTS)
        assert resource['package_id'] == dataset['id']
        assert resource['format'] == 'CSV'
        assert resource['validation_status'] == 'success'
        assert _stored_bytes(resource) == data

    def test_bad_file_reports_its_own_errors(
            self, make_dataset, create_with_upload, enqueued):
        dataset = make_dataset('camtrap_dp_1_0_2')
        with pytest.raises(tk.ValidationError) as exc:
            create_with_upload(
                BAD_DEPLOYMENTS, 'deployments.csv',
                package_id=dataset['name'], url='deployments.csv',
                format='', validation_template=DEPLOYMENTS)
        report = str(exc.value.error_dict['validation'])
        assert 'scheme-error' not in report
        assert 'not-a-number' in report
        assert _show(dataset['id'])['resources'] == []

    def test_replacement_file_is_validated_and_stored(
            self, make_dataset, create_with_upload, enqueued):
        dataset = make_dataset('camtrap_dp_1_0_2')
        first = create_with_upload(
            example_bytes('deployments.csv'), 'deployments.csv',
            package_id=dataset['id'], url='deployments.csv', format='CSV',
            validation_template=DEPLOYMENTS)
        with pytest.raises(tk.ValidationError) as exc:
            create_with_upload(
                BAD_DEPLOYMENTS, 'deployments.csv', action='resource_update',
                id=first['id'], package_id=dataset['name'],
                url='deployments.csv', format='',
                validation_template=DEPLOYMENTS)
        assert 'not-a-number' in str(exc.value.error_dict['validation'])

        lines = example_bytes('deployments.csv').splitlines(keepends=True)
        shorter = b''.join(lines[:2])
        updated = create_with_upload(
            shorter, 'deployments.csv', action='resource_update',
            id=first['id'], package_id=dataset['name'],
            url='deployments.csv', format='',
            validation_template=DEPLOYMENTS)
        assert updated['validation_status'] == 'success'
        assert _stored_bytes(updated) == shorter



@pytest.mark.ckan_config('WTF_CSRF_ENABLED', 'false')
class TestFormErrorMessages(object):
    """A rejected upload is explained in plain language on the form, not
    printed as the frictionless report (scheming's errors snippet shadows
    ckanext-validation's own, so the report used to show as a raw dict)."""

    def _post(self, app, dataset, editor_user, data):
        return app.post(
            '/dataset/{}/resource/new'.format(dataset['name']),
            data={'url': 'deployments.csv', 'name': 'deployments.csv',
                  'format': '', 'validation_template': DEPLOYMENTS,
                  'save': 'again', 'id': '',
                  'upload': (io.BytesIO(data), 'deployments.csv')},
            extra_environ={'REMOTE_USER': editor_user['name']},
            status=200)

    def test_value_problems(self, app, make_dataset, editor_user, enqueued):
        dataset = make_dataset('camtrap_dp_1_0_2')
        lines = example_bytes('deployments.csv').decode('utf-8').splitlines()
        header = lines[0].split(',')
        cells = lines[1].split(',')
        cells[header.index('latitude')] = '931.4'
        bad = '\n'.join([lines[0], ','.join(cells)]) + '\n'
        body = self._post(app, dataset, editor_user, bad.encode('utf-8')).body
        assert 'data-testid="validation-problems"' in body
        assert 'latitude must be at most 90' in body
        assert 'Found &#34;931.4&#34; (row 2)' in body
        assert "&#39;valid&#39;: False" not in body
        assert 'constraint-error' not in body
        assert _show(dataset['id'])['resources'] == []

    def test_heading_problems(self, app, make_dataset, editor_user, enqueued):
        dataset = make_dataset('camtrap_dp_1_0_2')
        body = self._post(app, dataset, editor_user, BAD_DEPLOYMENTS).body
        assert 'data-testid="validation-header-problems"' in body
        assert 'The heading row must be, in this order: deploymentID' in body
        assert "&#39;valid&#39;: False" not in body


# -- enqueueing and the fingerprint ------------------------------------------

class TestEnqueue(object):

    def test_new_empty_dataset_is_not_validated(self, make_dataset,
                                                enqueued):
        make_dataset('camtrap_dp_1_0_2')
        assert enqueued == []

    def test_first_data_file_enqueues_once(self, make_dataset, enqueued):
        dataset = make_dataset('camtrap_dp_1_0_2')
        _resource(dataset['id'],
                  validation_template='camtrap_dp_1_0_2/deployments')
        fingerprint = compute_fingerprint(_show(dataset['id']))
        assert enqueued == [(dataset['id'], fingerprint)]

    def test_job_id_and_queue(self, make_dataset, enqueued):
        assert jobs.job_id_for('abc') == 'rewi-validate-abc'
        assert jobs.QUEUE == 'evidence'

    def test_metadata_only_patch_keeps_the_fingerprint_and_does_not_enqueue(
            self, camtrap_package, enqueued, validation_hook):
        dataset = camtrap_package()
        before = compute_fingerprint(_show(dataset['id']))
        jobs.validate_package(dataset['id'], before)
        del enqueued[:]

        helpers.call_action('package_patch', id=dataset['id'],
                            notes='A better description', title='Renamed')
        res = _show(dataset['id'])['resources'][0]
        helpers.call_action('resource_patch', id=res['id'],
                            description='Clarified column meanings')

        after = compute_fingerprint(_show(dataset['id']))
        assert after == before
        assert enqueued == []

    def test_real_enqueue_uses_the_evidence_queue(self, make_dataset,
                                                  clean_queues):
        from ckan.lib import jobs as ckan_jobs
        dataset = make_dataset('camtrap_dp_1_0_2')
        jobs.enqueue_validation(dataset['id'], 'a' * 40)
        jobs.enqueue_validation(dataset['id'], 'b' * 40)
        queued = ckan_jobs.get_queue('evidence').jobs
        # The second replaced the first (debounce).
        assert [job.id for job in queued] == [
            'rewi-validate-' + dataset['id']]
        assert list(queued[0].args) == [dataset['id'], 'b' * 40]


# -- the package validation job ----------------------------------------------

class TestValidatePackage(object):

    def test_example_package_succeeds(self, camtrap_package,
                                      validation_hook):
        from ckanext.rewi_schemas.packages import model as pv_model
        dataset = camtrap_package()
        pkg = _show(dataset['id'])
        assert {r['rewi_resource_role'] for r in pkg['resources']} == {
            'deployments', 'media', 'observations'}
        fingerprint = compute_fingerprint(pkg)

        report = jobs.validate_package(dataset['id'], fingerprint)

        assert report['status'] == 'success', report
        pkg = _show(dataset['id'])
        assert pkg['rewi_package_validation_status'] == 'success'
        assert pkg['rewi_package_validated_at']
        row = pv_model.latest(dataset['id'])
        assert (row.status, row.fingerprint, row.package_type,
                row.type_version) == ('success', fingerprint,
                                      'camtrap_dp_1_0_2', '1.0.2')
        assert validation_hook == [{
            'package_id': dataset['id'], 'status': 'success',
            'fingerprint': fingerprint, 'report': report}]
        # Writing the status did not change the data fingerprint.
        assert compute_fingerprint(pkg) == fingerprint
        indexed = _plugin().before_dataset_index(dict(
            pkg, validated_data_dict=json.dumps(pkg)))
        assert indexed['rewi_package_validation_status'] == 'success'

    def test_broken_foreign_key_fails(self, camtrap_package,
                                      validation_hook):
        from .conftest import broken_observations
        dataset = camtrap_package(observations=broken_observations())
        fingerprint = compute_fingerprint(_show(dataset['id']))

        report = jobs.validate_package(dataset['id'], fingerprint)

        assert report['status'] == 'failure'
        observations = [t for t in report['tasks']
                        if t['role'] == 'observations'][0]
        assert any(e['type'] == 'foreign-key'
                   for e in observations['errors'])
        assert _show(dataset['id'])['rewi_package_validation_status'] == \
            'failure'
        assert [c['status'] for c in validation_hook] == ['failure']

    def test_stale_fingerprint_is_a_no_op(self, camtrap_package,
                                          validation_hook):
        dataset = camtrap_package()
        assert jobs.validate_package(dataset['id'], '0' * 40) is None
        assert validation_hook == []

    def test_pending_resources_re_enqueue(self, camtrap_package,
                                          validation_hook, monkeypatch):
        dataset = camtrap_package()
        pkg = _show(dataset['id'])
        fingerprint = compute_fingerprint(pkg)
        monkeypatch.setattr(jobs, '_pending', lambda res: True)
        monkeypatch.setattr(jobs.time, 'sleep', lambda seconds: None)
        retries = []
        monkeypatch.setattr(
            jobs, 'enqueue_validation',
            lambda pid, fp, attempt=0: retries.append((pid, fp, attempt)))

        assert jobs.validate_package(dataset['id'], fingerprint) is None
        assert retries == [(dataset['id'], fingerprint, 1)]
        assert validation_hook == []

    def test_missing_required_resource_fails(self, make_dataset,
                                             create_with_upload, enqueued,
                                             validation_hook):
        from .conftest import example_bytes
        dataset = make_dataset('camtrap_dp_1_0_2')
        create_with_upload(
            example_bytes('deployments.csv'), 'deployments.csv',
            package_id=dataset['id'], url='deployments.csv', format='CSV',
            validation_template='camtrap_dp_1_0_2/deployments')
        fingerprint = compute_fingerprint(_show(dataset['id']))
        report = jobs.validate_package(dataset['id'], fingerprint)
        assert report['status'] == 'failure'
        assert {e['role'] for e in report['errors']
                if e['type'] == 'missing-resource'} == {'media',
                                                        'observations'}


# -- REWI Observational (Data Package v2, vendored standards) --------

PLOT = 'rewi_observational_1_0_0'
PLOT_ROLES = sorted(['sites', 'site_facilities', 'taxa', 'sampling_locations',
                     'surveys', 'survey_covariates', 'observations'])


def _plot_example(role):
    ptype = registry.REGISTRY[PLOT]
    with open('{}/{}.csv'.format(ptype.example_dir, role), 'rb') as fh:
        return fh.read()


class TestSolarObservational(object):

    @pytest.mark.parametrize('role', PLOT_ROLES)
    def test_every_role_takes_its_example_file(self, make_dataset,
                                               create_with_upload, enqueued,
                                               role):
        """The vendored v2 Table Schemas pass ckanext-validation's own
        schema validator (tableschema 1.21) and the sync file check."""
        dataset = make_dataset(PLOT, rewi_access_tier='meta_only')
        res = create_with_upload(
            _plot_example(role), role + '.csv', package_id=dataset['id'],
            url=role + '.csv', format='CSV',
            validation_template='{}/{}'.format(PLOT, role))
        assert res['rewi_resource_role'] == role
        assert res['schema']['primaryKey']

    def test_bad_code_fails_synchronously(self, make_dataset,
                                          create_with_upload, enqueued):
        dataset = make_dataset(PLOT, rewi_access_tier='meta_only')
        bad = _plot_example('sites').replace(b'solarFacility', b'nuclearPlant')
        with pytest.raises(tk.ValidationError) as exc:
            create_with_upload(
                bad, 'sites.csv', package_id=dataset['id'], url='sites.csv',
                format='CSV', validation_template=PLOT + '/sites')
        assert 'validation' in exc.value.error_dict

    def test_geometries_go_up_as_a_supplementary_file(
            self, make_dataset, create_with_upload, enqueued):
        dataset = make_dataset(PLOT, rewi_access_tier='meta_only')
        res = create_with_upload(
            b'{"type": "FeatureCollection", "features": []}',
            'sampling_location_geometries.geojson', package_id=dataset['id'],
            url='sampling_location_geometries.geojson', format='GeoJSON',
            validation_template='supplementary')
        assert res['rewi_resource_role'] == 'supplementary'
        assert not res.get('schema')
