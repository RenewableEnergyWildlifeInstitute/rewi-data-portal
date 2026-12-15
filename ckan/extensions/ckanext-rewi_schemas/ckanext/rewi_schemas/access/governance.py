# encoding: utf-8
"""The governance timeline of a dataset (architecture.md 5.4, R12).

One list, newest first, merged from:

- ``activity``: CKAN's activity stream (every create, update and delete);
- ``validation``: ckanext-validation's per-file runs;
- ``package_validation``: ``rewi_package_validation`` (whole-package runs);
- ``audit``: ``rewi_audit`` rows about the dataset (tier, aggregate-use,
  type and embargo changes, access requests, grants, Warehouse events);
- ``warehouse``: Evidence Warehouse load runs, through the action
  ``rewi_warehouse_load_list`` when component warehouse registers it.

Org members and sysadmins see every source. Everyone else sees only the
activity stream, and only activity titles (never snapshots; CKAN's
``public_activity_stream_detail = false`` enforces the same). Each source
is read independently: one that is missing (plugin not loaded, table not
migrated) is skipped and named in ``unavailable``, it never hides the rest.
"""
import datetime
import logging
from typing import Any, Callable, Dict, Iterable, List, Optional

import sqlalchemy as sa

import ckan.model as model
from ckan.plugins import toolkit

from ckanext.rewi_schemas.access import model as am
from ckanext.rewi_schemas.access import policy
from ckanext.rewi_schemas.access.auth import context_user

log = logging.getLogger(__name__)

SOURCES = ('activity', 'validation', 'package_validation', 'audit',
           'warehouse')
EPOCH = datetime.datetime(1970, 1, 1, tzinfo=datetime.timezone.utc)


def as_utc(value: Any) -> Optional[datetime.datetime]:
    """A timezone-aware UTC datetime from a datetime or ISO string. CKAN's
    activity and ckanext-validation store naive UTC; ours are aware."""
    if value in (None, ''):
        return None
    if isinstance(value, str):
        try:
            value = datetime.datetime.fromisoformat(
                value.replace('Z', '+00:00'))
        except ValueError:
            return None
    if not isinstance(value, datetime.datetime):
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=datetime.timezone.utc)
    return value.astimezone(datetime.timezone.utc)


