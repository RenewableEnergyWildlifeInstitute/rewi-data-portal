# encoding: utf-8
"""The configuration and schema contract of component access, checked as
plain files (no CKAN needed): 20-access.ini sets every key architecture.md
section 6 requires, licenses.json carries the REWI licence, and the dataset
schema names exactly the validators rewi_access provides."""
import configparser
import json
import os

import pytest

from . import schema_fixture

HERE = os.path.dirname(os.path.abspath(__file__))
EXT_ROOT = os.path.dirname(os.path.dirname(HERE))
REPO_CKAN = os.path.abspath(os.path.join(EXT_ROOT, '..', '..', '..', '..'))
INI = os.path.join(REPO_CKAN, 'config', 'ckan.ini.d', '20-access.ini')
LICENSES = os.path.join(REPO_CKAN, 'config', 'licenses.json')

#: architecture.md 6.3, 6.4 (E6, E9, E11, E12), R17; build-plan spec.
REQUIRED = {
    'ckan.auth.create_user_via_web': 'true',
    'ckan.auth.create_user_via_api': 'false',
    'ckan.auth.create_unowned_dataset': 'false',
    'ckan.auth.create_dataset_if_not_in_organization': 'false',
    'ckan.auth.anon_create_dataset': 'false',
    'ckan.auth.user_create_organizations': 'false',
    'ckan.auth.user_delete_organizations': 'false',
    'ckan.auth.user_create_groups': 'false',
    'ckan.auth.roles_that_cascade_to_sub_groups': '',
    'ckan.auth.allow_dataset_collaborators': 'false',
    'ckan.auth.public_activity_stream_detail': 'false',
    'ckan.auth.reveal_private_datasets': 'false',
    'ckan.auth.public_user_details': 'false',
    'ckan.csrf_protection.ignore_extensions': 'false',
    'ckan.datastore.sqlsearch.enabled': 'false',
    'licenses_group_url': 'file:///srv/app/config/licenses.json',
    'ckan.recaptcha.publickey': '%(CKAN_RECAPTCHA_PUBLICKEY)s',
    'ckan.recaptcha.privatekey': '%(CKAN_RECAPTCHA_PRIVATEKEY)s',
    'rewi.access.default_grant_days': '90',
    'rewi.access.max_grant_days': '365',
    'rewi.governance.allow_activity_purge': 'false',
    'rewi.access.public_license_id': 'cc-by-sa',
    'rewi.access.public_license_ids': 'cc-by-sa',
    'rewi.access.meta_only_license_id': 'rewi-restricted-grant',
    'rewi.access.private_license_id': 'rewi-hidden',
}


@pytest.fixture(scope='module')
def ini():
    if not os.path.exists(INI):
        pytest.skip('not running from the monorepo')
    parser = configparser.ConfigParser(interpolation=None)
    parser.optionxform = str
    parser.read(INI, encoding='utf-8')
    return dict(parser['app:main'])


@pytest.mark.parametrize('key,value', sorted(REQUIRED.items()))
def test_ini_sets(ini, key, value):
    assert ini.get(key) == value, key


def test_ini_defaults_match_the_plugin(ini):
    from ckanext.rewi_schemas.access import config as cfg
    for key, default in cfg.DEFAULTS.items():
        if key in ini and ini[key] != '':
            assert str(ini[key]).lower() == str(default).lower(), key


@pytest.fixture(scope='module')
def licenses():
    if not os.path.exists(LICENSES):
        pytest.skip('not running from the monorepo')
    with open(LICENSES, encoding='utf-8') as fh:
        return json.load(fh)


