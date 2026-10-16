# encoding: utf-8
"""Small SQL helpers shared by the built-in mappings."""
from typing import Optional

import sqlalchemy as sa


def q(name: str) -> str:
    """A source column name as a quoted identifier (``s."deploymentID"``)."""
    return '"{}"'.format(name.replace('"', '""'))


def col(alias: str, name: str) -> str:
    return '{}.{}'.format(alias, q(name))


def point(alias: str, lat: str, lon: str) -> str:
    """A 4326 point from two staging columns, NULL when either is."""
    return ('CASE WHEN {a}.{lat} IS NULL OR {a}.{lon} IS NULL THEN NULL '
            'ELSE ST_SetSRID(ST_MakePoint(CAST({a}.{lon} AS float8), '
            'CAST({a}.{lat} AS float8)), 4326) END').format(
                a=alias, lat=q(lat), lon=q(lon))


def blank_to_null(expr: str) -> str:
    return "nullif(btrim(CAST({} AS text)), '')".format(expr)


def execute(conn, sql: str, params: dict) -> int:
    """Run one INSERT/UPDATE and return its row count."""
    return conn.execute(sa.text(sql), params).rowcount


def tag_value(expr: str, key: str) -> str:
    """The value of ``key:<value>`` inside a ``|``-separated tag list
    (Camtrap deploymentTags/deploymentGroups), e.g. site_role:inside."""
    return ("substring(CAST({} AS text) from '(?:^|[|;,\\s]){}:"
            "([^|;,\\s]+)')").format(expr, key)


def site_role(expr: Optional[str]) -> str:
    """A valid core.site.site_role from a free value, else NULL."""
    if not expr:
        return 'NULL'
    return ("CASE WHEN lower({0}) IN ('inside', 'edge', 'control', "
            "'reference') THEN lower({0}) END").format(expr)


def count_rows(conn, table: str) -> int:
    return int(conn.execute(sa.text('SELECT count(*) FROM {}'.format(
        table))).scalar())
