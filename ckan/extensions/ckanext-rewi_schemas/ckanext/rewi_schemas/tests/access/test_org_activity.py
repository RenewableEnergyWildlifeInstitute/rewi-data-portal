# encoding: utf-8
"""Organization governance activities (access/org_activity.py): Member
Added, Access Granted, Access Denied, and who can see them."""
import pytest

pytest.importorskip('ckan.tests.factories')

import ckan.plugins.toolkit as tk  # noqa: E402
from ckan.tests import factories, helpers  # noqa: E402

from .conftest import ckan_markers, ctx, dataset_data  # noqa: E402

pytestmark = ckan_markers()

GOVERNANCE = ('member added', 'access granted', 'access denied')


@pytest.fixture
def org_world():
    admin = factories.User(name='oa-admin')
    viewer = factories.User(name='oa-viewer')
    org = factories.Organization(name='oa-org', users=[
        {'name': admin['name'], 'capacity': 'admin'},
        {'name': viewer['name'], 'capacity': 'member'}])
    return {'admin': admin, 'viewer': viewer, 'org': org,
            'outsider': factories.User(name='oa-outsider')}


def _org_acts(who, org, **kwargs):
    return helpers.call_action('organization_activity_list', ctx(who),
                               id=org['id'], **kwargs)


def _types(acts):
    return [a['activity_type'] for a in acts if a['activity_type']
            in GOVERNANCE]


def _join(world, user):
    req = helpers.call_action('rewi_membership_request_create', ctx(user),
                              org_id=world['org']['id'],
                              requested_role='member', message='hi')
    helpers.call_action('rewi_membership_request_decide',
                        ctx(world['admin']), id=req['id'],
                        decision='approve', role='editor')


def _request(world, user, pkg):
    return helpers.call_action(
        'rewi_access_request_create', ctx(user), package_id=pkg['id'],
        intended_use='Testing', terms_accepted=True)


class TestMemberAdded(object):

    def test_membership_approval(self, org_world):
        newcomer = factories.User(name='oa-new')
        _join(org_world, newcomer)
        acts = _org_acts(org_world['admin'], org_world['org'])
        added = [a for a in acts if a['activity_type'] == 'member added']
        assert len(added) == 1
        assert added[0]['data']['member']['name'] == 'oa-new'
        assert added[0]['data']['capacity'] == 'editor'
        assert added[0]['user_id'] == org_world['admin']['id']

    def test_direct_add_but_not_role_change(self, org_world):
        person = factories.User(name='oa-direct')
        admin = ctx(org_world['admin'])
        helpers.call_action('organization_member_create', admin,
                            id=org_world['org']['id'],
                            username='oa-direct', role='member')
        helpers.call_action('organization_member_create', admin,
                            id=org_world['org']['id'],
                            username='oa-direct', role='editor')
        added = [a for a in _org_acts(org_world['admin'], org_world['org'])
                 if a['activity_type'] == 'member added']
        assert [a['data']['member']['name'] for a in added] == [
            person['name']]


class TestAccessDecisions(object):

    def test_granted_and_denied(self, org_world):
        pkg = helpers.call_action('package_create', ctx(org_world['admin']),
                                  **dataset_data(org_world['org']['id'],
                                                 'meta_only', name='oa-ds'))
        first = factories.User(name='oa-req1')
        second = factories.User(name='oa-req2')
        r1 = _request(org_world, first, pkg)
        r2 = _request(org_world, second, pkg)
        admin = ctx(org_world['admin'])
        helpers.call_action('rewi_access_request_decide', admin, id=r1['id'],
                            decision='approve')
        helpers.call_action('rewi_access_request_decide', admin, id=r2['id'],
                            decision='deny', note='no')
        acts = _org_acts(org_world['admin'], org_world['org'])
        by_type = {a['activity_type']: a for a in acts}
        granted = by_type['access granted']
        assert granted['data']['requester']['name'] == 'oa-req1'
        assert granted['data']['package']['name'] == 'oa-ds'
        assert granted['data']['grant']['expires_at']
        assert by_type['access denied']['data']['requester']['name'] == \
            'oa-req2'


class TestVisibility(object):

    @pytest.fixture
    def recorded(self, org_world):
        _join(org_world, factories.User(name='oa-joiner'))
        return org_world

    def test_members_and_sysadmins_see_them(self, recorded):
        for who in (recorded['admin'], recorded['viewer'],
                    factories.Sysadmin()):
            assert _types(_org_acts(who, recorded['org'])) == \
                ['member added'], who['name']

    def test_hidden_from_everyone_else(self, recorded):
        for who in (recorded['outsider'], None):
            assert _types(_org_acts(who, recorded['org'])) == []
        actor = helpers.call_action('user_activity_list',
                                    ctx(recorded['outsider']),
                                    id=recorded['admin']['id'])
        assert _types(actor) == []
        helpers.call_action('follow_group', ctx(recorded['outsider']),
                            id=recorded['org']['id'])
        dash = helpers.call_action('dashboard_activity_list',
                                   ctx(recorded['outsider']))
        assert _types(dash) == []

    def test_activity_show(self, recorded):
        act = [a for a in _org_acts(recorded['admin'], recorded['org'])
               if a['activity_type'] == 'member added'][0]
        with pytest.raises(tk.ObjectNotFound):
            helpers.call_action('activity_show', ctx(recorded['outsider']),
                                id=act['id'])
        shown = helpers.call_action('activity_show', ctx(recorded['viewer']),
                                    id=act['id'])
        assert shown['activity_type'] == 'member added'

    def test_type_filter(self, recorded):
        only = _org_acts(recorded['admin'], recorded['org'],
                         activity_types=['member added'])
        assert only and {a['activity_type'] for a in only} == \
            {'member added'}

    def test_page_renders_and_offers_the_filter(self, app, recorded):
        token = helpers.call_action('api_token_create', {
            'user': recorded['admin']['name'], 'ignore_auth': True},
            user=recorded['admin']['name'], name='t')['token']
        page = app.get('/organization/activity/' + recorded['org']['name'],
                       headers={'Authorization': token})
        assert 'added' in page.body and 'oa-joiner' in page.body.lower() \
            or 'Oa-Joiner' in page.body
        for label in ('Member Added', 'Access Granted', 'Access Denied'):
            assert label in page.body
        outsider = app.get('/organization/activity/' +
                           recorded['org']['name'])
        assert 'member-added' not in outsider.body
