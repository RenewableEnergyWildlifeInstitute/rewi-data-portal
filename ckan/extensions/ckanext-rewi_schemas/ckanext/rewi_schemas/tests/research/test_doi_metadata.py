# encoding: utf-8
"""DataCite metadata and REST calls (research/datacite.py), plain Python."""
import json

import pytest

from ckanext.rewi_schemas.research import datacite


def _settings(**kwargs):
    values = dict(api_url=datacite.TEST_API_URL, prefix='10.80000',
                  repository_id='REWI.PORTAL', password='s3cret-pw',
                  publisher='Renewable Energy Wildlife Institute',
                  site_url='https://data.example.org')
    values.update(kwargs)
    return datacite.Settings(**values)


DATASET = {
    'id': 'd1', 'name': 'pronghorn-cams', 'type': 'dataset',
    'title': 'Pronghorn camera traps',
    'notes': 'Camera traps at a solar facility.',
    'author': 'Doe, Jane; Roe, Rick',
    'author_email': 'jane@example.org',
    'contact_email': 'team@example.org',
    'maintainer_email': 'maint@example.org',
    'rewi_spatial_exact': '{"type": "Point", "coordinates": [-105.1, 41.2]}',
    'spatial': '{"type": "Polygon"}',
    'rewi_states': ['WY', 'CO'],
    'rewi_taxa': ['Antilocapra americana'],
    'tags': [{'name': 'solar'}],
    'temporal_start': '2024-04-01', 'temporal_end': '2024-06-30',
    'license_id': 'cc-by', 'license_title': 'Creative Commons Attribution',
    'version': '1.1',
    'resources': [{'url': 'https://data.example.org/files/secret.csv'}],
}

PAPER = {
    'id': 'p1', 'type': 'paper', 'title': 'Pronghorn and fences',
    'authors': [{'name': 'Doe, Jane', 'orcid': '0000-0002-1825-0097',
                 'affiliation': 'REWI'},
                {'name': 'Rick Roe'}],
    'year': '2025', 'notes': 'An abstract.',
}


def test_dataset_mapping():
    attrs = datacite.build_metadata(
        DATASET, 'dataset', _settings(), 2026, org_title='Alpha Energy',
        project={'funding_organizations': ['REWRF']},
        project_url='https://data.example.org/project/p9')
    assert attrs['titles'] == [{'title': 'Pronghorn camera traps'}]
    assert [c['name'] for c in attrs['creators']] == ['Doe, Jane',
                                                     'Roe, Rick']
    assert attrs['creators'][0]['familyName'] == 'Doe'
    assert attrs['publisher'] == {
        'name': 'Renewable Energy Wildlife Institute'}
    assert attrs['publicationYear'] == 2026
    assert attrs['types'] == {'resourceTypeGeneral': 'Dataset',
                              'resourceType': 'Dataset'}
    assert attrs['dates'] == [{'date': '2024-04-01/2024-06-30',
                               'dateType': 'Collected'}]
    assert attrs['geoLocations'] == [
        {'geoLocationPlace': 'Wyoming, United States'},
        {'geoLocationPlace': 'Colorado, United States'}]
    assert {'subject': 'Antilocapra americana'} in attrs['subjects']
    assert {'subject': 'solar'} in attrs['subjects']
    assert attrs['rightsList'][0]['rightsUri'].startswith(
        'https://creativecommons.org/licenses/by/')
    assert attrs['version'] == '1.1'
    assert attrs['relatedIdentifiers'] == [{
        'relatedIdentifier': 'https://data.example.org/project/p9',
        'relatedIdentifierType': 'URL', 'relationType': 'IsPartOf'}]
    assert attrs['fundingReferences'] == [{'funderName': 'REWRF'}]
    assert datacite.missing_properties(attrs) == []


def test_nothing_private_is_sent():
    text = json.dumps(datacite.build_metadata(DATASET, 'dataset',
                                              _settings(), 2026))
    for secret in ('jane@example.org', 'team@example.org',
                   'maint@example.org', '-105.1', 'secret.csv',
                   'Polygon', 'Point'):
        assert secret not in text


def test_paper_mapping():
    attrs = datacite.build_metadata(PAPER, 'paper', _settings(), 2025,
                                    related_dois=['10.80000/abc'])
    assert attrs['types'] == {'resourceTypeGeneral': 'Text',
                              'resourceType': 'Report'}
    jane = attrs['creators'][0]
    assert jane['nameIdentifiers'] == [{
        'nameIdentifier': 'https://orcid.org/0000-0002-1825-0097',
        'nameIdentifierScheme': 'ORCID', 'schemeUri': 'https://orcid.org'}]
    assert jane['affiliation'] == [{'name': 'REWI'}]
    assert attrs['creators'][1] == {'name': 'Rick Roe',
                                    'nameType': 'Personal'}
    assert attrs['relatedIdentifiers'] == [{
        'relatedIdentifier': '10.80000/abc', 'relatedIdentifierType': 'DOI',
        'relationType': 'References'}]


