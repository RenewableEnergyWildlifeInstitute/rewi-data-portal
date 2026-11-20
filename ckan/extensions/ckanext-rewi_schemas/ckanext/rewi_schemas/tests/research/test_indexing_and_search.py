# encoding: utf-8
"""Index keys, unified-search parameters and the papers CSV (plain Python)."""
import json
import os

import pytest

from ckanext.rewi_schemas.research import config as cfg
from ckanext.rewi_schemas.research import indexing, papers_csv, search_params

HERE = os.path.dirname(os.path.abspath(__file__))
L = cfg.list_key


# -- indexing ----------------------------------------------------------------

def test_list_keys_use_the_configured_prefix():
    assert L('research_projects') == 'vocab_research_projects'


@pytest.mark.parametrize('value,expected', [
    (None, []), ('', []), ('["a", "b", "a"]', ['a', 'b']),
    (['a', ' ', 'b'], ['a', 'b']), ('a; b|c,d\ne', ['a', 'b', 'c', 'd', 'e']),
    ('[not json', ['[not json']),
])
def test_as_list(value, expected):
    assert indexing.as_list(value) == expected


@pytest.mark.parametrize('value,expected', [
    ('2021', '2021'), ('2019-05-01', '2019'), ('', None), ('n/a', None),
    (2020, '2020')])
def test_year_of(value, expected):
    assert indexing.year_of(value) == expected


def test_paper_keys():
    doc = {
        'id': 'p1', 'type': 'paper', 'doi': 'https://doi.org/10.1234/ABC',
        'year': '2021', 'journal': 'Ecosphere', 'text': 'existing',
        'research_projects': json.dumps(['proj-1', 'proj-2']),
        'related_datasets': json.dumps(['ds-1']),
        'authors': json.dumps([{'name': 'Jane Doe', 'orcid': ''},
                               {'name': ''}, {'name': 'Bo Lee'}]),
    }
    indexing.index_keys(doc)
    assert doc[L('research_projects')] == ['proj-1', 'proj-2']
    assert doc[L('related_datasets')] == ['ds-1']
    assert doc['paper_doi'] == '10.1234/abc'
    assert doc['year'] == '2021'
    assert doc['text'] == ['existing', 'Jane Doe', 'Bo Lee', 'Ecosphere',
                           '10.1234/abc']
    # Raw JSON text never reaches Solr as one huge single value.
    for raw in ('authors', 'research_projects', 'related_datasets'):
        assert raw not in doc


def test_project_keys_resolve_member_names_to_ids():
    users = {'jdoe': 'user-1', 'bo': 'user-2'}
    doc = {'id': 'proj-1', 'type': 'project', 'start_date': '2019-04-01',
           'project_members': json.dumps([
               {'user': 'jdoe', 'role': 'PI'}, {'user': 'gone'},
               {'user': ''}, {'user': 'bo'}, {'user': 'jdoe'}]),
           'partner_orgs': json.dumps(['org-b']),
           'principal_investigator': 'Dr Jane Doe'}
    indexing.index_keys(doc, resolve_user=users.get)
    assert doc[L('project_member_ids')] == ['user-1', 'user-2']
    assert doc[L('partner_org_ids')] == ['org-b']
    assert doc[L('research_projects')] == ['proj-1']
    assert doc['year'] == '2019'
    # People are not a way to find a project (indexing.PEOPLE_KEYS).
    assert 'Dr Jane Doe' not in (doc.get('text') or [])
    assert 'principal_investigator' not in doc
    assert 'project_members' not in doc and 'partner_orgs' not in doc


def test_dataset_keys():
    doc = {'id': 'd1', 'type': 'dataset', 'research_project': 'proj-1',
           'temporal_start': '2018-06-01'}
    indexing.index_keys(doc)
    assert doc['research_project'] == 'proj-1'
    assert doc[L('research_projects')] == ['proj-1']
    assert doc['year'] == '2018'


