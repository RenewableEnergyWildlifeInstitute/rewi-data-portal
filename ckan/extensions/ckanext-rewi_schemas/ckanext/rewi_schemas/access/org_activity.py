# encoding: utf-8
"""Organization activities for governance events (client request
2026-11-20): **Member Added**, **Access Granted**, **Access Denied**.

They are ordinary CKAN activities on the organization (``object_id`` = the
organization), so they appear in its Activity Stream, in the type filter
there, on the actor's profile and on followers' dashboards. CKAN's
permission-label filter only applies to activity types ending in
"package", so these would be readable by everyone who can see the
organization; they name people and sometimes PRIVATE datasets. The
access plugin's activity chain (access/activity.py) therefore drops them
for everyone but the organization's members and sysadmins, on every list
action and on ``activity_show``.

``register_types`` adds the types to ckanext-activity's validator tables at
start-up, so ``activity_create`` accepts them and the organization page
offers them in its "Activity type" filter.
"""
import logging
from typing import Any, Dict, Optional

import ckan.model as model
from ckan.plugins import toolkit

log = logging.getLogger(__name__)

MEMBER_ADDED = 'member added'
ACCESS_GRANTED = 'access granted'
ACCESS_DENIED = 'access denied'
TYPES = (MEMBER_ADDED, ACCESS_GRANTED, ACCESS_DENIED)


def register_types() -> None:
    try:
        from ckanext.activity.logic import validators
    except ImportError:  # activity plugin not installed
        return
    for name in TYPES:
        validators.VALIDATORS_ORGANIZATION_ACTIVITY_TYPES.setdefault(
            name, 'group_id_exists')
        validators.object_id_validators.setdefault(name, 'group_id_exists')


def is_org_governance(activity: Any) -> bool:
    return isinstance(activity, dict) and \
        activity.get('activity_type') in TYPES


def _user(user_id: Optional[str]) -> Optional[Dict[str, Any]]:
    user = model.User.get(user_id) if user_id else None
    if user is None:
        return None
    return {'id': user.id, 'name': user.name,
            'display_name': user.display_name}


def _package(pkg: Optional[model.Package]) -> Optional[Dict[str, Any]]:
    if pkg is None:
        return None
    return {'id': pkg.id, 'name': pkg.name, 'title': pkg.title,
            'type': pkg.type, 'private': bool(pkg.private)}


def record(org_id: Optional[str], actor_id: Optional[str],
           activity_type: str, data: Dict[str, Any]) -> None:
    """Add one organization activity. Never raises: the decision it
    reports is already committed."""
    if not org_id or not toolkit.config.get('ckan.activity_streams_enabled',
                                            True):
        return
    try:
        from ckanext.activity.model import Activity
    except ImportError:
        return
    group = model.Group.get(org_id)
    if group is None:
        return
    try:
        payload = dict(data, group={'id': group.id, 'name': group.name,
                                    'title': group.title,
                                    'is_organization': True})
        activity = Activity(actor_id or '', group.id, activity_type,
                            payload, permission_labels=[
                                'member-' + group.id])
        model.Session.add(activity)
        model.Session.commit()
    except Exception:
        model.Session.rollback()
        log.exception('Could not record "%s" activity on %s',
                      activity_type, org_id)


def member_added(org_id: str, actor_id: Optional[str], user_id: str,
                 capacity: Optional[str]) -> None:
    record(org_id, actor_id, MEMBER_ADDED, {
        'member': _user(user_id), 'capacity': capacity})


def access_decided(pkg: model.Package, actor_id: str, requester_id: str,
                   approved: bool, grant: Optional[Dict[str, Any]] = None
                   ) -> None:
    record(pkg.owner_org, actor_id,
           ACCESS_GRANTED if approved else ACCESS_DENIED, {
               'package': _package(pkg), 'requester': _user(requester_id),
               'grant': grant or {}})
