"""Create the Warehouse access tables

Outside analysts' access to the Evidence Warehouse (architecture.md 6.7;
client decisions 2026-12-15): requests, grants (scoped, expiring; a wha_
login unless download only; extracts) and the organizations each grant
covers, with when they were told. No foreign keys, like the other
governance tables. Mirrors access/model.py.

Revision ID: d5e8a1c3f7b2
Revises: c4f19a7b2e15
Create Date: 2026-12-15 18:00:00

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = 'd5e8a1c3f7b2'
down_revision = 'c4f19a7b2e15'
branch_labels = None
depends_on = None

TZ = sa.DateTime(timezone=True)
T = sa.UnicodeText
REQUEST = 'rewi_warehouse_access_request'
GRANT = 'rewi_warehouse_grant'
GRANT_ORG = 'rewi_warehouse_grant_org'
REQUEST_STATUSES = ('pending', 'approved', 'denied', 'withdrawn', 'expired')
PROVISION = ('none', 'awaiting_password', 'queued', 'active', 'failed',
             'dropping', 'dropped')
EXTRACT = ('none', 'queued', 'building', 'ready', 'failed', 'deleted')


def _in(column, values):
    return '{} IN ({})'.format(column, ', '.join(
        "'{}'".format(v) for v in values))


def upgrade():
    inspector = sa.inspect(op.get_bind())
    # Each table may have been created by metadata.create_all() before this
    # ran (see model.py).
    if not inspector.has_table(REQUEST):
        op.create_table(
            REQUEST,
            sa.Column('id', T, primary_key=True),
            sa.Column('requester_id', T, nullable=False),
            sa.Column('full_name', T, nullable=False),
            sa.Column('institution', T, nullable=False),
            sa.Column('position', T),
            sa.Column('purpose', T, nullable=False),
            sa.Column('data_wanted', T),
            sa.Column('wanted_until', TZ, nullable=False),
            sa.Column('ssh_public_key', T),
            sa.Column('terms_version', T, nullable=False),
            sa.Column('terms_accepted', sa.Boolean, nullable=False,
                      server_default=sa.false()),
            sa.Column('status', T, nullable=False, server_default='pending'),
            sa.Column('created', TZ, nullable=False,
                      server_default=sa.text('now()')),
            sa.Column('decided_by', T),
            sa.Column('decided_at', TZ),
            sa.Column('decision_note', T),
            sa.CheckConstraint(_in('status', REQUEST_STATUSES),
                               name='rewi_warehouse_access_request_status_check'),
        )
        op.create_index('rewi_warehouse_access_request_one_pending_idx',
                        REQUEST, ['requester_id'], unique=True,
                        postgresql_where=sa.text("status = 'pending'"))
        op.create_index('rewi_warehouse_access_request_status_idx', REQUEST,
                        ['status', 'created'])
    if not inspector.has_table(GRANT):
        op.create_table(
            GRANT,
            sa.Column('id', T, primary_key=True),
            sa.Column('request_id', T),
            sa.Column('user_id', T, nullable=False),
            sa.Column('login_name', T),
            sa.Column('download_only', sa.Boolean, nullable=False,
                      server_default=sa.false()),
            sa.Column('scope', JSONB, nullable=False,
                      server_default=sa.text("'{}'::jsonb")),
            sa.Column('granted_by', T),
            sa.Column('granted_at', TZ, nullable=False,
                      server_default=sa.text('now()')),
            sa.Column('expires_at', TZ, nullable=False),
            sa.Column('note', T),
            sa.Column('revoked_at', TZ),
            sa.Column('revoked_by', T),
            sa.Column('revoke_reason', T),
            sa.Column('expired_at', TZ),
            sa.Column('reminder_sent_at', TZ),
            sa.Column('tunnel_notice_sent_at', TZ),
            sa.Column('provision_status', T, nullable=False,
                      server_default='awaiting_password'),
            sa.Column('last_error', T),
            sa.Column('password_token_hash', T),
            sa.Column('password_token_expires_at', TZ),
            sa.Column('pending_verifier', T),
            sa.Column('password_set_at', TZ),
            sa.Column('login_created_at', TZ),
            sa.Column('login_dropped_at', TZ),
            sa.Column('extract_status', T, nullable=False,
                      server_default='none'),
            sa.Column('extract_file', T),
            sa.Column('extract_size', sa.BigInteger),
            sa.Column('extract_tables', JSONB),
            sa.Column('extract_requested_at', TZ),
            sa.Column('extract_built_at', TZ),
            sa.Column('extract_error', T),
            sa.CheckConstraint(_in('provision_status', PROVISION),
                               name='rewi_warehouse_grant_provision_check'),
            sa.CheckConstraint(_in('extract_status', EXTRACT),
                               name='rewi_warehouse_grant_extract_check'),
        )
        op.create_index('rewi_warehouse_grant_login_idx', GRANT,
                        ['login_name'], unique=True)
        op.create_index('rewi_warehouse_grant_user_idx', GRANT, ['user_id'])
        op.create_index('rewi_warehouse_grant_expires_idx', GRANT,
                        ['expires_at'])
        op.create_index('rewi_warehouse_grant_token_idx', GRANT,
                        ['password_token_hash'])
    if not inspector.has_table(GRANT_ORG):
        op.create_table(
            GRANT_ORG,
            sa.Column('grant_id', T, primary_key=True),
            sa.Column('org_id', T, primary_key=True),
            sa.Column('first_seen_at', TZ, nullable=False,
                      server_default=sa.text('now()')),
            sa.Column('notified_at', TZ),
        )
        op.create_index('rewi_warehouse_grant_org_org_idx', GRANT_ORG,
                        ['org_id'])


def downgrade():
    op.drop_table(GRANT_ORG)
    op.drop_table(GRANT)
    op.drop_table(REQUEST)
