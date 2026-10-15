"""Home stat cards from whatever rewi_public_stats() returns (R24)."""
from ckanext.rewi_schemas.theme import stats


def test_flat_mapping_in_preferred_order():
    cards = stats.stat_cards({
        'species_detected': 212,
        'datasets': 1234,
        'projects': 56,
        'papers': 0,
        'states_covered': 31,
    })
    assert [c['key'] for c in cards] == [
        'datasets', 'projects', 'papers', 'states']
    assert cards[0] == {'key': 'datasets', 'label': 'Datasets',
                        'value': '1,234'}
    # Zero is shown, not hidden.
    assert cards[2]['value'] == '0'


def test_limit_and_nested_breakdowns_ignored():
    cards = stats.stat_cards({
        'datasets': 10,
        'datasets_by_tier': {'public': 4, 'meta_only': 6},
        'organizations': 3,
    }, limit=10)
    assert [c['key'] for c in cards] == ['datasets', 'organizations']


def test_wrapped_payload():
    cards = stats.stat_cards({'stats': {'n_datasets': 5}})
    assert cards == [{'key': 'datasets', 'label': 'Datasets', 'value': '5'}]


def test_list_payload():
    cards = stats.stat_cards([
        {'key': 'fixes', 'label': 'GPS fixes', 'value': 1500000},
        {'label': 'No value'},
        {'title': 'Trap days', 'value': 1234.5},
        'junk',
    ])
    assert cards == [
        {'key': 'fixes', 'label': 'GPS fixes', 'value': '1,500,000'},
        {'key': 'trap days', 'label': 'Trap days', 'value': '1,234.5'},
    ]


def test_non_numbers_and_bools_are_skipped():
    assert stats.stat_cards({'datasets': 'many', 'projects': True}) == []


def test_empty_and_wrong_types_hide_cards():
    for value in (None, {}, [], 'x', 3):
        assert stats.stat_cards(value) == []


def test_default_limit_is_one_row():
    payload = {'datasets': 1, 'projects': 2, 'papers': 3,
               'organizations': 4, 'states': 5, 'species': 6}
    assert len(stats.stat_cards(payload)) == stats.MAX_CARDS
