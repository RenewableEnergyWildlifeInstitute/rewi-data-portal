# encoding: utf-8
"""Dataset fields filled from the data (packages/derive.py, architecture.md
4.7): the manifest ``derive:`` block, derivation from files, the
blanks-only merge and its notes. Plain Python, like test_registry.py; the
facility lookup is a dict instead of the Warehouse."""
import csv
import json
import os
import shutil

import pytest

from ckanext.rewi_schemas import registry
from ckanext.rewi_schemas.packages import derive, validation

KNOWN = {'SOL-TX-0042': 'SOL-TX-0042', 'WND-WY-0007': 'WND-WY-0007',
         'EIA-65511': 'SOL-CA-0001'}


def lookup(references):
    return {r.upper(): KNOWN[r.upper()] for r in references
            if r.upper() in KNOWN}


def unavailable(references):
    raise derive.LookupUnavailable('no Warehouse')


@pytest.fixture(autouse=True)
def builtin_registry():
    registry.load_registry(extra_paths=[], include_plugins=False)
    yield registry.REGISTRY


def example_paths(key, tmp_path=None, edit=None):
    """role -> path of a type's example, optionally with one file edited:
    ``edit = (role, function(rows) -> rows)``."""
    ptype = registry.REGISTRY[key]
    paths = {f.role: f.path for f in validation.example_files(ptype)}
    if edit:
        role, change = edit
        with open(paths[role], encoding='utf-8') as fh:
            reader = csv.DictReader(fh)
            header, rows = reader.fieldnames, list(reader)
        target = str(tmp_path / (role + '.csv'))
        with open(target, 'w', newline='', encoding='utf-8') as fh:
            writer = csv.DictWriter(fh, header)
            writer.writeheader()
            writer.writerows(change(rows))
        paths[role] = target
    return ptype, paths


# -- manifest -----------------------------------------------------------------

def test_defaults_come_from_the_extent_keys():
    camtrap = registry.REGISTRY['camtrap_dp_1_0_2']
    assert camtrap.derive['rewi_states'] == camtrap.spatial_extent
    assert camtrap.derive['rewi_taxa'] == camtrap.taxon_field
    assert camtrap.derive['temporal'] == camtrap.temporal_extent
    assert camtrap.derive['rewi_facilities']['field'] == 'deploymentGroups'
    assert registry.REGISTRY['rewi_solar_observational_1_0_0'].derive[
        'rewi_facilities'] == {'resource': 'site_facilities',
                               'field': 'eiaPlantCode', 'as': 'eia'}
    # No taxon column, no taxa.
    assert 'rewi_taxa' not in registry.REGISTRY['rewi_operations_v1'].derive
    assert camtrap.to_dict()['derive'] == camtrap.derive


def test_false_switches_a_default_off():
    assert registry.derive_specs({
        'spatial_extent': {'resource': 'a', 'lat': 'y', 'lon': 'x'},
        'derive': {'rewi_states': False}}) == {}


def _copy_type(tmp_path, key='rewi_operations_v1'):
    source = registry.REGISTRY[key].base_dir
    target = tmp_path / key
    shutil.copytree(source, str(target))
    return target


def test_derive_naming_an_unknown_column_is_refused(tmp_path):
    target = _copy_type(tmp_path)
    manifest = target / 'package_type.yaml'
    text = manifest.read_text(encoding='utf-8').replace(
        'field: facility_code}', 'field: no_such_column}')
    manifest.write_text(text, encoding='utf-8')
    with pytest.raises(registry.InvalidPackageTypeError):
        registry.load_package_type(str(target))


def test_derive_with_an_unknown_key_is_refused(tmp_path):
    target = _copy_type(tmp_path)
    manifest = target / 'package_type.yaml'
    manifest.write_text(manifest.read_text(encoding='utf-8').replace(
        'derive:\n', 'derive:\n  spatial: {resource: schedule}\n'),
        encoding='utf-8')
    with pytest.raises(registry.InvalidPackageTypeError):
        registry.load_package_type(str(target))


