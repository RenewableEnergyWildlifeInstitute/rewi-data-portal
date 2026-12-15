# encoding: utf-8
"""The rewi_insights plugin inside CKAN (pytest-ckan), without a Warehouse:
action auth, the pages and their access rules, graceful "not available
yet" answers, the organization dashboard and its CSV export, and the
template helpers. test_ckan_warehouse.py runs the same actions on real
marts."""
import csv
import io
import re

import pytest

pytest.importorskip('ckan')

from ckanext.rewi_schemas.tests.warehouse.test_ckan import (  # noqa: E402
    ckan_db, make_dataset, site_context)

PLUGINS = ('rewi_insights rewi_apps rewi_warehouse rewi_access rewi_schemas '
           'scheming_datasets validation activity')


def _markers():
    from ckanext.rewi_schemas.tests.access import schema_fixture
    schemas, presets = schema_fixture.scheming_config()
    markers = [
        pytest.mark.ckan_config('ckan.plugins', PLUGINS),
        pytest.mark.ckan_config('scheming.dataset_schemas', schemas),
        pytest.mark.ckan_config('scheming.presets', presets),
        pytest.mark.ckan_config('ckanext.validation.run_on_create_async',
                                'true'),
        pytest.mark.ckan_config('ckanext.validation.run_on_update_async',
                                'true'),
        pytest.mark.ckan_config('rewi.insights.cache_seconds', '0'),
        pytest.mark.usefixtures('with_plugins', 'ckan_db', 'no_jobs'),
    ]
    # No Warehouse in this module: every Warehouse read must degrade.
    for role in ('owner', 'loader', 'mart', 'dossier'):
        markers.append(pytest.mark.ckan_config(
            'rewi.warehouse.{}_url'.format(role), ''))
    return markers


pytestmark = _markers()
assert ckan_db  # imported fixture


@pytest.fixture
def no_jobs(monkeypatch):
    from ckanext.rewi_schemas.packages import jobs
    monkeypatch.setattr(jobs, 'enqueue_validation',
                        lambda *args, **kwargs: None)


@pytest.fixture
def people():
    from ckan.tests import factories
    viewer = factories.User()
    editor = factories.User()
    admin = factories.User()
    outsider = factories.User()
    sysadmin = factories.Sysadmin()
    org = factories.Organization(users=[
        {'name': viewer['name'], 'capacity': 'member'},
        {'name': editor['name'], 'capacity': 'editor'},
        {'name': admin['name'], 'capacity': 'admin'}])
    return {'viewer': viewer, 'editor': editor, 'admin': admin,
            'outsider': outsider, 'sysadmin': sysadmin, 'org': org}


def call(action, user=None, **data_dict):
    from ckan.tests import helpers as ckan_helpers
    context = {'user': user['name'] if user else '', 'ignore_auth': False}
    return ckan_helpers.call_action(action, context, **data_dict)


def environ(user):
    return {'REMOTE_USER': user['name']} if user else {}


# -- actions ---------------------------------------------------------------------

def test_public_stats_are_anonymous_and_degrade(people):
    org = people['org']['id']
    make_dataset(org, tier='public')
    make_dataset(org, tier='meta_only')
    make_dataset(org, tier='private')
    stats = call('rewi_stats_public')
    assert stats['available'] is False
    # The search index stands in: discoverable datasets only.
    assert stats['datasets'] == 2


def test_coverage_is_anonymous_geojson(people):
    states = call('rewi_stats_coverage')
    assert states['type'] == 'FeatureCollection'
    assert len(states['features']) == 52
    assert states['rewi']['available'] is False
    assert states['rewi']['level'] == 'state'
    texas = next(f for f in states['features'] if f['id'] == '48')
    assert texas['geometry']['type'] in ('Polygon', 'MultiPolygon')
    bare = call('rewi_stats_coverage', geometry='false')
    assert all(f['geometry'] is None for f in bare['features'])
    hexes = call('rewi_stats_coverage', level='hex', technology='solar_pv',
                 year='2024')
    assert hexes['features'] == []
    assert hexes['rewi']['filters'] == {'package_type': 'all',
                                        'technology': 'solar_pv',
                                        'year': 2024}


