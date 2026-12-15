# encoding: utf-8
"""Plain-Python tests of the insights component: SQL templating, settings,
the cache, GeoJSON building, the dashboard summaries and the CSV export.
No database, no CKAN application (modules that import CKAN's toolkit are
skipped where CKAN is not installed)."""
import datetime
import decimal
import json
import os
import re

import pytest

from ckanext.rewi_schemas.insights import config as cfg
from ckanext.rewi_schemas.insights import geo, marts

EXT_DIR = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
REPO_INI = os.path.join(EXT_DIR, '..', '..', '..', '..', 'config',
                        'ckan.ini.d', '70-insights.ini')

EXPECTED_VIEWS = [
    'mart.deployment_base', 'mart.detection_base', 'mart.package_effort',
    'mart.project_effort', 'mart.coverage_state', 'mart.coverage_hex50k',
    'mart.public_stats', 'mart.state_summary_registered',
    'mart.species_by_region_registered', 'mart.sim_training_set']


# -- SQL templates ------------------------------------------------------------------

def test_templates_declare_the_marts_in_dependency_order():
    files = marts.load_templates()
    assert [f.name for f in files] == sorted(f.name for f in files)
    assert marts.view_order(files) == EXPECTED_VIEWS
    for f in files:
        for view in f.views:
            # Each file drops (CASCADE) and recreates its own objects, which
            # is what makes applying the set twice harmless.
            assert re.search(r'DROP MATERIALIZED VIEW IF EXISTS {} CASCADE;'
                             .format(re.escape(view)), f.sql), view
            assert 'CREATE MATERIALIZED VIEW {} AS'.format(view) in f.sql
            assert re.search(r'CREATE UNIQUE INDEX \w+\s+ON {} \('
                             .format(re.escape(view)), f.sql), view


def test_render_fills_thresholds_and_hash():
    settings = cfg.Settings(min_studies=7, min_owners=4)
    rendered = {f.name: f.sql for f in marts.render(settings)}
    assert '{{' not in ''.join(rendered.values())
    state = rendered['080_state_summary_registered.sql']
    assert 'HAVING count(DISTINCT study_id) >= 7' in state
    assert 'count(DISTINCT owner_org_id) >= 4' in state
    species = rendered['090_species_by_region_registered.sql']
    assert 'count(DISTINCT r.study_id) >= 7' in species
    expected = marts.template_hash(marts.load_templates(), settings)
    assert "VALUES ('{}', 7, 4)".format(expected) in \
        rendered['000_build_info.sql']


def test_hash_changes_with_thresholds_and_sql():
    files = marts.load_templates()
    base = marts.template_hash(files, cfg.Settings())
    assert base == marts.template_hash(files, cfg.Settings())
    assert base != marts.template_hash(files, cfg.Settings(min_studies=6))
    changed = list(files)
    changed[0] = marts.MartFile(name=files[0].name, sql=files[0].sql + ' ',
                                views=files[0].views)
    assert base != marts.template_hash(changed, cfg.Settings())


@pytest.mark.parametrize('value', [0, -1, '5', 2.5, True, None])
def test_bad_thresholds_never_reach_the_sql(value):
    settings = cfg.Settings(min_studies=value)
    with pytest.raises(marts.MartTemplateError):
        marts.render(settings)


def test_unknown_placeholder_is_an_error():
    with pytest.raises(marts.MartTemplateError):
        marts.render_sql('SELECT {{nope}}', {'min_studies': '5'}, 'x.sql')


def test_load_templates_reads_headers_strictly(tmp_path):
    (tmp_path / '001_x.sql').write_text('-- rewi-mart: mart.ok_1\nSELECT 1;')
    # A header that does not match the strict pattern is not a view name,
    # so nothing odd is ever interpolated into REFRESH statements.
    (tmp_path / '002_y.sql').write_text('-- rewi-mart: mart.bad;drop\n')
    (tmp_path / 'notes.txt').write_text('-- rewi-mart: mart.ignored\n')
    assert marts.view_order(marts.load_templates(str(tmp_path))) == [
        'mart.ok_1']
    empty = tmp_path / 'empty'
    empty.mkdir()
    with pytest.raises(marts.MartTemplateError):
        marts.load_templates(str(empty))


