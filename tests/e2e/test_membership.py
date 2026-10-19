"""Joining organizations (R18, R26, R27; architecture.md 6.3).

- R26: there is no route by which a registered user joins an organization
  on their own; a membership request grants nothing.
- R27: only sysadmins and organization Administrators add members. A Data
  Manager can neither add members nor approve requests.

The flow uses a throwaway user rather than the seeded ``outsider``:
approving outsider would make it a member of alpha-energy and break the
access matrix for the rest of the run.
"""
import pytest

from portal import PLAN, ActionError

pytestmark = pytest.mark.portal

ALPHA = PLAN.ALPHA


def _org_names(portal, user):
    return {o['name'] for o in portal.call(
        PLAN.SYSADMIN, 'organization_list_for_user',
        {'id': user, 'permission': 'read'}, get=True)}


def _refused(portal, user, action, data):
    response = portal.action(user, action, data)
    return response.status_code == 403, response.status_code


def test_no_self_join_route(portal, throwaway_user):
    name, user_id = throwaway_user
    attempts = [
        ('organization_member_create',
         {'id': ALPHA, 'username': name, 'role': 'member'}),
        ('organization_member_create',
         {'id': ALPHA, 'username': name, 'role': 'admin'}),
        ('member_create', {'id': ALPHA, 'object': user_id,
                           'object_type': 'user', 'capacity': 'member'}),
        ('group_member_create',
         {'id': ALPHA, 'username': name, 'role': 'member'}),
        ('organization_patch', {'id': ALPHA, 'users': [
            {'name': name, 'capacity': 'admin'}]}),
    ]
    for action, data in attempts:
        refused, status = _refused(portal, name, action, data)
        assert refused, '{} answered {}'.format(action, status)
    # The member form itself (GET and POST; token auth is CSRF-exempt).
    page = portal.get(name, '/organization/member_new/{}'.format(ALPHA))
    assert page.status_code in (302, 403), page.status_code
    posted = portal.post(name, '/organization/member_new/{}'.format(ALPHA),
                         data={'username': name, 'role': 'admin'})
    assert posted.status_code in (302, 403), posted.status_code
    assert ALPHA not in _org_names(portal, name)


def test_request_then_admin_approval(portal, throwaway_user):
    name, _ = throwaway_user
    request = portal.call(name, 'rewi_membership_request_create', {
        'org_id': ALPHA, 'requested_role': 'member',
        'message': 'e2e membership request'})
    assert request['status'] == 'pending'
    # R26: asking grants nothing.
    assert ALPHA not in _org_names(portal, name)

    # R27: a Data Manager and a Viewer cannot decide.
    for user in (PLAN.MANAGER_ALPHA, PLAN.VIEWER_ALPHA):
        refused, status = _refused(portal, user,
                                   'rewi_membership_request_decide',
                                   {'id': request['id'],
                                    'decision': 'approve'})
        assert refused, '{} decided ({})'.format(user, status)
    # ... nor can the requester approve themselves.
    refused, status = _refused(portal, name, 'rewi_membership_request_decide',
                               {'id': request['id'], 'decision': 'approve'})
    assert refused, status
    assert ALPHA not in _org_names(portal, name)

    queue = portal.call(PLAN.ADMIN_ALPHA, 'rewi_membership_request_list',
                        {'org_id': ALPHA, 'status': 'pending'}, get=True)
    assert request['id'] in {r['id'] for r in queue}

    decided = portal.call(PLAN.ADMIN_ALPHA, 'rewi_membership_request_decide',
                          {'id': request['id'], 'decision': 'approve',
                           'role': 'member', 'note': 'e2e'})
    assert decided['status'] == 'approved'
    assert ALPHA in _org_names(portal, name)
    members = portal.call(PLAN.ADMIN_ALPHA, 'member_list', {
        'id': ALPHA, 'object_type': 'user'}, get=True)
    roles = {m[0]: m[2] for m in members}
    user_id = portal.user_id(name)
    assert roles.get(user_id, '').lower() == 'member', roles


def test_manager_cannot_add_members(portal, throwaway_user):
    name, _ = throwaway_user
    for user in (PLAN.MANAGER_ALPHA, PLAN.VIEWER_ALPHA, PLAN.ADMIN_BETA,
                 PLAN.OUTSIDER):
        refused, status = _refused(portal, user,
                                   'organization_member_create',
                                   {'id': ALPHA, 'username': name,
                                    'role': 'member'})
        assert refused, '{} added a member ({})'.format(user, status)
    assert ALPHA not in _org_names(portal, name)
    # The Administrator can (R27) ...
    portal.call(PLAN.ADMIN_ALPHA, 'organization_member_create', {
        'id': ALPHA, 'username': name, 'role': 'member'})
    assert ALPHA in _org_names(portal, name)
    # ... and a Data Manager cannot remove them again either.
    refused, status = _refused(portal, PLAN.MANAGER_ALPHA,
                               'organization_member_delete',
                               {'id': ALPHA, 'username': name})
    assert refused, status
    portal.call(PLAN.ADMIN_ALPHA, 'organization_member_delete',
                {'id': ALPHA, 'username': name})
    assert ALPHA not in _org_names(portal, name)


def test_seeded_pending_request_is_queued(portal):
    request = next(r for r in PLAN.MEMBERSHIP_REQUESTS
                   if r.user == PLAN.OUTSIDER)
    queue = portal.call(PLAN.ADMIN_BETA, 'rewi_membership_request_list',
                        {'org_id': request.org, 'status': 'pending'},
                        get=True)
    requesters = {(r.get('user') or {}).get('name') for r in queue}
    assert PLAN.OUTSIDER in requesters
    assert request.org not in _org_names(portal, PLAN.OUTSIDER)
    # Other organizations' admins do not see Beta's queue.
    with pytest.raises(ActionError) as excinfo:
        portal.call(PLAN.ADMIN_ALPHA, 'rewi_membership_request_list',
                    {'org_id': request.org}, get=True)
    assert excinfo.value.status == 403


def test_no_user_created_organizations(portal, throwaway_user):
    """Flat, admin-made organizations: a registered user cannot create
    one (and so cannot make themselves an Administrator)."""
    name, _ = throwaway_user
    refused, status = _refused(portal, name, 'organization_create',
                               {'name': name + '-org', 'title': 'Mine'})
    assert refused, status
