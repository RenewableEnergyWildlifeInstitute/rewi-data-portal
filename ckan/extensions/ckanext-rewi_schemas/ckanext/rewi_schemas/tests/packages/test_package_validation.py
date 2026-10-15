# encoding: utf-8
"""Package-level validation rules (packages/validation.py), in plain Python.

These are the checks per-resource validation cannot make: cross-table
foreign keys, required and duplicate roles, formats and the Camtrap DP
profile (architecture.md section 5.2).
"""
import csv
import io
import os
import shutil

import pytest

from ckanext.rewi_schemas import registry
from ckanext.rewi_schemas.packages import validation
from ckanext.rewi_schemas.packages.validation import ResourceFile


@pytest.fixture(scope='module', autouse=True)
def builtin_registry():
    registry.load_registry(extra_paths=[], include_plugins=False)


@pytest.fixture
def camtrap():
    return registry.REGISTRY['camtrap_dp_1_0_2']


@pytest.fixture
def camtrap_files(camtrap, tmp_path):
    """The Camtrap example copied to tmp_path, one ResourceFile per role."""
    files = []
    for role in ('deployments', 'media', 'observations'):
        src = os.path.join(camtrap.example_dir, role + '.csv')
        dst = tmp_path / (role + '.csv')
        shutil.copy(src, str(dst))
        files.append(ResourceFile(resource_id='res-' + role, role=role,
                                  path=str(dst), format='csv', name=role))
    return files


def _rewrite_column(path, column, value, row_index=0):
    with open(path, newline='', encoding='utf-8') as fh:
        rows = list(csv.DictReader(fh))
        fieldnames = list(rows[0].keys())
    rows[row_index][column] = value
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=fieldnames, lineterminator='\n')
    writer.writeheader()
    writer.writerows(rows)
    with open(path, 'w', encoding='utf-8', newline='') as fh:
        fh.write(out.getvalue())


def _by_role(files):
    return {f.role: f for f in files}


def test_camtrap_example_is_a_valid_package(camtrap, camtrap_files):
    report = validation.validate_files(camtrap, camtrap_files)
    assert report['status'] == 'success'
    assert report['valid'] is True
    assert report['package_type'] == 'camtrap_dp_1_0_2'
    assert report['type_version'] == '1.0.2'


def test_broken_observation_to_deployment_foreign_key_fails(
        camtrap, camtrap_files):
    """Each table is valid on its own; only the package check sees that an
    observation points at a deployment that does not exist."""
    observations = _by_role(camtrap_files)['observations']
    _rewrite_column(observations.path, 'deploymentID', 'no-such-deployment')

    report = validation.validate_files(camtrap, camtrap_files)

    assert report['status'] == 'failure'
    task = {t['role']: t for t in report['tasks']}['observations']
    assert task['valid'] is False
    assert task['resource_id'] == 'res-observations'
    assert any(err['type'] == 'foreign-key' for err in task['errors'])
    assert all(t['valid'] for t in report['tasks']
               if t['role'] != 'observations')


def test_broken_observation_to_media_foreign_key_fails(camtrap,
                                                      camtrap_files):
    observations = _by_role(camtrap_files)['observations']
    _rewrite_column(observations.path, 'mediaID', 'no-such-media')
    report = validation.validate_files(camtrap, camtrap_files)
    assert report['status'] == 'failure'


def test_missing_required_resource_fails(camtrap, camtrap_files):
    files = [f for f in camtrap_files if f.role != 'media']
    report = validation.validate_files(camtrap, files)
    assert report['status'] == 'failure'
    assert any(e['type'] == 'missing-resource' and e['role'] == 'media'
               for e in report['errors'])


def test_duplicate_role_fails(camtrap, camtrap_files):
    extra = _by_role(camtrap_files)['media']
    files = camtrap_files + [ResourceFile(
        resource_id='res-media-2', role='media', path=extra.path,
        format='csv', name='media again')]
    report = validation.validate_files(camtrap, files)
    assert report['status'] == 'failure'
    assert any(e['type'] == 'duplicate-role' for e in report['errors'])


def test_unknown_role_fails(camtrap, camtrap_files):
    files = camtrap_files + [ResourceFile(
        resource_id='res-x', role='gps', path='/nonexistent.csv')]
    report = validation.validate_files(camtrap, files)
    assert any(e['type'] == 'unknown-role' for e in report['errors'])


