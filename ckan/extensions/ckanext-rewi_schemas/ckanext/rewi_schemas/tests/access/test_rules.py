# encoding: utf-8
"""Tier validators (E1, E13, 6.6), side doors (E9-E11), flat organizations
(R28), the audit trail of dataset changes and activity re-labelling
(5.4, R12)."""
import json

import pytest

pytest.importorskip('ckan.tests.factories')

import sqlalchemy as sa  # noqa: E402

import ckan.model as model  # noqa: E402
import ckan.plugins.toolkit as tk  # noqa: E402
from ckan.tests import factories, helpers  # noqa: E402

from ckanext.rewi_schemas.access import audit  # noqa: E402
from ckanext.rewi_schemas.access import model as am  # noqa: E402

from .conftest import ckan_markers, ctx, dataset_data  # noqa: E402

pytestmark = ckan_markers()


@pytest.fixture
def org_admin():
    return factories.User()


@pytest.fixture
def org(org_admin):
    return factories.Organization(users=[
        {'name': org_admin['name'], 'capacity': 'admin'}])


def _create(user, org, tier, context=None, **kwargs):
    context = dict(ctx(user), **(context or {}))
    return helpers.call_action('package_create', context,
                               **dataset_data(org['id'], tier, **kwargs))


def _patch(user, package_id, **kwargs):
    """package_patch, then the stored dataset: ckanext-validation's chained
    package_patch drops the return value."""
    helpers.call_action('package_patch', ctx(user), id=package_id, **kwargs)
    return helpers.call_action('package_show', id=package_id)


def _harvest_context():
    """The context dcat.actions gives ckanext-harvest imports. Only such
    a call may set ``rewi_harvest_source`` (dcat/validators.py
    rewi_harvest_source_guard); a plain user setting it is refused, or it
    would be a way round the licence rule."""
    from ckanext.rewi_schemas.dcat.validators import HARVEST_CONTEXT_FLAG
    return {HARVEST_CONTEXT_FLAG: True}


