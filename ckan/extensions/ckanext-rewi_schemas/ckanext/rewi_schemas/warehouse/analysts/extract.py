# encoding: utf-8
"""Downloadable extracts of a Warehouse grant's scope, for researchers who
do not use SQL (client decision 9, 2026-12-15).

CKAN-free; run by the evidence worker (``analysts.jobs.build_extract``).

An extract is one zip file with:

- ``datasets.csv``: the grant's datasets, with what to cite (dataset id, or
  "Withheld" instead of the title of a Private dataset or one of a hidden
  organization, package type and version, mapping version, load date);
- one ``<schema>.<table>.csv`` per Warehouse fact table that has rows in
  scope (geometries as WKT);
- ``README.txt``: the scope, the date and the terms;
- ``extract.xlsx`` with the same tables, one sheet each, when openpyxl is
  installed and every table fits a sheet.

The rows are those of exactly the packages a database login with the same
scope would see: :func:`package_ids` calls ``catalog.ext_package_ids_for``,
the function behind the ``analyst_ext_read`` policies, and every table query
filters on that set (core.facility: the set's facilities and the reference
facilities its rows use). The tables are the ones with an
``analyst_ext_read`` policy, so a new fact table is included automatically.
"""
import csv
import datetime
import decimal
import io
import json
import os
import re
import uuid
import zipfile
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional

import sqlalchemy as sa

#: Default size cap of one extract (uncompressed CSV bytes).
DEFAULT_MAX_BYTES = 200 * 1024 * 1024
#: Excel's row limit per sheet (header included).
EXCEL_MAX_ROWS = 1048575
#: Excel is only built for extracts up to this many bytes of CSV.
EXCEL_MAX_BYTES = 50 * 1024 * 1024
_SAFE_TABLE = re.compile(r'^[a-z_][a-z0-9_]*\.[a-z_][a-z0-9_]*$')


class ExtractTooLarge(ValueError):
    """The scope's data pass the size cap."""


@dataclass
class ExtractResult:
    path: str
    size: int
    tables: Dict[str, int] = field(default_factory=dict)
    package_ids: List[str] = field(default_factory=list)
    excel: bool = False

    def as_dict(self) -> Dict[str, Any]:
        return {'size': self.size, 'tables': self.tables,
                'package_ids': self.package_ids, 'excel': self.excel}


def package_ids(conn, scope: Dict[str, Any]) -> List[str]:
    """The packages of ``scope``: the same function the row security of
    outside analysts' logins uses."""
    value = conn.execute(sa.text(
        'SELECT catalog.ext_package_ids_for(CAST(:s AS jsonb))'),
        {'s': json.dumps(scope or {})}).scalar()
    return [str(v) for v in (value or [])]


def fact_tables(conn) -> List[str]:
    """Tables with an analyst_ext_read policy, without partitions (their
    parent is read) and without catalog.package (datasets.csv)."""
    rows = conn.execute(sa.text(
        "SELECT DISTINCT format('%I.%I', p.schemaname, p.tablename) "
        'FROM pg_policies p JOIN pg_namespace n ON n.nspname = p.schemaname '
        'JOIN pg_class c ON c.relnamespace = n.oid AND c.relname = '
        "p.tablename WHERE p.policyname = 'analyst_ext_read' AND NOT "
        "c.relispartition AND p.schemaname <> 'catalog' ORDER BY 1"))
    return [r[0] for r in rows if _SAFE_TABLE.match(r[0])]


def _columns(conn, table: str) -> List[sa.engine.Row]:
    schema, name = table.split('.', 1)
    return list(conn.execute(sa.text(
        'SELECT a.attname, format_type(a.atttypid, a.atttypmod) AS type '
        'FROM pg_attribute a JOIN pg_class c ON c.oid = a.attrelid JOIN '
        'pg_namespace n ON n.oid = c.relnamespace WHERE n.nspname = :s AND '
        'c.relname = :t AND a.attnum > 0 AND NOT a.attisdropped ORDER BY '
        'a.attnum'), {'s': schema, 't': name}))


