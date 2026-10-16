# encoding: utf-8
"""COPY a validated file into ``staging.r<load_id>_<role>``, typed by its
Table Schema (architecture.md 5.3, step 3).

The file is first COPYed as text into ``..._raw`` (fast, and immune to the
many spellings a Table Schema allows), then converted into the typed table
with one ``CREATE TABLE ... AS SELECT`` whose expressions honour the
schema: ``missingValues``, ``trueValues`` / ``falseValues``, number
``decimalChar`` / ``groupChar`` / ``bareNumber`` and date/time ``format``
patterns. Because the file already passed frictionless validation with the
same schema, a cast failure here means a real bug and fails the load.

Typed columns keep the Table Schema field names (``"deploymentID"``,
``"location-lat"``), so mappings read the source names. Every table also
gets ``_src_row``: the 1-based data row number in the file, recorded in the
domain tables' ``src_row`` lineage column.
"""
import csv
import io
import os
import re
import tempfile
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

SRC_ROW = '_src_row'

#: Table Schema type -> PostgreSQL type.
PG_TYPES = {
    'string': 'text',
    'integer': 'bigint',
    'number': 'double precision',
    'boolean': 'boolean',
    'date': 'date',
    'datetime': 'timestamptz',
    'time': 'time',
    'year': 'integer',
    'yearmonth': 'text',
    'duration': 'interval',
    'object': 'jsonb',
    'array': 'jsonb',
    'geojson': 'jsonb',
    'geopoint': 'text',
    'any': 'text',
}

DEFAULT_TRUE = ('true', 'True', 'TRUE', '1')
DEFAULT_FALSE = ('false', 'False', 'FALSE', '0')

#: strftime directive -> to_timestamp / to_date template pattern.
_STRFTIME_TO_PG = {
    '%Y': 'YYYY', '%y': 'YY', '%m': 'MM', '%d': 'DD', '%H': 'HH24',
    '%I': 'HH12', '%p': 'AM', '%M': 'MI', '%S': 'SS', '%f': 'US',
    '%b': 'Mon', '%B': 'Month', '%j': 'DDD', '%z': 'TZH:TZM', '%%': '%',
}
#: Patterns whose values PostgreSQL's ISO 8601 input already accepts, so a
#: plain cast is both simpler and stricter than to_timestamp.
_ISO_PATTERN = re.compile(
    r'^%Y-%m-%d([T ]%H:%M(:%S(\.%f)?)?(%z|Z)?)?$')


def quote_ident(name: str) -> str:
    return '"{}"'.format(name.replace('"', '""'))


def quote_literal(value: str) -> str:
    return "'{}'".format(str(value).replace("'", "''"))


def table_name(load_id: int, role: str, suffix: str = '') -> str:
    """``staging."r<load_id>_<role>"`` with the role made identifier-safe."""
    safe = re.sub(r'[^a-z0-9_]', '_', role.lower())
    return 'staging.{}'.format(quote_ident(
        'r{}_{}{}'.format(int(load_id), safe, suffix)))


def pg_type(field: Dict[str, Any]) -> str:
    return PG_TYPES.get(field.get('type') or 'string', 'text')


def _in_list(column: str, values: Iterable[str]) -> str:
    return '{} IN ({})'.format(column, ', '.join(
        quote_literal(v) for v in values))


def _pg_pattern(pattern: str) -> Optional[str]:
    """Convert a strftime pattern; None if it uses an unsupported code."""
    out, index = [], 0
    while index < len(pattern):
        if pattern[index] == '%' and index + 1 < len(pattern):
            token = pattern[index:index + 2]
            if token not in _STRFTIME_TO_PG:
                return None
            out.append(_STRFTIME_TO_PG[token])
            index += 2
            continue
        char = pattern[index]
        # Literal text must be double-quoted in a template pattern.
        out.append('"{}"'.format(char) if char.isalpha() else char)
        index += 1
    return ''.join(out)


def _temporal(kind: str, fmt: str, value: str) -> str:
    cast = {'date': 'date', 'datetime': 'timestamptz', 'time': 'time'}[kind]
    if fmt in ('', 'default', 'any') or (
            kind != 'time' and _ISO_PATTERN.match(fmt)) or (
            kind == 'time' and fmt in ('%H:%M:%S', '%H:%M')):
        return 'CAST({} AS {})'.format(value, cast)
    pattern = _pg_pattern(fmt)
    if pattern is None:
        return 'CAST({} AS {})'.format(value, cast)
    if kind == 'date':
        return 'to_date({}, {})'.format(value, quote_literal(pattern))
    if kind == 'datetime':
        return 'to_timestamp({}, {})'.format(value, quote_literal(pattern))
    return 'CAST(to_timestamp({}, {}) AS time)'.format(
        value, quote_literal(pattern))


def _number(field: Dict[str, Any], value: str, integer: bool) -> str:
    group = field.get('groupChar')
    decimal = field.get('decimalChar', '.')
    if group:
        value = 'replace({}, {}, {})'.format(value, quote_literal(group),
                                             quote_literal(''))
    if not integer and decimal and decimal != '.':
        value = 'replace({}, {}, {})'.format(value, quote_literal(decimal),
                                             quote_literal('.'))
    if field.get('bareNumber') is False:
        allowed = '0-9+-' if integer else '0-9.eE+-'
        value = "regexp_replace({}, '[^{}]', '', 'g')".format(value, allowed)
    if integer:
        return 'CAST({} AS bigint)'.format(value)
    # INF/-INF are frictionless spellings; PostgreSQL wants Infinity.
    return ("CAST(CASE upper({0}) WHEN 'INF' THEN 'Infinity' "
            "WHEN '-INF' THEN '-Infinity' ELSE {0} END "
            "AS double precision)").format(value)