def test_sim_training_set_is_revoked_from_web_and_apps():
    sql = {f.name: f.sql for f in marts.load_templates()}[
        '100_sim_training_set.sql']
    assert 'REVOKE ALL ON mart.sim_training_set FROM PUBLIC, wh_mart, ' \
        'wh_app;' in sql
    assert 'GRANT SELECT ON mart.sim_training_set TO wh_trainer;' in sql


# -- settings ------------------------------------------------------------------------

def test_settings_defaults_and_bad_values():
    assert cfg.settings({}) == cfg.Settings()
    assert cfg.settings({'rewi.insights.min_studies': '0',
                         'rewi.insights.min_owners': 'three'}) == \
        cfg.Settings()
    custom = cfg.settings({'rewi.insights.min_studies': '8',
                           'rewi.insights.cache_seconds': '0'})
    assert (custom.min_studies, custom.cache_seconds) == (8, 0)
    assert cfg.Settings().suppressed_label == \
        'Fewer than 5 studies from 3 owners'


def test_ini_fragment_matches_the_defaults():
    import configparser
    if not os.path.exists(REPO_INI):
        pytest.skip('not running from the monorepo')
    parser = configparser.ConfigParser(interpolation=None)
    parser.read(REPO_INI)
    section = parser['app:main']
    for key, default in cfg.DEFAULTS.items():
        assert int(section[key]) == default, key


# -- cache -------------------------------------------------------------------------

class FakeRedis:
    def __init__(self):
        self.data = {}

    def get(self, key):
        return self.data.get(key)

    def setex(self, key, ttl, value):
        self.data[key] = value

    def incr(self, key):
        self.data[key] = str(int(self.data.get(key) or 0) + 1)


def test_cache_key_is_stable():
    from ckanext.rewi_schemas.insights import cache
    a = cache.cache_key('x', {'b': 1, 'a': None}, 3, 'site')
    assert a == cache.cache_key('x', {'a': '', 'b': '1'}, 3, 'site')
    assert a != cache.cache_key('x', {'a': '', 'b': '1'}, 4, 'site')
    assert a.startswith('rewi:insights:site:3:x:')


def test_cache_hit_miss_and_generation(monkeypatch):
    from ckanext.rewi_schemas.insights import cache
    fake = FakeRedis()
    monkeypatch.setattr(cache, '_redis', lambda: fake)
    monkeypatch.setattr(cache, '_site_id', lambda: 'site')
    calls = []

    def compute():
        calls.append(1)
        return {'n': decimal.Decimal('2'), 'at': datetime.date(2026, 1, 2)}

    assert cache.cached('a', {}, compute, ttl=60) == {'n': 2,
                                                      'at': '2026-01-02'}
    assert cache.cached('a', {}, compute, ttl=60) == {'n': 2,
                                                      'at': '2026-01-02'}
    assert len(calls) == 1
    assert cache.invalidate()
    cache.cached('a', {}, compute, ttl=60)
    assert len(calls) == 2
    # Results that say "not available" are not kept.
    cache.cached('b', {}, lambda: {'available': False}, ttl=60,
                 cacheable=lambda v: v.get('available', True))
    cache.cached('b', {}, lambda: calls.append(1) or {'available': False},
                 ttl=60, cacheable=lambda v: v.get('available', True))
    assert len(calls) == 3


def test_cache_survives_redis_failure(monkeypatch):
    from ckanext.rewi_schemas.insights import cache

    def broken():
        raise ConnectionError('down')
    monkeypatch.setattr(cache, '_redis', broken)
    assert cache.cached('a', {}, lambda: {'x': 1}, ttl=60) == {'x': 1}
    assert cache.invalidate() is False


# -- GeoJSON -----------------------------------------------------------------------