class TestTierValidators(object):

    def test_private_flag_follows_tier(self, org_admin, org):
        for tier, private in (('public', False), ('meta_only', False),
                              ('private', True)):
            dataset = _create(org_admin, org, tier, private=not private)
            assert dataset['private'] is private, tier

    def test_licences(self, org_admin, org):
        """Client decision 2026-12-11: one licence per tier, set from it."""
        public = _create(org_admin, org, 'public')
        assert public['license_id'] == 'cc-by-sa'
        meta = _create(org_admin, org, 'meta_only')
        assert meta['license_id'] == 'rewi-restricted-grant'
        private = _create(org_admin, org, 'private')
        assert private['license_id'] == 'rewi-hidden'
        with pytest.raises(tk.ValidationError) as err:
            _create(org_admin, org, 'public', license_id='cc-nc')
        assert 'license_id' in err.value.error_dict
        message = ' '.join(err.value.error_dict['license_id'])
        assert 'CC BY-SA 4.0' in message

    def test_cc_by_and_cc0_are_no_longer_offered(self, org_admin, org):
        for license_id in ('cc-by', 'cc-zero'):
            with pytest.raises(tk.ValidationError) as err:
                _create(org_admin, org, 'public', license_id=license_id)
            assert 'license_id' in err.value.error_dict

    def test_other_tiers_take_their_licence_whatever_is_sent(self,
                                                             org_admin, org):
        meta = _create(org_admin, org, 'meta_only', license_id='cc-nc')
        assert meta['license_id'] == 'rewi-restricted-grant'
        private = _create(org_admin, org, 'private',
                          license_id='other-closed')
        assert private['license_id'] == 'rewi-hidden'

    def test_allowed_public_licences_are_configurable(self, org_admin, org,
                                                      ckan_config,
                                                      monkeypatch):
        monkeypatch.setitem(ckan_config, 'rewi.access.public_license_ids',
                            ['cc-by-sa', 'cc-zero'])
        public = _create(org_admin, org, 'public', license_id='cc-zero')
        assert public['license_id'] == 'cc-zero'

    def test_tier_change_moves_the_licence(self, org_admin, org):
        meta = _create(org_admin, org, 'meta_only')
        public = helpers.call_action('package_patch', ctx(org_admin),
                                     id=meta['id'],
                                     rewi_access_tier='public')
        shown = helpers.call_action('package_show', id=meta['id'])
        assert shown['license_id'] == 'cc-by-sa'
        assert public is None or public['license_id'] == 'cc-by-sa'
        helpers.call_action('package_patch', ctx(org_admin), id=meta['id'],
                            rewi_access_tier='private')
        assert helpers.call_action('package_show', id=meta['id'])[
            'license_id'] == 'rewi-hidden'

    def test_harvested_records_keep_their_licence(self, org_admin, org):
        harvested = _create(org_admin, org, 'public', license_id='cc-nc',
                            rewi_harvest_source='https://example.org/dcat',
                            context=_harvest_context())
        assert harvested['license_id'] == 'cc-nc'

    def test_users_cannot_claim_a_harvest_to_dodge_the_licence(self,
                                                               org_admin,
                                                               org):
        with pytest.raises(tk.ValidationError) as err:
            _create(org_admin, org, 'public', license_id='cc-nc',
                    rewi_harvest_source='https://example.org/dcat')
        assert 'rewi_harvest_source' in err.value.error_dict

    def test_aggregate_use(self, org_admin, org):
        """Client decision 2026-12-14: "Contribute to the Evidence
        Warehouse" is forced for Public data, the owner's choice (default
        off) for Restricted Access and Private data."""
        public = _create(org_admin, org, 'public',
                         rewi_allow_aggregate_use='false')
        assert public['rewi_allow_aggregate_use'] is True
        for tier in ('meta_only', 'private'):
            default = _create(org_admin, org, tier)
            assert default['rewi_allow_aggregate_use'] is False, tier
            contributed = _create(org_admin, org, tier,
                                  rewi_allow_aggregate_use='true',
                                  rewi_contribution_consent='true')
            assert contributed['rewi_allow_aggregate_use'] is True, tier
            assert 'rewi_contribution_consent' not in contributed
            declined = _create(org_admin, org, tier,
                               rewi_allow_aggregate_use='false')
            assert declined['rewi_allow_aggregate_use'] is False, tier

    def test_private_contribution_can_change(self, org_admin, org):
        dataset = _create(org_admin, org, 'private')
        patched = _patch(org_admin, dataset['id'],
                         rewi_allow_aggregate_use='true',
                         rewi_contribution_consent='true')
        assert patched['rewi_allow_aggregate_use'] is True
        # A patch that does not send the key keeps the choice.
        patched = _patch(org_admin, dataset['id'], notes='Edited')
        assert patched['rewi_allow_aggregate_use'] is True
        # So does a move between the opt-in tiers.
        patched = _patch(org_admin, dataset['id'],
                         rewi_access_tier='meta_only')
        assert patched['rewi_allow_aggregate_use'] is True
        patched = _patch(org_admin, dataset['id'],
                         rewi_allow_aggregate_use='false')
        assert patched['rewi_allow_aggregate_use'] is False

    @pytest.mark.parametrize('tier', ['meta_only', 'private'])
    def test_leaving_public_patch_resets_unless_sent(self, org_admin, org,
                                                     tier):
        """package_patch hands package_update the stored dataset, where
        the forced true of Public is stored; only a key the caller sent
        keeps the dataset contributed."""
        dataset = _create(org_admin, org, 'public')
        assert dataset['rewi_allow_aggregate_use'] is True
        left = _patch(org_admin, dataset['id'], rewi_access_tier=tier)
        assert left['rewi_allow_aggregate_use'] is False

        dataset = _create(org_admin, org, 'public')
        kept = _patch(org_admin, dataset['id'], rewi_access_tier=tier,
                      rewi_allow_aggregate_use='true',
                      rewi_contribution_consent='true')
        assert kept['rewi_allow_aggregate_use'] is True

    def test_leaving_public_update_follows_what_was_sent(self, org_admin,
                                                         org):
        """package_update (the form, the API) sends the whole dataset: an
        unticked box sends nothing, so the dataset stops contributing; a
        ticked one keeps it contributing."""
        dataset = _create(org_admin, org, 'public')
        data = dataset_data(org['id'], 'meta_only', id=dataset['id'],
                            name=dataset['name'])
        left = helpers.call_action('package_update', ctx(org_admin), **data)
        assert left['rewi_allow_aggregate_use'] is False

        dataset = _create(org_admin, org, 'public')
        data = dataset_data(org['id'], 'meta_only', id=dataset['id'],
                            name=dataset['name'],
                            rewi_allow_aggregate_use='true',
                            rewi_contribution_consent='true')
        kept = helpers.call_action('package_update', ctx(org_admin), **data)
        assert kept['rewi_allow_aggregate_use'] is True

    @pytest.mark.parametrize('tier', ['meta_only', 'private'])
    def test_contributing_needs_consent(self, org_admin, org, tier):
        """Client decision 2026-12-15 (access/consent.py)."""
        with pytest.raises(tk.ValidationError) as err:
            _create(org_admin, org, tier, rewi_allow_aggregate_use='true')
        assert 'rewi_contribution_consent' in err.value.error_dict
        dataset = _create(org_admin, org, tier)
        with pytest.raises(tk.ValidationError) as err:
            _patch(org_admin, dataset['id'], rewi_allow_aggregate_use='true',
                   rewi_contribution_consent='false')
        assert 'rewi_contribution_consent' in err.value.error_dict
        # Leaving Public with the tick kept is the owner's choice too.
        public = _create(org_admin, org, 'public')
        with pytest.raises(tk.ValidationError):
            _patch(org_admin, public['id'], rewi_access_tier=tier,
                   rewi_allow_aggregate_use='true')

    def test_consent_is_not_asked_again(self, org_admin, org):
        """A dataset that already contributes by its owner's choice saves
        without the consent, through package_update as the form does."""
        dataset = _create(org_admin, org, 'meta_only',
                          rewi_allow_aggregate_use='true',
                          rewi_contribution_consent='true')
        data = dataset_data(org['id'], 'meta_only', id=dataset['id'],
                            name=dataset['name'], notes='Edited',
                            rewi_allow_aggregate_use='true')
        saved = helpers.call_action('package_update', ctx(org_admin), **data)
        assert saved['rewi_allow_aggregate_use'] is True
        # Public data is forced: no consent needed or stored.
        public = _create(org_admin, org, 'public')
        assert public['rewi_allow_aggregate_use'] is True

    def test_pipeline_writes_need_no_consent(self, org_admin, org):
        dataset = _create(org_admin, org, 'meta_only')
        context = ctx(org_admin)
        context['rewi_internal'] = True
        helpers.call_action('package_patch', context, id=dataset['id'],
                            rewi_allow_aggregate_use='true')
        assert helpers.call_action('package_show', id=dataset['id'])[
            'rewi_allow_aggregate_use'] is True

    def test_sent_keys_do_not_outlive_the_patch(self, org_admin, org):
        from ckanext.rewi_schemas.access import config as cfg
        dataset = _create(org_admin, org, 'meta_only')
        context = ctx(org_admin)
        helpers.call_action('package_patch', context, id=dataset['id'],
                            notes='Edited')
        assert cfg.SENT_KEYS_CONTEXT not in context

    def test_facility_registers_always_contribute(self):
        """Facility registers are reference data every contribution is
        matched against (architecture.md 6.7)."""
        from ckan.lib.navl.dictization_functions import missing
        from ckanext.rewi_schemas.access import validators as v
        data = {('rewi_access_tier',): 'meta_only',
                ('rewi_package_type',): 'rewi_facility_v1',
                ('rewi_allow_aggregate_use',): 'false'}
        key = ('rewi_allow_aggregate_use',)
        v.rewi_aggregate_default(key, data, {}, {})
        assert data[key] is True
        data[('rewi_access_tier',)] = 'private'
        data[key] = missing
        v.rewi_aggregate_default(key, data, {}, {})
        assert data[key] is True

    def test_tier_is_required_and_checked(self, org_admin, org):
        with pytest.raises(tk.ValidationError):
            _create(org_admin, org, 'secret')


