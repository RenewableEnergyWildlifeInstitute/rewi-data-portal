# encoding: utf-8
"""META-ONLY requests and grants, membership requests, download statistics
and the nightly expiry (architecture.md 6.3, 6.5; R18, R21, R23, R26, R27).
Every transition must leave a rewi_audit row (5.4, R12)."""
import datetime

import pytest

pytest.importorskip('ckan.tests.factories')

import sqlalchemy as sa  # noqa: E402

import ckan.model as model  # noqa: E402
import ckan.plugins.toolkit as tk  # noqa: E402
from ckan.tests import factories, helpers  # noqa: E402

from ckanext.rewi_schemas.access import lifecycle  # noqa: E402
from ckanext.rewi_schemas.access import model as am  # noqa: E402

from .conftest import add_grant, ckan_markers, ctx  # noqa: E402

pytestmark = ckan_markers()


def audit_actions(object_id=None):
    model.Session.expire_all()
    query = model.Session.query(am.Audit)
    if object_id is not None:
        query = query.filter(am.Audit.object_id == object_id)
    return [row.action for row in query.order_by(am.Audit.id)]


@pytest.fixture
def requester():
    return factories.User(email='requester@example.org')


def _request(world, requester, **kwargs):
    data = {'package_id': world.datasets['meta_only']['id'],
            'intended_use': 'Occupancy model for my thesis',
            'terms_accepted': True}
    data.update(kwargs)
    return helpers.call_action('rewi_access_request_create', ctx(requester),
                               **data)


class TestAccessRequestCreate(object):

    def test_creates_pending_request_and_mails_owners(self, world,
                                                       requester, mails):
        req = _request(world, requester, requested_days=30)
        assert req['status'] == 'pending'
        assert req['requested_days'] == 30
        assert req['org_id'] == world.org['id']
        assert req['requester']['name'] == requester['name']
        assert audit_actions(req['id']) == ['rewi_access_request_create']
        # Administrators and Data Managers decide; Viewers are not asked.
        assert {m['to'] for m in mails} == {world.name('administrator'),
                                            world.name('data_manager')}
        assert all('Occupancy model' in m['body'] for m in mails)

    def test_one_pending_request_per_dataset(self, world, requester):
        _request(world, requester)
        with pytest.raises(tk.ValidationError):
            _request(world, requester)

    def test_partial_unique_index_backs_it_up(self, world, requester):
        _request(world, requester)
        model.Session.add(am.AccessRequest(
            package_id=world.datasets['meta_only']['id'],
            requester_id=requester['id'], status='pending'))
        with pytest.raises(sa.exc.IntegrityError):
            model.Session.commit()
        model.Session.rollback()

    def test_only_meta_only(self, world, requester):
        for case in ('public', 'private', 'public_embargo_ended'):
            with pytest.raises(tk.NotAuthorized):
                _request(world, requester,
                         package_id=world.datasets[case]['id'])

    def test_embargoed_public_takes_requests_and_grants_work_at_once(
            self, world, requester):
        """Client decision 2026-12-14 (architecture.md 6.7)."""
        dataset = world.datasets['public_embargoed']
        resource_id = world.resource('public_embargoed')['id']
        with pytest.raises(tk.NotAuthorized):
            helpers.call_auth('rewi_resource_download', ctx(requester),
                              id=resource_id)
        req = _request(world, requester, package_id=dataset['id'])
        decided = helpers.call_action(
            'rewi_access_request_decide', ctx(world.user('data_manager')),
            id=req['id'], decision='approve')
        assert decided['grant']['package_id'] == dataset['id']
        assert helpers.call_auth('rewi_resource_download', ctx(requester),
                                 id=resource_id)

    def test_members_and_anonymous_cannot_request(self, world):
        with pytest.raises(tk.NotAuthorized):
            _request(world, world.user('viewer'))
        with pytest.raises(tk.NotAuthorized):
            helpers.call_action(
                'rewi_access_request_create', ctx(None),
                package_id=world.datasets['meta_only']['id'],
                intended_use='x', terms_accepted=True)

    def test_terms_and_use_are_required(self, world, requester):
        with pytest.raises(tk.ValidationError) as err:
            _request(world, requester, terms_accepted=False)
        assert 'terms_accepted' in err.value.error_dict
        with pytest.raises(tk.ValidationError) as err:
            _request(world, requester, intended_use='')
        assert 'intended_use' in err.value.error_dict

    def test_requested_days_capped(self, world, requester):
        with pytest.raises(tk.ValidationError) as err:
            _request(world, requester, requested_days=366)
        assert 'requested_days' in err.value.error_dict

    def test_resource_must_belong_to_dataset(self, world, requester):
        with pytest.raises(tk.ValidationError):
            _request(world, requester,
                     resource_id=world.resource('public')['id'])
        req = _request(world, requester,
                       resource_id=world.resource('meta_only')['id'])
        assert req['resource_id'] == world.resource('meta_only')['id']


