# encoding: utf-8
"""crosswalk.yaml and its loader (plain Python, no CKAN needed)."""
import ast
import os
import textwrap

import pytest

from ckanext.rewi_schemas.dcat import crosswalk

DCAT_DIR = os.path.dirname(crosswalk.__file__)
BASE = 'https://data.rewi.test'


@pytest.fixture(scope='module')
def cw():
    return crosswalk.load()


def _profile_methods():
    """Method names of RewiDCATProfile, read from source so this test does
    not import CKAN."""
    with open(os.path.join(DCAT_DIR, 'profiles.py'), encoding='utf-8') as fh:
        tree = ast.parse(fh.read())
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == 'RewiDCATProfile':
            return {n.name for n in node.body if isinstance(n, ast.FunctionDef)}
    raise AssertionError('RewiDCATProfile not found')


def test_every_row_has_the_documented_columns(cw):
    for row in cw.rows:
        for column in crosswalk.REQUIRED_COLUMNS:
            assert getattr(row, column).strip(), (row.rewi_field, column)


def test_every_handler_is_implemented_both_ways(cw):
    methods = _profile_methods()
    for row in cw.handled_rows():
        assert '_export_' + row.handler in methods, row.handler
        assert '_parse_' + row.handler in methods, row.handler


def test_every_known_handler_is_used(cw):
    assert {r.handler for r in cw.handled_rows()} == crosswalk.KNOWN_HANDLERS


@pytest.mark.parametrize('field', [
    # The rows of the architecture.md section 9 table.
    'rewi_access_tier', 'rewi_package_type', 'research_project',
    'related_datasets (paper)', 'doi', 'spatial', 'rewi_states',
    'temporal_start / temporal_end', 'rewi_taxa',
    'rewi_package_validation_status', 'resource url (tier ≠ public)',
])
def test_section_9_rows_are_present(cw, field):
    assert field in [r.rewi_field for r in cw.rows]


def test_predicates_match_architecture(cw):
    expected = {
        'access_tier': 'http://purl.org/dc/terms/accessRights',
        'package_type': 'http://purl.org/dc/terms/conformsTo',
        'research_project': 'http://purl.org/dc/terms/isPartOf',
        'related_datasets': 'http://purl.org/dc/terms/isReferencedBy',
        'paper_type': 'http://schema.org/ScholarlyArticle',
        'doi': 'http://www.w3.org/ns/adms#identifier',
        'states': 'http://purl.org/dc/terms/spatial',
        'taxa': 'http://www.w3.org/ns/dcat#keyword',
        'validation_status': 'http://www.w3.org/ns/dqv#hasQualityAnnotation',
        'restricted_distribution': 'http://www.w3.org/ns/dcat#downloadURL',
    }
    for handler, iri in expected.items():
        assert cw.expand(cw.row(handler).predicate) == iri, handler


def test_tiers_use_the_eu_access_right_authority(cw):
    values = cw.row('access_tier').get('values')
    authority = 'http://publications.europa.eu/resource/authority/access-right/'
    assert values['public'] == authority + 'PUBLIC'
    assert values['meta_only'] == authority + 'RESTRICTED'


def test_restricted_distribution_templates(cw):
    templates = cw.row('restricted_distribution').get('templates')
    assert templates['meta_only'] == '{base}/dataset/{id}/request-access'
    assert templates['default'] == '{base}/dataset/{id}'


def test_roundtrip_fields(cw):
    fields = cw.roundtrip_fields()
    for name in ('rewi_access_tier', 'rewi_package_type', 'research_project',
                 'related_datasets', 'doi', 'rewi_states', 'rewi_taxa',
                 'rewi_package_validation_status', 'temporal_start',
                 'temporal_end', 'license_id', 'title', 'notes'):
        assert name in fields
    assert 'related_datasets (paper)' not in fields


def test_expand(cw):
    assert cw.expand('dct:title') == 'http://purl.org/dc/terms/title'
    assert cw.expand('http://x.org/a') == 'http://x.org/a'
    with pytest.raises(crosswalk.CrosswalkError):
        cw.expand('nope:thing')


class TestUris:
    def test_record_uris(self, cw):
        assert cw.uri('dataset', BASE + '/', id='abc') == BASE + '/dataset/abc'
        assert cw.uri('project', BASE, name='p') == BASE + '/project/p'
        assert cw.uri('paper', BASE, name='x') == BASE + '/paper/x'

    @pytest.mark.parametrize('uri,expected', [
        (BASE + '/project/solar-2024', ('project', 'solar-2024')),
        ('http://data.rewi.test/project/solar-2024/', ('project',
                                                       'solar-2024')),
        (BASE + '/dataset/1234', ('dataset', '1234')),
        (BASE + '/paper/smith-2023', ('paper', 'smith-2023')),
        (BASE + '/package-types/camtrap_dp_1_0_2',
         ('package_type', 'camtrap_dp_1_0_2')),
        ('https://other.portal/project/solar-2024', None),
        (BASE + '/project/a/b', None),
        (BASE + '/project/', None),
        ('', None),
    ])
    def test_match_uri(self, cw, uri, expected):
        assert cw.match_uri(uri, BASE) == expected


