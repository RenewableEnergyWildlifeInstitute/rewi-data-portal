# encoding: utf-8
"""The access matrix (architecture.md 6.4 E1-E7; R2, R20, R21; 6.7, 7.3).

Every user kind (project members included) x every tier (and Public under
embargo, and after it) x every channel that hands out file contents
or file locations, checked against ``expected_download`` /
``expected_visible`` in conftest.py (the E3 rule written out independently
of the code under test). Each test walks the whole users x tiers grid of
one channel and reports every mismatch at once.
"""
import pytest

pytest.importorskip('ckan.tests.factories')

import ckan.model as model  # noqa: E402
import ckan.plugins.toolkit as tk  # noqa: E402
from ckan.tests import factories, helpers  # noqa: E402

from ckanext.rewi_schemas.access import middleware  # noqa: E402
from ckanext.rewi_schemas.access import model as am  # noqa: E402

from .conftest import (CASES, USERS, ckan_markers, ctx,  # noqa: E402
                       expected_download, expected_visible)

pytestmark = ckan_markers()


def _grid():
    return [(user, case) for user in USERS for case in CASES]


def _report(mismatches):
    assert not mismatches, '\n'.join(mismatches)


def _gated(world, tier):
    dataset = world.datasets[tier]
    return 'http://test.ckan.net/dataset/{}/resource/{}/download'.format(
        dataset['name'], world.resource(tier)['id'])


class TestDownloadView(object):
    """E2: the file and redirect download through every endpoint."""

    def test_every_download_endpoint_is_gated(self, app):
        flask_app = app.flask_app
        endpoints = middleware.download_endpoints(flask_app)
        assert 'resource.download' in endpoints
        assert 'dataset_resource.download' in endpoints
        core = middleware._core_download()
        for endpoint in endpoints:
            view = flask_app.view_functions[endpoint]
            assert getattr(view, middleware.WRAPPED_ATTR, None) is core, \
                endpoint

    def test_matrix(self, app, world):
        mismatches = []
        before = model.Session.query(am.DownloadEvent).count()
        allowed = 0
        for user, tier in _grid():
            dataset = world.datasets[tier]
            resource = world.resource(tier)
            for url in (
                    '/dataset/{}/resource/{}/download'.format(
                        dataset['name'], resource['id']),
                    '/dataset/{}/resource/{}/download/data.csv'.format(
                        dataset['id'], resource['id'])):
                response = app.get(url, headers=world.headers(user),
                                   follow_redirects=False)
                if user == 'anonymous':
                    ok = response.status_code == 302 and \
                        '/user/login' in response.headers['Location'] and \
                        'came_from=' in response.headers['Location']
                elif expected_download(user, tier):
                    ok = response.status_code == 200 and \
                        response.data == b'a,b\n1,2\n3,4\n'
                    allowed += 1
                else:
                    ok = response.status_code == 403
                if not ok:
                    mismatches.append('{} {} {}: {}'.format(
                        user, tier, url, response.status_code))
        _report(mismatches)
        model.Session.expire_all()
        events = model.Session.query(am.DownloadEvent).count() - before
        assert events == allowed

    def test_resource_of_another_dataset_cannot_borrow_its_tier(
            self, app, world):
        """The dataset in the URL is ignored: the resource row decides."""
        public = world.datasets['public']
        private_resource = world.resource('private')
        response = app.get('/dataset/{}/resource/{}/download'.format(
            public['name'], private_resource['id']),
            headers=world.headers('non_member'), follow_redirects=False)
        assert response.status_code == 403

    def test_grant_download_records_the_grant(self, app, world):
        response = app.get('/dataset/{}/resource/{}/download'.format(
            world.datasets['meta_only']['name'],
            world.resource('meta_only')['id']),
            headers=world.headers('grantee'))
        assert response.status_code == 200
        event = model.Session.query(am.DownloadEvent).order_by(
            am.DownloadEvent.id.desc()).first()
        assert event.channel == 'filestore'
        assert event.tier == 'meta_only'
        assert event.user_id == world.user('grantee')['id']
        assert event.grant_id is not None
        assert event.org_id == world.org['id']


