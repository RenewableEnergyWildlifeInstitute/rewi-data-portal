"""Evidence Warehouse contribution and embargo (architecture.md 5.2-5.3, 6.7).

- catalog.package.embargo_until (mirrored from the dataset's
  rewi_embargo_until);
- catalog.is_embargoed(date) and catalog.loadable(...): the SQL twin of
  warehouse/eligibility.py (contributed, not embargoed on today's UTC date,
  latest package validation succeeded);
- catalog.v_loadable_package (every dataset that may be promoted) and
  catalog.v_warehouse_package (datasets with a current load that may keep
  it: what the marts count);
- lineage.load_run.status gains 'withdrawn' (contribution stopped or an
  embargo set: rows deleted, catalog row kept) and 'refused' (eligibility
  lost while the load ran: nothing written).

The DDL lives in warehouse/sql/0004_contribution_{up,down}.sql.

Revision ID: wh0004_contribution
Revises: wh0003_plot_surveys
Create Date: 2026-12-14

"""
from alembic import op

from ckanext.rewi_schemas.warehouse.migrate import run_sql_file

revision = 'wh0004_contribution'
down_revision = 'wh0003_plot_surveys'
branch_labels = None
depends_on = None


def upgrade():
    run_sql_file(op.get_bind(), '0004_contribution_up.sql')


def downgrade():
    run_sql_file(op.get_bind(), '0004_contribution_down.sql')
