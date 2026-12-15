# encoding: utf-8
"""A test copy of the dataset schema for the access tests.

``schemas/rewi_dataset.json`` names validators and a choices helper that
component research registers. These tests load rewi_access and
rewi_schemas, not rewi_research, so exactly those names are removed;
every access validator (tier, licence, aggregate use, spatial, uploads)
stays in place and is exercised. Plain Python, so it imports without
CKAN.
"""
import copy
import json
import os
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
EXT_DIR = os.path.dirname(os.path.dirname(HERE))
DATASET_SCHEMA = os.path.join(EXT_DIR, 'schemas', 'rewi_dataset.json')
PRESETS = os.path.join(EXT_DIR, 'schemas', 'rewi_presets.json')

#: Registered by component research, which these tests do not load.
FOREIGN_VALIDATORS = frozenset([
    'rewi_can_link_project',
    'rewi_research_project_required',
    'rewi_doi_tier_guard',
    'rewi_private_unlinked',
])
FOREIGN_HELPERS = frozenset(['rewi_project_choices'])
#: Display snippets of component research (the dataset's project link).
FOREIGN_DISPLAY_SNIPPETS = frozenset(['rewi_package_links.html'])
#: Validators this component must provide (checked by test_schema_contract).
ACCESS_VALIDATORS = frozenset([
    'rewi_tier_to_private',
    'rewi_tier_license',
    'rewi_tier_protected_fields',
    'rewi_aggregate_default',
    'rewi_generalize_spatial',
    'rewi_require_upload_for_restricted',
    'rewi_embargo_date_check',
    'rewi_embargo_reason_check',
    'rewi_contribution_consent_check',
])


def load(path):
    with open(path, encoding='utf-8') as fh:
        return json.load(fh)


def _strip(value):
    return ' '.join(name for name in value.split()
                    if name not in FOREIGN_VALIDATORS)


def _strip_field(field):
    field = copy.deepcopy(field)
    for key in ('validators', 'output_validators'):
        if key in field:
            field[key] = _strip(field[key])
    if field.get('display_snippet') in FOREIGN_DISPLAY_SNIPPETS:
        field['display_snippet'] = None
    if field.get('choices_helper') in FOREIGN_HELPERS:
        del field['choices_helper']
        field['choices'] = []
    return field


def validator_names(schema):
    """Every validator named anywhere in a schema or presets file."""
    names = set()
    for section in ('dataset_fields', 'resource_fields'):
        for field in schema.get(section, []):
            for key in ('validators', 'output_validators'):
                names.update((field.get(key) or '').split())
    for preset in schema.get('presets', []):
        for key in ('validators', 'output_validators'):
            names.update((preset['values'].get(key) or '').split())
    return names


def _write(data, name):
    directory = tempfile.mkdtemp(prefix='rewi-access-')
    path = os.path.join(directory, name)
    with open(path, 'w', encoding='utf-8') as fh:
        json.dump(data, fh)
    return path


def scheming_config():
    """(dataset_schemas, presets) values for ckan_config markers."""
    schema = load(DATASET_SCHEMA)
    for section in ('dataset_fields', 'resource_fields'):
        schema[section] = [_strip_field(f) for f in schema[section]]
    presets = load(PRESETS)
    for preset in presets['presets']:
        preset['values'] = _strip_field(preset['values'])
    return (
        'ckanext.rewi_schemas:' + _write(schema, 'rewi_dataset_test.json'),
        'ckanext.scheming:presets.json ckanext.validation:presets.json '
        'ckanext.rewi_schemas:' + _write(presets, 'rewi_presets_test.json'),
    )