class TestEmbargoAndProjects(object):
    """Who keeps downloads under embargo, and project members (6.7, 7.3)."""

    def test_grant_on_an_embargoed_dataset_is_recorded(self, app, world):
        response = app.get('/dataset/{}/resource/{}/download'.format(
            world.datasets['public_embargoed']['name'],
            world.resource('public_embargoed')['id']),
            headers=world.headers('grantee'))
        assert response.status_code == 200
        event = model.Session.query(am.DownloadEvent).order_by(
            am.DownloadEvent.id.desc()).first()
        assert event.grant_id is not None
        assert event.tier == 'public'

    def test_project_member_download_names_no_grant(self, app, world):
        response = app.get('/dataset/{}/resource/{}/download'.format(
            world.datasets['meta_only']['name'],
            world.resource('meta_only')['id']),
            headers=world.headers('project_member'))
        assert response.status_code == 200
        event = model.Session.query(am.DownloadEvent).order_by(
            am.DownloadEvent.id.desc()).first()
        assert event.user_id == world.user('project_member')['id']
        assert event.grant_id is None

    def test_only_listed_people_count(self, world):
        """Members of a project's partner organization are not project
        members unless listed; nor is anyone once the project is gone."""
        from ckanext.rewi_schemas.access import policy
        from .conftest import add_project
        partner = factories.User()
        partner_org = factories.Organization(users=[
            {'name': partner['name'], 'capacity': 'admin'}])
        project = add_project(world.org['id'], [],
                              partner_org_ids=[partner_org['id']])
        assert not policy.is_project_member(
            model.User.get(partner['id']), project.id)
        pkg = model.Package.get(world.datasets['meta_only']['id'])
        project_id = pkg.extras['research_project']
        member = model.User.get(world.user('project_member')['id'])
        assert policy.is_project_member(member, project_id)
        model.Package.get(project_id).state = 'deleted'
        model.Session.commit()
        assert not policy.decide(member, pkg.resources[0]).allowed

    def test_sees_exact_follows_the_same_people(self, world):
        from ckanext.rewi_schemas.access import policy
        mismatches = []
        for user, case in _grid():
            dataset = world.datasets[case]
            access = policy.PackageAccess(world.name(user) or None, dataset)
            expected = user in ('viewer', 'data_manager', 'administrator',
                                'sysadmin') or (
                case in ('meta_only', 'public_embargoed')
                and user in ('grantee', 'project_member'))
            if access.sees_exact != expected:
                mismatches.append('{} {}: {}'.format(user, case,
                                                     access.sees_exact))
        _report(mismatches)

    def test_batch_access_agrees(self, world):
        from ckanext.rewi_schemas.access import policy
        mismatches = []
        datasets = list(world.datasets.items())
        for user in USERS:
            batch = policy.BatchAccess(world.name(user) or None,
                                       [d for _c, d in datasets])
            for case, dataset in datasets:
                got = batch.for_package(dataset).can_download(
                    dataset['resources'][0]['id'])
                if got != expected_download(user, case):
                    mismatches.append('{} {}: {}'.format(user, case, got))
        _report(mismatches)


class TestPackageShow(object):
    """E1 + E4: visibility and URL redaction."""

    def test_api_token_matrix(self, app, world):
        """The same rule over HTTP with an API token, as a script sees it."""
        mismatches = []
        for user, tier in _grid():
            response = app.get('/api/3/action/package_show',
                               query_string={'id': world.datasets[tier]['id']},
                               headers=world.headers(user))
            visible = response.status_code == 200
            if visible != expected_visible(user, tier):
                mismatches.append('{} {}: {}'.format(
                    user, tier, response.status_code))
            elif not visible and response.status_code != 404:
                mismatches.append('{} {}: {} not 404'.format(
                    user, tier, response.status_code))
        _report(mismatches)

    def test_matrix(self, world):
        mismatches = []
        for user, tier in _grid():
            dataset = world.datasets[tier]
            try:
                shown = helpers.call_action(
                    'package_show', ctx(world.name(user)), id=dataset['id'])
            except (tk.NotAuthorized, tk.ObjectNotFound):
                # A hidden dataset answers 404 (ObjectNotFound), not 403, so
                # a non-member cannot tell it from a missing one (E1, R21).
                if expected_visible(user, tier):
                    mismatches.append('{} {}: hidden'.format(user, tier))
                continue
            if not expected_visible(user, tier):
                mismatches.append('{} {}: visible'.format(user, tier))
                continue
            url = shown['resources'][0]['url']
            if expected_download(user, tier):
                ok = url != _gated(world, tier) and 'data.csv' in url
            else:
                ok = url == _gated(world, tier)
            if not ok:
                mismatches.append('{} {}: url {}'.format(user, tier, url))
        _report(mismatches)

    def test_resource_show_is_redacted_too(self, world):
        shown = helpers.call_action(
            'resource_show', ctx(world.name('non_member')),
            id=world.resource('meta_only')['id'])
        assert shown['url'] == _gated(world, 'meta_only')

    def test_ignore_auth_sees_the_stored_url(self, world):
        shown = helpers.call_action('package_show',
                                    id=world.datasets['meta_only']['id'])
        assert shown['resources'][0]['url'] != _gated(world, 'meta_only')


