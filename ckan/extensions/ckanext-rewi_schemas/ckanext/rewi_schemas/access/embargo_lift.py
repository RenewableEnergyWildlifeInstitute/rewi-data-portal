# encoding: utf-8
"""Nightly ``ckan rewi-access lift-embargoes`` (architecture.md 6.7, 12.3).

Nothing here is needed for the release itself: downloads read the date on
every request (policy.py) and the Warehouse treats a dataset whose date has
come as eligible (warehouse/eligibility.py). This job

- records the release: one ``dataset.embargo_ended`` audit row per dataset
  and until-value (idempotent; a later, new embargo ends with its own row);
- queues the Warehouse promotion of a contributed, valid dataset whose
  embargo has just ended (``jobs.follow_eligibility``, phase 2's helper),
  when component warehouse is loaded; the nightly ``sync-catalog --full``
  would catch it too;
- reminds the owning organization's Administrators and Data Managers
  ``rewi.access.embargo_reminder_days`` before the date, once per
  until-value (``dataset.embargo_reminder`` audit row).

It never edits the dataset: the stored date stays as the record of the
embargo.
"""
import datetime
import logging
from typing import Any, Dict, Iterable, List, Optional, Tuple

import ckan.model as model
from ckan.plugins import toolkit

from ckanext.rewi_schemas.access import audit
from ckanext.rewi_schemas.access import config as cfg
from ckanext.rewi_schemas.access import embargo
from ckanext.rewi_schemas.access import mail
from ckanext.rewi_schemas.access import model as am

log = logging.getLogger(__name__)

REMINDER = 'dataset.embargo_reminder'


def embargoed_datasets() -> List[Tuple[model.Package, datetime.date]]:
    """Active datasets with an embargo date, and the date."""
    rows = (model.Session.query(model.Package, model.PackageExtra.value)
            .join(model.PackageExtra,
                  model.PackageExtra.package_id == model.Package.id)
            .filter(model.PackageExtra.key == embargo.UNTIL_FIELD,
                    model.PackageExtra.state == 'active',
                    model.Package.state == 'active',
                    model.Package.type == 'dataset')
            .all())
    out = []
    for pkg, value in rows:
        until = embargo.as_date(value)
        if until is not None:
            out.append((pkg, until))
    return out


def _recorded(action: str, package_id: str, until: datetime.date) -> bool:
    return model.Session.query(am.Audit.id).filter(
        am.Audit.action == action,
        am.Audit.object_id == package_id,
        am.Audit.detail['until'].astext == until.isoformat(),
    ).first() is not None


def _promote(package_id: str) -> Optional[str]:
    """Queue the promotion if the dataset is now loadable (warehouse)."""
    from ckan import plugins
    if not plugins.plugin_loaded('rewi_warehouse'):
        return None
    from ckanext.rewi_schemas.warehouse import jobs
    pkg = jobs.show_package(package_id)
    if pkg is None:
        return None
    try:
        return jobs.follow_eligibility(pkg, eligible_before=False)
    except Exception:
        log.exception('Could not queue the promotion of %s; the nightly '
                      'sync-catalog will', package_id)
        return None


def record_ended(items: Iterable[Tuple[model.Package, datetime.date]],
                 today: datetime.date) -> Dict[str, int]:
    ended = promoted = 0
    for pkg, until in items:
        if until > today or _recorded(embargo.ENDED, pkg.id, until):
            continue
        audit.write_audit(None, embargo.ENDED, 'package', pkg.id,
                          pkg.owner_org,
                          {'until': until.isoformat(),
                           'reason': (pkg.extras or {}).get(
                               embargo.REASON_FIELD)})
        ended += 1
        if _promote(pkg.id) == 'promote':
            promoted += 1
    return {'embargoes_ended': ended, 'promotions_queued': promoted}


def send_reminders(items: Iterable[Tuple[model.Package, datetime.date]],
                   today: datetime.date) -> int:
    horizon = today + datetime.timedelta(days=cfg.embargo_reminder_days())
    sent = 0
    for pkg, until in items:
        if not (today < until <= horizon) or \
                _recorded(REMINDER, pkg.id, until):
            continue
        extras = pkg.extras or {}
        recipients = mail.access_managers(pkg.owner_org)
        mail.send_many(
            recipients,
            toolkit._('The embargo on {} ends on {}').format(
                pkg.title or pkg.name, until.isoformat()),
            'embargo_reminder.txt',
            {'package': pkg, 'until': until.isoformat(),
             'reason': extras.get(embargo.REASON_FIELD) or '',
             'tier': extras.get(cfg.TIER_FIELD)})
        # Recorded even if SMTP failed: one attempt, never a daily repeat.
        audit.write_audit(None, REMINDER, 'package', pkg.id, pkg.owner_org,
                          {'until': until.isoformat(),
                           'recipients': sorted(u.name for u in recipients)})
        sent += 1
    return sent


def lift_embargoes(today: Optional[datetime.date] = None) -> Dict[str, Any]:
    today = today or embargo.today_utc()
    items = embargoed_datasets()
    result = record_ended(items, today)
    result['reminders_sent'] = send_reminders(items, today)
    return result

