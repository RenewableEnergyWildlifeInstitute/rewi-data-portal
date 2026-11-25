# encoding: utf-8
"""Activity snapshots for people outside the owning organization
(architecture.md 5.4 item 5, 6.4 E4/E11, 6.6; R2, R12, R21).

Every CKAN activity stores a full ``package_show`` snapshot of the dataset,
including ``rewi_spatial_exact`` and every resource URL. In CKAN 2.11 the
list actions (``package_activity_list``, ``organization_activity_list``,
``recently_changed_packages_activity_list``, ...) and ``activity_show``
with ``include_data=false`` return those snapshots to anyone who can see
the dataset, ``ckan.auth.public_activity_stream_detail = false``
notwithstanding: that setting only guards the ``include_data`` *auth*
path. Verified against 2.11.6: an anonymous caller read a META-ONLY
dataset's exact study area from ``package_activity_list``.

So for everyone but sysadmins and members of the dataset's organization:

- the list actions and ``activity_show`` keep each activity but shrink its
  ``data.package`` to a stub (id, name, title, type, owner_org, private,
  state): what the stream templates need for the activity title. With
  ``public_activity_stream_detail = true`` the snapshot is kept but redacted
  like package_show (no exact geometry, gated URLs);
- ``activity_data_show`` and ``activity_diff``, which exist to return
  snapshot data, are refused (chained auth).

Members and sysadmins see snapshots unchanged, as on the Governance tab.
"""
import logging
from typing import Any, Dict, Iterable, Optional, Set

import ckan.authz as authz
import ckan.model as model
from ckan.plugins import toolkit

from ckanext.rewi_schemas.access import config as cfg
from ckanext.rewi_schemas.access import policy

log = logging.getLogger(__name__)

#: Snapshot keys an outsider keeps: enough for the activity stream's
#: "X updated the dataset Y" line and link.
STUB_KEYS = ('id', 'name', 'title', 'type', 'owner_org', 'private', 'state')

#: Read actions that return activity dicts (with ``data``) and are chained.
LIST_ACTIONS = (
    'package_activity_list',
    'organization_activity_list',
    'group_activity_list',
    'user_activity_list',
    'recently_changed_packages_activity_list',
    'dashboard_activity_list',
)


def public_detail() -> bool:
    return authz.check_config_permission('public_activity_stream_detail')


class Viewer(object):
    """Who is reading activities, decided once per call (before the
    original action runs and possibly changes the context)."""

    def __init__(self, context: Dict[str, Any]):
        self.trusted = bool(context.get('ignore_auth'))
        self.user = policy.user_object(
            context.get('auth_user_obj') or context.get('user') or None)
        self._orgs: Optional[Set[str]] = None

    @property
    def sees_everything(self) -> bool:
        return self.trusted or bool(self.user is not None
                                    and self.user.sysadmin)

    def member_orgs(self) -> Set[str]:
        if self._orgs is None:
            self._orgs = policy.member_org_ids(self.user)
        return self._orgs

    def is_member(self, org_id: Optional[str]) -> bool:
        return bool(org_id) and org_id in self.member_orgs()


def _owner_org(activity: Dict[str, Any], snapshot: Dict[str, Any]
               ) -> Optional[str]:
    """The organization that owns the dataset *now* (it decides who may
    read its history), falling back to the snapshot's for purged ones."""
    pkg = model.Package.get(activity.get('object_id') or '') \
        if activity.get('object_id') else None
    if pkg is not None:
        return pkg.owner_org
    return snapshot.get('owner_org')


def stub(snapshot: Dict[str, Any]) -> Dict[str, Any]:
    return {key: snapshot.get(key) for key in STUB_KEYS if key in snapshot}


def _redacted(snapshot: Dict[str, Any], viewer: Viewer) -> Dict[str, Any]:
    """The snapshot as package_show would show it to ``viewer`` now."""
    from ckanext.rewi_schemas.access import redaction
    pkg_dict = dict(snapshot)
    access = policy.PackageAccess(viewer.user, pkg_dict,
                                  member_orgs=viewer.member_orgs())
    redaction.redact_package(pkg_dict, access)
    # An old snapshot's ``spatial`` is the area as it was published then,
    # which was the exact shape if the dataset was once PUBLIC with exact
    # precision (security review L2): never show it to outsiders.
    if not access.sees_exact:
        pkg_dict.pop('spatial', None)
        pkg_dict.pop(cfg.PLACES_FIELD, None)
        if isinstance(pkg_dict.get('extras'), list):
            pkg_dict['extras'] = [
                e for e in pkg_dict['extras']
                if not (isinstance(e, dict) and e.get('key') in (
                    'spatial', cfg.PLACES_FIELD))]
    return pkg_dict


def protect(activity: Any, viewer: Viewer, detail: bool) -> Any:
    """Shrink or redact one activity dict's package snapshot in place."""
    if not isinstance(activity, dict):
        return activity
    data = activity.get('data')
    if not isinstance(data, dict) or not isinstance(data.get('package'),
                                                    dict):
        return activity
    snapshot = data['package']
    if viewer.is_member(_owner_org(activity, snapshot)):
        return activity
    activity['data'] = dict(data, package=_redacted(snapshot, viewer)
                            if detail else stub(snapshot))
    return activity


def protect_all(activities: Iterable[Any], viewer: Viewer) -> None:
    if viewer.sees_everything:
        return
    detail = public_detail()
    for activity in activities:
        protect(activity, viewer, detail)


