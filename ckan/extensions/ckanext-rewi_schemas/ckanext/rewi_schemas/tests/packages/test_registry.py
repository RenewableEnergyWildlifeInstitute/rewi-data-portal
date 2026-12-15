# encoding: utf-8
"""The package-type registry (architecture.md section 4.2), in plain Python.

No CKAN needed: run with ``pytest ckanext/rewi_schemas/tests/packages`` in
any environment that has frictionless, jsonschema and PyYAML.
"""
import hashlib
import json
import os
import shutil

import pytest
import yaml

from ckanext.rewi_schemas import registry
from ckanext.rewi_schemas.packages import validation

SHIPPED = {
    'camtrap_dp_1_0_2': {'deployments', 'media', 'observations'},
    'rewi_movement_v1': {'reference-data', 'gps'},
    'rewi_facility_v1': {'facilities', 'characteristics', 'infrastructure'},
    'rewi_operations_v1': {'schedule'},
    'rewi_observational_1_0_0': {
        'sites', 'site_facilities', 'transmission_lines', 'turbines',
        'curtailment_regimes', 'turbine_curtailment_regimes',
        'site_references', 'taxa', 'sampling_locations', 'sampling_location_dimensions',
        'sampling_location_groups', 'sampling_location_habitats', 'sampling_location_facilities',
        'sampling_location_solar_arrays', 'sampling_location_turbines',
        'sampling_location_powerlines', 'sampling_location_management', 'surveys',
        'survey_covariates', 'observations', 'opportunistic_observations'},
    'rewi_passive_acoustic_1_0_0': {
        'sites', 'site_facilities', 'transmission_lines', 'turbines',
        'curtailment_regimes', 'turbine_curtailment_regimes',
        'site_references', 'taxa', 'sampling_locations', 'sampling_location_groups',
        'sampling_location_habitats', 'sampling_location_facilities', 'sampling_location_solar_arrays',
        'sampling_location_turbines', 'sampling_location_powerlines',
        'sampling_location_management', 'deployments', 'deployment_covariates',
        'recordings', 'classification_runs', 'identifications', 'presence'},
    'rewi_camera_trap_1_0_0': {
        'sites', 'site_facilities', 'transmission_lines', 'turbines',
        'curtailment_regimes', 'turbine_curtailment_regimes',
        'site_references', 'taxa', 'sampling_locations', 'sampling_location_groups',
        'sampling_location_habitats', 'sampling_location_facilities', 'sampling_location_solar_arrays',
        'sampling_location_turbines', 'sampling_location_powerlines',
        'sampling_location_management', 'deployments', 'media',
        'classification_runs', 'identifications'},
}

#: Shipped types that are validated but not loaded into the Warehouse.
NOT_WAREHOUSED = {'rewi_passive_acoustic_1_0_0', 'rewi_camera_trap_1_0_0'}


@pytest.fixture(autouse=True)
def builtin_registry():
    registry.load_registry(extra_paths=[], include_plugins=False)
    yield registry.REGISTRY
    registry.load_registry(extra_paths=[], include_plugins=False)


def _copy_type(tmp_path, key='camtrap_dp_1_0_2', new_key=None):
    """Copy a built-in type into tmp_path as a drop-in type."""
    new_key = new_key or key + '_copy'
    target = tmp_path / new_key
    shutil.copytree(os.path.join(registry.BUILTIN_DIR, key), str(target))
    manifest_path = target / registry.MANIFEST_NAME
    manifest = yaml.safe_load(manifest_path.read_text())
    manifest['key'] = new_key
    manifest_path.write_text(yaml.safe_dump(manifest))
    return target, manifest


def _write_manifest(target, manifest):
    (target / registry.MANIFEST_NAME).write_text(yaml.safe_dump(manifest))


# -- loading -----------------------------------------------------------------