def test_bundled_states():
    shapes = geo.states()
    assert len(shapes) == 52
    assert shapes['48']['stusps'] == 'TX'
    assert all(s['geometry']['type'] in ('Polygon', 'MultiPolygon')
               for s in shapes.values())


def test_state_features_join_rows_and_fill_the_rest():
    features = geo.state_features(
        [{'state_fips': '48', 'n_datasets': 3, 'geom': 'x'}],
        empty={'n_datasets': 0})
    assert len(features) == 52
    tx = next(f for f in features if f['id'] == '48')
    assert tx['properties']['n_datasets'] == 3
    assert tx['properties']['state'] == 'Texas'
    assert 'geom' not in tx['properties']
    wy = next(f for f in features if f['id'] == '56')
    assert wy['properties']['n_datasets'] == 0
    bare = geo.state_features([{'state_fips': '48'}], include_all=False,
                              geometry=False)
    assert len(bare) == 1 and bare[0]['geometry'] is None
    collection = geo.feature_collection(features, {'available': True})
    assert collection['type'] == 'FeatureCollection'
    assert collection['rewi'] == {'available': True}


def test_hex_features_parse_geojson():
    feature = geo.hex_features([{
        'hex_i': 1, 'hex_j': -2, 'n_datasets': 1,
        'geom': json.dumps({'type': 'Polygon', 'coordinates': []})}])[0]
    assert feature['id'] == '1:-2'
    assert feature['geometry']['type'] == 'Polygon'
    assert 'geom' not in feature['properties']


# -- dashboard summaries (need CKAN's toolkit) ----------------------------------------

@pytest.fixture
def dashboard():
    pytest.importorskip('ckan')
    from ckanext.rewi_schemas.insights import dashboard
    return dashboard


def _search_result():
    return {
        'count': 3,
        'search_facets': {'rewi_access_tier': {'items': [
            {'name': 'public', 'count': 1}, {'name': 'meta_only',
                                              'count': 2}]}},
        'results': [
            {'id': 'a', 'name': 'a', 'title': 'A', 'rewi_access_tier':
             'public', 'rewi_package_type': 'camtrap_dp_1_0_2',
             'rewi_package_validation_status': 'success',
             'resources': [{'id': 'r1', 'validation_status': 'success'}]},
            {'id': 'b', 'name': 'b', 'title': '=HYPERLINK("x")',
             'rewi_access_tier': 'meta_only',
             'rewi_package_type': 'camtrap_dp_1_0_2',
             'rewi_allow_aggregate_use': 'false',
             'rewi_package_validation_status': 'failure',
             'resources': [{'id': 'r2', 'name': 'obs',
                            'validation_status': 'failure'}]},
            {'id': 'c', 'name': 'c', 'rewi_access_tier': 'meta_only',
             'rewi_allow_aggregate_use': True, 'resources': []},
        ]}


def test_summarise_datasets(dashboard):
    summary = dashboard.summarise_datasets(_search_result())
    assert summary['count'] == 3 and not summary['truncated']
    assert summary['by_tier'] == {'public': 1, 'meta_only': 2}
    assert summary['by_type'] == {'camtrap_dp_1_0_2': 2, 'unknown': 1}
    assert summary['by_resource_validation'] == {'success': 1, 'failure': 1}
    assert [f['id'] for f in summary['failing']] == ['b']
    assert summary['failing'][0]['failing_resources'][0]['id'] == 'r2'
    assert 'nudge' not in summary
    items = {i['id']: i for i in summary['items']}
    assert items['a']['allow_aggregate_use'] is True
    assert items['b']['allow_aggregate_use'] is False
    assert items['c']['allow_aggregate_use'] is True


