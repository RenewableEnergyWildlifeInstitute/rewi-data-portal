# encoding: utf-8
"""Harvesting a DCAT-AP catalog and a DCAT-US data.json into a test org.

Runs the real ckanext-dcat harvesters through ckanext-harvest's
``run_harvest`` (gather, fetch and import in-process, no queues); only the
HTTP download is replaced by the fixture files.
"""
import json

import pytest

from .conftest import ckan_markers, read_fixture

pytestmark = ckan_markers()

RDF_URL = 'https://data.example-wildlife.gov/catalog.ttl'
JSON_URL = 'https://data.example-survey.gov/data.json'


@pytest.fixture
def serve(monkeypatch):
    """Answer the harvesters' downloads from the fixture files."""
    from ckanext.dcat.harvesters.base import DCATHarvester

    pages = {RDF_URL: ('catalog-dcat-ap.ttl', 'turtle'),
             JSON_URL: ('data.json', 'application/json')}

    def fake(self, url, harvest_job, page=1, content_type=None):
        name, kind = pages[url]
        return read_fixture(name), kind

    monkeypatch.setattr(DCATHarvester, '_get_content_and_type', fake)


@pytest.fixture
def identifier_writes(monkeypatch):
    """Record lineage writes (no Warehouse in these tests)."""
    from ckanext.rewi_schemas.dcat import lineage
    calls = []

    def fake(package_id, rows, schemes=None, engine=None):
        calls.append((package_id, rows))
        return len(rows)

    monkeypatch.setattr(lineage, 'replace_identifiers', fake)
    return calls


def _harvest(url, harvester, org, sysadmin):
    """One harvest job of a source owned by ``org`` (created as the site
    user, like `ckan rewi-dcat add-source`)."""
    from ckanext.harvest.tests.factories import HarvestJobObj, HarvestSourceObj
    from ckanext.harvest.tests.lib import run_harvest_job
    source = HarvestSourceObj(url=url, source_type=harvester.info()['name'],
                              owner_org=org['id'])
    job = HarvestJobObj(source=source, run=False)
    return run_harvest_job(job, harvester)


def _datasets(results):
    out = {}
    for guid, result in results.items():
        assert result['state'] == 'COMPLETE', (guid, result['errors'])
        out[result['dataset']['title']] = result['dataset']
    return out


def _assert_rewi_harvest_contract(dataset, org, source_url):
    assert dataset['type'] == 'dataset'
    assert dataset['rewi_package_type'] == 'unvalidated'
    assert dataset['rewi_package_validation_status'] == 'unvalidated'
    assert dataset['rewi_access_tier'] == 'public'
    assert dataset['private'] is False
    assert dataset['owner_org'] == org['id']
    assert dataset['rewi_harvest_source'] == source_url
    # Nobody ticked the acknowledgement, and none was needed.
    assert not dataset.get('rewi_unvalidated_ack')


class TestRdfHarvest:
    @pytest.fixture
    def harvested(self, serve, identifier_writes, org, sysadmin):
        from ckanext.dcat.harvesters import DCATRDFHarvester
        return _datasets(_harvest(RDF_URL, DCATRDFHarvester(), org, sysadmin))

    def test_records_follow_the_harvest_contract(self, harvested, org):
        assert len(harvested) == 2
        for dataset in harvested.values():
            _assert_rewi_harvest_contract(dataset, org, RDF_URL)

    def test_restricted_source_is_still_public_metadata(self, harvested):
        bats = harvested[
            'Bat fatalities at Columbia Plateau wind facilities, 2019-2020']
        assert bats['rewi_access_tier'] == 'public'

    def test_source_licence_kept(self, harvested):
        bats = harvested[
            'Bat fatalities at Columbia Plateau wind facilities, 2019-2020']
        pronghorn = harvested['Pronghorn crossings of a solar facility fence']
        assert bats['license_id'] == 'cc-zero'
        assert pronghorn['license_id'] == 'cc-by'

    def test_states_taxa_and_tags(self, harvested):
        bats = harvested[
            'Bat fatalities at Columbia Plateau wind facilities, 2019-2020']
        assert bats['rewi_states'] == ['WA']
        assert sorted(bats['rewi_taxa']) == ['Lasionycteris noctivagans',
                                             'Lasiurus cinereus']
        assert sorted(t['name'] for t in bats['tags']) == [
            'bats', 'fatality monitoring', 'wind energy']
        pronghorn = harvested['Pronghorn crossings of a solar facility fence']
        assert pronghorn['rewi_states'] == ['TX']
        assert pronghorn['rewi_taxa'] == ['Antilocapra americana']

    def test_dates_and_contact(self, harvested):
        bats = harvested[
            'Bat fatalities at Columbia Plateau wind facilities, 2019-2020']
        assert bats['temporal_start'] == '2019-04-01'
        assert bats['temporal_end'] == '2020-10-31'
        assert bats['contact_email'] == 'wind.wildlife@example-wildlife.gov'
        assert json.loads(bats['spatial'])['type'] == 'Polygon'

    def test_resources_are_links(self, harvested):
        bats = harvested[
            'Bat fatalities at Columbia Plateau wind facilities, 2019-2020']
        (resource,) = bats['resources']
        assert resource['url'] == \
            'https://data.example-wildlife.gov/files/bat-fatalities-2019.csv'
        assert resource.get('url_type') in (None, '')
        assert resource['rewi_resource_role'] == 'blob'

    def test_identifiers_written(self, harvested, identifier_writes):
        bats = harvested[
            'Bat fatalities at Columbia Plateau wind facilities, 2019-2020']
        rows = dict((pid, r) for pid, r in identifier_writes)[bats['id']]
        assert {'scheme': 'doi', 'value': '10.5066/p9exampl'} in rows
        assert {'scheme': 'harvest_guid', 'value':
                'https://data.example-wildlife.gov/dataset/'
                'bat-fatalities-2019'} in rows

    def test_reharvest_updates_in_place(self, serve, identifier_writes, org,
                                        sysadmin, harvested):
        from ckan import model
        from ckanext.dcat.harvesters import DCATRDFHarvester
        again = _datasets(_harvest(RDF_URL, DCATRDFHarvester(), org,
                                   sysadmin))
        assert {d['id'] for d in again.values()} == \
            {d['id'] for d in harvested.values()}
        count = (model.Session.query(model.Package)
                 .filter(model.Package.type == 'dataset')
                 .filter(model.Package.state == 'active').count())
        assert count == 2


