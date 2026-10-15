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


def test_order_matches_architecture():
    items = nav.build_nav_items(url_for)
    assert keys(items) == ['search', 'projects', 'datasets', 'papers',
                           'explore', 'about']
    assert [i['label'] for i in items] == [
        'Search', 'Projects', 'Datasets', 'Papers', 'Explore', 'About']


def test_explore_without_insights_has_only_apps():
    explore = nav.build_nav_items(url_for)[4]
    assert [c['url'] for c in explore['children']] == ['/apps']
    assert explore['url'] == '/apps'


def test_explore_lists_public_insights_for_anonymous():
    explore = nav.build_nav_items(url_for, insights=INSIGHTS)[4]
    assert [c['url'] for c in explore['children']] == [
        '/insights/coverage', '/apps']
    assert explore['url'] == '/insights'


def test_logged_in_users_see_logged_in_insights():
    explore = nav.build_nav_items(url_for, insights=INSIGHTS,
                                  logged_in=True)[4]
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
    explore = nav.build_nav_items(url_for, insights=insights,
                                  logged_in=True)[4]
    assert [c['label'] for c in explore['children']] == [
        'By slug', 'Apps and tools']


def test_url_for_failure_falls_back_to_path():
    def broken(_target):
        raise RuntimeError('no request')
    items = nav.build_nav_items(broken)
    assert items[0]['url'] == '/search'
    assert items[4]['url'] == '/apps'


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
    assert items[4]['children'][0]['active'] is True


def test_about_url_can_be_external():
    items = nav.build_nav_items(url_for, about_path='https://rewi.org/about/')
    assert items[-1]['url'] == 'https://rewi.org/about/'


def test_translate_hook():
    items = nav.build_nav_items(url_for, translate=str.lower)
    assert items[0]['label'] == 'search'
    assert items[4]['children'][-1]['label'] == 'apps and tools'
