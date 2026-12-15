"""Rendered-page snapshots for the theme (needs the CKAN test stack).

The snapshot is structural rather than byte-for-byte: CSRF tokens, asset
hashes and whitespace change on every run. It records which data-testid hooks
and theme classes each page carries, so a template refactor that drops the
header, footer, search or a badge fails here and the axe-core e2e suite
(component testing) can rely on the hooks.

Run with: pytest --ckan-ini=test.ini ckanext/rewi_schemas/tests/theme
"""
import re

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
                'site-footer'},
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
        # Viewed signed in (a private dataset), so no "Log in" header-cta.
        'testids': (CHROME['testids'] - {'header-cta'})
        | {'page-badges', 'badge-type', 'badge-tier', 'account-menu'},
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


#: What the monkeypatched rewi_public_stats returns: four home stat cards.
PUBLIC_STATS = {'datasets': 1234, 'projects': 5, 'papers': 2, 'species': 40}


def token_headers(user):
    return {'Authorization': factories.APIToken(user=user['id'])['token']}


def label(tag):
    """The accessible text of a tag: aria-hidden parts (carets, arrows)
    dropped, whitespace collapsed."""
    tag = bs4.BeautifulSoup(str(tag), 'html.parser')
    for hidden in tag.select('[aria-hidden=true]'):
        hidden.decompose()
    return ' '.join(tag.get_text().split())


def account_menu_rows(soup):
    """The account dropdown panel and the labels of its rows, in order."""
    panel = soup.find(id='rewi-account-menu')
    return panel, [label(row) for row in panel.select('li > a, li button')]


