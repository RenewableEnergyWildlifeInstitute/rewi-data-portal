# encoding: utf-8
"""packages.report_messages: frictionless reports in plain language.

The reports come from ckanext-validation's own ``validate_table``, the call
the upload form makes, so the tests break if a frictionless upgrade changes
the shape or wording the summariser relies on.
"""
import csv
import io
import json
import os

import pytest

jobs = pytest.importorskip('ckanext.validation.jobs')

from ckanext.rewi_schemas import registry  # noqa: E402
from ckanext.rewi_schemas.packages import report_messages  # noqa: E402
from ckanext.rewi_schemas.packages.report_messages import (  # noqa: E402
    format_example, summarize)

SCHEMAS = os.path.join(
    os.path.dirname(__file__), '..', '..', 'package_types',
    'rewi_observational_1_0_0', 'schemas')

SITES_HEADER = ('siteID,siteType,stateCode,countyFIPS,ecoregionL2,latitude,'
                'longitude,coordinateUncertainty_m,siteComments')
SITE_OK = 'SITE-A,solarFacility,CA,06071,10.2,35,-115,5,'


def _schema(table):
    with open(os.path.join(SCHEMAS, table + '-table-schema.json')) as fh:
        return json.load(fh)


def _summary(tmp_path, text, table='sites', name='sites.csv', fmt='csv'):
    path = tmp_path / name
    path.write_bytes(text if isinstance(text, bytes) else text.encode('utf-8'))
    schema = _schema(table)
    report = jobs.validate_table(str(path), _format=fmt, schema=schema)
    report = report.to_dict() if hasattr(report, 'to_dict') else report
    assert not report['valid']
    for task in report.get('tasks', []):
        task['place'] = name
    return summarize(report, schema, fmt)


def _sites(*rows):
    return '\n'.join((SITES_HEADER,) + rows) + '\n'


def _one_value_problem(summary):
    assert summary['file_problems'] == []
    assert summary['header_problems'] == []
    assert len(summary['value_problems']) == 1, summary['value_problems']
    return summary['value_problems'][0]


# -- values ---------------------------------------------------------------------

def test_enum_lists_the_allowed_values(tmp_path):
    message = _one_value_problem(_summary(tmp_path, _sites(
        'SITE-A,naturalArea,CA,06071,10.2,35,-115,5,')))
    assert message.startswith('siteType must be one of "solarFacility", ')
    assert 'or "transmission"' in message
    assert message.endswith('Found "naturalArea" (row 2).')


def test_out_of_range_names_the_limit(tmp_path):
    summary = _summary(tmp_path, _sites(
        'SITE-A,solarFacility,CA,06071,10.2,931.4,-115,5,',
        'SITE-B,solarFacility,CA,06071,10.2,120,-115,5,'))
    assert _one_value_problem(summary) == (
        'latitude must be at most 90. Found "931.4" (row 2) and '
        '"120" (row 3).')
    assert summary['headline'] == 'sites.csv has problems in 2 rows.'


def test_pattern_uses_the_schema_description_as_a_hint(tmp_path):
    message = _one_value_problem(_summary(tmp_path, _sites(
        'SITE-A,solarFacility,tx,06071,10.2,35,-115,5,')))
    assert message == (
        'stateCode is not in the expected form (two-letter US postal code '
        'of the state or territory the site is in, e.g. CA). '
        'Found "tx" (row 2).')
    assert '^[A-Z]' not in message


def test_required_names_the_rows(tmp_path):
    message = _one_value_problem(_summary(tmp_path, _sites(
        SITE_OK, 'SITE-B,solarFacility,CA,06071,,35,-115,5,')))
    assert message == 'ecoregionL2 is required but is empty in row 3.'


def test_repeated_key_is_reported_once(tmp_path):
    message = _one_value_problem(_summary(tmp_path, _sites(SITE_OK, SITE_OK)))
    assert message == ('siteID must be unique, but values repeat: '
                       '"SITE-A" in row 3 (first used in row 2).')


@pytest.mark.parametrize('cell,expected', [
    ('ten', 'coordinateUncertainty_m must be a number (e.g. 1234.5). '
            'Found "ten" (row 2).'),
    ('1,5', 'coordinateUncertainty_m must be a number (e.g. 1234.5). '
            'Found "1,5" (row 2). Use a dot for decimals and leave out '
            'thousands separators.'),
])
def test_number_type(tmp_path, cell, expected):
    row = 'SITE-A,solarFacility,CA,06071,10.2,35,-115,"{}",'.format(cell)
    assert _one_value_problem(_summary(tmp_path, _sites(row))) == expected


