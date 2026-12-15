# encoding: utf-8
"""The scheming schema, presets and config fragment, checked without CKAN.

Catches the mistakes that otherwise only show up when a container starts:
a field missing from the shared contract, a validator name nobody
registers, a ``run_on_*_sync`` key the validation fork does not read.
"""
import ast
import configparser
import os

import pytest

from . import schema_fixture

CKAN_DIR = os.path.abspath(os.path.join(schema_fixture.EXT_DIR, '..', '..',
                                        '..', '..'))
INI = os.path.join(CKAN_DIR, 'config', 'ckan.ini.d', '10-packages.ini')

#: Shared contract (build plan): dataset fields every component relies on.
CONTRACT_DATASET_FIELDS = {
    'rewi_access_tier', 'rewi_package_type', 'rewi_unvalidated_ack',
    'rewi_package_validation_status', 'rewi_package_validated_at',
    'rewi_allow_aggregate_use', 'rewi_location_precision',
    'rewi_spatial_exact', 'research_project', 'rewi_facilities', 'spatial',
    'temporal_start', 'temporal_end', 'rewi_taxa', 'rewi_states',
    'rewi_harvest_source', 'rewi_warehouse_load_id', 'contact_name',
    'contact_email',
}
CONTRACT_RESOURCE_FIELDS = {
    'validation_template', 'rewi_resource_role', 'schema',
    'validation_options', 'validation_status', 'validation_timestamp',
}

#: Validators registered by CKAN core, scheming and ckanext-validation that
#: the schema uses (presets from those packages bring their own).
THIRD_PARTY_VALIDATORS = {
    'ignore_missing', 'unicode_safe', 'strip_value', 'email_validator',
    'boolean_validator', 'package_version_validator', 'remove_whitespace',
    'scheming_required', 'scheming_choices', 'scheming_multiple_text',
    'scheming_load_json', 'isodate', 'convert_to_json_if_date',
}


def _own_validators():
    """Keys of validators.get_validators(), read from the source so this
    test does not need CKAN importable."""
    path = os.path.join(schema_fixture.EXT_DIR, 'validators.py')
    with open(path, encoding='utf-8') as fh:
        tree = ast.parse(fh.read())
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == 'get_validators':
            returned = [n for n in ast.walk(node) if isinstance(n, ast.Dict)]
            return {k.value for k in returned[0].keys}
    raise AssertionError('get_validators not found')


def _fields(schema, section):
    return {f['field_name']: f for f in schema[section]}


def _validator_names(*schemas_and_presets):
    names = set()
    for item in schemas_and_presets:
        for key in ('validators', 'output_validators'):
            names.update((item.get(key) or '').split())
    return names


@pytest.fixture(scope='module')
def schema():
    return schema_fixture.load()


@pytest.fixture(scope='module')
def presets():
    return {p['preset_name']: p['values']
            for p in schema_fixture.load(schema_fixture.PRESETS)['presets']}


def test_every_contract_field_is_present(schema):
    assert CONTRACT_DATASET_FIELDS <= set(_fields(schema, 'dataset_fields'))
    assert CONTRACT_RESOURCE_FIELDS <= set(_fields(schema, 'resource_fields'))


def test_validators_are_exactly_as_named_in_the_architecture(schema):
    fields = _fields(schema, 'dataset_fields')
    assert fields['rewi_access_tier']['preset'] == 'rewi_tier'
    assert fields['rewi_access_tier']['default'] == 'meta_only'
    # rewi_doi_tier_guard (component research, research/minting.py) keeps a
    # dataset with a published DOI from being made PRIVATE.
    # rewi_tier_protected_fields refuses PUBLIC for package types with
    # rewi:sensitive / rewi:generalize columns (architecture.md 4.4, 15).
    # rewi_private_unlinked (component research) refuses Private for a
    # dataset linked to a project or listed on a paper (architecture.md 7.2).
    assert fields['rewi_access_tier']['validators'] == (
        'scheming_required scheming_choices rewi_doi_tier_guard '
        'rewi_private_unlinked rewi_tier_to_private rewi_tier_license '
        'rewi_tier_protected_fields')
    assert 'rewi_aggregate_default' in \
        fields['rewi_allow_aggregate_use']['validators'].split()
    assert 'rewi_generalize_spatial' in \
        fields['rewi_location_precision']['validators'].split()
    assert fields['rewi_location_precision']['default'] == 'county'
    assert 'rewi_can_link_project' in \
        fields['research_project']['validators'].split()
    resources = _fields(schema, 'resource_fields')
    assert 'rewi_require_upload_for_restricted' in \
        resources['url']['validators'].split()