class TestDecide(object):

    def test_approve_creates_a_working_grant(self, world, requester, mails):
        req = _request(world, requester, requested_days=10)
        resource_id = world.resource('meta_only')['id']
        with pytest.raises(tk.NotAuthorized):
            helpers.call_auth('rewi_resource_download', ctx(requester),
                              id=resource_id)
        decided = helpers.call_action(
            'rewi_access_request_decide', ctx(world.user('data_manager')),
            id=req['id'], decision='approve', note='Enjoy')
        assert decided['status'] == 'approved'
        grant = decided['grant']
        assert grant['resource_id'] is None
        expires = datetime.datetime.fromisoformat(grant['expires_at'])
        delta = expires - am.now()
        assert datetime.timedelta(days=9) < delta <= datetime.timedelta(
            days=10)
        assert helpers.call_auth('rewi_resource_download', ctx(requester),
                                 id=resource_id)
        assert audit_actions(req['id']) == ['rewi_access_request_create',
                                            'rewi_access_request_decide']
        assert any(m['to'] == requester['name'] and 'approved' in m['body']
                   for m in mails)

    def test_resource_scope(self, world, requester, make_dataset,
                            create_with_upload):
        req = _request(world, requester,
                       resource_id=world.resource('meta_only')['id'])
        decided = helpers.call_action(
            'rewi_access_request_decide', ctx(world.user('administrator')),
            id=req['id'], decision='approve', scope='resource')
        assert decided['grant']['resource_id'] == \
            world.resource('meta_only')['id']

    def test_deny(self, world, requester, mails):
        req = _request(world, requester)
        decided = helpers.call_action(
            'rewi_access_request_decide', ctx(world.user('data_manager')),
            id=req['id'], decision='deny', note='Not for commercial use')
        assert decided['status'] == 'denied'
        assert decided['grant'] is None
        assert decided['decision_note'] == 'Not for commercial use'
        with pytest.raises(tk.ValidationError):
            helpers.call_action(
                'rewi_access_request_decide', ctx(world.user('data_manager')),
                id=req['id'], decision='approve')

    def test_viewers_and_outsiders_cannot_decide(self, world, requester):
        req = _request(world, requester)
        for user in (world.user('viewer'), world.user('non_member'),
                     requester):
            with pytest.raises(tk.NotAuthorized):
                helpers.call_action('rewi_access_request_decide', ctx(user),
                                    id=req['id'], decision='approve')

    def test_expiry_capped_at_max_grant_days(self, world, requester):
        req = _request(world, requester)
        too_late = (am.now() + datetime.timedelta(days=400)).date()
        with pytest.raises(tk.ValidationError) as err:
            helpers.call_action(
                'rewi_access_request_decide', ctx(world.user('data_manager')),
                id=req['id'], decision='approve',
                expires_at=too_late.isoformat())
        assert 'expires_at' in err.value.error_dict
        # nothing half-changed
        model.Session.expire_all()
        row = model.Session.query(am.AccessRequest).get(req['id'])
        assert row.status == 'pending'
        assert model.Session.query(am.AccessGrant).filter(
            am.AccessGrant.request_id == req['id']).count() == 0
        last_day = (am.now() + datetime.timedelta(days=365)).date()
        decided = helpers.call_action(
            'rewi_access_request_decide', ctx(world.user('data_manager')),
            id=req['id'], decision='approve',
            expires_at=last_day.isoformat())
        assert decided['grant']['expires_at'].startswith(
            last_day.isoformat())

    @pytest.mark.ckan_config('rewi.access.max_grant_days', '30')
    def test_max_grant_days_is_configurable(self, world, requester):
        with pytest.raises(tk.ValidationError):
            _request(world, requester, requested_days=31)
        req = _request(world, requester, requested_days=30)
        with pytest.raises(tk.ValidationError):
            helpers.call_action(
                'rewi_access_request_decide', ctx(world.user('data_manager')),
                id=req['id'], decision='approve',
                expires_at=(am.now() + datetime.timedelta(days=45)
                            ).isoformat())

    def test_expiry_in_the_past_refused(self, world, requester):
        req = _request(world, requester)
        with pytest.raises(tk.ValidationError):
            helpers.call_action(
                'rewi_access_request_decide', ctx(world.user('data_manager')),
                id=req['id'], decision='approve', expires_at='2020-01-01')