def test_licences(licenses):
    assert isinstance(licenses, list)
    ids = [lic['id'] for lic in licenses]
    assert len(ids) == len(set(ids))
    # CKAN's default list is kept (papers, harvested records), and the REWI
    # tier licences are added
    for expected in ('cc-by', 'cc-zero', 'cc-by-sa', 'odc-by', 'notspecified',
                     'other-closed', 'rewi-restricted-grant', 'rewi-hidden'):
        assert expected in ids
    for lic in licenses:
        assert lic.get('title') and lic.get('status') == 'active', lic['id']
    cc0 = next(lic for lic in licenses if lic['id'] == 'cc-zero')
    assert cc0['url'] == 'https://creativecommons.org/publicdomain/zero/1.0/'
    assert 'CC0' in cc0['title']
    restricted = next(lic for lic in licenses
                      if lic['id'] == 'rewi-restricted-grant')
    assert restricted['title'] == 'Owner-managed – files shared by owner grant'
    assert restricted['od_conformance'] == 'not reviewed'
    hidden = next(lic for lic in licenses if lic['id'] == 'rewi-hidden')
    # Client decision 2026-12-14: the title says REWI's operators can reach
    # the files, so "hidden" is not read as a lock against REWI.
    assert hidden['title'] == ('Private – files kept within the organization '
                               '(portal operators can access them)')
    by_sa = next(lic for lic in licenses if lic['id'] == 'cc-by-sa')
    assert by_sa['url'] == 'https://creativecommons.org/licenses/by-sa/4.0/'
    assert 'CC BY-SA 4.0' in by_sa['title']


@pytest.fixture(scope='module')
def schema():
    return schema_fixture.load(schema_fixture.DATASET_SCHEMA)


class TestDatasetSchema(object):

    def _field(self, schema, name):
        return next(f for f in schema['dataset_fields']
                    if f['field_name'] == name)

    def test_access_validators_are_wired(self, schema):
        tier = self._field(schema, 'rewi_access_tier')
        assert tier['default'] == 'meta_only'
        names = tier['validators'].split()
        assert names.index('rewi_tier_to_private') < \
            names.index('rewi_tier_license')
        assert 'rewi_aggregate_default' in self._field(
            schema, 'rewi_allow_aggregate_use')['validators']
        precision = self._field(schema, 'rewi_location_precision')
        assert precision['default'] == 'county'
        assert 'rewi_generalize_spatial' in precision['validators']
        url = next(f for f in schema['resource_fields']
                   if f['field_name'] == 'url')
        assert 'rewi_require_upload_for_restricted' in url['validators']

    def test_contribution_field(self, schema):
        """Client decision 2026-12-14: one checkbox for every tier, ticked
        and locked for Public data and facility registers
        (packages/assets/js/rewi-packages.js reads these attributes)."""
        field = self._field(schema, 'rewi_allow_aggregate_use')
        assert field['label'] == 'Contribute to the Evidence Warehouse'
        attrs = field['form_attrs']
        assert 'data-rewi-show-for-tier' not in attrs
        assert 'data-rewi-contribution' in attrs
        assert attrs['data-rewi-forced-for-tier'] == 'public'
        assert attrs['data-rewi-forced-for-type'] == 'rewi_facility_v1'

    def test_no_visibility_field(self, schema):
        """The tier decides ``private`` (E1); the form must not offer it."""
        names = {f['field_name'] for f in schema['dataset_fields']}
        assert 'private' not in names

    def test_every_access_validator_is_provided(self):
        pytest.importorskip('ckan')
        from ckanext.rewi_schemas.access import validators
        provided = set(validators.get_validators())
        assert schema_fixture.ACCESS_VALIDATORS <= provided
        used = schema_fixture.validator_names(
            schema_fixture.load(schema_fixture.DATASET_SCHEMA))
        used |= schema_fixture.validator_names(
            schema_fixture.load(schema_fixture.PRESETS))
        assert schema_fixture.ACCESS_VALIDATORS <= used


