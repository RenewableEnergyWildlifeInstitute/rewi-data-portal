# encoding: utf-8
"""REWI's sensitive-taxa list (access/sensitive_taxa.py): reading the CSV,
which rows cover which names, and the vendored copy. Plain Python; the
rule on dataset saves is tested in test_rules.py (TestSensitiveTaxa)."""
import os
import time

import pytest

from ckanext.rewi_schemas.access import sensitive_taxa as st

HEADER = 'scientificName,taxonRank,reason,status,addedInVersion\n'


def write(tmp_path, rows, name='sensitive-taxa.csv'):
    path = tmp_path / name
    path.write_text(HEADER + ''.join(row + '\n' for row in rows),
                    encoding='utf-8')
    return str(path)


@pytest.fixture
def listed(tmp_path):
    return write(tmp_path, [
        'Gopherus agassizii,species,Collected for the pet trade,active,1.1.0',
        'Glaucomys,genus,Isolated populations,active,1.1.0',
        'Myotis sodalis,species,Hibernacula,deprecated,1.1.0',
        'Tympanuchus cupido attwateri,subspecies,Lek sites,active,1.1.0',
    ])


def test_vendored_list_is_read_by_default():
    assert os.path.isfile(st.DEFAULT_PATH)
    with open(st.DEFAULT_PATH, encoding='utf-8') as fh:
        assert fh.readline() == HEADER
    assert st.path() == st.DEFAULT_PATH
    # Headers only until REWI scientists fill it in: nothing is blocked.
    assert st.matches(['Gopherus agassizii'], st.read(st.DEFAULT_PATH)) == []


def test_species_row(listed):
    rows = st.read(listed)
    assert st.matches(['Gopherus agassizii'], rows) == ['Gopherus agassizii']
    # Case and spacing do not matter; authors and subspecies are covered.
    assert st.matches(['gopherus  AGASSIZII', 'Gopherus agassizii (Cooper)',
                       'Gopherus agassizii ssp. x'], rows) == [
        'gopherus AGASSIZII', 'Gopherus agassizii (Cooper)',
        'Gopherus agassizii ssp. x']
    # Another species of the genus, or a name that only starts the same
    # letters, is not covered.
    assert st.matches(['Gopherus morafkai', 'Gopherus agassiziiformis'],
                      rows) == []


def test_genus_row_covers_every_species(listed):
    rows = st.read(listed)
    assert st.matches(['Glaucomys sabrinus', 'Glaucomys volans', 'Glaucomys',
                       'Odocoileus virginianus'], rows) == [
        'Glaucomys sabrinus', 'Glaucomys volans', 'Glaucomys']


def test_subspecies_row_covers_only_the_subspecies(listed):
    rows = st.read(listed)
    assert st.matches(['Tympanuchus cupido attwateri'], rows) == [
        'Tympanuchus cupido attwateri']
    assert st.matches(['Tympanuchus cupido'], rows) == []


def test_deprecated_rows_are_ignored(listed):
    assert st.matches(['Myotis sodalis'], st.read(listed)) == []


def test_empty_list_blocks_nothing(tmp_path):
    rows = st.read(write(tmp_path, []))
    assert rows == []
    assert st.matches(['Gopherus agassizii', 'Glaucomys volans'], rows) == []


def test_no_taxa_needs_no_list():
    assert st.matches([], None) == []
    assert st.matches(['', None], None) == []


def test_unreadable_list_is_an_error_not_an_empty_list(tmp_path):
    with pytest.raises(st.ListUnavailable):
        st.entries(str(tmp_path / 'missing.csv'))
    bad = tmp_path / 'bad.csv'
    bad.write_text('name,rank\nGopherus agassizii,species\n')
    with pytest.raises(st.ListUnavailable):
        st.entries(str(bad))


def test_changes_are_picked_up(tmp_path):
    path = write(tmp_path, [])
    assert st.entries(path) == []
    time.sleep(0.01)
    write(tmp_path, ['Gopherus agassizii,species,,active,1.1.0'])
    os.utime(path, ns=(time.time_ns(), time.time_ns() + 10 ** 9))
    assert [e.name for e in st.entries(path)] == ['gopherus agassizii']
