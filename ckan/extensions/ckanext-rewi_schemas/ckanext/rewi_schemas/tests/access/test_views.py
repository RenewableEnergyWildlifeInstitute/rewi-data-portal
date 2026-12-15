# encoding: utf-8
"""The rewi_access pages and template overrides (architecture.md 5.4, 6.2,
6.3, 6.4 E8/E12, 6.5; R12, R18, R21, R22, R26, R27).

Pages are driven like a browser: a cookie-keeping test client logged in
through ``REMOTE_USER`` (CKAN's test login), so CSRF protection applies
exactly as for a real session. Requests authenticated with an API token
are CSRF-exempt in CKAN, so they would not test E12.
"""
import re
import time

import pytest

pytest.importorskip('ckan.tests.factories')

import ckan.model as model  # noqa: E402
from ckan.tests import factories, helpers  # noqa: E402

from ckanext.rewi_schemas.access import model as am  # noqa: E402

from .conftest import ckan_markers, ctx  # noqa: E402

pytestmark = ckan_markers()

TOKEN_RE = re.compile(r'name="_csrf_token" value="([^"]+)"')
FORM_RE = re.compile(r'<form[^>]*method="post"[^>]*>(.*?)</form>',
                     re.IGNORECASE | re.DOTALL)
#: Flask-WTF's message for a token whose itsdangerous timestamp fails
#: ``max_age``. A negative age (token "from the future") raises the same
#: SignatureExpired, so this is also what a wall clock stepping backwards
#: between the GET and the POST looks like.
CSRF_EXPIRED = 'The CSRF token has expired'
#: A token this young cannot really have expired (WTF_CSRF_TIME_LIMIT is a
#: year); an "expired" rejection of it is the clock, not the portal.
FRESH_TOKEN_SECONDS = 30


class Browser(object):
    """One person's browser: a session cookie and the CSRF token of the
    last page that had a form."""

    def __init__(self, app, user=None):
        self.client = app.test_client(use_cookies=True)
        self.environ = {'REMOTE_USER': user['name']} if user else {}
        self.token = None
        self.token_at = None  # time.monotonic() when the token was read

    def get(self, url, **kwargs):
        kwargs.setdefault('follow_redirects', False)
        response = self.client.get(url, extra_environ=self.environ, **kwargs)
        match = TOKEN_RE.search(response.get_data(as_text=True))
        if match:
            self.token = match.group(1)
            self.token_at = time.monotonic()
        return response

    def post(self, url, data=None, token=True, **kwargs):
        data = dict(data or {})
        if token:
            assert self.token, 'GET a page with a form first'
            data['_csrf_token'] = self.token
        kwargs.setdefault('follow_redirects', False)
        response = self.client.post(url, data=data,
                                    extra_environ=self.environ, **kwargs)
        if token and self._clock_stepped_back(response):
            # Rejected by the CSRF check, before any view ran, so sending
            # the same request again has no side effect. Once the wall
            # clock is past the token's timestamp again it is accepted.
            time.sleep(1.5)
            response = self.client.post(url, data=data,
                                        extra_environ=self.environ, **kwargs)
        return response

    def _clock_stepped_back(self, response) -> bool:
        """Whether a POST with a token read moments ago was refused as
        "expired".

        itsdangerous refuses a token whose age is negative with the same
        SignatureExpired as a stale one. Time-synced VMs (the WSL2 dev
        hosts step the clock back ~0.6 s about every 30 s) therefore make
        a valid token fail when the step crosses a second boundary between
        GET and POST; in the full suite that turned random POSTs into 400s.
        Only that case is retried: a missing, invalid or mismatched token
        has a different message and still fails the test."""
        return (response.status_code == 400
                and self.token_at is not None
                and time.monotonic() - self.token_at < FRESH_TOKEN_SECONDS
                and CSRF_EXPIRED in response.get_data(as_text=True))


def text(response):
    return response.get_data(as_text=True)


def assert_forms_have_csrf(response):
    """E12: every POST form on the page posts the CSRF token."""
    forms = FORM_RE.findall(text(response))
    assert forms, 'no POST form on the page'
    for body in forms:
        assert 'name="_csrf_token"' in body, body[:200]


def _login_redirect(response):
    return response.status_code == 302 and \
        '/user/login' in response.headers['Location'] and \
        'came_from=' in response.headers['Location']


