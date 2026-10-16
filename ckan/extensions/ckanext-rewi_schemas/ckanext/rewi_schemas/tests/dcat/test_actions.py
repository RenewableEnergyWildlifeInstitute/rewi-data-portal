# encoding: utf-8
"""rewi_crosswalk_show, rewi_external_identifier_upsert and add-source."""
import pytest

from .conftest import BASE_URI, ckan_markers, site_user_context

pytestmark = ckan_markers()

HARVEST_SOURCE = 'https://data.example-survey.gov/data.json'


@pytest.fixture
def harvested(make_dataset):
    """A record as the harvester leaves it (prepare() + package_create,
    with the import flag the chained action sets)."""
    from ckanext.rewi_schemas.dcat.validators import HARVEST_CONTEXT_FLAG

    def factory(**extras):
        data = {
            'rewi_package_type': 'unvalidated',
            'rewi_harvest_source': HARVEST_SOURCE,
            'rewi_unvalidated_ack': '',
            'license_id': 'cc-zero',
            'extras': [{'key': k, 'value': v} for k, v in extras.items()],
        }
        return make_dataset(
            context=site_user_context(**{HARVEST_CONTEXT_FLAG: True}), **data)
    return factory


def call(action, user=None, **data):
    from ckan.tests import helpers
    context = {'ignore_auth': False}
    if user is not None:
        context['user'] = user['name'] if isinstance(user, dict) else user
    return helpers.call_action(action, context=context, **data)


class TestCrosswalkShow:
    def test_harvested_copy_of_a_paper_by_doi(self, harvested, make_paper):
        paper = make_paper(doi='10.1002/jwmg.22001')
        copy = harvested(identifier='https://doi.org/10.1002/JWMG.22001',
                         guid='https://other.org/ds/9')
        result = call('rewi_crosswalk_show', package_id=copy['id'])
        assert {'scheme': 'doi', 'value': '10.1002/jwmg.22001'} in \
            result['identifiers']
        (match,) = result['matches']
        assert match['id'] == paper['id']
        assert match['type'] == 'paper'
        assert match['harvested'] is False
        assert {'scheme': 'doi', 'value': '10.1002/jwmg.22001'} in \
            match['matched_on']

        # And the other way round.
        result = call('rewi_crosswalk_show', id=paper['name'])
        assert [m['id'] for m in result['matches']] == [copy['id']]
        assert result['matches'][0]['harvested'] is True
        assert result['matches'][0]['harvest_source'] == HARVEST_SOURCE

    def test_harvested_copy_of_a_local_dataset_by_uri(self, harvested,
                                                      make_dataset):
        local = make_dataset()
        copy = harvested(guid='{}/dataset/{}'.format(BASE_URI, local['id']))
        result = call('rewi_crosswalk_show', package_id=copy['id'])
        assert [m['id'] for m in result['matches']] == [local['id']]
        result = call('rewi_crosswalk_show', package_id=local['id'])
        assert [m['id'] for m in result['matches']] == [copy['id']]

    def test_same_identifier_from_two_sources(self, harvested):
        first = harvested(identifier='USGS-eagles-2018')
        second = harvested(guid='USGS-eagles-2018')
        result = call('rewi_crosswalk_show', package_id=first['id'])
        assert [m['id'] for m in result['matches']] == [second['id']]

    def test_alternate_identifier_lists(self, harvested):
        first = harvested(identifier='urn:x:1')
        second = harvested(alternate_identifier='["urn:x:0", "urn:x:1"]')
        result = call('rewi_crosswalk_show', package_id=first['id'])
        assert [m['id'] for m in result['matches']] == [second['id']]

    def test_no_matches(self, harvested):
        record = harvested(identifier='nothing-shares-this')
        assert call('rewi_crosswalk_show',
                    package_id=record['id'])['matches'] == []

    def test_private_matches_hidden_from_outsiders(self, harvested,
                                                   make_paper, org):
        from ckan.tests import factories
        from ckan.tests import helpers
        hidden = make_paper(doi='10.1234/hidden', private=True)
        copy = harvested(identifier='doi:10.1234/hidden')
        outsider = factories.User()
        result = call('rewi_crosswalk_show', user=outsider,
                      package_id=copy['id'])
        assert result['matches'] == []
        member = factories.User()
        helpers.call_action('organization_member_create', id=org['id'],
                            username=member['name'], role='member')
        result = call('rewi_crosswalk_show', user=member,
                      package_id=copy['id'])
        assert [m['id'] for m in result['matches']] == [hidden['id']]

    def test_anonymous_allowed_for_public_records(self, app, harvested):
        record = harvested(identifier='x-1')
        resp = app.get('/api/3/action/rewi_crosswalk_show',
                       query_string={'package_id': record['id']})
        assert resp.status_code == 200
        assert resp.json['result']['package_id'] == record['id']

    def test_private_record_refused(self, make_dataset):
        from ckan.tests import factories
        import ckan.plugins.toolkit as tk
        private = make_dataset(tier='private')
        with pytest.raises(tk.NotAuthorized):
            call('rewi_crosswalk_show', user=factories.User(),
                 package_id=private['id'])

    def test_missing_id(self):
        import ckan.plugins.toolkit as tk
        with pytest.raises(tk.ValidationError):
            call('rewi_crosswalk_show')


