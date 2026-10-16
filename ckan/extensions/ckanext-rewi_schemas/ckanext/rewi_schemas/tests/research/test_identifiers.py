# encoding: utf-8
"""DOI/ORCID normalisation, citations and Crossref mapping (plain Python)."""
import json
import os

import pytest

from ckanext.rewi_schemas.research import crossref
from ckanext.rewi_schemas.research.citation import (
    MAX_AUTHORS,
    author_names,
    format_citation,
)
from ckanext.rewi_schemas.research.doi import (
    InvalidIdentifier,
    doi_url,
    normalize_doi,
    normalize_orcid,
)

HERE = os.path.dirname(os.path.abspath(__file__))


def _work():
    with open(os.path.join(HERE, 'fixtures', 'crossref_work.json')) as fh:
        return json.load(fh)


# -- DOI ---------------------------------------------------------------------

@pytest.mark.parametrize('value', [
    '10.1002/jwmg.22001',
    '10.1002/JWMG.22001',
    ' doi:10.1002/jwmg.22001 ',
    'https://doi.org/10.1002/jwmg.22001',
    'http://dx.doi.org/10.1002/JWMG.22001',
    'https://dx.doi.org/10.1002/jwmg.22001',
    'doi.org/10.1002/jwmg.22001',
])
def test_doi_forms_normalise_to_one_value(value):
    assert normalize_doi(value) == '10.1002/jwmg.22001'


@pytest.mark.parametrize('value', ['', None, '   '])
def test_blank_doi_is_empty(value):
    assert normalize_doi(value) == ''


@pytest.mark.parametrize('value', ['jwmg.22001', '11.1002/x', '10.12/x',
                                   'https://example.org/10.1002/x'])
def test_non_doi_is_rejected(value):
    with pytest.raises(InvalidIdentifier):
        normalize_doi(value)


def test_doi_url():
    assert doi_url('10.1234/x') == 'https://doi.org/10.1234/x'
    assert doi_url('') == ''


# -- ORCID -------------------------------------------------------------------

@pytest.mark.parametrize('value', [
    '0000-0002-1825-0097', 'https://orcid.org/0000-0002-1825-0097',
    '0000000218250097', 'orcid.org/0000-0002-1825-0097'])
def test_orcid_forms(value):
    assert normalize_orcid(value) == '0000-0002-1825-0097'


def test_orcid_with_x_check_digit():
    assert normalize_orcid('0000-0002-9079-593x') == '0000-0002-9079-593X'


@pytest.mark.parametrize('value', ['0000-0002-1825-0098', '1234',
                                   'abcd-0002-1825-0097'])
def test_bad_orcid(value):
    with pytest.raises(InvalidIdentifier):
        normalize_orcid(value)


# -- citations ---------------------------------------------------------------

def test_full_citation():
    paper = {'title': 'Birds and solar', 'year': '2021',
             'authors': [{'name': 'Jane Doe'}, {'name': 'Alex Smith'},
                         {'name': 'Bo Lee'}],
             'journal': 'J. Wildl. Manage.', 'volume': '85',
             'pages': '1-10', 'doi': '10.1234/x'}
    assert format_citation(paper) == (
        'Jane Doe, Alex Smith and Bo Lee (2021). Birds and solar. '
        'J. Wildl. Manage., 85, 1-10. https://doi.org/10.1234/x')


def test_citation_without_title_is_empty():
    assert format_citation({'authors': [{'name': 'A'}]}) == ''


def test_citation_keeps_title_punctuation_and_skips_blanks():
    assert format_citation({'title': 'Do birds avoid panels?',
                            'year': '', 'authors': []}) == \
        'Do birds avoid panels?'


def test_long_author_lists_are_shortened():
    authors = [{'name': 'A{}'.format(i)} for i in range(MAX_AUTHORS + 2)]
    text = format_citation({'title': 'T', 'authors': authors})
    assert text.startswith(', '.join('A{}'.format(i)
                                     for i in range(MAX_AUTHORS)) + ' et al.')


