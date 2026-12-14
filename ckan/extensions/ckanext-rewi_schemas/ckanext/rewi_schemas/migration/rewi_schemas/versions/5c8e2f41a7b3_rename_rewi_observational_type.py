"""Rename package type rewi_solar_observational_1_0_0 to rewi_observational_1_0_0

The REWI standards renamed the profile REWI Solar Observational to REWI
Observational (standards f464ab3), and the portal's package-type key
followed. This moves every existing reference to the old key, so datasets of
the old type keep their type, their resources keep their role, and their
validation history stays attached:

- ``package_extra`` ``rewi_package_type`` (the dataset's type);
- ``resource.extras`` ``validation_template`` (``<type>/<role>``);
- ``rewi_package_validation.package_type`` (package validation history).

Run by ``ckan db upgrade -p rewi_schemas`` (every start of the ``ckan``
service). It writes no activity and does not reindex: run ``ckan
search-index rebuild`` and ``ckan rewi-warehouse sync-catalog --full``
afterwards (docs/maintainer/upgrades.md). It does not touch the data files:
files in the old layout (plot dimensions in locations.csv) fail validation
against the new schemas when they are next validated.

Revision ID: 5c8e2f41a7b3
Revises: 3f1c2a9d7e01
Create Date: 2026-12-14 12:00:00

"""
from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = '5c8e2f41a7b3'
down_revision = '3f1c2a9d7e01'
branch_labels = None
depends_on = None

OLD = 'rewi_solar_observational_1_0_0'
NEW = 'rewi_observational_1_0_0'


def rename(conn, old, new):
    """Move every reference to package type ``old`` to ``new``; returns
    {what: rows changed}. Shared by upgrade, downgrade and the tests."""
    counts = {}
    counts['package_extra'] = conn.execute(sa.text(
        "UPDATE package_extra SET value = :new "
        "WHERE key = 'rewi_package_type' AND value = :old"),
        {'old': old, 'new': new}).rowcount
    # resource.extras is JSON text; only rows that mention the old key are
    # parsed.
    counts['resource'] = conn.execute(sa.text(
        "UPDATE resource SET extras = CAST(jsonb_set("
        "  CAST(extras AS jsonb), '{validation_template}',"
        "  to_jsonb(:new || substr(CAST(extras AS jsonb) "
        "    ->> 'validation_template', length(:old) + 1))) AS text) "
        "WHERE strpos(extras, :old || '/') > 0 "
        "  AND left(CAST(extras AS jsonb) ->> 'validation_template', "
        "           length(:old) + 1) = :old || '/'"),
        {'old': old, 'new': new}).rowcount
    inspector = sa.inspect(conn)
    if inspector.has_table('rewi_package_validation'):
        counts['rewi_package_validation'] = conn.execute(sa.text(
            'UPDATE rewi_package_validation SET package_type = :new '
            'WHERE package_type = :old'), {'old': old, 'new': new}).rowcount
    return counts


def upgrade():
    rename(op.get_bind(), OLD, NEW)


def downgrade():
    rename(op.get_bind(), NEW, OLD)