class TestLocationPrivacy(object):

    POINT = {'type': 'Point', 'coordinates': [-97.7431, 30.2672]}

    def test_county_envelope_for_others_exact_for_members(self, org_admin,
                                                          org):
        dataset = _create(org_admin, org, 'meta_only',
                          spatial=json.dumps(self.POINT),
                          rewi_location_precision='county')
        stored = helpers.call_action('package_show', id=dataset['id'])
        assert json.loads(stored['rewi_spatial_exact']) == self.POINT
        envelope = json.loads(stored['spatial'])
        assert envelope['type'] == 'Polygon'
        assert envelope != self.POINT
        outsider = factories.User()
        seen = helpers.call_action('package_show', ctx(outsider),
                                   id=dataset['id'])
        assert 'rewi_spatial_exact' not in seen
        assert seen['spatial'] == stored['spatial']
        member = helpers.call_action('package_show', ctx(org_admin),
                                     id=dataset['id'])
        assert json.loads(member['rewi_spatial_exact']) == self.POINT

    def test_unchanged_spatial_is_not_generalised_twice(self, org_admin,
                                                        org):
        dataset = _create(org_admin, org, 'meta_only',
                          spatial=json.dumps(self.POINT),
                          rewi_location_precision='county')
        first = helpers.call_action('package_show', id=dataset['id'])
        helpers.call_action('package_patch', ctx(org_admin),
                            id=dataset['id'], rewi_location_precision='state')
        second = helpers.call_action('package_show', id=dataset['id'])
        assert json.loads(second['rewi_spatial_exact']) == self.POINT
        assert second['spatial'] != first['spatial']

    def test_exact_only_for_public(self, org_admin, org):
        with pytest.raises(tk.ValidationError):
            _create(org_admin, org, 'meta_only',
                    spatial=json.dumps(self.POINT),
                    rewi_location_precision='exact')
        public = _create(org_admin, org, 'public',
                         spatial=json.dumps(self.POINT),
                         rewi_location_precision='exact')
        assert json.loads(public['spatial']) == self.POINT

    def test_exact_geometry_is_not_searchable(self, org_admin, org):
        _create(org_admin, org, 'meta_only', spatial=json.dumps(self.POINT))
        sysadmin = factories.Sysadmin()
        result = helpers.call_action(
            'package_search', ctx(sysadmin), q='*:*',
            fl=['id', 'rewi_spatial_exact', 'extras_rewi_spatial_exact'])
        assert result['results']
        assert all(set(row) == {'id'} for row in result['results'])


class TestStudyAreaCleaning(object):
    """The stored exact area is geo.clean's output, never the text given
    (docs/developer/study-area-plan.md, security review S6-S8)."""

    FEATURE = {'type': 'FeatureCollection', 'features': [{
        'type': 'Feature', 'properties': {'site': 'SENTINEL-LEK'},
        'geometry': {'type': 'Point',
                     'coordinates': [-97.7431, 30.2672, 151.0]}}]}
    POINT = {'type': 'Point', 'coordinates': [-97.7431, 30.2672]}

    def test_properties_never_stored(self, org_admin, org):
        dataset = _create(org_admin, org, 'meta_only',
                          spatial=json.dumps(self.FEATURE))
        stored = helpers.call_action('package_show', id=dataset['id'])
        assert 'SENTINEL' not in json.dumps(stored)
        assert json.loads(stored['rewi_spatial_exact']) == self.POINT
        assert stored['rewi_spatial_places'].endswith(', TX')
        assert stored['rewi_spatial_source'] == 'upload'

    def test_kml_is_accepted(self, org_admin, org):
        kml = ('<kml xmlns="http://www.opengis.net/kml/2.2"><Placemark>'
               '<name>SENTINEL</name><Point><coordinates>-97.7431,30.2672'
               '</coordinates></Point></Placemark></kml>')
        dataset = _create(org_admin, org, 'meta_only', spatial=kml)
        stored = helpers.call_action('package_show', id=dataset['id'])
        assert json.loads(stored['rewi_spatial_exact']) == self.POINT
        assert 'SENTINEL' not in json.dumps(stored)

    @pytest.mark.parametrize('value', [
        '[' * 3000 + ']' * 3000,
        '{"type": "Point", "coordinates": [NaN, 30]}',
        '{"type": "Point", "coordinates": ["-97", "30"]}',
    ])
    def test_hostile_input_is_a_validation_error(self, org_admin, org,
                                                 value):
        with pytest.raises(tk.ValidationError) as info:
            _create(org_admin, org, 'meta_only', spatial=value)
        assert 'spatial' in info.value.error_dict

    def test_source_kept_across_form_edits(self, org_admin, org):
        dataset = _create(org_admin, org, 'meta_only',
                          spatial=json.dumps(self.POINT),
                          rewi_spatial_source='drawn')
        assert dataset['rewi_spatial_source'] == 'drawn'
        shown = helpers.call_action('package_show', ctx(org_admin),
                                    id=dataset['id'])
        # A full form round trip: the widget shows members their exact
        # shape, so the exact geometry comes back in ``spatial``.
        shown['spatial'] = shown['rewi_spatial_exact']
        shown.pop('rewi_spatial_source')
        helpers.call_action('package_update', ctx(org_admin), **shown)
        updated = helpers.call_action('package_show', id=dataset['id'])
        assert updated['rewi_spatial_source'] == 'drawn'
        assert json.loads(updated['rewi_spatial_exact']) == self.POINT

    def test_users_cannot_claim_the_data_or_harvest_source(self, org_admin,
                                                           org):
        for claimed in ('data', 'harvest'):
            dataset = _create(org_admin, org, 'meta_only',
                              spatial=json.dumps(self.POINT),
                              rewi_spatial_source=claimed)
            assert dataset['rewi_spatial_source'] == 'upload', claimed

    def test_removing_the_area(self, org_admin, org):
        dataset = _create(org_admin, org, 'meta_only',
                          spatial=json.dumps(self.POINT))
        helpers.call_action(
            'package_patch', ctx(org_admin), id=dataset['id'], spatial='',
            rewi_spatial_exact='', rewi_spatial_source='data')
        updated = helpers.call_action('package_show', id=dataset['id'])
        for key in ('spatial', 'rewi_spatial_exact', 'rewi_spatial_places'):
            assert not updated.get(key), key
        assert updated['rewi_spatial_source'] == 'data'

    def test_one_box_per_state(self, org_admin, org):
        line = {'type': 'LineString', 'coordinates': [[-94.3, 33.4],
                                                      [-93.7, 33.5]]}
        dataset = _create(org_admin, org, 'meta_only',
                          spatial=json.dumps(line))
        assert json.loads(dataset['spatial'])['type'] == 'MultiPolygon'


