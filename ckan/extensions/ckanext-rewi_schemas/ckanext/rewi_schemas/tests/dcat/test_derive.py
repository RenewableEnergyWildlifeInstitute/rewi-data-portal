# encoding: utf-8
"""States, taxa and DOIs from harvested metadata (plain Python)."""
import pytest

from ckanext.rewi_schemas.dcat import derive


@pytest.mark.parametrize('value,expected', [
    ('Texas', ['TX']),
    ('TX', ['TX']),
    ('US-TX', ['TX']),
    ('48', ['TX']),
    ('48453', ['TX']),
    ('FIPS 06', ['CA']),
    ('fips:06037', ['CA']),
    ('https://www2.census.gov/geo/tiger/state/41', ['OR']),
    ('Travis County, Texas', ['TX']),
    ('Austin, TX 78701', ['TX']),
    ('Benton County, Washington', ['WA']),
    ('Washington, DC', ['DC']),
    ('West Virginia and Virginia', ['WV', 'VA']),
    ('Arkansas', ['AR']),
    ('Kansas City, MO', ['MO']),
    ('Virginia Beach', []),
    ('New York City', ['NY']),
    ('Colorado; Wyoming; Colorado', ['CO', 'WY']),
    ('data in or near me', []),
    ('IN', ['IN']),
    ('99', []),
    ('', []),
    (None, []),
    ('Mexico', []),
])
def test_states_in_value(value, expected):
    assert derive.states_in_value(value) == expected


def test_states_from_values_keeps_first_seen_order():
    assert derive.states_from_values(['Utah', 'US-NV', None, 'Utah']) == \
        ['UT', 'NV']


def test_state_lookup():
    assert derive.state('tx').fips == '48'
    assert derive.state('ZZ') is None
    assert derive.BY_FIPS['72'].code == 'PR'
    assert len(derive.STATES) == 56


@pytest.mark.parametrize('keyword,expected', [
    ('Lasiurus cinereus', 'Lasiurus cinereus'),
    ('Odocoileus virginianus', 'Odocoileus virginianus'),
    ('Canis latrans', 'Canis latrans'),
    ('Antilocapra americana', 'Antilocapra americana'),
    ('Centrocercus urophasianus', 'Centrocercus urophasianus'),
    ('Branta canadensis maxima', 'Branta canadensis maxima'),
    ('Puma concolor subsp. coryi', 'Puma concolor subsp. coryi'),
    ('taxon:Lynx rufus', 'Lynx rufus'),
    ('scientificName = Aquila chrysaetos', 'Aquila chrysaetos'),
    ('Species: Tadarida brasiliensis', 'Tadarida brasiliensis'),
    ('Wildlife monitoring', None),
    ('Bird migration', None),
    ('Solar energy', None),
    ('Camera trap', None),
    ('Habitat use', None),
    ('Raptor surveys', None),
    ('bats', None),
    ('wind energy', None),
    ('', None),
    (None, None),
])
def test_taxon_from_keyword(keyword, expected):
    assert derive.taxon_from_keyword(keyword) == expected


def test_taxa_from_keywords_dedupes():
    assert derive.taxa_from_keywords(
        ['bats', 'Lasiurus cinereus', 'taxon:Lasiurus cinereus']) == \
        ['Lasiurus cinereus']


@pytest.mark.parametrize('value,expected', [
    ('10.5066/P9EXAMPL', '10.5066/p9exampl'),
    ('https://doi.org/10.1002/jwmg.22001', '10.1002/jwmg.22001'),
    ('doi:10.1002/JWMG.22001.', '10.1002/jwmg.22001'),
    ('http://dx.doi.org/10.1371/journal.pone.0000001', '10.1371/journal.pone.0000001'),
    ('See (10.1000/xyz123)', '10.1000/xyz123'),
    ('USGS-1234', None),
    ('', None),
    (None, None),
])
def test_doi_in(value, expected):
    assert derive.doi_in(value) == expected
