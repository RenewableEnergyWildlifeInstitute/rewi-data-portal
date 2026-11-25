# encoding: utf-8
"""Tables of the rewi_access plugin (architecture.md sections 5.4, 6.3, 6.5).

The tables are created by the alembic revision in
``ckanext/rewi_schemas/migration/rewi_access/versions`` (``ckan db upgrade -p rewi_access``);
these mappings only read and write them. Every index is also declared here,
because the models share CKAN's metadata: anything that runs
``metadata.create_all()`` before the migration (ckanext-validation's
``create_tables()`` does) then creates the same structure, and the migration
adopts it.

There are deliberately no foreign keys to ``package``, ``resource``,
``"user"`` or ``"group"``: these rows are the governance trail (R12) and must
outlive a purged dataset or user.
"""
import datetime
import uuid
from typing import Any, Dict, List, Optional

from sqlalchemy import (BigInteger, Boolean, CheckConstraint, Column,
                        DateTime, Index, Integer, UnicodeText, or_, text)
from sqlalchemy.dialects.postgresql import JSONB

import ckan.model as model
from ckan.plugins import toolkit

REQUEST_STATUSES = ('pending', 'approved', 'denied', 'withdrawn', 'expired')
MEMBERSHIP_STATUSES = ('pending', 'approved', 'denied', 'withdrawn')
PENDING = 'pending'


def _uuid() -> str:
    return str(uuid.uuid4())


def now() -> datetime.datetime:
    """Timezone-aware UTC now; every timestamp column is timestamptz."""
    return datetime.datetime.now(datetime.timezone.utc)


def _iso(value: Optional[datetime.datetime]) -> Optional[str]:
    return value.isoformat() if value else None


def _in(column: str, values) -> str:
    return '{} IN ({})'.format(column, ', '.join(
        "'{}'".format(v) for v in values))


class AccessRequest(toolkit.BaseModel):
    """A logged-in non-member asking an owner for META-ONLY files (R21)."""
    __tablename__ = 'rewi_access_request'
    __table_args__ = (
        # One open request per person and dataset; decided ones stay as
        # history, so the constraint is partial.
        Index('rewi_access_request_one_pending_idx',
              'requester_id', 'package_id', unique=True,
              postgresql_where=text("status = 'pending'")),
        Index('rewi_access_request_org_status_idx', 'org_id', 'status'),
        Index('rewi_access_request_package_idx', 'package_id'),
        CheckConstraint(_in('status', REQUEST_STATUSES),
                        name='rewi_access_request_status_check'),
        CheckConstraint('requested_days IS NULL OR requested_days > 0',
                        name='rewi_access_request_days_check'),
    )

    id = Column(UnicodeText, primary_key=True, default=_uuid)
    package_id = Column(UnicodeText, nullable=False)
    resource_id = Column(UnicodeText)
    org_id = Column(UnicodeText)
    requester_id = Column(UnicodeText, nullable=False)
    intended_use = Column(UnicodeText)
    message = Column(UnicodeText)
    requested_days = Column(Integer)
    terms_accepted = Column(Boolean, nullable=False, default=False)
    status = Column(UnicodeText, nullable=False, default=PENDING)
    created = Column(DateTime(timezone=True), nullable=False, default=now)
    decided_by = Column(UnicodeText)
    decided_at = Column(DateTime(timezone=True))
    decision_note = Column(UnicodeText)

    def as_dict(self) -> Dict[str, Any]:
        return {
            'id': self.id,
            'package_id': self.package_id,
            'resource_id': self.resource_id,
            'org_id': self.org_id,
            'requester_id': self.requester_id,
            'intended_use': self.intended_use,
            'message': self.message,
            'requested_days': self.requested_days,
            'terms_accepted': bool(self.terms_accepted),
            'status': self.status,
            'created': _iso(self.created),
            'decided_by': self.decided_by,
            'decided_at': _iso(self.decided_at),
            'decision_note': self.decision_note,
        }


