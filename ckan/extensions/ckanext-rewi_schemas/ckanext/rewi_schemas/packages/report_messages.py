"""Turn a frictionless validation report into messages a data provider can act on.

ckanext-validation checks an uploaded file against its table schema before
the file is stored and, when the file is invalid, raises the whole
frictionless report as the ``validation`` form error. Shown as is, that is a
Python dict full of regular expressions and ``type is "number/default"``.

``summarize`` rewrites the report in plain language:

* Problems with the file itself (empty, not text, unreadable) come first,
  since nothing else can be checked until they are fixed.
* A heading row that does not match the template is described once, as
  missing, unexpected, duplicated or misplaced columns, and the value
  problems are held back: frictionless matches columns by position, so one
  missing column makes every later column look wrong.
* Value problems are grouped by column and kind ("latitude must be at most
  90: 931.4 in row 2, 120 in row 9"), with the column's description from
  the schema as a hint, and knock-on errors are dropped (a short row is
  reported once, not once per missing value).

Everything here is plain Python on dicts, so it can be tested and reused
(the upload form now, package validation reports later) without CKAN.
"""
import datetime
import re
from typing import Any, Dict, Iterable, List, Optional, Tuple

#: Most rows quoted in one message before "and N more".
MAX_ROWS = 5
#: Most distinct bad values quoted in one message.
MAX_VALUES = 3
#: Most value-problem groups shown before the rest are counted.
MAX_GROUPS = 25

HEADER_ERRORS = frozenset({
    'incorrect-label', 'missing-label', 'extra-label', 'duplicate-label',
    'blank-label', 'blank-header', 'header-error', 'label-error',
})
FILE_ERRORS = frozenset({
    'source-error', 'scheme-error', 'format-error', 'encoding-error',
    'compression-error', 'hash-count', 'byte-count', 'field-count',
    'row-count', 'schema-error', 'resource-error', 'package-error',
    'checksum-error', 'dialect-error', 'general-error', 'task-error',
})

_CONSTRAINT_NOTE = re.compile(r'constraint "(\w+)" is "(.*)"\s*$', re.S)
_TYPE_NOTE = re.compile(r'type is "(\w+)/(.*)"\s*$', re.S)
_SAME_ROW_NOTE = re.compile(r'row at position "?(\d+)"?')

# A fixed moment used to show a date/time format as an example.
_EXAMPLE_MOMENT = datetime.datetime(
    2024, 3, 15, 7, 30, 0,
    tzinfo=datetime.timezone(datetime.timedelta(hours=-8)))


# -- small text helpers ------------------------------------------------------

def _quote(value: Any) -> str:
    text = '' if value is None else str(value)
    if len(text) > 40:
        text = text[:37] + '...'
    return '"{}"'.format(text)


def _join(items: List[str], conjunction: str = 'and') -> str:
    if len(items) <= 1:
        return ''.join(items)
    return '{} {} {}'.format(', '.join(items[:-1]), conjunction, items[-1])


def _plural(count: int, word: str, plural: Optional[str] = None) -> str:
    return '{} {}'.format(count, word if count == 1 else (plural or word + 's'))


def _rows_text(rows: Iterable[int]) -> str:
    """"row 4", "rows 2, 5 and 9", "rows 2, 3, 4, 5, 6 and 12 more"."""
    rows = sorted(set(r for r in rows if r is not None))
    if not rows:
        return ''
    if len(rows) == 1:
        return 'row {}'.format(rows[0])
    shown = [str(r) for r in rows[:MAX_ROWS]]
    rest = len(rows) - len(shown)
    if rest:
        return 'rows {} and {} more'.format(', '.join(shown), rest)
    return 'rows ' + _join(shown)


def _first_sentence(text: Optional[str], limit: int = 160) -> str:
    """The first sentence of a schema description, as a short hint."""
    if not text:
        return ''
    sentence = re.split(r'(?<=[.!?])(?<!e\.g\.)(?<!i\.e\.)\s', text.strip(), maxsplit=1)[0].rstrip('.')
    if len(sentence) > limit:
        sentence = sentence[:limit - 3].rstrip() + '...'
    return sentence[0].lower() + sentence[1:] if sentence[:2].istitle() else sentence


def _number(text: str) -> str:
    """Drop a trailing ".0" so 90.0 reads as 90."""
    try:
        value = float(text)
    except (TypeError, ValueError):
        return text
    return str(int(value)) if value.is_integer() else text