# -- derivation -------------------------------------------------------------

def test_camtrap_example():
    ptype, paths = example_paths('camtrap_dp_1_0_2')
    derived = derive.derive(ptype, paths, lookup)
    assert derived.values == {
        'rewi_states': ['TX'],
        'rewi_taxa': ['Canis latrans', 'Odocoileus virginianus',
                      'Sylvilagus floridanus'],
        'temporal_start': '2024-03-01', 'temporal_end': '2024-04-12',
        'rewi_facilities': ['SOL-TX-0042']}
    assert derived.notes == []
    assert derived.fields == set(derive.FIELDS)


def test_solar_observational_example_without_the_warehouse():
    """rewi_solar_observational_1_0_0 was not warehoused when this was written: the
    fields come from the files alone."""
    ptype, paths = example_paths('rewi_solar_observational_1_0_0')
    derived = derive.derive(ptype, paths, lookup)
    assert derived.values == {
        'rewi_states': ['CA'], 'rewi_taxa': ['Gopherus agassizii'],
        'temporal_start': '2023-03-02', 'temporal_end': '2023-03-02'}
    # The example's plant has no EIA code yet: nothing to name.
    assert derived.notes == []


def test_solar_observational_eia_plant_code_is_only_suggested(tmp_path):
    # eiaPlantCode is rewi:sensitive: the resolved facility goes to an
    # owner-only note, never to the public rewi_facilities field.
    def with_eia(rows):
        rows[0].update(eiaStatus='assigned', eiaPlantCode='65511')
        return rows
    ptype, paths = example_paths('rewi_solar_observational_1_0_0', tmp_path,
                                 ('site_facilities', with_eia))
    assert ('site_facilities', 'eiaPlantCode') in ptype.protected_fields
    derived = derive.derive(ptype, paths, lookup)
    assert 'rewi_facilities' not in derived.values
    assert [(n['kind'], n['values']) for n in derived.notes] == [
        (derive.SUGGESTED_FACILITY, ['SOL-CA-0001'])]


def test_facility_from_an_unprotected_column_is_filled(tmp_path):
    ptype, paths = example_paths('rewi_operations_v1', tmp_path)
    codes = {'WND-WY-0007': 'WND-WY-0007', 'SOL-TX-0042': 'SOL-TX-0042'}
    derived = derive.derive(ptype, paths,
                            lambda refs: {r.upper(): codes.get(r.upper()) for r in refs})
    assert derived.values.get('rewi_facilities')


def test_unknown_eia_plant_code_is_skipped_with_a_note(tmp_path):
    def with_eia(rows):
        rows[0].update(eiaStatus='assigned', eiaPlantCode='424242')
        return rows
    ptype, paths = example_paths('rewi_solar_observational_1_0_0', tmp_path,
                                 ('site_facilities', with_eia))
    derived = derive.derive(ptype, paths, lookup)
    assert 'rewi_facilities' not in derived.values
    assert derived.notes == [{'field': 'rewi_facilities',
                              'kind': 'unknown_facility',
                              'values': ['EIA-424242']}]


def test_facilities_without_the_warehouse_are_unchecked():
    ptype, paths = example_paths('camtrap_dp_1_0_2')
    derived = derive.derive(ptype, paths, unavailable)
    assert 'rewi_facilities' not in derived.values
    assert derived.notes == [{'field': 'rewi_facilities',
                              'kind': 'facility_unchecked', 'values': []}]
    # Everything else still comes from the files.
    assert derived.values['rewi_states'] == ['TX']


def test_points_in_two_states_and_outside_every_state(tmp_path):
    def spread(rows):
        rows.append(dict(rows[0], latitude='32.30',
                         longitude='-106.75'))                  # NM
        rows.append(dict(rows[0], latitude='45.0',
                         longitude='-30.0'))                    # Atlantic
        return rows
    ptype, paths = example_paths('camtrap_dp_1_0_2', tmp_path,
                                 ('deployments', spread))
    derived = derive.derive(ptype, paths, lookup, keys=['rewi_states'])
    assert derived.values == {'rewi_states': ['NM', 'TX']}
    assert derived.fields == {'rewi_states'}


