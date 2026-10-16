"""Wildlife Evidence Warehouse: schemas, tables, views, functions, row
security and grants (architecture.md 1.3-1.5).

The DDL lives in warehouse/sql/0001_initial_{up,down}.sql so it reads as
plain SQL and can be reviewed (and run by an analyst) without Python.

Revision ID: wh0001_initial
Revises:
Create Date: 2026-10-15

"""
from alembic import op

from ckanext.rewi_schemas.warehouse.migrate import run_sql_file

revision = 'wh0001_initial'
down_revision = None
branch_labels = ('rewi_warehouse',)
depends_on = None


def upgrade():
    run_sql_file(op.get_bind(), '0001_initial_up.sql')


def downgrade():
    run_sql_file(op.get_bind(), '0001_initial_down.sql')
