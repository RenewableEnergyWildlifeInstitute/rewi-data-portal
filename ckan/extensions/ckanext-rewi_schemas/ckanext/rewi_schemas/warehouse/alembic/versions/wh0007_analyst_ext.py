"""Outside analysts: row security for wh_analyst_ext, grant scopes and the
catalog views they read (architecture.md 1.4, 6.7; client decisions
2026-12-15).

- every fact table (each with analyst_read, GPS partitions included) gets
  analyst_ext_read TO wh_analyst_ext, limited to the packages of the
  login's grant (catalog.ext_package_ids(), from catalog.ext_grant_scope,
  which only the gatekeeper functions write);
- catalog.package gets row security and a two-column grant (the effort
  views read it with the caller's rights);
- catalog.v_ext_package, v_ext_organization, v_ext_citation, v_ext_paper,
  literature.v_ext_paper_dataset and core.v_ext_facility_alias;
- catalog.organization.hidden (hidden organizations are withheld).

The roles and the gatekeeper functions are cluster-wide and come from
deploy/postgres/initdb (30_evidence.sql, lib/gatekeeper.psql). The DDL lives
in warehouse/sql/0007_analyst_ext_{up,down}.sql.

Revision ID: wh0007_analyst_ext
Revises: wh0006_sampling_locations
Create Date: 2026-12-15

"""
from alembic import op

from ckanext.rewi_schemas.warehouse.migrate import run_sql_file

revision = 'wh0007_analyst_ext'
down_revision = 'wh0006_sampling_locations'
branch_labels = None
depends_on = None


def upgrade():
    run_sql_file(op.get_bind(), '0007_analyst_ext_up.sql')


def downgrade():
    run_sql_file(op.get_bind(), '0007_analyst_ext_down.sql')
