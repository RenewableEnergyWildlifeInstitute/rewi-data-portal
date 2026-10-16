# encoding: utf-8
"""rewi_access: access tiers, the download gate, the META-ONLY request and
grant workflow, membership requests, flat organizations and the audit trail
(architecture.md sections 5.4 and 6; R1, R2, R12, R17-R22, R26-R28).

The plugin class is
:class:`ckanext.rewi_schemas.access.plugin.RewiAccessPlugin`.
CKAN resolves its alembic migrations next to that module, in
``migration/rewi_access`` (``ckan db upgrade -p rewi_access``).
"""
