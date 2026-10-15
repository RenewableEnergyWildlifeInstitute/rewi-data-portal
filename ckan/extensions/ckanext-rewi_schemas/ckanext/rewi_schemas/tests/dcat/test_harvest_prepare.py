# encoding: utf-8
"""Harvested record -> valid REWI dataset (plain Python parts of harvest.py)."""
import json

import pytest

from ckanext.rewi_schemas.dcat import harvest

from .conftest import read_fixture

SOURCE = 'https://data.example-wildlife.gov/catalog.ttl'


def _parsed_record(**overrides):
    """Roughly what dcat_us_3 + the scheming parse hand to before_create."""
    record = {
        'name': 'bat-fatalities',
        'title': 'Bat fatalities',
        'notes': 'Carcass searches.',
        'license_id': 'http://creativecommons.org/publicdomain/zero/1.0/',
        'tags': [{'name': 'bats'}, {'name': 'Lasiurus cinereus'},
                 {'name': 'taxon:Lasionycteris noctivagans'},
                 {'name': 'fatality/monitoring'}, {'name': 'x'},
                 {'name': 'BATS'}],
        'temporal_start': '2019-04-01',
        'temporal_end': '2020-10-31T00:00:00',
        'contact_name': 'Wind Wildlife Program',
        'contact_email': 'mailto:wind@example.gov',
        'rewi_states': ['wa', 'ZZ'],
        'rewi_taxa': ['Lasiurus cinereus'],
        'rewi_package_validation_status': 'success',
        'rewi_package_validated_at': '2020-01-01T00:00:00',
        'rewi_warehouse_load_id': '7',
        'extras': [
            {'key': 'guid', 'value': 'https://data.example.gov/ds/1'},
            {'key': 'identifier', 'value': 'https://doi.org/10.5066/P9EXAMPL'},
            {'key': 'spatial', 'value': json.dumps(
                {'type': 'Point', 'coordinates': [-119.5, 46.3]})},
        ],
        'resources': [{
            'url': 'https://data.example.gov/f.csv', 'url_type': 'upload',
            'validation_template': 'camtrap_dp_1_0_2/media',
            'schema': '{}', 'distribution_ref': 'https://x/d',
        }, {
            'access_url': 'https://data.example.gov/page', 'url': None,
        }],
    }
    record.update(overrides)
    return record


@pytest.fixture
def prepared():
    return harvest.prepare(
        _parsed_record(), SOURCE, owner_org='org-1',
        license_resolver=lambda v: {
            'http://creativecommons.org/publicdomain/zero/1.0/': 'cc-zero'
        }.get(v, v))


class TestPrepare:
    def test_rewi_harvest_contract(self, prepared):
        assert prepared['type'] == 'dataset'
        assert prepared['rewi_package_type'] == 'unvalidated'
        assert prepared['rewi_access_tier'] == 'public'
        assert prepared['private'] is False
        assert prepared['rewi_harvest_source'] == SOURCE
        assert prepared['owner_org'] == 'org-1'
        assert prepared['rewi_allow_aggregate_use'] is True
        assert prepared['rewi_location_precision'] == 'exact'

    def test_no_acknowledgement_and_no_pipeline_fields(self, prepared):
        for key in ('rewi_unvalidated_ack', 'rewi_package_validated_at',
                    'rewi_warehouse_load_id',
                    'rewi_package_validation_status'):
            assert key not in prepared

    def test_source_licence_is_kept(self, prepared):
        assert prepared['license_id'] == 'cc-zero'

    def test_unknown_licence_kept_verbatim(self):
        record = harvest.prepare(
            _parsed_record(license_id='https://example.org/lic'), SOURCE)
        assert record['license_id'] == 'https://example.org/lic'

    def test_missing_licence_gets_default(self):
        record = harvest.prepare(_parsed_record(license_id=''), SOURCE,
                                 default_license='other-open')
        assert record['license_id'] == 'other-open'

    def test_extras_that_are_schema_fields_move_to_root(self, prepared):
        assert json.loads(prepared['spatial'])['type'] == 'Point'
        assert [e['key'] for e in prepared['extras']] == ['guid', 'identifier']

    def test_root_value_wins_over_extra(self):
        record = harvest.prepare(_parsed_record(
            spatial=json.dumps({'type': 'Point', 'coordinates': [1, 2]})),
            SOURCE)
        assert json.loads(record['spatial'])['coordinates'] == [1, 2]

    def test_taxa_and_tags(self, prepared):
        assert prepared['rewi_taxa'] == ['Lasiurus cinereus',
                                         'Lasionycteris noctivagans']
        assert prepared['tags'] == [{'name': 'bats'},
                                    {'name': 'fatality monitoring'}]

    def test_states_normalised(self, prepared):
        assert prepared['rewi_states'] == ['WA']

    def test_dates(self, prepared):
        assert prepared['temporal_start'] == '2019-04-01'
        assert prepared['temporal_end'] == '2020-10-31'

    def test_contact(self, prepared):
        assert prepared['contact_email'] == 'wind@example.gov'
        record = harvest.prepare(_parsed_record(contact_email='nope'), SOURCE)
        assert 'contact_email' not in record

    def test_resources_are_links(self, prepared):
        first, second = prepared['resources']
        for key in ('url_type', 'validation_template'):
            assert key not in first
        assert first['schema'] == ''
        assert first['rewi_resource_role'] == second['rewi_resource_role'] \
            == 'blob'
        assert first['distribution_ref'] == 'https://x/d'
        assert second['url'] == 'https://data.example.gov/page'

    def test_title_fallback(self):
        record = harvest.prepare(_parsed_record(title=' '), SOURCE)
        assert record['title'] == 'bat-fatalities'

    def test_bad_geometry_dropped(self):
        record = harvest.prepare(_parsed_record(
            extras=[], spatial='POLYGON((0 0, 1 1))'), SOURCE)
        assert 'spatial' not in record

    def test_location_precision_falls_back_when_invalid(self):
        record = harvest.prepare(_parsed_record(), SOURCE,
                                 location_precision='nonsense')
        assert record['rewi_location_precision'] == 'exact'

    def test_idempotent(self, prepared):
        again = harvest.prepare(json.loads(json.dumps(prepared)), SOURCE,
                                owner_org='org-1')
        assert again == prepared

    def test_version_trimmed(self):
        record = harvest.prepare(_parsed_record(version='v' * 150), SOURCE)
        assert len(record['version']) == 100


