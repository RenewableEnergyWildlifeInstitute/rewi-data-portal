# encoding: utf-8
"""Auth functions of the insights actions (architecture.md 10.3).

==========================  ===========================================
action                      who
==========================  ===========================================
rewi_stats_public           anyone (R24)
rewi_stats_coverage         anyone (R15)
rewi_stats_project_effort   anyone who may see the project (the action
                            also runs package_show on it)
rewi_stats_registered       logged-in users (R25)
rewi_org_dashboard          members of the organization in any role
                            (Viewer, Data Manager, Administrator) and
                            sysadmins (R23)
==========================  ===========================================
"""
from typing import Any, Dict, Optional

import ckan.authz as authz
import ckan.model as model
from ckan.plugins import toolkit


def _ok() -> Dict[str, Any]:
    return {'success': True}


def _no(msg: Optional[str] = None) -> Dict[str, Any]:
    return {'success': False, 'msg': msg or toolkit._('Not authorized')}


def context_user(context: Dict[str, Any]) -> Optional[model.User]:
    """The calling user, or None for anonymous callers."""
    user = context.get('auth_user_obj')
    if isinstance(user, model.User):
        return user
    name = context.get('user')
    return model.User.get(name) if name else None


def organization(ref: Optional[str]) -> Optional[model.Group]:
    """An active organization by id or name."""
    group = model.Group.get(ref) if ref else None
    if group is None or not group.is_organization or group.state != 'active':
        return None
    return group


def is_member_or_sysadmin(user: Optional[model.User], org_id: str) -> bool:
    """Any role in the organization, or a sysadmin.

    The same rule as component access's ``policy.is_member_or_sysadmin``
    (``read`` permission on the organization: every role has it), written
    out here so insights does not need rewi_access to be loaded.
    """
    if user is None:
        return False
    if user.sysadmin:
        return True
    return authz.has_user_permission_for_group_or_org(org_id, user.name,
                                                      'read')


@toolkit.auth_allow_anonymous_access
def rewi_stats_public(context, data_dict):
    return _ok()


@toolkit.auth_allow_anonymous_access
def rewi_stats_coverage(context, data_dict):
    return _ok()


@toolkit.auth_allow_anonymous_access
def rewi_stats_project_effort(context, data_dict):
    # Visibility of the project itself is package_show's rule, checked by
    # the action.
    return _ok()


def rewi_stats_registered(context, data_dict):
    if context_user(context) is None:
        return _no(toolkit._('Log in to see the logged-in dashboards.'))
    return _ok()


def rewi_org_dashboard(context, data_dict):
    user = context_user(context)
    org = organization((data_dict or {}).get('org_id')
                       or (data_dict or {}).get('id'))
    if user is None or org is None:
        return _no()
    if not is_member_or_sysadmin(user, org.id):
        return _no(toolkit._('Only members of this organization can see '
                             'its dashboard.'))
    return _ok()


def get_auth_functions() -> Dict[str, Any]:
    return {
        'rewi_stats_public': rewi_stats_public,
        'rewi_stats_coverage': rewi_stats_coverage,
        'rewi_stats_project_effort': rewi_stats_project_effort,
        'rewi_stats_registered': rewi_stats_registered,
        'rewi_org_dashboard': rewi_org_dashboard,
    }
