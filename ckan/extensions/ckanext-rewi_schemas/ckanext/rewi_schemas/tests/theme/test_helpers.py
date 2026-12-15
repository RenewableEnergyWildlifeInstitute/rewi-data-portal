"""CKAN-facing helper wrappers (need CKAN importable; no DB or Solr)."""
import pytest

pytest.importorskip('ckan.plugins.toolkit')

import ckan.lib.helpers as ckan_helpers  # noqa: E402

from ckanext.rewi_schemas.theme import helpers  # noqa: E402


def test_get_helpers_names():
    assert set(helpers.get_helpers()) == {
        'rewi_tier_badge', 'rewi_type_badge', 'rewi_package_badges',
        'rewi_nav_items', 'rewi_home_browse', 'rewi_contribute_url',
        'rewi_home_stat_cards',
        'rewi_theme_settings',
        'rewi_recent_datasets', 'rewi_contributing_organizations',
        'rewi_about', 'rewi_record_header', 'rewi_org_dataset_count',
        'rewi_home_counts_differ'}


def test_package_badges_order_and_private_fallback():
    html = helpers.rewi_package_badges({
        'type': 'dataset', 'private': True,
        'rewi_package_type': 'unvalidated'})
    assert html.index('DATASET') < html.index('UNVALIDATED') < \
        html.index('>Private<')


def test_package_badges_prefers_tier_field():
    html = helpers.rewi_package_badges({
        'type': 'project', 'private': False, 'rewi_access_tier': 'public'})
    assert 'PROJECT' in html and '>Public<' in html


def test_package_badges_show_an_embargo_last():
    html = helpers.rewi_package_badges({
        'type': 'dataset', 'rewi_access_tier': 'public',
        'rewi_embargo_until': '2999-01-01'})
    assert html.index('>Public<') < html.index('Embargoed until 2999-01-01')
    assert 'Embargoed' not in helpers.rewi_package_badges({
        'type': 'dataset', 'rewi_access_tier': 'public',
        'rewi_embargo_until': '2000-01-01'})


def test_package_badges_read_extras_without_scheming():
    html = helpers.rewi_package_badges({
        'type': 'dataset', 'private': False,
        'extras': [{'key': 'rewi_access_tier', 'value': 'meta_only'},
                   {'key': 'rewi_package_validation_status',
                    'value': 'failure'}]})
    assert '>Restricted Access<' in html and 'VALIDATION FAILED' in html


def test_package_badges_no_tier_claim_for_untiered_public_record():
    html = helpers.rewi_package_badges({'type': 'dataset', 'private': False})
    assert 'DATASET' in html
    assert 'badge-tier' not in html


def test_package_badges_empty_for_no_package():
    assert helpers.rewi_package_badges(None) == ''


def test_stat_cards_hidden_without_insights(monkeypatch):
    monkeypatch.delitem(ckan_helpers.helper_functions, 'rewi_public_stats',
                        raising=False)
    assert helpers.rewi_home_stat_cards() == []


def test_stat_cards_from_helper(monkeypatch):
    monkeypatch.setitem(ckan_helpers.helper_functions, 'rewi_public_stats',
                        lambda: {'datasets': 3})
    assert helpers.rewi_home_stat_cards() == [
        {'key': 'datasets', 'label': 'Datasets', 'value': '3'}]


def test_stat_cards_swallow_helper_errors(monkeypatch):
    def broken():
        raise RuntimeError('boom')
    monkeypatch.setitem(ckan_helpers.helper_functions, 'rewi_public_stats',
                        broken)
    assert helpers.rewi_home_stat_cards() == []


@pytest.mark.usefixtures('ckan_config')
@pytest.mark.ckan_config('rewi.theme.typekit_enabled', 'false')
@pytest.mark.ckan_config('ckan.site_logo', '/base/images/ckan-logo.png')
def test_settings_defaults():
    settings = helpers.rewi_theme_settings()
    assert settings['typekit_enabled'] is False
    assert settings['typekit_url'] == 'https://use.typekit.net/ojg7ehg.css'
    # CKAN's stock logo is treated as unset.
    assert settings['logo_url'] == helpers.DEFAULT_LOGO_URL
    assert len(settings['favicons']) == 3


@pytest.mark.usefixtures('ckan_config')
@pytest.mark.ckan_config('rewi.theme.typekit_enabled', 'true')
@pytest.mark.ckan_config('rewi.theme.typekit_kit', 'abc1234')
@pytest.mark.ckan_config('ckan.site_logo', '/rewi/logo.svg')
def test_settings_from_config():
    settings = helpers.rewi_theme_settings()
    assert settings['typekit_enabled'] is True
    assert settings['typekit_url'] == 'https://use.typekit.net/abc1234.css'
    assert settings['logo_url'] == '/rewi/logo.svg'


def test_stat_cards_fall_back_to_insights_action(monkeypatch):
    """architecture.md 10.3 names the action; use it if the helper is absent."""
    monkeypatch.delitem(ckan_helpers.helper_functions, 'rewi_public_stats',
                        raising=False)
    calls = []

    def fake_action(context, data_dict):
        calls.append((context, data_dict))
        return {'stats': {'papers': 7}}

    def fake_get_action(name):
        if name != helpers.STATS_ACTION:
            raise KeyError(name)
        return fake_action

    monkeypatch.setattr(helpers.tk, 'get_action', fake_get_action)
    assert helpers.rewi_home_stat_cards() == [
        {'key': 'papers', 'label': 'Papers', 'value': '7'}]
    assert calls == [({}, {})]


@pytest.mark.parametrize('browse, expected', [
    ({'datasets': 41, 'projects': 31, 'papers': 4}, False),
    ({'datasets': 47, 'projects': 31, 'papers': 4}, True),
    ({'datasets': 41, 'projects': 32, 'papers': 4}, True),
    ({'datasets': None, 'projects': None, 'papers': None}, False),
    ({}, False),
])
def test_home_counts_differ(monkeypatch, browse, expected):
    """The note under the home stat cards appears only when the viewer's
    Browse row shows more records than the cards (their Private ones)."""
    monkeypatch.setattr(helpers, '_browse_counts', lambda: browse)
    cards = [{'key': 'datasets', 'value': '41'},
             {'key': 'projects', 'value': '31'},
             {'key': 'papers', 'value': '4'},
             {'key': 'organizations', 'value': '4'}]
    assert helpers.rewi_home_counts_differ(cards) is expected
    assert helpers.rewi_home_counts_differ([]) is False
