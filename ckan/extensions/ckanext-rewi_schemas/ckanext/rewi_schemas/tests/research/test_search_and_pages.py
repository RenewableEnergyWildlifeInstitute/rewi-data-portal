# encoding: utf-8
"""Unified search, project summaries and pages, DOI prefill and the papers
CSV import against a real CKAN (pytest-ckan)."""
import os

import pytest

pytest.importorskip('ckan.tests.factories')

import ckan.plugins.toolkit as tk  # noqa: E402
from ckan.tests import helpers  # noqa: E402

from ckanext.rewi_schemas.research import (
    actions,  # noqa: E402
    crossref,  # noqa: E402
)
from ckanext.rewi_schemas.research import config as cfg  # noqa: E402

from .conftest import ckan_markers  # noqa: E402
from .test_identifiers import _work  # noqa: E402

pytestmark = ckan_markers()

HERE = os.path.dirname(os.path.abspath(__file__))


@pytest.fixture
def shared_keyword(world):
    """A dataset, a project and a paper that all mention 'pronghorn'."""
    dataset = world.make_dataset(world.alpha_editor, world.alpha,
                                 title='Pronghorn camera traps 2020')
    paper = world.make_paper(world.alpha_editor, world.alpha,
                             title='Pronghorn avoid fenced solar arrays',
                             research_projects=[world.project['id']],
                             related_datasets=[dataset['id']],
                             authors=[{'name': 'Wilhelmina Quillfeather'}])
    other = world.make_dataset(world.alpha_editor, world.alpha,
                               title='Sage grouse leks')
    return {'dataset': dataset, 'paper': paper, 'project': world.project,
            'other': other}


# -- rewi_search --------------------------------------------------------------

class TestUnifiedSearch(object):

    def test_all_three_types_ranked_together(self, world, shared_keyword):
        result = world.call('rewi_search', None, q='pronghorn')
        types = sorted(r['type'] for r in result['results'])
        assert types == ['dataset', 'paper', 'project']
        assert result['count'] == 3
        assert result['type_counts'] == {'all': 3, 'datasets': 1,
                                         'projects': 1, 'papers': 1}
        assert set(result['search_facets']) >= {'dataset_type',
                                                'research_project', 'year'}

    def test_tab_filters_but_counts_every_type(self, world, shared_keyword):
        result = world.call('rewi_search', None, q='pronghorn', tab='papers')
        assert [r['type'] for r in result['results']] == ['paper']
        assert result['tab'] == 'papers'
        assert result['type_counts']['all'] == 3

    def test_authors_are_searchable(self, world, shared_keyword):
        result = world.call('rewi_search', None, q='Quillfeather')
        assert [r['name'] for r in result['results']] == [
            shared_keyword['paper']['name']]

    def test_paper_doi_and_project_link_keys(self, world, shared_keyword):
        result = world.call('rewi_search', None, fq='{}:"{}"'.format(
            cfg.list_key('research_projects'), world.project['id']))
        names = {r['name'] for r in result['results']}
        assert names == {r['name'] for r in shared_keyword.values()}

    def test_facet_filters(self, world, shared_keyword):
        result = world.call('rewi_search', None, filters={
            'research_project': world.project['id']})
        assert {r['type'] for r in result['results']} == {'dataset'}
        assert result['count'] == 2

    def test_taxa_checklist_matches_any_and_keeps_every_taxon(
            self, world):
        world.make_dataset(world.alpha_editor, world.alpha, title='Cats',
                           rewi_taxa=['Puma concolor', 'Lynx rufus'])
        world.make_dataset(world.alpha_editor, world.alpha, title='Dogs',
                           rewi_taxa=['Canis latrans'])
        world.make_dataset(world.alpha_editor, world.alpha, title='Deer',
                           rewi_taxa=['Odocoileus hemionus'])
        # Datasets tab: the project inherits the taxa too (rollup.py).
        result = world.call('rewi_search', None, tab='datasets', filters={
            'rewi_taxa': ['Puma concolor', 'Canis latrans']})
        assert {r['title'] for r in result['results']} == {'Cats', 'Dogs'}
        # One value per taxon, and the ones not checked are still offered.
        taxa = {i['name']: i['count']
                for i in result['search_facets']['rewi_taxa']['items']}
        assert taxa == {'Puma concolor': 1, 'Lynx rufus': 1,
                        'Canis latrans': 1, 'Odocoileus hemionus': 1}

    def test_unknown_filter_fields_are_ignored(self, world, shared_keyword):
        everything = world.call('rewi_search', None)
        filtered = world.call('rewi_search', None, filters={
            'permission_labels': 'nothing'})
        assert filtered['count'] == everything['count']

    def test_private_records_stay_hidden(self, world):
        world.make_dataset(world.alpha_editor, world.alpha,
                           title='Secret pronghorn data',
                           rewi_access_tier='private', private=True)
        assert world.call('rewi_search', None, q='secret')['count'] == 0
        assert world.call('rewi_search', world.gamma_editor,
                          q='secret')['count'] == 0
        assert world.call('rewi_search', world.alpha_editor,
                          q='secret')['count'] == 1

    def test_search_page(self, app, world, shared_keyword):
        resp = app.get('/search', query_string={'q': 'pronghorn'})
        body = resp.body
        for key in ('dataset', 'paper', 'project'):
            assert shared_keyword[key]['title'] in body
        assert shared_keyword['other']['title'] not in body
        for item_type in ('dataset', 'project', 'paper'):
            assert 'data-type="{}"'.format(item_type) in body
        assert '3 results found' in body
        assert 'data-tab="papers"' in body

    def test_search_page_tab_and_facet_titles(self, app, world,
                                              shared_keyword):
        resp = app.get('/search', query_string={'q': 'pronghorn',
                                                'tab': 'projects'})
        assert world.project['title'] in resp.body
        assert shared_keyword['paper']['title'] not in resp.body
        resp = app.get('/search')
        # The research_project facet shows the project's title, not its id.
        assert 'Research projects' in resp.body
        assert world.project['title'] in resp.body

    def test_search_tabs_switch_the_type(self, app, world, shared_keyword):
        import re
        from html import unescape
        body = app.get('/search', query_string=[
            ('q', 'pronghorn'), ('tab', 'datasets'), ('page', '2')]).body
        links = {k: unescape(v) for v, k in re.findall(
            r'<a href="([^"]*)"[^>]*data-tab="(\w+)"', body)}
        # One tab parameter (replaced, not added), the query kept, the
        # page dropped.
        assert links['projects'] == '/search?q=pronghorn&tab=projects'
        assert links['all'] == '/search?q=pronghorn'
        body = app.get(links['projects']).body
        assert world.project['title'] in body
        assert shared_keyword['dataset']['title'] not in body

    def test_search_page_survives_a_bad_query(self, app, world):
        resp = app.get('/search', query_string={'q': 'title:"unbalanced'})
        assert resp.status_code == 200


