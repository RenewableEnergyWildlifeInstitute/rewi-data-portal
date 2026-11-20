# encoding: utf-8
"""Side channels that hand out file locations or the exact study area
without going through package_show (architecture.md 6.4 E4/E5, 6.6, 5.4).

Each of these was found to leak in CKAN 2.11.6 before rewi_access chained
it: the activity snapshots (every list action and activity_show),
resource_search, current_package_list_with_resources, the followee lists,
and package_search over the whole-dataset JSON Solr stores.
"""
import json

import pytest

pytest.importorskip('ckan.tests.factories')

import ckan.plugins.toolkit as tk  # noqa: E402
from ckan.tests import factories, helpers  # noqa: E402

from .conftest import add_grant, ckan_markers, ctx, site_context  # noqa: E402

pytestmark = ckan_markers()

POINT = {'type': 'Point', 'coordinates': [-97.7431, 30.2672]}


def _exact_in(value) -> bool:
    """True if the exact coordinates appear anywhere in ``value``."""
    return '30.2672' in json.dumps(value, default=str)


@pytest.fixture
def located(world):
    """A META-ONLY and a PUBLIC dataset with an exact study area, updated
    once (two activities each), owned by the world's organization."""
    datasets = {}
    for tier in ('meta_only', 'public'):
        dataset = helpers.call_action(
            'package_create', ctx(world.user('administrator')),
            name='located-' + tier.replace('_', '-'),
            owner_org=world.org['id'],
            rewi_package_type='unvalidated', rewi_unvalidated_ack='true',
            rewi_access_tier=tier, rewi_location_precision='county',
            spatial=json.dumps(POINT))
        helpers.call_action('package_patch', ctx(world.user('administrator')),
                            id=dataset['id'], notes='second version')
        datasets[tier] = helpers.call_action('package_show', id=dataset['id'])
    assert _exact_in(datasets['meta_only']['rewi_spatial_exact'])
    return datasets


OUTSIDERS = ('anonymous', 'non_member', 'grantee')
INSIDERS = ('viewer', 'administrator', 'sysadmin')


class TestActivitySnapshots(object):
    """Activity snapshots hold the exact geometry and every URL."""

    def _lists(self, world, dataset, user):
        context = ctx(world.name(user))
        calls = {
            'package_activity_list': {'id': dataset['id']},
            'organization_activity_list': {'id': world.org['id']},
            'recently_changed_packages_activity_list': {},
        }
        return {name: helpers.call_action(name, dict(context), **kwargs)
                for name, kwargs in calls.items()}

    def test_outsiders_get_a_stub(self, world, located):
        for user in OUTSIDERS:
            for name, activities in self._lists(
                    world, located['meta_only'], user).items():
                assert activities, (user, name)
                for activity in activities:
                    if activity['object_id'] not in (
                            located['meta_only']['id'],
                            located['public']['id']):
                        continue
                    package = activity['data']['package']
                    assert not _exact_in(activity), (user, name)
                    assert 'resources' not in package, (user, name)
                    assert package['title'], (user, name)
                    assert package['name'], (user, name)

    def test_insiders_see_the_snapshot(self, world, located):
        for user in INSIDERS:
            activities = helpers.call_action(
                'package_activity_list', ctx(world.name(user)),
                id=located['meta_only']['id'])
            assert all(_exact_in(a['data']['package']) for a in activities), \
                user

    def test_dashboard_of_a_follower(self, world, located):
        follower = world.user('non_member')
        helpers.call_action('follow_dataset', ctx(follower),
                            id=located['meta_only']['id'])
        helpers.call_action('package_patch',
                            ctx(world.user('administrator')),
                            id=located['meta_only']['id'], notes='third')
        activities = helpers.call_action('dashboard_activity_list',
                                         ctx(follower))
        assert any(a['object_id'] == located['meta_only']['id']
                   for a in activities)
        assert not _exact_in(activities)

    def test_activity_show_without_data(self, world, located):
        activity_id = helpers.call_action(
            'package_activity_list', site_context(),
            id=located['meta_only']['id'])[0]['id']
        shown = helpers.call_action('activity_show', ctx(None),
                                    id=activity_id, include_data=False)
        assert not _exact_in(shown)
        member = helpers.call_action('activity_show',
                                     ctx(world.name('administrator')),
                                     id=activity_id, include_data=True)
        assert _exact_in(member)

    def test_snapshot_actions_are_members_only(self, world, located):
        activity_id = helpers.call_action(
            'package_activity_list', site_context(),
            id=located['public']['id'])[0]['id']
        for action in ('activity_data_show', 'activity_diff'):
            for user in OUTSIDERS:
                with pytest.raises(tk.NotAuthorized):
                    helpers.call_action(action, ctx(world.name(user)),
                                        id=activity_id, object_type='package')
        data = helpers.call_action('activity_data_show',
                                   ctx(world.name('administrator')),
                                   id=activity_id)
        assert _exact_in(data)

    def test_public_detail_still_hides_the_exact_area(self, world, located,
                                                      monkeypatch):
        """With ckan.auth.public_activity_stream_detail = true (not our
        setting) outsiders get the snapshot, redacted like package_show."""
        from ckanext.rewi_schemas.access import activity
        monkeypatch.setattr(activity, 'public_detail', lambda: True)
        activities = helpers.call_action(
            'package_activity_list', ctx(world.name('non_member')),
            id=located['meta_only']['id'])
        package = activities[0]['data']['package']
        assert 'resources' in package
        assert not _exact_in(activities)


