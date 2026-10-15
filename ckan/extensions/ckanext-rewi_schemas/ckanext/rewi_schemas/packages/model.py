# encoding: utf-8
"""``rewi_package_validation``: append-only package validation history.

The table is created by the alembic revision in
``migration/rewi_schemas/versions`` (``ckan db upgrade -p rewi_schemas``);
this mapping only reads and writes it.
"""
import datetime
import uuid
from typing import Any, Dict, List, Optional

from sqlalchemy import Column, DateTime, Index, String, UnicodeText, text
from sqlalchemy.dialects.postgresql import JSONB, UUID

import ckan.model as model
from ckan.plugins import toolkit


def _uuid() -> str:
    return str(uuid.uuid4())


def _now() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc)


class PackageValidation(toolkit.BaseModel):
    __tablename__ = 'rewi_package_validation'
    __table_args__ = (
        Index('rewi_package_validation_package_created_idx',
              'package_id', text('created DESC')),
    )

    id = Column(UUID(as_uuid=False), primary_key=True, default=_uuid)
    package_id = Column(UnicodeText, nullable=False)
    fingerprint = Column(String(40), nullable=False)
    package_type = Column(UnicodeText, nullable=False)
    type_version = Column(UnicodeText)
    status = Column(UnicodeText, nullable=False)
    report = Column(JSONB)
    activity_id = Column(UnicodeText)
    created = Column(DateTime(timezone=True), nullable=False, default=_now)

    def as_dict(self, include_report: bool = True) -> Dict[str, Any]:
        data = {
            'id': self.id,
            'package_id': self.package_id,
            'fingerprint': self.fingerprint,
            'package_type': self.package_type,
            'type_version': self.type_version,
            'status': self.status,
            'activity_id': self.activity_id,
            'created': self.created.isoformat() if self.created else None,
        }
        if include_report:
            data['report'] = self.report
        return data


def record(package_id: str, fingerprint: str, package_type: str,
           type_version: Optional[str], status: str,
           report: Dict[str, Any],
           activity_id: Optional[str] = None) -> PackageValidation:
    """Insert one history row and commit it."""
    row = PackageValidation(
        package_id=package_id, fingerprint=fingerprint,
        package_type=package_type, type_version=type_version,
        status=status, report=report, activity_id=activity_id)
    model.Session.add(row)
    model.Session.commit()
    return row


def latest(package_id: str) -> Optional[PackageValidation]:
    return (model.Session.query(PackageValidation)
            .filter(PackageValidation.package_id == package_id)
            .order_by(PackageValidation.created.desc())
            .first())


def history(package_id: str, limit: int = 20) -> List[PackageValidation]:
    return (model.Session.query(PackageValidation)
            .filter(PackageValidation.package_id == package_id)
            .order_by(PackageValidation.created.desc())
            .limit(limit)
            .all())


def latest_activity_id(package_id: str) -> Optional[str]:
    """Most recent activity for the dataset, so a validation row can be
    tied to the edit that triggered it (governance, R12). Returns None when
    the activity plugin is not enabled."""
    try:
        from ckanext.activity.model import Activity
    except ImportError:
        return None
    try:
        row = (model.Session.query(Activity.id)
               .filter(Activity.object_id == package_id)
               .order_by(Activity.timestamp.desc())
               .first())
    except Exception:  # table missing when the plugin was never enabled
        model.Session.rollback()
        return None
    return row[0] if row else None
