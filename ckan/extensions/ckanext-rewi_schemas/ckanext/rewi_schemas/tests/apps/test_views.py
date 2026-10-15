# encoding: utf-8
"""rewi_apps through a real CKAN app: the forward_auth endpoint and the gallery.

Needs the CKAN test stack (pytest --ckan-ini=test.ini in ckan-dev). Users are
authenticated with API tokens in the Authorization header, which CKAN 2.11
resolves into ``toolkit.current_user`` exactly as it does a session cookie.
"""
import os

import pytest

import ckan.model as model
import ckan.tests.factories as factories
import ckan.tests.helpers as helpers

HERE = os.path.dirname(os.path.abspath(__file__))
FIXTURE_REGISTRY = os.path.join(HERE, 'fixtures', 'registry.yaml')

#: Slugs in fixtures/registry.yaml, by audience.
APP_FOR = {
    'public': 'open-map',
    'logged_in': 'registered',
    'org_member': 'members-only',
}

#: (user kind, audience) -> expected status. Same matrix as test_auth.py.
MATRIX = {
    ('anonymous', 'public'): 200,
    ('anonymous', 'logged_in'): 401,
    ('anonymous', 'org_member'): 401,
    ('logged_in', 'public'): 200,
    ('logged_in', 'logged_in'): 200,
    ('logged_in', 'org_member'): 403,
    ('org_member', 'public'): 200,
    ('org_member', 'logged_in'): 200,
    ('org_member', 'org_member'): 200,
    ('sysadmin', 'public'): 200,
    ('sysadmin', 'logged_in'): 200,
    ('sysadmin', 'org_member'): 200,
}

pytestmark = [
    pytest.mark.ckan_config('ckan.plugins', 'rewi_apps'),
    pytest.mark.ckan_config('rewi.apps.registry', FIXTURE_REGISTRY),
    pytest.mark.usefixtures('with_plugins', 'clean_db'),
]


def _assert_not_cacheable(resp):
    """CKAN appends its own directives, so check them rather than the string."""
    directives = {d.strip() for d in resp.headers['Cache-Control'].split(',')}
    assert 'no-store' in directives, directives
    assert 'public' not in directives, directives


def _token(user):
    return factories.APIToken(user=user['name'])['token']


@pytest.fixture
def users():
    """{kind: (user dict or None, request headers)} for each matrix row."""
    plain = factories.User()
    member = factories.User()
    sysadmin = factories.Sysadmin()
    # The plain user is admin of a *deleted* org, which must not count as
    # membership (pending roles are covered by their own test).
    gone = factories.Organization(
        users=[{'name': plain['name'], 'capacity': 'admin'}])
    helpers.call_action('organization_delete', id=gone['id'])
    factories.Organization(users=[{'name': member['name'],
                                   'capacity': 'member'}])
    out = {'anonymous': (None, {})}
    for kind, user in (('logged_in', plain), ('org_member', member),
                       ('sysadmin', sysadmin)):
        out[kind] = (user, {'Authorization': _token(user)})
    return out


@pytest.mark.parametrize('kind,audience', sorted(MATRIX))
def test_app_auth_matrix(app, users, kind, audience):
    user, headers = users[kind]
    url = '/rewi/app-auth/{}'.format(APP_FOR[audience])
    resp = app.get(url, headers=headers)

    assert resp.status_code == MATRIX[(kind, audience)], resp.body
    _assert_not_cacheable(resp)
    if resp.status_code == 200:
        if user is None:
            assert resp.headers['X-Rewi-User-Id'] == ''
            assert resp.headers['X-Rewi-Sysadmin'] == 'false'
        else:
            assert resp.headers['X-Rewi-User-Id'] == user['id']
            assert resp.headers['X-Rewi-User-Name'] == user['name']
            assert resp.headers['X-Rewi-Sysadmin'] == (
                'true' if kind == 'sysadmin' else 'false')
    else:
        assert 'X-Rewi-User-Id' not in resp.headers
    if resp.status_code == 401:
        assert '/user/login' in resp.body
        assert 'came_from' in resp.body


