# encoding: utf-8
"""Fixtures for the CKAN-backed package tests.

Everything CKAN-specific is imported inside the fixtures, so the
plain-Python tests in this folder (registry, validation, fingerprint,
schema files) still run where CKAN is not installed.
"""
import io
import os
import zipfile

import pytest

from . import schema_fixture

HERE = os.path.dirname(os.path.abspath(__file__))
TYPES_DIR = os.path.join(schema_fixture.EXT_DIR, 'package_types')
CAMTRAP_EXAMPLE = os.path.join(TYPES_DIR, 'camtrap_dp_1_0_2', 'example')

#: The plugins these tests load: this component plus what its schema needs.
#: Other REWI plugins are left out on purpose (see schema_fixture).
PLUGINS = 'rewi_schemas scheming_datasets validation'


def ckan_markers():
    """Markers every CKAN test module in this folder applies."""
    schemas, presets = schema_fixture.scheming_config()
    return [
        pytest.mark.ckan_config('ckan.plugins', PLUGINS),
        pytest.mark.ckan_config('scheming.dataset_schemas', schemas),
        pytest.mark.ckan_config('scheming.presets', presets),
        # Production setting (10-packages.ini); set_create_mode/
        # set_update_mode switch small files to sync.
        pytest.mark.ckan_config('ckanext.validation.run_on_create_async',
                                'true'),
        pytest.mark.ckan_config('ckanext.validation.run_on_update_async',
                                'true'),
        pytest.mark.usefixtures('with_plugins', 'packages_db'),
    ]


@pytest.fixture
def packages_db(clean_db, migrate_db_for):
    """A clean database with this component's and the validation fork's
    tables. The alembic migration is applied for real, so this also checks
    it."""
    migrate_db_for('rewi_schemas')
    from ckanext.validation.model import create_tables
    create_tables()
    from ckanext.rewi_schemas import registry
    registry.load_registry(extra_paths=[], include_plugins=False)


@pytest.fixture
def enqueued(monkeypatch):
    """Record package-validation enqueues instead of touching Redis."""
    from ckanext.rewi_schemas.packages import jobs
    calls = []

    def fake(package_id, fingerprint, attempt=0):
        calls.append((package_id, fingerprint))
        return jobs.job_id_for(package_id)

    monkeypatch.setattr(jobs, 'enqueue_validation', fake)
    return calls


@pytest.fixture
def validation_hook(monkeypatch):
    """A recording IRewiPackageValidation implementer, seen only by
    jobs.notify."""
    from ckan import plugins
    from ckanext.rewi_schemas.interfaces import IRewiPackageValidation
    from ckanext.rewi_schemas.packages import jobs

    calls = []

    class Recorder(object):
        def after_package_validation(self, package_id, status, fingerprint,
                                     report):
            calls.append({'package_id': package_id, 'status': status,
                          'fingerprint': fingerprint, 'report': report})

    original = plugins.PluginImplementations

    def implementations(interface):
        if interface is IRewiPackageValidation:
            return [Recorder()]
        return original(interface)

    monkeypatch.setattr(jobs.plugins, 'PluginImplementations',
                        implementations)
    return calls


@pytest.fixture
def editor_user():
    from ckan.tests import factories
    return factories.User()


@pytest.fixture
def org(editor_user):
    from ckan.tests import factories
    return factories.Organization(users=[
        {'name': editor_user['name'], 'capacity': 'editor'}])


@pytest.fixture
def editor(editor_user, org):
    """Context of a Data Manager (CKAN editor) of ``org``. Actions that
    call other actions (rewi_package_import) check this user's rights for
    each of them, as in production."""
    return {'user': editor_user['name'], 'ignore_auth': False}


@pytest.fixture
def make_dataset(org):
    """package_create with this component's fields filled in."""
    from ckan.tests import helpers

    def factory(package_type='camtrap_dp_1_0_2', **kwargs):
        data = {
            'name': kwargs.pop('name', None) or 'ds-{}'.format(
                os.urandom(4).hex()),
            'title': 'Test dataset',
            'owner_org': org['id'],
            'rewi_package_type': package_type,
            'rewi_access_tier': 'public',
            'rewi_location_precision': 'county',
        }
        if package_type == 'unvalidated':
            data['rewi_unvalidated_ack'] = 'true'
        data.update(kwargs)
        return helpers.call_action('package_create', **data)

    return factory


def example_bytes(name):
    with open(os.path.join(CAMTRAP_EXAMPLE, name), 'rb') as fh:
        return fh.read()


def broken_observations():
    """observations.csv whose first row points at a missing deployment."""
    text = example_bytes('observations.csv').decode('utf-8')
    lines = text.splitlines()
    cells = lines[1].split(',')
    cells[1] = 'no-such-deployment'
    lines[1] = ','.join(cells)
    return ('\n'.join(lines) + '\n').encode('utf-8')


@pytest.fixture
def camtrap_package(make_dataset, create_with_upload, enqueued):
    """A Camtrap dataset with its three example files uploaded.

    ``observations`` may be replaced (e.g. by broken_observations()).
    """
    def factory(observations=None):
        dataset = make_dataset('camtrap_dp_1_0_2')
        for role in ('deployments', 'media', 'observations'):
            data = example_bytes(role + '.csv')
            if role == 'observations' and observations is not None:
                data = observations
            create_with_upload(
                data, role + '.csv', package_id=dataset['id'], name=role,
                url=role + '.csv', format='CSV',
                validation_template='camtrap_dp_1_0_2/' + role)
        return dataset

    return factory


def camtrap_zip(member_prefix='', extra=None):
    """The Camtrap example as an uploaded .zip (FileStorage)."""
    from werkzeug.datastructures import FileStorage
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w') as archive:
        for name in sorted(os.listdir(CAMTRAP_EXAMPLE)):
            archive.writestr(member_prefix + name, example_bytes(name))
        for name, data in (extra or {}).items():
            archive.writestr(name, data)
    buffer.seek(0)
    return FileStorage(stream=buffer, filename='camtrap.zip',
                       content_type='application/zip')
