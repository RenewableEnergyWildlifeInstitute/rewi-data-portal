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
        assert '3 records for “pronghorn”' in body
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


# -- Browse: the old listing pages, the hub, organizations --------------------

def _location(resp):
    """(path, {key: [values]}) of a redirect's target."""
    from urllib.parse import parse_qs, urlsplit
    url = urlsplit(resp.headers['Location'])
    return url.path, parse_qs(url.query)


def _tab_links(body):
    import re
    from html import unescape
    return [(key, unescape(href)) for href, key in re.findall(
        r'<a href="([^"]*)" data-tab="(\w+)"', body)]


class TestListingRedirects(object):

    @pytest.mark.parametrize('path, tab', [
        ('/dataset', 'datasets'), ('/dataset/', 'datasets'),
        ('/project', 'projects'), ('/project/', 'projects'),
        ('/paper', 'papers'), ('/paper/', 'papers'),
        ('/organization', 'organizations'),
        ('/organization/', 'organizations'),
    ])
    def test_each_listing_opens_its_tab(self, app, world, path, tab):
        resp = app.get(path, follow_redirects=False)
        assert resp.status_code == 302
        assert _location(resp) == ('/search', {'tab': [tab]})

    def test_filters_are_carried(self, app, world):
        resp = app.get('/dataset', follow_redirects=False, query_string=[
            ('q', 'bat'), ('tags', 'x'), ('organization', 'y'),
            ('sort', 'title_string asc'), ('page', '2')])
        assert _location(resp) == ('/search', {
            'tab': ['datasets'], 'q': ['bat'], 'tags': ['x'],
            'organization': ['y'], 'sort': ['title_string asc'],
            'page': ['2']})

    def test_projects_index_keys_become_public_names(self, app, world):
        resp = app.get('/project', follow_redirects=False, query_string={
            cfg.list_key('rewi_taxa'): 'Pronghorn',
            cfg.list_key('rewi_states'): 'WY'})
        assert _location(resp) == ('/search', {
            'tab': ['projects'], 'rewi_taxa': ['Pronghorn'],
            'rewi_states': ['WY']})

    def test_unsupported_filters_are_dropped_with_a_notice(self, app,
                                                           world):
        client = app.test_client()  # one client: the notice is in its session
        resp = client.get('/dataset', follow_redirects=False, query_string={
            'groups': 'a', 'license_id': 'cc-by', 'fq': 'private:true'})
        assert _location(resp) == ('/search', {'tab': ['datasets']})
        notice = 'Some filters from the old link are not available here.'
        assert notice in client.get('/search?tab=datasets').body
        # Shown once.
        assert notice not in client.get('/search?tab=datasets').body

    def test_no_notice_when_nothing_was_dropped(self, app, world):
        client = app.test_client()
        client.get('/dataset', follow_redirects=False,
                   query_string={'q': 'bat'})
        assert 'Some filters from the old link' not in client.get(
            '/search').body

    def test_unknown_sort_is_dropped(self, app, world):
        resp = app.get('/dataset', follow_redirects=False,
                       query_string={'sort': 'views_recent desc'})
        assert _location(resp) == ('/search', {'tab': ['datasets']})

    def test_organization_list_keeps_search_text_page_and_name_sort(
            self, app, world):
        resp = app.get('/organization', follow_redirects=False,
                       query_string={'q': 'alpha', 'page': '2',
                                     'sort': 'title desc'})
        assert _location(resp) == ('/search', {
            'tab': ['organizations'], 'q': ['alpha'], 'page': ['2'],
            'sort': ['title desc']})

    def test_head_leaves_no_notice_behind(self, app, world):
        client = app.test_client()
        resp = client.head('/dataset?groups=a', follow_redirects=False)
        assert resp.status_code == 302
        assert 'Some filters from the old link' not in client.get(
            '/search').body

    def test_records_forms_and_apis_are_not_redirected(self, app, world,
                                                       token):
        dataset = world.make_dataset(world.alpha_editor, world.alpha)
        org = world.alpha['name']
        for path in ('/dataset/' + dataset['name'],
                     '/project/' + world.project['name'],
                     '/organization/about/' + org,
                     '/organization/{}?q='.format(org),
                     '/organization/{}/projects'.format(org),
                     '/api/3/action/package_search',
                     '/api/3/action/rewi_search'):
            resp = app.get(path, follow_redirects=False)
            assert resp.status_code == 200, path
        resp = app.get('/dataset/new', headers=token(world.alpha_editor),
                       follow_redirects=False)
        assert resp.status_code == 200
        # A POST is never redirected (CKAN answers it as before).
        resp = app.post('/dataset/', follow_redirects=False)
        assert resp.status_code != 302

    def test_listing_endpoints_exist(self, app):
        endpoints = app.flask_app.view_functions
        for name in ('dataset.search', 'project.search', 'paper.search',
                     'organization.index'):
            assert name in endpoints

    @pytest.mark.ckan_config('rewi.search.redirect_listing_pages', 'false')
    def test_switch_off_restores_the_stock_pages(self, app, world):
        for path in ('/dataset/', '/project/', '/paper/', '/organization/'):
            resp = app.get(path, follow_redirects=False)
            assert resp.status_code == 200, path
            assert 'rewi-browse-tabs' not in resp.body