def format_example(fmt: str) -> Optional[str]:
    """An example value for a strftime-style format, or None."""
    if not fmt or '%' not in fmt:
        return None
    try:
        return _EXAMPLE_MOMENT.strftime(fmt).replace('-0800', '-08:00')
    except ValueError:
        return None


def _type_expectation(field_type: str, fmt: str) -> str:
    """What a value of this frictionless type and format looks like."""
    fmt = '' if fmt in ('default', 'any', None) else fmt
    example = format_example(fmt)
    if field_type == 'number':
        return 'a number (e.g. 1234.5)'
    if field_type == 'integer':
        return 'a whole number (e.g. 12)'
    if field_type == 'boolean':
        return 'true or false'
    if field_type == 'date':
        return 'a date like {}'.format(example or '2024-03-15 (YYYY-MM-DD)')
    if field_type == 'datetime':
        if example and fmt.endswith('%z'):
            return ('a date and time with a UTC offset, like {}'
                    .format(example))
        return 'a date and time like {}'.format(
            example or '2024-03-15T07:30:00Z')
    if field_type == 'time':
        return 'a time like {}'.format(example or '07:30:00')
    if field_type == 'year':
        return 'a four-digit year (e.g. 2024)'
    if field_type == 'yearmonth':
        return 'a year and month like 2024-03'
    if field_type == 'duration':
        return 'an ISO 8601 duration like PT15M'
    if field_type in ('geopoint',):
        return 'a point written as "longitude, latitude"'
    if field_type in ('object', 'array', 'geojson'):
        return 'valid JSON'
    return 'a value of type {}'.format(field_type)


# -- schema ------------------------------------------------------------------

def _fields_by_name(schema: Optional[Dict[str, Any]]) -> Dict[str, Dict]:
    if not isinstance(schema, dict):
        return {}
    return {f.get('name'): f for f in schema.get('fields') or []
            if isinstance(f, dict) and f.get('name')}


def _primary_key(schema: Optional[Dict[str, Any]]) -> List[str]:
    key = schema.get('primaryKey') if isinstance(schema, dict) else None
    if isinstance(key, str):
        return [key]
    return list(key) if isinstance(key, list) else []


# -- the heading row ---------------------------------------------------------

def _header_messages(task: Dict[str, Any], errors: List[Dict[str, Any]],
                     schema: Optional[Dict[str, Any]]) -> List[str]:
    """Describe what is wrong with the heading row, as a few sentences."""
    expected = [f.get('name') for f in (schema or {}).get('fields') or []
                if isinstance(f, dict)] if isinstance(schema, dict) else []
    found = list(task.get('labels') or [])
    messages = []

    if expected and found:
        found_set = set(found)
        expected_set = set(expected)
        missing = [name for name in expected if name not in found_set]
        unexpected = [label for label in found
                      if label and label not in expected_set]
        blanks = [i + 1 for i, label in enumerate(found) if not label]
        dupes = sorted({label for label in found
                        if label and found.count(label) > 1})
        if missing:
            messages.append('The file is missing {}: {}.'.format(
                'this column' if len(missing) == 1 else 'these columns',
                _join(missing)))
        if unexpected:
            messages.append('The file has {} the template does not '
                            'expect: {}.'.format(
                                'a column' if len(unexpected) == 1
                                else 'columns',
                                _join([_quote(u) for u in unexpected])))
            if missing:
                messages.append('If a column was renamed, change its '
                                'heading back to the template\'s name.')
        if dupes:
            messages.append('These headings appear more than once: {}.'
                            .format(_join(dupes)))
        if blanks:
            messages.append('{} no heading.'.format(
                'Column {} has'.format(blanks[0]) if len(blanks) == 1
                else 'Columns {} have'.format(_join([str(b) for b in blanks]))))
        if not (missing or unexpected or dupes or blanks):
            messages.append('The columns are all there but in a different '
                            'order.')
        messages.append('The heading row must be, in this order: {}.'
                        .format(', '.join(expected)))
        return messages

    # No schema to compare against: describe each error on its own.
    for error in errors:
        kind = error.get('type')
        label = error.get('label')
        if kind == 'incorrect-label':
            messages.append('Column {} is headed {} but should be {}.'.format(
                error.get('fieldNumber'), _quote(label), _quote(error.get('fieldName'))))
        elif kind == 'missing-label':
            messages.append('The file is missing the column {}.'.format(
                _quote(error.get('fieldName'))))
        elif kind == 'extra-label':
            messages.append('Column {} ({}) is not in the template.'.format(
                error.get('fieldNumber'), _quote(label)))
        elif kind == 'duplicate-label':
            messages.append('The heading {} appears more than once.'.format(
                _quote(label)))
        elif kind in ('blank-label', 'blank-header'):
            messages.append('Column {} has no heading.'.format(
                error.get('fieldNumber')))
        else:
            messages.append(error.get('message') or kind)
    return messages