class TestJsonHarvest:
    @pytest.fixture
    def harvested(self, serve, identifier_writes, org, sysadmin):
        from ckanext.dcat.harvesters import DCATJSONHarvester
        return _datasets(_harvest(JSON_URL, DCATJSONHarvester(), org,
                                  sysadmin))

    def test_records_follow_the_harvest_contract(self, harvested, org):
        assert len(harvested) == 2
        for dataset in harvested.values():
            _assert_rewi_harvest_contract(dataset, org, JSON_URL)

    def test_source_licence_kept(self, harvested):
        eagles = harvested[
            'Golden eagle telemetry near Wyoming wind facilities']
        grouse = harvested['Sage-grouse lek counts, Wyoming']
        assert eagles['license_id'] == 'cc-zero'
        assert grouse['license_id'] == 'other-pd'

    def test_coverage_period_contact_and_taxa(self, harvested):
        eagles = harvested[
            'Golden eagle telemetry near Wyoming wind facilities']
        assert json.loads(eagles['spatial'])['type'] == 'Polygon'
        assert eagles['temporal_start'] == '2018-03-01'
        assert eagles['temporal_end'] == '2019-11-30'
        assert eagles['contact_name'] == 'Eagle Team'
        assert eagles['contact_email'] == 'eagles@example-survey.gov'
        assert eagles['rewi_taxa'] == ['Aquila chrysaetos']
        grouse = harvested['Sage-grouse lek counts, Wyoming']
        assert grouse['rewi_states'] == ['WY']
        assert 'contact_email' not in grouse  # "not-an-email" was dropped

    def test_identifiers_written(self, harvested, identifier_writes):
        grouse = harvested['Sage-grouse lek counts, Wyoming']
        rows = dict((pid, r) for pid, r in identifier_writes)[grouse['id']]
        assert {'scheme': 'doi', 'value': '10.5066/f7exampl'} in rows
        assert {'scheme': 'dct_identifier',
                'value': 'doi:10.5066/F7EXAMPL'} in rows
        assert {'scheme': 'harvest_guid',
                'value': 'doi:10.5066/F7EXAMPL'} in rows


def test_after_parsing_adds_rewi_shaped_nodes():
    """enrich_graph derives states and taxa in the profile's own shape."""
    from rdflib import Graph, URIRef
    from ckanext.rewi_schemas.dcat import harvest
    graph = Graph().parse(data=read_fixture('catalog-dcat-ap.ttl'),
                          format='turtle')
    assert harvest.enrich_graph(graph) == 2
    names = {str(o) for o in graph.objects(
        None, URIRef('http://rs.tdwg.org/dwc/terms/scientificName'))}
    assert names == {'Lasiurus cinereus', 'Lasionycteris noctivagans',
                     'Antilocapra americana'}
    # Running it twice adds nothing.
    size = len(graph)
    harvest.enrich_graph(graph)
    assert len(graph) == size
