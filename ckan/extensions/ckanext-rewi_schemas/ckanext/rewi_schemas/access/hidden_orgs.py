# encoding: utf-8
"""Hidden organizations (client request 2026-11-20).

A sysadmin can mark an organization **hidden** (the group extra
``rewi_hidden = true``). Its members can still work in the portal and join
other organizations' projects (research "Request to Join"), but nobody else
can find it:

- ``organization_show`` / ``group_show`` auth refuse it to everyone but its
  members and sysadmins, so its page, activity stream and API answer 404;
- ``organization_list`` and ``organization_autocomplete`` leave it out;
- the project form's Collaborators dropdown and project pages leave it out
  for non-members (research helpers call :func:`visible_to`);
- every dataset and project it owns must be PRIVATE (validator
  ``rewi_tier_to_private``), so no public page names it, and it can only be
  hidden while it owns nothing public (:func:`check_can_hide`).

Only sysadmins can change the flag (:func:`apply_form_value`, called from
the chained organization_create / organization_update).
"""
from typing import Any, Dict, Iterable, List, Optional, Set

import ckan.model as model
from ckan.plugins import toolkit

from ckanext.rewi_schemas.access import policy

HIDDEN_KEY = 'rewi_hidden'
TRUE = ('true', 'True', '1', 'on', 'yes', True)


def hidden_org_ids() -> Set[str]:
    rows = (model.Session.query(model.GroupExtra.group_id)
            .join(model.Group, model.Group.id == model.GroupExtra.group_id)
            .filter(model.GroupExtra.key == HIDDEN_KEY,
                    model.GroupExtra.value == 'true',
                    model.GroupExtra.state == 'active',
                    model.Group.is_organization.is_(True),
                    model.Group.state != 'deleted'))
    return {row[0] for row in rows}


def is_hidden(org_ref: Optional[str]) -> bool:
    if not org_ref:
        return False
    group = model.Group.get(org_ref)
    if group is None or not group.is_organization:
        return False
    return (group.extras or {}).get(HIDDEN_KEY) == 'true'


def _user(context_or_user: Any):
    if isinstance(context_or_user, dict):
        return policy.user_object(context_or_user.get('auth_user_obj')
                                  or context_or_user.get('user') or None)
    return policy.user_object(context_or_user)


def visible_to(user_ref: Any, org_ids: Iterable[str]) -> List[str]:
    """The organizations of ``org_ids`` this user may see: all of them for
    sysadmins; otherwise every one that is not hidden, plus hidden ones
    the user is a member of."""
    ids = [i for i in org_ids if i]
    hidden = hidden_org_ids() & set(ids)
    if not hidden:
        return ids
    user = policy.user_object(user_ref)
    if user is not None and user.sysadmin:
        return ids
    mine = policy.member_org_ids(user) if user is not None else set()
    return [i for i in ids if i not in hidden or i in mine]


def can_see(context: Dict[str, Any], org_ref: Optional[str]) -> bool:
    if context.get('ignore_auth') or not is_hidden(org_ref):
        return True
    group = model.Group.get(org_ref)
    return policy.is_member_or_sysadmin(_user(context), group.id)


# -- auth and actions ----------------------------------------------------------

def _shown_or_refused(next_auth, context, data_dict):
    if not can_see(context, data_dict.get('id')):
        return {'success': False,
                'msg': toolkit._('Organization not found')}
    return next_auth(context, data_dict)


@toolkit.chained_auth_function
@toolkit.auth_allow_anonymous_access
def organization_show_auth(next_auth, context, data_dict):
    return _shown_or_refused(next_auth, context, data_dict)


@toolkit.chained_auth_function
@toolkit.auth_allow_anonymous_access
def group_show_auth(next_auth, context, data_dict):
    return _shown_or_refused(next_auth, context, data_dict)


def _filter_names(context, result: Any) -> Any:
    """organization_list returns names or dicts; drop the hidden ones the
    caller may not see."""
    if context.get('ignore_auth') or not isinstance(result, list):
        return result
    hidden = hidden_org_ids()
    if not hidden:
        return result
    names = {}
    for group_id in hidden:
        group = model.Group.get(group_id)
        if group is not None:
            names[group.name] = group.id
            names[group.id] = group.id
    allowed = set(visible_to(_user(context), list(hidden)))
    kept = []
    for item in result:
        key = item.get('name') if isinstance(item, dict) else item
        group_id = names.get(key) or (item.get('id')
                                      if isinstance(item, dict) else None)
        if group_id in hidden and group_id not in allowed:
            continue
        kept.append(item)
    return kept


def _unseen_names(context) -> Set[str]:
    """Names of the hidden organizations the caller may not see."""
    if context.get('ignore_auth'):
        return set()
    hidden = hidden_org_ids()
    if not hidden:
        return set()
    unseen = hidden - set(visible_to(_user(context), list(hidden)))
    return {g.name for g in (model.Group.get(i) for i in unseen) if g}


