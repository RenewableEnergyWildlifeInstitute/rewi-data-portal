# encoding: utf-8
"""Project changes from the client review of 2026-11, against a real CKAN:

* the Projects search (/project) filters by Taxa and States, not Groups;
* the project page shows no people, and projects are not found by person;
* Key questions, Funding organizations and Collaborators (formerly
  Partner organizations) on the project page;
* following a project, and its changes reaching the follower's news feed;
* members of a collaborating organization contributing data to a project.
"""
import pytest

pytest.importorskip('ckan.tests.factories')

from ckan.tests import helpers  # noqa: E402

from .conftest import PLUGINS, ckan_markers  # noqa: E402

#: With the theme (its "At a glance" box holds the Follow button) and the
#: activity plugin (the news feed).
pytestmark = ckan_markers('rewi_theme ' + PLUGINS + ' activity') + [
    pytest.mark.usefixtures('activity_tables')]


@pytest.fixture
def activity_tables(research_db, migrate_db_for):
    """The activity plugin's own columns (permission_labels)."""
    migrate_db_for('activity')


def _facet_titles(body):
    import re
    return re.findall(r'rewi-facet__title">([^<]+)<', body)


@pytest.mark.ckan_config('rewi.search.redirect_listing_pages', 'false')
class TestProjectsSearch(object):
    """The stock Projects page, which comes back when Browse's redirects
    are switched off (the rollback)."""

    def test_taxa_and_states_filters_replace_groups(self, app, world):
        world.make_dataset(world.alpha_editor, world.alpha,
                           rewi_taxa=['Antilocapra americana'],
                           rewi_states=['WY'])
        titles = _facet_titles(app.get('/project/').body)
        assert 'Groups' not in titles
        assert 'Taxa' in titles and 'States' in titles
        # Right after Organizations.
        assert titles.index('Taxa') == titles.index('Organizations') + 1
        assert titles.index('States') == titles.index('Taxa') + 1

    def test_state_and_taxon_filters_find_the_project(self, app, world):
        world.make_dataset(world.alpha_editor, world.alpha,
                           rewi_taxa=['Antilocapra americana'],
                           rewi_states=['WY'])
        other = world.make_project(world.alpha_editor, world.alpha,
                                   title='Bats in Texas')
        body = app.get('/project/', query_string={
            'vocab_rewi_states': 'WY'}).body
        assert world.project['title'] in body
        assert other['title'] not in body
        body = app.get('/project/', query_string={
            'vocab_rewi_taxa': 'Antilocapra americana'}).body
        assert world.project['title'] in body
        assert other['title'] not in body

    def test_dataset_search_is_unchanged(self, app, world):
        world.make_dataset(world.alpha_editor, world.alpha)
        titles = _facet_titles(app.get('/dataset/').body)
        assert 'Taxa' not in titles


class TestProjectsOnBrowse(object):
    """The same filters on Browse's Projects tab, where /project now
    leads."""

    def test_state_and_taxon_filters_find_the_project(self, app, world):
        world.make_dataset(world.alpha_editor, world.alpha,
                           rewi_taxa=['Antilocapra americana'],
                           rewi_states=['WY'])
        other = world.make_project(world.alpha_editor, world.alpha,
                                   title='Bats in Texas')
        for key, value in (('rewi_states', 'WY'),
                           ('rewi_taxa', 'Antilocapra americana')):
            body = app.get('/search', query_string={
                'tab': 'projects', key: value}).body
            assert world.project['title'] in body
            assert other['title'] not in body

    def test_old_projects_links_keep_their_filters(self, app, world):
        world.make_dataset(world.alpha_editor, world.alpha,
                           rewi_states=['WY'])
        other = world.make_project(world.alpha_editor, world.alpha,
                                   title='Bats in Texas')
        body = app.get('/project/', query_string={
            'vocab_rewi_states': 'WY'}, follow_redirects=True).body
        assert world.project['title'] in body
        assert other['title'] not in body


class TestNoPeople(object):

    @pytest.fixture
    def named(self, world):
        return world.make_project(
            world.alpha_editor, world.alpha, title='Grouse telemetry',
            principal_investigator='Dr Zebulon Quackenbush',
            project_members=[{'user': world.listed['name'], 'role': 'PI'}])

    def test_page_shows_no_people(self, app, world, named, token):
        for headers in ({}, token(world.alpha_editor)):
            body = app.get('/project/{}'.format(named['name']),
                           headers=headers).body
            assert 'Quackenbush' not in body
            assert world.listed['display_name'] not in body
            assert 'data-testid="project-people"' not in body
            assert 'href="#project-people"' not in body

    def test_search_does_not_find_projects_by_person(self, app, world,
                                                     named):
        for q in ('Quackenbush', '"Dr Zebulon Quackenbush"',
                  'principal_investigator:"Dr Zebulon Quackenbush"'):
            result = helpers.call_action('package_search', q=q,
                                         fq='dataset_type:project')
            assert result['count'] == 0, q
        # Not on the search pages either.
        assert 'Grouse telemetry' not in app.get(
            '/project/', query_string={'q': 'Quackenbush'},
            follow_redirects=True).body
        assert 'Grouse telemetry' not in app.get(
            '/search', query_string={'q': 'Quackenbush'}).body
        # Still found by its title.
        assert helpers.call_action('package_search', q='Grouse',
                                   fq='dataset_type:project')['count'] == 1

    def test_listed_member_still_has_my_projects(self, app, world, named,
                                                 token):
        body = app.get('/dashboard/projects',
                       headers=token(world.listed)).body
        assert 'Grouse telemetry' in body


