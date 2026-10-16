# encoding: utf-8
"""Warehouse mappings: one module per built-in package type.

Each module defines ``load(conn, staging, ctx) -> dict[str, int]``, the
callable a manifest names in ``warehouse.mapping`` (architecture.md 4.3):

- ``conn``: the SQLAlchemy connection of the single load transaction;
- ``staging``: role -> ``staging."r<load_id>_<role>"`` (typed by the Table
  Schema, columns named as in the source, plus ``_src_row``);
- ``ctx``: a ``loader.LoadContext`` (lineage parameters, facility and taxon
  resolution, warnings).

It returns row counts per target table. Optional module attributes:
``MAPPING_VERSION`` (recorded on the load run), ``SLICE_TABLES`` (tables to
clear before a reload, children first; default: the manifest's targets in
reverse) or ``delete_slice(conn, ctx)``, and ``retract(conn, package_id)``
for anything the generic retraction sweep (every domain table with a
``package_id`` column) does not cover.

Third-party package types (R13) ship their own module, anywhere importable,
and name it the same way.
"""
