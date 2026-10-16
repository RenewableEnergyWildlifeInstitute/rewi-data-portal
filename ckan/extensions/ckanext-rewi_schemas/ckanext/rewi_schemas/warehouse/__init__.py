# encoding: utf-8
"""The REWI Wildlife Evidence Warehouse (rewi_warehouse plugin).

Modules, from the database outwards:

- ``sql/`` + ``alembic/`` + ``migrate``: the rewi_evidence schemas, roles'
  grants, row security and the facility dossier (architecture.md 1.3-1.5);
- ``config``, ``db``: settings and one engine per database role;
- ``staging``, ``facilities``, ``taxa``, ``archive``, ``loader`` and
  ``mappings/``: promotion of validated packages (architecture.md 5.3),
  free of CKAN imports so they are testable against PostGIS alone;
- ``catalog``: the CKAN metadata mirror;
- ``boundaries`` / ``shapefile``, ``seeding``: reference data;
- ``jobs``, ``plugin``, ``actions``, ``views``, ``cli``: the CKAN side.
"""