class TestWarehousePrecedence(object):
    """write_back sets the area only when it follows the data."""

    @pytest.mark.parametrize('pkg,follows', [
        ({}, True),
        ({'spatial': '{}'}, False),
        ({'spatial': '{}', 'rewi_warehouse_load_id': '7'}, True),
        ({'spatial': '{}', 'rewi_spatial_source': 'data'}, True),
        ({'spatial': '{}', 'rewi_spatial_source': 'upload',
          'rewi_warehouse_load_id': '7'}, False),
        ({'rewi_spatial_source': 'drawn'}, False),
    ])
    def test_area_follows_data(self, pkg, follows):
        from ckanext.rewi_schemas.warehouse import jobs
        assert jobs.area_follows_data(pkg) is follows

    def test_pipeline_write_keeps_the_owner_area(self, org_admin, org):
        from ckanext.rewi_schemas.packages.jobs import internal_context
        point = {'type': 'Point', 'coordinates': [-97.7431, 30.2672]}
        dataset = _create(org_admin, org, 'meta_only',
                          spatial=json.dumps(point))
        helpers.call_action('package_patch', internal_context(),
                            id=dataset['id'], rewi_states=['TX'])
        stored = helpers.call_action('package_show', id=dataset['id'])
        assert json.loads(stored['rewi_spatial_exact']) == point
        assert stored['rewi_spatial_source'] == 'upload'

    def test_pipeline_may_set_the_data_source(self, org_admin, org):
        from ckanext.rewi_schemas.packages.jobs import internal_context
        dataset = _create(org_admin, org, 'meta_only')
        extent = {'type': 'Polygon', 'coordinates': [[
            [-98, 30], [-97, 30], [-97, 31], [-98, 31], [-98, 30]]]}
        helpers.call_action('package_patch', internal_context(),
                            id=dataset['id'], spatial=json.dumps(extent),
                            rewi_spatial_source='data')
        stored = helpers.call_action('package_show', id=dataset['id'])
        assert stored['rewi_spatial_source'] == 'data'


class TestRecleanSpatial(object):

    def test_legacy_raw_text_is_cleaned_and_backfilled(self, org_admin,
                                                       org):
        from ckanext.rewi_schemas.access import study_area
        point = {'type': 'Point', 'coordinates': [-97.7431, 30.2672]}
        dataset = _create(org_admin, org, 'meta_only',
                          spatial=json.dumps(point))
        pkg = model.Package.get(dataset['id'])
        raw = {'type': 'Feature', 'properties': {'n': 'SENTINEL'},
               'geometry': point}
        pkg.extras['rewi_spatial_exact'] = json.dumps(raw)
        pkg.extras.pop('rewi_spatial_source', None)
        pkg.extras.pop('rewi_spatial_places', None)
        model.Session.commit()
        before = len(helpers.call_action('package_activity_list',
                                         id=dataset['id']))
        counts = study_area.reclean_all()
        assert counts['changed'] >= 1
        stored = helpers.call_action('package_show', id=dataset['id'])
        assert 'SENTINEL' not in json.dumps(stored)
        assert stored['rewi_spatial_source'] == 'upload'
        assert stored['rewi_spatial_places']
        assert len(helpers.call_action('package_activity_list',
                                       id=dataset['id'])) == before
        assert study_area.reclean_all()['changed'] == 0

    def test_unreadable_area_is_blanked(self):
        from ckanext.rewi_schemas.access import study_area
        changes = study_area.recleaned('project', {
            'spatial': 'Eddy County', 'rewi_spatial_exact': 'Eddy County'})
        assert changes == {'spatial': None, 'rewi_spatial_exact': None}

    def test_project_area_is_generalised(self):
        from ckanext.rewi_schemas.access import study_area
        point = {'type': 'Point', 'coordinates': [-97.7431, 30.2672]}
        changes = study_area.recleaned('project',
                                       {'spatial': json.dumps(point)})
        assert json.loads(changes['rewi_spatial_exact']) == point
        assert json.loads(changes['spatial'])['type'] == 'Polygon'
        assert changes['rewi_location_precision'] == 'county'


class TestStudyAreaPreview(object):

    POINT = {'type': 'Point', 'coordinates': [-97.7431, 30.2672]}

    def test_editor_gets_both_views(self, org_admin, org):
        result = helpers.call_action(
            'rewi_study_area_preview', ctx(org_admin),
            geometry=json.dumps(self.POINT), precision='county',
            tier='meta_only')
        assert result['exact'] == self.POINT
        assert result['public']['type'] == 'Polygon'
        assert result['places'].endswith(', TX')
        assert result['precision'] == 'county'

    def test_exact_falls_back_to_county_unless_public(self, org_admin, org):
        result = helpers.call_action(
            'rewi_study_area_preview', ctx(org_admin),
            geometry=json.dumps(self.POINT), precision='exact',
            tier='meta_only')
        assert result['precision'] == 'county'
        public = helpers.call_action(
            'rewi_study_area_preview', ctx(org_admin),
            geometry=json.dumps(self.POINT), precision='exact',
            tier='public')
        assert public['public'] == self.POINT
        assert 'exact_is_public' in public['warnings']

    def test_kmz_file(self, org_admin, org):
        import base64
        import io
        import zipfile
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, 'w') as zf:
            zf.writestr('doc.kml', '<kml><Placemark><Point><coordinates>'
                        '-97.7431,30.2672</coordinates></Point></Placemark>'
                        '</kml>')
        result = helpers.call_action(
            'rewi_study_area_preview', ctx(org_admin), format='kmz',
            file=base64.b64encode(buf.getvalue()).decode('ascii'))
        assert result['exact'] == self.POINT

    def test_bad_input_is_a_validation_error(self, org_admin, org):
        with pytest.raises(tk.ValidationError):
            helpers.call_action('rewi_study_area_preview', ctx(org_admin),
                                geometry='{"type": "Point"}')

    def test_only_for_people_who_can_add_datasets(self, org):
        with pytest.raises(tk.NotAuthorized):
            helpers.call_action('rewi_study_area_preview',
                                ctx(factories.User()),
                                geometry=json.dumps(self.POINT))
        with pytest.raises(tk.NotAuthorized):
            helpers.call_action('rewi_study_area_preview', ctx(None),
                                geometry=json.dumps(self.POINT))