class TestBrowsePage(object):

    def test_one_dataset_type_opens_its_tab(self, app, world):
        resp = app.get('/search', follow_redirects=False, query_string={
            'dataset_type': 'paper', 'q': 'eagle'})
        assert resp.status_code == 302
        assert _location(resp) == ('/search', {'q': ['eagle'],
                                               'tab': ['papers']})

    def test_several_types_or_a_tab_are_left_alone(self, app, world):
        for query in ([('dataset_type', 'paper'),
                       ('dataset_type', 'project')],
                      [('dataset_type', 'paper'), ('tab', 'all')]):
            resp = app.get('/search', query_string=query,
                           follow_redirects=False)
            assert resp.status_code == 200

    def test_no_type_facet_in_the_sidebar_but_the_api_keeps_it(
            self, app, world, shared_keyword):
        body = app.get('/search').body
        assert 'data-facet="dataset_type"' not in body
        result = world.call('rewi_search', None, q='pronghorn')
        assert 'dataset_type' in result['search_facets']

    def test_newest_first(self, app, world):
        body = app.get('/search', query_string={
            'tab': 'datasets', 'sort': 'metadata_created desc'}).body
        assert '<option value="metadata_created desc" selected' in body

    def test_five_tabs_keep_filters_and_drop_page(self, app, world,
                                                  shared_keyword):
        from urllib.parse import parse_qs, urlsplit
        body = app.get('/search', query_string=[
            ('q', 'pronghorn'), ('tags', 'x'), ('tab', 'datasets'),
            ('page', '2'), ('sort', 'title_string asc')]).body
        links = _tab_links(body)
        assert [key for key, _ in links] == [
            'all', 'datasets', 'projects', 'papers', 'organizations']
        for key, href in links:
            query = parse_qs(urlsplit(href).query)
            assert query['q'] == ['pronghorn'] and query['tags'] == ['x']
            assert 'page' not in query
            # A record sort means nothing on the Organizations tab.
            assert ('sort' in query) == (key != 'organizations')
        assert 'data-tab="datasets" aria-current="page"' in body

    def test_heading_names_tab_and_query(self, app, world, shared_keyword):
        body = app.get('/search', query_string={
            'q': 'pronghorn', 'tab': 'datasets'}).body
        assert '1 dataset for “pronghorn”' in body

    def test_tabs_sit_between_the_box_and_the_heading(self, app, world,
                                                      shared_keyword):
        body = app.get('/search', query_string=[
            ('q', 'pronghorn'), ('tags', 'x')]).body
        tabs = body.index('aria-label="Result type"')
        heading = body.index('data-testid="search-count"')
        pills = body.index('class="filter-list"')
        assert body.index('id="field-giant-search"') < tabs < heading < pills

    def test_pills_have_names_and_clear_all(self, app, world,
                                            shared_keyword):
        body = app.get('/search', query_string=[
            ('q', 'pronghorn'), ('tags', 'x'), ('tab', 'papers')]).body
        assert 'aria-label="Remove filter Tags: x"' in body
        assert 'href="/search?q=pronghorn&amp;tab=papers" ' \
            'data-testid="clear-filters"' in body

    @pytest.mark.parametrize('tab, href', [
        ('all', '/dataset/new'), ('datasets', '/dataset/new'),
        ('projects', '/project/new'), ('papers', '/paper/new'),
        ('organizations', '/organization/new'),
    ])
    def test_add_button_for_the_tab(self, app, world, token, tab, href):
        """The old listing pages' Add buttons live on Browse's tabs."""
        body = app.get('/search', query_string={'tab': tab},
                       headers=token(world.sysadmin)).body
        start = body.index('data-testid="browse-add"')
        assert 'href="{}"'.format(href) in body[start:start + 400]
        # Visitors who cannot create anything see no button.
        assert 'data-testid="browse-add"' not in app.get(
            '/search', query_string={'tab': tab}).body

    def test_search_text_is_escaped(self, app, world):
        body = app.get('/search', query_string={
            'q': '<script>alert(1)</script>'}).body
        assert '<script>alert(1)</script>' not in body
        assert '&lt;script&gt;' in body


