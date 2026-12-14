"""Header navigation model (pure; the URL builder is injected)."""
import pytest

from ckanext.rewi_schemas.theme import nav


def url_for(target):
    """Mimic CKAN's url_for: paths pass through, endpoints map to paths."""
    if target.startswith('/'):
        return target
    endpoints = {
        'rewi_insights.index': '/insights',
        'rewi_insights.coverage': '/insights/coverage',
        'rewi_insights.explore': '/insights/explore',
    }
    if target in endpoints:
        return endpoints[target]
    raise LookupError(target)


INSIGHTS = [
    {'slug': 'coverage', 'title': 'Coverage map',
     'blueprint': 'rewi_insights.coverage', 'access': 'public'},
    {'slug': 'explore', 'title': 'Explore data',
     'endpoint': 'rewi_insights.explore', 'access': 'logged_in'},
]


def keys(items):
    return [item['key'] for item in items]


def by_key(items, key):
    return next(item for item in items if item['key'] == key)


def test_order_matches_architecture():
    items = nav.build_nav_items(url_for)
    assert keys(items) == ['search', 'explore', 'about', 'contribute']
    assert [i['label'] for i in items] == [
        'Browse', 'Explore', 'About', 'Contribute data']


def test_browse_is_one_plain_link_to_search():
    browse = by_key(nav.build_nav_items(url_for), 'search')
    assert browse['children'] == []
    assert browse['url'] == '/search'
    assert browse['label'] == 'Browse'


@pytest.mark.parametrize('path', [
    '/search', '/search/', '/dataset/x', '/project/x', '/paper/x',
    '/organization/about/x', '/dataset/x/resource/y'])
def test_browse_is_active_below_what_it_lists(path):
    items = nav.build_nav_items(url_for, current_path=path)
    assert [i['key'] for i in items if i['active']] == ['search']


@pytest.mark.parametrize('path', ['/dashboard/projects', '/apps', '/'])
def test_browse_is_inactive_elsewhere(path):
    items = nav.build_nav_items(url_for, current_path=path)
    assert by_key(items, 'search')['active'] is False
    assert by_key(items, 'search')['current'] is None


def test_aria_current_values():
    items = nav.build_nav_items(url_for, current_path='/search')
    assert by_key(items, 'search')['current'] == 'page'
    # A record page is in the Browse section, not the Browse page.
    items = nav.build_nav_items(url_for, current_path='/dataset/x')
    assert by_key(items, 'search')['current'] == 'true'
    items = nav.build_nav_items(url_for, about_path='/about-us',
                                current_path='/about-us')
    assert by_key(items, 'about')['current'] == 'page'
    assert by_key(items, 'search')['current'] is None
    # The default About link is a section of the home page, which does not
    # make About the current page.
    items = nav.build_nav_items(url_for, current_path='/')
    assert by_key(items, 'about')['url'].endswith('/#about')
    assert by_key(items, 'about')['current'] is None
    # /dataset/new belongs to Contribute data, not Browse.
    items = nav.build_nav_items(url_for, contribute_url='/dataset/new',
                                current_path='/dataset/new')
    assert by_key(items, 'search')['active'] is False
    assert by_key(items, 'search')['current'] is None
    assert by_key(items, 'contribute')['current'] == 'page'


def test_explore_without_insights_has_only_apps():
    explore = by_key(nav.build_nav_items(url_for), 'explore')
    assert [c['url'] for c in explore['children']] == ['/apps']
    assert explore['url'] == '/apps'


def test_explore_lists_public_insights_for_anonymous():
    explore = by_key(nav.build_nav_items(url_for, insights=INSIGHTS), 'explore')
    assert [c['url'] for c in explore['children']] == [
        '/insights/coverage', '/apps']
    assert explore['url'] == '/insights'


def test_logged_in_users_see_logged_in_insights():
    explore = by_key(nav.build_nav_items(url_for, insights=INSIGHTS,
                                         logged_in=True), 'explore')
    assert [c['url'] for c in explore['children']] == [
        '/insights/coverage', '/insights/explore', '/apps']