def test_types_say_what_a_value_looks_like(tmp_path):
    header = ('surveyID,samplingLocationID,eventStart,eventEnd,'
              'searchDuration_min,observerCount,surveyStatus,'
              'detectionsRecorded,primaryObserverID,secondaryObserverIDs,'
              'proportionSearched,searchedArea_m2,areaReductionReason,'
              'surveyComments')
    row = ('SURV-001,LOC-T01,2023-03-02 07:30,2023-03-02T07:45:00-08:00,14,'
           '2.5,completed,yes,TECH-01,TECH-02,1,,,')
    summary = _summary(tmp_path, header + '\n' + row + '\n',
                       table='surveys', name='surveys.csv')
    assert summary['value_problems'] == [
        'eventStart must be a date and time with a UTC offset, like '
        '2024-03-15T07:30:00-08:00. Found "2023-03-02 07:30" (row 2).',
        'observerCount must be a whole number (e.g. 12). '
        'Found "2.5" (row 2).',
        'detectionsRecorded must be true or false. Found "yes" (row 2).',
    ]


def test_row_shape_problems_drop_their_knock_on_errors(tmp_path):
    summary = _summary(tmp_path, _sites(
        SITE_OK,
        ',,,,,,,,',
        'SITE-C,solarFacility,CA,06071,10.2,35,-115,5,extra,cell',
        'SITE-D,solarFacility'))
    assert summary['value_problems'] == [
        'Row 3 is empty. Delete blank rows.',
        'Row 4 has more values than there are columns. Check for an extra '
        'comma, or put values that contain commas in double quotes.',
        'Row 5 has fewer values than the 9 columns in the heading row. '
        'Check for missing commas or a line break inside a value.',
    ]


def test_many_groups_are_capped(tmp_path, monkeypatch):
    monkeypatch.setattr(report_messages, 'MAX_GROUPS', 2)
    summary = _summary(tmp_path, _sites(
        'SITE-A,naturalArea,tx,06071,10.2,931.4,-115,5,'))
    assert len(summary['value_problems']) == 2
    assert summary['hidden_count'] == 1


def test_long_row_lists_are_shortened(tmp_path):
    rows = ['SITE-{},solarFacility,CA,06071,10.2,99,-115,5,'.format(i)
            for i in range(8)]
    message = _one_value_problem(_summary(tmp_path, _sites(*rows)))
    assert message == ('latitude must be at most 90. '
                       'Found "99" (rows 2, 3, 4, 5, 6 and 3 more).')



def test_self_reference_names_both_columns(tmp_path):
    with open(os.path.join(SCHEMAS, '..', 'example',
                           'sampling_locations.csv')) as fh:
        rows = list(csv.reader(fh))
    rows[1][rows[0].index('parentSamplingLocationID')] = 'NO-SUCH'
    buf = io.StringIO()
    csv.writer(buf, lineterminator='\n').writerows(rows)
    summary = _summary(tmp_path, buf.getvalue(), table='sampling_locations',
                       name='sampling_locations.csv')
    assert summary['value_problems'] == [
        'parentSamplingLocationID must match a samplingLocationID in this '
        'file. Found "NO-SUCH" (row 2).']


COMPOSITE = {
    'fields': [{'name': 'a', 'type': 'string'},
               {'name': 'b', 'type': 'string',
                'constraints': {'required': True}}],
    'primaryKey': ['a', 'b'],
}


def _composite_summary(tmp_path, text):
    path = tmp_path / 'pairs.csv'
    path.write_text(text)
    report = jobs.validate_table(str(path), _format='csv',
                                 schema=json.loads(json.dumps(COMPOSITE)))
    report = report.to_dict() if hasattr(report, 'to_dict') else report
    return summarize(report, COMPOSITE, 'csv')


def test_repeated_composite_key_names_the_rows(tmp_path):
    summary = _composite_summary(tmp_path, 'a,b\nx,1\ny,1\nx,1\n')
    assert summary['value_problems'] == [
        'Each row needs a different combination of a and b, but row 4 '
        'repeats row 2.']


def test_empty_key_cell_is_reported_once(tmp_path):
    summary = _composite_summary(tmp_path, 'a,b\nx,1\ny,\n')
    assert summary['value_problems'] == ['b is required but is empty in row 3.']


# -- the heading row --------------------------------------------------------------

def test_renamed_and_missing_columns_hide_value_problems(tmp_path):
    summary = _summary(tmp_path, (
        'siteID,siteKind,stateCode,ecoregionL2,latitude,longitude,'
        'coordinateUncertainty_m,siteComments,notes\n'
        'SITE-A,solarFacility,CA,10.2,35,-115,5,,\n'))
    assert summary['headline'] == (
        'The column headings in sites.csv do not match the template.')
    assert summary['header_problems'][:3] == [
        'The file is missing these columns: siteType and countyFIPS.',
        'The file has columns the template does not expect: "siteKind" '
        'and "notes".',
        "If a column was renamed, change its heading back to the "
        "template's name.",
    ]
    assert summary['header_problems'][-1].startswith(
        'The heading row must be, in this order: siteID, siteType, ')
    assert summary['value_problems'] == []
    assert summary['hidden_count'] > 0