def test_csv_export_joins_panels_and_is_injection_safe(dashboard):
    summary = dashboard.summarise_datasets(_search_result())
    summary['items'][0]['warehouse_state'] = 'loaded'
    board = {'datasets': summary,
             'warehouse': {'available': True,
                           'loads': [{'package_id': 'a',
                                      'status': 'succeeded',
                                      'current_loaded_at': '2026-10-01'}],
                           'rows_by_package': {'a': {
                               'camtrap.deployment': 2,
                               'camtrap.observation': 5,
                               'unvalidated_files': 1}},
                           'unresolved_by_package': {'a': 2}},
             'page_views': {'by_package': {'a': {'total': 9,
                                                 'last_30_days': 4}}}}
    rows = dashboard.csv_rows(board, lambda name: 'https://x/dataset/' + name)
    assert rows[0]['warehouse_rows'] == 7
    assert rows[0]['unresolved_facility_keys'] == 2
    assert rows[0]['page_views_total'] == 9
    assert rows[1]['warehouse_status'] == 'not_loaded'
    assert (rows[0]['contributed'], rows[0]['warehouse_state']) == (
        'true', 'loaded')
    assert (rows[1]['contributed'], rows[1]['embargo_until']) == ('false', '')
    text = dashboard.to_csv(rows)
    lines = text.splitlines()
    assert lines[0].split(',') == list(dashboard.CSV_COLUMNS)
    assert len(lines) == 4
    assert '\'=HYPERLINK' in text and ',=HYPERLINK' not in text


TODAY = datetime.date(2026, 12, 15)


def _pkg(tier='meta_only', contributed=False, embargo=None,
         status='success', package_type='camtrap_dp_1_0_2', harvested=False):
    pkg = {'id': 'p', 'name': 'p', 'type': 'dataset', 'state': 'active',
           'rewi_access_tier': tier, 'rewi_package_type': package_type,
           'rewi_allow_aggregate_use': contributed,
           'rewi_package_validation_status': status}
    if embargo:
        pkg['rewi_embargo_until'] = embargo
    if harvested:
        pkg['rewi_harvest_source'] = 'https://example.org/dcat'
    return pkg


@pytest.mark.parametrize('pkg,load,expected', [
    # tier x contribution: Public is always contributed.
    (_pkg('public'), {'current_load_id': 7}, ('loaded', None)),
    (_pkg('public', status='failure'), {'current_load_id': 7},
     ('loaded', None)),  # a failed re-validation keeps the last good load
    (_pkg('meta_only'), None, ('not_contributed_valid', None)),
    (_pkg('private'), None, ('not_contributed_valid', None)),
    (_pkg('meta_only', status='failure'), None,
     ('not_contributed_other', None)),
    (_pkg('private', status='pending'), None,
     ('not_contributed_other', None)),
    (_pkg('meta_only', True), {'current_load_id': 3}, ('loaded', None)),
    (_pkg('private', True), {'current_load_id': 3}, ('loaded', None)),
    # facility registers are always contributed
    (_pkg('meta_only', package_type='rewi_facility_v1'), None,
     ('waiting', 'queued')),
    # embargo: today < until is embargoed; the day itself is released
    (_pkg('meta_only', True, embargo='2026-12-16'), None,
     ('waiting', 'embargoed')),
    (_pkg('public', embargo='2031-12-31'), {'current_load_id': 1},
     ('waiting', 'embargoed')),
    (_pkg('meta_only', True, embargo='2026-12-15'), None,
     ('waiting', 'queued')),
    (_pkg('meta_only', True, embargo='2026-12-14'), {'current_load_id': 2},
     ('loaded', None)),
    (_pkg('meta_only', embargo='2031-12-31'), None,
     ('not_contributed_valid', None)),
    # validation
    (_pkg('meta_only', True, status='failure'), None,
     ('waiting', 'validation_failed')),
    (_pkg('meta_only', True, status='error'), None,
     ('waiting', 'validation_failed')),
    (_pkg('meta_only', True, status='running'), None,
     ('waiting', 'validation_pending')),
    (_pkg('meta_only', True, status=None), None,
     ('waiting', 'validation_pending')),
    # the load itself
    (_pkg('meta_only', True), {'status': 'running'}, ('waiting', 'loading')),
    (_pkg('meta_only', True), {'status': 'failed'},
     ('waiting', 'load_failed')),
    (_pkg('meta_only', True), {'status': 'refused'},
     ('waiting', 'load_failed')),
    (_pkg('meta_only', True), {'status': 'withdrawn'},
     ('waiting', 'queued')),
    # harvested records and unvalidated files are never loaded
    (_pkg('public', harvested=True, package_type='unvalidated'), None,
     ('not_warehoused', None)),
    (_pkg('public', package_type='unvalidated'), None,
     ('not_warehoused', None)),
    (_pkg('meta_only', harvested=True), None, ('not_warehoused', None)),
])
def test_contribution_state(dashboard, pkg, load, expected):
    state = dashboard.contribution_state(pkg, load, TODAY)
    assert (state['state'], state['reason']) == expected