def test_author_names_accepts_json_and_plain_lists():
    assert author_names(json.dumps([{'name': ' A '}, {'name': ''}])) == ['A']
    assert author_names(['A', 'B']) == ['A', 'B']
    assert author_names('A; B') == ['A', 'B']


# -- Crossref ----------------------------------------------------------------

def test_to_paper_maps_crossref_fields():
    paper = crossref.to_paper(_work()['message'], '10.1002/jwmg.22001')
    assert paper['doi'] == '10.1002/jwmg.22001'
    assert paper['title'] == ('Grassland bird displacement at utility-scale '
                              'solar facilities: A before-after '
                              'control-impact study')
    assert paper['journal'] == 'The Journal of Wildlife Management'
    assert paper['year'] == '2021'
    assert paper['volume'] == '85'
    assert paper['pages'] == '1234-1245'
    assert paper['notes'] == 'Utility-scale solar & grassland birds.'
    assert paper['url'].startswith('https://wildlife.onlinelibrary')
    assert paper['license_id'] == 'cc-by'
    assert paper['open_access'] is True
    assert paper['authors'][0] == {
        'name': 'Jane Doe', 'orcid': '0000-0002-1825-0097',
        'affiliation': 'Renewable Energy Wildlife Institute'}
    # A wrong ORCID check digit is dropped, not passed on.
    assert paper['authors'][1]['orcid'] == ''
    assert paper['authors'][2]['name'] == 'Prairie Consortium'
    assert paper['citation'].startswith('Jane Doe, Alex Smith and Prairie '
                                        'Consortium (2021).')


def test_to_paper_omits_unknown_fields():
    paper = crossref.to_paper({'title': ['Only a title']}, '10.1234/x')
    assert paper == {'doi': '10.1234/x', 'title': 'Only a title',
                     'open_access': False,
                     'citation': 'Only a title. https://doi.org/10.1234/x'}


def test_text_mining_licence_is_not_open_access():
    message = {'license': [{'URL': 'https://creativecommons.org/licenses/'
                                   'by/4.0/', 'content-version': 'tdm'}]}
    assert crossref.license_for(message) is None


class FakeResponse(object):
    def __init__(self, status, payload=None, bad_json=False):
        self.status_code = status
        self.payload = payload
        self.bad_json = bad_json

    def json(self):
        if self.bad_json:
            raise ValueError('not json')
        return self.payload


def test_fetch_work_sends_timeout_and_polite_user_agent():
    calls = []

    def get(url, headers=None, timeout=None):
        calls.append((url, headers, timeout))
        return FakeResponse(200, _work())

    message = crossref.fetch_work('10.1002/jwmg.22001',
                                  mailto='data@example.org', get=get)
    assert message['volume'] == '85'
    url, headers, timeout = calls[0]
    assert url == 'https://api.crossref.org/works/10.1002/jwmg.22001'
    assert timeout == 10
    assert 'mailto:data@example.org' in headers['User-Agent']


def test_fetch_work_without_mailto():
    assert 'mailto' not in crossref.user_agent(None)


def test_fetch_work_escapes_odd_dois():
    seen = []

    def get(url, **kwargs):
        seen.append(url)
        return FakeResponse(200, _work())

    crossref.fetch_work('10.1000/a b#c', get=get)
    assert seen[0].endswith('10.1000/a%20b%23c')


@pytest.mark.parametrize('response,error', [
    (FakeResponse(404), crossref.CrossrefNotFound),
    (FakeResponse(503), crossref.CrossrefError),
    (FakeResponse(200, bad_json=True), crossref.CrossrefError),
    (FakeResponse(200, {'message': 'nope'}), crossref.CrossrefError),
])
def test_fetch_work_errors(response, error):
    with pytest.raises(error):
        crossref.fetch_work('10.1234/x', get=lambda *a, **k: response)


def test_fetch_work_network_failure():
    def get(*args, **kwargs):
        raise OSError('timed out')

    with pytest.raises(crossref.CrossrefError):
        crossref.fetch_work('10.1234/x', get=get)