class TestPackageSearch(object):
    """E4 + E5: no file URLs through search, not even via fl / facets."""

    def test_res_url_never_reaches_solr(self, world):
        from ckan.lib.search import query_for
        query = query_for(model.Package)
        query.run({'q': '*:*', 'fl': 'id,res_url', 'rows': 50},
                  permission_labels=None)
        assert query.results
        assert all('res_url' not in row for row in query.results)

    def test_matrix(self, world):
        mismatches = []
        for user in USERS:
            result = helpers.call_action(
                'package_search', ctx(world.name(user)),
                q='*:*', include_private=True, rows=50,
                fl=['id', 'res_url', 'validated_data_dict'],
                **{'facet.field': ['res_url', 'organization',
                                   'rewi_access_tier']})
            # Sysadmins are trusted with every field (E5 is for
            # non-sysadmins); res_url is not indexed for anyone.
            allowed = {'id', 'validated_data_dict'} if user == 'sysadmin' \
                else {'id'}
            for row in result['results']:
                leaked = set(row) - allowed
                if leaked:
                    mismatches.append('{}: fl leaked {}'.format(
                        user, sorted(leaked)))
            if result['search_facets'].get('res_url', {}).get('items'):
                mismatches.append('{}: res_url facet'.format(user))
            if user != 'sysadmin' and 'res_url' in result['search_facets']:
                mismatches.append('{}: res_url facet requested'.format(user))
            full = helpers.call_action(
                'package_search', ctx(world.name(user)), q='*:*',
                include_private=True, rows=50)
            by_id = {row['id']: row for row in full['results']}
            for tier in CASES:
                dataset = world.datasets[tier]
                row = by_id.get(dataset['id'])
                if row is None:
                    if expected_visible(user, tier):
                        mismatches.append('{} {}: not found'.format(
                            user, tier))
                    continue
                if not expected_visible(user, tier):
                    mismatches.append('{} {}: found'.format(user, tier))
                    continue
                url = row['resources'][0]['url']
                redacted = url == _gated(world, tier)
                if redacted == expected_download(user, tier):
                    mismatches.append('{} {}: url {}'.format(
                        user, tier, url))
        _report(mismatches)

    def test_sysadmin_fl_is_untouched(self, world):
        result = helpers.call_action(
            'package_search', ctx(world.name('sysadmin')), q='*:*',
            fl=['id', 'validated_data_dict'])
        assert all('validated_data_dict' in row for row in result['results'])

    def test_tier_is_indexed_and_facetable(self, world):
        result = helpers.call_action(
            'package_search', ctx(world.name('non_member')), q='*:*',
            **{'facet.field': ['rewi_access_tier']})
        names = {item['name'] for item in
                 result['search_facets']['rewi_access_tier']['items']}
        assert names == {'public', 'meta_only'}


@pytest.fixture
def datastore_world(world):
    for tier in CASES:
        helpers.call_action('datastore_create',
                            resource_id=world.resource(tier)['id'],
                            records=[{'a': 1, 'b': 2}], force=True)
    return world


