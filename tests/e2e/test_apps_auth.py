"""Container apps behind Caddy forward_auth (R25, R29; architecture.md 10.4,
E16).

``/apps/solar-camtrap-sim/`` is ``audience: logged_in``:

- anonymous visitors are redirected to the login page;
- logged-in users are served the app;
- identity headers sent by the client (``X-Rewi-User-Id`` & co.) are
  ignored: Caddy strips them and only CKAN's forward_auth answer counts.
"""
import pytest

from portal import ANONYMOUS, PLAN, is_login_redirect

pytestmark = pytest.mark.portal

APP = '/apps/solar-camtrap-sim/'
AUTH = '/rewi/app-auth/solar-camtrap-sim'


def _spoofed(portal):
    """Claim to be the sysadmin, the way a forged request would."""
    return {'X-Rewi-User-Id': portal.user_id(PLAN.SYSADMIN),
            'X-Rewi-User-Name': PLAN.SYSADMIN,
            'X-Rewi-Sysadmin': 'true'}


def test_anonymous_is_redirected_to_login(portal):
    response = portal.get(ANONYMOUS, APP)
    assert is_login_redirect(response), (response.status_code,
                                         response.headers)
    assert 'came_from=/apps/solar-camtrap-sim' in \
        response.headers['Location']


def test_logged_in_user_is_served(portal):
    for user in (PLAN.OUTSIDER, PLAN.VIEWER_ALPHA):
        response = portal.get(user, APP)
        assert response.status_code == 200, (user, response.status_code)
        assert 'shiny' in response.text.lower() or '<html' in \
            response.text.lower()


def test_healthcheck_needs_no_session(portal):
    response = portal.get(ANONYMOUS, APP + 'healthz')
    assert response.status_code == 200


def test_spoofed_identity_header_is_ignored_by_the_proxy(portal):
    response = portal.get(ANONYMOUS, APP, headers=_spoofed(portal))
    assert is_login_redirect(response), response.status_code


def test_spoofed_identity_header_is_ignored_by_ckan(portal):
    """Straight to the auth endpoint: CKAN decides from the session alone,
    for anonymous and logged-in callers."""
    response = portal.get(ANONYMOUS, AUTH, headers=_spoofed(portal))
    assert response.status_code == 401
    assert 'X-Rewi-User-Id' not in response.headers

    response = portal.get(PLAN.OUTSIDER, AUTH, headers=_spoofed(portal))
    assert response.status_code == 200
    assert response.headers['X-Rewi-User-Name'] == PLAN.OUTSIDER
    assert response.headers['X-Rewi-User-Id'] == portal.user_id(
        PLAN.OUTSIDER)
    assert response.headers['X-Rewi-Sysadmin'] == 'false'
    assert 'no-store' in response.headers.get('Cache-Control', '')


WEBSOCKET_HANDSHAKE = {'Connection': 'Upgrade', 'Upgrade': 'websocket',
                       'Sec-WebSocket-Version': '13',
                       'Sec-WebSocket-Key': 'dGhlIHNhbXBsZSBub25jZQ=='}


def _handshake(portal, origin):
    headers = dict(WEBSOCKET_HANDSHAKE)
    if origin is not None:
        headers['Origin'] = origin
    return headers


def test_websocket_handshake_passes_forward_auth(portal):
    """Shiny renders nothing (no map, no tables) without its WebSocket.

    forward_auth copies the client's headers onto the CKAN subrequest; CKAN
    answers an upgrade request with 400, so the proxy must strip the
    handshake headers from that subrequest (apps/tools/gen_caddy.py).
    """
    own = portal.url.rstrip('/')
    response = portal.get(PLAN.VIEWER_ALPHA, APP + 'websocket/',
                          headers=_handshake(portal, own), stream=True)
    try:
        assert response.status_code == 101, response.status_code
    finally:
        response.close()

    response = portal.get(ANONYMOUS, APP + 'websocket/',
                          headers=_handshake(portal, own), stream=True)
    try:
        assert is_login_redirect(response), response.status_code
    finally:
        response.close()


def test_cross_site_websocket_is_refused(portal):
    """Cross-site WebSocket hijacking: a page on another site could open the
    app socket with the visitor's cookies. The proxy refuses any handshake
    whose Origin is not the portal's, before forward_auth runs."""
    for origin in ('https://evil.example', None):
        response = portal.get(PLAN.VIEWER_ALPHA, APP + 'websocket/',
                              headers=_handshake(portal, origin),
                              stream=True, allow_redirects=False)
        try:
            assert response.status_code == 403, (origin,
                                                  response.status_code)
        finally:
            response.close()


def test_unknown_app_is_404(portal):
    response = portal.get(PLAN.OUTSIDER, '/rewi/app-auth/no-such-app')
    assert response.status_code == 404