def cast_expression(field: Dict[str, Any], column: str,
                    missing_values: Sequence[str] = ('',)) -> str:
    """SQL turning the raw text ``column`` into the field's typed value."""
    kind = field.get('type') or 'string'
    trimmed = 'btrim({})'.format(column) if kind not in (
        'string', 'any') else column
    missing = [v for v in missing_values]
    value = trimmed
    if kind == 'boolean':
        true_values = field.get('trueValues') or DEFAULT_TRUE
        false_values = field.get('falseValues') or DEFAULT_FALSE
        typed = 'CASE WHEN {} THEN true WHEN {} THEN false END'.format(
            _in_list(value, true_values), _in_list(value, false_values))
    elif kind == 'integer':
        typed = _number(field, value, integer=True)
    elif kind == 'number':
        typed = _number(field, value, integer=False)
    elif kind in ('date', 'datetime', 'time'):
        typed = _temporal(kind, field.get('format') or 'default', value)
    elif kind == 'year':
        typed = 'CAST({} AS integer)'.format(value)
    elif kind in PG_TYPES and PG_TYPES[kind] not in ('text',):
        typed = 'CAST({} AS {})'.format(value, PG_TYPES[kind])
    else:
        typed = value
    if not missing:
        return typed
    return 'CASE WHEN {} IS NULL OR {} THEN NULL ELSE {} END'.format(
        column, _in_list(trimmed, missing), typed)


def select_list(schema: Dict[str, Any], header: Sequence[str]) -> List[str]:
    """``<expr> AS "<name>"`` for each schema field, plus raw text for any
    extra header column (kept so nothing in the file is silently lost)."""
    missing = schema.get('missingValues', [''])
    by_name = {f['name']: f for f in schema.get('fields') or []}
    items = [quote_ident(SRC_ROW)]
    for name, fld in by_name.items():
        column = quote_ident(name) if name in header else 'NULL::text'
        items.append('{} AS {}'.format(
            cast_expression(fld, column, missing), quote_ident(name)))
    for name in header:
        if name not in by_name and name != SRC_ROW:
            items.append(quote_ident(name))
    return items


def sniff_delimiter(first_line: str) -> str:
    counts = {d: first_line.count(d) for d in (',', ';', '\t', '|')}
    best = max(counts, key=lambda d: counts[d])
    return best if counts[best] else ','


def read_header(path: str) -> Tuple[List[str], str]:
    """Column names and delimiter of a CSV file (BOM-tolerant)."""
    with open(path, encoding='utf-8-sig', newline='') as fh:
        first = fh.readline()
    delimiter = sniff_delimiter(first)
    row = next(csv.reader(io.StringIO(first), delimiter=delimiter), [])
    return [name.strip() for name in row], delimiter


def to_csv(path: str, fmt: str) -> str:
    """A CSV copy of a non-CSV tabular file (xlsx, ods...), via frictionless
    (already installed for validation). The caller deletes it."""
    from frictionless import Resource
    handle, target = tempfile.mkstemp(suffix='.csv', prefix='rewi-stage-')
    os.close(handle)
    with Resource(path, format=fmt) as source:
        source.write(target)
    return target


def _dbapi_cursor(conn):
    """The psycopg2 cursor behind a SQLAlchemy connection."""
    return conn.connection.cursor()


def stage_file(conn, load_id: int, role: str, schema: Dict[str, Any],
               path: str, fmt: str = 'csv') -> Tuple[str, int]:
    """COPY ``path`` into a typed staging table; return (table, rows).

    Runs on the caller's SQLAlchemy connection and transaction.
    """
    converted = None
    if (fmt or 'csv').lower() not in ('csv', 'txt', 'tsv'):
        converted = path = to_csv(path, fmt)
    try:
        header, delimiter = read_header(path)
        if not header or any(not name for name in header):
            raise ValueError('{}: empty column name in header'.format(role))
        raw = table_name(load_id, role, '__raw')
        typed = table_name(load_id, role)
        columns = ', '.join(quote_ident(name) for name in header)
        definitions = ', '.join('{} text'.format(quote_ident(name))
                                for name in header)
        cursor = _dbapi_cursor(conn)
        try:
            cursor.execute("SET LOCAL TIME ZONE 'UTC'")
            cursor.execute('DROP TABLE IF EXISTS {}'.format(raw))
            cursor.execute('DROP TABLE IF EXISTS {}'.format(typed))
            cursor.execute(
                'CREATE UNLOGGED TABLE {} ({} bigint GENERATED ALWAYS AS '
                'IDENTITY, {})'.format(raw, quote_ident(SRC_ROW),
                                       definitions))
            copy = ("COPY {} ({}) FROM STDIN WITH (FORMAT csv, HEADER true, "
                    "DELIMITER {}, ENCODING 'UTF8')").format(
                        raw, columns, quote_literal(delimiter))
            with open(path, encoding='utf-8-sig', newline='') as fh:
                cursor.copy_expert(copy, fh)
            cursor.execute('CREATE UNLOGGED TABLE {} AS SELECT {} FROM {} '
                           'ORDER BY {}'.format(
                               typed, ', '.join(select_list(schema, header)),
                               raw, quote_ident(SRC_ROW)))
            rows = cursor.rowcount
            cursor.execute('DROP TABLE {}'.format(raw))
            cursor.execute('CREATE UNIQUE INDEX ON {} ({})'.format(
                typed, quote_ident(SRC_ROW)))
            cursor.execute('ANALYZE {}'.format(typed))
        finally:
            cursor.close()
        return typed, rows
    finally:
        if converted:
            os.unlink(converted)


def drop_tables(conn, tables: Iterable[str]) -> None:
    for table in tables:
        conn.exec_driver_sql('DROP TABLE IF EXISTS {}'.format(table))
