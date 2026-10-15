# encoding: utf-8
"""Export -> parse round trip for every ``roundtrip: true`` crosswalk row.

A record serialised with ``dcat_us_3 rewi_dcat`` and parsed back with the
same profiles must give the same value for each field the crosswalk marks
as round-trippable. This is what lets one REWI portal harvest another (or a
test instance harvest production) without losing the REWI fields.
"""
import pytest

from ckanext.rewi_schemas.dcat import crosswalk

from .conftest import ckan_markers

pytestmark = ckan_markers()


def normalise(field, value):
    if value in (None, '', []):
        return None
    if field in ('rewi_states', 'rewi_taxa', 'related_datasets'):
        if isinstance(value, str):
            from ckanext.rewi_schemas.dcat.harvest import as_list
            value = as_list(value)
        return sorted(value)
    if field == 'doi':
        return value.lower()
    if field in ('temporal_start', 'temporal_end'):
        return str(value)[:10]
    return value


def field_value(dataset_dict, field):
    from ckanext.rewi_schemas.dcat.profiles import get_value
    return get_value(dataset_dict, field)


def assert_round_trip(original, parsed, fields):
    compared = []
    for field in fields:
        expected = normalise(field, field_value(original, field))
        if expected is None:
            continue
        assert normalise(field, field_value(parsed, field)) == expected, field
        compared.append(field)
    return compared


@pytest.fixture
def full_dataset(make_dataset, make_project):
    from ckan.tests import helpers
    project = make_project()
    pkg = make_dataset(
        tier='meta_only',
        research_project=project['id'],
        rewi_states=['TX', 'NM'],
        rewi_taxa=['Odocoileus virginianus', 'Canis latrans'],
        temporal_start='2021-03-01',
        temporal_end='2022-02-28',
        contact_name='Field Lead',
        contact_email='lead@example.org',
        tags=[{'name': 'camera trap'}],
    )
    return helpers.call_action('package_show', id=pkg['id'])


def test_dataset_round_trip(full_dataset, serialize, parse):
    _graph, text = serialize(full_dataset)
    (parsed,) = parse(text)
    fields = crosswalk.get().roundtrip_fields()
    compared = assert_round_trip(full_dataset, parsed, fields)
    # Every dataset-level round-trip row was exercised.
    assert set(compared) >= {
        'rewi_access_tier', 'rewi_package_type', 'research_project',
        'rewi_states', 'rewi_taxa', 'rewi_package_validation_status',
        'temporal_start', 'temporal_end', 'license_id', 'title', 'notes',
        'contact_name', 'contact_email'}
    # Taxa travel as keywords too, but come back only as rewi_taxa.
    tags = {t['name'] for t in parsed.get('tags', [])}
    assert tags == {'camera trap'}


def test_paper_round_trip(make_dataset, make_paper, serialize, parse):
    from ckan.tests import helpers
    cited = make_dataset()
    paper = make_paper(related_datasets=[cited['id']],
                       rewi_taxa=['Lasiurus cinereus'])
    paper = helpers.call_action('package_show', id=paper['id'])
    _graph, text = serialize(paper)
    (parsed,) = parse(text, dataset_type='paper')
    compared = assert_round_trip(paper, parsed,
                                 crosswalk.get().roundtrip_fields())
    assert {'doi', 'related_datasets', 'rewi_taxa', 'license_id'} <= \
        set(compared)


def test_rows_not_round_tripped_are_documented():
    """A row may opt out of the round trip only with a reason in notes."""
    for row in crosswalk.get().rows:
        if not row.roundtrip:
            assert len(row.notes) > 10, row.rewi_field