def test_every_shipped_type_loads():
    assert registry.LOAD_ERRORS == {}
    assert set(registry.REGISTRY) == set(SHIPPED)
    for key, roles in SHIPPED.items():
        assert set(registry.REGISTRY[key].resources) == roles, key


@pytest.mark.parametrize('key', sorted(SHIPPED))
def test_shipped_example_validates(key):
    ptype = registry.REGISTRY[key]
    report = validation.validate_example(ptype)
    assert report['status'] == validation.SUCCESS, json.dumps(
        report, indent=1)[:3000]
    assert {task['role'] for task in report['tasks']} == SHIPPED[key]


@pytest.mark.parametrize('key', sorted(SHIPPED))
def test_shipped_type_has_readme_and_example(key):
    ptype = registry.REGISTRY[key]
    assert ptype.readme().strip()
    assert os.path.isfile(os.path.join(ptype.example_dir, 'datapackage.json'))


def test_camtrap_profile_is_vendored_byte_for_byte():
    ptype = registry.REGISTRY['camtrap_dp_1_0_2']
    with open(ptype.profile_path, 'rb') as fh:
        assert hashlib.sha256(fh.read()).hexdigest() == ptype.profile_sha256
    assert ptype.conforms_to.startswith(
        'https://raw.githubusercontent.com/tdwg/camtrap-dp/1.0.2/')
    assert ptype.package_checks == ('foreign_keys', 'profile')


def test_camtrap_example_has_the_specified_shape():
    """2 deployments, 5 media, 6 observations (build plan)."""
    ptype = registry.REGISTRY['camtrap_dp_1_0_2']
    report = validation.validate_example(ptype)
    rows = {t['role']: t['stats']['rows'] for t in report['tasks']}
    assert rows == {'deployments': 2, 'media': 5, 'observations': 6}


def test_warehouse_mappings_name_warehouse_callables():
    for key, ptype in registry.REGISTRY.items():
        if key in NOT_WAREHOUSED:
            assert ptype.warehouse is None
            continue
        mapping = ptype.warehouse['mapping']
        module, _, func = mapping.partition(':')
        assert module.startswith('ckanext.rewi_schemas.warehouse.mappings.')
        assert func == 'load'
        assert set(ptype.warehouse['targets']) <= set(ptype.resources)


def test_movement_uses_movebank_names_and_links_gps_to_reference_data():
    ptype = registry.REGISTRY['rewi_movement_v1']
    ref = {f['name'] for f in ptype.resources['reference-data'].descriptor()[
        'fields']}
    gps = ptype.resources['gps'].descriptor()
    gps_fields = {f['name'] for f in gps['fields']}
    assert {'animal-id', 'tag-id', 'animal-taxon', 'deploy-on-date',
            'deploy-off-date'} <= ref
    assert {'timestamp', 'location-lat', 'location-long', 'gps:hdop',
            'gps:satellite-count'} <= gps_fields
    assert gps['foreignKeys'][0]['reference']['resource'] == 'reference-data'


def test_facility_fields_match_the_architecture():
    ptype = registry.REGISTRY['rewi_facility_v1']
    names = {
        role: {f['name'] for f in spec.descriptor()['fields']}
        for role, spec in ptype.resources.items()}
    assert {'facility_code', 'name', 'technology', 'capacity_mw', 'status',
            'commercial_operation_date', 'latitude', 'longitude',
            'footprint_wkt'} <= names['facilities']
    assert {'facility_code', 'valid_from', 'valid_to', 'panel_mount',
            'panel_height_min_m', 'row_spacing_m', 'ground_cover_ratio',
            'fence_type', 'fence_height_m', 'wildlife_permeable_fence',
            'vegetation_cover', 'total_area_ha', 'lighting', 'turbine_count',
            'hub_height_m', 'rotor_diameter_m'} <= names['characteristics']


# -- extension points --------------------------------------------------------