# -- problems with the file itself --------------------------------------------

def _file_message(error: Dict[str, Any], file_format: str) -> str:
    kind = error.get('type')
    note = (error.get('note') or '').lower()
    if 'empty' in note:
        return 'The file is empty.'
    if 'nul' in note or kind == 'encoding-error' and 'decode' in note:
        return ('The file does not look like {} text. If it is a '
                'spreadsheet, either choose the matching format (XLSX or '
                'XLS) or save it as "CSV UTF-8" and upload that.'
                .format(file_format.upper() or 'CSV'))
    if kind == 'encoding-error':
        return ('The file\'s text encoding could not be read. Save it as '
                '"CSV UTF-8" and upload it again.')
    if kind == 'format-error':
        return ('The file could not be read as {}. Check that the format '
                'matches the file.'.format(file_format.upper() or 'the chosen format'))
    if kind == 'scheme-error':
        return ('The file could not be opened for checking. Try uploading '
                'it again; if this keeps happening, tell the portal team.')
    message = error.get('message') or error.get('note') or kind
    return 'The file could not be checked: {}'.format(message)


# -- value problems ----------------------------------------------------------

def _constraint(error: Dict[str, Any]) -> Tuple[str, str]:
    match = _CONSTRAINT_NOTE.match(error.get('note') or '')
    return (match.group(1), match.group(2)) if match else ('', '')


def _group_key(error: Dict[str, Any]) -> Tuple:
    kind = error.get('type')
    if kind == 'constraint-error':
        return (error.get('fieldName'), kind, _constraint(error)[0])
    if kind == 'foreign-key':
        return (tuple(error.get('fieldNames') or ()), kind,
                error.get('referenceName') or '',
                tuple(error.get('referenceFieldNames') or ()))
    if kind in ('blank-row', 'extra-cell', 'missing-cell', 'primary-key',
                'duplicate-row', 'row-constraint'):
        return (None, kind)
    return (error.get('fieldName'), kind)


def _examples(errors: List[Dict[str, Any]]) -> str:
    """'"naturalArea" (row 2), "x" (rows 4 and 7)': distinct values, capped."""
    by_value: Dict[str, List[int]] = {}
    for error in errors:
        by_value.setdefault(error.get('cell') or '', []).append(error.get('rowNumber'))
    parts = ['{} ({})'.format(_quote(value), _rows_text(rows))
             for value, rows in list(by_value.items())[:MAX_VALUES]]
    rest = len(by_value) - len(parts)
    text = _join(parts)
    if rest:
        text += ', and {} other {}'.format(rest, 'value' if rest == 1 else 'values')
    return text