@pytest.mark.parametrize('slug', ['nope', 'retired'])
def test_unknown_or_disabled_slug_is_404(app, users, slug):
    _user, headers = users['sysadmin']
    resp = app.get('/rewi/app-auth/{}'.format(slug), headers=headers)
    assert resp.status_code == 404
    _assert_not_cacheable(resp)


def test_pending_membership_does_not_count(app):
    user = factories.User()
    org = factories.Organization()
    model.Session.add(model.Member(
        table_name='user', table_id=user['id'], group_id=org['id'],
        capacity='member', state='pending'))
    model.Session.commit()
    resp = app.get('/rewi/app-auth/members-only',
                   headers={'Authorization': _token(user)})
    assert resp.status_code == 403


def test_client_identity_headers_are_not_trusted(app):
    """CKAN derives identity from the session only, never from X-Rewi-*."""
    sysadmin = factories.Sysadmin()
    resp = app.get('/rewi/app-auth/registered', headers={
        'X-Rewi-User-Id': sysadmin['id'],
        'X-Rewi-User-Name': sysadmin['name'],
        'X-Rewi-Sysadmin': 'true',
    })
    assert resp.status_code == 401


def test_app_auth_rejects_post(app):
    resp = app.post('/rewi/app-auth/open-map')
    assert resp.status_code == 405


def test_gallery_filters_by_audience(app, users):
    resp = app.get('/apps')
    assert resp.status_code == 200
    assert 'data-app-slug="open-map"' in resp.body
    assert 'data-app-slug="registered"' not in resp.body
    assert 'data-app-slug="members-only"' not in resp.body
    assert 'data-app-slug="retired"' not in resp.body
    assert 'rewi-apps-login-hint' in resp.body

    _user, headers = users['logged_in']
    body = app.get('/apps', headers=headers).body
    assert 'data-app-slug="registered"' in body
    assert 'data-app-slug="members-only"' not in body
    assert 'rewi-apps-login-hint' not in body

    _user, headers = users['org_member']
    body = app.get('/apps', headers=headers).body
    assert 'data-app-slug="members-only"' in body
    assert 'href="/apps/members-only/"' in body
    assert 'href="/docs/user/members/"' in body


def test_gallery_trailing_slash_and_insights_alias(app):
    assert app.get('/apps/').status_code == 200
    assert 'data-app-slug="open-map"' in app.get('/insights/apps').body


def test_gallery_lists_irewiinsight_pages(app, users, monkeypatch):
    from ckanext.rewi_schemas.apps import views

    class Insights(object):
        name = 'fake_insights'

        def rewi_insights(self):
            return [
                {'slug': 'gallery-itself', 'title': 'Public insight',
                 'blueprint': 'rewi_apps.gallery', 'access': 'public',
                 'icon': 'map', 'description': 'Visible to all.'},
                {'slug': 'members-insight', 'title': 'Member insight',
                 'blueprint': 'rewi_apps.gallery', 'access': 'org_member'},
                {'slug': 'unroutable', 'title': 'Broken',
                 'blueprint': 'no_such.endpoint'},
            ]

    monkeypatch.setattr(views, '_insight_providers',
                        lambda: [('fake_insights', Insights())])
    body = app.get('/apps').body
    assert 'data-app-slug="gallery-itself"' in body
    assert 'data-app-kind="insight"' in body
    assert 'members-insight' not in body
    assert 'unroutable' not in body

    _user, headers = users['org_member']
    assert 'members-insight' in app.get('/apps', headers=headers).body


def test_rewi_apps_helper_registered(app):
    import ckan.plugins.toolkit as tk
    with app.flask_app.test_request_context():
        cards = tk.h.rewi_apps()
    assert [c['slug'] for c in cards] == ['open-map']


def test_missing_registry_fails_closed(app, ckan_config, monkeypatch, tmp_path):
    monkeypatch.setitem(ckan_config, 'rewi.apps.registry',
                        str(tmp_path / 'absent.yaml'))
    assert app.get('/rewi/app-auth/open-map').status_code == 404
    assert app.get('/apps').status_code == 200


def test_thumbnail_served(app):
    resp = app.get('/rewi-apps/thumbnails/placeholder.svg')
    assert resp.status_code == 200