class TestExternalIdentifierUpsert:
    def test_sysadmin_only(self, make_dataset):
        from ckan.tests import factories
        import ckan.plugins.toolkit as tk
        pkg = make_dataset()
        with pytest.raises(tk.NotAuthorized):
            call('rewi_external_identifier_upsert', user=factories.User(),
                 package_id=pkg['id'], identifiers=[])

    def test_skipped_without_warehouse(self, make_dataset, sysadmin,
                                       monkeypatch):
        from ckanext.rewi_schemas.dcat import lineage
        monkeypatch.setattr(lineage, 'loader_engine', lambda: None)
        pkg = make_dataset()
        result = call('rewi_external_identifier_upsert', user=sysadmin,
                      package_id=pkg['id'],
                      identifiers=[{'scheme': 'doi', 'value': '10.1/x'}])
        assert result['status'] == 'skipped'
        assert result['written'] == 0

    def test_writes_through_loader_engine(self, make_dataset, sysadmin,
                                          monkeypatch):
        from ckanext.rewi_schemas.dcat import lineage
        calls = []
        monkeypatch.setattr(
            lineage, 'replace_identifiers',
            lambda pid, rows, schemes=None, engine=None:
            calls.append((pid, rows, schemes)) or len(rows))
        pkg = make_dataset()
        result = call('rewi_external_identifier_upsert', user=sysadmin,
                      package_id=pkg['name'],
                      identifiers=[{'scheme': 'doi', 'value': '10.1/x'},
                                   {'scheme': 'doi', 'value': '10.1/x'}],
                      schemes=['doi'])
        assert result == {'package_id': pkg['id'], 'status': 'written',
                          'written': 1}
        assert calls == [(pkg['id'], [{'scheme': 'doi', 'value': '10.1/x'}],
                          ['doi'])]

    @pytest.mark.parametrize('identifiers', [
        [{'scheme': 'isbn', 'value': '1'}], 'not json', [1, 2],
    ])
    def test_invalid(self, make_dataset, sysadmin, identifiers):
        import ckan.plugins.toolkit as tk
        pkg = make_dataset()
        with pytest.raises(tk.ValidationError):
            call('rewi_external_identifier_upsert', user=sysadmin,
                 package_id=pkg['id'], identifiers=identifiers)

    def test_unknown_package(self, sysadmin):
        import ckan.plugins.toolkit as tk
        with pytest.raises(tk.ObjectNotFound):
            call('rewi_external_identifier_upsert', user=sysadmin,
                 package_id='nope', identifiers=[])


class TestUserEditsAreNotRewritten:
    def test_ignore_auth_without_harvest_object(self, make_dataset):
        """The chained package_update only touches harvest imports."""
        from ckan.tests import helpers
        pkg = make_dataset(tier='meta_only')
        helpers.call_action('package_patch', id=pkg['id'], notes='edited')
        shown = helpers.call_action('package_show', id=pkg['id'])
        assert shown['rewi_access_tier'] == 'meta_only'
        assert shown['rewi_package_type'] == 'camtrap_dp_1_0_2'
        assert not shown.get('rewi_harvest_source')


def test_add_source_creates_org_and_source(cli):
    from ckan.tests import helpers
    from ckanext.rewi_schemas.dcat.cli import rewi_dcat
    result = cli.invoke(rewi_dcat, ['add-source', HARVEST_SOURCE,
                                    'Example Survey', '--type', 'dcat_json'])
    assert result.exit_code == 0, result.output
    org = helpers.call_action('organization_show',
                              id='harvested-example-survey')
    assert org['title'] == 'Harvested – Example Survey'
    source = helpers.call_action('harvest_source_show',
                                 id='harvested-example-survey')
    assert source['url'] == HARVEST_SOURCE
    assert source['source_type'] == 'dcat_json'
    assert source['owner_org'] == org['id']