def test_wrong_format_fails(camtrap, camtrap_files):
    files = [f if f.role != 'media' else ResourceFile(
        resource_id=f.resource_id, role=f.role, path=f.path, format='xlsx',
        name=f.name) for f in camtrap_files]
    report = validation.validate_files(camtrap, files)
    assert any(e['type'] == 'format-error' for e in report['errors'])


def test_blobs_and_roleless_files_are_not_validated(camtrap, camtrap_files,
                                                    tmp_path):
    pdf = tmp_path / 'protocol.pdf'
    pdf.write_bytes(b'%PDF-1.4 not a table')
    files = camtrap_files + [
        ResourceFile(resource_id='res-pdf', role='supplementary',
                     path=str(pdf), format='pdf', name='protocol'),
        ResourceFile(resource_id='res-blob', role='blob', path=str(pdf),
                     format='pdf'),
        ResourceFile(resource_id='res-none', role=None, path=str(pdf),
                     format='pdf', name='untyped'),
    ]
    report = validation.validate_files(camtrap, files)
    assert report['status'] == 'success'
    assert len(report['tasks']) == 3
    assert any(w['type'] == 'missing-role' for w in report['warnings'])


def test_profile_violation_inside_resources_is_an_error(camtrap,
                                                       camtrap_files):
    by_role = _by_role(camtrap_files)
    document = validation.profile_document(camtrap, by_role)
    document['resources'] = document['resources'][:1]
    errors, _warnings = validation.profile_issues(camtrap, document)
    assert errors


def test_missing_package_metadata_is_only_a_warning(camtrap, camtrap_files):
    """Camtrap DP requires project/taxonomic metadata that the portal keeps
    on the dataset form, not in the upload: it must not fail the package."""
    report = validation.validate_files(camtrap, camtrap_files, metadata={})
    assert report['status'] == 'success'


def test_descriptor_uses_registry_schemas_not_resource_schemas(
        camtrap, camtrap_files):
    descriptor = validation.build_descriptor(
        camtrap, _by_role(camtrap_files), name='My Package!')
    assert descriptor['name'] == 'my-package'
    for res in descriptor['resources']:
        assert res['schema'] == camtrap.resources[res['name']].descriptor()


def test_unreadable_file_is_a_failure_not_an_exception(camtrap,
                                                      camtrap_files):
    files = [f if f.role != 'media' else ResourceFile(
        resource_id=f.resource_id, role='media', path='/nonexistent.csv',
        format='csv') for f in camtrap_files]
    report = validation.validate_files(camtrap, files)
    assert report['status'] == 'failure'


def test_custom_check_factory_is_applied(camtrap, camtrap_files):
    from frictionless import Check, errors

    class NoBlankComments(Check):
        Errors = [errors.RowError]

        def validate_row(self, row):
            if row.get('observationComments') == 'forbidden':
                yield errors.RowError.from_row(row, note='forbidden comment')

    observations = _by_role(camtrap_files)['observations']
    _rewrite_column(observations.path, 'observationComments', 'forbidden')
    ptype = registry.PackageType(**dict(
        camtrap.__dict__, package_checks=('foreign_keys', 'no_forbidden')))
    report = validation.validate_files(
        ptype, camtrap_files,
        checks={'no_forbidden': lambda _ptype: NoBlankComments()})
    assert report['status'] == 'failure'
    assert report['stats']['errors'] >= 1


def test_report_is_json_serialisable(camtrap, camtrap_files):
    import json
    observations = _by_role(camtrap_files)['observations']
    _rewrite_column(observations.path, 'deploymentID', 'nope')
    json.dumps(validation.validate_files(camtrap, camtrap_files))


def test_profile_check_never_touches_the_network(camtrap, camtrap_files,
                                                 monkeypatch):
    """The Camtrap profile $refs remote schemas; workers must not fetch
    them (offline hosts, and a remote document could change the rules)."""
    import socket
    import warnings

    def refuse(*args, **kwargs):
        raise AssertionError('network access during package validation')

    monkeypatch.setattr(socket.socket, 'connect', refuse)
    monkeypatch.setattr(socket, 'create_connection', refuse)
    with warnings.catch_warnings():
        warnings.simplefilter('error', DeprecationWarning)
        errors, _warnings = validation.profile_issues(
            camtrap, validation.profile_document(
                camtrap, _by_role(camtrap_files)))
    assert errors == []