@pytest.mark.parametrize('params', [
    {'level': 'county'}, {'technology': 'solar pv'}, {'year': '1066'},
    {'package_type': "x'; DROP TABLE mart.public_stats; --"}])
def test_coverage_rejects_bad_parameters(people, params):
    from ckan.plugins import toolkit
    with pytest.raises(toolkit.ValidationError):
        call('rewi_stats_coverage', **params)


def test_registered_dashboards_need_a_login(people):
    from ckan.plugins import toolkit
    with pytest.raises(toolkit.NotAuthorized):
        call('rewi_stats_registered')
    summary = call('rewi_stats_registered', user=people['outsider'])
    assert summary['view'] == 'state_summary'
    assert summary['available'] is False
    assert summary['thresholds'] == {
        'min_studies': 5, 'min_owners': 3,
        'label': 'Fewer than 5 studies from 3 owners'}
    assert len(summary['map']['features']) == 52
    assert not any(f['properties']['released']
                   for f in summary['map']['features'])
    species = call('rewi_stats_registered', user=people['outsider'],
                   view='species_by_region', region_type='bcr')
    assert (species['view'], species['rows']) == ('species_by_region', [])
    with pytest.raises(toolkit.ValidationError):
        call('rewi_stats_registered', user=people['outsider'],
             view='species_by_region', region_id='TX')


def test_project_effort_checks_the_record(people):
    from ckan.plugins import toolkit
    dataset = make_dataset(people['org']['id'], tier='public')
    with pytest.raises(toolkit.ValidationError):
        call('rewi_stats_project_effort', project_id=dataset['id'])
    private = make_dataset(people['org']['id'], tier='private')
    # E1: a private record looks missing, not forbidden, to an outsider.
    with pytest.raises(toolkit.ObjectNotFound):
        call('rewi_stats_project_effort', project_id=private['id'])
    with pytest.raises(toolkit.ObjectNotFound):
        call('rewi_stats_project_effort', project_id='no-such-project')


def test_org_dashboard_refuses_non_members(people):
    from ckan.plugins import toolkit
    org = people['org']['id']
    for user in (None, people['outsider']):
        with pytest.raises(toolkit.NotAuthorized):
            call('rewi_org_dashboard', user=user, org_id=org)


def test_org_dashboard_by_role(people):
    org = people['org']['id']
    make_dataset(org, tier='public')
    make_dataset(org, tier='meta_only')
    viewer = call('rewi_org_dashboard', user=people['viewer'], org_id=org)
    assert viewer['role'] == 'member'
    assert viewer['datasets']['count'] == 2
    assert viewer['datasets']['by_tier'] == {'public': 1, 'meta_only': 1}
    assert 'nudge' not in viewer
    assert viewer['warehouse'] == {'available': False}
    # Everyone sees the contribution panel; only Administrators, Data
    # Managers and sysadmins may contribute from it.
    assert viewer['contribution']['can_contribute'] is False
    assert viewer['contribution']['counts']['embargoed'] == 0
    assert viewer['contribution']['counts']['loaded'] is None
    # Viewers do not see the request queues or who holds grants...
    assert viewer['requests']['access_pending'] is None
    assert viewer['requests']['membership_pending'] is None
    assert viewer['grants'] is None
    # ...but do see download counts (never names).
    assert set(viewer['downloads']) == {'by_month', 'top_resources',
                                        'distinct_users'}
    editor = call('rewi_org_dashboard', user=people['editor'], org_id=org)
    assert editor['contribution']['can_contribute'] is True
    assert editor['requests']['access_pending'] == []
    assert editor['requests']['membership_pending'] is None
    admin = call('rewi_org_dashboard', user=people['admin'],
                 org_id=people['org']['name'])
    assert admin['requests']['membership_pending_count'] == 0
    sysadmin = call('rewi_org_dashboard', user=people['sysadmin'], org_id=org)
    assert sysadmin['role'] == 'sysadmin'
    assert sysadmin['contribution']['can_contribute'] is True


# -- pages ------------------------------------------------------------------------