class TestWithdrawRevokeList(object):

    def test_withdraw(self, world, requester):
        req = _request(world, requester)
        with pytest.raises(tk.NotAuthorized):
            helpers.call_action('rewi_access_request_withdraw',
                                ctx(world.user('non_member')), id=req['id'])
        result = helpers.call_action('rewi_access_request_withdraw',
                                     ctx(requester), id=req['id'])
        assert result['status'] == 'withdrawn'
        assert 'rewi_access_request_withdraw' in audit_actions(req['id'])
        # a new request is possible again
        _request(world, requester)

    def test_revoke_stops_downloads(self, world, requester, mails):
        req = _request(world, requester)
        decided = helpers.call_action(
            'rewi_access_request_decide', ctx(world.user('data_manager')),
            id=req['id'], decision='approve')
        grant_id = decided['grant']['id']
        with pytest.raises(tk.NotAuthorized):
            helpers.call_action('rewi_access_grant_revoke',
                                ctx(world.user('viewer')), id=grant_id)
        revoked = helpers.call_action(
            'rewi_access_grant_revoke', ctx(world.user('administrator')),
            id=grant_id, note='Project ended')
        assert revoked['active'] is False
        with pytest.raises(tk.NotAuthorized):
            helpers.call_auth('rewi_resource_download', ctx(requester),
                              id=world.resource('meta_only')['id'])
        assert audit_actions(grant_id) == ['rewi_access_grant_revoke']
        assert any(m['to'] == requester['name'] for m in mails)

    def test_lists(self, world, requester):
        req = _request(world, requester)
        own = helpers.call_action('rewi_access_request_list', ctx(requester))
        assert [r['id'] for r in own] == [req['id']]
        org = helpers.call_action('rewi_access_request_list',
                                  ctx(world.user('data_manager')),
                                  org_id=world.org['name'], status='pending')
        assert [r['id'] for r in org] == [req['id']]
        with pytest.raises(tk.NotAuthorized):
            helpers.call_action('rewi_access_request_list',
                                ctx(world.user('viewer')),
                                org_id=world.org['id'])
        with pytest.raises(tk.NotAuthorized):
            helpers.call_action('rewi_access_request_list', ctx(requester),
                                package_id=world.datasets['meta_only']['id'])
        shown = helpers.call_action('rewi_access_request_show',
                                    ctx(requester), id=req['id'])
        assert shown['package']['name'] == world.datasets['meta_only']['name']
        with pytest.raises(tk.NotAuthorized):
            helpers.call_action('rewi_access_request_show',
                                ctx(world.user('non_member')), id=req['id'])

    def test_grant_lists(self, world):
        own = helpers.call_action('rewi_access_grant_list',
                                  ctx(world.user('grantee')),
                                  active_only=True)
        assert len(own) == len(world.datasets)
        assert all(g['user_id'] == world.user('grantee')['id'] for g in own)
        org = helpers.call_action('rewi_access_grant_list',
                                  ctx(world.user('data_manager')),
                                  org_id=world.org['id'])
        # active, expired and revoked, on every dataset
        assert len(org) == 3 * len(world.datasets)
        with pytest.raises(tk.NotAuthorized):
            helpers.call_action('rewi_access_grant_list',
                                ctx(world.user('non_member')),
                                org_id=world.org['id'])
        with pytest.raises(tk.NotAuthorized):
            helpers.call_action('rewi_access_grant_list',
                                ctx(world.user('non_member')),
                                user_id=world.user('grantee')['id'])