class TestRequestAccessPage(object):

    def test_anonymous_goes_to_login(self, app, world):
        response = Browser(app).get('/dataset/{}/request-access'.format(
            world.datasets['meta_only']['name']))
        assert _login_redirect(response)

    def test_request_flow(self, app, world, mails):
        dataset = world.datasets['meta_only']
        url = '/dataset/{}/request-access'.format(dataset['name'])
        browser = Browser(app, world.user('non_member'))
        page = browser.get(url)
        assert page.status_code == 200
        assert 'data-testid="request-access-form"' in text(page)
        assert_forms_have_csrf(page)
        form = {'intended_use': 'Occupancy model', 'terms_accepted': 'true',
                'requested_days': '30', 'resource_id': ''}

        # E12: no token, no request
        refused = browser.post(url, form, token=False)
        assert refused.status_code in (400, 403)
        assert am.pending_request(world.user('non_member')['id'],
                                  dataset['id']) is None

        # validation errors are shown on the form
        invalid = browser.post(url, dict(form, terms_accepted=''))
        assert invalid.status_code == 200
        assert 'data-testid="form-errors"' in text(invalid)

        sent = browser.post(url, form)
        assert sent.status_code == 302
        req = am.pending_request(world.user('non_member')['id'],
                                 dataset['id'])
        assert req is not None and req.requested_days == 30

        again = browser.get(url)
        assert 'data-testid="access-pending"' in text(again)
        assert_forms_have_csrf(again)  # the withdraw form

    def test_public_dataset_takes_no_requests(self, app, world):
        page = Browser(app, world.user('non_member')).get(
            '/dataset/{}/request-access'.format(
                world.datasets['public']['name']))
        assert 'data-testid="not-meta-only"' in text(page)

    def test_private_dataset_is_not_found(self, app, world):
        page = Browser(app, world.user('non_member')).get(
            '/dataset/{}/request-access'.format(
                world.datasets['private']['name']))
        assert page.status_code in (403, 404)


def _request(world, user='non_member'):
    return helpers.call_action(
        'rewi_access_request_create', ctx(world.name(user)),
        package_id=world.datasets['meta_only']['id'],
        intended_use='Occupancy model', terms_accepted=True)


class TestOwnerQueue(object):

    def test_data_manager_decides_and_revokes(self, app, world, mails):
        req = _request(world)
        url = '/organization/{}/access-requests'.format(world.org['name'])
        browser = Browser(app, world.user('data_manager'))
        page = browser.get(url)
        assert page.status_code == 200
        assert 'data-testid="access-request"' in text(page)
        assert req['id'] in text(page)
        assert_forms_have_csrf(page)

        decide = '/access-request/{}/decide'.format(req['id'])
        refused = browser.post(decide, {'decision': 'approve'}, token=False)
        assert refused.status_code in (400, 403)
        assert model.Session.query(am.AccessRequest).get(
            req['id']).status == 'pending'

        done = browser.post(decide, {'decision': 'approve', 'note': 'ok',
                                     'came_from': url})
        assert done.status_code == 302
        assert done.headers['Location'].endswith(url)
        model.Session.expire_all()
        assert model.Session.query(am.AccessRequest).get(
            req['id']).status == 'approved'
        grant = model.Session.query(am.AccessGrant).filter(
            am.AccessGrant.request_id == req['id']).one()

        page = browser.get(url + '?status=approved')
        assert 'data-testid="grants-table"' in text(page)
        # "Grants in force" is a section heading, not a small sub-heading.
        assert re.search(r'<h2 class="rewi-section-heading[^"]*" '
                         r'data-testid="grants-heading">Grants in force',
                         text(page))
        browser.post('/access-grant/{}/revoke'.format(grant.id),
                     {'came_from': url})
        model.Session.expire_all()
        assert model.Session.query(am.AccessGrant).get(
            grant.id).revoked_at is not None

    def test_viewers_and_outsiders_cannot_see_the_queue(self, app, world):
        url = '/organization/{}/access-requests'.format(world.org['name'])
        for user in ('viewer', 'non_member'):
            response = Browser(app, world.user(user)).get(url)
            assert response.status_code == 403, user
        assert _login_redirect(Browser(app).get(url))

    def test_viewer_cannot_post_a_decision(self, app, world):
        req = _request(world)
        browser = Browser(app, world.user('viewer'))
        browser.get('/dataset/{}'.format(world.datasets['meta_only']['name']))
        browser.token = browser.token or _token_from(browser, world)
        response = browser.post('/access-request/{}/decide'.format(req['id']),
                                {'decision': 'approve'})
        assert response.status_code == 403, text(response)[:500]
        model.Session.expire_all()
        assert model.Session.query(am.AccessRequest).get(
            req['id']).status == 'pending'