def test_dataset_without_project_gets_no_empty_keys():
    doc = {'id': 'd1', 'type': 'dataset'}
    indexing.index_keys(doc)
    assert L('research_projects') not in doc
    assert 'year' not in doc


def test_taxa_and_states_are_indexed_one_term_per_value():
    doc = {'id': 'd1', 'type': 'dataset',
           'rewi_taxa': '["Canis latrans", "Puma concolor"]',
           'rewi_states': '["TX"]'}
    indexing.index_keys(doc)
    assert doc[L('rewi_taxa')] == ['Canis latrans', 'Puma concolor']
    assert doc[L('rewi_states')] == ['TX']
    # The JSON text would facet as one value per combination.
    assert 'rewi_taxa' not in doc and 'rewi_states' not in doc


def test_project_indexes_its_datasets_taxa_and_states():
    doc = {'id': 'p1', 'type': 'project', 'taxa_focus': '["Lynx rufus"]'}
    calls = []

    def fake_rollup(project_id, own_taxa):
        calls.append((project_id, own_taxa))
        return {'taxa': own_taxa + ['Canis latrans'], 'states': ['TX'],
                'methods': []}
    indexing.index_keys(doc, rollup=fake_rollup)
    assert calls == [('p1', ['Lynx rufus'])]
    assert doc[L('rewi_taxa')] == ['Lynx rufus', 'Canis latrans']
    assert doc[L('rewi_states')] == ['TX']


def test_invalid_doi_is_not_indexed():
    doc = {'id': 'p', 'type': 'paper', 'doi': 'not a doi'}
    indexing.index_keys(doc)
    assert 'paper_doi' not in doc


# -- search parameters -------------------------------------------------------

def test_all_tab_searches_all_three_types():
    params = search_params.build_search(q=' pronghorn ')
    assert params['q'] == 'pronghorn'
    assert params['fq'] == '+dataset_type:(dataset OR project OR paper)'
    assert params['include_private'] is True
    assert params['sort'] == 'score desc, metadata_modified desc'
    # Facets of architecture.md section 8, exactly; the list facets are
    # asked for under their one-term-per-value index keys.
    assert set(search_params.FACET_FIELDS) == {
        'dataset_type', 'organization', 'rewi_access_tier',
        'rewi_package_type', 'rewi_package_validation_status',
        'research_project', 'rewi_taxa', 'rewi_states', 'res_format',
        'tags', 'year', 'rewi_taxon_groups'}
    assert params['facet.field'] == [
        search_params.solr_field(f) for f in search_params.FACET_FIELDS]
    assert L('rewi_taxa') in params['facet.field']
    assert 'rewi_taxa' not in params['facet.field']


@pytest.mark.parametrize('tab,expected', [
    ('projects', '+dataset_type:project'), ('paper', '+dataset_type:paper'),
    ('datasets', '+dataset_type:dataset'), ('bogus', ''), (None, '')])
def test_tabs(tab, expected):
    fq = search_params.build_search(tab=tab)['fq']
    assert fq == ' '.join(filter(None, [search_params.all_types_fq(),
                                        expected]))


def test_extra_fq_can_only_narrow():
    fq = search_params.build_search(fq='dataset_type:group OR *:*')['fq']
    assert fq.startswith('+dataset_type:(dataset OR project OR paper) ')
    assert fq.endswith('+(dataset_type:group OR *:*)')


def test_filters_are_quoted_and_limited_to_facets():
    filters = search_params.facet_filters([
        ('tags', 'solar "farm"'), ('permission_labels', 'public'),
        ('q', 'x'), ('year', '')])
    assert filters == [('tags', 'solar "farm"')]
    fq = search_params.build_search(filters=filters)['fq']
    assert '+tags:"solar \\"farm\\""' in fq


