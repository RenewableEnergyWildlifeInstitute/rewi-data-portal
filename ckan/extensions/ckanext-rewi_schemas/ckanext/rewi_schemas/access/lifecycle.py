# encoding: utf-8
"""Nightly housekeeping of requests and grants (architecture.md 6.5).

Run by ``ckan rewi-access expire`` from cron. Nothing here is needed for
security: the download check reads ``expires_at`` on every request, so a
grant stops working at its expiry whether or not this ever runs. This
records what happened (audit rows, statuses) and tells people about it:

- grants whose ``expires_at`` has passed get ``expired_at`` and an audit
  row (once);
- pending requests nobody decided within ``rewi.access.request_expiry_days``
  become ``expired``, with an audit row and a note to the requester;
- grants ending within ``rewi.access.reminder_days`` get one reminder.
"""
import datetime
import logging
from typing import Dict, Optional

import ckan.model as model
from ckan.plugins import toolkit

from ckanext.rewi_schemas.access import audit
from ckanext.rewi_schemas.access import config as cfg
from ckanext.rewi_schemas.access import mail
from ckanext.rewi_schemas.access import model as am

log = logging.getLogger(__name__)


def _package(package_id: Optional[str]) -> Optional[model.Package]:
    return model.Package.get(package_id) if package_id else None


def expire_grants(at: datetime.datetime) -> int:
    rows = (model.Session.query(am.AccessGrant)
            .filter(am.AccessGrant.expires_at <= at,
                    am.AccessGrant.revoked_at.is_(None),
                    am.AccessGrant.expired_at.is_(None))
            .all())
    for grant in rows:
        grant.expired_at = at
        pkg = _package(grant.package_id)
        audit.write_audit(None, 'rewi_access_grant_expire', 'access_grant',
                          grant.id, pkg.owner_org if pkg else None,
                          {'package_id': grant.package_id,
                           'user_id': grant.user_id,
                           'expires_at': grant.expires_at.isoformat()},
                          commit=False)
    model.Session.commit()
    return len(rows)


def expire_requests(at: datetime.datetime) -> int:
    days = cfg.request_expiry_days()
    cutoff = at - datetime.timedelta(days=days)
    rows = (model.Session.query(am.AccessRequest)
            .filter(am.AccessRequest.status == am.PENDING,
                    am.AccessRequest.created <= cutoff)
            .all())
    for req in rows:
        req.status = 'expired'
        req.decided_at = at
        audit.write_audit(None, 'rewi_access_request_expire',
                          'access_request', req.id, req.org_id,
                          {'package_id': req.package_id, 'days': days},
                          commit=False)
    model.Session.commit()
    for req in rows:
        pkg = _package(req.package_id)
        if pkg is not None:
            mail.send(model.User.get(req.requester_id),
                      toolkit._('Your access request for {} expired').format(
                          pkg.title or pkg.name),
                      'access_request_expired.txt',
                      {'package': pkg, 'days': days})
    return len(rows)


def send_reminders(at: datetime.datetime) -> int:
    horizon = at + datetime.timedelta(days=cfg.reminder_days())
    rows = (model.Session.query(am.AccessGrant)
            .filter(am.AccessGrant.revoked_at.is_(None),
                    am.AccessGrant.expires_at > at,
                    am.AccessGrant.expires_at <= horizon,
                    am.AccessGrant.reminder_sent_at.is_(None))
            .all())
    sent = 0
    for grant in rows:
        pkg = _package(grant.package_id)
        if pkg is None or pkg.state == 'deleted':
            grant.reminder_sent_at = at
            continue
        mail.send(model.User.get(grant.user_id),
                  toolkit._('Your access to {} ends soon').format(
                      pkg.title or pkg.name),
                  'grant_reminder.txt',
                  {'package': pkg,
                   'expires': grant.expires_at.strftime('%Y-%m-%d %H:%M')})
        # Marked even if SMTP failed: one attempt, never a daily repeat.
        grant.reminder_sent_at = at
        sent += 1
    model.Session.commit()
    return sent


def expire_warehouse_requests(at: datetime.datetime) -> int:
    """Undecided Warehouse access requests expire after
    ``rewi.warehouse_access.request_expiry_days`` (60). Grants end in
    ``ckan rewi-warehouse analyst-logins sync``, which also drops logins."""
    from ckanext.rewi_schemas.warehouse.analysts import config as wha
    days = wha.request_expiry_days()
    cutoff = at - datetime.timedelta(days=days)
    rows = (model.Session.query(am.WarehouseAccessRequest)
            .filter(am.WarehouseAccessRequest.status == am.PENDING,
                    am.WarehouseAccessRequest.created <= cutoff)
            .all())
    for req in rows:
        req.status = 'expired'
        req.decided_at = at
        audit.write_audit(None, 'warehouse_access.request_expire',
                          'warehouse_access_request', req.id, None,
                          {'days': days, 'user_id': req.requester_id},
                          commit=False)
    model.Session.commit()
    for req in rows:
        mail.send(model.User.get(req.requester_id),
                  toolkit._('Your Warehouse access request expired'),
                  'warehouse_request_expired.txt', {'days': days})
    return len(rows)


def expire(at: Optional[datetime.datetime] = None) -> Dict[str, int]:
    at = at or am.now()
    return {
        'grants_expired': expire_grants(at),
        'requests_expired': expire_requests(at),
        'reminders_sent': send_reminders(at),
        'warehouse_requests_expired': expire_warehouse_requests(at),
    }
