# encoding: utf-8
"""Auth functions of rewi_access (architecture.md 6.3-6.5, E3, E6, E7,
E10; R2, R18-R22, R26-R28).

Three kinds:

- ``rewi_resource_download`` (E3), the one download rule, used by the
  download view wrapper (middleware.py) and ANDed into every other channel
  that returns file contents: the datastore API and dump (E6), resource
  validation reports and package validation reports (E7). Those are
  chained onto the original auth functions, so the original rule (can see
  the dataset) still applies first;
- side doors that are shut for everyone, sysadmins included
  (``bulk_update_public`` / ``_private``: the tier, not a bulk toggle,
  decides visibility; ``member_create`` of a group into an organization:
  organizations stay flat);
- the rewi_access_* and rewi_membership_request_* actions.

Every function reads the package and organization from the database rows,
never from ids supplied for another object.
"""
from typing import Any, Dict, Optional

import ckan.authz as authz
import ckan.model as model
from ckan.plugins import toolkit

from ckanext.rewi_schemas.access import config as cfg
from ckanext.rewi_schemas.access import model as access_model
from ckanext.rewi_schemas.access import policy

#: The datastore's catalogue of every table; it names resources of every
#: tier, so only sysadmins may read it (E6).
TABLE_METADATA = '_table_metadata'

#: Context key where rewi_resource_download leaves the grant a download
#: relied on, for the download event (middleware.py).
GRANT_KEY = 'rewi_grant_id'


def _ok() -> Dict[str, Any]:
    return {'success': True}


def _no(msg: Optional[str] = None) -> Dict[str, Any]:
    return {'success': False, 'msg': msg or toolkit._('Not authorized')}


def context_user(context: Dict[str, Any]) -> Optional[model.User]:
    """The active user an auth or action call runs as, or None."""
    user = context.get('auth_user_obj')
    if isinstance(user, model.User) and user.is_active:
        return user
    return policy.user_object(context.get('user') or None)


def _is_sysadmin(user: Optional[model.User]) -> bool:
    return bool(user is not None and user.sysadmin)


def _has_org_permission(user: Optional[model.User], org_id: Optional[str],
                        permission: str) -> bool:
    if user is None or not org_id:
        return False
    return authz.has_user_permission_for_group_or_org(org_id, user.name,
                                                      permission)


def can_manage_access(user: Optional[model.User],
                      org_id: Optional[str]) -> bool:
    """Data Managers and Administrators of the org (and sysadmins) decide
    access requests (architecture.md 6.5)."""
    return _is_sysadmin(user) or _has_org_permission(user, org_id,
                                                     'update_dataset')


def can_manage_membership(user: Optional[model.User],
                          org_id: Optional[str]) -> bool:
    """Only Administrators (CKAN's ``membership`` permission) and sysadmins
    add members (R27)."""
    return _is_sysadmin(user) or _has_org_permission(user, org_id,
                                                     'membership')


def _check(action: str, context: Dict[str, Any],
           data_dict: Dict[str, Any]) -> bool:
    """check_access without exceptions and without mutating the caller's
    context (check_access writes into it)."""
    try:
        toolkit.check_access(action, dict(context), data_dict)
    except (toolkit.NotAuthorized, toolkit.ObjectNotFound):
        return False
    return True


# -- E3: the download rule ----------------------------------------------------

def download_allowed(context: Dict[str, Any],
                     resource_id: Optional[str]) -> policy.Decision:
    """E3 for ``resource_id`` as the context's user."""
    resource = model.Resource.get(resource_id) if resource_id else None
    return policy.decide(context_user(context), resource)


def _download_result(decision: policy.Decision) -> Dict[str, Any]:
    if decision.allowed:
        return _ok()
    messages = {
        'anonymous': toolkit._('Log in to download data.'),
        'needs_grant': toolkit._(
            'These files are shared on request. Ask the owning organization '
            'for access.'),
        'embargoed': toolkit._(
            'These files are under embargo. Ask the owning organization for '
            'access, or wait until the embargo ends.'),
        'private': toolkit._('These data are private to their organization.'),
        'not_found': toolkit._('Resource not found.'),
    }
    return _no(messages.get(decision.reason))


