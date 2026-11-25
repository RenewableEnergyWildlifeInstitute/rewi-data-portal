# encoding: utf-8
""""Request to Join" a project (research/join.py) and the Collaborators
choices with hidden organizations (access/hidden_orgs.py)."""
import pytest

pytest.importorskip('ckan.tests.factories')

import ckan.model as model  # noqa: E402
import ckan.plugins.toolkit as tk  # noqa: E402
from ckan.tests import factories, helpers  # noqa: E402

from .conftest import PLUGINS, ckan_markers, context_for  # noqa: E402

pytestmark = ckan_markers(plugins=PLUGINS + ' rewi_access activity') + [
    pytest.mark.usefixtures('access_tables')]


@pytest.fixture
def access_tables(research_db, migrate_db_for):
    migrate_db_for('activity')
    from ..access.conftest import run_access_migrations
    run_access_migrations()


@pytest.fixture
def lead_admin(world):
    admin = factories.User()
    helpers.call_action('organization_member_create', {'ignore_auth': True},
                        id=world.alpha['id'], username=admin['name'],
                        role='admin')
    return admin


@pytest.fixture
def outbox(monkeypatch):
    sent = []
    monkeypatch.setattr('ckan.lib.mailer.mail_user',
                        lambda user, subject, body, **kw: sent.append(
                            {'to': user.email, 'subject': subject,
                             'body': body}))
    return sent


def _members(world):
    shown = helpers.call_action('package_show', id=world.project['id'])
    return {m['user']: m.get('role') for m in shown['project_members']}


class TestRequestToJoin(object):

    def test_approve_adds_the_person(self, world, lead_admin, outbox):
        req = world.call('rewi_project_join_request_create', world.outsider,
                         project_id=world.project['name'],
                         requested_role='Field Lead', message='I survey')
        assert req['status'] == 'pending'
        assert any(world.outsider['email'] in m['body'] for m in outbox)
        queue = world.call('rewi_project_join_request_list', lead_admin,
                           project_id=world.project['id'])
        assert queue[0]['user']['email'] == world.outsider['email']
        world.call('rewi_project_join_request_decide', lead_admin,
                   id=req['id'], decision='approve', role='Contributor')
        assert _members(world)[world.outsider['name']] == 'Contributor'
        from ckanext.rewi_schemas.research import links
        assert links.can_link(model.User.get(world.outsider['id']),
                              links.get_project(world.project['id']))
        assert outbox[-1]['to'] == world.outsider['email']
        assert 'approved' in outbox[-1]['body']

    def test_deny_adds_nobody(self, world, lead_admin, outbox):
        req = world.call('rewi_project_join_request_create', world.outsider,
                         project_id=world.project['id'])
        world.call('rewi_project_join_request_decide', lead_admin,
                   id=req['id'], decision='deny', note='Not now')
        assert world.outsider['name'] not in _members(world)
        assert 'not approved' in outbox[-1]['body']

    def test_people_who_already_work_on_it_cannot_ask(self, world):
        for user in (world.alpha_editor, world.beta_editor, world.listed):
            with pytest.raises(tk.ValidationError):
                world.call('rewi_project_join_request_create', user,
                           project_id=world.project['id'])

    def test_one_pending_request_and_withdraw(self, world):
        req = world.call('rewi_project_join_request_create', world.outsider,
                         project_id=world.project['id'])
        with pytest.raises(tk.ValidationError):
            world.call('rewi_project_join_request_create', world.outsider,
                       project_id=world.project['id'])
        world.call('rewi_project_join_request_withdraw', world.outsider,
                   id=req['id'])
        world.call('rewi_project_join_request_create', world.outsider,
                   project_id=world.project['id'])

    def test_only_lead_administrators_decide(self, world, lead_admin):
        req = world.call('rewi_project_join_request_create', world.outsider,
                         project_id=world.project['id'])
        for user in (world.alpha_editor, world.beta_editor, world.listed):
            with pytest.raises(tk.NotAuthorized):
                world.call('rewi_project_join_request_decide', user,
                           id=req['id'], decision='approve')
            with pytest.raises(tk.NotAuthorized):
                world.call('rewi_project_join_request_list', user,
                           project_id=world.project['id'])
        world.call('rewi_project_join_request_decide', world.sysadmin,
                   id=req['id'], decision='approve')

    def test_anonymous_cannot_ask(self, world):
        with pytest.raises(tk.NotAuthorized):
            helpers.call_action('rewi_project_join_request_create',
                                context_for(None),
                                project_id=world.project['id'])

    def test_pages(self, app, world, lead_admin, token):
        page = app.get('/project/' + world.project['name'],
                       headers=token(world.outsider))
        assert 'data-testid="request-join"' in page.body
        app.post('/project/{}/request-join'.format(world.project['name']),
                 data={'requested_role': 'Contributor', 'message': 'hi'},
                 headers=token(world.outsider))
        page = app.get('/project/' + world.project['name'],
                       headers=token(world.outsider))
        assert 'data-testid="join-pending"' in page.body
        queue = app.get('/project/{}/join-requests'.format(
            world.project['name']), headers=token(lead_admin))
        assert world.outsider['email'] in queue.body
        assert app.get('/project/{}/join-requests'.format(
            world.project['name']), headers=token(world.beta_editor),
            status=403)
        lead_page = app.get('/project/' + world.project['name'],
                            headers=token(lead_admin))
        assert 'data-testid="join-requests-link"' in lead_page.body
        assert 'Join requests (1)' in lead_page.body


class TestCollaboratorChoices(object):

    def test_hidden_orgs_only_for_their_members(self, world):
        gamma = model.Group.get(world.gamma['id'])
        gamma.extras = dict(gamma.extras or {}, rewi_hidden='true')
        model.Session.commit()
        from ckanext.rewi_schemas.research import helpers as rh
        import unittest.mock as mock
        for user, sees in ((world.alpha_editor, False),
                           (world.listed, True),  # a gamma editor
                           (world.sysadmin, True)):
            with mock.patch.object(rh, '_viewer',
                                   lambda u=user: model.User.get(u['id'])):
                ids = {c['value'] for c in rh.rewi_organization_choices()}
                assert (world.gamma['id'] in ids) is sees, user['name']
                assert world.beta['id'] in ids
                listed = [o['name'] for o in rh.rewi_org_list(
                    [world.beta['id'], world.gamma['id']])]
                assert (world.gamma['name'] in listed) is sees
                kept = rh.rewi_kept_partner_orgs([world.gamma['id']])
                assert kept == ([] if sees else [world.gamma['id']])
