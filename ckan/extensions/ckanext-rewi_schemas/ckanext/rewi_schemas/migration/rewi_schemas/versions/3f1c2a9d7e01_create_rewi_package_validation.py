"""Create rewi_package_validation

Append-only history of package-level validation runs (architecture.md 5.2
and 5.4). One row per validate_package job that reached a verdict; the
latest row per package is the current state, older rows are the governance
trail, so there is deliberately no foreign key to ``package``: purging a
dataset must not erase evidence that it was once validated.

Revision ID: 3f1c2a9d7e01
Revises:
Create Date: 2026-10-14 12:00:00

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision = '3f1c2a9d7e01'
down_revision = None
branch_labels = None
depends_on = None


TABLE = 'rewi_package_validation'
INDEX = 'rewi_package_validation_package_created_idx'


def upgrade():
    # The model subclasses toolkit.BaseModel, so the table is also in CKAN's
    # shared SQLAlchemy metadata. Anything that calls metadata.create_all()
    # first (ckanext-validation's create_tables(), for one) has then already
    # made it, without the checks below; adopt it rather than fail.
    inspector = sa.inspect(op.get_bind())
    if inspector.has_table(TABLE):
        existing = {i['name'] for i in inspector.get_indexes(TABLE)}
        if INDEX not in existing:
            op.create_index(INDEX, TABLE,
                            ['package_id', sa.text('created DESC')])
        return
    op.create_table(
        TABLE,
        sa.Column('id', postgresql.UUID(as_uuid=False), primary_key=True,
                  server_default=sa.text('gen_random_uuid()')),
        sa.Column('package_id', sa.UnicodeText, nullable=False),
        sa.Column('fingerprint', sa.String(40), nullable=False),
        sa.Column('package_type', sa.UnicodeText, nullable=False),
        sa.Column('type_version', sa.UnicodeText, nullable=True),
        sa.Column('status', sa.UnicodeText, nullable=False),
        sa.Column('report', postgresql.JSONB, nullable=True),
        sa.Column('activity_id', sa.UnicodeText, nullable=True),
        sa.Column('created', sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.text('now()')),
        sa.CheckConstraint(
            "status IN ('success', 'failure')",
            name='rewi_package_validation_status_check'),
        sa.CheckConstraint(
            "package_type <> 'unvalidated'",
            name='rewi_package_validation_type_check'),
    )
    op.create_index(INDEX, TABLE, ['package_id', sa.text('created DESC')])


def downgrade():
    op.drop_index(INDEX, table_name=TABLE)
    op.drop_table(TABLE)
