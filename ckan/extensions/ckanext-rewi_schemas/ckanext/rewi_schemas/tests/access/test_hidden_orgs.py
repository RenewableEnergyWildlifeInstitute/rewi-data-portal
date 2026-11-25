# encoding: utf-8
"""Hidden organizations (access/hidden_orgs.py)."""
import pytest

pytest.importorskip('ckan.tests.factories')

import ckan.model as model  # noqa: E402
import ckan.plugins.toolkit as tk  # noqa: E402
from ckan.tests import factories, helpers  # noqa: E402

from .conftest import ckan_markers, ctx, dataset_data  # noqa: E402

pytestmark = ckan_markers()


@pytest.fixture
def hw():
    admin = factories.User(name='hid-admin')
    member = factories.User(name='hid-member')
    org = factories.Organization(name='hid-org', title='Secret Lab',
                                 extras=[{'key': 'note', 'value': 'kept'}],
                                 users=[
                                     {'name': admin['name'],
                                      'capacity': 'admin'},
                                     {'name': member['name'],
                                      'capacity': 'member'}])
    return {'admin': admin, 'member': member, 'org': org,
            'sysadmin': factories.Sysadmin(),
            'outsider': factories.User(name='hid-outsider')}


def _hide(hw, value='true', who='sysadmin'):
    helpers.call_action('organization_patch', ctx(hw[who]),
                        id=hw['org']['id'], rewi_hidden=value)
    return model.Group.get(hw['org']['id']).extras


class TestTheFlag(object):

    def test_sysadmin_hides_and_unhides(self, hw):
        extras = _hide(hw)
        assert extras['rewi_hidden'] == 'true'
        assert extras['note'] == 'kept'
        helpers.call_action('organization_patch', ctx(hw['sysadmin']),
                            id=hw['org']['id'], rewi_hidden_shown='1')
        extras = model.Group.get(hw['org']['id']).extras
        assert 'rewi_hidden' not in extras
        assert extras['note'] == 'kept'

    def test_org_admins_cannot_change_it(self, hw):
        _hide(hw, who='admin')
        assert 'rewi_hidden' not in model.Group.get(hw['org']['id']).extras
        _hide(hw)
        helpers.call_action('organization_patch', ctx(hw['admin']),
                            id=hw['org']['id'], rewi_hidden_shown='1',
                            description='edited')
        assert model.Group.get(hw['org']['id']).extras['rewi_hidden'] == \
            'true'

    def test_refused_while_it_owns_public_records(self, hw):
        helpers.call_action('package_create', ctx(hw['admin']),
                            **dataset_data(hw['org']['id'], 'meta_only'))
        with pytest.raises(tk.ValidationError) as info:
            _hide(hw)
        assert 'rewi_hidden' in info.value.error_dict

    def test_everything_it_owns_must_be_private(self, hw):
        _hide(hw)
        for tier in ('public', 'meta_only'):
            with pytest.raises(tk.ValidationError) as info:
                helpers.call_action('package_create', ctx(hw['admin']),
                                    **dataset_data(hw['org']['id'], tier))
            assert 'rewi_access_tier' in info.value.error_dict
        helpers.call_action('package_create', ctx(hw['admin']),
                            **dataset_data(hw['org']['id'], 'private'))


class TestNobodyElseFindsIt(object):

    @pytest.fixture
    def hidden(self, hw):
        _hide(hw)
        return hw

    def test_organization_show(self, hidden):
        # Not found, never "not authorized", which would confirm it exists.
        for who in (hidden['outsider'], None):
            with pytest.raises(tk.ObjectNotFound):
                helpers.call_action('organization_show', ctx(who),
                                    id=hidden['org']['name'])
            with pytest.raises(tk.ObjectNotFound):
                helpers.call_action('organization_activity_list', ctx(who),
                                    id=hidden['org']['id'])
        for who in ('member', 'admin', 'sysadmin'):
            shown = helpers.call_action('organization_show',
                                        ctx(hidden[who]),
                                        id=hidden['org']['name'])
            assert shown['title'] == 'Secret Lab'

    def test_lists_and_autocomplete(self, hidden):
        other = factories.Organization(name='hid-visible')
        for who, sees in ((hidden['outsider'], False), (None, False),
                          (hidden['member'], True),
                          (hidden['sysadmin'], True)):
            names = helpers.call_action('organization_list', ctx(who))
            assert ('hid-org' in names) is sees
            assert other['name'] in names
            full = helpers.call_action('organization_list', ctx(who),
                                       all_fields=True)
            assert ('hid-org' in [o['name'] for o in full]) is sees
            found = helpers.call_action('organization_autocomplete',
                                        ctx(who), q='Secret')
            assert bool(found) is sees

    def test_pages(self, app, hidden):
        assert app.get('/organization/hid-org', status=404)
        token = helpers.call_action('api_token_create', {
            'user': 'hid-outsider', 'ignore_auth': True},
            user='hid-outsider', name='t')['token']
        app.get('/organization/hid-org', headers={'Authorization': token},
                status=404)
        app.get('/organization/activity/hid-org',
                headers={'Authorization': token}, status=404)
        index = app.get('/organization/', headers={'Authorization': token})
        assert 'Secret Lab' not in index.body
        app.get('/organization/hid-org/request-membership',
                headers={'Authorization': token}, status=404)
        member = helpers.call_action('api_token_create', {
            'user': 'hid-member', 'ignore_auth': True},
            user='hid-member', name='t')['token']
        page = app.get('/organization/hid-org',
                       headers={'Authorization': member})
        assert 'Secret Lab' in page.body

    def test_form_checkbox_is_for_sysadmins(self, app, hidden):
        def token(name):
            return {'Authorization': helpers.call_action(
                'api_token_create', {'user': name, 'ignore_auth': True},
                user=name, name='t')['token']}
        admin_form = app.get('/organization/edit/hid-org',
                             headers=token('hid-admin'))
        assert 'data-testid="org-hidden"' not in admin_form.body
        sysadmin_form = app.get('/organization/edit/hid-org',
                                headers=token(hidden['sysadmin']['name']))
        assert 'data-testid="org-hidden"' in sysadmin_form.body
        assert 'name="rewi_hidden" value="true" checked' in \
            sysadmin_form.body