def _token_from(browser, world):
    """A valid token for ``browser``'s session from any page with a form
    (the user's own Data access page always has none, so use the
    membership request page of an organization they are not in)."""
    other = factories.Organization()
    browser.get('/organization/{}/request-membership'.format(other['name']))
    return browser.token


class TestMembershipPages(object):

    def test_request_and_approve(self, app, world, mails):
        outsider = factories.User()
        org = world.org
        browser = Browser(app, outsider)
        page = browser.get('/organization/{}'.format(org['name']))
        assert 'Request membership' in text(page)
        url = '/organization/{}/request-membership'.format(org['name'])
        form_page = browser.get(url)
        assert form_page.status_code == 200
        assert_forms_have_csrf(form_page)
        assert browser.post(url, {'requested_role': 'editor'},
                            token=False).status_code in (400, 403)
        sent = browser.post(url, {'requested_role': 'editor',
                                  'message': 'Field lead at Alpha'})
        assert sent.status_code == 302
        req = am.pending_membership(outsider['id'], org['id'])
        assert req is not None and req.requested_role == 'editor'
        # R26: the request alone grants nothing
        assert not helpers.call_action('organization_list_for_user',
                                       ctx(outsider), permission='read')

        queue = '/organization/{}/membership-requests'.format(org['name'])
        # R27: Data Managers do not see the queue
        assert Browser(app, world.user('data_manager')).get(
            queue).status_code == 403
        admin = Browser(app, world.user('administrator'))
        page = admin.get(queue)
        assert page.status_code == 200
        assert 'Field lead at Alpha' in text(page)
        assert 'Data Manager' in text(page)
        assert_forms_have_csrf(page)
        done = admin.post('/membership-request/{}/decide'.format(req.id),
                          {'decision': 'approve', 'role': 'member',
                           'came_from': queue})
        assert done.status_code == 302
        orgs = helpers.call_action('organization_list_for_user',
                                   ctx(outsider), permission='read')
        assert [o['id'] for o in orgs] == [org['id']]

    def test_members_get_no_request_button(self, app, world):
        page = Browser(app, world.user('viewer')).get(
            '/organization/{}'.format(world.org['name']))
        assert 'Request membership' not in text(page)

    def test_tabs_by_role(self, app, world):
        url = '/organization/{}'.format(world.org['name'])
        admin = text(Browser(app, world.user('administrator')).get(url))
        assert 'Access requests' in admin and 'Membership requests' in admin
        manager = text(Browser(app, world.user('data_manager')).get(url))
        assert 'Access requests' in manager
        assert 'Membership requests' not in manager
        viewer = text(Browser(app, world.user('viewer')).get(url))
        assert 'Access requests' not in viewer


class TestRoleLabels(object):
    """R22: Administrator, Data Manager, Viewer."""

    def test_member_pages(self, app, world):
        browser = Browser(app, world.user('administrator'))
        checked = 0
        for url in ('/organization/members/{}'.format(world.org['name']),
                    '/organization/manage_members/{}'.format(
                        world.org['name'])):
            response = browser.get(url)
            if response.status_code == 404:  # route absent in this version
                continue
            assert response.status_code == 200, url
            body = text(response)
            for label in ('Administrator', 'Data Manager', 'Viewer'):
                assert label in body, (url, label)
            assert 'data-role="editor"' in body, url
            checked += 1
        assert checked, 'no member list page rendered'

    def test_member_new_form(self, app, world):
        page = Browser(app, world.user('administrator')).get(
            '/organization/member_new/{}'.format(world.org['name']))
        assert page.status_code == 200
        body = text(page)
        assert '<option value="editor"' in body
        assert 'Data Manager' in body and 'Viewer' in body
        assert 'data-testid="role-help"' in body
        assert_forms_have_csrf(page)