class TestSolr(object):
    """Solr's stored dataset copy keeps the exact area (CKAN 2.11's
    package_show serves it to members), so it must never be searchable and
    never returned to outsiders."""

    def test_exact_area_is_not_searchable(self, world, located):
        sysadmin = factories.Sysadmin()
        # Solr's text analysis splits 30.2672 into "30" and "2672"; "30"
        # also occurs in the generalised envelope, so probe with the tokens
        # only the exact coordinates contain.
        for query in ('2672', '7431', '"30.2672"', 'rewi_spatial_exact:*',
                      'extras_rewi_spatial_exact:*'):
            result = helpers.call_action('package_search', ctx(sysadmin),
                                         q=query)
            assert result['count'] == 0, query

    def test_package_search_hides_it_from_outsiders(self, world, located):
        for user in OUTSIDERS + INSIDERS:
            result = helpers.call_action(
                'package_search', ctx(world.name(user)), q='name:located-*')
            assert result['results'], user
            leaked = _exact_in(result['results'])
            assert leaked == (user in INSIDERS), user

    def test_members_keep_it_on_show_and_update(self, world, located):
        dataset_id = located['meta_only']['id']
        shown = helpers.call_action('package_show',
                                    ctx(world.name('viewer')), id=dataset_id)
        assert _exact_in(shown['rewi_spatial_exact'])
        helpers.call_action('package_patch',
                            ctx(world.name('data_manager')), id=dataset_id,
                            notes='edited again')
        stored = helpers.call_action('package_show', id=dataset_id)
        assert json.loads(stored['rewi_spatial_exact']) == POINT


def _gated(dataset, resource_id):
    return 'http://test.ckan.net/dataset/{}/resource/{}/download'.format(
        dataset['name'], resource_id)


class TestResourceSearch(object):

    def test_urls_are_gated(self, world):
        meta = world.datasets['meta_only']
        public = world.datasets['public']
        for user in ('anonymous', 'non_member', 'expired_grantee'):
            result = helpers.call_action('resource_search',
                                         ctx(world.name(user)),
                                         query='name:data')
            by_id = {r['id']: r for r in result['results']}
            meta_res = world.resource('meta_only')['id']
            assert by_id[meta_res]['url'] == _gated(meta, meta_res), user
            public_res = world.resource('public')['id']
            # public files are downloadable by logged-in users only (R2)
            if user == 'anonymous':
                assert by_id[public_res]['url'] == _gated(public, public_res)
            else:
                assert 'data.csv' in by_id[public_res]['url']
            # PRIVATE resources are never returned by resource_search
            assert world.resource('private')['id'] not in by_id

    def test_grantee_and_members_get_the_file(self, world):
        meta_res = world.resource('meta_only')['id']
        for user in ('grantee', 'viewer', 'sysadmin'):
            result = helpers.call_action('resource_search',
                                         ctx(world.name(user)),
                                         query='name:data')
            by_id = {r['id']: r for r in result['results']}
            assert 'data.csv' in by_id[meta_res]['url'], user

    def test_url_queries_refused_for_non_sysadmins(self, world):
        for user in ('anonymous', 'non_member', 'administrator'):
            with pytest.raises(tk.ValidationError):
                helpers.call_action('resource_search', ctx(world.name(user)),
                                    query=['name:data', 'url:data.csv'])
        result = helpers.call_action('resource_search',
                                     ctx(world.name('sysadmin')),
                                     query='url:data.csv')
        assert result['count'] >= 2