def _select_list(columns) -> str:
    parts = []
    for name, type_ in columns:
        ident = '"{}"'.format(name.replace('"', '""'))
        if type_.startswith('geometry') or type_.startswith('geography'):
            parts.append('ST_AsText({0}) AS {0}'.format(ident))
        else:
            parts.append(ident)
    return ', '.join(parts)


def _where(table: str) -> str:
    """The filter of one table on the bound array :ids (mirrors the
    analyst_ext_read policies)."""
    if table == 'core.facility':
        return ('package_id = ANY (CAST(:ids AS uuid[])) OR (package_id IS '
                'NULL AND facility_id IN (SELECT unnest(facility_ids) FROM '
                'catalog.package WHERE id = ANY (CAST(:ids AS uuid[]))))')
    return 'package_id = ANY (CAST(:ids AS uuid[]))'


DATASETS_SQL = """
SELECT p.id::text AS package_id,
       CASE WHEN w.withheld THEN 'Withheld' ELSE p.title END AS title,
       CASE WHEN w.withheld THEN NULL ELSE p.name END AS name,
       CASE WHEN coalesce(o.hidden, false) THEN 'Withheld'
            ELSE coalesce(o.title, o.name) END AS organization,
       p.access_tier, p.package_type, r.type_version, r.mapping_version,
       r.load_id, r.finished_at AS loaded_at, p.temporal_start,
       p.temporal_end, array_to_string(p.state_fips, ' ') AS state_fips,
       array_to_string(p.taxa, '; ') AS taxa
  FROM catalog.package p
  LEFT JOIN catalog.organization o ON o.id = p.owner_org_id
  LEFT JOIN lineage.load_run r ON r.package_id = p.id AND r.status = 'succeeded'
 CROSS JOIN LATERAL (SELECT (p.access_tier = 'private' OR p.private
                             OR coalesce(o.hidden, false)) AS withheld) w
 WHERE p.id = ANY (CAST(:ids AS uuid[]))
 ORDER BY p.id
"""


def _csv_text(value: Any) -> Any:
    if isinstance(value, (list, dict)):
        return json.dumps(value, default=str)
    if isinstance(value, (datetime.datetime, datetime.date)):
        return value.isoformat()
    return value