class TestDatasetAndResourcePages(object):

    def _resource_url(self, world, tier):
        return '/dataset/{}/resource/{}'.format(
            world.datasets[tier]['name'], world.resource(tier)['id'])

    def test_anonymous_sees_login_and_no_preview(self, app, world):
        for tier in ('public', 'meta_only'):
            body = text(Browser(app).get(self._resource_url(world, tier)))
            assert 'data-testid="login-to-download"' in body, tier
            assert 'data-testid="no-preview"' in body or \
                'resource-view' not in body, tier
            assert 'data-testid="access-notice"' in body, tier

    def test_outsider_is_offered_a_request(self, app, world):
        body = text(Browser(app, world.user('non_member')).get(
            self._resource_url(world, 'meta_only')))
        assert 'data-testid="request-access"' in body
        page = text(Browser(app, world.user('non_member')).get(
            '/dataset/{}'.format(world.datasets['meta_only']['name'])))
        assert 'Request access' in page
        assert 'Governance' in page

    def test_embargoed_public_page(self, app, world):
        """architecture.md 6.7: the date on the Access & use card and the
        request page, and outsiders are offered a request."""
        from .conftest import embargo_date
        name = world.datasets['public_embargoed']['name']
        page = text(Browser(app, world.user('non_member')).get(
            '/dataset/{}'.format(name)))
        assert 'data-testid="embargo-note"' in page
        assert 'Embargoed until {}'.format(embargo_date(30)) in page
        assert 'data-testid="request-access"' in page
        form = text(Browser(app, world.user('non_member')).get(
            '/dataset/{}/request-access'.format(name)))
        assert 'data-testid="request-access-form"' in form
        assert 'data-testid="embargo-note"' in form
        member = text(Browser(app, world.user('project_member')).get(
            '/dataset/{}'.format(name)))
        assert 'data-testid="request-access"' not in member
        ended = text(Browser(app, world.user('non_member')).get(
            '/dataset/{}'.format(world.datasets['public_embargo_ended'][
                'name'])))
        assert 'data-testid="embargo-note"' not in ended

    def test_downloaders_get_the_normal_page(self, app, world):
        for user in ('grantee', 'viewer'):
            body = text(Browser(app, world.user(user)).get(
                self._resource_url(world, 'meta_only')))
            assert 'data-testid="request-access"' not in body, user
            assert 'data-testid="no-preview"' not in body, user
            assert '/download' in body, user
        grantee = text(Browser(app, world.user('grantee')).get(
            '/dataset/{}'.format(world.datasets['meta_only']['name'])))
        assert 'data-testid="access-granted"' in grantee


class TestUserAccessPage(object):

    def test_own_page_only(self, app, world):
        name = world.name('grantee')
        page = Browser(app, world.user('grantee')).get(
            '/user/{}/access'.format(name))
        assert page.status_code == 200
        assert 'data-testid="user-grants"' in text(page)
        other = Browser(app, world.user('non_member')).get(
            '/user/{}/access'.format(name))
        assert other.status_code == 403
        assert Browser(app, world.user('sysadmin')).get(
            '/user/{}/access'.format(name)).status_code == 200
        assert _login_redirect(Browser(app).get(
            '/user/{}/access'.format(name)))

    def test_withdraw_from_own_page(self, app, world):
        req = _request(world)
        browser = Browser(app, world.user('non_member'))
        page = browser.get('/user/{}/access'.format(world.name('non_member')))
        assert_forms_have_csrf(page)
        browser.post('/access-request/{}/withdraw'.format(req['id']))
        model.Session.expire_all()
        assert model.Session.query(am.AccessRequest).get(
            req['id']).status == 'withdrawn'


class TestGovernancePage(object):

    def test_members_and_outsiders(self, app, world):
        dataset = world.datasets['meta_only']
        helpers.call_action('package_patch',
                            ctx(world.name('administrator')),
                            id=dataset['id'], rewi_access_tier='public')
        url = '/dataset/{}/governance'.format(dataset['name'])
        member = text(Browser(app, world.user('viewer')).get(url))
        assert 'data-testid="governance-timeline"' in member
        assert 'data-source="audit"' in member
        assert 'data-testid="governance-limited"' not in member
        for browser in (Browser(app), Browser(app, world.user('non_member'))):
            body = text(browser.get(url))
            assert 'data-testid="governance-limited"' in body
            assert 'data-source="audit"' not in body

    def test_private_dataset(self, app, world):
        url = '/dataset/{}/governance'.format(
            world.datasets['private']['name'])
        assert Browser(app, world.user('non_member')).get(
            url).status_code in (403, 404)
        assert Browser(app, world.user('viewer')).get(url).status_code == 200


class TestActivityPage(object):

    def test_stream_renders_without_snapshots_for_outsiders(self, app,
                                                            world):
        import json
        dataset = helpers.call_action(
            'package_create', ctx(world.name('administrator')),
            name='activity-page', owner_org=world.org['id'],
            rewi_package_type='unvalidated', rewi_unvalidated_ack='true',
            rewi_access_tier='meta_only', rewi_location_precision='county',
            spatial=json.dumps({'type': 'Point',
                                'coordinates': [-97.7431, 30.2672]}))
        helpers.call_action('package_patch', ctx(world.name('administrator')),
                            id=dataset['id'], notes='second')
        response = Browser(app).get('/dataset/activity/{}'.format(
            dataset['name']))
        assert response.status_code == 200
        assert 'activity-page' in text(response)
        assert '30.2672' not in text(response)