class AccessGrant(toolkit.BaseModel):
    """A time-limited right to download META-ONLY files.

    ``resource_id`` NULL means the whole dataset. A grant is active while
    ``revoked_at IS NULL AND expires_at > now()``; the download check reads
    exactly that on every request, so expiry never depends on cron.
    ``expired_at`` and ``reminder_sent_at`` only record that the nightly
    ``ckan rewi-access expire`` has written the audit row and sent the
    notices, so it never sends them twice.
    """
    __tablename__ = 'rewi_access_grant'
    __table_args__ = (
        Index('rewi_access_grant_user_package_idx', 'user_id', 'package_id'),
        Index('rewi_access_grant_package_idx', 'package_id'),
        Index('rewi_access_grant_expires_idx', 'expires_at'),
    )

    id = Column(UnicodeText, primary_key=True, default=_uuid)
    request_id = Column(UnicodeText)
    package_id = Column(UnicodeText, nullable=False)
    resource_id = Column(UnicodeText)
    user_id = Column(UnicodeText, nullable=False)
    granted_by = Column(UnicodeText)
    granted_at = Column(DateTime(timezone=True), nullable=False, default=now)
    expires_at = Column(DateTime(timezone=True), nullable=False)
    revoked_at = Column(DateTime(timezone=True))
    revoked_by = Column(UnicodeText)
    expired_at = Column(DateTime(timezone=True))
    reminder_sent_at = Column(DateTime(timezone=True))

    def is_active(self, at: Optional[datetime.datetime] = None) -> bool:
        at = at or now()
        return self.revoked_at is None and self.expires_at > at

    def covers(self, resource_id: Optional[str]) -> bool:
        return self.resource_id is None or self.resource_id == resource_id

    def as_dict(self) -> Dict[str, Any]:
        return {
            'id': self.id,
            'request_id': self.request_id,
            'package_id': self.package_id,
            'resource_id': self.resource_id,
            'user_id': self.user_id,
            'granted_by': self.granted_by,
            'granted_at': _iso(self.granted_at),
            'expires_at': _iso(self.expires_at),
            'revoked_at': _iso(self.revoked_at),
            'revoked_by': self.revoked_by,
            'active': self.is_active(),
        }


class DownloadEvent(toolkit.BaseModel):
    """One successful download, by any channel (feeds R23's dashboard)."""
    __tablename__ = 'rewi_download_event'
    __table_args__ = (
        Index('rewi_download_event_org_ts_idx', 'org_id', 'ts'),
        Index('rewi_download_event_resource_idx', 'resource_id'),
    )

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    ts = Column(DateTime(timezone=True), nullable=False, default=now)
    resource_id = Column(UnicodeText)
    package_id = Column(UnicodeText)
    org_id = Column(UnicodeText)
    user_id = Column(UnicodeText)
    tier = Column(UnicodeText)
    channel = Column(UnicodeText, nullable=False)
    grant_id = Column(UnicodeText)


class Audit(toolkit.BaseModel):
    """Governance events core activity does not record (R12)."""
    __tablename__ = 'rewi_audit'
    __table_args__ = (
        Index('rewi_audit_object_ts_idx', 'object_id', 'ts'),
        Index('rewi_audit_org_ts_idx', 'org_id', 'ts'),
    )

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    ts = Column(DateTime(timezone=True), nullable=False, default=now)
    actor_id = Column(UnicodeText)
    action = Column(UnicodeText, nullable=False)
    object_type = Column(UnicodeText)
    object_id = Column(UnicodeText)
    org_id = Column(UnicodeText)
    detail = Column(JSONB)

    def as_dict(self) -> Dict[str, Any]:
        return {
            'id': self.id,
            'ts': _iso(self.ts),
            'actor_id': self.actor_id,
            'action': self.action,
            'object_type': self.object_type,
            'object_id': self.object_id,
            'org_id': self.org_id,
            'detail': self.detail or {},
        }


class MembershipRequest(toolkit.BaseModel):
    """A registered user asking to join an organization (R18).

    The request itself grants nothing (R26); only an org Administrator's
    approval, which calls ``organization_member_create``, does (R27).
    ``decided_role`` records the role the Administrator actually chose.
    """
    __tablename__ = 'rewi_membership_request'
    __table_args__ = (
        Index('rewi_membership_request_one_pending_idx',
              'user_id', 'org_id', unique=True,
              postgresql_where=text("status = 'pending'")),
        Index('rewi_membership_request_org_status_idx', 'org_id', 'status'),
        CheckConstraint(_in('status', MEMBERSHIP_STATUSES),
                        name='rewi_membership_request_status_check'),
    )

    id = Column(UnicodeText, primary_key=True, default=_uuid)
    org_id = Column(UnicodeText, nullable=False)
    user_id = Column(UnicodeText, nullable=False)
    message = Column(UnicodeText)
    requested_role = Column(UnicodeText, nullable=False, default='member')
    status = Column(UnicodeText, nullable=False, default=PENDING)
    created = Column(DateTime(timezone=True), nullable=False, default=now)
    decided_by = Column(UnicodeText)
    decided_at = Column(DateTime(timezone=True))
    decision_note = Column(UnicodeText)
    decided_role = Column(UnicodeText)

    def as_dict(self) -> Dict[str, Any]:
        return {
            'id': self.id,
            'org_id': self.org_id,
            'user_id': self.user_id,
            'message': self.message,
            'requested_role': self.requested_role,
            'status': self.status,
            'created': _iso(self.created),
            'decided_by': self.decided_by,
            'decided_at': _iso(self.decided_at),
            'decision_note': self.decision_note,
            'decided_role': self.decided_role,
        }


