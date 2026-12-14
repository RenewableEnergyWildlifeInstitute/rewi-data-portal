# encoding: utf-8
"""The rewi_schemas migration 5c8e2f41a7b3: datasets of the old package type
rewi_solar_observational_1_0_0 move to rewi_observational_1_0_0 (the
dataset's type, each resource's validation_template and the package
validation history), and back on downgrade."""
import importlib.util
import os

import pytest

pytest.importorskip('ckan.tests.factories')

from ckan import model  # noqa: E402
from ckan.tests import helpers  # noqa: E402

from ckanext.rewi_schemas.packages import model as pv_model  # noqa: E402

from .conftest import ckan_markers  # noqa: E402

pytestmark = ckan_markers()

_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(
        __file__)))), 'migration', 'rewi_schemas', 'versions',
    '5c8e2f41a7b3_rename_rewi_observational_type.py')
_SPEC = importlib.util.spec_from_file_location('rewi_type_rename', _PATH)
MIGRATION = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(MIGRATION)
NEW, OLD = MIGRATION.NEW, MIGRATION.OLD


def _resource(package_id, template):
    return helpers.call_action(
        'resource_create', package_id=package_id, name='file',
        url='http://example.com/surveys.csv', format='CSV',
        validation_template=template)


def _state(package_id, resource_id, other_id):
    model.Session.expire_all()
    pkg = model.Package.get(package_id)
    templates = [(model.Resource.get(r).extras or {})
                 .get('validation_template') for r in (resource_id, other_id)]
    history = [row.package_type for row in model.Session.query(
        pv_model.PackageValidation).filter_by(package_id=package_id)]
    return pkg.extras.get('rewi_package_type'), templates, history


def _rename(old, new):
    conn = model.Session.connection()
    counts = MIGRATION.rename(conn, old, new)
    model.Session.commit()
    return counts


def test_rename_moves_datasets_resources_and_history(make_dataset, enqueued):
    dataset = make_dataset(NEW, rewi_access_tier='meta_only')
    surveys = _resource(dataset['id'], NEW + '/surveys')
    other = make_dataset('rewi_operations_v1')
    schedule = _resource(other['id'], 'rewi_operations_v1/schedule')
    pv_model.record(dataset['id'], 'a' * 40, NEW, '1.0.0', 'success', {})

    # Pretend the dataset predates the rename, then upgrade.
    _rename(NEW, OLD)
    assert _state(dataset['id'], surveys['id'], schedule['id']) == (
        OLD, [OLD + '/surveys', 'rewi_operations_v1/schedule'], [OLD])
    counts = _rename(OLD, NEW)
    assert counts == {'package_extra': 1, 'resource': 1,
                      'rewi_package_validation': 1}
    assert _state(dataset['id'], surveys['id'], schedule['id']) == (
        NEW, [NEW + '/surveys', 'rewi_operations_v1/schedule'], [NEW])
    # The other resource's extras are untouched, and a second run is a no-op.
    assert _rename(OLD, NEW) == {'package_extra': 0, 'resource': 0,
                                 'rewi_package_validation': 0}
    assert helpers.call_action('package_show', id=dataset['id'])[
        'rewi_package_type'] == NEW