@toolkit.chained_action
@toolkit.side_effect_free
def organization_list(original_action, context, data_dict):
    """Hidden organizations are left out *before* the list is built: with
    ``all_fields`` CKAN calls organization_show on each one, which the
    caller may not see."""
    unseen = _unseen_names(context)
    if unseen:
        data_dict = dict(data_dict)
        wanted = data_dict.get('organizations') or data_dict.get('groups')
        if isinstance(wanted, str):
            wanted = [w for w in wanted.replace(',', ' ').split() if w]
        if not wanted:
            wanted = [row[0] for row in model.Session.query(model.Group.name)
                      .filter(model.Group.is_organization.is_(True),
                              model.Group.state == 'active')]
        allowed = [name for name in wanted if name not in unseen]
        if not allowed:
            toolkit.check_access('organization_list', context, data_dict)
            return []
        data_dict['organizations'] = allowed
        data_dict.pop('groups', None)
    return _filter_names(context, original_action(context, data_dict))


@toolkit.chained_action
@toolkit.side_effect_free
def organization_autocomplete(original_action, context, data_dict):
    return _filter_names(context, original_action(context, data_dict))


# -- the flag ----------------------------------------------------------------

def _is_sysadmin(context) -> bool:
    user = _user(context)
    return bool(user is not None and user.sysadmin) or bool(
        context.get('ignore_auth'))


def check_can_hide(org_id: Optional[str]) -> None:
    """Refuse to hide an organization that owns anything not PRIVATE: its
    name is on those public pages."""
    if not org_id:
        return
    public = (model.Session.query(model.Package)
              .filter(model.Package.owner_org == org_id,
                      model.Package.state == 'active',
                      model.Package.private.is_(False)).count())
    if public:
        raise toolkit.ValidationError({HIDDEN_KEY: [toolkit._(
            'This organization owns {n} datasets, projects or papers that '
            'are not Private, and they show its name. Make its datasets '
            'Private, and move its projects and papers to another '
            'organization or delete them (projects and papers cannot be '
            'Private), before hiding it.').format(n=public)]})


def apply_form_value(context, data_dict) -> None:
    """Turn the form's ``rewi_hidden`` checkbox into the group extra, for
    sysadmins only; for everyone else the stored value is kept and any
    attempt to set it is ignored. Mutates ``data_dict``."""
    given = data_dict.pop(HIDDEN_KEY, None)
    # The form also posts rewi_hidden_shown=1, so an unticked box (which
    # posts nothing) means "not hidden" rather than "unchanged".
    shown = data_dict.pop(HIDDEN_KEY + '_shown', None)
    org = model.Group.get(data_dict.get('id')) if data_dict.get('id') \
        else None
    stored = (org.extras or {}).get(HIDDEN_KEY) if org is not None else None
    extras = [e for e in (data_dict.get('extras') or [])
              if isinstance(e, dict) and e.get('key') != HIDDEN_KEY]
    sent_in_extras = [e for e in (data_dict.get('extras') or [])
                      if isinstance(e, dict) and e.get('key') == HIDDEN_KEY]
    if given is None and shown:
        # The form showed the box and it was not ticked: the form wins over
        # any stored extras an organization_patch carried along.
        given = 'false'
    if given is None and sent_in_extras:
        given = sent_in_extras[-1].get('value')
    if _is_sysadmin(context) and given is not None:
        hide = given in TRUE
        if hide and stored != 'true':
            check_can_hide(org.id if org is not None else None)
        value = 'true' if hide else None
    else:
        value = stored
    if value:
        extras.append({'key': HIDDEN_KEY, 'value': value})
    if extras or 'extras' in data_dict or org is not None:
        data_dict['extras'] = _with_stored_extras(org, extras)


def _with_stored_extras(org, extras: List[Dict[str, Any]]
                        ) -> List[Dict[str, Any]]:
    """Keep the organization's other stored extras when the form did not
    send them (CKAN replaces the whole extras list on update)."""
    if org is None:
        return extras
    given = {e['key'] for e in extras}
    kept = [{'key': k, 'value': v} for k, v in (org.extras or {}).items()
            if k != HIDDEN_KEY and k not in given]
    return kept + extras


def raise_if_unseen(context, org_ref) -> None:
    """NotFound, never NotAuthorized, for a hidden organization the caller
    may not see: a 403 would confirm that it exists."""
    if org_ref and not can_see(context, org_ref):
        raise toolkit.ObjectNotFound(toolkit._('Organization not found'))


@toolkit.chained_action
@toolkit.side_effect_free
def organization_show(original_action, context, data_dict):
    raise_if_unseen(context, data_dict.get('id'))
    return original_action(context, data_dict)


def get_actions() -> Dict[str, Any]:
    return {'organization_list': organization_list,
            'organization_autocomplete': organization_autocomplete,
            'organization_show': organization_show}


def get_auth_functions() -> Dict[str, Any]:
    return {'organization_show': organization_show_auth,
            'group_show': group_show_auth}