def test_organization_is_the_creator_of_last_resort():
    attrs = datacite.build_metadata({'title': 'x'}, 'dataset', _settings(),
                                    2026, org_title='Alpha Energy')
    assert attrs['creators'] == [{'name': 'Alpha Energy',
                                  'nameType': 'Organizational'}]
    attrs = datacite.build_metadata({'title': ''}, 'dataset', _settings(),
                                    2026)
    assert set(datacite.missing_properties(attrs)) == {'creators', 'titles'}


def test_ror_publisher():
    attrs = datacite.build_metadata(
        DATASET, 'dataset', _settings(publisher_ror='https://ror.org/0abc'),
        2026)
    assert attrs['publisher']['publisherIdentifierScheme'] == 'ROR'


def test_hash_changes_with_the_metadata():
    a = datacite.metadata_hash({'titles': [{'title': 'a'}]}, 'u')
    assert a == datacite.metadata_hash({'titles': [{'title': 'a'}]}, 'u')
    assert a != datacite.metadata_hash({'titles': [{'title': 'b'}]}, 'u')
    assert a != datacite.metadata_hash({'titles': [{'title': 'a'}]}, 'v')


# -- settings -----------------------------------------------------------------

def test_settings_problems():
    assert _settings().problems() == []
    problems = datacite.Settings('', '', '', '', '').problems()
    assert len(problems) == 4
    assert 'prefix' in _settings(prefix='11.1').problems()[0]


def test_production_needs_the_production_site():
    prod = 'https://api.datacite.org'
    assert _settings(api_url=prod).problems()
    assert _settings(api_url=prod, production_site_url='https://other'
                     ).problems()
    assert _settings(api_url=prod,
                     production_site_url='https://data.example.org/'
                     ).problems() == []
    assert not _settings().is_production


def test_landing_url():
    assert _settings().landing_url('10.80000/abc') == \
        'https://data.example.org/doi/10.80000/abc'


# -- client -------------------------------------------------------------------

class FakeResponse(object):

    def __init__(self, status, data=None):
        self.status_code = status
        self._data = data

    def json(self):
        if self._data is None:
            raise ValueError('no body')
        return self._data


class Recorder(object):

    def __init__(self, *responses):
        self.calls = []
        self.responses = list(responses)

    def __call__(self, method, url, **kwargs):
        self.calls.append((method, url, kwargs))
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


def test_create_draft_sends_prefix_and_auth():
    rec = Recorder(FakeResponse(201, {'data': {
        'id': '10.80000/ABC-123', 'attributes': {'doi': '10.80000/ABC-123'}}}))
    client = datacite.Client(_settings(), request=rec)
    assert client.create_draft({'titles': []}) == '10.80000/abc-123'
    method, url, kwargs = rec.calls[0]
    assert (method, url) == ('POST', datacite.TEST_API_URL + '/dois')
    assert kwargs['json']['data']['attributes']['prefix'] == '10.80000'
    assert kwargs['auth'] == ('REWI.PORTAL', 's3cret-pw')
    assert kwargs['headers']['Content-Type'] == 'application/vnd.api+json'
    assert kwargs['timeout'] == datacite.DEFAULT_TIMEOUT


def test_publish_hide_and_delete():
    rec = Recorder(FakeResponse(200, {}), FakeResponse(200, {}),
                   FakeResponse(204))
    client = datacite.Client(_settings(), request=rec)
    client.publish('10.80000/abc', {'titles': [{'title': 't'}]}, 'https://u')
    client.hide('10.80000/abc')
    client.delete_draft('10.80000/abc')
    publish = rec.calls[0][2]['json']['data']['attributes']
    assert publish['event'] == 'publish' and publish['url'] == 'https://u'
    assert rec.calls[1][2]['json']['data']['attributes'] == {'event': 'hide'}
    assert [c[0] for c in rec.calls] == ['PUT', 'PUT', 'DELETE']
    assert rec.calls[2][1].endswith('/dois/10.80000/abc')


def test_errors_never_carry_the_password():
    rec = Recorder(FakeResponse(422, {'errors': [
        {'source': 'url', 'title': "can't be blank"}]}),
        ConnectionError('s3cret-pw at https://REWI.PORTAL:s3cret-pw@host'))
    client = datacite.Client(_settings(), request=rec)
    with pytest.raises(datacite.DataCiteError) as excinfo:
        client.update('10.80000/abc', {}, '')
    assert "url: can't be blank" in str(excinfo.value)
    with pytest.raises(datacite.DataCiteError) as excinfo:
        client.hide('10.80000/abc')
    assert 's3cret-pw' not in str(excinfo.value)
    assert excinfo.value.__cause__ is None


def test_unconfigured_client_makes_no_call():
    rec = Recorder()
    client = datacite.Client(_settings(password=''), request=rec)
    with pytest.raises(datacite.DataCiteError) as excinfo:
        client.create_draft({})
    assert 'REWI_DATACITE_PASSWORD' in str(excinfo.value)
    assert rec.calls == []
