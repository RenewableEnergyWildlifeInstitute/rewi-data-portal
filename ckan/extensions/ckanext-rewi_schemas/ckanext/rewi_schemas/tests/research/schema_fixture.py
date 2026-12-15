# encoding: utf-8
"""Test copies of the dataset, project and paper schemas for CKAN tests.

The real schemas name validators that component ``access`` registers
(``rewi_tier_*``, ``rewi_generalize_spatial``, ...). These tests load only
``rewi_schemas``, ``rewi_research``, scheming and validation, so the copies
drop exactly those names; every validator and helper this component owns
(``rewi_can_link_project``, ``rewi_research_project_required``,
``rewi_project_choices``, ...) is exercised unchanged.

Without ``rewi_tier_to_private`` CKAN's ``private`` flag no longer follows
the tier, so tests that need a private dataset set ``private`` themselves.

Plain Python, so test_schema_files.py can check the copies without CKAN.
"""
import copy
import json
import os
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
EXT_DIR = os.path.dirname(os.path.dirname(HERE))
SCHEMA_DIR = os.path.join(EXT_DIR, 'schemas')
SCHEMAS = ('rewi_dataset.json', 'rewi_project.json', 'rewi_paper.json')

#: Validators provided by component access (build plan).
FOREIGN_VALIDATORS = frozenset([
    'rewi_tier_to_private',
    'rewi_tier_license',
    'rewi_tier_protected_fields',
    'rewi_aggregate_default',
    'rewi_generalize_spatial',
    'rewi_precision_default',
    'rewi_embargo_date_check',
    'rewi_embargo_reason_check',
    'rewi_contribution_consent_check',
    'rewi_require_upload_for_restricted',
])


def load(name):
    with open(os.path.join(SCHEMA_DIR, name), encoding='utf-8') as fh:
        return json.load(fh)


def _strip(value):
    return ' '.join(name for name in value.split()
                    if name not in FOREIGN_VALIDATORS)


def _strip_field(field):
    field = copy.deepcopy(field)
    for key in ('validators', 'output_validators'):
        if key in field:
            field[key] = _strip(field[key])
    for sub in field.get('repeating_subfields') or []:
        for key in ('validators', 'output_validators'):
            if key in sub:
                sub[key] = _strip(sub[key])
    return field


def build_schema(name):
    schema = load(name)
    for section in ('dataset_fields', 'resource_fields'):
        schema[section] = [_strip_field(f) for f in schema[section]]
    return schema


def build_presets():
    presets = load('rewi_presets.json')
    for preset in presets['presets']:
        preset['values'] = _strip_field(preset['values'])
    return presets


def _write(data, directory, name):
    path = os.path.join(directory, name)
    with open(path, 'w', encoding='utf-8') as fh:
        json.dump(data, fh)
    return path


def scheming_config():
    """(dataset_schemas, presets) values for ckan_config markers.

    scheming joins the part after ``module:`` onto the module directory with
    os.path.join, so an absolute path after the colon is used as is.
    """
    directory = tempfile.mkdtemp(prefix='rewi-research-')
    schemas = ' '.join(
        'ckanext.rewi_schemas:' + _write(build_schema(name), directory, name)
        for name in SCHEMAS)
    presets = _write(build_presets(), directory, 'rewi_presets.json')
    return (
        schemas,
        'ckanext.scheming:presets.json ckanext.validation:presets.json '
        'ckanext.rewi_schemas:' + presets,
    )
