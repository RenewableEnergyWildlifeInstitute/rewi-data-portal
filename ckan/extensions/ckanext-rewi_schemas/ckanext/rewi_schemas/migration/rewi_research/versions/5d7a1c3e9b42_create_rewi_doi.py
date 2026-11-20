"""Create rewi_doi: the DOIs the portal mints through DataCite

One row per minted (or reserved) DOI. A DOI is permanent once it is
findable, so the row outlives its record: no foreign key to ``package``,
and ``tombstone`` keeps the metadata last sent to DataCite for the
landing page of a withdrawn or purged record.

Revision ID: 5d7a1c3e9b42
Revises:
Create Date: 2026-11-19 12:00:00

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision = '5d7a1c3e9b42'
down_revision = None
branch_labels = None
depends_on = None

TZ = sa.DateTime(timezone=True)


def upgrade():
    # minting.MintedDoi subclasses toolkit.BaseModel, so the table is also
    # in CKAN's shared metadata, and anything that ran metadata.create_all()
    # first (ckanext-validation's create_tables(), for one) has already made
    # it. Adopt an existing table and add the index if it lacks it.
    inspector = sa.inspect(op.get_bind())
    if inspector.has_table('rewi_doi'):
        existing = {i['name'] for i in inspector.get_indexes('rewi_doi')}
        if 'rewi_doi_package_idx' not in existing:
            op.create_index('rewi_doi_package_idx', 'rewi_doi',
                            ['package_id'], unique=True)
        return
    op.create_table(
        'rewi_doi',
        sa.Column('doi', sa.UnicodeText, primary_key=True),
        sa.Column('package_id', sa.UnicodeText, nullable=False),
        sa.Column('package_type', sa.UnicodeText, nullable=False),
        sa.Column('state', sa.UnicodeText, nullable=False),
        sa.Column('created', TZ, nullable=False),
        sa.Column('created_by', sa.UnicodeText),
        sa.Column('published_at', TZ),
        sa.Column('published_by', sa.UnicodeText),
        sa.Column('publication_year', sa.Integer),
        sa.Column('metadata_hash', sa.UnicodeText),
        sa.Column('last_synced_at', TZ),
        sa.Column('sync_pending', sa.Boolean, nullable=False,
                  server_default=sa.false()),
        sa.Column('last_error', sa.UnicodeText),
        sa.Column('withdrawn_at', TZ),
        sa.Column('withdrawn_by', sa.UnicodeText),
        sa.Column('withdrawn_reason', sa.UnicodeText),
        sa.Column('tombstone', postgresql.JSONB),
        sa.CheckConstraint(
            "state IN ('draft', 'findable', 'registered')",
            name='rewi_doi_state_check'),
    )
    op.create_index('rewi_doi_package_idx', 'rewi_doi', ['package_id'],
                    unique=True)


def downgrade():
    op.drop_index('rewi_doi_package_idx', table_name='rewi_doi')
    op.drop_table('rewi_doi')