def test_extra_path_adds_a_type(tmp_path):
    _copy_type(tmp_path)
    registry.load_registry(extra_paths=[str(tmp_path)], include_plugins=False)
    assert 'camtrap_dp_1_0_2_copy' in registry.REGISTRY
    assert registry.REGISTRY['camtrap_dp_1_0_2_copy'].source == 'config'


def test_extra_path_may_point_at_the_type_directory_itself(tmp_path):
    target, _ = _copy_type(tmp_path)
    registry.load_registry(extra_paths=[str(target)], include_plugins=False)
    assert 'camtrap_dp_1_0_2_copy' in registry.REGISTRY


def test_profile_hash_mismatch_is_skipped_not_fatal(tmp_path):
    target, manifest = _copy_type(tmp_path)
    manifest['profile']['sha256'] = '0' * 64
    _write_manifest(target, manifest)
    registry.load_registry(extra_paths=[str(tmp_path)], include_plugins=False)
    assert 'camtrap_dp_1_0_2_copy' not in registry.REGISTRY
    assert 'sha256 mismatch' in registry.LOAD_ERRORS[str(target)]
    # The built-in types are unaffected.
    assert set(SHIPPED) <= set(registry.REGISTRY)


def test_manifest_failing_its_json_schema_is_skipped(tmp_path):
    target, manifest = _copy_type(tmp_path)
    del manifest['resources']
    _write_manifest(target, manifest)
    registry.load_registry(extra_paths=[str(tmp_path)], include_plugins=False)
    assert 'camtrap_dp_1_0_2_copy' not in registry.REGISTRY
    assert str(target) in registry.LOAD_ERRORS


def test_invalid_table_schema_is_skipped(tmp_path):
    target, _ = _copy_type(tmp_path)
    (target / 'schemas' / 'media.json').write_text(
        json.dumps({'fields': [{'name': 'x', 'type': 'not-a-type'}]}))
    registry.load_registry(extra_paths=[str(tmp_path)], include_plugins=False)
    assert 'camtrap_dp_1_0_2_copy' not in registry.REGISTRY


def test_drop_in_type_cannot_reference_files_outside_its_directory(tmp_path):
    target, manifest = _copy_type(tmp_path)
    manifest['resources']['media']['schema'] = (
        '../../../ckanext/rewi_schemas/package_types/'
        'camtrap_dp_1_0_2/schemas/media.json')
    _write_manifest(target, manifest)
    registry.load_registry(extra_paths=[str(tmp_path)], include_plugins=False)
    assert 'camtrap_dp_1_0_2_copy' not in registry.REGISTRY
    assert 'outside' in registry.LOAD_ERRORS[str(target)]


def test_duplicate_key_cannot_shadow_a_builtin(tmp_path):
    target, _ = _copy_type(tmp_path, key='rewi_operations_v1',
                           new_key='rewi_operations_v1')
    registry.load_registry(extra_paths=[str(tmp_path)], include_plugins=False)
    assert registry.REGISTRY['rewi_operations_v1'].source == 'builtin'
    assert 'duplicate' in registry.LOAD_ERRORS[str(target)]


def test_key_must_match_directory(tmp_path):
    target, manifest = _copy_type(tmp_path)
    manifest['key'] = 'something_else'
    _write_manifest(target, manifest)
    registry.load_registry(extra_paths=[str(tmp_path)], include_plugins=False)
    assert 'something_else' not in registry.REGISTRY


def test_unknown_package_check_is_rejected_unless_a_plugin_provides_it(
        tmp_path):
    target, manifest = _copy_type(tmp_path)
    manifest['package_checks'] = ['foreign_keys', 'custom_check']
    _write_manifest(target, manifest)
    registry.load_registry(extra_paths=[str(tmp_path)], include_plugins=False)
    assert 'camtrap_dp_1_0_2_copy' not in registry.REGISTRY

    ptype = registry.load_package_type(str(target), 'plugin',
                                       known_checks=['custom_check'])
    assert ptype.package_checks == ('foreign_keys', 'custom_check')