class TestListsWithResources(object):

    def test_current_package_list_with_resources(self, world, located):
        for user in OUTSIDERS:
            rows = helpers.call_action('current_package_list_with_resources',
                                       ctx(world.name(user)), limit=50)
            by_id = {row['id']: row for row in rows}
            meta = world.datasets['meta_only']
            res = world.resource('meta_only')['id']
            url = by_id[meta['id']]['resources'][0]['url']
            if user == 'grantee':
                assert 'data.csv' in url
            else:
                assert url == _gated(meta, res), user
            assert world.datasets['private']['id'] not in by_id
            assert not _exact_in(rows), user

    def test_followee_lists(self, world, located):
        follower = world.user('non_member')
        for dataset in (world.datasets['meta_only'], located['meta_only']):
            helpers.call_action('follow_dataset', ctx(follower),
                                id=dataset['id'])
        meta = world.datasets['meta_only']
        res = world.resource('meta_only')['id']
        for action in ('dataset_followee_list', 'followee_list'):
            rows = helpers.call_action(action, ctx(follower),
                                       id=follower['id'])
            if action == 'followee_list':
                rows = [r['dict'] for r in rows if r['type'] == 'dataset']
            by_id = {row['id']: row for row in rows}
            assert by_id[meta['id']]['resources'][0]['url'] == \
                _gated(meta, res), action
            assert not _exact_in(rows), action

    def test_followee_list_owner_sees_member_view(self, world, located):
        viewer = world.user('viewer')
        helpers.call_action('follow_dataset', ctx(viewer),
                            id=located['meta_only']['id'])
        rows = helpers.call_action('dataset_followee_list', ctx(viewer),
                                   id=viewer['id'])
        assert _exact_in(rows)


class TestSysadminsUntouched(object):

    def test_sysadmin_reads_stored_values(self, world, located):
        sysadmin = factories.Sysadmin()
        activities = helpers.call_action('package_activity_list',
                                         ctx(sysadmin),
                                         id=located['meta_only']['id'])
        assert _exact_in(activities)


class TestGranteesSeeTheExactArea(object):
    """Client decision 2026-11-20: someone holding an active grant on a
    META-ONLY dataset can already download its locations, so they see the
    exact study area too. Expired and revoked grants, and grants on other
    datasets, do not count."""

    @pytest.fixture
    def granted(self, world, located):
        dataset = located['meta_only']
        add_grant(world.user('grantee')['id'], dataset['id'])
        add_grant(world.user('expired_grantee')['id'], dataset['id'],
                  days=-1)
        add_grant(world.user('revoked_grantee')['id'], dataset['id'],
                  revoked=True)
        return dataset

    def test_package_show(self, world, granted):
        for user, sees in (('grantee', True), ('expired_grantee', False),
                           ('revoked_grantee', False),
                           ('non_member', False), ('anonymous', False)):
            shown = helpers.call_action('package_show', ctx(world.name(user)),
                                        id=granted['id'])
            assert _exact_in(shown) == sees, user
            assert 'creator_user_id' not in shown, user

    def test_package_search(self, world, granted):
        for user, sees in (('grantee', True), ('expired_grantee', False)):
            result = helpers.call_action(
                'package_search', ctx(world.name(user)),
                q='name:located-meta-only')
            assert result['results'], user
            assert _exact_in(result['results']) == sees, user

    def test_not_on_other_datasets(self, world, granted, located):
        shown = helpers.call_action('package_show',
                                    ctx(world.name('grantee')),
                                    id=located['public']['id'])
        assert not _exact_in(shown)

    def test_grantee_cannot_edit_the_area(self, world, granted):
        with pytest.raises(tk.NotAuthorized):
            helpers.call_action('package_patch', ctx(world.name('grantee')),
                                id=granted['id'], spatial='')

    def test_old_snapshots_never_show_outsiders_the_area(self, world,
                                                         located,
                                                         monkeypatch):
        """Security review L2: with public activity detail on, an old
        snapshot's ``spatial`` (exact if the dataset was once PUBLIC and
        exact) is dropped for everyone who cannot see the exact area."""
        from ckanext.rewi_schemas.access import activity
        monkeypatch.setattr(activity, 'public_detail', lambda: True)
        admin = ctx(world.name('administrator'))
        dataset = helpers.call_action(
            'package_create', admin, name='once-exact',
            owner_org=world.org['id'], rewi_package_type='unvalidated',
            rewi_unvalidated_ack='true', rewi_access_tier='public',
            rewi_location_precision='exact', spatial=json.dumps(POINT))
        helpers.call_action('package_patch', admin, id=dataset['id'],
                            rewi_access_tier='meta_only',
                            rewi_location_precision='county')
        activities = helpers.call_action(
            'package_activity_list', ctx(world.name('non_member')),
            id=dataset['id'])
        assert len(activities) >= 2
        assert not _exact_in(activities)
        shown = helpers.call_action('package_show',
                                    ctx(world.name('non_member')),
                                    id=dataset['id'])
        assert not _exact_in(shown)
