# encoding: utf-8
"""The REWI Camera Trap 1.0.0 type, vendored from the REWI portal
standards, in plain Python: validated and stored only (no Warehouse
mapping yet). Covers the vendored copy, the shipped example and the file-level
cases of the standards' own invalid packages."""
import hashlib
import json
import os
import re
import shutil
import socket

import pytest
import yaml

from ckanext.rewi_schemas import registry
from ckanext.rewi_schemas.packages import validation

from .test_rewi_observational import _edit, _files, _task_errors

KEY = 'rewi_camera_trap_1_0_0'
TYPE_DIR = os.path.join(registry.BUILTIN_DIR, KEY)
VENDORED = ('rewi-camera-trap-profile.bundled.json', 'LICENSE', 'schemas',
            'vocabularies', 'rules', 'workbooks')
PROFILE_URL = ('https://standards.rewi.org/profiles/rewi-camera-trap/'
               '1.0.0/rewi-camera-trap-profile.json')


@pytest.fixture(autouse=True)
def builtin_registry():
    registry.load_registry(extra_paths=[], include_plugins=False)
    yield registry.REGISTRY
    registry.load_registry(extra_paths=[], include_plugins=False)


@pytest.fixture
def ptype():
    return registry.REGISTRY[KEY]


@pytest.fixture
def example(tmp_path, ptype):
    target = tmp_path / 'example'
    shutil.copytree(ptype.example_dir, str(target))
    return target


def _sums():
    with open(os.path.join(TYPE_DIR, 'SHA256SUMS'), encoding='utf-8') as fh:
        return dict(reversed(line.split('  ', 1)) for line in fh.read().splitlines())


def _vendored_from():
    with open(os.path.join(TYPE_DIR, 'VENDORED_FROM'), encoding='utf-8') as fh:
        return yaml.safe_load(fh)


# -- the vendored copy -------------------------------------------------------

def test_every_vendored_file_matches_sha256sums():
    sums = _sums()
    on_disk = set()
    for root, _dirs, names in os.walk(TYPE_DIR):
        for name in names:
            rel = os.path.relpath(os.path.join(root, name), TYPE_DIR)
            if rel.split(os.sep)[0] not in VENDORED:
                continue
            on_disk.add(rel)
            with open(os.path.join(root, name), 'rb') as fh:
                assert hashlib.sha256(fh.read()).hexdigest() == sums.get(rel), rel
    assert on_disk == set(sums)


def test_vendored_from_the_same_commit_as_rewi_observational(ptype):
    info = _vendored_from()
    assert re.match(r'^[0-9a-f]{40}$', info['commit'])
    assert info['profile']['id'] == 'rewi-camera-trap'
    assert set(info['files']) == set(_sums())
    with open(os.path.join(ptype.base_dir, registry.MANIFEST_NAME), encoding='utf-8') as fh:
        assert info['commit'] in fh.read()
    with open(ptype.profile_path, 'rb') as fh:
        assert hashlib.sha256(fh.read()).hexdigest() == ptype.profile_sha256
    # Both types share packages/standard_checks.py: one commit for both.
    other = os.path.join(registry.BUILTIN_DIR, 'rewi_observational_1_0_0', 'VENDORED_FROM')
    with open(other, encoding='utf-8') as fh:
        assert yaml.safe_load(fh)['checks_py'] == info['checks_py']


def test_schema_urls_are_the_profile_consts(ptype):
    profile = ptype.profile()
    consts = {entry['properties']['name']['const']:
              entry['properties'].get('schema', {}).get('const')
              for entry in profile['allOf'][2]['properties']['resources']['items']['oneOf']}
    assert set(consts) == set(ptype.resources)
    for role, spec in ptype.resources.items():
        assert spec.schema_url == consts[role], role
    assert ptype.conforms_to == PROFILE_URL


def test_validate_only_and_protected(ptype):
    assert not ptype.is_warehoused
    assert ptype.warehouse in (None, {})
    assert set(ptype.required_roles) == {
        'sites', 'taxa', 'sampling_locations', 'deployments', 'media',
        'classification_runs', 'identifications'}
    for role in ('sites', 'sampling_locations', 'turbines'):
        assert (role, 'latitude') in ptype.protected_fields
    assert ('site_facilities', 'eiaPlantCode') in ptype.protected_fields


# -- validation ---------------------------------------------------------------

def test_example_deer_coyote_validates_offline(ptype, monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError('validation tried to use the network')
    monkeypatch.setattr(socket.socket, 'connect', refuse)
    report = validation.validate_example(ptype)
    assert report['status'] == validation.SUCCESS, json.dumps(report)[:3000]
    assert report['warnings'] == []


@pytest.mark.parametrize('role', ['deployments', 'media'])
def test_missing_required_table_fails(ptype, example, role):
    files = [f for f in _files(ptype, example) if f.role != role]
    report = validation.validate_files(ptype, files)
    assert report['status'] == validation.FAILURE
    assert any(err['type'] == 'missing-resource' and err.get('role') == role
               for err in report['errors'])


def test_classification_runs_schema_is_the_core_one(ptype):
    url = ('https://standards.rewi.org/core/1.0.0/table-schemas/'
           'classification_runs-table-schema.json')
    assert ptype.resources['classification_runs'].schema_url == url
    acoustic = registry.REGISTRY['rewi_passive_acoustic_1_0_0']
    assert acoustic.resources['classification_runs'].schema_url == url


def _standards_invalid_cases():
    """The file-level cases of profiles/rewi-camera-trap/tests/invalid
    (not vendored), rebuilt from the example."""
    return [
        ('cameraTilt-out-of-range', 'deployments', 0, {'cameraTilt_deg': '95'},
         'constraint-error', 'cameraTilt_deg'),
        ('fileMediatype-not-a-media-type', 'media', 3, {'fileMediatype': 'jpeg'},
         'constraint-error', 'fileMediatype'),
        ('labelType-unknown', 'identifications', 4, {'labelType': 'empty'},
         'constraint-error', 'labelType'),
        ('bboxWidth-zero', 'identifications', 0, {'bboxWidth': '0'},
         'constraint-error', 'bboxWidth'),
        ('identifications-orphan-mediaID', 'identifications', 3,
         {'mediaID': 'MED-999'}, 'foreign-key', 'mediaID'),
    ]


@pytest.mark.parametrize('name, role, row, values, kind, field',
                         _standards_invalid_cases(),
                         ids=[c[0] for c in _standards_invalid_cases()])
def test_broken_example_fails(ptype, example, name, role, row, values, kind, field):
    _edit(example, role, row, **values)
    report = validation.validate_files(ptype, _files(ptype, example))
    assert report['status'] == validation.FAILURE
    errors = _task_errors(report)
    if kind == 'foreign-key':
        assert any(r == role and t == kind for r, t, _f, _n in errors), errors
    else:
        assert (role, kind, field) in [e[:3] for e in errors], errors
