# encoding: utf-8
"""A test copy of ``schemas/rewi_dataset.json`` for the CKAN tests.

The real schema names validators that other components register
(``rewi_tier_*`` and ``rewi_generalize_spatial`` from access,
``rewi_can_link_project`` and ``rewi_research_project_required`` from
research, ...). Scheming resolves them by name when a dataset is validated,
so these tests, which load only ``rewi_schemas``, scheming and validation,
use the real schema with exactly those names removed. Everything this
component owns is exercised unchanged.

Plain Python on purpose: test_schema_files.py checks the real schema with it
without CKAN.
"""
import copy
import json
import os
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
EXT_DIR = os.path.dirname(os.path.dirname(HERE))
DATASET_SCHEMA = os.path.join(EXT_DIR, 'schemas', 'rewi_dataset.json')
PRESETS = os.path.join(EXT_DIR, 'schemas', 'rewi_presets.json')

#: Validators provided by other components (build plan: access, research).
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
    'rewi_can_link_project',
    'rewi_research_project_required',
    'rewi_doi_tier_guard',
    'rewi_private_unlinked',
    # Component dcat's guard (only sysadmins and the harvester may set
    # rewi_harvest_source). rewi_schemas registers it, but these tests set
    # the field directly to exercise the waivers; tests/dcat re-adds it.
    'rewi_harvest_source_guard',
])
#: Choices helpers provided by other components.
FOREIGN_HELPERS = frozenset(['rewi_project_choices'])


def load(path=DATASET_SCHEMA):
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
    if field.get('choices_helper') in FOREIGN_HELPERS:
        # scheming's select.html iterates the choices, so leave an empty
        # list rather than nothing.
        del field['choices_helper']
        field['choices'] = []
    return field


def build_schema():
    """The dataset schema minus other components' validators."""
    schema = load()
    for section in ('dataset_fields', 'resource_fields'):
        schema[section] = [_strip_field(f) for f in schema[section]]
    return schema


def build_presets():
    presets = load(PRESETS)
    for preset in presets['presets']:
        preset['values'] = _strip_field(preset['values'])
    return presets


def _write(data, name):
    directory = tempfile.mkdtemp(prefix='rewi-packages-')
    path = os.path.join(directory, name)
    with open(path, 'w', encoding='utf-8') as fh:
        json.dump(data, fh)
    return path


def scheming_config():
    """(dataset_schemas, presets) config values for ckan_config markers.

    scheming joins the part after ``module:`` onto the module directory with
    os.path.join, so an absolute path after the colon is used as is.
    """
    schema_path = _write(build_schema(), 'rewi_dataset_test.json')
    presets_path = _write(build_presets(), 'rewi_presets_test.json')
    return (
        'ckanext.rewi_schemas:' + schema_path,
        'ckanext.scheming:presets.json ckanext.validation:presets.json '
        'ckanext.rewi_schemas:' + presets_path,
    )