def rewi_resource_download(context, data_dict):
    """May the user download this resource's file or its rows? (E3)

    Not anonymous-accessible: CKAN refuses anonymous callers before this
    runs (R2). Sysadmins never reach it either (CKAN lets them through).
    ``id`` is the resource id; the dataset is read from the resource row.
    """
    resource_id = data_dict.get('id') or data_dict.get('resource_id')
    decision = download_allowed(context, resource_id)
    if decision.allowed and decision.grant_id:
        context[GRANT_KEY] = decision.grant_id
    return _download_result(decision)


def _and_download(next_auth, context, data_dict, resource_id):
    """Run the original auth, then E3. Sysadmins pass both (CKAN skips auth
    functions for them)."""
    result = next_auth(context, data_dict)
    if not result.get('success'):
        return result
    return _download_result(download_allowed(context, resource_id))


@toolkit.chained_auth_function
@toolkit.auth_allow_anonymous_access
def datastore_search(next_auth, context, data_dict):
    """Rows are file contents (E6). Covers the API, ``/datastore/dump`` and
    the DataTables preview. ``_table_metadata`` lists every table, so it is
    sysadmin-only (sysadmins never reach this function)."""
    resource_id = data_dict.get('resource_id') or data_dict.get('id')
    if resource_id == TABLE_METADATA:
        return _no(toolkit._('Only sysadmins may list DataStore tables.'))
    return _and_download(next_auth, context, data_dict, resource_id)


@toolkit.chained_auth_function
@toolkit.auth_allow_anonymous_access
def datastore_search_sql(next_auth, context, data_dict):
    """Free SQL is switched off (``ckan.datastore.sqlsearch.enabled =
    false``); if it is ever enabled, every table the query touches must pass
    E3."""
    names = context.get('table_names') or []
    if TABLE_METADATA in names:
        return _no(toolkit._('Only sysadmins may list DataStore tables.'))
    result = next_auth(context, data_dict)
    if not result.get('success'):
        return result
    for name in names:
        decision = download_allowed(context, name)
        if not decision.allowed:
            return _download_result(decision)
    return _ok()


@toolkit.chained_auth_function
@toolkit.auth_allow_anonymous_access
def resource_validation_show(next_auth, context, data_dict):
    """Validation reports quote cell values (E7)."""
    return _and_download(next_auth, context, data_dict,
                         data_dict.get('resource_id') or data_dict.get('id'))


@toolkit.chained_auth_function
@toolkit.auth_allow_anonymous_access
def rewi_package_validation_show(next_auth, context, data_dict):
    """Package-level reports quote cells of every file, so they need the
    right to download the whole dataset: membership, PUBLIC (logged in) or a
    dataset-wide META-ONLY grant (E7)."""
    result = next_auth(context, data_dict)
    if not result.get('success'):
        return result
    pkg = model.Package.get(data_dict.get('id') or '')
    if pkg is None:
        return _no(toolkit._('Dataset not found.'))
    return _download_result(
        policy.decide_for_package(context_user(context), pkg, None))


# -- side doors ---------------------------------------------------------------

@toolkit.chained_auth_function
@toolkit.auth_sysadmins_check
def bulk_update_public(next_auth, context, data_dict):
    """Visibility follows ``rewi_access_tier`` (E10); a bulk toggle would
    publish PRIVATE data with a META-ONLY tier or the reverse."""
    return _no(toolkit._('Change the access level of each dataset instead.'))


@toolkit.chained_auth_function
@toolkit.auth_sysadmins_check
def bulk_update_private(next_auth, context, data_dict):
    return _no(toolkit._('Change the access level of each dataset instead.'))


def _is_organization(group_id: Optional[str]) -> bool:
    group = model.Group.get(group_id) if group_id else None
    return bool(group is not None and group.is_organization)


@toolkit.chained_auth_function
@toolkit.auth_sysadmins_check
def member_create(next_auth, context, data_dict):
    """No organization inside or above another (R28).

    ``auth_sysadmins_check`` makes sysadmins pass through here too; they
    are then allowed everything else, as CKAN would.
    """
    if data_dict.get('object_type') == 'group' and (
            _is_organization(data_dict.get('id'))
            or _is_organization(data_dict.get('object'))):
        return _no(toolkit._('Organizations cannot contain other '
                             'organizations or groups.'))
    if _is_sysadmin(context_user(context)):
        return _ok()
    return next_auth(context, data_dict)


# -- META-ONLY requests and grants (architecture.md 6.5) ----------------------

def _logged_in(context) -> Optional[model.User]:
    return context_user(context)