def test_manifest_field_typo_is_caught_at_load(tmp_path):
    target, manifest = _copy_type(tmp_path)
    manifest['taxon_field'] = {'resource': 'observations',
                               'field': 'scientific_name'}
    _write_manifest(target, manifest)
    registry.load_registry(extra_paths=[str(tmp_path)], include_plugins=False)
    assert 'camtrap_dp_1_0_2_copy' not in registry.REGISTRY


# -- template keys -----------------------------------------------------------

def test_resolve_type_role_key():
    ptype, role, text = registry.resolve_template(
        'camtrap_dp_1_0_2/observations')
    assert ptype.key == 'camtrap_dp_1_0_2'
    assert role == 'observations'
    assert json.loads(text)['fields'][0]['name'] == 'observationID'


def test_resolve_supplementary():
    assert registry.resolve_template('supplementary') == (
        None, 'supplementary', '')


@pytest.mark.parametrize('key', [
    '../x',
    '../../etc/passwd',
    '..',
    '/etc/passwd',
    'camtrap_dp_1_0_2/../legacy_table_v1/site_metadata_v1',
    'camtrap_dp_1_0_2/../../registry.py',
    'validation_templates/site_metadata_v1',
    'site_metadata_v1.json',
    'site_metadata_v1',  # bare stems went with legacy_table_v1
    'manifest.schema',
    'camtrap_dp_1_0_2/nonexistent',
    'nonexistent_type/deployments',
    'unvalidated',
    'unvalidated/blob',
    '',
    None,
])
def test_unknown_and_traversal_keys_are_rejected(key):
    with pytest.raises(registry.UnknownTemplateError):
        registry.resolve_template(key)


def test_template_choices_for_a_type_are_its_roles_plus_supplementary():
    values = [c['value'] for c in
              registry.template_choices('camtrap_dp_1_0_2')]
    assert values == ['camtrap_dp_1_0_2/deployments',
                      'camtrap_dp_1_0_2/media',
                      'camtrap_dp_1_0_2/observations',
                      'supplementary']


def test_template_choices_for_unvalidated_are_empty():
    assert registry.template_choices('unvalidated') == []


def test_template_choices_without_a_type_list_every_role():
    choices = registry.template_choices(None)
    assert {c['package_type'] for c in choices} == set(SHIPPED) | {''}


#: Shipped types with ``listed: false``: hidden from the form except for
#: sysadmins and datasets that already have the type.
UNLISTED = {'rewi_facility_v1'}


def test_type_choices_put_unvalidated_last():
    choices = registry.type_choices()
    assert choices[-1]['value'] == 'unvalidated'
    assert {c['value'] for c in choices[:-1]} == set(SHIPPED) - UNLISTED


def test_unlisted_types_are_flagged_but_still_known():
    assert {k for k, t in registry.REGISTRY.items() if not t.listed} == UNLISTED
    for key in UNLISTED:
        assert registry.is_known_type_key(key)
        assert registry.REGISTRY[key].to_dict()['listed'] is False


def test_unlisted_types_offered_to_sysadmins_and_to_their_own_datasets():
    every = {c['value'] for c in registry.type_choices(include_unlisted=True)}
    assert every - {'unvalidated'} == set(SHIPPED)
    kept = {c['value'] for c in registry.type_choices(keep='rewi_facility_v1')}
    assert 'rewi_facility_v1' in kept
    assert kept - {'rewi_facility_v1', 'unvalidated'} == set(SHIPPED) - UNLISTED


def test_sync_max_bytes_prefers_the_type_value():
    ptype = registry.REGISTRY['camtrap_dp_1_0_2']
    assert registry.sync_max_bytes(ptype, 5) == 10485760
    assert registry.sync_max_bytes(None, 5) == 5