class ProjectJoinRequest(toolkit.BaseModel):
    """A user asking to join a research project as a person (client request
    2026-11-20: lets members of hidden organizations take part without
    their organization being named).

    Approval by an Administrator of the project's lead organization adds
    the user to the project's ``project_members`` with ``decided_role``
    (research/join.py). The request itself grants nothing.
    """
    __tablename__ = 'rewi_project_join_request'
    __table_args__ = (
        Index('rewi_project_join_request_one_pending_idx',
              'user_id', 'project_id', unique=True,
              postgresql_where=text("status = 'pending'")),
        Index('rewi_project_join_request_project_status_idx', 'project_id',
              'status'),
        CheckConstraint(_in('status', MEMBERSHIP_STATUSES),
                        name='rewi_project_join_request_status_check'),
    )

    id = Column(UnicodeText, primary_key=True, default=_uuid)
    project_id = Column(UnicodeText, nullable=False)
    user_id = Column(UnicodeText, nullable=False)
    message = Column(UnicodeText)
    requested_role = Column(UnicodeText, nullable=False,
                            default='Contributor')
    status = Column(UnicodeText, nullable=False, default=PENDING)
    created = Column(DateTime(timezone=True), nullable=False, default=now)
    decided_by = Column(UnicodeText)
    decided_at = Column(DateTime(timezone=True))
    decision_note = Column(UnicodeText)
    decided_role = Column(UnicodeText)

    def as_dict(self) -> Dict[str, Any]:
        return {
            'id': self.id,
            'project_id': self.project_id,
            'user_id': self.user_id,
            'message': self.message,
            'requested_role': self.requested_role,
            'status': self.status,
            'created': _iso(self.created),
            'decided_by': self.decided_by,
            'decided_at': _iso(self.decided_at),
            'decision_note': self.decision_note,
            'decided_role': self.decided_role,
        }


# -- queries -----------------------------------------------------------------

def active_grants(user_id: str, package_id: str,
                  at: Optional[datetime.datetime] = None
                  ) -> List[AccessGrant]:
    """Active grants of one user on one dataset, longest-lived first."""
    at = at or now()
    return (model.Session.query(AccessGrant)
            .filter(AccessGrant.user_id == user_id,
                    AccessGrant.package_id == package_id,
                    AccessGrant.revoked_at.is_(None),
                    AccessGrant.expires_at > at)
            .order_by(AccessGrant.expires_at.desc())
            .all())


def active_grant_for(user_id: str, package_id: str,
                     resource_id: Optional[str]) -> Optional[AccessGrant]:
    """The grant that lets ``user_id`` download ``resource_id`` now, if any.

    A dataset-wide grant (``resource_id IS NULL``) covers every resource.
    """
    at = now()
    return (model.Session.query(AccessGrant)
            .filter(AccessGrant.user_id == user_id,
                    AccessGrant.package_id == package_id,
                    AccessGrant.revoked_at.is_(None),
                    AccessGrant.expires_at > at,
                    or_(AccessGrant.resource_id.is_(None),
                        AccessGrant.resource_id == resource_id))
            .order_by(AccessGrant.expires_at.desc())
            .first())


def granted_resources(user_id: str, package_ids: List[str]
                      ) -> Dict[str, set]:
    """Active grants of one user over many datasets, in one query:
    ``{package_id: {resource_id or None, ...}}`` (None = whole dataset).
    Used to redact a page of search results at once."""
    if not package_ids:
        return {}
    rows = (model.Session.query(AccessGrant.package_id,
                                AccessGrant.resource_id)
            .filter(AccessGrant.user_id == user_id,
                    AccessGrant.package_id.in_(list(package_ids)),
                    AccessGrant.revoked_at.is_(None),
                    AccessGrant.expires_at > now())
            .all())
    result: Dict[str, set] = {}
    for package_id, resource_id in rows:
        result.setdefault(package_id, set()).add(resource_id)
    return result


def pending_request(requester_id: str,
                    package_id: str) -> Optional[AccessRequest]:
    return (model.Session.query(AccessRequest)
            .filter(AccessRequest.requester_id == requester_id,
                    AccessRequest.package_id == package_id,
                    AccessRequest.status == PENDING)
            .first())


def pending_membership(user_id: str,
                       org_id: str) -> Optional[MembershipRequest]:
    return (model.Session.query(MembershipRequest)
            .filter(MembershipRequest.user_id == user_id,
                    MembershipRequest.org_id == org_id,
                    MembershipRequest.status == PENDING)
            .first())


def audit_for(object_id: str, limit: int = 200) -> List[Audit]:
    return (model.Session.query(Audit)
            .filter(Audit.object_id == object_id)
            .order_by(Audit.ts.desc(), Audit.id.desc())
            .limit(limit)
            .all())