def _value_message(key: Tuple, errors: List[Dict[str, Any]],
                   fields: Dict[str, Dict], total_columns: int,
                   schema: Optional[Dict[str, Any]] = None) -> str:
    """One sentence for a group of errors sharing column and kind."""
    first = errors[0]
    kind = key[1]
    column = key[0]
    rows = [e.get('rowNumber') for e in errors]
    field = fields.get(column or '', {})

    if kind == 'constraint-error':
        name, value = _constraint(first)
        if name == 'required':
            return '{} is required but is empty in {}.'.format(column, _rows_text(rows))
        if name == 'enum':
            allowed = field.get('constraints', {}).get('enum') or []
            allowed_text = _join([_quote(a) for a in allowed], 'or') if allowed else value
            return '{} must be one of {}. Found {}.'.format(
                column, allowed_text, _examples(errors))
        if name in ('minimum', 'exclusiveMinimum'):
            return '{} must be {} {}. Found {}.'.format(
                column, 'at least' if name == 'minimum' else 'more than',
                _number(value), _examples(errors))
        if name in ('maximum', 'exclusiveMaximum'):
            return '{} must be {} {}. Found {}.'.format(
                column, 'at most' if name == 'maximum' else 'less than',
                _number(value), _examples(errors))
        if name == 'minLength':
            return '{} must be at least {} long. Found {}.'.format(
                column, _plural(int(float(value)), 'character'), _examples(errors))
        if name == 'maxLength':
            return '{} must be at most {} long. Found {}.'.format(
                column, _plural(int(float(value)), 'character'), _examples(errors))
        if name == 'pattern':
            hint = _first_sentence(field.get('description'))
            return '{} is not in the expected form{}. Found {}.'.format(
                column, ' ({})'.format(hint) if hint else '', _examples(errors))
        if name == 'unique':
            return '{} must be unique. Repeated {}.'.format(column, _examples(errors))
        return '{} breaks the rule "{} {}". Found {}.'.format(
            column, name, value, _examples(errors))

    if kind == 'type-error':
        match = _TYPE_NOTE.match(first.get('note') or '')
        field_type, fmt = (match.group(1), match.group(2)) if match else (
            field.get('type', ''), field.get('format', ''))
        message = '{} must be {}. Found {}.'.format(
            column, _type_expectation(field_type, fmt), _examples(errors))
        if field_type in ('number', 'integer') and any(
                ',' in (e.get('cell') or '') for e in errors):
            message += (' Use a dot for decimals and leave out thousands '
                        'separators.')
        return message

    if kind == 'unique-error':
        firsts = []
        for error in errors[:MAX_VALUES]:
            match = _SAME_ROW_NOTE.search(error.get('note') or '')
            firsts.append('{} in row {}{}'.format(
                _quote(error.get('cell')), error.get('rowNumber'),
                ' (first used in row {})'.format(match.group(1)) if match else ''))
        rest = len(errors) - len(firsts)
        return '{} must be unique, but values repeat: {}{}.'.format(
            column, _join(firsts),
            ', and {} more'.format(rest) if rest else '')

    if kind == 'blank-row':
        return '{} {} empty. Delete blank rows.'.format(
            _rows_text(rows).capitalize(), 'is' if len(set(rows)) == 1 else 'are')
    if kind == 'missing-cell':
        return ('{} {} fewer values than the {} columns in the heading row. '
                'Check for missing commas or a line break inside a value.'
                .format(_rows_text(rows).capitalize(),
                        'has' if len(set(rows)) == 1 else 'have',
                        total_columns or 'template\'s'))
    if kind == 'extra-cell':
        return ('{} {} more values than there are columns. Check for an '
                'extra comma, or put values that contain commas in double '
                'quotes.'.format(_rows_text(rows).capitalize(),
                                 'has' if len(set(rows)) == 1 else 'have'))
    if kind == 'primary-key':
        key = _primary_key(schema)
        columns = _join(key) if key else 'the key columns'
        repeats = []
        for error in errors[:MAX_VALUES]:
            match = _SAME_ROW_NOTE.search(error.get('note') or '')
            if match:
                repeats.append('row {} repeats row {}'.format(
                    error.get('rowNumber'), match.group(1)))
        if repeats:
            rest = len(errors) - len(repeats)
            return ('Each row needs a different combination of {}, but {}{}.'
                    .format(columns, _join(repeats),
                            ', and {} more'.format(rest) if rest else ''))
        return ('Each row needs a different combination of {}, and none of '
                'them may be empty. Check {}.'.format(columns, _rows_text(rows)))
    if kind == 'duplicate-row':
        return '{} repeat earlier rows exactly.'.format(_rows_text(rows).capitalize())
    if kind == 'foreign-key':
        _fields, _kind, target, target_fields = key
        columns = _join(list(key[0])) or 'A reference'
        where = 'this file' if not target else 'the {} table'.format(target)
        values = [dict(e, cell=', '.join(str(c) for c in e.get('fieldCells') or []))
                  for e in errors]
        return '{} must match a {} in {}. Found {}.'.format(
            columns, _join(list(target_fields)) or 'value', where,
            _examples(values))

    # Anything else: frictionless' own words, with where it happened.
    where = ', '.join(filter(None, [column, _rows_text(rows)]))
    text = first.get('note') or first.get('message') or kind
    return '{}{}'.format('{}: '.format(where) if where else '', text)


