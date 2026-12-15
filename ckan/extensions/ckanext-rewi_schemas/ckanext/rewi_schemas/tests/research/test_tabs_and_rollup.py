# encoding: utf-8
"""Project roll-up (rollup.py), the dataset and project tabs and the
organization Type filter, against a real CKAN (pytest-ckan)."""
import re

import pytest

pytest.importorskip('ckan.tests.factories')

from ckan.tests import helpers  # noqa: E402

from ckanext.rewi_schemas.research import rollup  # noqa: E402

from .conftest import PLUGINS, ckan_markers  # noqa: E402

#: With rewi_theme, whose header band shows the project's taxa chips.
pytestmark = ckan_markers('rewi_theme ' + PLUGINS)


def tab_labels(body):
    nav = re.search(r'<ul class="nav nav-tabs"[^>]*>(.*?)</ul>', body,
                    re.DOTALL).group(1)
    return [' '.join(re.sub(r'<[^>]+>', ' ', li).split())
            for li in re.findall(r'<li.*?</li>', nav, re.DOTALL)]


class TestRollup(object):

    def test_project_inherits_taxa_and_states_but_not_private_ones(
            self, world):
        world.make_dataset(world.alpha_editor, world.alpha,
                           rewi_taxa=['Canis latrans'], rewi_states=['TX'])
        world.make_dataset(world.alpha_editor, world.alpha,
                           rewi_taxa=['Lynx rufus'], rewi_states=['NM'],
                           rewi_access_tier='meta_only')
        world.make_dataset(world.alpha_editor, world.alpha,
                           rewi_taxa=['Secretus privatus'],
                           rewi_states=['WY'], rewi_access_tier='private',
                           private=True, legacy_link=True)
        result = rollup.project_rollup(world.project['id'],
                                       ['Antilocapra americana'])
        assert result['taxa'] == ['Antilocapra americana', 'Canis latrans',
                                  'Lynx rufus']
        assert result['states'] == ['NM', 'TX']
        # 'unvalidated' says nothing about how the data was collected.
        assert result['methods'] == []

    def test_project_is_found_by_its_datasets_taxa(self, world):
        world.make_dataset(world.alpha_editor, world.alpha,
                           rewi_taxa=['Canis latrans'], rewi_states=['TX'])
        result = world.call('rewi_search', None, tab='projects', filters={
            'rewi_taxa': ['Canis latrans'], 'rewi_states': 'TX'})
        assert [r['id'] for r in result['results']] == [world.project['id']]


    def test_moving_a_dataset_updates_both_projects(self, world):
        other = world.make_project(world.alpha_editor, world.alpha,
                                   title='Other project')
        dataset = world.make_dataset(world.alpha_editor, world.alpha,
                                     rewi_taxa=['Lasiurus cinereus'])

        def project_ids(taxon_group):
            return {r['id'] for r in world.call(
                'rewi_search', None, tab='projects', filters={
                    'rewi_taxon_groups': [taxon_group]})['results']}
        assert project_ids('Mammals/Bats') == {world.project['id']}
        world.call('package_patch', world.alpha_editor, id=dataset['id'],
                   research_project=other['id'])
        # The project left behind no longer carries the dataset's bats.
        assert project_ids('Mammals/Bats') == {other['id']}

    def test_taxa_checklist_offers_groups(self, world):
        world.make_dataset(world.alpha_editor, world.alpha, title='Bats',
                           rewi_taxa=['Lasiurus cinereus'])
        world.make_dataset(world.alpha_editor, world.alpha, title='Hawks',
                           rewi_taxa=['Buteo regalis'])
        result = world.call('rewi_search', None, tab='datasets', filters={
            'rewi_taxon_groups': ['Mammals']})
        assert [r['title'] for r in result['results']] == ['Bats']
        # A group and a species: either matches.
        result = world.call('rewi_search', None, tab='datasets', filters={
            'rewi_taxon_groups': ['Mammals'], 'rewi_taxa': ['Buteo regalis']})
        assert {r['title'] for r in result['results']} == {'Bats', 'Hawks'}
        groups = {i['name'] for i in
                  result['search_facets']['rewi_taxon_groups']['items']}
        assert groups == {'Mammals', 'Mammals/Bats', 'Birds'}


