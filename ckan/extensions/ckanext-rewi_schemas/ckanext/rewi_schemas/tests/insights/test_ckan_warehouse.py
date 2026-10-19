# encoding: utf-8
# ruff: noqa: F811 - pytest fixtures imported from the warehouse tests
"""End to end, inside CKAN with a real Warehouse: a Camtrap DP dataset is
validated and promoted (component warehouse), the marts are refreshed by
the job, and the insights actions and pages report it with the tier and
5/3 rules applied (R15, R23, R24, R25)."""
import pytest

pytest.importorskip('ckan')

from ckanext.rewi_schemas.tests.warehouse.conftest import role_url  # noqa: E402
from ckanext.rewi_schemas.tests.warehouse.test_ckan import (  # noqa: E402,F401
    camtrap_dataset, ckan_db, no_redis, people, validate)
from ckanext.rewi_schemas.tests.warehouse import helpers as wh  # noqa: E402

PLUGINS = ('rewi_insights rewi_warehouse rewi_access rewi_schemas '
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
        pytest.mark.ckan_config('rewi.warehouse.gbif_enabled', 'false'),
        pytest.mark.ckan_config('rewi.insights.cache_seconds', '0'),
        pytest.mark.usefixtures('with_plugins', 'ckan_db', 'warehouse',
                                'no_redis'),
    ]
    for role in ('owner', 'loader', 'mart', 'dossier'):
        if role_url(role):
            markers.append(pytest.mark.ckan_config(
                'rewi.warehouse.{}_url'.format(role), role_url(role)))
    return markers


pytestmark = _markers()


def call(action, user=None, **data_dict):
    from ckan.tests import helpers as ckan_helpers
    context = {'user': user['name'] if user else '', 'ignore_auth': False}
    return ckan_helpers.call_action(action, context, **data_dict)


@pytest.fixture
def loaded(camtrap_dataset, boundaries, warehouse):
    """One public Camtrap DP dataset in Texas, promoted, marts refreshed."""
    from ckanext.rewi_schemas.insights import jobs
    wh.add_facility(warehouse['loader'], 'SOL-TX-0042', -100.44, 31.453)
    dataset = camtrap_dataset()
    validate(dataset['id'])
    result = jobs.refresh_marts()
    assert result['views'][-1] == 'mart.sim_training_set'
    return dataset


def test_public_stats_and_coverage_from_the_marts(loaded):
    stats = call('rewi_stats_public')
    assert stats['available'] is True
    assert stats['datasets'] == 1
    assert stats['datasets_by_tier'] == {'public': 1}
    assert stats['species'] >= 1
    assert stats['trap_days'] > 0
    assert stats['states'] == 1
    assert stats['thresholds']['min_studies'] == 5
    assert stats['refreshed_at']

    coverage = call('rewi_stats_coverage')
    assert coverage['rewi']['available'] is True
    texas = next(f for f in coverage['features'] if f['id'] == '48')
    assert texas['properties']['n_datasets'] == 1
    assert texas['properties']['n_deployments'] > 0
    assert texas['properties']['n_facilities'] == 1
    assert 'camtrap_dp_1_0_2' in coverage['rewi']['dimensions'][
        'package_type']
    solar = call('rewi_stats_coverage', technology='solar_pv')
    assert next(f for f in solar['features'] if f['id'] == '48'
                )['properties']['n_datasets'] == 1


def test_one_study_stays_suppressed_for_logged_in_users(loaded, people):
    summary = call('rewi_stats_registered', user=people['outsider'])
    assert summary['available'] is True
    assert summary['states'] == [] and summary['details'] == []
    texas = next(f for f in summary['map']['features'] if f['id'] == '48')
    assert texas['properties'] == {
        'state_fips': '48', 'stusps': 'TX', 'state': 'Texas',
        'released': False, 'label': 'Fewer than 5 studies from 3 owners'}
    species = call('rewi_stats_registered', user=people['outsider'],
                   view='species_by_region')
    assert species['rows'] == []


def test_org_dashboard_shows_the_load(loaded, people, app):
    board = call('rewi_org_dashboard', user=people['member'],
                 org_id=people['org']['id'])
    panel = board['warehouse']
    assert panel['available'] is True
    assert panel['by_status'] == {'succeeded': 1}
    assert panel['row_totals']['camtrap.observation'] == 6
    response = app.get('/organization/{}/dashboard.csv'.format(
        people['org']['name']),
        extra_environ={'REMOTE_USER': people['member']['name']})
    lines = response.get_data(as_text=True).splitlines()
    assert len(lines) == 2 and ',succeeded,' in lines[1]
    page = app.get('/organization/{}/dashboard'.format(people['org']['name']),
                   extra_environ={'REMOTE_USER': people['member']['name']})
    assert 'data-testid="warehouse-loads"' in page.get_data(as_text=True)