class TestNewFields(object):

    def test_key_questions_funders_and_collaborators(self, app, world):
        project = world.make_project(
            world.alpha_editor, world.alpha, title='Funded project',
            partner_orgs=[world.beta['name']],
            key_questions=['Do pronghorn use fence gaps?',
                           'How far do kit fox range?'],
            funding_organizations=[
                'Renewable Energy Wildlife Research Fund (REWRF)'])
        shown = helpers.call_action('package_show', id=project['id'])
        assert shown['key_questions'] == ['Do pronghorn use fence gaps?',
                                          'How far do kit fox range?']
        assert shown['funding_organizations'] == [
            'Renewable Energy Wildlife Research Fund (REWRF)']
        body = app.get('/project/{}'.format(project['name'])).body
        questions = body[body.index('data-testid="project-questions"'):]
        assert 'Do pronghorn use fence gaps?' in questions[:1500]
        assert 'How far do kit fox range?' in questions[:1500]
        section = body[body.index('data-testid="project-collaborators"'):]
        section = section[:section.index('</section>')]
        assert world.beta['title'] in section
        assert '>Collaborator<' in section
        assert 'Renewable Energy Wildlife Research Fund (REWRF)' in section
        assert '>Funder<' in section
        assert 'Partner' not in body.replace('partner_orgs', '')

    def test_empty_fields_add_no_sections(self, app, world):
        body = app.get('/project/{}'.format(world.project['name'])).body
        assert 'data-testid="project-questions"' not in body
        assert 'data-testid="project-funders"' not in body

    def test_form_labels(self, app, world, token):
        body = app.get('/project/new', headers=token(world.alpha_editor)).body
        assert 'Key questions' in body
        assert 'Funding organizations' in body
        assert 'Collaborators' in body
        assert 'Partner organizations' not in body


class TestFollow(object):

    def test_follow_button_and_news_feed(self, app, world, token):
        follower = world.factories.User()
        headers = token(follower)
        page = '/project/{}'.format(world.project['name'])
        body = app.get(page, headers=headers).body
        box = body[body.index('data-testid="project-follow"'):][:1500]
        assert '0 followers' in box
        assert '/dataset/follow/{}'.format(world.project['id']) in box

        # The button's htmx request; the view re-renders the box.
        resp = app.post('/dataset/follow/{}'.format(world.project['id']),
                        headers=headers)
        assert resp.status_code == 200
        assert '1 follower' in resp.body
        assert '/dataset/unfollow/{}'.format(world.project['id']) in resp.body
        assert helpers.call_action(
            'am_following_dataset', {'user': follower['name']},
            id=world.project['id'])

        # A change to the project reaches the follower's news feed.
        helpers.call_action(
            'package_patch', {'user': world.sysadmin['name']},
            id=world.project['id'], title='Renamed pronghorn project')
        feed = helpers.call_action(
            'dashboard_activity_list', {'user': follower['name']})
        assert any(a['object_id'] == world.project['id']
                   and a['activity_type'] == 'changed package'
                   for a in feed)

        resp = app.post('/dataset/unfollow/{}'.format(world.project['id']),
                        headers=headers)
        assert '0 followers' in resp.body

    def test_signed_out_visitors_see_no_button(self, app, world):
        body = app.get('/project/{}'.format(world.project['name'])).body
        box = body[body.index('data-testid="project-follow"'):][:1500]
        assert '/dataset/follow/' not in box

    def test_private_project_cannot_be_followed_by_outsiders(
            self, app, world, token):
        hidden = world.make_project(world.alpha_editor, world.alpha,
                                    rewi_access_tier='private',
                                    private=True)
        app.post('/dataset/follow/{}'.format(hidden['id']),
                 headers=token(world.outsider), status=404)


class TestCollaboratorContribution(object):
    """A member of a collaborating organization adds data to the project
    (the action-level rules are in test_validators.TestDatasetLinks)."""

    def test_collaborator_dataset_and_paper_appear_on_the_project(
            self, app, world, token):
        dataset = world.make_dataset(world.beta_editor, world.beta,
                                     title='Beta collaborator counts')
        paper = world.make_paper(world.beta_editor, world.beta,
                                 title='Beta collaborator paper',
                                 research_projects=[world.project['id']])
        assert dataset['research_project'] == world.project['id']
        body = app.get('/project/{}/datasets'.format(
            world.project['name'])).body
        assert 'Beta collaborator counts' in body
        body = app.get('/project/{}'.format(world.project['name'])).body
        assert 'Beta collaborator paper' in body
        assert paper['id']

    def test_collaborator_sees_the_project_in_the_form(self, app, world,
                                                       token):
        body = app.get('/dataset/new', headers=token(world.beta_editor)).body
        assert world.project['id'] in body

    def test_unrelated_org_is_not_offered_the_project(self, app, world,
                                                      token):
        body = app.get('/dataset/new', headers=token(world.gamma_editor)).body
        assert world.project['id'] not in body