class TestTabs(object):

    def test_dataset_groups_tab_is_research_projects(self, app, world):
        dataset = world.make_dataset(world.alpha_editor, world.alpha,
                                     title='Coyote counts')
        other = world.make_project(world.beta_editor, world.beta,
                                   title='Citing project')
        world.make_paper(world.beta_editor, world.beta, title='A paper',
                         research_projects=[other['id']],
                         related_datasets=[dataset['id']])
        body = app.get('/dataset/{}'.format(dataset['name'])).body
        assert tab_labels(body)[:2] == ['Dataset', 'Research Projects']
        assert 'Groups' not in tab_labels(body)

        body = app.get('/dataset/{}/projects'.format(dataset['name'])).body
        assert world.project['title'] in body
        assert 'This dataset is part of this project.' in body
        assert 'Citing project' in body
        assert 'Cited by: A paper' in body

    def test_project_lead_is_the_full_description(self, app, world):
        """The header lead carries the whole description (no 280-character
        extract), and the page does not repeat it in a second section."""
        tail = 'the last sentence of a long description.'
        notes = ' '.join(['Pronghorn use of fenced solar arrays.'] * 12 +
                         [tail])
        assert len(notes) > 280
        project = world.make_project(world.alpha_editor, world.alpha,
                                     title='Long description', notes=notes)
        body = app.get('/project/{}'.format(project['name'])).body
        lead = body[body.index('data-testid="project-lead"'):]
        assert tail in lead[:5000]
        assert body.count(tail) == 1
        assert 'data-testid="project-description"' not in body

    def test_project_tabs_are_overview_and_datasets(self, app, world):
        world.make_dataset(world.alpha_editor, world.alpha,
                           title='Coyote counts', rewi_taxa=['Canis latrans'])
        body = app.get('/project/{}'.format(world.project['name'])).body
        assert tab_labels(body)[:2] == ['Overview', 'Datasets']
        assert 'Groups' not in tab_labels(body)
        # Separate elements on the Overview tab.
        assert 'data-testid="project-description"' not in body
        collaborators = body[body.index(
            'data-testid="project-collaborators"'):]
        assert world.beta['title'] in collaborators[:2000]
        assert 'Collaborator' in collaborators[:2000]
        taxa = body[body.index('data-testid="project-taxa"'):]
        assert 'Canis latrans' in taxa[:1000]
        # The datasets moved to their own tab.
        assert 'Coyote counts' not in body
        body = app.get('/project/{}/datasets'.format(
            world.project['name'])).body
        assert 'Coyote counts' in body

    def test_tab_routes_check_the_type(self, app, world):
        app.get('/dataset/{}/projects'.format(world.project['name']),
                status=404)
        dataset = world.make_dataset(world.alpha_editor, world.alpha)
        app.get('/project/{}/datasets'.format(dataset['name']), status=404)

    def test_private_dataset_tab_is_hidden(self, app, world):
        dataset = world.make_dataset(world.alpha_editor, world.alpha,
                                     rewi_access_tier='private',
                                     private=True)
        app.get('/dataset/{}/projects'.format(dataset['name']), status=404)


class TestOrganizationPage(object):

    def test_lands_on_about(self, app, world):
        resp = app.get('/organization/{}'.format(world.alpha['name']),
                       follow_redirects=False)
        assert resp.status_code == 302
        assert resp.headers['Location'].endswith(
            '/organization/about/{}'.format(world.alpha['name']))
        # The Datasets tab (?q=), filters and pages still list.
        app.get('/organization/{}?q='.format(world.alpha['name']),
                status=200)

    def test_research_projects_tab_marks_lead_and_partner(self, app, world):
        led = world.make_project(world.beta_editor, world.beta,
                                 title='Beta led project')
        body = app.get('/organization/{}/projects'.format(
            world.beta['name'])).body
        # world.project is Alpha's, with Beta as a partner.
        lead = body[body.index('Beta led project') - 2000:
                    body.index('Beta led project')]
        assert 'rewi-badge--role-lead' in lead
        partner = body[body.index(world.project['title']) - 2000:
                       body.index(world.project['title'])]
        assert 'rewi-badge--role-partner' in partner
        assert led['id']

    def test_about_first_and_datasets_tab(self, app, world):
        """The Datasets tab lists datasets only, so it has no Type filter;
        Type values stay readable wherever else they are shown."""
        dataset = world.make_dataset(world.alpha_editor, world.alpha)
        body = app.get('/organization/{}?q='.format(world.alpha['name'])).body
        assert tab_labels(body)[0] == 'About'
        assert dataset['title'] in body
        assert world.project['title'] not in body
        assert 'Research projects' not in body
        result = helpers.call_action('package_search', fq='owner_org:{}'.format(
            world.alpha['id']), **{'facet.field': ['dataset_type']})
        items = {i['name']: i['display_name']
                 for i in result['search_facets']['dataset_type']['items']}
        assert items['project'] == 'Research projects'

    def test_papers_tab(self, app, world):
        """Papers have their own tab, after Research Projects, listing the
        papers the organization owns and nothing else."""
        dataset = world.make_dataset(world.alpha_editor, world.alpha)
        paper = world.make_paper(world.alpha_editor, world.alpha,
                                 title='Tab paper')
        body = app.get('/organization/{}/papers'.format(
            world.alpha['name'])).body
        labels = tab_labels(body)
        assert labels.index('Papers') == labels.index('Research Projects') + 1
        listed = re.search(r'data-testid="organization-papers".*?</ul>',
                           body, re.DOTALL).group(0)
        assert paper['title'] in listed
        assert dataset['title'] not in listed
        assert world.project['title'] not in listed
        papers_li = re.search(r'<li([^>]*)>\s*<a[^>]*href="[^"]*/papers"',
                              body)
        assert 'active' in papers_li.group(1)
        app.get('/organization/no-such-org/papers', status=404)


def test_browse_counts_are_the_same_for_every_visitor(app, world,
                                                      monkeypatch):
    """The home page's Browse row counts what anyone can find: a member's
    Private dataset is left out, so the row agrees with the stat cards
    (user decision, 2026-12-15)."""
    import ckan.model as model
    from ckan.tests import helpers as ckan_helpers
    from ckanext.rewi_schemas.research import helpers as research_helpers
    world.make_dataset(world.alpha_editor, world.alpha)
    world.make_dataset(world.alpha_editor, world.alpha,
                       rewi_access_tier='private')
    public = ckan_helpers.call_action(
        'package_search', {'user': ''},
        fq='+dataset_type:dataset', rows=0)['count']
    member = model.User.get(world.alpha_editor['name'])
    with app.flask_app.test_request_context('/'):
        anonymous = research_helpers.rewi_browse_counts()
        monkeypatch.setattr(research_helpers, '_viewer', lambda: member)
        as_member = research_helpers.rewi_browse_counts()
    assert anonymous['datasets'] == public
    assert as_member == anonymous