class TestLicences:
    REGISTER = {
        'cc-by': {'url': 'https://creativecommons.org/licenses/by/4.0/',
                  'title': 'Creative Commons Attribution 4.0'},
        'cc-zero': {'url': 'http://www.opendefinition.org/licenses/cc-zero',
                    'title': 'Creative Commons CCZero'},
        'notspecified': {'url': '', 'title': 'License not specified'},
    }

    @pytest.mark.parametrize('value,expected', [
        ('cc-by', 'cc-by'),
        ('http://creativecommons.org/licenses/by/4.0', 'cc-by'),
        ('https://www.creativecommons.org/licenses/by/4.0/legalcode', 'cc-by'),
        ('Creative Commons CCZero', 'cc-zero'),
        ('http://creativecommons.org/publicdomain/zero/1.0/', 'cc-zero'),
        ('https://spdx.org/licenses/CC0-1.0', 'cc-zero'),
        ('http://www.usa.gov/publicdomain/label/1.0/', 'other-pd'),
        ('https://example.org/our-licence', 'https://example.org/our-licence'),
        ('', ''),
        (None, ''),
    ])
    def test_license_id_for(self, value, expected):
        assert crosswalk.license_id_for(value, self.REGISTER) == expected

    def test_normalize_license_url(self):
        assert crosswalk.normalize_license_url(
            'HTTPS://www.CreativeCommons.org/licenses/by/4.0/legalcode#x') == \
            'creativecommons.org/licenses/by/4.0'


class TestMarkdown:
    def test_renders_every_row(self, cw):
        text = crosswalk.render_markdown(cw)
        assert text.startswith('# DCAT crosswalk')
        assert 'Do not edit by hand' in text
        table = [line for line in text.splitlines()
                 if line.startswith('| `')]
        for row in cw.rows:
            assert any(line.startswith('| `{}` |'.format(
                crosswalk._cell(row.rewi_field))) for line in table), \
                row.rewi_field

    def test_handled_by(self, cw):
        lines = crosswalk.render_markdown(cw).splitlines()

        def line(field):
            (found,) = [x for x in lines if x.startswith('| `{}` |'.format(
                crosswalk._cell(field)))]
            return found

        assert '| `rewi_dcat:access_tier` |' in line('rewi_access_tier')
        assert '| `dcat_us_3` |' in line('title')
        assert '| never published |' in line(
            'rewi_spatial_exact / rewi_allow_aggregate_use / '
            'rewi_location_precision')

    def test_cells_are_single_line_and_escaped(self):
        assert crosswalk._cell('a |\n b') == 'a \\| b'

    def test_is_deterministic(self, cw):
        assert crosswalk.render_markdown(cw) == crosswalk.render_markdown(cw)


class TestMalformed:
    HEAD = textwrap.dedent("""\
        version: 1
        prefixes: {dct: 'http://purl.org/dc/terms/'}
        uris:
          dataset: '{base}/dataset/{id}'
          project: '{base}/project/{name}'
          paper: '{base}/paper/{name}'
          package_type: '{base}/package-types/{key}'
        rows:
        """)
    ROW = ("  - {rewi_field: f, dcat_us_3: a, dcat_ap_3: b, schema_org: c, "
           "notes: d%s}\n")

    def _load(self, tmp_path, text):
        path = tmp_path / 'cw.yaml'
        path.write_text(text, encoding='utf-8')
        return crosswalk.load(str(path))

    def test_minimal_file_loads(self, tmp_path):
        cw = self._load(tmp_path, self.HEAD + self.ROW % '')
        assert len(cw.rows) == 1

    @pytest.mark.parametrize('extra,message', [
        (', handler: nonsense, predicate: dct:x', 'unknown handler'),
        (', handler: doi', 'no predicate'),
        (', handler: doi, predicate: zzz:x', 'unknown prefix'),
    ])
    def test_bad_rows(self, tmp_path, extra, message):
        with pytest.raises(crosswalk.CrosswalkError, match=message):
            self._load(tmp_path, self.HEAD + self.ROW % extra)

    def test_missing_column(self, tmp_path):
        text = self.HEAD + ("  - {rewi_field: f, dcat_us_3: a, dcat_ap_3: b, "
                            "schema_org: c}\n")
        with pytest.raises(crosswalk.CrosswalkError, match='lacks notes'):
            self._load(tmp_path, text)

    def test_duplicate_handler(self, tmp_path):
        row = self.ROW % ', handler: doi, predicate: dct:x'
        with pytest.raises(crosswalk.CrosswalkError, match='twice'):
            self._load(tmp_path, self.HEAD + row + row)

    def test_missing_uris(self, tmp_path):
        text = self.HEAD.replace("  paper: '{base}/paper/{name}'\n", '')
        with pytest.raises(crosswalk.CrosswalkError, match='paper'):
            self._load(tmp_path, text + self.ROW % '')

    def test_wrong_version(self, tmp_path):
        with pytest.raises(crosswalk.CrosswalkError, match='version'):
            self._load(tmp_path, self.HEAD.replace('version: 1',
                                                   'version: 2'))