def test_taxa_match_any_checked_value_other_facets_all():
    fq = search_params.build_search(filters=[
        ('rewi_taxa', 'Canis latrans'), ('rewi_states', 'TX'),
        ('rewi_taxa', 'Puma concolor'), ('rewi_states', 'WY')])['fq']
    assert '+({}:("Canis latrans" OR "Puma concolor"))'.format(
        L('rewi_taxa')) in fq
    assert '+{}:"TX"'.format(L('rewi_states')) in fq
    assert '+{}:"WY"'.format(L('rewi_states')) in fq


def test_public_facets_renames_list_keys_back():
    result = {'search_facets': {L('rewi_taxa'): {'title': L('rewi_taxa'),
                                                  'items': []}},
              'facets': {L('rewi_taxa'): {}}}
    search_params.public_facets(result)
    assert result['search_facets'] == {
        'rewi_taxa': {'title': 'rewi_taxa', 'items': []}}
    assert result['facets'] == {'rewi_taxa': {}}


def test_rows_and_start_are_bounded():
    params = search_params.build_search(rows='5000', start='-3')
    assert params['rows'] == search_params.MAX_ROWS
    assert params['start'] == 0
    assert search_params.build_search(rows='x')['rows'] == cfg.search_rows()


def test_bbox_goes_to_extras():
    params = search_params.build_search(ext_bbox='-110,30,-100,40')
    assert params['extras'] == {'ext_bbox': '-110,30,-100,40'}


def test_type_counts():
    facets = {'dataset_type': {'items': [
        {'name': 'dataset', 'count': 4}, {'name': 'paper', 'count': 2}]}}
    assert search_params.type_counts(facets) == {
        'all': 6, 'datasets': 4, 'projects': 0, 'papers': 2}


# -- papers CSV ---------------------------------------------------------------

def _csv():
    with open(os.path.join(HERE, 'fixtures', 'papers.csv'),
              encoding='utf-8') as fh:
        return fh.read()


def test_csv_rows():
    rows = papers_csv.read_text(_csv())
    assert [row.line for row in rows] == [2, 3]
    first = rows[0].paper
    assert rows[0].errors == []
    assert first['doi'] == '10.1002/jwmg.22001'
    assert first['authors'] == [
        {'name': 'Doe, J.', 'orcid': '', 'affiliation': ''},
        {'name': 'Smith, A.', 'orcid': '', 'affiliation': ''}]
    assert first['research_projects'] == ['PROJECT_REF']
    assert first['related_datasets'] == ['DATASET_REF']
    assert first['citation'].startswith('Doe, J. and Smith, A. (2021).')
    second = rows[1].paper
    assert 'doi' not in second and 'research_projects' not in second


def test_csv_row_errors_are_collected():
    rows = papers_csv.read_text('doi,title,year\nnot-a-doi,,21\n')
    errors = rows[0].errors
    assert any('Not a DOI' in e for e in errors)
    assert 'title is empty' in errors
    assert any('four digits' in e for e in errors)


def test_csv_without_title_column():
    with pytest.raises(papers_csv.CsvFormatError):
        papers_csv.read_text('doi,year\n10.1/x,2020\n')


def test_csv_blank_lines_are_skipped_and_header_case_ignored():
    rows = papers_csv.read_text('Title,YEAR\n,\nA paper,2020\n')
    assert len(rows) == 1 and rows[0].paper['year'] == '2020'


@pytest.mark.parametrize('ref,expected', [
    ('https://portal.example.org/dataset/my-data/', 'my-data'),
    ('my-data', 'my-data')])
def test_ref_from_url(ref, expected):
    assert papers_csv.ref_from_url(ref) == expected


def test_slugify():
    assert papers_csv.slugify('Birds & Solar: A study!', '2021') == \
        'birds-solar-a-study-2021'
    assert papers_csv.slugify('', '') == 'paper'
    assert len(papers_csv.slugify('x' * 300, '2021')) <= 100