def entry(source: str, ts: Any, title: str, actor_id: Optional[str] = None,
          status: Optional[str] = None,
          detail: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    return {'source': source, 'ts': as_utc(ts), 'title': title,
            'actor_id': actor_id, 'status': status, 'detail': detail or {}}


def merge(groups: Iterable[Iterable[Dict[str, Any]]],
          limit: int) -> List[Dict[str, Any]]:
    """Newest first across every source; entries without a time go last.
    ``ts`` is returned as an ISO string."""
    entries = [e for group in groups for e in group]
    entries.sort(key=lambda e: e['ts'] or EPOCH, reverse=True)
    result = []
    for item in entries[:limit]:
        item = dict(item)
        item['ts'] = item['ts'].isoformat() if item['ts'] else None
        result.append(item)
    return result


# -- sources ------------------------------------------------------------------

def activity_entries(context: Dict[str, Any], pkg: model.Package,
                     limit: int) -> List[Dict[str, Any]]:
    activities = toolkit.get_action('package_activity_list')(
        {'user': context.get('user'),
         'auth_user_obj': context.get('auth_user_obj')},
        {'id': pkg.id, 'limit': min(limit, 100)})
    return [entry('activity', a.get('timestamp'),
                  (a.get('activity_type') or 'activity').capitalize(),
                  a.get('user_id'), detail={'activity_id': a.get('id')})
            for a in activities]


def validation_entries(pkg: model.Package,
                       limit: int) -> List[Dict[str, Any]]:
    from ckanext.validation.model import Validation
    names = {r.id: (r.name or r.id) for r in pkg.resources_all
             if r.state != 'deleted'}
    if not names:
        return []
    rows = (model.Session.query(Validation)
            .filter(Validation.resource_id.in_(list(names)))
            .order_by(Validation.created.desc())
            .limit(limit).all())
    return [entry('validation', row.finished or row.created,
                  toolkit._('File validation: {}').format(
                      names.get(row.resource_id, row.resource_id)),
                  status=row.status,
                  detail={'resource_id': row.resource_id})
            for row in rows]


def package_validation_entries(pkg: model.Package,
                               limit: int) -> List[Dict[str, Any]]:
    from ckanext.rewi_schemas.packages import model as pv_model
    return [entry('package_validation', row.created,
                  toolkit._('Package validation ({})').format(
                      row.package_type),
                  status=row.status,
                  detail={'fingerprint': row.fingerprint,
                          'type_version': row.type_version,
                          'activity_id': row.activity_id})
            for row in pv_model.history(pkg.id, limit=limit)]


AUDIT_TITLES = {
    'dataset.tier_change': 'Access level changed',
    'dataset.aggregate_use_change': 'Contribution changed',
    'dataset.package_type_change': 'Package type changed',
    'dataset.embargo_set': 'Embargo set',
    'dataset.embargo_extend': 'Embargo extended',
    'dataset.embargo_shorten': 'Embargo shortened',
    'dataset.embargo_lift': 'Embargo lifted',
    # Written by ckan rewi-access lift-embargoes when the date comes.
    'dataset.embargo_ended': 'Embargo ended',
    'dataset.embargo_reminder': 'Embargo end reminder sent',
    'rewi_access_request_create': 'Access requested',
    'rewi_access_request_decide': 'Access request decided',
    'rewi_access_request_withdraw': 'Access request withdrawn',
    'rewi_access_request_expire': 'Access request expired',
    'rewi_access_grant_revoke': 'Access grant revoked',
    'rewi_access_grant_expire': 'Access grant expired',
    # Written by component warehouse (warehouse/jobs.py) on promotion.
    'warehouse.load': 'Warehouse load',
    'warehouse.fail': 'Warehouse load failed',
    'warehouse.retract': 'Warehouse data retracted',
    'warehouse.withdraw': 'Warehouse data withdrawn',
    # Written by access/comments.py (no comment text).
    'comment.approve': 'Comment approved',
    'comment.delete': 'Comment removed',
    # Written by research/minting.py.
    'doi.reserve': 'DOI reserved',
    'doi.publish': 'DOI published',
    'doi.withdraw': 'DOI withdrawn',
    'doi.delete_draft': 'Draft DOI deleted',
    # Written by warehouse/analysts/ (outside analysts' Warehouse access).
    'warehouse_access.request_create': 'Warehouse access requested',
    'warehouse_access.decide': 'Warehouse access request decided',
    'warehouse_access.withdraw': 'Warehouse access request withdrawn',
    'warehouse_access.request_expire': 'Warehouse access request expired',
    'warehouse_access.password_link': 'Warehouse password link sent',
    'warehouse_access.password_set': 'Warehouse password set',
    'warehouse_access.login_created': 'Warehouse login created',
    'warehouse_access.password_changed': 'Warehouse login password changed',
    'warehouse_access.login_failed': 'Warehouse login could not be created',
    'warehouse_access.revoke': 'Warehouse access revoked',
    'warehouse_access.expire': 'Warehouse access expired',
    'warehouse_access.login_dropped': 'Warehouse login removed',
    'warehouse_access.org_notified': 'Organization told of Warehouse access',
    'warehouse_access.extract_request': 'Warehouse download requested',
    'warehouse_access.extract_built': 'Warehouse download prepared',
    'warehouse_access.extract_failed': 'Warehouse download failed',
    'warehouse_access.download': 'Warehouse download fetched',
}


def audit_entries(pkg: model.Package, limit: int) -> List[Dict[str, Any]]:
    rows = (model.Session.query(am.Audit)
            .filter(sa.or_(am.Audit.object_id == pkg.id,
                           am.Audit.detail['package_id'].astext == pkg.id))
            .order_by(am.Audit.ts.desc(), am.Audit.id.desc())
            .limit(limit).all())
    return [entry('audit', row.ts,
                  toolkit._(AUDIT_TITLES.get(row.action, row.action)),
                  row.actor_id, detail=dict(row.detail or {},
                                            action=row.action))
            for row in rows]


def warehouse_entries(context: Dict[str, Any], pkg: model.Package,
                      limit: int) -> List[Dict[str, Any]]:
    try:
        action = toolkit.get_action('rewi_warehouse_load_list')
    except (KeyError, AttributeError):
        return []
    runs = action({'user': context.get('user'),
                   'auth_user_obj': context.get('auth_user_obj')},
                  {'package_id': pkg.id})
    if isinstance(runs, dict):
        runs = runs.get('results') or runs.get('load_runs') or []
    result = []
    for run in list(runs)[:limit]:
        result.append(entry(
            'warehouse', run.get('finished_at') or run.get('started_at'),
            toolkit._('Warehouse load'), run.get('triggered_by'),
            status=run.get('status'),
            detail={k: run.get(k) for k in (
                'load_id', 'fingerprint', 'row_counts',
                'ckan_activity_id') if k in run}))
    return result


def _safe(name: str, read: Callable[[], List[Dict[str, Any]]],
          unavailable: List[str]) -> List[Dict[str, Any]]:
    try:
        return read()
    except (toolkit.NotAuthorized, toolkit.ObjectNotFound):
        return []
    except Exception:
        model.Session.rollback()
        log.warning('governance: source %s unavailable', name, exc_info=True)
        unavailable.append(name)
        return []


def timeline(context: Dict[str, Any], pkg: model.Package,
             limit: int = 200) -> Dict[str, Any]:
    user = context_user(context)
    detailed = policy.is_member_or_sysadmin(user, pkg.owner_org)
    unavailable: List[str] = []
    groups = [_safe('activity',
                    lambda: activity_entries(context, pkg, limit),
                    unavailable)]
    if detailed:
        groups += [
            _safe('validation', lambda: validation_entries(pkg, limit),
                  unavailable),
            _safe('package_validation',
                  lambda: package_validation_entries(pkg, limit),
                  unavailable),
            _safe('audit', lambda: audit_entries(pkg, limit), unavailable),
            _safe('warehouse',
                  lambda: warehouse_entries(context, pkg, limit),
                  unavailable),
        ]
    entries = merge(groups, limit)
    for item in entries:
        actor = model.User.get(item['actor_id']) if item['actor_id'] \
            else None
        item['actor'] = actor.name if actor is not None else None
    return {'package_id': pkg.id, 'detailed': detailed, 'entries': entries,
            'unavailable': unavailable}