@pytest.fixture
def named_orgs(world):
    """Three organizations named Quokka A-C, and one other."""
    from ckan.tests import factories
    return [factories.Organization(title=title) for title in (
        'Quokka Aardvark', 'Quokka Bobcat', 'Quokka Coyote', 'Dipper Club')]


class TestOrganizationsTab(object):

    def test_lists_and_counts_the_organizations(self, app, world,
                                                named_orgs):
        body = app.get('/search', query_string={'tab': 'organizations',
                                                'q': 'quokka'}).body
        assert 'data-testid="org-cards"' in body
        for org in named_orgs[:3]:
            assert org['title'] in body
        assert 'Dipper Club' not in body
        assert 'data-tab="organizations" aria-current="page"' in body
        assert 'data-testid="search-results"' not in body

    @pytest.mark.ckan_config(
        'ckan.group_and_organization_list_all_fields_max', '2')
    def test_pages_by_name(self, app, world, named_orgs):
        import re
        pages = []
        for page in ('1', '2'):
            body = app.get('/search', query_string={
                'tab': 'organizations', 'q': 'quokka', 'sort': 'title desc',
                'page': page}).body
            pages.append(re.findall(r'data-org="([^"]+)"', body))
        names = {o['name']: o['title'] for o in named_orgs}
        titles = [[names.get(n, n) for n in page] for page in pages]
        # Z-A, two per page (the all_fields maximum here).
        assert titles == [['Quokka Coyote', 'Quokka Bobcat'],
                          ['Quokka Aardvark']]
        assert '3 organizations for “quokka”' in body

    def test_cards_show_the_viewers_counts(self, app, world):
        world.make_dataset(world.alpha_editor, world.alpha)
        body = app.get('/search', query_string={
            'tab': 'organizations', 'q': world.alpha['title']}).body
        assert '1 dataset' in body and '1 project' in body
        assert 'package_count' not in body

    def test_record_filters_bring_a_notice_and_the_holders(self, app, world):
        world.make_dataset(world.alpha_editor, world.alpha, tags=[
            {'name': 'bats'}])
        body = app.get('/search', query_string={
            'tab': 'organizations', 'tags': 'bats'}).body
        assert 'data-testid="org-filter-notice"' in body
        assert 'data-testid="org-holders"' in body
        assert '1 matching record' in body
        # Switching to Datasets keeps the filter.
        links = dict(_tab_links(body))
        assert 'tags=bats' in links['datasets']

    def test_no_notice_or_holders_without_filters(self, app, world):
        body = app.get('/search', query_string={'tab': 'organizations'}).body
        assert 'data-testid="org-filter-notice"' not in body
        assert 'data-testid="org-holders"' not in body

    def test_all_tab_strip(self, app, world, named_orgs):
        body = app.get('/search', query_string={'q': 'quokka'}).body
        assert 'data-testid="org-strip"' in body
        strip = body[body.index('data-testid="org-strip"'):]
        strip = strip[:strip.index('</p>')]
        assert strip.count('/organization/about/') <= 3
        assert 'data-testid="org-strip"' not in app.get('/search').body

    def test_bad_organization_sort_falls_back(self, app, world):
        resp = app.get('/search', query_string={
            'tab': 'organizations', 'sort': 'package_count desc'})
        assert resp.status_code == 200
        assert '<option value="title asc" selected' in resp.body