# -- project summary and page -------------------------------------------------

@pytest.fixture
def hidden_dataset(world):
    """A private dataset of partner beta, linked to alpha's project."""
    return world.make_dataset(world.beta_editor, world.beta,
                              title='Beta private telemetry',
                              rewi_access_tier='private', private=True)


class TestProjectSummary(object):

    def test_private_dataset_is_counted_not_titled(self, world,
                                                   hidden_dataset):
        world.make_dataset(world.alpha_editor, world.alpha,
                           title='Alpha public counts')
        outsider = world.call('rewi_project_summary', world.outsider,
                              id=world.project['name'])
        assert outsider == {
            'id': world.project['id'], 'name': world.project['name'],
            'datasets': 1, 'restricted_datasets': 1, 'papers': 0,
            'restricted_papers': 0, 'restricted': 1}
        member = world.call('rewi_project_summary', world.beta_editor,
                            id=world.project['id'])
        assert member['datasets'] == 2 and member['restricted'] == 0

    def test_anonymous_may_ask_for_a_public_project(self, world):
        assert world.call('rewi_project_summary', None,
                          id=world.project['id'])['datasets'] == 0

    def test_private_project_is_not_summarised_for_outsiders(self, world):
        project = world.make_project(world.alpha_editor, world.alpha,
                                     rewi_access_tier='private', private=True)
        # E1: looks missing, not forbidden.
        with pytest.raises(tk.ObjectNotFound):
            world.call('rewi_project_summary', world.outsider,
                       id=project['id'])

    def test_unknown_project(self, world):
        with pytest.raises(tk.ObjectNotFound):
            world.call('rewi_project_summary', None, id='nope')

    def test_project_page(self, app, world, hidden_dataset, shared_keyword):
        resp = app.get('/project/{}'.format(world.project['name']))
        body = resp.body
        assert resp.status_code == 200
        assert shared_keyword['paper']['title'] in body
        assert hidden_dataset['title'] not in body
        # People are not shown; collaborating organizations are.
        assert world.listed['display_name'] not in body
        assert 'data-testid="project-people"' not in body
        assert world.beta['title'] in body
        # Warehouse and insights are not loaded: no empty sections.
        assert 'project-facilities' not in body
        assert 'project-effort' not in body
        # The datasets are on their own tab.
        body = app.get('/project/{}/datasets'.format(
            world.project['name'])).body
        assert shared_keyword['dataset']['title'] in body
        assert hidden_dataset['title'] not in body
        assert 'data-testid="restricted-datasets"' in body
        assert '1 restricted dataset is linked' in body

    def test_project_page_for_a_partner_member(self, app, world,
                                               hidden_dataset, token):
        resp = app.get('/project/{}/datasets'.format(world.project['name']),
                       headers=token(world.beta_editor))
        assert hidden_dataset['title'] in resp.body
        assert 'data-testid="restricted-datasets"' not in resp.body

    def test_paper_page(self, app, world, shared_keyword):
        paper = shared_keyword['paper']
        resp = app.get('/paper/{}'.format(paper['name']))
        assert 'data-testid="paper-citation"' in resp.body
        assert 'Wilhelmina Quillfeather' in resp.body
        assert world.project['title'] in resp.body
        assert shared_keyword['dataset']['title'] in resp.body

    def test_paper_page_counts_hidden_datasets(self, app, world,
                                               hidden_dataset):
        paper = world.make_paper(world.beta_editor, world.beta,
                                 related_datasets=[hidden_dataset['id']])
        resp = app.get('/paper/{}'.format(paper['name']))
        assert hidden_dataset['title'] not in resp.body
        assert '1 restricted record' in resp.body

    def test_dataset_page_still_renders(self, app, world, shared_keyword):
        resp = app.get('/dataset/{}'.format(
            shared_keyword['dataset']['name']))
        assert resp.status_code == 200
        assert shared_keyword['dataset']['title'] in resp.body

    def test_paper_form_has_doi_prefill(self, app, world, token):
        resp = app.get('/paper/new', headers=token(world.alpha_editor))
        assert 'data-module="rewi-doi-prefill"' in resp.body
        assert 'rewi_paper_from_doi' in resp.body

    def test_project_and_paper_forms_suggest_facility_codes(self, app,
                                                             world, token):
        for url in ('/project/new', '/paper/new'):
            resp = app.get(url, headers=token(world.alpha_editor))
            assert 'data-module="rewi-facility-codes"' in resp.body
            assert 'rewi_facility_autocomplete' in resp.body
            assert 'name="rewi_facilities"' in resp.body

    def test_project_form_offers_only_linkable_projects(self, app, world,
                                                        token):
        """rewi_project_choices follows the same rule as the validator."""
        own = world.make_project(world.gamma_editor, world.gamma,
                                 title='Gamma own project')
        resp = app.get('/dataset/new', headers=token(world.gamma_editor))
        assert own['title'] in resp.body
        assert world.project['title'] not in resp.body
        resp = app.get('/dataset/new', headers=token(world.beta_editor))
        assert world.project['title'] in resp.body
        assert own['title'] not in resp.body
        resp = app.get('/dataset/new', headers=token(world.listed))
        assert world.project['title'] in resp.body


