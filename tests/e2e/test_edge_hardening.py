"""Edge hardening of the live stack (component infra, architecture.md 10.4).

* No deployment, dev included, serves CKAN with ``debug = true``: that loads
  Flask-DebugToolbar, whose config panel renders the Flask app.config
  (SECRET_KEY, the API-token JWT secrets, every database URL with its
  password) into every HTML page, anonymously. SECRET_KEY signs sessions and
  API tokens, so leaking it defeats every access tier of architecture.md 6.
* Every response carries anti-framing headers (X-Frame-Options and a CSP
  with frame-ancestors) from the Caddy header block, so no other origin can
  frame the login form or dataset pages (clickjacking).
"""
import re

import pytest

from portal import ANONYMOUS, PLAN

pytestmark = pytest.mark.portal

# Markers of Flask-DebugToolbar and of app.config rows in its config panel.
TOOLBAR_MARKERS = ('flDebug', 'flDebugConfigVarsPanel', '_debug_toolbar')
SECRET_ROWS = re.compile(
    r'<td>\s*(SECRET_KEY|CKAN_SECRET_KEY|WTF_CSRF_SECRET_KEY|sqlalchemy\.url|'
    r'CKAN_SQLALCHEMY_URL|api_token\.jwt\.(?:en|de)code\.secret)\s*</td>')
DB_URL_WITH_PASSWORD = re.compile(r'postgres(?:ql)?://[^:/\s"<]+:[^@/\s"<]+@')

# /dataset and /organization only redirect to Browse now (portal.get does
# not follow redirects), so the listing pages are checked at /search.
HTML_PAGES = ['/', '/search', '/user/login', '/search?tab=organizations',
              '/this-page-does-not-exist-rewi-e2e']


@pytest.mark.parametrize('path', HTML_PAGES)
def test_no_debug_toolbar_or_config_leak(portal, path):
    response = portal.get(ANONYMOUS, path)
    body = response.text
    for marker in TOOLBAR_MARKERS:
        assert marker not in body, (
            '{} serves Flask-DebugToolbar ({!r}): CKAN runs with debug = '
            'true'.format(path, marker))
    assert not SECRET_ROWS.search(body), \
        '{} renders app.config secrets'.format(path)
    assert not DB_URL_WITH_PASSWORD.search(body), \
        '{} contains a database URL with a password'.format(path)


def test_debug_toolbar_routes_absent(portal):
    response = portal.get(ANONYMOUS, '/_debug_toolbar/static/css/toolbar.css')
    assert response.status_code == 404, response.status_code


def test_debug_toolbar_absent_for_logged_in_pages(portal):
    response = portal.get(PLAN.SYSADMIN, '/dashboard/datasets')
    for marker in TOOLBAR_MARKERS:
        assert marker not in response.text, marker


FRAMED_PATHS = ['/', '/search', '/user/login', '/dashboard/datasets',
                '/apps/solar-camtrap-sim/', '/docs/']


def _frame_ancestors(csp):
    for directive in csp.split(';'):
        parts = directive.split()
        if parts and parts[0].lower() == 'frame-ancestors':
            return parts[1:]
    return None


@pytest.mark.parametrize('user', [ANONYMOUS, PLAN.SYSADMIN])
@pytest.mark.parametrize('path', FRAMED_PATHS)
def test_anti_framing_headers(portal, user, path):
    response = portal.get(user, path)
    assert response.headers.get('X-Frame-Options', '').upper() == \
        'SAMEORIGIN', (path, response.status_code, response.headers)
    csp = response.headers.get('Content-Security-Policy', '')
    assert _frame_ancestors(csp) == ["'self'"], (path, csp)
    assert "object-src 'none'" in csp, csp
    assert "base-uri 'self'" in csp, csp
    # One header each, not a proxy copy plus an upstream copy.
    assert ',' not in response.headers['X-Frame-Options']
