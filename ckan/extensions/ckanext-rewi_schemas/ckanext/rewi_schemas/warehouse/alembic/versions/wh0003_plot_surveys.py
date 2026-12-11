"""REWI Solar Observational surveys, and effort derived from each package.

- the solar_obs schema (site, location, taxon, survey, survey_covariate,
  observation) for rewi_solar_observational_1_0_0, with row security and grants;
- effort.v_plot_effort (search effort per survey) and
  effort.v_movement_effort (tag-days), both in effort.v_all_effort;
- effort.survey_effort dropped with its only writer, the rewi_effort_v1
  package type: survey effort now belongs to the data package it describes;
- the dossier functions count plot surveys instead of survey_effort rows.

The DDL lives in warehouse/sql/0003_plot_surveys_{up,down}.sql.

Revision ID: wh0003_plot_surveys
Revises: wh0002_reference_data
Create Date: 2026-12-08

"""
from alembic import op

from ckanext.rewi_schemas.warehouse.migrate import run_sql_file

revision = 'wh0003_plot_surveys'
down_revision = 'wh0002_reference_data'
branch_labels = None
depends_on = None


def upgrade():
    run_sql_file(op.get_bind(), '0003_plot_surveys_up.sql')


def downgrade():
    run_sql_file(op.get_bind(), '0003_plot_surveys_down.sql')
