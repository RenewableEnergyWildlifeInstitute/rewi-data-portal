# encoding: utf-8
"""rewi_facility_v1's eia_plant_code column, against the REWI standards'
site_facilities.eiaPlantCode. Plain Python, like test_registry.py."""
import os

import pytest

from ckanext.rewi_schemas import registry

EXAMPLE_EIA = 999042


@pytest.fixture(autouse=True)
def builtin_registry():
    registry.load_registry(extra_paths=[], include_plugins=False)
    yield registry.REGISTRY


def _facilities_spec():
    return registry.REGISTRY['rewi_facility_v1'].resources['facilities']


def test_eia_plant_code_matches_the_standard():
    fields = {f['name']: f for f in _facilities_spec().descriptor()['fields']}
    eia = fields['eia_plant_code']
    standard = registry.REGISTRY['rewi_solar_observational_1_0_0'].resources[
        'site_facilities'].descriptor()
    expected = {f['name']: f for f in standard['fields']}['eiaPlantCode']
    assert eia['type'] == expected['type'] == 'integer'
    for bound in ('minimum', 'maximum'):
        assert eia['constraints'][bound] == expected['constraints'][bound]
    assert (eia['constraints']['minimum'],
            eia['constraints']['maximum']) == (1, 999999)
    assert not eia['constraints'].get('required')
    assert eia['constraints']['unique'] is True


@pytest.mark.parametrize('value,ok', [
    ('', True), ('1', True), ('999999', True), ('0', False),
    ('1000000', False), ('12.5', False), ('EIA-65511', False)])
def test_eia_plant_code_values(tmp_path, value, ok):
    from frictionless import Resource, Schema
    source = os.path.join(registry.REGISTRY['rewi_facility_v1'].example_dir,
                          'facilities.csv')
    with open(source, encoding='utf-8') as fh:
        lines = fh.read().split('\n')
    marker = ',{},'.format(EXAMPLE_EIA)
    assert lines[1].count(marker) == 1
    lines[1] = lines[1].replace(marker, ',{},'.format(value))
    with open(str(tmp_path / 'facilities.csv'), 'w', encoding='utf-8') as fh:
        fh.write('\n'.join(lines))
    report = Resource('facilities.csv', basepath=str(tmp_path),
                      schema=Schema.from_descriptor(
                          _facilities_spec().descriptor())).validate()
    assert report.valid is ok, report.flatten(['rowNumber', 'type', 'note'])


def test_eia_plant_code_is_unique_within_a_package(tmp_path):
    from frictionless import Resource, Schema
    source = os.path.join(registry.REGISTRY['rewi_facility_v1'].example_dir,
                          'facilities.csv')
    with open(source, encoding='utf-8') as fh:
        lines = fh.read().split('\n')
    # The Wyoming row gets the Texas row's code (its footprint is empty).
    lines[2] = lines[2].replace('-107.2200,,,', '-107.2200,,{},'.format(
        EXAMPLE_EIA))
    with open(str(tmp_path / 'facilities.csv'), 'w', encoding='utf-8') as fh:
        fh.write('\n'.join(lines))
    report = Resource('facilities.csv', basepath=str(tmp_path),
                      schema=Schema.from_descriptor(
                          _facilities_spec().descriptor())).validate()
    assert [e[1] for e in report.flatten(['rowNumber', 'type'])] == [
        'unique-error']