class TestMyProjects(object):

    def test_lists_projects_naming_the_user(self, app, world, token):
        resp = app.get('/dashboard/projects', headers=token(world.listed))
        assert world.project['title'] in resp.body
        resp = app.get('/dashboard/projects', headers=token(world.outsider))
        assert world.project['title'] not in resp.body

    def test_requires_login(self, app):
        resp = app.get('/dashboard/projects', follow_redirects=False)
        assert resp.status_code == 302
        assert '/user/login' in resp.headers['Location']


# -- rewi_paper_from_doi ------------------------------------------------------

@pytest.fixture
def crossref_calls(monkeypatch):
    calls = []

    def fake(doi, mailto=None, timeout=None):
        calls.append({'doi': doi, 'mailto': mailto, 'timeout': timeout})
        if doi == '10.1234/missing':
            raise crossref.CrossrefNotFound(doi)
        if doi == '10.1234/down':
            raise crossref.CrossrefError('Crossref answered HTTP 503')
        return _work()['message']

    monkeypatch.setattr(actions, 'fetch_work', fake)
    return calls


class TestPaperFromDoi(object):

    @pytest.mark.ckan_config('rewi.crossref.mailto', 'data@example.org')
    def test_prefill(self, world, crossref_calls):
        result = world.call('rewi_paper_from_doi', world.outsider,
                            doi='https://doi.org/10.1002/JWMG.22001')
        assert result['title'].startswith('Grassland bird displacement')
        assert result['doi'] == '10.1002/jwmg.22001'
        assert result['authors'][0]['orcid'] == '0000-0002-1825-0097'
        assert 'existing' not in result
        assert crossref_calls == [{'doi': '10.1002/jwmg.22001',
                                   'mailto': 'data@example.org',
                                   'timeout': 10}]

    def test_anonymous_is_refused(self, world, crossref_calls):
        with pytest.raises(tk.NotAuthorized):
            world.call('rewi_paper_from_doi', None, doi='10.1002/jwmg.22001')
        assert crossref_calls == []

    def test_existing_paper_is_reported(self, world, crossref_calls):
        paper = world.make_paper(world.alpha_editor, world.alpha,
                                 doi='10.1002/jwmg.22001')
        result = world.call('rewi_paper_from_doi', world.outsider,
                            doi='10.1002/jwmg.22001')
        assert result['existing']['name'] == paper['name']

    def test_not_found_and_unreachable(self, world, crossref_calls):
        with pytest.raises(tk.ObjectNotFound):
            world.call('rewi_paper_from_doi', world.outsider,
                       doi='10.1234/missing')
        with pytest.raises(tk.ValidationError) as excinfo:
            world.call('rewi_paper_from_doi', world.outsider,
                       doi='10.1234/down')
        assert 'Crossref could not be reached' in \
            excinfo.value.error_dict['doi'][0]

    def test_bad_doi(self, world, crossref_calls):
        with pytest.raises(tk.ValidationError):
            world.call('rewi_paper_from_doi', world.outsider, doi='nope')
        assert crossref_calls == []

    def test_api_over_http(self, app, world, crossref_calls, token):
        resp = app.get('/api/3/action/rewi_paper_from_doi',
                       query_string={'doi': '10.1002/jwmg.22001'},
                       headers=token(world.outsider))
        assert resp.json['result']['volume'] == '85'


