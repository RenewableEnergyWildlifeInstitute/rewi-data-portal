# encoding: utf-8
"""rewi_access: access tiers, the download gate, the META-ONLY request and
grant workflow, membership requests, flat organizations and the audit trail
(architecture.md sections 5.4 and 6; R1, R2, R12, R17-R22, R26-R28).

The plugin class is
:class:`ckanext.rewi_schemas.access.plugin.RewiAccessPlugin`.
Its alembic migrations live in ``ckanext/rewi_schemas/migration/rewi_access``
(``ckan db upgrade -p rewi_access``), next to ``migration/rewi_schemas``:
CKAN 2.11's ``_resolve_alembic_config`` cuts the plugin module's directory
back to the first package below ``ckanext/`` (here ``rewi_schemas``) and
looks for ``migration/<plugin name>/alembic.ini`` there, not next to
``access/plugin.py``.
"""