def visible(activity: Any, viewer: Viewer) -> bool:
    """Organization governance activities (org_activity.py: member added,
    access granted or denied) are for the organization's members and
    sysadmins only; CKAN's own permission labels only cover package
    activities."""
    from ckanext.rewi_schemas.access import org_activity
    if viewer.sees_everything or not org_activity.is_org_governance(
            activity):
        return True
    return viewer.is_member(activity.get('object_id'))


def filter_list(activities: Any, viewer: Viewer) -> Any:
    """The list with governance activities the viewer may not see
    removed, and the rest protected (protect_all)."""
    if not isinstance(activities, list):
        return activities
    kept = [a for a in activities if visible(a, viewer)]
    protect_all(kept, viewer)
    return kept


def _chain(name: str):
    @toolkit.chained_action
    @toolkit.side_effect_free
    def chained(original_action, context, data_dict):
        viewer = Viewer(context)
        if name in ('organization_activity_list', 'group_activity_list'):
            from ckanext.rewi_schemas.access import hidden_orgs
            hidden_orgs.raise_if_unseen(context, data_dict.get('id'))
        return filter_list(original_action(context, data_dict), viewer)

    chained.__name__ = name
    chained.__doc__ = ('{}: package snapshots shrink to a stub for people '
                       'outside the dataset\'s organization (see '
                       'access/activity.py).').format(name)
    return chained


@toolkit.chained_action
@toolkit.side_effect_free
def activity_show(original_action, context, data_dict):
    """``include_data=false`` only skips the update-permission check; the
    action still returns the whole snapshot."""
    viewer = Viewer(context)
    try:
        result = original_action(context, data_dict)
    except toolkit.NotAuthorized:
        # A governance activity is not even confirmed to exist.
        if _governance_org(data_dict.get('id')) is not None:
            raise toolkit.ObjectNotFound()
        raise
    if not visible(result, viewer):
        raise toolkit.ObjectNotFound()
    protect_all([result], viewer)
    return result


@toolkit.chained_action
@toolkit.side_effect_free
def package_activity_list(original_action, context, data_dict):
    """One dataset's stream, with the snapshot protection of the other list
    actions plus the E1/R21 collapse: CKAN core authorises this through
    ``package_show``, so for a PRIVATE dataset a non-member gets a 403 that
    names the package id, while a nonexistent id gives a 404. Answer 404 for
    both so the private stream is indistinguishable from a missing one and
    its id never leaks."""
    viewer = Viewer(context)
    try:
        result = original_action(context, data_dict)
    except toolkit.NotAuthorized:
        if policy.hidden_from_context(context, data_dict.get('id')):
            raise toolkit.ObjectNotFound()
        raise
    return filter_list(result, viewer)


def get_actions() -> Dict[str, Any]:
    actions = {name: _chain(name) for name in LIST_ACTIONS
               if name != 'package_activity_list'}
    actions['package_activity_list'] = package_activity_list
    actions['activity_show'] = activity_show
    return actions


# -- auth: actions that exist to return snapshot data -------------------------

def _activity_owner_org(activity_id: Optional[str]) -> Optional[str]:
    from ckanext.activity.model import Activity
    row = model.Session.query(Activity).get(activity_id) \
        if activity_id else None
    if row is None:
        return None
    if 'package' not in (row.activity_type or ''):
        return None
    pkg = model.Package.get(row.object_id)
    if pkg is not None:
        return pkg.owner_org
    return ((row.data or {}).get('package') or {}).get('owner_org')


def _members_only(next_auth, context, data_dict, activity_ids):
    result = next_auth(context, data_dict)
    if not result.get('success'):
        return result
    user = policy.user_object(context.get('auth_user_obj')
                              or context.get('user') or None)
    for activity_id in activity_ids:
        org_id = _activity_owner_org(activity_id)
        if org_id is not None and not policy.is_member_or_sysadmin(
                user, org_id):
            return {'success': False, 'msg': toolkit._(
                'Only members of the owning organization can see earlier '
                'versions of this dataset.')}
    return result


@toolkit.chained_auth_function
@toolkit.auth_allow_anonymous_access
def activity_data_show(next_auth, context, data_dict):
    return _members_only(next_auth, context, data_dict,
                         [data_dict.get('id')])


@toolkit.chained_auth_function
@toolkit.auth_allow_anonymous_access
def activity_diff(next_auth, context, data_dict):
    """The diff is computed against the previous activity of the same
    object, so the owner of ``id`` decides."""
    return _members_only(next_auth, context, data_dict,
                         [data_dict.get('id')])


def _governance_org(activity_id: Optional[str]) -> Optional[str]:
    """The organization of a governance activity (org_activity.py), or
    None for any other activity."""
    from ckanext.activity.model import Activity
    from ckanext.rewi_schemas.access import org_activity
    row = model.Session.query(Activity).get(activity_id) \
        if activity_id else None
    if row is None or row.activity_type not in org_activity.TYPES:
        return None
    return row.object_id


@toolkit.chained_auth_function
@toolkit.auth_allow_anonymous_access
def activity_show_auth(next_auth, context, data_dict):
    """CKAN's activity_show auth only knows package activities. Governance
    activities on an organization are for its members and sysadmins."""
    org_id = _governance_org(data_dict.get('id'))
    if org_id is None:
        return next_auth(context, data_dict)
    user = policy.user_object(context.get('auth_user_obj')
                              or context.get('user') or None)
    if policy.is_member_or_sysadmin(user, org_id):
        return {'success': True}
    return {'success': False, 'msg': toolkit._('Activity not found')}


def get_auth_functions() -> Dict[str, Any]:
    return {'activity_data_show': activity_data_show,
            'activity_diff': activity_diff,
            'activity_show': activity_show_auth}