def test_public_pages(app, people):
    response = app.get('/insights')
    assert response.status_code == 200
    body = response.get_data(as_text=True)
    assert 'data-testid="insights-stats"' in body
    assert 'data-testid="insights-unavailable"' in body
    response = app.get('/insights/coverage?technology=solar_pv')
    assert response.status_code == 200
    body = response.get_data(as_text=True)
    assert 'data-testid="coverage-map"' in body
    assert 'rewi-insights-labels' in body


def test_explore_sends_anonymous_visitors_to_login(app, people):
    response = app.get('/insights/explore', follow_redirects=False)
    assert response.status_code == 302
    assert '/user/login' in response.headers['Location']
    from urllib.parse import parse_qs, urlparse
    query = parse_qs(urlparse(response.headers['Location']).query)
    assert query['came_from'] == ['/insights/explore']
    response = app.get('/insights/explore',
                       extra_environ=environ(people['outsider']))
    assert response.status_code == 200
    assert 'data-testid="explore-page"' in response.get_data(as_text=True)


def test_org_dashboard_page_is_for_members(app, people):
    name = people['org']['name']
    url = '/organization/{}/dashboard'.format(name)
    assert app.get(url, extra_environ=environ(people['outsider'])
                   ).status_code == 403
    response = app.get(url, follow_redirects=False)
    assert response.status_code == 302
    assert '/user/login' in response.headers['Location']
    assert app.get('/organization/no-such-org/dashboard',
                   extra_environ=environ(people['viewer'])
                   ).status_code == 404
    response = app.get(url, extra_environ=environ(people['viewer']))
    assert response.status_code == 200
    body = response.get_data(as_text=True)
    assert 'data-testid="org-dashboard"' in body
    assert 'data-testid="panel-requests"' not in body
    assert 'data-testid="panel-grants"' not in body
    # Every panel opens with a section heading band.
    assert body.count('class="rewi-section-heading"') == body.count(
        '<section class="rewi-panel" data-testid="panel-')
    response = app.get(url, extra_environ=environ(people['admin']))
    body = response.get_data(as_text=True)
    assert 'data-testid="panel-requests"' in body
    assert re.search(r'data-testid="panel-grants">\s*<h2 class='
                     r'"rewi-section-heading">Grants in force', body)


def test_dashboard_tab_only_for_members(app, people):
    url = '/organization/{}'.format(people['org']['name'])
    tab = '/organization/{}/dashboard'.format(people['org']['name'])
    assert tab in app.get(url, extra_environ=environ(people['viewer'])
                          ).get_data(as_text=True)
    assert tab not in app.get(url, extra_environ=environ(people['outsider'])
                              ).get_data(as_text=True)
    assert tab not in app.get(url).get_data(as_text=True)


def test_dashboard_tab_comes_before_ckans_tabs(app, people):
    # Component research then puts About in front, so members read About,
    # Dashboard, Datasets, ... (checked on the live portal by the e2e run).
    body = app.get('/organization/{}'.format(people['org']['name']),
                   extra_environ=environ(people['viewer'])).get_data(
                       as_text=True)
    nav = re.search(r'<ul class="nav nav-tabs"[^>]*>(.*?)</ul>', body,
                    re.DOTALL).group(1)
    hrefs = re.findall(r'href="([^"]+)"', nav)
    assert hrefs[0] == '/organization/{}/dashboard'.format(
        people['org']['name'])


def test_dashboard_csv(app, people):
    org = people['org']
    make_dataset(org['id'], tier='public', title='=cmd|calc')
    url = '/organization/{}/dashboard.csv'.format(org['name'])
    assert app.get(url, extra_environ=environ(people['outsider'])
                   ).status_code == 403
    response = app.get(url, extra_environ=environ(people['viewer']))
    assert response.status_code == 200
    assert response.headers['Content-Type'].startswith('text/csv')
    assert 'attachment' in response.headers['Content-Disposition']
    rows = list(csv.DictReader(io.StringIO(response.get_data(as_text=True))))
    assert len(rows) == 1
    assert rows[0]['access_tier'] == 'public'
    assert rows[0]['title'] == "'=cmd|calc"
    assert rows[0]['url'].endswith('/dataset/' + rows[0]['name'])


# -- helpers and the gallery ----------------------------------------------------------