def test_config_helpers_without_ckan_config():
    from ckanext.rewi_schemas.access import config as cfg
    assert cfg.default_grant_days() == 90
    assert cfg.max_grant_days() == 365
    assert cfg.public_license_id() == 'cc-by-sa'
    assert cfg.public_license_ids() == ['cc-by-sa']
    assert cfg.tier_licenses() == ['cc-by-sa', 'rewi-restricted-grant',
                                   'rewi-hidden']
    # Client decision 2026-12-14: forced for Public, the owner's choice for
    # Restricted Access and Private; forced for facility registers.
    assert [cfg.aggregate_use_for(t, True) for t in cfg.TIERS] == [
        True, True, True]
    assert [cfg.aggregate_use_for(t, False) for t in cfg.TIERS] == [
        True, False, False]
    assert [cfg.aggregate_use_for(t, 'false', 'rewi_facility_v1')
            for t in cfg.TIERS] == [True, True, True]
    assert cfg.aggregate_use_for('private', 'on') is True
    assert cfg.aggregate_use_forced('public') is True
    assert cfg.aggregate_use_forced('meta_only', 'camtrap_dp_1_0_2') is False
    assert cfg.allow_activity_purge() is False
    assert cfg.TIERS == ('public', 'meta_only', 'private')
    assert cfg.DEFAULT_TIER == 'meta_only'
    assert cfg.ROLE_LABELS == {'admin': 'Administrator',
                               'editor': 'Data Manager',
                               'member': 'Viewer'}


def test_search_extra_fields_never_allow_locations(monkeypatch):
    from ckanext.rewi_schemas.access import config as cfg
    monkeypatch.setitem(cfg.DEFAULTS, 'rewi.access.search_extra_fields',
                        'res_url my_field data_dict rewi_spatial_exact '
                        'validated_data_dict')
    monkeypatch.setattr(cfg, '_get', lambda key: cfg.DEFAULTS[key])
    assert cfg.search_extra_fields() == {'my_field'}


class TestStudyAreaTiles(object):
    """The optional tile basemap (rewi.study_area.tiles_url)."""

    OSM = 'https://tile.openstreetmap.org/{z}/{x}/{y}.png'

    def _tiles(self, monkeypatch, **values):
        from ckanext.rewi_schemas.access import config as cfg
        settings = dict(cfg.DEFAULTS)
        settings.update({'rewi.study_area.' + k: v for k, v in values.items()})
        monkeypatch.setattr(cfg, '_get', lambda key: settings[key])
        monkeypatch.setattr(cfg, '_tiles_url', lambda: str(
            settings['rewi.study_area.tiles_url'] or '').strip())
        return cfg.study_area_tiles()

    def test_openstreetmap_by_default(self, monkeypatch):
        assert self._tiles(monkeypatch)['url'] == self.OSM

    def test_empty_turns_it_off(self, monkeypatch):
        assert self._tiles(monkeypatch, tiles_url='') is None

    def test_osm(self, monkeypatch):
        tiles = self._tiles(monkeypatch, tiles_url=self.OSM)
        assert tiles['url'] == self.OSM
        assert tiles['maxZoom'] == 9
        assert 'OpenStreetMap' in tiles['attribution']

    @pytest.mark.parametrize('zoom,expected', [(18, 9), (6, 6), (0, 1),
                                               ('x', 9)])
    def test_zoom_never_above_nine(self, monkeypatch, zoom, expected):
        tiles = self._tiles(monkeypatch, tiles_url=self.OSM,
                            tiles_max_zoom=zoom)
        assert tiles['maxZoom'] == expected

    @pytest.mark.parametrize('url', [
        'http://tile.openstreetmap.org/{z}/{x}/{y}.png',
        'https://tile.openstreetmap.org/tiles.png',
        'javascript:alert(1)//{z}{x}{y}',
    ])
    def test_bad_urls_switch_tiles_off(self, monkeypatch, url):
        assert self._tiles(monkeypatch, tiles_url=url) is None


def test_contribution_change_is_labelled_on_governance():
    """The audit key keeps its name; the Governance tab says what it is
    now called (client decision 2026-12-14)."""
    from ckanext.rewi_schemas.access import governance
    assert governance.AUDIT_TITLES['dataset.aggregate_use_change'] == \
        'Contribution changed'