class TestExactShapeConfirmation(object):
    """Client decision 2026-11-20 (option 2): an exact shape on a PUBLIC
    dataset whose research project also has datasets that are not public
    needs "I understand" (rewi_spatial_confirmed)."""

    POINT = {'type': 'Point', 'coordinates': [-97.7431, 30.2672]}
    PROJECT = 'project-under-test'

    def _exact(self, org_admin, org, **kwargs):
        return _create(org_admin, org, 'public',
                       spatial=json.dumps(self.POINT),
                       rewi_location_precision='exact',
                       research_project=self.PROJECT, **kwargs)

    def test_not_needed_without_restricted_datasets(self, org_admin, org):
        _create(org_admin, org, 'public', research_project=self.PROJECT)
        dataset = self._exact(org_admin, org)
        assert json.loads(dataset['spatial']) == self.POINT
        assert not dataset.get('rewi_spatial_confirmed')

    def test_needed_next_to_a_restricted_dataset(self, org_admin, org):
        _create(org_admin, org, 'meta_only', research_project=self.PROJECT)
        with pytest.raises(tk.ValidationError) as info:
            self._exact(org_admin, org)
        assert 'rewi_location_precision' in info.value.error_dict
        dataset = self._exact(org_admin, org, rewi_spatial_confirmed='true')
        assert json.loads(dataset['spatial']) == self.POINT
        assert dataset['rewi_spatial_confirmed'] == 'true'

    def test_private_datasets_count_too(self, org_admin, org):
        _create(org_admin, org, 'private', research_project=self.PROJECT)
        with pytest.raises(tk.ValidationError):
            self._exact(org_admin, org)

    def test_confirmation_is_kept_then_cleared(self, org_admin, org):
        _create(org_admin, org, 'meta_only', research_project=self.PROJECT)
        dataset = self._exact(org_admin, org, rewi_spatial_confirmed='true')
        helpers.call_action('package_patch', ctx(org_admin),
                            id=dataset['id'], notes='edited')
        stored = helpers.call_action('package_show', id=dataset['id'])
        assert stored['rewi_spatial_confirmed'] == 'true'
        helpers.call_action('package_patch', ctx(org_admin),
                            id=dataset['id'], rewi_location_precision='county')
        stored = helpers.call_action('package_show', id=dataset['id'])
        assert not stored.get('rewi_spatial_confirmed')
        with pytest.raises(tk.ValidationError):
            helpers.call_action('package_patch', ctx(org_admin),
                                id=dataset['id'],
                                rewi_location_precision='exact')

    def test_no_area_no_question(self, org_admin, org):
        _create(org_admin, org, 'meta_only', research_project=self.PROJECT)
        _create(org_admin, org, 'public', rewi_location_precision='exact',
                research_project=self.PROJECT)

    def test_preview_flags_it(self, org_admin, org):
        _create(org_admin, org, 'meta_only', research_project=self.PROJECT)
        result = helpers.call_action(
            'rewi_study_area_preview', ctx(org_admin),
            geometry=json.dumps(self.POINT), precision='exact',
            tier='public', project=self.PROJECT)
        assert result['needs_confirmation'] is True
        assert 'exact_restricted_project' in result['warnings']
        other = helpers.call_action(
            'rewi_study_area_preview', ctx(org_admin),
            geometry=json.dumps(self.POINT), precision='exact',
            tier='public', project='another-project')
        assert other['needs_confirmation'] is False


