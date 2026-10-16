"""Create the rewi_access tables

- rewi_access_request / rewi_access_grant: the META-ONLY request and grant
  workflow (architecture.md 6.5), with one pending request per requester and
  dataset (partial unique index);
- rewi_download_event: every download, for the org dashboard (R23);
- rewi_audit: governance events core activity does not record (5.4, R12);
- rewi_membership_request: the membership queue (6.3, R18).

No foreign keys to CKAN's tables: this is the governance trail and must
survive a purged dataset or user.

Revision ID: 8b2e4c6d1a90
Revises:
Create Date: 2026-10-14 16:00:00

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision = '8b2e4c6d1a90'
down_revision = None
branch_labels = None
depends_on = None

TZ = sa.DateTime(timezone=True)


def _request_columns():
    return [
        sa.Column('id', sa.UnicodeText, primary_key=True),
        sa.Column('package_id', sa.UnicodeText, nullable=False),
        sa.Column('resource_id', sa.UnicodeText),
        sa.Column('org_id', sa.UnicodeText),
        sa.Column('requester_id', sa.UnicodeText, nullable=False),
        sa.Column('intended_use', sa.UnicodeText),
        sa.Column('message', sa.UnicodeText),
        sa.Column('requested_days', sa.Integer),
        sa.Column('terms_accepted', sa.Boolean, nullable=False,
                  server_default=sa.false()),
        sa.Column('status', sa.UnicodeText, nullable=False,
                  server_default='pending'),
        sa.Column('created', TZ, nullable=False,
                  server_default=sa.text('now()')),
        sa.Column('decided_by', sa.UnicodeText),
        sa.Column('decided_at', TZ),
        sa.Column('decision_note', sa.UnicodeText),
        sa.CheckConstraint(
            "status IN ('pending', 'approved', 'denied', 'withdrawn', "
            "'expired')", name='rewi_access_request_status_check'),
        sa.CheckConstraint(
            'requested_days IS NULL OR requested_days > 0',
            name='rewi_access_request_days_check'),
    ]


def _grant_columns():
    return [
        sa.Column('id', sa.UnicodeText, primary_key=True),
        sa.Column('request_id', sa.UnicodeText),
        sa.Column('package_id', sa.UnicodeText, nullable=False),
        sa.Column('resource_id', sa.UnicodeText),
        sa.Column('user_id', sa.UnicodeText, nullable=False),
        sa.Column('granted_by', sa.UnicodeText),
        sa.Column('granted_at', TZ, nullable=False,
                  server_default=sa.text('now()')),
        sa.Column('expires_at', TZ, nullable=False),
        sa.Column('revoked_at', TZ),
        sa.Column('revoked_by', sa.UnicodeText),
        sa.Column('expired_at', TZ),
        sa.Column('reminder_sent_at', TZ),
    ]


def _download_columns():
    return [
        sa.Column('id', sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column('ts', TZ, nullable=False, server_default=sa.text('now()')),
        sa.Column('resource_id', sa.UnicodeText),
        sa.Column('package_id', sa.UnicodeText),
        sa.Column('org_id', sa.UnicodeText),
        sa.Column('user_id', sa.UnicodeText),
        sa.Column('tier', sa.UnicodeText),
        sa.Column('channel', sa.UnicodeText, nullable=False),
        sa.Column('grant_id', sa.UnicodeText),
    ]


def _audit_columns():
    return [
        sa.Column('id', sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column('ts', TZ, nullable=False, server_default=sa.text('now()')),
        sa.Column('actor_id', sa.UnicodeText),
        sa.Column('action', sa.UnicodeText, nullable=False),
        sa.Column('object_type', sa.UnicodeText),
        sa.Column('object_id', sa.UnicodeText),
        sa.Column('org_id', sa.UnicodeText),
        sa.Column('detail', postgresql.JSONB),
    ]


def _membership_columns():
    return [
        sa.Column('id', sa.UnicodeText, primary_key=True),
        sa.Column('org_id', sa.UnicodeText, nullable=False),
        sa.Column('user_id', sa.UnicodeText, nullable=False),
        sa.Column('message', sa.UnicodeText),
        sa.Column('requested_role', sa.UnicodeText, nullable=False,
                  server_default='member'),
        sa.Column('status', sa.UnicodeText, nullable=False,
                  server_default='pending'),
        sa.Column('created', TZ, nullable=False,
                  server_default=sa.text('now()')),
        sa.Column('decided_by', sa.UnicodeText),
        sa.Column('decided_at', TZ),
        sa.Column('decision_note', sa.UnicodeText),
        sa.Column('decided_role', sa.UnicodeText),
        sa.CheckConstraint(
            "status IN ('pending', 'approved', 'denied', 'withdrawn')",
            name='rewi_membership_request_status_check'),
    ]


PENDING_ONLY = sa.text("status = 'pending'")

#: table -> (columns factory, [(index name, columns, unique, where)])
TABLES = [
    ('rewi_access_request', _request_columns, [
        ('rewi_access_request_one_pending_idx',
         ['requester_id', 'package_id'], True, PENDING_ONLY),
        ('rewi_access_request_org_status_idx', ['org_id', 'status'],
         False, None),
        ('rewi_access_request_package_idx', ['package_id'], False, None),
    ]),
    ('rewi_access_grant', _grant_columns, [
        ('rewi_access_grant_user_package_idx', ['user_id', 'package_id'],
         False, None),
        ('rewi_access_grant_package_idx', ['package_id'], False, None),
        ('rewi_access_grant_expires_idx', ['expires_at'], False, None),
    ]),
    ('rewi_download_event', _download_columns, [
        ('rewi_download_event_org_ts_idx', ['org_id', 'ts'], False, None),
        ('rewi_download_event_resource_idx', ['resource_id'], False, None),
    ]),
    ('rewi_audit', _audit_columns, [
        ('rewi_audit_object_ts_idx', ['object_id', 'ts'], False, None),
        ('rewi_audit_org_ts_idx', ['org_id', 'ts'], False, None),
    ]),
    ('rewi_membership_request', _membership_columns, [
        ('rewi_membership_request_one_pending_idx', ['user_id', 'org_id'],
         True, PENDING_ONLY),
        ('rewi_membership_request_org_status_idx', ['org_id', 'status'],
         False, None),
    ]),
]


def upgrade():
    # The models subclass toolkit.BaseModel, so these tables are also in
    # CKAN's shared metadata, and anything that ran metadata.create_all()
    # first (ckanext-validation's create_tables(), for one) has already made
    # them. Adopt an existing table and add whatever index it lacks.
    inspector = sa.inspect(op.get_bind())
    for table, columns, indexes in TABLES:
        if inspector.has_table(table):
            existing = {i['name'] for i in inspector.get_indexes(table)}
        else:
            op.create_table(table, *columns())
            existing = set()
        for name, cols, unique, where in indexes:
            if name in existing:
                continue
            kwargs = {'unique': unique}
            if where is not None:
                kwargs['postgresql_where'] = where
            op.create_index(name, table, cols, **kwargs)


def downgrade():
    for table, _columns, indexes in reversed(TABLES):
        for name, _cols, _unique, _where in indexes:
            op.drop_index(name, table_name=table)
        op.drop_table(table)
