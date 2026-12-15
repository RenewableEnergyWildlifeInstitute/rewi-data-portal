# encoding: utf-8
"""The REWI Observational 1.0.0 type, vendored from the REWI portal
standards (architecture.md 4.4), in plain Python.

Covers the vendored copy (hashes, commit, verbatim checks module), the
Data Package v2 profile handling, the two REWI checks (unique_keys,
exclusive_minimum) and the standards' own invalid test packages, so the
portal and the standards cannot drift apart unnoticed.
"""
import csv
import hashlib
import json
import os
import re
import shutil
import socket

import pytest
import yaml

from ckanext.rewi_schemas import registry
from ckanext.rewi_schemas.packages import standard_checks, validation

KEY = 'rewi_observational_1_0_0'
TYPE_DIR = os.path.join(registry.BUILTIN_DIR, KEY)
#: What the vendoring script writes and SHA256SUMS covers.
VENDORED = ('rewi-observational-profile.bundled.json', 'LICENSE', 'schemas',
            'vocabularies', 'rules', 'workbooks')
PLOT_URL = ('https://standards.rewi.org/profiles/rewi-observational/1.0.0/'
            'rewi-observational-profile.json')


@pytest.fixture(autouse=True)
def builtin_registry():
    registry.load_registry(extra_paths=[], include_plugins=False)
    yield registry.REGISTRY
    registry.load_registry(extra_paths=[], include_plugins=False)


@pytest.fixture
def ptype():
    return registry.REGISTRY[KEY]