def test_core_visibility_field_is_removed(schema):
    fields = _fields(schema, 'dataset_fields')
    assert 'private' not in fields
    assert fields['owner_org']['form_snippet'] == 'rewi_organization.html'
    snippet = os.path.join(schema_fixture.EXT_DIR, 'templates', 'scheming',
                           'form_snippets', 'rewi_organization.html')
    with open(snippet, encoding='utf-8') as fh:
        text = fh.read()
    assert '{% block package_metadata_fields_visibility %}{% endblock %}' \
        in text


def test_every_validator_name_is_registered_by_someone(schema, presets):
    known = (_own_validators() | THIRD_PARTY_VALIDATORS
             | schema_fixture.FOREIGN_VALIDATORS)
    used = _validator_names(*schema['dataset_fields'],
                            *schema['resource_fields'], *presets.values())
    assert used - known == set()


def test_presets_define_the_three_rewi_presets(presets):
    assert {'rewi_tier', 'rewi_package_type', 'rewi_facility_codes'} <= \
        set(presets)
    tiers = [c['value'] for c in presets['rewi_tier']['choices']]
    assert tiers == ['public', 'meta_only', 'private']
    assert presets['rewi_package_type']['choices_helper'] == \
        'rewi_package_type_choices'


def test_presets_used_by_the_schema_exist(schema, presets):
    builtin = {'title', 'dataset_slug', 'tag_string_autocomplete',
               'dataset_organization', 'resource_url_upload',
               'resource_format_autocomplete', 'select', 'date',
               'multiple_text', 'resource_schema', 'validation_options',
               'hidden_in_form'}
    for section in ('dataset_fields', 'resource_fields'):
        for field in schema[section]:
            if 'preset' in field:
                assert field['preset'] in builtin | set(presets), field


def _template_dirs():
    """Every template folder this distribution ships: rewi_schemas' own
    and each component plugin's (access/templates, research/templates, ...).
    The dataset schema names snippets from several components; e.g. the
    research_project field's rewi_package_links.html belongs to research,
    with its helper."""
    ext = schema_fixture.EXT_DIR
    dirs = [os.path.join(ext, 'templates')]
    for name in sorted(os.listdir(ext)):
        folder = os.path.join(ext, name, 'templates')
        if os.path.isdir(folder):
            dirs.append(folder)
    return dirs


def test_form_snippets_named_by_the_schema_are_shipped(schema, presets):
    dirs = _template_dirs()
    for item in list(schema['dataset_fields']) + list(
            schema['resource_fields']) + list(presets.values()):
        for kind in ('form_snippet', 'display_snippet'):
            name = item.get(kind)
            if name and name.startswith('rewi_'):
                folder = kind.replace('_snippet', '_snippets')
                assert any(os.path.isfile(os.path.join(
                    d, 'scheming', folder, name)) for d in dirs), name


def test_test_schema_strips_only_foreign_names(schema):
    stripped = schema_fixture.build_schema()
    used = _validator_names(*stripped['dataset_fields'],
                            *stripped['resource_fields'])
    assert not used & schema_fixture.FOREIGN_VALIDATORS
    assert [f['field_name'] for f in stripped['dataset_fields']] == \
        [f['field_name'] for f in schema['dataset_fields']]


@pytest.mark.skipif(not os.path.isfile(INI),
                    reason='config fragment not in this checkout')
def test_config_fragment():
    parser = configparser.ConfigParser(interpolation=None)
    parser.read(INI)
    section = parser['app:main']
    assert section['ckanext.validation.run_on_create_async'] == 'true'
    assert section['ckanext.validation.run_on_update_async'] == 'true'
    assert section['rewi.validation.sync_max_bytes'] == '10485760'
    # The fork at ea14c1cbab50 reads no sync keys; setting one would be a
    # silent no-op that suggests otherwise.
    assert not [k for k in section if k.startswith('ckanext.validation.')
                and k.endswith('_sync')]
    assert 'rewi_dataset.json' in section['scheming.dataset_schemas']
    assert 'rewi_presets.json' in section['scheming.presets']