def test_columns_out_of_order(tmp_path):
    names = SITES_HEADER.split(',')
    names[0], names[1] = names[1], names[0]
    summary = _summary(tmp_path, ','.join(names) + '\n'
                       'solarFacility,SITE-A,CA,06071,10.2,35,-115,5,\n')
    assert summary['header_problems'][0] == (
        'The columns are all there but in a different order.')


# -- the file itself ----------------------------------------------------------------

def test_empty_file(tmp_path):
    summary = _summary(tmp_path, b'')
    assert summary['headline'] == 'sites.csv could not be checked.'
    assert summary['file_problems'] == ['The file is empty.']


def test_binary_file(tmp_path):
    summary = _summary(tmp_path, b'PK\x03\x04\x14\x00\x00\x00junk\xff\xfe\x00')
    assert summary['file_problems'][0].startswith(
        'The file does not look like CSV text.')


# -- pieces --------------------------------------------------------------------------

def test_scheme_error_is_explained():
    report = {'valid': False, 'tasks': [{'place': 'sites.csv', 'errors': [{
        'type': 'scheme-error',
        'note': '[Errno 2] No such file or directory: /var/lib/ckan/x'}]}]}
    summary = summarize(report)
    assert summary['file_problems'] == [
        'The file could not be opened for checking. Try uploading it again; '
        'if this keeps happening, tell the portal team.']
    assert '/var/lib' not in json.dumps(summary)


def test_without_a_schema_header_errors_are_described_one_by_one():
    report = {'valid': False, 'tasks': [{'place': 'x.csv', 'labels': ['a'],
                                         'errors': [{
        'type': 'incorrect-label', 'fieldNumber': 1, 'label': 'a',
        'fieldName': 'b'}]}]}
    assert summarize(report)['header_problems'] == [
        'Column 1 is headed "a" but should be "b".']


@pytest.mark.parametrize('fmt,expected', [
    ('%Y-%m-%d', '2024-03-15'),
    ('%Y-%m-%dT%H:%M:%S%z', '2024-03-15T07:30:00-08:00'),
    ('default', None),
    ('', None),
])
def test_format_example(fmt, expected):
    assert format_example(fmt) == expected


# -- every table of every registered profile -----------------------------------------

def _all_tables():
    for type_key, ptype in sorted(registry.ensure_loaded().items()):
        for role, resource in sorted(ptype.resources.items()):
            text = resource.descriptor_text()
            if text:
                yield pytest.param(json.loads(text), id='{}/{}'.format(type_key, role))


def _bad_value(field):
    """A value breaking the field's type or its first constraint, or None."""
    kind = field.get('type', 'string')
    constraints = field.get('constraints', {})
    if kind in ('number', 'integer', 'date', 'datetime', 'boolean', 'object'):
        return 'notvalid'
    if 'enum' in constraints:
        return 'zzz-not-allowed'
    if 'pattern' in constraints:
        return '!! bad'
    if constraints.get('required'):
        return ''
    return None


@pytest.mark.parametrize('schema', list(_all_tables()))
def test_every_table_gets_plain_messages(tmp_path, schema):
    """Every kind of mistake, in every table the portal accepts, is
    summarised without crashing and without frictionless' raw notes
    (``constraint "pattern" is ...``, ``type is "number/default"``)."""
    header = [f['name'] for f in schema['fields']]
    row = [_bad_value(f) or 'x' for f in schema['fields']]
    files = {
        'values': [header, row, row],
        'short and blank rows': [header, row[:2], [''] * len(header)],
        'heading': [header[1:], row[1:]],
    }
    for label, rows in files.items():
        path = tmp_path / 'table.csv'
        buf = io.StringIO()
        csv.writer(buf, lineterminator='\n').writerows(rows)
        path.write_text(buf.getvalue())
        report = jobs.validate_table(str(path), _format='csv',
                                     schema=json.loads(json.dumps(schema)))
        report = report.to_dict() if hasattr(report, 'to_dict') else report
        assert not report['valid'], label
        summary = summarize(report, schema, 'csv')
        messages = (summary['file_problems'] + summary['header_problems']
                    + summary['value_problems'])
        assert messages, label
        for message in messages:
            assert 'constraint "' not in message, (label, message)
            assert 'type is "' not in message, (label, message)
            assert 'lookup table' not in message, (label, message)