@pytest.fixture
def no_network(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError('validation tried to use the network')
    monkeypatch.setattr(socket.socket, 'connect', refuse)


@pytest.fixture
def example(tmp_path, ptype):
    """A writable copy of the shipped example, as {role: path}."""
    target = tmp_path / 'example'
    shutil.copytree(ptype.example_dir, str(target))
    return target


def _files(ptype, directory):
    files = []
    for role in ptype.resources:
        path = os.path.join(str(directory), role + '.csv')
        if os.path.isfile(path):
            files.append(validation.ResourceFile(
                resource_id=role, role=role, path=path, name=role))
    return files


def _edit(directory, role, row, **values):
    path = os.path.join(str(directory), role + '.csv')
    with open(path, encoding='utf-8', newline='') as fh:
        rows = list(csv.DictReader(fh))
        header = list(rows[0].keys()) if rows else None
    rows[row].update(values)
    with open(path, 'w', encoding='utf-8', newline='') as fh:
        writer = csv.DictWriter(fh, fieldnames=header, lineterminator='\n')
        writer.writeheader()
        writer.writerows(rows)
    return rows


def _append(directory, role, **values):
    path = os.path.join(str(directory), role + '.csv')
    with open(path, encoding='utf-8', newline='') as fh:
        reader = csv.DictReader(fh)
        rows, header = list(reader), reader.fieldnames
    rows.append(values)
    with open(path, 'w', encoding='utf-8', newline='') as fh:
        writer = csv.DictWriter(fh, fieldnames=header, lineterminator='\n')
        writer.writeheader()
        writer.writerows(rows)


def _task_errors(report):
    return [(task['role'], err.get('type'), err.get('fieldName'), err.get('note', ''))
            for task in report['tasks'] for err in task['errors']]


# -- the vendored copy -------------------------------------------------------

def _sums():
    with open(os.path.join(TYPE_DIR, 'SHA256SUMS'), encoding='utf-8') as fh:
        return dict(reversed(line.split('  ', 1)) for line in fh.read().splitlines())


def _vendored_from():
    with open(os.path.join(TYPE_DIR, 'VENDORED_FROM'), encoding='utf-8') as fh:
        return yaml.safe_load(fh)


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


def test_vendored_from_names_a_commit_and_the_manifest_agrees(ptype):
    info = _vendored_from()
    assert re.match(r'^[0-9a-f]{40}$', info['commit'])
    with open(os.path.join(ptype.base_dir, registry.MANIFEST_NAME), encoding='utf-8') as fh:
        assert info['commit'] in fh.read()
    with open(ptype.profile_path, 'rb') as fh:
        assert hashlib.sha256(fh.read()).hexdigest() == ptype.profile_sha256
    # every vendored file names where it came from in the standards
    assert set(info['files']) == set(_sums())
    assert info['profile']['id'] == 'rewi-observational'


def test_vendored_schemas_are_the_profiles_tables(ptype):
    """Shared tables come from core/table-schemas, the profile's own from
    profiles/rewi-observational/table-schemas (core/manifest.yaml and the
    profile manifest)."""
    files = _vendored_from()['files']
    for role, spec in ptype.resources.items():
        source = files['schemas/{}-table-schema.json'.format(role)]
        owner = 'core/' if '/core/' in spec.schema_url else \
            'profiles/rewi-observational/'
        assert source == owner + 'table-schemas/{}-table-schema.json'.format(role)
    assert {'sampling_location_dimensions', 'sampling_location_solar_arrays', 'site_references',
            'turbines', 'transmission_lines', 'sampling_location_turbines',
            'sampling_location_powerlines'} <= set(ptype.resources)


def test_checks_module_is_the_vendored_checks_py_verbatim():
    with open(standard_checks.__file__, encoding='utf-8') as fh:
        text = fh.read()
    marker = 'byte-identical to the vendored file.\n'
    body = text[text.index(marker) + len(marker):]
    assert hashlib.sha256(body.encode('utf-8')).hexdigest() == \
        _vendored_from()['checks_py']['sha256']


def test_schema_urls_are_the_profile_consts(ptype):
    profile = ptype.profile()
    consts = {entry['properties']['name']['const']:
              entry['properties'].get('schema', {}).get('const')
              for entry in profile['allOf'][2]['properties']['resources']['items']['oneOf']}
    for role, spec in ptype.resources.items():
        assert spec.schema_url == consts[role], role
    # sampling_location_geometries is in the standard but not a tabular role here.
    assert set(consts) - set(ptype.resources) == {'sampling_location_geometries'}


def test_protected_fields_are_the_marked_columns(ptype):
    assert ('site_facilities', 'eiaPlantCode') in ptype.protected_fields
    for role in ('sites', 'sampling_locations'):
        assert (role, 'latitude') in ptype.protected_fields
        assert (role, 'longitude') in ptype.protected_fields
    # The other REWI profiles share the core tables and their markers.
    for key, other in registry.REGISTRY.items():
        if key not in (KEY, 'rewi_passive_acoustic_1_0_0', 'rewi_camera_trap_1_0_0'):
            assert other.protected_fields == (), key


def test_new_builtin_checks_are_registered(ptype):
    assert {'unique_keys', 'exclusive_minimum'} <= registry.BUILTIN_CHECKS
    assert set(ptype.package_checks) == {
        'foreign_keys', 'profile', 'unique_keys', 'exclusive_minimum'}


# -- validation ---------------------------------------------------------------

def test_example_validates_offline(ptype, no_network):
    report = validation.validate_example(ptype)
    assert report['status'] == validation.SUCCESS, json.dumps(report)[:3000]
    assert report['warnings'] == []


def test_profile_document_uses_schema_not_profile(ptype, example):
    by_role, _e, _w = validation.partition_files(ptype, _files(ptype, example))
    doc = validation.profile_document(ptype, by_role, {'title': 'x'})
    assert doc['$schema'] == PLOT_URL
    assert 'profile' not in doc
    assert all('profile' not in res for res in doc['resources'])


def test_v1_types_keep_profile(example):
    camtrap = registry.REGISTRY['camtrap_dp_1_0_2']
    doc = validation.profile_document(camtrap, {}, {})
    assert doc['profile'] == camtrap.conforms_to
    assert '$schema' not in doc


def test_missing_required_table_fails(ptype, example):
    files = [f for f in _files(ptype, example) if f.role != 'surveys']
    report = validation.validate_files(ptype, files)
    assert report['status'] == validation.FAILURE
    assert any(err['type'] == 'missing-resource' and err.get('role') == 'surveys'
               for err in report['errors'])


@pytest.mark.parametrize('role, row, field, value', [
    ('observations', 1, 'surveyID', 'SURV-999'),
    ('sampling_locations', 0, 'parentSamplingLocationID', 'LOC-X99'),
])
def test_orphan_references_fail(ptype, example, role, row, field, value):
    _edit(example, role, row, **{field: value})
    report = validation.validate_files(ptype, _files(ptype, example))
    assert report['status'] == validation.FAILURE
    assert any(r == role and t == 'foreign-key' for r, t, _f, _n in _task_errors(report))


def test_zero_quantity_fails_on_exclusive_minimum(ptype, example):
    _edit(example, 'observations', 0, quantity='0')
    report = validation.validate_files(ptype, _files(ptype, example))
    assert report['status'] == validation.FAILURE
    assert ('observations', 'constraint-error', 'quantity') in [
        e[:3] for e in _task_errors(report) if 'exclusiveMinimum' in e[3]]


def test_negative_length_fails_once_on_minimum(ptype, example):
    _edit(example, 'sampling_location_dimensions', 0, length_m='-1')
    report = validation.validate_files(ptype, _files(ptype, example))
    errors = [e for e in _task_errors(report) if e[2] == 'length_m']
    assert len(errors) == 1
    assert 'minimum' in errors[0][3] and 'exclusiveMinimum' not in errors[0][3]


def test_duplicate_survey_start_fails_on_unique_keys(ptype, example):
    _append(example, 'surveys', surveyID='SURV-002', samplingLocationID='LOC-T01',
            eventStart='2023-03-02T07:30:00-08:00',
            eventEnd='2023-03-02T07:45:00-08:00', surveyStatus='completed',
            detectionsRecorded='false', primaryObserverID='TECH-01')
    report = validation.validate_files(ptype, _files(ptype, example))
    assert report['status'] == validation.FAILURE
    assert ('surveys', 'unique-error', 'samplingLocationID') in [
        e[:3] for e in _task_errors(report)]


def test_bad_metadata_is_a_warning_not_a_failure(ptype, example):
    metadata = {'project': {'id': 'Bad ID'}}
    report = validation.validate_files(ptype, _files(ptype, example),
                                       metadata=metadata)
    assert report['status'] == validation.SUCCESS
    notes = [w['note'] for w in report['warnings']]
    assert any('Bad ID' in note for note in notes)
    assert any('protocol' in note for note in notes)
    assert len(notes) == len(set((w['note'], w.get('field')) for w in report['warnings']))


def test_unresolvable_profile_ref_is_a_profile_error(ptype, monkeypatch):
    broken = ptype.profile()
    broken['allOf'][2]['properties']['protocol'] = {
        '$ref': '#/definitions/_profile_definitions/definitions/nothing'}
    monkeypatch.setattr(type(ptype), 'profile', lambda self: broken)
    errors, _warnings = validation.profile_issues(
        ptype, {'protocol': {}, 'resources': []})
    assert [e['type'] for e in errors] == ['profile-error']
    assert 'could not be checked' in errors[0]['note']


# -- the standards' own invalid packages --------------------------------------

def _standards_invalid_cases():
    """The file-level cases of profiles/rewi-observational/tests/invalid
    (not vendored), rebuilt from the example: what fails in the standards'
    checks must fail in the portal too."""
    return [
        ('quantity-zero', 'observations', 0, {'quantity': '0'}, 'constraint-error', 'quantity'),
        ('length-zero', 'sampling_location_dimensions', 0, {'length_m': '0'}, 'constraint-error',
         'length_m'),
        ('searchDuration-zero', 'surveys', 0, {'searchDuration_min': '0'},
         'constraint-error', 'searchDuration_min'),
        ('observerCount-zero', 'surveys', 0, {'observerCount': '0'},
         'constraint-error', 'observerCount'),
        ('siteType-unknown', 'sites', 0, {'siteType': 'nuclearPlant'}, 'constraint-error', 'siteType'),
        ('secondaryObserverIDs-space', 'surveys', 0,
         {'secondaryObserverIDs': 'TECH-02; TECH-03'}, 'constraint-error', 'secondaryObserverIDs'),
    ]


@pytest.mark.parametrize('name, role, row, values, kind, field',
                         _standards_invalid_cases(),
                         ids=[c[0] for c in _standards_invalid_cases()])
def test_standards_invalid_cases_fail_here_too(ptype, example, name, role, row,
                                                values, kind, field):
    _edit(example, role, row, **values)
    report = validation.validate_files(ptype, _files(ptype, example))
    assert report['status'] == validation.FAILURE
    assert (role, kind, field) in [e[:3] for e in _task_errors(report)]