class TestCleaners:
    @pytest.mark.parametrize('value,end,expected', [
        ('2019-04-01', False, '2019-04-01'),
        ('2020-10-31T00:00:00Z', True, '2020-10-31'),
        ('2015', False, '2015-01-01'),
        ('2015', True, '2015-12-31'),
        ('2016-02', True, '2016-02-29'),
        ('2016-02', False, '2016-02-01'),
        ('2016-13-01', False, None),
        ('2015-02-30', False, None),
        ('soon', False, None),
        (None, False, None),
    ])
    def test_clean_date(self, value, end, expected):
        assert harvest.clean_date(value, end=end) == expected

    @pytest.mark.parametrize('value,expected', [
        ('Odocoileus virginianus', 'Odocoileus virginianus'),
        ('taxon:Lynx rufus', 'taxon Lynx rufus'),
        ('a', None),
        ('  ', None),
        ('x' * 120, 'x' * 100),
    ])
    def test_clean_tag(self, value, expected):
        assert harvest.clean_tag(value) == expected

    def test_bbox_geometry(self):
        geom = json.loads(harvest.bbox_geometry('-107.5,41.0,-105.0,42.5'))
        assert geom['type'] == 'Polygon'
        assert geom['coordinates'][0][0] == [-107.5, 41.0]
        assert harvest.bbox_geometry('Wyoming') is None
        assert harvest.bbox_geometry('10,10,0,0') is None

    def test_clean_geometry(self):
        assert harvest.clean_geometry({'type': 'Point', 'coordinates': [1, 2]})
        assert harvest.clean_geometry('{"type": "Feature"}') is None
        assert harvest.clean_geometry('{"type": "Point"}') is None
        assert harvest.clean_geometry('not json') is None

    def test_as_list(self):
        assert harvest.as_list('["a", "b"]') == ['a', 'b']
        assert harvest.as_list('a, b') == ['a', 'b']
        assert harvest.as_list(None) == []
        assert harvest.as_list(['a', ' ']) == ['a']


class TestDataJson:
    @pytest.fixture
    def records(self):
        return json.loads(read_fixture('data.json'))['dataset']

    def test_eagles(self, records):
        out = harvest.from_datajson(records[0])
        assert json.loads(out['spatial'])['type'] == 'Polygon'
        assert out['temporal_start'] == '2018-03-01'
        assert out['temporal_end'] == '2019-11-30'
        assert out['license_id'] == \
            'https://creativecommons.org/publicdomain/zero/1.0/'
        assert out['contact_name'] == 'Eagle Team'
        assert out['contact_email'] == 'eagles@example-survey.gov'
        assert out['rewi_taxa'] == ['Aquila chrysaetos']
        assert 'rewi_states' not in out  # a bbox names no state
        assert 'doi' not in out

    def test_grouse(self, records):
        out = harvest.from_datajson(records[1])
        assert out['rewi_states'] == ['WY']
        assert 'spatial' not in out
        assert out['temporal_start'] == '2015-01-01'
        assert out['temporal_end'] == '2020-12-31'
        assert 'contact_email' not in out
        assert out['doi'] == '10.5066/f7exampl'

    def test_merge_keeps_converter_values(self, records):
        dataset = {'title': 'T', 'license_id': 'cc-by', 'extras': []}
        harvest.merge_datajson(dataset, records[1])
        assert dataset['license_id'] == 'cc-by'
        assert dataset['rewi_states'] == ['WY']
        assert {'key': 'doi', 'value': '10.5066/f7exampl'} in dataset['extras']

    def test_repeating_interval(self):
        assert harvest._temporal_bounds('R/2010-01-01/P1Y') == \
            ('2010-01-01', None)


class TestIdentifiers:
    def test_rows(self):
        rows = harvest.identifiers(_parsed_record(), harvest_guid='g-1')
        assert rows == [
            {'scheme': 'harvest_guid', 'value': 'g-1'},
            {'scheme': 'dct_identifier',
             'value': 'https://doi.org/10.5066/P9EXAMPL'},
            {'scheme': 'doi', 'value': '10.5066/p9exampl'},
        ]

    def test_falls_back_to_guid_extra(self):
        rows = harvest.identifiers({'extras': [{'key': 'guid', 'value': 'x'}]})
        assert rows == [{'scheme': 'harvest_guid', 'value': 'x'}]

    def test_empty(self):
        assert harvest.identifiers({}) == []