class TestMembership(object):

    def test_request_then_admin_approves(self, world, requester, mails):
        req = helpers.call_action(
            'rewi_membership_request_create', ctx(requester),
            org_id=world.org['name'], message='I work on the Alpha sites',
            requested_role='editor')
        assert req['status'] == 'pending'
        # R26: asking grants nothing
        assert not helpers.call_action(
            'organization_list_for_user', ctx(requester),
            permission='read')
        assert {m['to'] for m in mails} == {world.name('administrator')}
        # R27: Data Managers cannot approve
        with pytest.raises(tk.NotAuthorized):
            helpers.call_action('rewi_membership_request_decide',
                                ctx(world.user('data_manager')),
                                id=req['id'], decision='approve')
        with pytest.raises(tk.NotAuthorized):
            helpers.call_action('rewi_membership_request_list',
                                ctx(world.user('data_manager')),
                                org_id=world.org['id'])
        queue = helpers.call_action('rewi_membership_request_list',
                                    ctx(world.user('administrator')),
                                    org_id=world.org['id'])
        assert [r['id'] for r in queue] == [req['id']]
        decided = helpers.call_action(
            'rewi_membership_request_decide',
            ctx(world.user('administrator')), id=req['id'],
            decision='approve', role='member')
        assert decided['status'] == 'approved'
        assert decided['decided_role'] == 'member'
        orgs = helpers.call_action('organization_list_for_user',
                                   ctx(requester), permission='read')
        assert [o['id'] for o in orgs] == [world.org['id']]
        member = model.Session.query(model.Member).filter(
            model.Member.group_id == world.org['id'],
            model.Member.table_id == requester['id'],
            model.Member.state == 'active').one()
        assert member.capacity == 'member'
        actions = audit_actions()
        assert 'rewi_membership_request_create' in actions
        assert 'rewi_membership_request_decide' in actions
        assert 'member_create' in actions

    def test_deny_and_withdraw(self, world, requester):
        req = helpers.call_action('rewi_membership_request_create',
                                  ctx(requester), org_id=world.org['id'])
        with pytest.raises(tk.ValidationError):
            helpers.call_action('rewi_membership_request_create',
                                ctx(requester), org_id=world.org['id'])
        denied = helpers.call_action(
            'rewi_membership_request_decide',
            ctx(world.user('administrator')), id=req['id'], decision='deny',
            note='Please ask your PI')
        assert denied['status'] == 'denied'
        again = helpers.call_action('rewi_membership_request_create',
                                    ctx(requester), org_id=world.org['id'])
        withdrawn = helpers.call_action('rewi_membership_request_withdraw',
                                        ctx(requester), id=again['id'])
        assert withdrawn['status'] == 'withdrawn'
        actions = audit_actions()
        assert actions.count('rewi_membership_request_create') == 2
        assert 'rewi_membership_request_withdraw' in actions

    def test_members_and_anonymous_cannot_request(self, world):
        with pytest.raises(tk.NotAuthorized):
            helpers.call_action('rewi_membership_request_create',
                                ctx(world.user('viewer')),
                                org_id=world.org['id'])
        with pytest.raises(tk.NotAuthorized):
            helpers.call_action('rewi_membership_request_create', ctx(None),
                                org_id=world.org['id'])

    def test_cannot_ask_for_admin(self, world, requester):
        with pytest.raises(tk.ValidationError):
            helpers.call_action('rewi_membership_request_create',
                                ctx(requester), org_id=world.org['id'],
                                requested_role='admin')

    def test_no_self_join(self, world, requester):
        """R26: core membership actions need the membership permission."""
        for action in ('organization_member_create', 'member_create'):
            with pytest.raises(tk.NotAuthorized):
                helpers.call_action(
                    action, ctx(requester), id=world.org['id'],
                    username=requester['name'], role='member',
                    object=requester['id'], object_type='user',
                    capacity='member')
        # Data Managers cannot add members either (R27)
        with pytest.raises(tk.NotAuthorized):
            helpers.call_action(
                'organization_member_create',
                ctx(world.user('data_manager')), id=world.org['id'],
                username=requester['name'], role='member')


