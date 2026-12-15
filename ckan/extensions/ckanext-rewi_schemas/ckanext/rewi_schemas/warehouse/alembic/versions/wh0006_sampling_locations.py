"""Sampling locations: groups of one type per location; fencing columns.

REWI standards 49dfb52 renamed "location" to "sampling location" in the
packages. The Warehouse keeps its table and column names; the mapping reads
the new package names (warehouse/mappings/rewi_observational.py). This
revision follows the two changes that need the schema:

- renewable_wildlife_obs.location_group: unique on (package_id,
  location_id, group_type, group_id), since a location may now be in
  several groups of one type;
- renewable_wildlife_obs.location: fence_type, fence_height_m, fence_gaps,
  fence_gap_width_m, fence_gap_height_m, fence_gap_comments.

The DDL lives in warehouse/sql/0006_sampling_locations_{up,down}.sql.

Revision ID: wh0006_sampling_locations
Revises: wh0005_renewable_wildlife_obs
Create Date: 2026-12-15

"""
from alembic import op

from ckanext.rewi_schemas.warehouse.migrate import run_sql_file

revision = 'wh0006_sampling_locations'
down_revision = 'wh0005_renewable_wildlife_obs'
branch_labels = None
depends_on = None


def upgrade():
    run_sql_file(op.get_bind(), '0006_sampling_locations_up.sql')


def downgrade():
    run_sql_file(op.get_bind(), '0006_sampling_locations_down.sql')