def test_warehouse_state_for_the_csv(dashboard):
    assert dashboard.warehouse_state(
        {'state': 'waiting', 'reason': 'embargoed'}) == 'embargoed'
    assert dashboard.warehouse_state(
        {'state': 'not_contributed_valid', 'reason': None}) == \
        'not_contributed'
    assert dashboard.warehouse_state(
        {'state': 'loaded', 'reason': None}) == 'loaded'


@pytest.mark.parametrize('row,expected', [
    ({'status': 'succeeded', 'current_load_id': 1, 'in_warehouse': True,
      'contributed': True}, 'succeeded'),
    ({'status': None, 'contributed': False, 'in_warehouse': False},
     'not_contributed'),
    ({'status': 'withdrawn', 'contributed': False, 'in_warehouse': False},
     'withdrawn'),
    ({'status': 'withdrawn', 'contributed': True, 'in_warehouse': False,
      'embargo_until': '2031-12-31'}, 'embargoed'),
    ({'status': None, 'contributed': True, 'in_warehouse': False,
      'embargo_until': '2026-12-15'}, 'not_loaded'),
    ({'status': None, 'contributed': True, 'package_type': 'unvalidated'},
     'unvalidated'),
    # a row cached before the new columns existed
    ({'status': 'succeeded', 'current_load_id': 1}, 'succeeded'),
])
def test_load_display(dashboard, row, expected):
    assert dashboard.load_display(row, TODAY) == expected


def test_contribution_panel(dashboard, monkeypatch):
    from ckanext.rewi_schemas.access import config as access_cfg
    monkeypatch.setattr(access_cfg, 'embargo_reminder_days', lambda: 14)
    results = [
        dict(_pkg('public'), id='loaded', name='loaded'),
        dict(_pkg('meta_only'), id='nc', name='nc',
             rewi_package_validated_at='2026-12-01T10:00:00'),
        dict(_pkg('meta_only', True, embargo='2026-12-20'), id='soon',
             name='soon', rewi_embargo_reason='Paper under review'),
        dict(_pkg('meta_only', embargo='2031-12-31'), id='late',
             name='late'),
        dict(_pkg('meta_only', True, status='failure'), id='bad',
             name='bad'),
    ]
    search = {'count': len(results), 'results': results}
    datasets = dashboard.summarise_datasets(search)
    warehouse = {'available': True, 'loads': [
        {'package_id': 'loaded', 'status': 'succeeded', 'current_load_id': 1,
         'in_warehouse': True}]}
    panel = dashboard.contribution_panel({}, 'org', search, datasets,
                                         warehouse, 'member', TODAY)
    # "late" is under embargo but valid: it may be contributed now and
    # loads when the embargo ends.
    assert panel['counts'] == {'loaded': 1, 'not_contributed_valid': 2,
                               'waiting': 2, 'embargoed': 2}
    assert panel['exact'] and not panel['can_contribute']
    assert [d['id'] for d in panel['not_contributed']] == ['nc', 'late']
    assert panel['not_contributed'][0]['validated_at'] == '2026-12-01'
    assert {(d['id'], d['reason']) for d in panel['waiting']} == {
        ('soon', 'embargoed'), ('bad', 'validation_failed')}
    soon, late = panel['embargoes']
    assert (soon['id'], soon['days_left'], soon['ending_soon'],
            soon['will_load'], soon['reason']) == (
                'soon', 5, True, True, 'Paper under review')
    assert (late['id'], late['ending_soon'], late['will_load'],
            late['reason']) == ('late', False, False, None)
    states = {i['id']: i['warehouse_state'] for i in datasets['items']}
    assert states == {'loaded': 'loaded', 'nc': 'not_contributed',
                      'soon': 'embargoed', 'late': 'not_contributed',
                      'bad': 'validation_failed'}
    for role in ('admin', 'editor', 'sysadmin'):
        assert dashboard.contribution_panel(
            {}, 'org', search, datasets, warehouse, role,
            TODAY)['can_contribute']
    # Without the Warehouse, loaded and waiting are unknown.
    blind = dashboard.contribution_panel({}, 'org', search, datasets,
                                         {'available': False}, 'admin',
                                         TODAY)
    assert blind['counts']['loaded'] is None
    assert blind['counts']['waiting'] is None


