"""Browse: the old listing pages redirect to /search's tabs, through the
proxy (architecture.md 8)."""
from urllib.parse import parse_qs, urlsplit

import pytest

from portal import ANONYMOUS

pytestmark = pytest.mark.portal


@pytest.mark.parametrize('path, tab', [
    ('/dataset', 'datasets'), ('/project/', 'projects'),
    ('/paper', 'papers'), ('/organization', 'organizations'),
])
def test_listing_pages_redirect_to_their_tab(portal, path, tab):
    response = portal.get(ANONYMOUS, path)
    assert response.status_code == 302, response.status_code
    target = urlsplit(response.headers['Location'])
    assert target.path == '/search'
    assert parse_qs(target.query) == {'tab': [tab]}


@pytest.mark.parametrize('path', ['/dataset?groups=a',
                                  '/organization?q=alpha'])
def test_anonymous_redirect_not_publicly_cacheable(portal, path):
    """A redirect that drops filters puts a notice in the visitor's
    session; a shared cache must never hand that response to others."""
    response = portal.get(ANONYMOUS, path)
    assert response.status_code == 302
    cache_control = response.headers.get('Cache-Control', '').lower()
    assert 'public' not in cache_control, cache_control
    assert 's-maxage' not in cache_control, cache_control


def test_browse_tabs_render(portal):
    response = portal.get(ANONYMOUS, '/search?tab=organizations')
    assert response.status_code == 200
    for key in ('all', 'datasets', 'projects', 'papers', 'organizations'):
        assert 'data-tab="{}"'.format(key) in response.text
    assert 'data-testid="org-cards"' in response.text