def _drop_knock_on(errors: List[Dict[str, Any]],
                   schema: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Remove errors that only repeat another error in other words."""
    short_cells = {(e.get('rowNumber'), e.get('fieldName'))
                   for e in errors if e.get('type') == 'missing-cell'}
    short_rows = {row for row, _field in short_cells}
    blank_rows = {e.get('rowNumber') for e in errors if e.get('type') == 'blank-row'}
    key = set(_primary_key(schema))
    empty_key_rows = {e.get('rowNumber') for e in errors
                      if e.get('type') == 'constraint-error'
                      and e.get('fieldName') in key
                      and _constraint(e)[0] == 'required'}
    kept = []
    for error in errors:
        kind = error.get('type')
        row = error.get('rowNumber')
        if row in blank_rows and kind != 'blank-row':
            continue
        if kind == 'constraint-error' and (row, error.get('fieldName')) in short_cells:
            continue
        # A one-column key repeats the column's own unique/required error,
        # and an empty or missing key cell is already reported as such.
        if kind == 'primary-key' and (
                len(key) == 1 or row in empty_key_rows or row in short_rows):
            continue
        kept.append(error)
    return kept


# -- entry point -------------------------------------------------------------

def summarize(report: Dict[str, Any],
              schema: Optional[Dict[str, Any]] = None,
              file_format: str = '') -> Dict[str, Any]:
    """Plain-language summary of a frictionless report.

    Returns a dict with:

    ``headline``
        One sentence for the top of the error box.
    ``file_problems``
        Problems with the file as a whole, most important first.
    ``header_problems``
        Sentences about the heading row, empty when it is fine.
    ``value_problems``
        One sentence per group of value problems.
    ``hidden_count``
        Value problems not listed: held back because the heading row is
        wrong, or past MAX_GROUPS.
    ``valid``
        The report's own verdict.
    """
    report = report or {}
    tasks = report.get('tasks') or []
    task = tasks[0] if tasks else {}
    fields = _fields_by_name(schema)
    total_columns = len(fields) or len(task.get('labels') or [])

    all_errors = list(report.get('errors') or [])
    for each in tasks:
        all_errors.extend(each.get('errors') or [])

    file_errors = [e for e in all_errors if e.get('type') in FILE_ERRORS]
    header_errors = [e for e in all_errors if e.get('type') in HEADER_ERRORS]
    value_errors = [e for e in all_errors
                    if e.get('type') not in FILE_ERRORS | HEADER_ERRORS]

    summary: Dict[str, Any] = {
        'valid': bool(report.get('valid')),
        'file_problems': [], 'header_problems': [], 'value_problems': [],
        'hidden_count': 0,
    }
    name = task.get('place') or task.get('name') or 'The file'
    name = str(name).rsplit('/', 1)[-1]

    if file_errors:
        seen = []
        for error in file_errors:
            message = _file_message(error, file_format)
            if message not in seen:
                seen.append(message)
        summary['file_problems'] = seen
        summary['headline'] = '{} could not be checked.'.format(name)
        return summary

    if header_errors:
        summary['header_problems'] = _header_messages(task, header_errors, schema)

    value_errors = _drop_knock_on(value_errors, schema)
    groups: Dict[Tuple, List[Dict[str, Any]]] = {}
    for error in value_errors:
        groups.setdefault(_group_key(error), []).append(error)

    if header_errors:
        summary['hidden_count'] = len(value_errors)
    else:
        ordered = sorted(groups.items(), key=lambda item: (
            min(e.get('rowNumber') or 0 for e in item[1]),
            item[1][0].get('fieldNumber') or 0))
        summary['value_problems'] = [_value_message(key, errors, fields, total_columns, schema)
                             for key, errors in ordered[:MAX_GROUPS]]
        summary['hidden_count'] = sum(
            len(errors) for _key, errors in ordered[MAX_GROUPS:])

    rows = {e.get('rowNumber') for e in value_errors if e.get('rowNumber')}
    if header_errors:
        summary['headline'] = ('The column headings in {} do not match the '
                               'template.'.format(name))
    elif value_errors:
        summary['headline'] = '{} has problems in {}.'.format(
            name, _rows_text(rows) if len(rows) == 1
            else _plural(len(rows), 'row') if rows else 'the file')
    else:
        summary['headline'] = '{} did not pass validation.'.format(name)
    return summary