class TestSensitiveTaxa(object):
    """No exact study area for a dataset naming a taxon on REWI's
    sensitive-taxa list (client decision 2026-12-08; access/
    sensitive_taxa.py). The list comes from rewi.sensitive_taxa.path."""

    POINT = {'type': 'Point', 'coordinates': [-97.7431, 30.2672]}
    HEADER = 'scientificName,taxonRank,reason,status,addedInVersion\n'
    ROWS = ('Gopherus agassizii,species,Pet trade,active,1.1.0\n'
            'Glaucomys,genus,Isolated populations,active,1.1.0\n'
            'Myotis sodalis,species,Hibernacula,deprecated,1.1.0\n')

    @pytest.fixture
    def sensitive_list(self, tmp_path, ckan_config, monkeypatch):
        path = tmp_path / 'sensitive-taxa.csv'
        path.write_text(self.HEADER + self.ROWS, encoding='utf-8')
        monkeypatch.setitem(ckan_config, 'rewi.sensitive_taxa.path',
                            str(path))
        return path

    def _exact(self, user, org, taxa, context=None, **kwargs):
        return _create(user, org, 'public', context=context,
                       spatial=json.dumps(self.POINT),
                       rewi_location_precision='exact', rewi_taxa=taxa,
                       **kwargs)

    @staticmethod
    def _notes(package_id):
        stored = helpers.call_action('package_show', id=package_id)
        return [n for n in json.loads(stored.get('rewi_derived_notes')
                                      or '[]')
                if n['field'] == 'rewi_location_precision']

    def test_user_save_is_refused_naming_the_taxon(self, org_admin, org,
                                                    sensitive_list):
        with pytest.raises(tk.ValidationError) as info:
            self._exact(org_admin, org, ['Gopherus agassizii'])
        message = ' '.join(info.value.error_dict['rewi_location_precision'])
        assert 'Gopherus agassizii' in message
        assert 'County or State' in message

    def test_genus_row_and_one_name_as_text(self, org_admin, org,
                                            sensitive_list):
        # A form or API call may send one name as a plain string; rewi_taxa
        # is validated after the precision field, so the rule converts it.
        with pytest.raises(tk.ValidationError) as info:
            self._exact(org_admin, org, 'Glaucomys volans')
        assert 'Glaucomys volans' in ' '.join(
            info.value.error_dict['rewi_location_precision'])

    def test_county_and_unlisted_taxa_are_fine(self, org_admin, org,
                                               sensitive_list):
        county = _create(org_admin, org, 'public',
                         spatial=json.dumps(self.POINT),
                         rewi_taxa=['Gopherus agassizii'])
        assert county['rewi_location_precision'] == 'county'
        exact = self._exact(org_admin, org, ['Odocoileus virginianus'])
        assert json.loads(exact['spatial']) == self.POINT

    def test_deprecated_rows_are_ignored(self, org_admin, org,
                                         sensitive_list):
        dataset = self._exact(org_admin, org, ['Myotis sodalis'])
        assert dataset['rewi_location_precision'] == 'exact'

    def test_empty_list_blocks_nothing(self, org_admin, org,
                                       sensitive_list):
        sensitive_list.write_text(self.HEADER, encoding='utf-8')
        dataset = self._exact(org_admin, org, ['Gopherus agassizii'])
        assert dataset['rewi_location_precision'] == 'exact'

    def test_unreadable_list_refuses_exact(self, org_admin, org, tmp_path,
                                           ckan_config, monkeypatch):
        monkeypatch.setitem(ckan_config, 'rewi.sensitive_taxa.path',
                            str(tmp_path / 'missing.csv'))
        with pytest.raises(tk.ValidationError):
            self._exact(org_admin, org, ['Odocoileus virginianus'])
        # Without taxa there is nothing to check.
        _create(org_admin, org, 'public', spatial=json.dumps(self.POINT),
                rewi_location_precision='exact')

    def test_internal_write_is_coarsened_with_a_note(self, org_admin, org,
                                                     sensitive_list):
        from ckanext.rewi_schemas import helpers as rewi_helpers
        from ckanext.rewi_schemas.packages.jobs import internal_context
        dataset = self._exact(org_admin, org, [])
        assert json.loads(dataset['spatial']) == self.POINT
        # The data turn out to name a sensitive species (derivation or the
        # Warehouse write-back): no error, county level and a note.
        helpers.call_action('package_patch', internal_context(),
                            id=dataset['id'],
                            rewi_taxa=['Gopherus agassizii', 'Bison bison'])
        stored = helpers.call_action('package_show', ctx(org_admin),
                                     id=dataset['id'])
        assert stored['rewi_location_precision'] == 'county'
        assert json.loads(stored['spatial']) != self.POINT
        assert json.loads(stored['rewi_spatial_exact']) == self.POINT
        (note,) = self._notes(dataset['id'])
        assert note['kind'] == 'sensitive_taxon'
        assert note['values'] == ['Gopherus agassizii']
        (text,) = rewi_helpers.rewi_derived_notes(stored)
        assert 'Gopherus agassizii' in text
        assert rewi_helpers.rewi_derived_notes(
            stored, data_fields_only=True) == []
        # Owner-only: others never get the notes.
        outsider = helpers.call_action('package_show', ctx(factories.User()),
                                       id=dataset['id'])
        assert 'rewi_derived_notes' not in outsider
        # A later user edit keeps the note while the taxa still match, and
        # exact stays refused.
        helpers.call_action('package_patch', ctx(org_admin),
                            id=dataset['id'], notes='edited')
        assert len(self._notes(dataset['id'])) == 1
        with pytest.raises(tk.ValidationError):
            helpers.call_action('package_patch', ctx(org_admin),
                                id=dataset['id'],
                                rewi_location_precision='exact')
        # Once the taxa no longer match, the note goes.
        helpers.call_action('package_patch', internal_context(),
                            id=dataset['id'], rewi_taxa=['Bison bison'])
        assert self._notes(dataset['id']) == []

    def test_harvest_is_coarsened(self, org_admin, org, sensitive_list):
        dataset = self._exact(org_admin, org, ['Gopherus agassizii'],
                              context=_harvest_context(),
                              rewi_harvest_source='https://example.org/dcat')
        assert dataset['rewi_location_precision'] == 'county'
        (note,) = self._notes(dataset['id'])
        assert note['values'] == ['Gopherus agassizii']

    def test_preview_says_exact_is_unavailable(self, org_admin, org,
                                               sensitive_list):
        result = helpers.call_action(
            'rewi_study_area_preview', ctx(org_admin),
            geometry=json.dumps(self.POINT), precision='exact',
            tier='public', taxa=['Glaucomys sabrinus', 'Bison bison'])
        assert result['precision'] == 'county'
        assert result['sensitive_taxa'] == ['Glaucomys sabrinus']
        assert 'exact_sensitive_taxon' in result['warnings']
        assert 'exact_is_public' not in result['warnings']
        county = helpers.call_action(
            'rewi_study_area_preview', ctx(org_admin),
            geometry=json.dumps(self.POINT), precision='county',
            tier='public', taxa='Gopherus agassizii')
        assert county['sensitive_taxa'] == ['Gopherus agassizii']
        assert 'exact_sensitive_taxon' not in county['warnings']
        plain = helpers.call_action(
            'rewi_study_area_preview', ctx(org_admin),
            geometry=json.dumps(self.POINT), precision='exact',
            tier='public', taxa=['Bison bison'])
        assert plain['precision'] == 'exact'
        assert plain['sensitive_taxa'] == []


