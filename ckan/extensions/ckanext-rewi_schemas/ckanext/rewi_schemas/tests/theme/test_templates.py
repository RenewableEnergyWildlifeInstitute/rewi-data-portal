"""Rendered-page snapshots for the theme (needs the CKAN test stack).

The snapshot is structural rather than byte-for-byte: CSRF tokens, asset
hashes and whitespace change on every run. It records which data-testid hooks
and theme classes each page carries, so a template refactor that drops the
header, footer, search or a badge fails here and the axe-core e2e suite
(component testing) can rely on the hooks.

Run with: pytest --ckan-ini=test.ini ckanext/rewi_schemas/tests/theme
"""
import pytest

pytest.importorskip('ckan.tests.factories')
bs4 = pytest.importorskip('bs4')

import ckan.lib.helpers as ckan_helpers  # noqa: E402
from ckan.tests import factories  # noqa: E402

PLUGINS = 'rewi_theme'

#: Hooks and classes every page must carry.
CHROME = {
    'testids': {'site-header', 'site-logo', 'site-search', 'site-nav',
                'header-account', 'header-cta', 'menu-toggle',
                'search-toggle', 'site-footer'},
    'classes': {'site-header', 'primary-nav__panel', 'nav-list',
                'search-bar', 'footer-cta', 'site-info',
                'site-info__copyright'},
}

SNAPSHOTS = {
    'home': {
        'testids': CHROME['testids'] | {'home-hero', 'home-search'},
        'classes': CHROME['classes'] | {'hero', 'hero--home-page',
                                        'content-card'},
    },
    'dataset_list': {
        'testids': CHROME['testids'] | {'card-badges', 'badge-type',
                                        'badge-tier'},
        'classes': CHROME['classes'] | {'dataset-item', 'news-item',
                                        'rewi-badge'},
    },
    'dataset_page': {
        'testids': CHROME['testids'] | {'page-badges', 'badge-type',
                                        'badge-tier'},
        'classes': CHROME['classes'] | {'rewi-badges', 'rewi-badge'},
    },
}


def structure(html):
    """The snapshot of a page: its data-testids and its classes."""
    soup = bs4.BeautifulSoup(html, 'html.parser')
    testids = {tag['data-testid'] for tag in soup.find_all(
        attrs={'data-testid': True})}
    classes = set()
    for tag in soup.find_all(class_=True):
        classes.update(tag['class'])
    return soup, testids, classes


def assert_snapshot(name, html):
    expected = SNAPSHOTS[name]
    _soup, testids, classes = structure(html)
    missing_ids = expected['testids'] - testids
    missing_classes = expected['classes'] - classes
    assert not missing_ids, f'{name}: missing data-testid {sorted(missing_ids)}'
    assert not missing_classes, f'{name}: missing classes {sorted(missing_classes)}'


