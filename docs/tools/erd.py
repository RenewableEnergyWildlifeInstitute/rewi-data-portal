#!/usr/bin/env python3
"""Draw the Wildlife Evidence Warehouse ERD, one SVG per schema.

architecture.md section 14: the Warehouse ERD is generated from the live
database, so the diagrams in docs/developer/warehouse-schema.md always match
the alembic migrations instead of a hand-drawn picture that drifts.
eralchemy2 reflects each schema of ``rewi_evidence`` and writes
``docs/assets/erd/<schema>.svg``.

Usage (after ``make up``; any role that can see the schemas works, e.g.
wh_owner or an analyst login)::

    REWI_EVIDENCE_URL=postgresql://wh_owner:...@db/rewi_evidence \\
        python docs/tools/erd.py [--schema core --schema camtrap] [--out DIR]

The ``db`` service publishes no port, so run it in a throwaway container
on the compose ``db`` network::

    docker run --rm --network rewi_db -v "$PWD:/work" -w /work \\
      -e REWI_EVIDENCE_URL python:3.12-slim sh -c '
        apt-get update -qq && apt-get install -y -qq graphviz libgraphviz-dev gcc >/dev/null &&
        pip install -q -r docs/tools/requirements-figures.txt &&
        python docs/tools/erd.py'

Yearly partitions of ``movement.gps_fix`` (``gps_fix_2023`` ...) are left
out: they repeat the parent's columns and would crowd the diagram.
"""
import argparse
import os
import re
import sys
from collections.abc import Iterable

#: The Warehouse schemas in the order the docs describe them
#: (architecture.md 1.3). ``staging`` holds only per-load scratch tables,
#: and ``effort`` and ``mart`` only views, which eralchemy2 does not draw.
SCHEMAS = ('catalog', 'core', 'camtrap', 'movement', 'facility',
           'operations', 'renewable_wildlife_obs', 'literature', 'lineage', 'covariates',
           'sim')
#: Table names that are partitions of another table (``<parent>_<year>``).
PARTITION = re.compile(r'^.+_\d{4}$')
HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_OUT = os.path.join(os.path.dirname(HERE), 'assets', 'erd')


def partition_tables(table_names: Iterable[str]) -> list[str]:
    """Return the names that look like yearly partitions of another table."""
    names = set(table_names)
    return sorted(name for name in names
                  if PARTITION.match(name) and name.rsplit('_', 1)[0] in names)


def driver_url(url: str) -> str:
    """Pin the psycopg2 driver: SQLAlchemy 2.1 maps a bare ``postgresql://``
    to psycopg 3, which the figure toolchain does not install."""
    for prefix in ('postgresql://', 'postgres://'):
        if url.startswith(prefix):
            return 'postgresql+psycopg2://' + url[len(prefix):]
    return url


def schema_tables(engine, schema: str) -> list[str]:
    from sqlalchemy import inspect
    return inspect(engine).get_table_names(schema=schema)


def render_schema(url: str, engine, schema: str, out_dir: str) -> str:
    """Write ``<out_dir>/<schema>.svg`` and return its path."""
    from eralchemy2 import render_er

    tables = schema_tables(engine, schema)
    if not tables:
        raise ValueError(f'schema {schema} has no tables (migrations not run?)'
                         )
    path = os.path.join(out_dir, f'{schema}.svg')
    excluded = partition_tables(tables)
    render_er(url, path, schema=schema, exclude_tables=excluded or None)
    return path


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('--url', default=os.environ.get('REWI_EVIDENCE_URL'),
                        help='SQLAlchemy URL of rewi_evidence '
                             '(default: $REWI_EVIDENCE_URL)')
    parser.add_argument('--schema', action='append', dest='schemas',
                        help='Only this schema (repeatable). Default: all.')
    parser.add_argument('--out', default=DEFAULT_OUT,
                        help='Output directory (default: docs/assets/erd)')
    args = parser.parse_args(argv)
    if not args.url:
        parser.error('set --url or REWI_EVIDENCE_URL')
    unknown = set(args.schemas or ()) - set(SCHEMAS)
    if unknown:
        parser.error('unknown schema(s): {}'.format(', '.join(sorted(unknown))))
    return args


def main(argv=None) -> int:
    args = parse_args(argv)
    from sqlalchemy import create_engine
    try:
        # Registers PostGIS geometry/geography with SQLAlchemy's reflection,
        # so geometry columns are drawn with their type instead of [NULL].
        import geoalchemy2  # noqa: F401
    except ImportError:
        print('geoalchemy2 not installed: geometry columns show as NULL',
              file=sys.stderr)

    os.makedirs(args.out, exist_ok=True)
    url = driver_url(args.url)
    engine = create_engine(url)
    failed = 0
    try:
        for schema in args.schemas or SCHEMAS:
            try:
                print('wrote', render_schema(url, engine, schema,
                                             args.out))
            except Exception as error:  # noqa: BLE001 - report every schema, then fail
                failed += 1
                print(f'{schema}: {error}', file=sys.stderr)
    finally:
        engine.dispose()
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