class TestUploadsForGatedTiers(object):
    """E13: a link cannot be access-controlled."""

    def test_links_refused_for_meta_only_and_private(self, org_admin, org):
        for tier in ('meta_only', 'private'):
            dataset = _create(org_admin, org, tier)
            with pytest.raises(tk.ValidationError):
                helpers.call_action(
                    'resource_create', ctx(org_admin),
                    package_id=dataset['id'],
                    url='https://example.org/data.csv')

    def test_links_fine_for_public(self, org_admin, org):
        dataset = _create(org_admin, org, 'public')
        helpers.call_action('resource_create', ctx(org_admin),
                            package_id=dataset['id'],
                            url='https://example.org/data.csv')

    def test_sysadmin_may_allow_links(self, org):
        sysadmin = factories.Sysadmin()
        dataset = _create(sysadmin, org, 'meta_only')
        context = dict(ctx(sysadmin), rewi_allow_links=True)
        helpers.call_action('resource_create', context,
                            package_id=dataset['id'],
                            url='https://mirror.example.org/data.csv')
        editor = factories.User()
        helpers.call_action('organization_member_create', ctx(sysadmin),
                            id=org['id'], username=editor['name'],
                            role='editor')
        with pytest.raises(tk.ValidationError):
            helpers.call_action('resource_create',
                                dict(ctx(editor), rewi_allow_links=True),
                                package_id=dataset['id'],
                                url='https://example.org/other.csv')


class TestUploadPolicy(object):
    """R19 / E9: only organization editors and admins create datasets."""

    def test_non_member_cannot_create(self, org):
        outsider = factories.User()
        with pytest.raises(tk.NotAuthorized):
            helpers.call_auth('package_create', ctx(outsider))
        with pytest.raises(tk.NotAuthorized):
            helpers.call_action('package_create', ctx(outsider),
                                **dataset_data(org['id'], 'public'))

    def test_viewer_cannot_create(self, org):
        viewer = factories.User()
        helpers.call_action('organization_member_create',
                            ctx(factories.Sysadmin()), id=org['id'],
                            username=viewer['name'], role='member')
        with pytest.raises(tk.NotAuthorized):
            helpers.call_action('package_create', ctx(viewer),
                                **dataset_data(org['id'], 'public'))

    def test_anonymous_cannot_create(self, org):
        with pytest.raises(tk.NotAuthorized):
            helpers.call_auth('package_create', ctx(None))


class TestSideDoors(object):

    def test_bulk_updates_denied_even_for_sysadmins(self, org_admin, org):
        dataset = _create(org_admin, org, 'private')
        for user in (org_admin, factories.Sysadmin()):
            for action in ('bulk_update_public', 'bulk_update_private'):
                with pytest.raises(tk.NotAuthorized):
                    helpers.call_action(action, ctx(user),
                                        datasets=[dataset['id']],
                                        org_id=org['id'])
        assert helpers.call_action('package_show',
                                   id=dataset['id'])['private'] is True

    def test_organization_create_with_groups_refused(self, org):
        sysadmin = factories.Sysadmin()
        with pytest.raises(tk.ValidationError) as err:
            helpers.call_action('organization_create', ctx(sysadmin),
                                name='child-org',
                                groups=[{'name': org['name']}])
        assert 'groups' in err.value.error_dict
        helpers.call_action('organization_create', ctx(sysadmin),
                            name='flat-org')

    def test_organization_update_with_groups_refused(self, org_admin, org):
        other = factories.Organization()
        sysadmin = factories.Sysadmin()
        with pytest.raises(tk.ValidationError):
            helpers.call_action('organization_patch', ctx(sysadmin),
                                id=org['id'],
                                groups=[{'name': other['name']}])

    def test_member_create_group_into_org_refused(self, org_admin, org):
        other = factories.Organization()
        group = factories.Group()
        sysadmin = factories.Sysadmin()
        for obj in (other, group):
            for user in (org_admin, sysadmin):
                with pytest.raises((tk.NotAuthorized, tk.ValidationError)):
                    helpers.call_action(
                        'member_create', ctx(user), id=org['id'],
                        object=obj['id'], object_type='group',
                        capacity='parent')
        with pytest.raises(tk.NotAuthorized):
            helpers.call_auth('member_create', ctx(sysadmin), id=org['id'],
                              object=other['id'], object_type='group',
                              capacity='parent')
        # internal calls that skip auth are refused too
        with pytest.raises(tk.ValidationError):
            helpers.call_action('member_create', id=org['id'],
                                object=other['id'], object_type='group',
                                capacity='parent')

    def test_collaborators_disabled(self, org_admin, org):
        dataset = _create(org_admin, org, 'meta_only')
        outsider = factories.User()
        with pytest.raises((tk.NotAuthorized, tk.ValidationError)):
            helpers.call_action('package_collaborator_create',
                                ctx(org_admin), id=dataset['id'],
                                user_id=outsider['id'], capacity='editor')