def test_helpers(app, people):
    from ckan.lib.helpers import helper_functions as h
    with app.flask_app.test_request_context():
        slugs = [entry['slug'] for entry in h.rewi_insight_list()]
        assert slugs[:3] == ['insights', 'coverage', 'explore']
        stats = h.rewi_public_stats()
        assert stats['available'] is False


def test_insight_pages_are_in_the_apps_gallery(app, people):
    body = app.get('/apps').get_data(as_text=True)
    assert '/insights/coverage' in body
    # Explore needs a login, so the gallery hides it from anonymous users.
    assert '/insights/explore' not in body
    body = app.get('/apps', extra_environ=environ(people['outsider'])
                   ).get_data(as_text=True)
    assert '/insights/explore' in body


def test_site_context_is_reused():
    # The Warehouse tests' helpers are shared; keep the import honest.
    assert callable(site_context)


# -- Evidence Warehouse contribution (phase 5) ---------------------------------------

def _valid(dataset):
    """Mark a dataset as validated, as the validation job does."""
    from ckan.tests import helpers as ckan_helpers
    context = dict(site_context(), rewi_internal=True)
    ckan_helpers.call_action('package_patch', context, id=dataset['id'],
                             rewi_package_validation_status='success',
                             rewi_package_validated_at='2026-12-01T10:00:00')
    return dataset


def _browser(app, user):
    from ckanext.rewi_schemas.tests.access.test_views import Browser
    return Browser(app, user)


def _token_from_meta(browser, url):
    """Pages without a form still carry the session's CSRF token in a
    meta tag (CKAN's base template)."""
    import time
    page = browser.get(url).get_data(as_text=True)
    if browser.token is None:
        browser.token = re.search(
            r'<meta name="_csrf_token" content="([^"]+)"', page).group(1)
        browser.token_at = time.monotonic()


def _contributed(package_id):
    from ckan.tests import helpers as ckan_helpers
    return ckan_helpers.call_action('package_show', id=package_id)[
        'rewi_allow_aggregate_use']


def _audit(package_id):
    import ckan.model as model
    from ckanext.rewi_schemas.access import model as am
    model.Session.expire_all()
    return [row.detail for row in model.Session.query(am.Audit).filter(
        am.Audit.object_id == package_id,
        am.Audit.action == 'dataset.aggregate_use_change')]


def test_contribution_panel_by_role(app, people):
    import datetime
    org = people['org']
    restricted = _valid(make_dataset(org['id'], tier='meta_only',
                                     title='Restricted, valid'))
    later = (datetime.date.today() + datetime.timedelta(days=5)).isoformat()
    make_dataset(org['id'], tier='meta_only', title='Embargoed one',
                 rewi_embargo_until=later)
    url = '/organization/{}/dashboard'.format(org['name'])
    body = app.get(url, extra_environ=environ(people['viewer'])
                   ).get_data(as_text=True)
    # Right after the Datasets panel, with the same heading band.
    assert body.index('data-testid="panel-datasets"') < body.index(
        'data-testid="panel-contribution"') < body.index(
        'data-testid="panel-warehouse"')
    assert re.search(r'data-testid="panel-contribution"[^>]*>\s*<h2 class='
                     r'"rewi-section-heading">Evidence Warehouse contribution',
                     body)
    assert 'data-testid="aggregate-nudge"' not in body
    assert 'Restricted, valid' in body
    assert re.search(r'data-testid="contrib-not-contributed">1<', body)
    assert re.search(r'data-testid="contrib-embargoed">1<', body)
    assert 'data-testid="embargo-ending-soon"' in body
    # Viewers: read-only.
    assert 'data-testid="contribute-button"' not in body
    assert 'data-testid="contribute-form"' not in body
    for role in ('editor', 'admin', 'sysadmin'):
        page = _browser(app, people[role]).get(url)
        text = page.get_data(as_text=True)
        assert 'data-testid="contribute-button"' in text, role
        form = re.search(r'<form[^>]*data-testid="contribute-form"[^>]*>'
                         r'(.*?)</form>', text, re.DOTALL).group(1)
        assert 'name="_csrf_token"' in form
        assert 'name="consent"' in form and 'required' in form
        assert 'value="{}"'.format(restricted['id']) in form
        assert '<dialog' in form and 'I confirm that I have the appropriate' \
            ' permissions and data sharing agreements to contribute this ' \
            'data.' in form