class TestDownloadStats(object):

    def test_counts(self, app, world):
        for user in ('non_member', 'viewer', 'non_member'):
            app.get('/dataset/{}/resource/{}/download'.format(
                world.datasets['public']['name'],
                world.resource('public')['id']), headers=world.headers(user))
        app.get('/dataset/{}/resource/{}/download'.format(
            world.datasets['meta_only']['name'],
            world.resource('meta_only')['id']),
            headers=world.headers('grantee'))
        stats = helpers.call_action('rewi_download_stats',
                                    ctx(world.user('viewer')),
                                    org_id=world.org['id'], months=12)
        assert stats['distinct_users'] == 3
        month = am.now().strftime('%Y-%m')
        assert {'month': month, 'tier': 'public', 'channel': 'filestore',
                'n': 3} in stats['by_month']
        assert {'month': month, 'tier': 'meta_only',
                'channel': 'filestore', 'n': 1} in stats['by_month']
        top = stats['top_resources'][0]
        assert top == {'resource_id': world.resource('public')['id'],
                       'name': 'data', 'n': 3}

    def test_members_only(self, world):
        with pytest.raises(tk.NotAuthorized):
            helpers.call_action('rewi_download_stats',
                                ctx(world.user('non_member')),
                                org_id=world.org['id'])
        assert helpers.call_action('rewi_download_stats',
                                   ctx(world.user('sysadmin')),
                                   org_id=world.org['id'])['by_month'] == []


class TestExpire(object):

    def test_expire_grants_requests_and_remind(self, world, requester,
                                               mails):
        stale = am.AccessRequest(
            package_id=world.datasets['meta_only']['id'],
            org_id=world.org['id'], requester_id=requester['id'],
            intended_use='x', requested_days=5, terms_accepted=True,
            status='pending',
            created=am.now() - datetime.timedelta(days=31))
        model.Session.add(stale)
        model.Session.commit()
        soon = add_grant(world.user('non_member')['id'],
                         world.datasets['meta_only']['id'], days=3)
        result = lifecycle.expire()
        # the world's expired grants (one per dataset)
        assert result['grants_expired'] == len(world.datasets)
        assert result['requests_expired'] == 1
        assert result['reminders_sent'] == 1
        model.Session.expire_all()
        assert model.Session.query(am.AccessRequest).get(
            stale.id).status == 'expired'
        assert model.Session.query(am.AccessGrant).get(
            soon.id).reminder_sent_at is not None
        actions = audit_actions()
        assert actions.count('rewi_access_grant_expire') == \
            len(world.datasets)
        assert actions.count('rewi_access_request_expire') == 1
        assert {m['to'] for m in mails} >= {requester['name'],
                                           world.name('non_member')}
        # idempotent
        assert lifecycle.expire() == {'grants_expired': 0,
                                      'requests_expired': 0,
                                      'reminders_sent': 0,
                                      'warehouse_requests_expired': 0}

    def test_expiry_does_not_depend_on_cron(self, world):
        """E3 reads expires_at on every check."""
        with pytest.raises(tk.NotAuthorized):
            helpers.call_auth('rewi_resource_download',
                              ctx(world.user('expired_grantee')),
                              id=world.resource('meta_only')['id'])

    def test_cli(self, cli, world):
        from ckanext.rewi_schemas.access.cli import rewi_access
        result = cli.invoke(rewi_access, ['expire'])
        assert result.exit_code == 0, result.output
        assert 'grants_expired: {}'.format(len(world.datasets)) in \
            result.output
        result = cli.invoke(rewi_access, ['reconcile-activity'])
        assert result.exit_code == 0, result.output