def test_to_dict_has_no_filesystem_paths():
    for ptype in registry.REGISTRY.values():
        text = json.dumps(ptype.to_dict())
        assert registry.HERE not in text


# -- role from a file name (the form's pre-selection, resource_create) ------

PLOT_ROLES = sorted(SHIPPED['rewi_observational_1_0_0'])


@pytest.mark.parametrize('filename, stem', [
    ('surveys.csv', 'surveys'),
    ('Surveys.CSV', 'surveys'),
    ('C:\\data\\Camtrap Observations (2).csv', 'camtrap_observations'),
    ('/home/me/site-facilities.csv', 'site_facilities'),
    ('https://x.org/a/surveys.csv?dl=1#top', 'surveys'),
    ('survey  covariates', 'survey_covariates'),
    ('sites.csv.gz', 'sites_csv'),
    ('', ''),
    (None, ''),
])
def test_file_stem(filename, stem):
    assert registry.file_stem(filename) == stem


@pytest.mark.parametrize('filename, role', [
    ('surveys.csv', 'surveys'),
    ('Surveys.csv', 'surveys'),
    ('SURVEYS', 'surveys'),
    ('surveys_2025.csv', 'surveys'),
    ('2025-surveys.csv', 'surveys'),
    ('plot A surveys.csv', 'surveys'),
    ('Site Facilities.csv', 'site_facilities'),
    ('site-facilities.csv', 'site_facilities'),
    ('sampling_locations (1).csv', 'sampling_locations'),
    ('sites.2025.csv', 'sites'),
    ('sampling-location-groups_v2.csv', 'sampling_location_groups'),
    # "observations" only appears inside the longer matching role.
    ('opportunistic_observations_2025.csv', 'opportunistic_observations'),
    ('opportunistic-observations.csv', 'opportunistic_observations'),
    ('https://example.org/files/taxa.csv', 'taxa'),
])
def test_role_for_filename_matches(filename, role):
    assert registry.role_for_filename(filename, PLOT_ROLES) == role


@pytest.mark.parametrize('filename', [
    'data.csv',            # no role named
    'survey.csv',          # not a whole word: no singular/plural guessing
    'surveysite.csv',
    'sites_and_surveys.csv',  # two unrelated roles: ambiguous
    'datapackage.json',
    '',
    None,
])
def test_role_for_filename_gives_none(filename):
    assert registry.role_for_filename(filename, PLOT_ROLES) is None


def test_role_for_filename_treats_hyphens_in_role_names_alike():
    roles = SHIPPED['rewi_movement_v1']
    assert registry.role_for_filename('Reference Data.csv', roles) == \
        'reference-data'
    assert registry.role_for_filename('reference_data.csv', roles) == \
        'reference-data'
    assert registry.role_for_filename('gps-2024.csv', roles) == 'gps'


def test_default_role_tries_the_url_then_the_name():
    ptype = registry.get_type('rewi_observational_1_0_0')
    assert registry.default_role(ptype, url='surveys.csv',
                                 name='Observations') == 'surveys'
    assert registry.default_role(ptype, url='upload.csv',
                                 name='Observations') == 'observations'
    assert registry.default_role(ptype, url='', name='') is None
    assert registry.default_role(None, url='surveys.csv') is None


def test_default_role_needs_a_format_the_role_accepts():
    ptype = registry.get_type('rewi_observational_1_0_0')
    assert registry.default_role(ptype, url='surveys.pdf') is None
    assert registry.default_role(ptype, url='surveys.csv', fmt='PDF') is None
    assert registry.default_role(ptype, url='surveys', fmt='CSV') == 'surveys'
    assert registry.default_role(ptype, url='surveys') == 'surveys'
    assert registry.default_role(ptype, url='report.pdf',
                                 name='Surveys') is None


def test_template_choices_carry_the_role():
    choices = registry.template_choices('rewi_movement_v1')
    assert [c.get('role') for c in choices] == ['reference-data', 'gps', None]
