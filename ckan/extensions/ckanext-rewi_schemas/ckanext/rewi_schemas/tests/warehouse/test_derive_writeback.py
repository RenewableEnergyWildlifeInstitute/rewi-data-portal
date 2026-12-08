# encoding: utf-8
# ruff: noqa: F811 (fixtures shared with test_ckan.py are imported by name)
"""The Warehouse side of fields filled from the data (architecture.md 4.7
and 5.3 step 7): facility codes and EIA aliases are resolved against
``core.facility``, and the promotion write-back uses the same blanks-only
merge as package validation, so it never overwrites the owner's values."""
import json

import pytest

from . import helpers
from .test_ckan import (_markers, camtrap_dataset, ckan_db,  # noqa: F401
                        no_redis, people, show, validate)

pytest.importorskip('ckan')

pytestmark = _markers()


def _alias(engine, facility_id, alias):
    import sqlalchemy as sa
    with engine.begin() as conn:
        conn.execute(sa.text(
            'INSERT INTO core.facility_alias (facility_id, alias) VALUES '
            '(CAST(:f AS uuid), :a)'), {'f': facility_id, 'a': alias})


def test_known_codes_resolve_codes_and_eia_aliases(warehouse):
    from ckanext.rewi_schemas.warehouse import facilities
    tx = helpers.add_facility(warehouse['loader'], 'SOL-TX-0042', -100.44,
                              31.453)
    ca = helpers.add_facility(warehouse['loader'], 'SOL-CA-0001', -115.0,
                              35.0)
    _alias(warehouse['loader'], ca, 'EIA-65511')
    # An alias naming two facilities is ambiguous: never used.
    _alias(warehouse['loader'], ca, 'SHARED')
    _alias(warehouse['loader'], tx, 'SHARED')
    with warehouse['loader'].connect() as conn:
        known = facilities.known_codes(
            conn, ['sol-tx-0042', 'EIA-65511', 'EIA-1', 'SHARED', ''])
    assert known == {'SOL-TX-0042': 'SOL-TX-0042',
                     'EIA-65511': 'SOL-CA-0001'}


def test_validation_uses_the_warehouse_for_facilities(
        camtrap_dataset, warehouse, no_redis):
    """No facility in the Warehouse: the code is left out, with a note."""
    dataset = camtrap_dataset()
    validate(dataset['id'])
    pkg = show(dataset['id'])
    assert not pkg.get('rewi_facilities')
    assert {'field': 'rewi_facilities', 'kind': 'unknown_facility',
            'values': ['SOL-TX-0042']} in json.loads(
                pkg['rewi_derived_notes'])


def test_write_back_keeps_owner_values(camtrap_dataset, warehouse,
                                       boundaries, no_redis):
    from ckanext.rewi_schemas.packages import derive
    helpers.add_facility(warehouse['loader'], 'SOL-TX-0042', -100.44, 31.453)
    dataset = camtrap_dataset(rewi_states=['NM'],
                              temporal_end='2024-12-31')
    validate(dataset['id'])
    assert no_redis['promote'], 'promotion did not run'
    pkg = show(dataset['id'])
    assert pkg['rewi_warehouse_load_id']
    # The owner's values survived both validation and the load.
    assert pkg['rewi_states'] == ['NM']
    assert pkg['temporal_end'] == '2024-12-31'
    # Blank ones were filled, and are marked as from the data.
    assert pkg['rewi_facilities'] == ['SOL-TX-0042']
    assert pkg['temporal_start'] == '2024-03-01'
    assert 'Canis latrans' in pkg['rewi_taxa']
    assert set(derive.derived_fields(pkg)) == {
        'rewi_facilities', 'temporal_start', 'rewi_taxa'}
    notes = json.loads(pkg['rewi_derived_notes'])
    assert {'field': 'rewi_states', 'kind': 'also',
            'values': ['TX']} in notes


def test_write_back_refines_derived_values(camtrap_dataset, warehouse,
                                           boundaries, no_redis,
                                           monkeypatch):
    """The load's matched names replace the raw ones while the field is
    still the derived value."""
    from ckanext.rewi_schemas.packages import derive
    from ckanext.rewi_schemas.warehouse import loader

    original = loader.summarise

    def matched(conn, ctx, result):
        original(conn, ctx, result)
        result.taxa = sorted(set(result.taxa) | {'Canis latrans latrans'})
    monkeypatch.setattr(loader, 'summarise', matched)
    dataset = camtrap_dataset()
    validate(dataset['id'])
    pkg = show(dataset['id'])
    assert 'Canis latrans latrans' in pkg['rewi_taxa']
    assert 'rewi_taxa' in derive.derived_fields(pkg)