class TestOldLinksPointAtBrowse(object):

    def test_organization_profile(self, app, world):
        world.make_dataset(world.alpha_editor, world.alpha)
        body = app.get('/organization/{}'.format(world.alpha['name']),
                       query_string={'q': ''}).body
        assert 'href="/search?organization={}" data-testid="org-search-all"'\
            .format(world.alpha['name']) in body
        # No Groups filter (core's facet heading; the header's own Groups
        # link is not a filter).
        import re
        assert not re.search(r'fa-filter"></i>\s*Groups', body)

    def test_record_breadcrumbs_and_tags(self, app, world):
        dataset = world.make_dataset(world.alpha_editor, world.alpha,
                                     tags=[{'name': 'bats'}])
        body = app.get('/dataset/' + dataset['name']).body
        crumbs = body[body.index('class="breadcrumb"'):]
        crumbs = crumbs[:crumbs.index('</ol>')]
        assert 'href="/search?tab=organizations"' in crumbs
        assert '/dataset/"' not in crumbs and '/organization/"' not in crumbs
        assert 'href="/search?tags=bats"' in body
        body = app.get('/organization/about/' + world.alpha['name']).body
        assert 'href="/search?tab=organizations"' in body

    def test_join_breadcrumbs(self, app, world, token):
        body = app.get('/project/{}/request-join'.format(world.project['name']),
                       headers=token(world.outsider)).body
        assert 'href="/search?tab=projects"' in body

    def test_no_template_links_to_the_old_listings(self):
        import re
        root = os.path.dirname(os.path.dirname(HERE))
        pattern = re.compile(
            r"(dataset|project|paper)\.search'|organization\.index'"
            r"|rewi_browse_tabs|build_browse_tabs")
        found = []
        for folder, _dirs, files in os.walk(root):
            if os.sep + 'tests' in folder:
                continue
            for name in files:
                if not name.endswith(('.html', '.py')):
                    continue
                path = os.path.join(folder, name)
                with open(path, encoding='utf-8') as handle:
                    text = handle.read()
                if pattern.search(text):
                    found.append(os.path.relpath(path, root))
        # Only the redirect itself names the old endpoints.
        assert found == [os.path.join('research', 'plugin.py')]


# -- project summary and page -------------------------------------------------

@pytest.fixture
def hidden_dataset(world):
    """A private dataset of partner beta, linked to alpha's project before
    Private datasets were kept out of projects (a legacy link)."""
    return world.make_dataset(world.beta_editor, world.beta,
                              title='Beta private telemetry',
                              rewi_access_tier='private', private=True,
                              legacy_link=True)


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
        project = world.make_legacy_private_project(world.alpha_editor,
                                                    world.alpha)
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
                                 related_datasets=[hidden_dataset['id']],
                                 legacy_link=True)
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
