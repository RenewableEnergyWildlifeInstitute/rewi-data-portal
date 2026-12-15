"""Rename the solar_obs schema to renewable_wildlife_obs, keeping the data.

The REWI Observational surveys (package type rewi_observational_1_0_0,
formerly REWI Solar Observational) span solar, wind and transmission sites,
so their schema loses "solar". Every table, row, index, policy and grant is
kept; function bodies and view text that name the schema are rewritten.
Downgrade renames it back.

The DDL lives in warehouse/sql/0005_renewable_wildlife_obs_{up,down}.sql.

Revision ID: wh0005_renewable_wildlife_obs
Revises: wh0003_plot_surveys
Create Date: 2026-12-14

"""
from alembic import op

from ckanext.rewi_schemas.warehouse.migrate import run_sql_file

revision = 'wh0005_renewable_wildlife_obs'
down_revision = 'wh0004_contribution'
branch_labels = None
depends_on = None


def upgrade():
    run_sql_file(op.get_bind(), '0005_renewable_wildlife_obs_up.sql')


def downgrade():
    run_sql_file(op.get_bind(), '0005_renewable_wildlife_obs_down.sql')