def test_bad_insight_entries_are_skipped():
    insights = [
        'not a dict',
        {'title': ''},
        {'title': 'Broken', 'blueprint': 'missing.endpoint'},
        {'title': 'Secret', 'slug': 's', 'access': 'sysadmin_only'},
        {'title': 'By slug', 'slug': 'trends'},
        {'title': 'Duplicate', 'url': '/insights/trends'},
    ]
    explore = by_key(nav.build_nav_items(url_for, insights=insights,
                                         logged_in=True), 'explore')
    assert [c['label'] for c in explore['children']] == [
        'By slug', 'Apps and insights']


def test_url_for_failure_falls_back_to_path():
    def broken(_target):
        raise RuntimeError('no request')
    items = nav.build_nav_items(broken)
    assert by_key(items, 'search')['url'] == '/search'
    assert by_key(items, 'explore')['url'] == '/apps'


@pytest.mark.parametrize('path, current, expected', [
    ('/dataset', '/dataset', True),
    ('/dataset', '/dataset/abc', True),
    ('/dataset', '/dataset/?q=x', True),
    ('/paper', '/papers-archive', False),
    ('/search', '/', False),
    ('/dataset', '', False),
    ('https://rewi.org/', '/', False),
])
def test_is_active(path, current, expected):
    assert nav.is_active(path, current) is expected


def test_active_flags_and_explore_parent():
    items = nav.build_nav_items(url_for, insights=INSIGHTS,
                                current_path='/insights/coverage')
    active = [i['key'] for i in items if i['active']]
    assert active == ['explore']
    assert by_key(items, 'explore')['children'][0]['active'] is True


def test_about_url_can_be_external():
    items = nav.build_nav_items(url_for, about_path='https://rewi.org/about/')
    about = next(i for i in items if i['key'] == 'about')
    assert about['url'] == 'https://rewi.org/about/'


def test_contribute_defaults_to_the_guide_and_takes_the_form_url():
    contribute = nav.build_nav_items(url_for)[-1]
    assert contribute['url'] == nav.CONTRIBUTE_PATH
    contribute = nav.build_nav_items(
        url_for, contribute_url='/dataset/new',
        current_path='/dataset/new')[-1]
    assert contribute['url'] == '/dataset/new'
    assert contribute['active'] is True
    # /dataset/new is below /dataset too; only Contribute is current.
    assert [i['key'] for i in nav.build_nav_items(
        url_for, current_path='/dataset/new') if i['active']] == ['contribute']


def test_contribute_is_a_dropdown_of_the_two_create_pages():
    contribute = by_key(nav.build_nav_items(url_for), 'contribute')
    assert [(c['key'], c['label'], c['url']) for c in contribute['children']] == [
        ('project', 'Create a research project', '/project/new'),
        ('dataset', 'Add a dataset', '/dataset/new')]
    # Visitors' URLs (through the login form) come from the helper.
    login = {'project': '/user/login?came_from=/project/new',
             'dataset': '/user/login?came_from=/dataset/new'}
    contribute = by_key(nav.build_nav_items(url_for, contribute_urls=login),
                        'contribute')
    assert [c['url'] for c in contribute['children']] == [
        login['project'], login['dataset']]
    assert contribute['active'] is False


def test_project_new_makes_contribute_current():
    items = nav.build_nav_items(url_for, current_path='/project/new')
    contribute = by_key(items, 'contribute')
    assert contribute['current'] == 'page'
    assert [c['active'] for c in contribute['children']] == [True, False]
    # /project/new is below /project, which Browse covers: not twice.
    assert [i['key'] for i in items if i['active']] == ['contribute']


def test_translate_hook():
    items = nav.build_nav_items(url_for, translate=str.lower)
    assert by_key(items, 'search')['label'] == 'browse'
    assert by_key(items, 'explore')['children'][-1]['label'] == \
        'apps and insights'