def test_taxa_are_cleaned_and_capped(tmp_path, monkeypatch):
    monkeypatch.setattr(derive, 'max_taxa', lambda: 2)

    def names(rows):
        for row, name in zip(rows, ['  Canis   latrans ', 'Lynx rufus',
                                    'Puma concolor', '']):
            row['scientificName'] = name
        return rows
    ptype, paths = example_paths('camtrap_dp_1_0_2', tmp_path,
                                 ('observations', names))
    derived = derive.derive(ptype, paths, lookup, keys=['rewi_taxa'])
    assert derived.values['rewi_taxa'] == ['Canis latrans', 'Lynx rufus']


def test_missing_files_are_skipped():
    ptype = registry.REGISTRY['camtrap_dp_1_0_2']
    derived = derive.derive(ptype, {'deployments': '/no/such/file.csv'},
                            lookup)
    assert derived.values == {} and derived.fields == set()


def test_eia_alias():
    from ckanext.rewi_schemas.warehouse.facilities import eia_alias
    assert eia_alias('65511') == 'EIA-65511'
    assert eia_alias('65511.0') == 'EIA-65511'
    assert eia_alias('eia-65511') == 'EIA-65511'
    for bad in ('', None, '0', '12.5', 'SOL-TX-0042', 'nan'):
        assert eia_alias(bad) is None


# -- merging ------------------------------------------------------------------

def found(**values):
    return derive.Derived(values=values, fields=set(values))


def apply(pkg, patch):
    pkg = dict(pkg, **patch)
    for key in (derive.RECORD_FIELD, derive.NOTES_FIELD):
        if key in patch:
            pkg[key] = json.loads(patch[key])
    return pkg


def test_blank_fields_are_filled_and_recorded():
    patch = derive.merge({}, found(rewi_states=['TX', 'NM'],
                                   temporal_start='2024-03-01'))
    assert patch['rewi_states'] == ['TX', 'NM']
    assert patch['temporal_start'] == '2024-03-01'
    pkg = apply({}, patch)
    assert sorted(derive.derived_fields(pkg)) == ['rewi_states',
                                                  'temporal_start']


def test_a_user_value_is_never_overwritten_and_gets_a_note():
    pkg = {'rewi_states': ['TX']}
    patch = derive.merge(pkg, found(rewi_states=['TX', 'NM']))
    assert 'rewi_states' not in patch
    pkg = apply(pkg, patch)
    assert pkg[derive.NOTES_FIELD] == [
        {'field': 'rewi_states', 'kind': 'also', 'values': ['NM']}]
    assert derive.derived_fields(pkg) == []


def test_a_derived_value_is_refreshed_while_unchanged():
    pkg = apply({}, derive.merge({}, found(rewi_taxa=['Canis latrans'])))
    patch = derive.merge(pkg, found(rewi_taxa=['Canis latrans',
                                               'Lynx rufus']))
    assert patch['rewi_taxa'] == ['Canis latrans', 'Lynx rufus']
    pkg = apply(pkg, patch)
    assert derive.derived_fields(pkg) == ['rewi_taxa']


def test_an_edited_derived_value_becomes_the_owners():
    pkg = apply({}, derive.merge({}, found(rewi_states=['TX'],
                                           temporal_end='2024-04-12')))
    # The owner edits one of them on the form.
    pkg['rewi_states'] = ['TX', 'OK']
    assert derive.derived_fields(pkg) == ['temporal_end']
    patch = derive.merge(pkg, found(rewi_states=['TX', 'NM'],
                                    temporal_end='2024-05-01'))
    assert 'rewi_states' not in patch
    assert patch['temporal_end'] == '2024-05-01'
    pkg = apply(pkg, patch)
    assert pkg['rewi_states'] == ['TX', 'OK']
    assert 'rewi_states' not in pkg[derive.RECORD_FIELD]
    assert pkg[derive.NOTES_FIELD] == [
        {'field': 'rewi_states', 'kind': 'also', 'values': ['NM']}]
    # And a later refresh still leaves it alone.
    again = derive.merge(pkg, found(rewi_states=['NM']))
    assert 'rewi_states' not in again