@pytest.mark.ckan_config('ckan.plugins', PLUGINS)
@pytest.mark.usefixtures('with_plugins', 'clean_db', 'clean_index')
class TestThemePages:

    @pytest.mark.parametrize('url, target', [
        ('/pages/about', '/#about'),
        ('/pages/tiers', '/docs/access-terms/'),
        ('/pages/getting-started', '/#faq'),
    ])
    def test_retired_pages_redirect(self, app, url, target):
        response = app.get(url, follow_redirects=False, status=301)
        assert response.headers['Location'].endswith(target)

    def test_unknown_page_is_not_found(self, app):
        app.get('/pages/no-such-page', status=404)

    def test_home_shows_about_with_intro_and_questions(self, app):
        soup, testids, _classes = structure(app.get('/').body)
        assert {'home-about', 'home-faq'} <= testids
        about = soup.find(attrs={'data-testid': 'home-about'})
        assert about.get('id') == 'about'
        # One block: the introduction, then the questions inside it.
        assert about.select_one('.home-about__intro p')
        faq = about.find(attrs={'data-testid': 'home-faq'})
        assert faq.get('id') == 'faq'
        questions = faq.select('details.rewi-faq > summary.rewi-faq__question')
        assert 6 <= len(questions) <= 10
        assert all(q.get_text().strip().endswith('?') for q in questions)
        # No second About or FAQ section, and no heading from the file
        # above the block's own <h2>.
        assert len(soup.select('#about')) == len(soup.select('#faq')) == 1
        assert not about.select('.home-about__intro h2, .home-faq h2')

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
            lambda: PUBLIC_STATS)
        soup, testids, _classes = structure(app.get('/').body)
        assert 'home-stats' in testids
        values = [tag.get_text(strip=True)
                  for tag in soup.select('.stat-card__value')]
        assert values == ['1,234', '5', '2', '40']

    def test_home_more_statistics_button_follows_the_cards(self, app,
                                                           monkeypatch):
        """The list holds only the four statistics; the /insights button
        sits below it, in the same section."""
        monkeypatch.setitem(
            ckan_helpers.helper_functions, 'rewi_public_stats',
            lambda: PUBLIC_STATS)
        soup, _ids, _classes = structure(app.get('/').body)
        assert len(soup.select('ul.stat-cards > li')) == 4
        more = soup.find(attrs={'data-testid': 'home-stats-more'})
        assert more.find_parent('ul') is None
        assert more.find_parent(attrs={'data-testid': 'home-stats'})
        assert more['href'].endswith('/insights')
        assert 'rewi-button' in more['class']
        assert label(more) == 'More statistics and maps'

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
        assert nav_keys == ['search', 'explore', 'about', 'contribute']
        # Browse is one plain link to /search: no dropdown, no toggle.
        assert soup.select_one('#rewi-subnav-search') is None
        assert soup.select_one('[data-nav=search] .nav-list__toggle') is None
        browse = soup.select_one('[data-nav=search] > a')
        assert (browse['href'], browse.get_text(strip=True)) == \
            ('/search', 'Browse')
        assert not browse.has_attr('aria-current')
        assert soup.select_one('label[for=field-sitewide-search]').get_text(
            strip=True) == 'Search datasets, projects, papers and organizations'
        # Contribute data is a dropdown: Create a research project, Add a
        # dataset. A visitor goes through the login form, as in the footer.
        toggle = soup.select_one('[data-nav=contribute] .nav-list__toggle')
        assert toggle.get_text(strip=True).startswith('Contribute data')
        assert toggle['aria-controls'] == 'rewi-subnav-contribute'
        entries = [(a.get_text(strip=True), a['href'])
                   for a in soup.select('#rewi-subnav-contribute a')]
        assert entries == [
            ('Create a research project', '/user/login?came_from=/project/new'),
            ('Add a dataset', '/user/login?came_from=/dataset/new')]
        assert entries[1][1] == soup.find(
            attrs={'data-testid': 'footer-cta-contribute'})['href']
        assert soup.select_one('[data-testid=search-toggle]') is None
        assert soup.select_one('#field-sitewide-search')
        explore_links = [a['href'] for a in soup.select('#rewi-subnav-explore a')]
        assert explore_links[-1].endswith('/apps')

    def test_anonymous_cta_is_log_in(self, app):
        soup, testids, _classes = structure(app.get('/').body)
        cta = soup.find(attrs={'data-testid': 'header-cta'})
        assert cta.get_text(strip=True) == 'Log in'
        assert 'account-menu' not in testids
        assert soup.find(id='rewi-account-menu') is None

    def test_logged_in_contribute_menu_links_the_forms(self, app):
        """No separate Add dataset button: both create pages are in the
        Contribute data dropdown."""
        user = factories.User()
        factories.Organization(users=[{'name': user['name'],
                                       'capacity': 'editor'}])
        soup, testids, _classes = structure(
            app.get('/', headers=token_headers(user)).body)
        assert 'header-cta' not in testids
        entries = [(a.get_text(strip=True), a['href'])
                   for a in soup.select('#rewi-subnav-contribute a')]
        assert entries == [('Create a research project', '/project/new'),
                           ('Add a dataset', '/dataset/new')]

    def test_account_menu_for_an_editor(self, app):
        user = factories.User(fullname='Erin Editor')
        factories.Organization(users=[{'name': user['name'],
                                       'capacity': 'editor'}])
        soup, _ids, _classes = structure(
            app.get('/', headers=token_headers(user)).body)
        toggle = soup.find(attrs={'data-testid': 'account-menu-toggle'})
        assert toggle.name == 'button'
        assert label(toggle) == 'Logged in: Erin Editor'
        assert toggle['aria-expanded'] == 'false'
        panel, rows = account_menu_rows(soup)
        assert toggle['aria-controls'] == panel['id']
        assert rows == ['Dashboard', 'My profile', 'Profile settings',
                        'Log out']
        hrefs = [a['href'] for a in panel.select('li > a')]
        assert hrefs[0].endswith('/dashboard/datasets')
        assert hrefs[1].endswith('/user/{}'.format(user['name']))
        assert hrefs[2].endswith('/user/edit/{}'.format(user['name']))
        # Log out stays a POST form with CKAN's CSRF token.
        form = panel.find('form')
        assert form['method'].lower() == 'post'
        assert form['action'].endswith('/user/_logout')
        csrf = form.find('input', attrs={'type': 'hidden',
                                         'name': re.compile('csrf')})
        assert csrf and csrf['value']
        # Add a dataset lives in the Contribute data dropdown, not here.
        assert soup.find(attrs={'data-testid': 'header-cta'}) is None

    def test_account_menu_for_a_sysadmin(self, app):
        """Sysadmin settings moves into the dropdown, above Log out; the
        bar no longer carries an Admin link."""
        sysadmin = factories.SysadminWithToken()
        soup, _ids, _classes = structure(app.get(
            '/', headers={'Authorization': sysadmin['token']}).body)
        panel, rows = account_menu_rows(soup)
        assert rows == ['Dashboard', 'My profile', 'Profile settings',
                        'Sysadmin settings', 'Log out']
        admin = panel.find('a', string='Sysadmin settings')
        assert admin['href'].rstrip('/').endswith('/ckan-admin')
        header = soup.find(attrs={'data-testid': 'site-header'})
        bar = [a for a in header.find_all('a')
               if a.find_parent(id='rewi-account-menu') is None]
        assert 'Admin' not in [label(a) for a in bar]
        assert not any('/ckan-admin' in a['href'] for a in bar)

    def test_footer_links(self, app):
        soup, _ids, _classes = structure(app.get('/').body)
        footer = soup.find(attrs={'data-testid': 'site-footer'})
        hrefs = [a['href'] for a in footer.select('.footer-nav a')]
        assert '/docs/access-terms/' in hrefs
        assert any(h.endswith('/docs/') for h in hrefs)
        assert any('/api/' in h for h in hrefs)
        assert 'Powered by' in footer.select_one(
            '.site-info__copyright').get_text()

    @pytest.mark.parametrize('capacity, contribute_href', [
        (None, '/user/login?came_from=/dataset/new'),
        ('member', '/dataset/new'),
        ('editor', '/dataset/new'),
    ])
    def test_footer_cta_contribute_goes_to_create_dataset(
            self, app, capacity, contribute_href):
        """Contribute data leads to Create Dataset; visitors log in first
        (CKAN answers them there with a bare 403)."""
        headers = {}
        if capacity:
            user = factories.User()
            factories.Organization(users=[{'name': user['name'],
                                           'capacity': capacity}])
            headers = token_headers(user)
        soup, testids, _classes = structure(
            app.get('/', headers=headers).body)
        items = soup.select('.footer-cta .footer-cta__item')
        assert [[a.get_text(strip=True) for a in item.select('a')]
                for item in items] == [['Contribute data'], ['Visit rewi.org']]
        contribute = soup.find(attrs={'data-testid': 'footer-cta-contribute'})
        assert contribute['href'] == contribute_href
        assert 'See our other work' in items[1].get_text()
        if capacity:  # visitors' header-cta is "Log in"; users have none
            assert 'header-cta' not in testids

    def test_create_dataset_links_the_guide_in_a_new_tab(self, app):
        user = factories.User()
        factories.Organization(users=[{'name': user['name'],
                                       'capacity': 'editor'}])
        soup, _ids, _classes = structure(
            app.get('/dataset/new', headers=token_headers(user)).body)
        link = soup.select_one('[data-testid=dataset-docs-link] a')
        assert link['href'] == '/docs/user/uploading/'
        assert link['target'] == '_blank' and 'noopener' in link['rel']
        assert 'Dataset Creation Documentation' in link.get_text()

    def test_login_page_says_log_in(self, app):
        """The header CTA's wording, "Log in", not CKAN's "Login"."""
        soup, _ids, _classes = structure(app.get('/user/login').body)
        assert soup.select_one('h1.page-heading').get_text(strip=True) == \
            'Log in'
        form = soup.find('input', attrs={'name': 'login'}).find_parent('form')
        assert form.find('button', type='submit').get_text(strip=True) == \
            'Log in'

    def test_logged_out_page_has_a_breadcrumb(self, app):
        """Where Log out ends: a "Home / Logged out" crumb, so the toolbar
        is not an empty strip, and the heading in sentence case."""
        soup, _ids, _classes = structure(
            app.get('/user/logged_out_redirect').body)
        crumbs = [label(li) for li in soup.select('.breadcrumb li')]
        assert crumbs[-1] == 'Logged out'
        assert soup.select_one('h1.page-heading').get_text(strip=True) == \
            'Logged out'

    @pytest.mark.parametrize('group_type', ['organization', 'group'])
    def test_delete_page_cancel_is_a_link(self, app, group_type):
        """CKAN's Cancel submitted the delete form, and the view deletes on
        any POST; Cancel must leave without submitting it."""
        sysadmin = factories.SysadminWithToken()
        factory = (factories.Organization if group_type == 'organization'
                   else factories.Group)
        group = factory()
        soup, _ids, _classes = structure(app.get(
            '/{}/delete/{}'.format(group_type, group['name']),
            headers={'Authorization': sysadmin['token']}).body)
        form = soup.find('form', id='{}-confirm-delete-form'.format(group_type))
        assert form['method'].lower() == 'post'
        assert form.find(attrs={'name': 'cancel'}) is None
        cancel = form.select_one('a.rewi-confirm-cancel')
        assert label(cancel) == 'Cancel'
        assert cancel['href'].endswith(
            '/{}/edit/{}'.format(group_type, group['name']))
        assert [b['name'] for b in form.find_all('button')] == ['delete']
        assert form.find('input', attrs={'type': 'hidden',
                                         'name': re.compile('csrf')})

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
            'Public'

    def test_home_browse_row(self, app):
        from urllib.parse import parse_qs, urlsplit
        soup, _ids, _classes = structure(app.get('/').body)
        # The type radios are gone: Browse's tabs do that job.
        assert soup.select_one('input[name=dataset_type]') is None
        links = soup.select('[data-testid=home-browse] a')
        assert [a['data-testid'] for a in links] == [
            'home-browse-datasets', 'home-browse-projects',
            'home-browse-papers', 'home-browse-organizations']
        for link, tab in zip(links, ('datasets', 'projects', 'papers',
                                     'organizations')):
            url = urlsplit(link['href'])
            assert url.path == '/search'
            assert parse_qs(url.query) == {'tab': [tab]}
            # Without rewi_research (not loaded here) there is no count.
            assert link.select_one('.home-search__count') is None

    def test_home_browse_counts_from_research(self, app, monkeypatch):
        monkeypatch.setitem(
            ckan_helpers.helper_functions, 'rewi_browse_counts',
            lambda: {'datasets': 36, 'projects': 30, 'papers': None,
                     'organizations': 4})
        soup, _ids, _classes = structure(app.get('/').body)
        counts = {a['data-testid']: (a.select_one('.home-search__count')
                                     .get_text() if a.select_one(
                                         '.home-search__count') else None)
                  for a in soup.select('[data-testid=home-browse] a')}
        assert counts == {'home-browse-datasets': '36',
                          'home-browse-projects': '30',
                          'home-browse-papers': None,
                          'home-browse-organizations': '4'}

    def test_home_browse_survives_a_failing_count(self, app, monkeypatch):
        def broken():
            raise RuntimeError('solr down')
        monkeypatch.setitem(ckan_helpers.helper_functions,
                            'rewi_browse_counts', broken)
        soup, _ids, _classes = structure(app.get('/').body)
        assert len(soup.select('[data-testid=home-browse] a')) == 4
        assert soup.select_one('.home-search__count') is None

    def test_flash_roles(self, app, monkeypatch):
        """Errors interrupt (role=alert); notices are polite (status)."""
        monkeypatch.setitem(
            ckan_helpers.helper_functions, 'get_flashed_messages',
            lambda **kwargs: [('alert-danger', 'Broken thing'),
                              ('alert-info', 'Some filters dropped')])
        soup, _ids, _classes = structure(app.get('/about').body)
        roles = {div.get_text(strip=True): div.get('role')
                 for div in soup.select('.flash-messages .alert')}
        assert roles == {'Broken thing': 'alert',
                         'Some filters dropped': 'status'}

    def test_page_landmarks_survive_the_flash_override(self, app):
        org = factories.Organization()
        dataset = factories.Dataset(owner_org=org['id'])
        soup, _ids, _classes = structure(
            app.get('/dataset/' + dataset['name']).body)
        assert soup.select_one('aside.secondary')['aria-label'] == \
            'Dataset summary'
        soup, _ids, _classes = structure(
            app.get('/organization/' + org['name']).body)
        assert soup.select_one('nav[aria-label="Page sections"] ul.nav-tabs')

    def test_org_sidebar_counts_datasets_only(self, app):
        """The sidebar's "Datasets" agrees with the About tab and the
        dashboard: datasets only, not the organization's other package
        types (CKAN's package_count counts those too)."""
        org = factories.Organization()
        factories.Dataset(owner_org=org['id'])
        factories.Dataset(owner_org=org['id'])
        factories.Dataset(owner_org=org['id'], type='project')
        soup, _ids, _classes = structure(
            app.get('/organization/about/' + org['name']).body)
        assert soup.select_one('[data-testid=org-sidebar-datasets]'
                               ).get_text(strip=True) == '2'

    def test_org_datasets_tab_lists_datasets_only(self, app):
        """The Datasets tab lists what the sidebar counts: datasets, not
        the organization's research projects (they have their own tab)."""
        org = factories.Organization()
        factories.Dataset(owner_org=org['id'], title='Tab dataset one')
        factories.Dataset(owner_org=org['id'], title='Tab dataset two')
        factories.Dataset(owner_org=org['id'], type='project',
                          title='Tab project')
        body = app.get('/organization/{}?q='.format(org['name'])).body
        soup, _ids, _classes = structure(body)
        titles = [a.get_text(strip=True)
                  for a in soup.select('.dataset-heading a')]
        assert sorted(titles) == ['Tab dataset one', 'Tab dataset two']
        assert soup.select_one('[data-testid=org-sidebar-datasets]'
                               ).get_text(strip=True) == '2'
        assert '2 datasets found' in ' '.join(soup.get_text().split())

    def test_home_recent_datasets_and_contributors(self, app):
        public_org = factories.Organization(title='Public Org')
        meta_org = factories.Organization(title='Meta Org')
        factories.Dataset(owner_org=public_org['id'], title='Old bats',
                          extras=[{'key': 'rewi_access_tier',
                                   'value': 'public'}])
        factories.Dataset(owner_org=meta_org['id'], title='New birds',
                          extras=[{'key': 'rewi_access_tier',
                                   'value': 'meta_only'}])
        soup, testids, _classes = structure(app.get('/').body)

        recent = soup.find(attrs={'data-testid': 'home-recent'})
        titles = [label(a) for a in recent.select('.dataset-heading a')]
        assert titles[:2] == ['New birds', 'Old bats']
        from urllib.parse import parse_qs, urlsplit
        more = urlsplit(soup.find(attrs={'data-testid': 'home-recent-more'})[
            'href'])
        assert (more.path, parse_qs(more.query)) == (
            '/search', {'tab': ['datasets'], 'sort': ['metadata_created desc']})
        # The button sits below the list, not beside the section title.
        button = soup.find(attrs={'data-testid': 'home-recent-more'})
        assert button.find_parent(class_='home-section__foot') is not None
        assert recent.select('.dataset-heading a')[-1] in button.find_all_previous('a')
        assert soup.find(attrs={'data-testid': 'home-contributors-all'})[
            'href'] == '/search?tab=organizations'

        # Only organizations with a PUBLIC dataset; the first copy of the
        # list is the one assistive technology reads.
        strip = soup.find(attrs={'data-testid': 'home-contributors'})
        first = strip.select_one('.logo-strip__list:not([aria-hidden])')
        names = {a['title'] for a in first.select('a')}
        assert names == {'Public Org'}
        assert strip.select_one('.logo-strip__list[aria-hidden=true]')

    def test_home_without_public_data_has_no_contributors(self, app):
        _soup, testids, _classes = structure(app.get('/').body)
        assert 'home-recent' not in testids
        assert 'home-contributors' not in testids

    def test_dataset_page(self, app):
        org = factories.Organization()
        dataset = factories.Dataset(owner_org=org['id'], private=True)
        sysadmin = factories.SysadminWithToken()
        html = app.get('/dataset/{}'.format(dataset['name']),
                       headers={'Authorization': sysadmin['token']}).body
        assert_snapshot('dataset_page', html)
        soup, _ids, _classes = structure(html)
        # Without rewi_access_tier (scheming not loaded here) CKAN's private
        # flag still yields the Private tier badge, and only once.
        tiers = soup.select('[data-testid=page-badges] [data-testid=badge-tier]')
        assert [t.get_text() for t in tiers] == ['Private']

    def test_resource_page_sidebar_is_the_resource_list(self, app):
        """ckanext-scheming's `resource_license` table row shares its block
        name with CKAN's sidebar block, so it also landed in <aside> as
        bare text. The theme keeps the sidebar to the resource list."""
        org = factories.Organization()
        dataset = factories.Dataset(owner_org=org['id'])
        resource = factories.Resource(package_id=dataset['id'])
        html = app.get('/dataset/{}/resource/{}'.format(
            dataset['name'], resource['id'])).body
        soup, _ids, _classes = structure(html)
        aside = soup.select_one('aside.secondary')
        children = aside.find_all(recursive=False)
        assert [child.name for child in children] == ['section']
        assert 'resources' in children[0]['class']
        assert not aside.find(['tr', 'th', 'td'])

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