class _Budget:
    def __init__(self, max_bytes: int):
        self.max_bytes = max_bytes
        self.used = 0

    def add(self, n: int) -> None:
        self.used += n
        if self.used > self.max_bytes:
            raise ExtractTooLarge(
                'The data in this grant pass the extract limit of {} MB. '
                'Ask REWI for a narrower scope, or use the database '
                'login.'.format(self.max_bytes // (1024 * 1024)))


def _write_csv(zf: zipfile.ZipFile, name: str, header: List[str],
               rows: Iterable, budget: _Budget, keep: Optional[list]) -> int:
    count = 0
    with zf.open(name, 'w', force_zip64=True) as raw:
        text = io.TextIOWrapper(raw, encoding='utf-8', newline='')
        writer = csv.writer(text)
        buf = io.StringIO()
        line = csv.writer(buf)
        writer.writerow(header)
        for row in rows:
            values = [_csv_text(v) for v in row]
            buf.seek(0)
            buf.truncate()
            line.writerow(values)
            budget.add(len(buf.getvalue().encode('utf-8')))
            writer.writerow(values)
            if keep is not None:
                keep.append(values)
            count += 1
        text.flush()
        text.detach()
    return count


def _cell(value: Any) -> Any:
    """A value Excel can hold; text that a spreadsheet would run as a
    formula is quoted."""
    if value is None or isinstance(value, (bool, int, float, decimal.Decimal)):
        return value
    text = str(value)
    if text.startswith(('=', '+', '-', '@')):
        return "'" + text
    return text


def _excel(path: str, sheets: Dict[str, Dict[str, Any]]) -> bool:
    try:
        from openpyxl import Workbook
    except ImportError:
        return False
    workbook = Workbook(write_only=True)
    used = set()
    for name, sheet in sheets.items():
        title = name.split('.', 1)[-1][:31]
        while title in used:
            title = title[:28] + str(len(used))
        used.add(title)
        ws = workbook.create_sheet(title)
        ws.append(sheet['header'])
        for row in sheet['rows']:
            ws.append([_cell(v) for v in row])
    workbook.save(path)
    return True


def build(engine: sa.engine.Engine, scope: Dict[str, Any], out_path: str,
          readme: str = '', max_bytes: int = DEFAULT_MAX_BYTES,
          excel: bool = True) -> ExtractResult:
    """Write the extract of ``scope`` to ``out_path`` (a zip), reading as
    ``engine``'s role (wh_loader) in one REPEATABLE READ snapshot.

    Raises ExtractTooLarge past ``max_bytes`` of CSV; nothing is left at
    ``out_path`` then.
    """
    budget = _Budget(max_bytes)
    tmp = '{}.{}.part'.format(out_path, uuid.uuid4().hex[:8])
    result = ExtractResult(path=out_path, size=0)
    sheets: Dict[str, Dict[str, Any]] = {}
    try:
        with engine.connect().execution_options(
                isolation_level='REPEATABLE READ') as conn, \
                zipfile.ZipFile(tmp, 'w', zipfile.ZIP_DEFLATED) as zf:
            with conn.begin():
                conn.execute(sa.text('SET TRANSACTION READ ONLY'))
                ids = package_ids(conn, scope)
                result.package_ids = ids
                keep_rows = excel
                res = conn.execute(sa.text(DATASETS_SQL), {'ids': ids})
                header = list(res.keys())
                kept: Optional[list] = [] if keep_rows else None
                result.tables['datasets'] = _write_csv(
                    zf, 'datasets.csv', header, res, budget, kept)
                if kept is not None:
                    sheets['datasets'] = {'header': header, 'rows': kept}
                for table in (fact_tables(conn) if ids else []):
                    columns = _columns(conn, table)
                    sql = 'SELECT {} FROM {} WHERE {}'.format(
                        _select_list(columns), table, _where(table))
                    res = conn.execution_options(stream_results=True)\
                        .execute(sa.text(sql), {'ids': ids})
                    header = list(res.keys())
                    kept = [] if keep_rows else None
                    name = '{}.csv'.format(table)
                    count = _write_csv(zf, name, header, res, budget, kept)
                    if count == 0:
                        continue
                    result.tables[table] = count
                    if kept is not None:
                        sheets[table] = {'header': header, 'rows': kept}
                        if count + 1 > EXCEL_MAX_ROWS or \
                                budget.used > EXCEL_MAX_BYTES:
                            keep_rows = False
                            sheets.clear()
                zf.writestr('README.txt', readme or '')
                if keep_rows and sheets:
                    xlsx = tmp + '.xlsx'
                    try:
                        if _excel(xlsx, sheets):
                            zf.write(xlsx, 'extract.xlsx')
                            result.excel = True
                    finally:
                        if os.path.exists(xlsx):
                            os.remove(xlsx)
        _drop_empty_members(tmp, result)
        os.replace(tmp, out_path)
        result.size = os.path.getsize(out_path)
        return result
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def _drop_empty_members(path: str, result: ExtractResult) -> None:
    """Rewrite the zip without the CSVs of tables that had no rows (they
    are written before the count is known)."""
    keep = {'datasets.csv', 'README.txt', 'extract.xlsx'} | {
        '{}.csv'.format(t) for t in result.tables if t != 'datasets'}
    with zipfile.ZipFile(path) as zf:
        names = zf.namelist()
    if set(names) <= keep:
        return
    tmp = path + '.re'
    with zipfile.ZipFile(path) as src, \
            zipfile.ZipFile(tmp, 'w', zipfile.ZIP_DEFLATED) as dst:
        for name in names:
            if name in keep:
                with src.open(name) as fin, dst.open(name, 'w',
                                                     force_zip64=True) as fout:
                    while True:
                        chunk = fin.read(1 << 20)
                        if not chunk:
                            break
                        fout.write(chunk)
    os.replace(tmp, path)


def read_member(path: str, name: str) -> List[Dict[str, str]]:
    """Rows of one CSV of an extract (tests, the grant page)."""
    with zipfile.ZipFile(path) as zf, zf.open(name) as fh:
        return list(csv.DictReader(io.TextIOWrapper(fh, encoding='utf-8')))