def test_contribute_from_the_dashboard(app, people):
    org = people['org']
    first = _valid(make_dataset(org['id'], tier='meta_only', title='First'))
    second = _valid(make_dataset(org['id'], tier='private', title='Second'))
    from ckan.tests import factories
    elsewhere = _valid(make_dataset(factories.Organization()['id'],
                                    tier='meta_only', title='Elsewhere'))
    url = '/organization/{}/dashboard'.format(org['name'])
    post = url + '/contribute'
    admin = _browser(app, people['admin'])
    admin.get(url)

    # No CSRF token: refused before the view runs.
    refused = admin.post(post, {'only': first['id'], 'consent': 'yes'},
                         token=False)
    assert refused.status_code in (400, 403)
    assert _contributed(first['id']) is False

    # No consent: nothing changes.
    response = admin.post(post, {'only': first['id']})
    assert response.status_code == 302
    assert response.headers['Location'].endswith('#panel-contribution')
    assert _contributed(first['id']) is False
    assert 'Nothing was contributed' in admin.get(url).get_data(
        as_text=True)

    # One row's button, with consent: saved as the user, audited.
    response = admin.post(post, {'only': first['id'], 'consent': 'yes',
                                 'package_id': second['id']})
    assert response.status_code == 302
    assert _contributed(first['id']) is True
    assert _contributed(second['id']) is False  # only the row's dataset
    detail, = _audit(first['id'])
    assert detail['consent'] is True and detail['via'] == 'org_dashboard'
    assert 'Contributed to the Evidence Warehouse: &#34;First&#34;' in \
        admin.get(url).get_data(as_text=True).replace('&quot;', '&#34;')
    governance = admin.get('/dataset/{}/governance'.format(first['name']))
    assert 'data-testid="audit-via-dashboard"' in governance.get_data(
        as_text=True)

    # Contribute selected: the already-contributed one is skipped, another
    # organization's dataset refused.
    response = admin.post(post, {'package_id': [first['id'], second['id'],
                                                elsewhere['id']],
                                 'consent': 'yes'})
    assert response.status_code == 302
    assert _contributed(second['id']) is True
    assert _contributed(elsewhere['id']) is False
    assert len(_audit(first['id'])) == 1
    text = admin.get(url).get_data(as_text=True).replace('&quot;', '&#34;')
    assert 'Already contributed: &#34;First&#34;' in text
    assert 'Not a dataset of this organization' in text

    # More than the cap at once is refused.
    many = {'package_id': ['x{}'.format(i) for i in range(26)],
            'consent': 'yes'}
    admin.post(post, many)
    assert 'Choose at most 25' in admin.get(url).get_data(as_text=True)


def test_contribute_needs_a_contributor_role(app, people):
    org = people['org']
    dataset = _valid(make_dataset(org['id'], tier='meta_only'))
    url = '/organization/{}/dashboard'.format(org['name'])
    for role in ('viewer', 'outsider'):
        browser = _browser(app, people[role])
        _token_from_meta(browser, '/organization/{}'.format(org['name']))
        response = browser.post(url + '/contribute',
                                {'only': dataset['id'], 'consent': 'yes'})
        assert response.status_code == 403, role
    assert _contributed(dataset['id']) is False
    editor = _browser(app, people['editor'])
    editor.get(url)
    editor.post(url + '/contribute', {'only': dataset['id'],
                                      'consent': 'yes'})
    assert _contributed(dataset['id']) is True


def test_dashboard_csv_has_the_contribution_columns(app, people):
    org = people['org']
    _valid(make_dataset(org['id'], tier='meta_only'))
    response = app.get('/organization/{}/dashboard.csv'.format(org['name']),
                       extra_environ=environ(people['viewer']))
    rows = list(csv.DictReader(io.StringIO(response.get_data(as_text=True))))
    assert rows[0]['contributed'] == 'false'
    assert rows[0]['embargo_until'] == ''
    assert rows[0]['warehouse_state'] == 'not_contributed'