def test_an_unchanged_result_patches_nothing():
    pkg = apply({}, derive.merge({}, found(rewi_states=['TX'])))
    assert derive.merge(pkg, found(rewi_states=['TX'])) == {}


def test_comparison_ignores_order_case_and_spacing():
    pkg = apply({}, derive.merge({}, found(rewi_facilities=['SOL-TX-0042',
                                                            'WND-WY-0007'])))
    pkg['rewi_facilities'] = json.dumps(['wnd-wy-0007', ' SOL-TX-0042'])
    assert derive.derived_fields(pkg) == ['rewi_facilities']


def test_nothing_found_leaves_the_field_and_its_record():
    pkg = apply({}, derive.merge({}, found(rewi_taxa=['Canis latrans'])))
    patch = derive.merge(pkg, derive.Derived(fields={'rewi_taxa'}))
    assert patch == {}


def test_date_notes():
    pkg = {'temporal_start': '2024-03-15', 'temporal_end': '2024-03-20'}
    patch = derive.merge(pkg, found(temporal_start='2024-03-01',
                                    temporal_end='2024-04-12'))
    assert json.loads(patch[derive.NOTES_FIELD]) == [
        {'field': 'temporal_start', 'kind': 'earlier',
         'values': ['2024-03-01']},
        {'field': 'temporal_end', 'kind': 'later', 'values': ['2024-04-12']}]
    # A user range that already covers the data needs no note.
    pkg = {'temporal_start': '2024-01-01', 'temporal_end': '2024-12-31'}
    assert derive.merge(pkg, found(temporal_start='2024-03-01',
                                   temporal_end='2024-04-12')) == {}


def test_notes_of_other_sources_are_kept_and_own_notes_replaced():
    pkg = {'rewi_states': ['TX'], 'rewi_facilities': ['SOL-TX-0042']}
    first = derive.Derived(values={'rewi_states': ['TX', 'NM']},
                           fields={'rewi_states', 'rewi_facilities'},
                           notes=[{'field': 'rewi_facilities',
                                   'kind': 'unknown_facility',
                                   'values': ['XX-1']}])
    pkg = apply(pkg, derive.merge(pkg, first))
    assert len(pkg[derive.NOTES_FIELD]) == 2
    # The Warehouse speaks only for the states it found.
    pkg = apply(pkg, derive.merge(pkg, found(rewi_states=['TX'])))
    assert pkg[derive.NOTES_FIELD] == [{'field': 'rewi_facilities',
                                        'kind': 'unknown_facility',
                                        'values': ['XX-1']}]


def test_long_notes_are_counted():
    pkg = {'rewi_taxa': ['Homo sapiens']}
    names = ['Taxon {:02d}'.format(i) for i in range(15)]
    patch = derive.merge(pkg, found(rewi_taxa=names))
    note = json.loads(patch[derive.NOTES_FIELD])[0]
    assert len(note['values']) == derive.MAX_NOTE_VALUES
    assert note['more'] == 5


def test_a_cleared_field_is_filled_again():
    pkg = apply({}, derive.merge({}, found(rewi_states=['TX'])))
    pkg['rewi_states'] = []
    assert derive.merge(pkg, found(rewi_states=['TX']))['rewi_states'] == [
        'TX']


def test_example_paths_are_untouched():
    """The edits above write copies, never the vendored examples."""
    ptype = registry.REGISTRY['rewi_solar_observational_1_0_0']
    with open(os.path.join(ptype.example_dir, 'site_facilities.csv'),
              encoding='utf-8') as fh:
        assert '65511' not in fh.read()
