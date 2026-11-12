# encoding: utf-8
"""Taxon groups of the Taxa filter (research/taxon_groups.py)."""
import pytest

from ckanext.rewi_schemas.research import taxon_groups as tg


@pytest.mark.parametrize('value,group', [
    ('Lasiurus cinereus', tg.BATS),
    ('Myotis lucifugus', tg.BATS),
    ('Aquila chrysaetos', tg.BIRDS),
    ('Centrocercus urophasianus', tg.BIRDS),
    ('Canis latrans', tg.TERRESTRIAL_MAMMALS),
    ('Antilocapra americana', tg.TERRESTRIAL_MAMMALS),
    ('Megaptera novaeangliae', tg.MARINE_MAMMALS),
    ('Phrynosoma cornutum', tg.REPTILES),
    ('Anaxyrus woodhousii', tg.AMPHIBIANS),
    ('Oncorhynchus mykiss', tg.FISH),
    ('Danaus plexippus', tg.INVERTEBRATES),
    ('Artemisia tridentata', tg.VEGETATION),
    ('Vegetation', tg.VEGETATION),
    ('Biocrust', tg.SOILS),
    ('Microclimate', tg.MICROCLIMATES),
    ('Chiroptera', tg.BATS),
    ('Unknownia mysteriosa', tg.UNCLASSIFIED),
    ('', tg.UNCLASSIFIED),
])
def test_classify(value, group):
    assert tg.classify(value) == group


def test_group_paths_include_parents_once():
    assert tg.group_paths(['Lasiurus cinereus', 'Canis latrans',
                           'Aquila chrysaetos']) == [
        'Mammals', 'Mammals/Bats', 'Mammals/Terrestrial Mammals', 'Birds']


def test_every_group_is_one_of_the_eleven():
    assert len(tg.GROUPS) == 11
    assert set(tg.RANKS.values()) <= set(tg.GROUPS)
    assert set(tg.ALIASES.values()) <= set(tg.GROUPS)


def test_order_and_labels():
    paths = ['Vegetation', 'Mammals/Bats', 'Birds', 'Mammals',
             tg.UNCLASSIFIED, 'Amphibians']
    assert sorted(paths, key=tg.order_key) == [
        'Amphibians', 'Birds', 'Mammals', 'Mammals/Bats', 'Vegetation',
        tg.UNCLASSIFIED]
    assert tg.label('Mammals/Marine Mammals') == 'Marine Mammals'
    assert tg.is_topic('vegetation') and not tg.is_topic('Canis latrans')