class TestAuditTrail(object):

    def _actions(self, object_id):
        model.Session.expire_all()
        return [(row.action, row.detail) for row in
                model.Session.query(am.Audit)
                .filter(am.Audit.object_id == object_id)
                .order_by(am.Audit.id)]

    def test_tier_aggregate_and_type_changes(self, org_admin, org):
        dataset = _create(org_admin, org, 'public')
        helpers.call_action('package_patch', ctx(org_admin),
                            id=dataset['id'], rewi_access_tier='meta_only',
                            rewi_allow_aggregate_use='true',
                            rewi_contribution_consent='true')
        rows = self._actions(dataset['id'])
        actions = [action for action, _detail in rows]
        assert 'dataset.tier_change' in actions
        tier = dict(rows)['dataset.tier_change']
        assert (tier['old'], tier['new']) == ('public', 'meta_only')
        # aggregate use was forced true while public, stays true: no row
        assert 'dataset.aggregate_use_change' not in actions
        helpers.call_action('package_patch', ctx(org_admin),
                            id=dataset['id'],
                            rewi_allow_aggregate_use='false')
        actions = [action for action, _ in self._actions(dataset['id'])]
        assert 'dataset.aggregate_use_change' in actions

    def test_consent_and_origin_are_recorded(self, org_admin, org):
        dataset = _create(org_admin, org, 'meta_only')
        context = ctx(org_admin)
        context['rewi_audit_via'] = 'org_dashboard'
        helpers.call_action('package_patch', context, id=dataset['id'],
                            rewi_allow_aggregate_use=True,
                            rewi_contribution_consent=True)
        detail = dict(self._actions(dataset['id']))[
            'dataset.aggregate_use_change']
        assert detail['consent'] is True
        assert detail['via'] == 'org_dashboard'
        # Stopping needs no consent and records none.
        helpers.call_action('package_patch', ctx(org_admin),
                            id=dataset['id'], rewi_allow_aggregate_use=False)
        last = [d for a, d in self._actions(dataset['id'])
                if a == 'dataset.aggregate_use_change'][-1]
        assert 'consent' not in last and 'via' not in last

    def test_created_contributed_records_consent(self, org_admin, org):
        dataset = _create(org_admin, org, 'private',
                          rewi_allow_aggregate_use='true',
                          rewi_contribution_consent='true')
        detail = dict(self._actions(dataset['id']))[
            'dataset.aggregate_use_change']
        assert detail['consent'] is True and detail['old'] is None

    def test_metadata_edit_writes_nothing(self, org_admin, org):
        dataset = _create(org_admin, org, 'public')
        helpers.call_action('package_patch', ctx(org_admin),
                            id=dataset['id'], notes='New description')
        assert self._actions(dataset['id']) == []

    def test_membership_changes(self, org_admin, org):
        user = factories.User()
        helpers.call_action('organization_member_create', ctx(org_admin),
                            id=org['id'], username=user['name'],
                            role='editor')
        helpers.call_action('organization_member_delete', ctx(org_admin),
                            id=org['id'], username=user['name'])
        rows = self._actions(user['id'])
        assert [a for a, _ in rows] == ['member_create', 'member_delete']
        assert rows[0][1]['capacity'] == 'editor'

    def test_write_audit_contract(self):
        row = audit.write_audit('actor', 'warehouse.load', 'package', 'p1',
                                'o1', {'load_id': 7})
        assert row.id
        stored = model.Session.query(am.Audit).get(row.id)
        assert stored.detail == {'load_id': 7}
        assert stored.ts is not None


def _labels(package_id):
    rows = model.Session.execute(sa.text(
        'SELECT permission_labels FROM activity WHERE object_id = :p'),
        {'p': package_id}).fetchall()
    return [list(row[0]) for row in rows]


class TestActivityRelabel(object):

    def test_becoming_private_relabels_earlier_activities(self, org_admin,
                                                          org):
        dataset = _create(org_admin, org, 'public')
        helpers.call_action('package_patch', ctx(org_admin),
                            id=dataset['id'], notes='second version')
        before = _labels(dataset['id'])
        assert len(before) >= 2
        assert all(labels == ['public'] for labels in before)
        helpers.call_action('package_patch', ctx(org_admin),
                            id=dataset['id'], rewi_access_tier='private')
        model.Session.expire_all()
        after = _labels(dataset['id'])
        assert len(after) == len(before) + 1
        assert all(labels == ['member-' + org['id']] for labels in after)
        outsider = factories.User()
        # the private dataset's stream is gone for outsiders, and they can
        # no longer read the old public snapshots one by one either. The
        # stream answers 404 (not 403), so a private dataset is
        # indistinguishable from one that does not exist (E1, R21).
        with pytest.raises(tk.ObjectNotFound):
            helpers.call_action('package_activity_list', ctx(outsider),
                                id=dataset['id'])
        rows = model.Session.execute(sa.text(
            'SELECT id FROM activity WHERE object_id = :p'),
            {'p': dataset['id']}).fetchall()
        for (activity_id,) in rows:
            with pytest.raises(tk.NotAuthorized):
                helpers.call_action('activity_show', ctx(outsider),
                                    id=activity_id, include_data=True)

    def test_reconcile_catches_missed_rows(self, org_admin, org):
        dataset = _create(org_admin, org, 'private')
        model.Session.execute(sa.text(
            "UPDATE activity SET permission_labels = ARRAY['public'] "
            "WHERE object_id = :p"), {'p': dataset['id']})
        model.Session.commit()
        assert audit.reconcile_activity() >= 1
        assert all(labels == ['member-' + org['id']]
                   for labels in _labels(dataset['id']))
        assert audit.reconcile_activity() == 0


class TestGovernance(object):

    def test_members_see_every_source(self, org_admin, org):
        dataset = _create(org_admin, org, 'public')
        helpers.call_action('package_patch', ctx(org_admin),
                            id=dataset['id'], rewi_access_tier='meta_only')
        result = helpers.call_action('rewi_governance_show', ctx(org_admin),
                                     id=dataset['name'])
        assert result['detailed'] is True
        sources = {entry['source'] for entry in result['entries']}
        assert {'activity', 'audit'} <= sources
        stamps = [entry['ts'] for entry in result['entries']]
        assert stamps == sorted(stamps, reverse=True)
        tier_rows = [e for e in result['entries']
                     if e['source'] == 'audit'
                     and e['detail'].get('action') == 'dataset.tier_change']
        assert tier_rows[0]['detail']['new'] == 'meta_only'
        assert tier_rows[0]['actor'] == org_admin['name']

    def test_outsiders_see_activity_titles_only(self, org_admin, org):
        dataset = _create(org_admin, org, 'public')
        helpers.call_action('package_patch', ctx(org_admin),
                            id=dataset['id'], rewi_access_tier='meta_only')
        for user in (factories.User(), None):
            result = helpers.call_action('rewi_governance_show', ctx(user),
                                         id=dataset['id'])
            assert result['detailed'] is False
            assert {e['source'] for e in result['entries']} == {'activity'}

    def test_private_dataset_hidden(self, org_admin, org):
        dataset = _create(org_admin, org, 'private')
        with pytest.raises(tk.NotAuthorized):
            helpers.call_action('rewi_governance_show',
                                ctx(factories.User()), id=dataset['id'])
