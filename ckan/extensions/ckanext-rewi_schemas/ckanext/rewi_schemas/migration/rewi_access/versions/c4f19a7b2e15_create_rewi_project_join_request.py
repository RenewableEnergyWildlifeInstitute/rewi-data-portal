"""Create rewi_project_join_request

"Request to Join" on research projects (research/join.py): a person asks
to join a project; an Administrator of its lead organization approves
(adding them to project_members) or denies. One pending request per user
and project (partial unique index). No foreign keys, like the other
governance tables.

Revision ID: c4f19a7b2e15
Revises: 8b2e4c6d1a90
Create Date: 2026-11-20 19:00:00

"""
from alembic import op
import sqlalchemy as sa

revision = 'c4f19a7b2e15'
down_revision = '8b2e4c6d1a90'
branch_labels = None
depends_on = None

TZ = sa.DateTime(timezone=True)
TABLE = 'rewi_project_join_request'
STATUSES = ('pending', 'approved', 'denied', 'withdrawn')


def upgrade():
    bind = op.get_bind()
    if sa.inspect(bind).has_table(TABLE):
        # Created by metadata.create_all() before this ran (see model.py).
        return
    op.create_table(
        TABLE,
        sa.Column('id', sa.UnicodeText, primary_key=True),
        sa.Column('project_id', sa.UnicodeText, nullable=False),
        sa.Column('user_id', sa.UnicodeText, nullable=False),
        sa.Column('message', sa.UnicodeText),
        sa.Column('requested_role', sa.UnicodeText, nullable=False,
                  server_default='Contributor'),
        sa.Column('status', sa.UnicodeText, nullable=False,
                  server_default='pending'),
        sa.Column('created', TZ, nullable=False,
                  server_default=sa.text('now()')),
        sa.Column('decided_by', sa.UnicodeText),
        sa.Column('decided_at', TZ),
        sa.Column('decision_note', sa.UnicodeText),
        sa.Column('decided_role', sa.UnicodeText),
        sa.CheckConstraint(
            'status IN ({})'.format(', '.join(
                "'{}'".format(s) for s in STATUSES)),
            name='rewi_project_join_request_status_check'),
    )
    op.create_index('rewi_project_join_request_one_pending_idx', TABLE,
                    ['user_id', 'project_id'], unique=True,
                    postgresql_where=sa.text("status = 'pending'"))
    op.create_index('rewi_project_join_request_project_status_idx', TABLE,
                    ['project_id', 'status'])


def downgrade():
    op.drop_table(TABLE)