def rewi_access_request_create(context, data_dict):
    """A logged-in user who is not a member of the owning org may ask for
    the files of a Restricted Access dataset, or of a Public one under
    embargo (architecture.md 6.7). The tier and duplicate checks are
    repeated in the action, which reports them as validation errors."""
    user = _logged_in(context)
    if user is None:
        return _no(toolkit._('Log in to request access.'))
    pkg = model.Package.get(data_dict.get('package_id')
                            or data_dict.get('id') or '')
    if pkg is None or pkg.state != 'active':
        return _no(toolkit._('Dataset not found.'))
    if policy.is_org_member(user, pkg.owner_org):
        return _no(toolkit._('Members of the owning organization already '
                             'have access.'))
    if not policy.takes_requests(pkg):
        return _no(toolkit._('Only Restricted Access datasets, and Public '
                             'datasets under embargo, take access '
                             'requests.'))
    return _ok()


def rewi_access_request_list(context, data_dict):
    """Own requests always; an organization's or a dataset's requests for
    its Data Managers and Administrators."""
    user = _logged_in(context)
    if user is None:
        return _no()
    org_id = data_dict.get('org_id')
    package_id = data_dict.get('package_id')
    if org_id:
        group = model.Group.get(org_id)
        return _ok() if group is not None and can_manage_access(
            user, group.id) else _no()
    if package_id:
        pkg = model.Package.get(package_id)
        return _ok() if pkg is not None and can_manage_access(
            user, pkg.owner_org) else _no()
    return _ok()


def _request(data_dict) -> Optional[access_model.AccessRequest]:
    request_id = data_dict.get('id')
    if not request_id:
        return None
    return model.Session.query(access_model.AccessRequest).get(request_id)


def rewi_access_request_show(context, data_dict):
    """The requester, or whoever may decide it."""
    user = _logged_in(context)
    req = _request(data_dict)
    if user is None or req is None:
        return _no()
    if req.requester_id == user.id:
        return _ok()
    return _ok() if _can_update_package(context, req.package_id) else _no()


def _can_update_package(context, package_id: Optional[str]) -> bool:
    if not package_id or model.Package.get(package_id) is None:
        return False
    return _check('package_update', context, {'id': package_id})


def rewi_access_request_decide(context, data_dict):
    """``package_update`` on the dataset: its org's Data Managers and
    Administrators (architecture.md 6.5)."""
    req = _request(data_dict)
    if req is None:
        return _no(toolkit._('Request not found.'))
    return _ok() if _can_update_package(context, req.package_id) else _no()


def rewi_access_request_withdraw(context, data_dict):
    user = _logged_in(context)
    req = _request(data_dict)
    if user is None or req is None or req.requester_id != user.id:
        return _no()
    return _ok()


def rewi_access_grant_list(context, data_dict):
    """The grantee's own grants; an org's or dataset's grants for its Data
    Managers and Administrators."""
    user = _logged_in(context)
    if user is None:
        return _no()
    if data_dict.get('org_id') or data_dict.get('package_id'):
        return rewi_access_request_list(context, data_dict)
    user_id = data_dict.get('user_id')
    if user_id and user_id not in (user.id, user.name):
        # someone else's grants across every organization: sysadmins only
        # (who never reach this function)
        return _no()
    return _ok()


def rewi_access_grant_revoke(context, data_dict):
    grant_id = data_dict.get('id')
    grant = model.Session.query(access_model.AccessGrant).get(grant_id) \
        if grant_id else None
    if grant is None:
        return _no(toolkit._('Grant not found.'))
    return _ok() if _can_update_package(context, grant.package_id) else _no()


def rewi_download_stats(context, data_dict):
    """Members of the organization (any role) and sysadmins (R23)."""
    user = _logged_in(context)
    group = model.Group.get(data_dict.get('org_id') or data_dict.get('id')
                            or '')
    if user is None or group is None:
        return _no()
    return _ok() if policy.is_member_or_sysadmin(user, group.id) else _no()


# -- membership requests (architecture.md 6.3) --------------------------------

def _organization(data_dict) -> Optional[model.Group]:
    group = model.Group.get(data_dict.get('org_id') or data_dict.get('id')
                            or '')
    if group is None or not group.is_organization or group.state != 'active':
        return None
    return group