class TestDatastore(object):
    """E6: the datastore API, _table_metadata and the dump view."""

    def test_search_matrix(self, datastore_world):
        world = datastore_world
        mismatches = []
        for user, tier in _grid():
            try:
                result = helpers.call_action(
                    'datastore_search', ctx(world.name(user)),
                    resource_id=world.resource(tier)['id'])
                got = bool(result['records'])
            except tk.NotAuthorized:
                got = False
            if got != expected_download(user, tier):
                mismatches.append('{} {}: {}'.format(user, tier, got))
        _report(mismatches)

    def test_table_metadata_is_sysadmin_only(self, datastore_world):
        world = datastore_world
        for user in USERS:
            if user == 'sysadmin':
                result = helpers.call_action(
                    'datastore_search', ctx(world.name(user)),
                    resource_id='_table_metadata')
                assert result['records']
                continue
            with pytest.raises(tk.NotAuthorized):
                helpers.call_action('datastore_search',
                                    ctx(world.name(user)),
                                    resource_id='_table_metadata')

    def test_dump_matrix(self, app, datastore_world):
        world = datastore_world
        mismatches = []
        before = model.Session.query(am.DownloadEvent).filter(
            am.DownloadEvent.channel == 'datastore_dump').count()
        allowed = 0
        for user, tier in _grid():
            response = app.get('/datastore/dump/{}'.format(
                world.resource(tier)['id']), headers=world.headers(user))
            ok_expected = expected_download(user, tier)
            allowed += ok_expected
            got = response.status_code == 200 and b'1' in response.data
            if got != ok_expected:
                mismatches.append('{} {}: {}'.format(
                    user, tier, response.status_code))
        _report(mismatches)
        model.Session.expire_all()
        dumps = model.Session.query(am.DownloadEvent).filter(
            am.DownloadEvent.channel == 'datastore_dump').count() - before
        # sysadmin dumps are recorded too; one event per dump, not per page
        assert dumps == allowed

    def test_api_reads_are_recorded(self, app, datastore_world):
        world = datastore_world
        response = app.get(
            '/api/3/action/datastore_search',
            query_string={'resource_id': world.resource('public')['id']},
            headers=world.headers('non_member'))
        assert response.status_code == 200
        event = model.Session.query(am.DownloadEvent).order_by(
            am.DownloadEvent.id.desc()).first()
        assert event.channel == 'datastore'
        assert event.user_id == world.user('non_member')['id']


class TestValidationReports(object):
    """E7: resource validation reports quote cell values."""

    def test_matrix(self, world):
        from ckanext.validation.model import Validation
        for tier in CASES:
            model.Session.add(Validation(
                resource_id=world.resource(tier)['id'], status='failure',
                report={'tables': [{'errors': [{'cell': 'secret'}]}]}))
        model.Session.commit()
        mismatches = []
        for user, tier in _grid():
            try:
                helpers.call_action(
                    'resource_validation_show', ctx(world.name(user)),
                    resource_id=world.resource(tier)['id'])
                got = True
            except tk.NotAuthorized:
                got = False
            if got != expected_download(user, tier):
                mismatches.append('{} {}: {}'.format(user, tier, got))
        _report(mismatches)

    def test_package_validation_report_needs_dataset_access(self, world):
        mismatches = []
        for user, tier in _grid():
            try:
                helpers.call_action(
                    'rewi_package_validation_show', ctx(world.name(user)),
                    id=world.datasets[tier]['id'])
                got = True
            except tk.NotAuthorized:
                got = False
            if got != expected_download(user, tier):
                mismatches.append('{} {}: {}'.format(user, tier, got))
        _report(mismatches)

    def test_resource_grant_does_not_open_package_report(self, world):
        from .conftest import add_grant
        from ckan.tests import factories
        user = factories.User()
        add_grant(user['id'], world.datasets['meta_only']['id'],
                  resource_id=world.resource('meta_only')['id'])
        assert helpers.call_auth(
            'rewi_resource_download', ctx(user),
            id=world.resource('meta_only')['id'])
        with pytest.raises(tk.NotAuthorized):
            helpers.call_action('rewi_package_validation_show', ctx(user),
                                id=world.datasets['meta_only']['id'])
