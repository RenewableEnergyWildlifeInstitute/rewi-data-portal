"""Shared REWI tables in core: sites, sampling locations and package taxa.

REWI Observational, REWI Camera Trap and REWI Passive Acoustic packages share
the standard's sites, site_facilities, sampling_locations (with dimensions,
facilities, solar arrays, habitats, management and groups) and taxa, so the
Warehouse keeps them in core, for every package type:

- renewable_wildlife_obs.sampling_location, sampling_location_habitat,
  sampling_location_management and sampling_location_group move to core
  under the same names;
- renewable_wildlife_obs.site becomes core.rewi_site and
  renewable_wildlife_obs.taxon core.package_taxon (core.site and core.taxon
  exist already); their constraints, indexes and identity sequences are
  renamed after them first.

Data, columns, foreign keys (survey, observation), policies and grants come
along; each table gets its three row-security policies again. Function
bodies and view text naming the old tables are rewritten. Downgrade restores
every original name and schema. Analysts' saved queries must use the new
names (docs/maintainer/upgrades.md).

The DDL lives in warehouse/sql/0008_core_sampling_locations_{up,down}.sql.

Revision ID: wh0008_core_sampling_locations
Revises: wh0007_analyst_ext
Create Date: 2026-12-15

"""
from alembic import op

from ckanext.rewi_schemas.warehouse.migrate import run_sql_file

revision = 'wh0008_core_sampling_locations'
down_revision = 'wh0007_analyst_ext'
branch_labels = None
depends_on = None


def upgrade():
    run_sql_file(op.get_bind(), '0008_core_sampling_locations_up.sql')


def downgrade():
    run_sql_file(op.get_bind(), '0008_core_sampling_locations_down.sql')