def rewi_membership_request_create(context, data_dict):
    """Any logged-in user who is not yet a member may ask (R18); asking
    grants nothing (R26)."""
    user = _logged_in(context)
    if user is None:
        return _no(toolkit._('Log in to request membership.'))
    org = _organization(data_dict)
    if org is None:
        return _no(toolkit._('Organization not found.'))
    if policy.is_org_member(user, org.id) and not _is_sysadmin(user):
        return _no(toolkit._('You are already a member.'))
    return _ok()


def rewi_membership_request_list(context, data_dict):
    """Own requests; an organization's queue for its Administrators."""
    user = _logged_in(context)
    if user is None:
        return _no()
    if data_dict.get('org_id') or data_dict.get('id'):
        org = _organization(data_dict)
        return _ok() if org is not None and can_manage_membership(
            user, org.id) else _no()
    return _ok()


def _membership(data_dict) -> Optional[access_model.MembershipRequest]:
    request_id = data_dict.get('id')
    if not request_id:
        return None
    return model.Session.query(access_model.MembershipRequest).get(
        request_id)


def rewi_membership_request_decide(context, data_dict):
    """Administrators only (CKAN's ``membership`` permission); Data
    Managers cannot add members (R27)."""
    req = _membership(data_dict)
    if req is None:
        return _no(toolkit._('Request not found.'))
    return _ok() if can_manage_membership(context_user(context),
                                          req.org_id) else _no()


def rewi_membership_request_withdraw(context, data_dict):
    user = _logged_in(context)
    req = _membership(data_dict)
    if user is None or req is None or req.user_id != user.id:
        return _no()
    return _ok()


@toolkit.auth_allow_anonymous_access
def rewi_governance_show(context, data_dict):
    """Whoever can see the dataset; how much detail depends on membership
    (see governance.py)."""
    return _ok() if _check('package_show', context,
                           {'id': data_dict.get('id')}) else _no()


def rewi_study_area_preview(context, data_dict):
    """Anyone who can add a dataset to some organization (the preview is
    part of the dataset and project forms). Organizations are created by
    sysadmins only, so this is not open to every account."""
    user = context_user(context)
    if user is None:
        return _no()
    if user.sysadmin or authz.has_user_permission_for_some_org(
            user.name, 'create_dataset'):
        return _ok()
    return _no()


# -- registration -------------------------------------------------------------

def get_auth_functions(loaded_plugins=None) -> Dict[str, Any]:
    """Auth functions to register. Chains onto functions of other plugins
    are only returned when those plugins are loaded, because CKAN refuses
    to start when a chained auth function has nothing to chain onto."""
    functions = {
        'rewi_resource_download': rewi_resource_download,
        'bulk_update_public': bulk_update_public,
        'bulk_update_private': bulk_update_private,
        'member_create': member_create,
        'rewi_access_request_create': rewi_access_request_create,
        'rewi_access_request_list': rewi_access_request_list,
        'rewi_access_request_show': rewi_access_request_show,
        'rewi_access_request_decide': rewi_access_request_decide,
        'rewi_access_request_withdraw': rewi_access_request_withdraw,
        'rewi_access_grant_list': rewi_access_grant_list,
        'rewi_access_grant_revoke': rewi_access_grant_revoke,
        'rewi_download_stats': rewi_download_stats,
        'rewi_membership_request_create': rewi_membership_request_create,
        'rewi_membership_request_list': rewi_membership_request_list,
        'rewi_membership_request_decide': rewi_membership_request_decide,
        'rewi_membership_request_withdraw': rewi_membership_request_withdraw,
        'rewi_governance_show': rewi_governance_show,
        'rewi_study_area_preview': rewi_study_area_preview,
    }
    from ckanext.rewi_schemas.access import hidden_orgs
    functions.update(hidden_orgs.get_auth_functions())
    loaded = set(loaded_plugins or ())
    if 'datastore' in loaded:
        functions['datastore_search'] = datastore_search
        functions['datastore_search_sql'] = datastore_search_sql
    if 'validation' in loaded:
        functions['resource_validation_show'] = resource_validation_show
    if 'rewi_schemas' in loaded:
        functions['rewi_package_validation_show'] = \
            rewi_package_validation_show
    if 'activity' in loaded:
        from ckanext.rewi_schemas.access import activity
        functions.update(activity.get_auth_functions())
    if 'comments' in loaded:
        from ckanext.rewi_schemas.access import comments
        functions.update(comments.get_auth_functions())
    return functions