# -- ckan rewi-papers import --------------------------------------------------

def _csv(tmp_path, world, dataset):
    with open(os.path.join(HERE, 'fixtures', 'papers.csv'),
              encoding='utf-8') as fh:
        text = fh.read()
    text = text.replace('PROJECT_REF', world.project['name']).replace(
        'DATASET_REF', 'https://portal.example.org/dataset/' +
        dataset['name'])
    path = tmp_path / 'papers.csv'
    path.write_text(text, encoding='utf-8')
    return str(path)


class TestImport(object):

    def _run(self, cli, *args):
        # The group itself: `ckan` only lists plugin commands of the
        # plugins in the ini file, not those the test enables.
        from ckanext.rewi_schemas.research.cli import rewi_papers
        return cli.invoke(rewi_papers, ['import'] + list(args))

    def test_import_then_rerun_skips(self, cli, tmp_path, world):
        dataset = world.make_dataset(world.alpha_editor, world.alpha)
        library = world.factories.Organization(name='rewi-library')
        path = _csv(tmp_path, world, dataset)
        result = self._run(cli, '--csv', path, '--org', 'rewi-library')
        assert result.exit_code == 0, result.output
        assert '2 created' in result.output
        papers = helpers.call_action('package_search', fq='+type:paper',
                                     rows=10)['results']
        assert {p['owner_org'] for p in papers} == {library['id']}
        by_doi = {p.get('doi'): p for p in papers}
        first = by_doi['10.1002/jwmg.22001']
        assert first['research_projects'] == [world.project['id']]
        assert first['related_datasets'] == [dataset['id']]
        assert [a['name'] for a in first['authors']] == ['Doe, J.',
                                                         'Smith, A.']
        assert first['name'] == 'grassland-birds-at-solar-facilities-2021'

        again = self._run(cli, '--csv', path, '--org', 'rewi-library')
        assert again.exit_code == 0, again.output
        assert '1 skipped' in again.output
        # The DOI-less row is created again under a new name.
        assert '1 created' in again.output

    def test_invalid_rows_stop_the_import(self, cli, tmp_path, world):
        world.factories.Organization(name='rewi-library')
        path = tmp_path / 'bad.csv'
        path.write_text('doi,title,research_projects\n'
                        '10.1002/x1,Good paper,\n'
                        'bad-doi,Bad paper,no-such-project\n')
        result = self._run(cli, '--csv', str(path), '--org', 'rewi-library')
        assert result.exit_code != 0
        assert 'unknown project: no-such-project' in result.output
        assert helpers.call_action('package_search',
                                   fq='+type:paper')['count'] == 0
        result = self._run(cli, '--csv', str(path), '--org', 'rewi-library',
                           '--skip-invalid')
        assert result.exit_code == 0, result.output
        assert helpers.call_action('package_search',
                                   fq='+type:paper')['count'] == 1

    def test_dry_run_creates_nothing(self, cli, tmp_path, world):
        world.factories.Organization(name='rewi-library')
        path = tmp_path / 'one.csv'
        path.write_text('title,year\nA paper,2020\n')
        result = self._run(cli, '--csv', str(path), '--org', 'rewi-library',
                           '--dry-run')
        assert result.exit_code == 0, result.output
        assert helpers.call_action('package_search',
                                   fq='+type:paper')['count'] == 0

    def test_unknown_org(self, cli, tmp_path):
        path = tmp_path / 'one.csv'
        path.write_text('title\nA paper\n')
        result = self._run(cli, '--csv', str(path), '--org', 'nope')
        assert result.exit_code != 0
