# encoding: utf-8
"""``ckan rewi-warehouse analyst-logins sync``: the nightly reconciliation
of outside analysts' Warehouse access (cron 01:40, architecture.md 12.3).

Nothing here is needed for security: PostgreSQL ends a login at its VALID
UNTIL, and revocation drops it at once (a job). This catches up:

1. grants whose end date passed: recorded (``expired_at``, audit
   ``warehouse_access.expire``), the analyst told;
2. ended grants: login dropped, extract deleted, maintainers asked to
   remove the SSH tunnel account (once);
3. failed steps retried: logins whose creation failed, drops that failed;
4. stray logins: ``wha_`` logins of wh_analyst_ext (never REWI staff: the
   gatekeeper lists and drops only those) that belong to no active grant;
5. organization notices missed at approval or after a load;
6. warnings to analysts ``rewi.warehouse_access.reminder_days`` before the
   end (once);
7. extract files no active grant refers to.
"""
import logging
import os
from typing import Any, Dict, Optional

import ckan.model as model
from ckan.plugins import toolkit

from ckanext.rewi_schemas.access import audit, mail
from ckanext.rewi_schemas.access import model as am
from ckanext.rewi_schemas.warehouse.analysts import config as cfg
from ckanext.rewi_schemas.warehouse.analysts import gatekeeper, jobs, notify

log = logging.getLogger(__name__)

AUDIT = 'warehouse_access.'


def _q():
    return model.Session.query(am.WarehouseGrant)


def expire_grants(at) -> int:
    rows = _q().filter(am.WarehouseGrant.expires_at <= at,
                       am.WarehouseGrant.revoked_at.is_(None),
                       am.WarehouseGrant.expired_at.is_(None)).all()
    for grant in rows:
        grant.expired_at = at
        grant.password_token_hash = None
        grant.pending_verifier = None
        if grant.login_name and grant.provision_status not in ('dropped',
                                                               'none'):
            grant.provision_status = 'dropping'
        audit.write_audit(None, AUDIT + 'expire', 'warehouse_grant', grant.id,
                          None, {'user_id': grant.user_id,
                                 'login_name': grant.login_name,
                                 'expires_at': grant.expires_at.isoformat()},
                          commit=False)
    model.Session.commit()
    for grant in rows:
        mail.send(model.User.get(grant.user_id),
                  toolkit._('Your Warehouse access has ended'),
                  'warehouse_grant_ended.txt',
                  {'grant': grant, 'how': 'expired', 'reason': None})
    return len(rows)


def end_grants(at, engine) -> Dict[str, int]:
    """Drop logins and extracts of ended grants (retries included)."""
    ended = _q().filter(
        (am.WarehouseGrant.revoked_at.isnot(None)) |
        (am.WarehouseGrant.expires_at <= at)).filter(
        (am.WarehouseGrant.provision_status.in_(
            ('awaiting_password', 'queued', 'active', 'failed', 'dropping')))
        | (am.WarehouseGrant.extract_file.isnot(None))
        | (am.WarehouseGrant.extract_status.in_(('queued', 'building',
                                                 'ready', 'failed')))
        | ((am.WarehouseGrant.tunnel_notice_sent_at.is_(None))
           & am.WarehouseGrant.download_only.is_(False))).all()
    dropped = failed = 0
    for grant in ended:
        if grant.provision_status == 'awaiting_password' and \
                grant.login_created_at is None:
            # No login was ever made: nothing to drop.
            grant.provision_status = 'dropped'
            model.Session.commit()
        result = jobs.end_grant(grant.id, engine)
        if result.get('dropped'):
            dropped += 1
        elif result.get('ended'):
            failed += 1
    return {'ended_processed': len(ended), 'drop_failures': failed}


def retry_provisioning(engine) -> int:
    rows = _q().filter(am.WarehouseGrant.revoked_at.is_(None),
                       am.WarehouseGrant.expires_at > am.now(),
                       am.WarehouseGrant.provision_status.in_(
                           ('queued', 'failed')),
                       am.WarehouseGrant.pending_verifier.isnot(None)).all()
    done = 0
    for grant in rows:
        if jobs.provision_login(grant.id, engine) in ('created',
                                                      'password_set'):
            done += 1
    return done


def drop_strays(engine) -> int:
    """wha_ logins of wh_analyst_ext that no active grant owns."""
    wanted = {g.login_name for g in _q().filter(
        am.WarehouseGrant.revoked_at.is_(None),
        am.WarehouseGrant.expires_at > am.now(),
        am.WarehouseGrant.login_name.isnot(None)).all()}
    dropped = 0
    for row in gatekeeper.list_logins(engine):
        name = row['role_name']
        if name in wanted:
            continue
        try:
            gatekeeper.drop_login(engine, name)
        except Exception as exc:
            log.warning('Stray Warehouse login %s not dropped: %s', name,
                        gatekeeper.short_error(exc))
            continue
        audit.write_audit(None, AUDIT + 'login_dropped', 'warehouse_login',
                          name, None, {'login_name': name, 'stray': True},
                          commit=True)
        dropped += 1
    return dropped


def catch_up_notices() -> int:
    told = 0
    for grant in notify.active_grants(model.Session):
        try:
            told += len(notify.notify_grant(grant.id, model.Session))
        except Exception:
            model.Session.rollback()
            log.exception('Notices of Warehouse grant %s failed', grant.id)
    return told


def send_reminders(at) -> int:
    import datetime
    horizon = at + datetime.timedelta(days=cfg.reminder_days())
    rows = _q().filter(am.WarehouseGrant.revoked_at.is_(None),
                       am.WarehouseGrant.expires_at > at,
                       am.WarehouseGrant.expires_at <= horizon,
                       am.WarehouseGrant.reminder_sent_at.is_(None)).all()
    for grant in rows:
        mail.send(model.User.get(grant.user_id),
                  toolkit._('Your Warehouse access ends soon'),
                  'warehouse_grant_reminder.txt',
                  {'grant': grant,
                   'expires': grant.expires_at.strftime('%Y-%m-%d')})
        # Marked even if SMTP failed: one attempt, never a daily repeat.
        grant.reminder_sent_at = at
    model.Session.commit()
    return len(rows)


def clean_extract_files() -> int:
    keep = [g.extract_file for g in _q().filter(
        am.WarehouseGrant.revoked_at.is_(None),
        am.WarehouseGrant.expires_at > am.now(),
        am.WarehouseGrant.extract_file.isnot(None)).all()]
    removed = 0
    for path in jobs.stray_extract_files(keep):
        try:
            os.remove(path)
            removed += 1
        except OSError:
            log.warning('Could not delete %s', path)
    return removed


def sync(at=None, engine=None) -> Dict[str, Any]:
    at = at or am.now()
    result: Dict[str, Any] = {'grants_expired': expire_grants(at)}
    try:
        engine = engine or gatekeeper.engine()
    except gatekeeper.GatekeeperNotConfigured:
        log.error('%s is not set: logins cannot be dropped here',
                  gatekeeper.PROVISIONER_ENV)
        engine = None
    result.update(end_grants(at, engine) if engine is not None else
                  {'ended_processed': 0, 'drop_failures': 0})
    if engine is not None:
        result['logins_provisioned'] = retry_provisioning(engine)
        result['stray_logins_dropped'] = drop_strays(engine)
    result['orgs_notified'] = catch_up_notices()
    result['reminders_sent'] = send_reminders(at)
    result['extract_files_removed'] = clean_extract_files()
    result['gatekeeper'] = 'ok' if engine is not None else 'not configured'
    return result