@pytest.mark.ckan_config('ckan.plugins', PLUGINS)
@pytest.mark.usefixtures('with_plugins', 'clean_db', 'clean_index')
class TestThemePages:

    def test_home(self, app):
        html = app.get('/').body
        assert_snapshot('home', html)
        soup, testids, _classes = structure(html)
        assert 'rewi-home' in soup.body.get('class', [])
        # No insights plugin loaded: the stat cards are hidden, not empty.
        assert 'home-stats' not in testids
        # Search posts to the unified search.
        form = soup.find(attrs={'data-testid': 'home-search'}).find('form')
        assert form['action'].endswith('/search')

    def test_home_stat_cards_from_insights_helper(self, app, monkeypatch):
        monkeypatch.setitem(
            ckan_helpers.helper_functions, 'rewi_public_stats',
            lambda: {'datasets': 1234, 'projects': 5, 'papers': 2,
                     'species': 40})
        soup, testids, _classes = structure(app.get('/').body)
        assert 'home-stats' in testids
        values = [tag.get_text(strip=True)
                  for tag in soup.select('.stat-card__value')]
        assert values == ['1,234', '5', '2', '40']

    def test_home_survives_failing_stats_helper(self, app, monkeypatch):
        def broken():
            raise RuntimeError('warehouse down')
        monkeypatch.setitem(ckan_helpers.helper_functions,
                            'rewi_public_stats', broken)
        _soup, testids, _classes = structure(app.get('/').body)
        assert 'home-stats' not in testids

    def test_nav_order_and_explore(self, app):
        soup, _ids, _classes = structure(app.get('/').body)
        nav_keys = [li['data-nav'] for li in soup.select(
            '[data-testid=site-nav] > li')]
        assert nav_keys == ['search', 'projects', 'datasets', 'papers',
                            'explore', 'about']
        explore_links = [a['href'] for a in soup.select('#rewi-subnav-explore a')]
        assert explore_links[-1].endswith('/apps')

    def test_anonymous_cta_is_log_in(self, app):
        soup, _ids, _classes = structure(app.get('/').body)
        cta = soup.find(attrs={'data-testid': 'header-cta'})
        assert cta.get_text(strip=True) == 'Log in'

    def test_logged_in_cta_is_add_dataset(self, app):
        user = factories.User()
        factories.Organization(users=[{'name': user['name'],
                                       'capacity': 'editor'}])
        headers = {'Authorization': factories.APIToken(user=user['id'])['token']}
        soup, _ids, _classes = structure(app.get('/', headers=headers).body)
        cta = soup.find(attrs={'data-testid': 'header-cta'})
        assert cta.get_text(strip=True) == 'Add dataset'

    def test_footer_links(self, app):
        soup, _ids, _classes = structure(app.get('/').body)
        footer = soup.find(attrs={'data-testid': 'site-footer'})
        hrefs = [a['href'] for a in footer.select('.footer-nav a')]
        assert any(h.endswith('/pages/tiers') for h in hrefs)
        assert any(h.endswith('/docs/') for h in hrefs)
        assert any('/api/' in h for h in hrefs)
        assert 'Powered by' in footer.select_one(
            '.site-info__copyright').get_text()

    def test_dataset_list(self, app):
        org = factories.Organization()
        # No scheming here, so the tier arrives as an extra.
        factories.Dataset(owner_org=org['id'], title='Public bats',
                          extras=[{'key': 'rewi_access_tier',
                                   'value': 'public'}])
        html = app.get('/dataset/').body
        assert_snapshot('dataset_list', html)
        soup, _ids, _classes = structure(html)
        card = soup.select_one('.dataset-item')
        assert 'news-item' in card['class']
        assert card.find(attrs={'data-testid': 'badge-type'}).get_text() == \
            'DATASET'
        assert card.find(attrs={'data-testid': 'badge-tier'}).get_text() == \
            'PUBLIC'

    def test_dataset_page(self, app):
        org = factories.Organization()
        dataset = factories.Dataset(owner_org=org['id'], private=True)
        sysadmin = factories.SysadminWithToken()
        html = app.get('/dataset/{}'.format(dataset['name']),
                       headers={'Authorization': sysadmin['token']}).body
        assert_snapshot('dataset_page', html)
        soup, _ids, _classes = structure(html)
        # Without rewi_access_tier (scheming not loaded here) CKAN's private
        # flag still yields the PRIVATE tier badge, and only once.
        tiers = soup.select('[data-testid=page-badges] [data-testid=badge-tier]')
        assert [t.get_text() for t in tiers] == ['PRIVATE']

    def test_tokens_served_for_apps(self, app):
        resp = app.get('/rewi/tokens.css')
        assert resp.status_code == 200
        assert '--rewi-orange-text: #a95510' in resp.body

    def test_fonts_served(self, app):
        resp = app.get('/fonts/barlow-latin-300-normal.woff2')
        assert resp.status_code == 200


@pytest.mark.ckan_config('ckan.plugins', PLUGINS)
@pytest.mark.ckan_config('rewi.theme.typekit_enabled', 'true')
@pytest.mark.usefixtures('with_plugins', 'clean_db', 'clean_index')
def test_typekit_link_only_when_enabled(app):
    soup, testids, _classes = structure(app.get('/').body)
    assert 'typekit' in testids
    assert soup.find(attrs={'data-testid': 'typekit'})['href'] == \
        'https://use.typekit.net/ojg7ehg.css'


@pytest.mark.ckan_config('ckan.plugins', PLUGINS)
@pytest.mark.usefixtures('with_plugins', 'clean_db', 'clean_index')
def test_typekit_off_by_default(app):
    _soup, testids, _classes = structure(app.get('/').body)
    assert 'typekit' not in testids
