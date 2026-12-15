# encoding: utf-8
"""Small SQL helpers shared by the built-in mappings."""
from typing import Dict, List, Optional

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


def text_list(expr: str) -> str:
    """SQL for a ``;``-separated text column (``"rewi:separator"``) as
    ``text[]`` (NULL if blank)."""
    return "string_to_array(nullif({}, ''), ';')".format(expr)


def staged_or_empty(conn, ctx, staging: Dict[str, str], role: str,
                    fallback_fields: Optional[List[dict]] = None) -> str:
    """The staging table of ``role``, or an empty temporary one with the
    same typed columns when the package has no file for that optional role.
    The columns come from the type's Table Schema for the role, else from
    ``fallback_fields`` (a role the type does not have)."""
    from ckanext.rewi_schemas.warehouse import staging as wh_staging
    if role in staging:
        return staging[role]
    if role in ctx.ptype.resources:
        fields = ctx.ptype.resources[role].descriptor().get('fields') or []
    elif fallback_fields is not None:
        fields = fallback_fields
    else:
        raise KeyError('package type {} has no role {}'.format(
            getattr(ctx.ptype, 'key', '?'), role))
    name = 'pg_temp.{}'.format(wh_staging.quote_ident('_rewi_empty_' + role))
    conn.execute(sa.text('DROP TABLE IF EXISTS {}'.format(name)))
    columns = ''.join('{} {}, '.format(wh_staging.quote_ident(f['name']),
                                       wh_staging.pg_type(f))
                      for f in fields)
    conn.execute(sa.text('CREATE TEMP TABLE {} ({}_src_row bigint) ON COMMIT '
                         'DROP'.format(name, columns)))
    return name