def test_first_of_month(dashboard):
    today = datetime.date(2026, 10, 16)
    assert dashboard.first_of_month(today, 12) == datetime.date(2025, 11, 1)
    assert dashboard.first_of_month(today, 1) == datetime.date(2026, 10, 1)
    assert dashboard.first_of_month(datetime.date(2026, 1, 3), 2) == \
        datetime.date(2025, 12, 1)


# -- helpers and action parameters (need CKAN's toolkit) ------------------------------

def test_helpers_shape_data_for_templates():
    pytest.importorskip('ckan')
    from ckanext.rewi_schemas.insights import helpers
    assert helpers.rewi_insights_number(1234567) == '1,234,567'
    assert helpers.rewi_insights_number(None) == '—'
    assert helpers.rewi_insights_number(2.5, 1) == '2.5'
    rows = helpers.rewi_insights_counts({'public': 2, 'private': 5,
                                         'bad': 'x'})
    assert [r['key'] for r in rows] == ['private', 'public']
    monthly = helpers.rewi_insights_monthly([
        {'month': '2026-09', 'tier': 'private', 'n': 1},
        {'month': '2026-08', 'tier': 'public', 'n': 3},
        {'month': '2026-09', 'tier': 'meta_only', 'n': 2}])
    assert [v['month'] for v in monthly['values']] == [
        '2026-08', '2026-09', '2026-09']
    assert len(monthly['series']) == 3
    slugs = [p['slug'] for p in helpers.INSIGHT_PAGES]
    assert slugs == ['insights', 'coverage', 'explore']
    assert {p['access'] for p in helpers.INSIGHT_PAGES} == {'public',
                                                            'logged_in'}


def test_action_parameter_validation():
    pytest.importorskip('ckan')
    from ckan.plugins import toolkit
    from ckanext.rewi_schemas.insights import actions
    assert actions._token({}, 'technology') == 'all'
    assert actions._token({'technology': 'Solar_PV'}, 'technology') == \
        'solar_pv'
    with pytest.raises(toolkit.ValidationError):
        actions._token({'technology': "x' OR 1=1"}, 'technology')
    assert actions._year({}) == 0
    assert actions._year({'year': '2024'}) == 2024
    for bad in ('1800', 'soon'):
        with pytest.raises(toolkit.ValidationError):
            actions._year({'year': bad})
    with pytest.raises(toolkit.ValidationError):
        actions._choice({'level': 'county'}, 'level', actions.LEVELS,
                        'state')
    measures = actions._project_measures(
        {'n_datasets': 3, 'public_n_datasets': 1}, registered=False)
    assert measures['n_datasets'] == 1
    assert actions._project_measures(
        {'n_datasets': 3, 'public_n_datasets': 1},
        registered=True)['n_datasets'] == 3
    assert actions._project_measures(None, False)['state_fips'] == []
