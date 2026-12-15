# encoding: utf-8
"""Actions of the META-ONLY request/grant workflow, the membership queue
and the download statistics (architecture.md 6.3, 6.5; R18, R21, R23,
R26, R27).

Every state change writes its ``rewi_audit`` row in the same transaction
as the change itself (``write_audit(..., commit=False)``), so the trail
can never claim a decision that was rolled back, or miss one that was
not. Mail is sent after the commit and never undoes it.

Organization chains: ``organization_create`` and ``organization_update``
refuse a non-empty ``groups`` (R28), and ``member_create`` refuses to put
a group or organization inside an organization even when auth is skipped.
"""
import datetime
import logging
from typing import Any, Dict, Optional

import sqlalchemy as sa

import ckan.model as model
from ckan.plugins import toolkit

from ckanext.rewi_schemas.access import audit
from ckanext.rewi_schemas.access import config as cfg
from ckanext.rewi_schemas.access import mail
from ckanext.rewi_schemas.access import model as am
from ckanext.rewi_schemas.access import policy
from ckanext.rewi_schemas.access.auth import context_user

log = logging.getLogger(__name__)

DECISIONS = ('approve', 'deny')
SCOPES = ('dataset', 'resource')
#: Tolerance when an explicit expiry is compared with the cap, so a form
#: submitted a few seconds after it was rendered is not refused.
CAP_TOLERANCE = datetime.timedelta(minutes=5)
MAX_LIST = 500


def _error(field: str, message: str) -> toolkit.ValidationError:
    return toolkit.ValidationError({field: [message]})


def _actor(context) -> model.User:
    user = context_user(context)
    if user is None:
        raise toolkit.NotAuthorized(toolkit._('You must be logged in.'))
    return user


def _bool(value: Any) -> bool:
    return toolkit.asbool(value) if value not in (None, '') else False


def _int(data_dict, key: str, default: Optional[int] = None,
         minimum: int = 1, maximum: Optional[int] = None) -> Optional[int]:
    value = data_dict.get(key)
    if value in (None, ''):
        return default
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise _error(key, toolkit._('Must be a whole number.')) from None
    if number < minimum or (maximum is not None and number > maximum):
        raise _error(key, toolkit._('Must be between {} and {}.').format(
            minimum, maximum if maximum is not None else '...'))
    return number


def _text(data_dict, key: str, limit: int = 5000) -> Optional[str]:
    value = data_dict.get(key)
    if value in (None, ''):
        return None
    value = str(value).strip()
    if len(value) > limit:
        raise _error(key, toolkit._('At most {} characters.').format(limit))
    return value or None


def _package(package_id: Optional[str]) -> model.Package:
    pkg = model.Package.get(package_id) if package_id else None
    if pkg is None or pkg.state == 'deleted':
        raise toolkit.ObjectNotFound(toolkit._('Dataset not found'))
    return pkg


def _organization(org_id: Optional[str]) -> model.Group:
    group = model.Group.get(org_id) if org_id else None
    if group is None or not group.is_organization or \
            group.state == 'deleted':
        raise toolkit.ObjectNotFound(toolkit._('Organization not found'))
    return group


def _get(cls, object_id: Optional[str]):
    row = model.Session.query(cls).get(object_id) if object_id else None
    if row is None:
        raise toolkit.ObjectNotFound(toolkit._('Not found'))
    return row


def _target_user(user: model.User, data_dict) -> model.User:
    """Whose own records a list returns: the caller's, or, for a sysadmin,
    the user named by ``user_id``."""
    ref = data_dict.get('user_id')
    if ref and user.sysadmin:
        target = policy.user_object(ref)
        if target is None:
            raise toolkit.ObjectNotFound(toolkit._('User not found'))
        return target
    return user


def _commit_or_validation_error(field: str, message: str) -> None:
    """Commit; turn a unique-index race (a second pending request created
    between our check and our insert) into the same ValidationError the
    check gives."""
    try:
        model.Session.commit()
    except sa.exc.IntegrityError:
        model.Session.rollback()
        raise _error(field, message) from None


# -- dict helpers -------------------------------------------------------------

def _user_summary(user_id: Optional[str]) -> Optional[Dict[str, Any]]:
    user = model.User.get(user_id) if user_id else None
    if user is None:
        return None
    return {'id': user.id, 'name': user.name,
            'display_name': user.display_name}


def _package_summary(package_id: Optional[str]) -> Optional[Dict[str, Any]]:
    pkg = model.Package.get(package_id) if package_id else None
    if pkg is None:
        return None
    return {'id': pkg.id, 'name': pkg.name, 'title': pkg.title,
            'owner_org': pkg.owner_org, 'type': pkg.type,
            'tier': policy.tier_of(pkg)}


def _resource_summary(resource_id: Optional[str]
                      ) -> Optional[Dict[str, Any]]:
    resource = model.Resource.get(resource_id) if resource_id else None
    if resource is None:
        return None
    return {'id': resource.id, 'name': resource.name}


def _org_summary(org_id: Optional[str]) -> Optional[Dict[str, Any]]:
    group = model.Group.get(org_id) if org_id else None
    if group is None:
        return None
    return {'id': group.id, 'name': group.name, 'title': group.title}


def request_dict(req: am.AccessRequest) -> Dict[str, Any]:
    result = req.as_dict()
    result['package'] = _package_summary(req.package_id)
    result['resource'] = _resource_summary(req.resource_id)
    result['organization'] = _org_summary(req.org_id)
    result['requester'] = _user_summary(req.requester_id)
    result['decider'] = _user_summary(req.decided_by)
    grant = (model.Session.query(am.AccessGrant)
             .filter(am.AccessGrant.request_id == req.id)
             .order_by(am.AccessGrant.granted_at.desc()).first())
    result['grant'] = grant.as_dict() if grant is not None else None
    return result


def grant_dict(grant: am.AccessGrant) -> Dict[str, Any]:
    result = grant.as_dict()
    result['package'] = _package_summary(grant.package_id)
    result['resource'] = _resource_summary(grant.resource_id)
    result['user'] = _user_summary(grant.user_id)
    result['granted_by_user'] = _user_summary(grant.granted_by)
    return result


def membership_dict(req: am.MembershipRequest) -> Dict[str, Any]:
    """A membership request. Only the requester and the organization's
    Administrators can read these, and the requester's email and account
    age help Administrators spot fake sign-ups (client request
    2026-11-20)."""
    result = req.as_dict()
    result['organization'] = _org_summary(req.org_id)
    result['user'] = _user_summary(req.user_id)
    requester = model.User.get(req.user_id) if req.user_id else None
    if result['user'] is not None and requester is not None:
        result['user']['email'] = requester.email
        result['user']['created'] = requester.created.isoformat() \
            if requester.created else None
    result['decider'] = _user_summary(req.decided_by)
    result['requested_role_label'] = cfg.ROLE_LABELS.get(
        req.requested_role, req.requested_role)
    return result


def _mail_vars(**kwargs: Any) -> Dict[str, Any]:
    return kwargs


# -- expiry -------------------------------------------------------------------

def parse_expiry(value: Any, at: datetime.datetime) -> datetime.datetime:
    """``expires_at`` from the decision form or the API.

    A date (``2027-01-31``) means "through that day": the grant ends at the
    end of that day, UTC. A datetime without a zone is read as UTC. The
    result must lie in the future and no further than
    ``rewi.access.max_grant_days`` from ``at`` (R21: time-limited).
    """
    if isinstance(value, datetime.datetime):
        expires = value
    elif isinstance(value, datetime.date):
        expires = datetime.datetime.combine(
            value, datetime.time(23, 59, 59))
    else:
        text = str(value).strip()
        try:
            if len(text) == 10:
                expires = datetime.datetime.combine(
                    datetime.date.fromisoformat(text),
                    datetime.time(23, 59, 59))
            else:
                expires = datetime.datetime.fromisoformat(
                    text.replace('Z', '+00:00'))
        except ValueError:
            raise _error('expires_at', toolkit._(
                'Use a date like 2027-01-31.')) from None
    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=datetime.timezone.utc)
    if expires <= at:
        raise _error('expires_at', toolkit._('Must be in the future.'))
    cap = at + datetime.timedelta(days=cfg.max_grant_days())
    # A date-only value is allowed up to the end of the cap's day.
    limit = datetime.datetime.combine(
        cap.date(), datetime.time(23, 59, 59), tzinfo=datetime.timezone.utc) \
        if len(str(value).strip()) == 10 else cap + CAP_TOLERANCE
    if expires > limit:
        raise _error('expires_at', toolkit._(
            'Access can be granted for at most {} days.').format(
                cfg.max_grant_days()))
    return expires


def default_expiry(req: am.AccessRequest,
                   at: datetime.datetime) -> datetime.datetime:
    days = req.requested_days or cfg.default_grant_days()
    days = max(1, min(days, cfg.max_grant_days()))
    return at + datetime.timedelta(days=days)


# -- META-ONLY requests -------------------------------------------------------

def rewi_access_request_create(context, data_dict):
    """Ask the owning organization for a Restricted Access dataset's files
    (R21), or a Public one's while it is under embargo (architecture.md
    6.7; a grant works at once).

    :param package_id: dataset id or name (``id`` is accepted too)
    :param resource_id: one file only (optional; default the whole dataset)
    :param intended_use: what the data will be used for (required)
    :param message: anything else for the owners (optional)
    :param requested_days: how long access is needed (optional; default
        ``rewi.access.default_grant_days``, at most ``max_grant_days``)
    :param terms_accepted: must be true (the data-sharing terms)
    :returns: the request
    """
    package_id = data_dict.get('package_id') or data_dict.get('id')
    toolkit.check_access('rewi_access_request_create', context,
                         {'package_id': package_id})
    user = _actor(context)
    pkg = _package(package_id)
    if not policy.takes_requests(pkg):
        raise _error('package_id', toolkit._(
            'Only Restricted Access datasets, and Public datasets under '
            'embargo, take access requests.'))
    if policy.is_member_or_sysadmin(user, pkg.owner_org):
        raise _error('package_id', toolkit._(
            'You already have access to these files.'))
    resource_id = data_dict.get('resource_id') or None
    if resource_id is not None:
        resource = model.Resource.get(resource_id)
        if resource is None or resource.package_id != pkg.id or \
                resource.state == 'deleted':
            raise _error('resource_id', toolkit._(
                'That file is not part of this dataset.'))
        resource_id = resource.id
    intended_use = _text(data_dict, 'intended_use')
    if not intended_use:
        raise _error('intended_use', toolkit._(
            'Describe how you will use the data.'))
    if not _bool(data_dict.get('terms_accepted')):
        raise _error('terms_accepted', toolkit._(
            'You must accept the data-sharing terms.'))
    days = _int(data_dict, 'requested_days', cfg.default_grant_days(),
                maximum=cfg.max_grant_days())
    duplicate = toolkit._('You already have a pending request for this '
                          'dataset.')
    if am.pending_request(user.id, pkg.id) is not None:
        raise _error('package_id', duplicate)

    req = am.AccessRequest(
        package_id=pkg.id, resource_id=resource_id, org_id=pkg.owner_org,
        requester_id=user.id, intended_use=intended_use,
        message=_text(data_dict, 'message'), requested_days=days,
        terms_accepted=True, status=am.PENDING)
    model.Session.add(req)
    model.Session.flush()
    audit.write_audit(user.id, 'rewi_access_request_create',
                      'access_request', req.id, pkg.owner_org,
                      {'package_id': pkg.id, 'resource_id': resource_id,
                       'requested_days': days}, commit=False)
    _commit_or_validation_error('package_id', duplicate)

    org = model.Group.get(pkg.owner_org)
    mail.send_many(
        mail.access_managers(pkg.owner_org),
        toolkit._('Access request for {}').format(pkg.title or pkg.name),
        'access_request_new.txt',
        _mail_vars(request=req, package=pkg, org=org, requester=user,
                   resource=model.Resource.get(resource_id)
                   if resource_id else None))
    return request_dict(req)


@toolkit.side_effect_free
def rewi_access_request_list(context, data_dict):
    """Access requests.

    :param org_id: an organization's requests (its Data Managers and
        Administrators)
    :param package_id: one dataset's requests (same people)
    :param status: pending, approved, denied, withdrawn or expired
        (optional; default all)
    :param limit: at most this many, newest first (default 100)
    Without org_id or package_id: the caller's own requests.
    """
    toolkit.check_access('rewi_access_request_list', context, data_dict)
    user = _actor(context)
    query = model.Session.query(am.AccessRequest)
    if data_dict.get('org_id'):
        query = query.filter(am.AccessRequest.org_id == _organization(
            data_dict['org_id']).id)
    elif data_dict.get('package_id'):
        query = query.filter(am.AccessRequest.package_id == _package(
            data_dict['package_id']).id)
    else:
        query = query.filter(am.AccessRequest.requester_id == _target_user(
            user, data_dict).id)
    status = data_dict.get('status')
    if status:
        if status not in am.REQUEST_STATUSES:
            raise _error('status', toolkit._('Unknown status.'))
        query = query.filter(am.AccessRequest.status == status)
    limit = _int(data_dict, 'limit', 100, maximum=MAX_LIST)
    rows = query.order_by(am.AccessRequest.created.desc()).limit(limit)
    return [request_dict(row) for row in rows]


@toolkit.side_effect_free
def rewi_access_request_show(context, data_dict):
    """One access request (the requester, or who may decide it).

    :param id: request id
    """
    toolkit.check_access('rewi_access_request_show', context, data_dict)
    return request_dict(_get(am.AccessRequest, data_dict.get('id')))


def rewi_access_request_decide(context, data_dict):
    """Approve or deny a pending request (Data Managers and Administrators
    of the owning organization).

    :param id: request id
    :param decision: ``approve`` or ``deny``
    :param scope: ``dataset`` or ``resource`` (approve only; default: the
        scope the requester asked for). ``resource`` needs a request for one
        file
    :param expires_at: end of access (approve only; date or ISO datetime,
        at most ``rewi.access.max_grant_days`` ahead; default: the requested
        period)
    :param note: shown to the requester (optional)
    :returns: the request, with its grant when approved
    """
    toolkit.check_access('rewi_access_request_decide', context, data_dict)
    actor = _actor(context)
    req = _get(am.AccessRequest, data_dict.get('id'))
    decision = data_dict.get('decision')
    if decision not in DECISIONS:
        raise _error('decision', toolkit._('Choose approve or deny.'))
    if req.status != am.PENDING:
        raise _error('id', toolkit._('This request was already {}.').format(
            req.status))
    pkg = _package(req.package_id)
    at = am.now()
    note = _text(data_dict, 'note')
    detail: Dict[str, Any] = {'package_id': pkg.id, 'decision': decision,
                              'note': note}
    grant = None
    if decision == 'approve':
        # Validate everything before touching the request, so a refused
        # decision leaves nothing half-changed in the session.
        scope = data_dict.get('scope') or (
            'resource' if req.resource_id else 'dataset')
        if scope not in SCOPES:
            raise _error('scope', toolkit._('Choose dataset or resource.'))
        if scope == 'resource' and not req.resource_id:
            raise _error('scope', toolkit._(
                'The request is for the whole dataset.'))
        expires = parse_expiry(data_dict['expires_at'], at) \
            if data_dict.get('expires_at') else default_expiry(req, at)
        grant = am.AccessGrant(
            request_id=req.id, package_id=pkg.id,
            resource_id=req.resource_id if scope == 'resource' else None,
            user_id=req.requester_id, granted_by=actor.id, granted_at=at,
            expires_at=expires)
        model.Session.add(grant)
        model.Session.flush()
        detail.update({'grant_id': grant.id, 'scope': scope,
                       'expires_at': expires.isoformat(),
                       'user_id': req.requester_id})
    req.status = 'approved' if decision == 'approve' else 'denied'
    req.decided_by = actor.id
    req.decided_at = at
    req.decision_note = note
    audit.write_audit(actor.id, 'rewi_access_request_decide',
                      'access_request', req.id, pkg.owner_org, detail,
                      commit=False)
    model.Session.commit()
    from ckanext.rewi_schemas.access import org_activity
    org_activity.access_decided(
        pkg, actor.id, req.requester_id, decision == 'approve',
        {'scope': detail.get('scope'), 'expires_at': detail.get(
            'expires_at')} if decision == 'approve' else None)

    mail.send(model.User.get(req.requester_id),
              toolkit._('Your access request for {}').format(
                  pkg.title or pkg.name),
              'access_request_decided.txt',
              _mail_vars(request=req, package=pkg, grant=grant,
                         org=model.Group.get(pkg.owner_org),
                         expires=grant.expires_at.strftime('%Y-%m-%d %H:%M')
                         if grant is not None else None))
    return request_dict(req)


def rewi_access_request_withdraw(context, data_dict):
    """The requester withdraws a pending request.

    :param id: request id
    """
    toolkit.check_access('rewi_access_request_withdraw', context, data_dict)
    actor = _actor(context)
    req = _get(am.AccessRequest, data_dict.get('id'))
    if req.status != am.PENDING:
        raise _error('id', toolkit._('This request was already {}.').format(
            req.status))
    req.status = 'withdrawn'
    req.decided_by = actor.id
    req.decided_at = am.now()
    audit.write_audit(actor.id, 'rewi_access_request_withdraw',
                      'access_request', req.id, req.org_id,
                      {'package_id': req.package_id}, commit=False)
    model.Session.commit()
    return request_dict(req)


# -- grants -------------------------------------------------------------------

@toolkit.side_effect_free
def rewi_access_grant_list(context, data_dict):
    """Download grants.

    :param org_id: grants on an organization's datasets (its Data Managers
        and Administrators)
    :param package_id: grants on one dataset (same people)
    :param active_only: only grants usable now (default false)
    :param limit: at most this many, newest first (default 100)
    Without org_id or package_id: the caller's own grants.
    """
    toolkit.check_access('rewi_access_grant_list', context, data_dict)
    user = _actor(context)
    query = model.Session.query(am.AccessGrant)
    if data_dict.get('org_id'):
        org = _organization(data_dict['org_id'])
        package_ids = model.Session.query(model.Package.id).filter(
            model.Package.owner_org == org.id)
        query = query.filter(am.AccessGrant.package_id.in_(package_ids))
    elif data_dict.get('package_id'):
        query = query.filter(am.AccessGrant.package_id == _package(
            data_dict['package_id']).id)
    else:
        query = query.filter(am.AccessGrant.user_id == _target_user(
            user, data_dict).id)
    if _bool(data_dict.get('active_only')):
        query = query.filter(am.AccessGrant.revoked_at.is_(None),
                             am.AccessGrant.expires_at > am.now())
    limit = _int(data_dict, 'limit', 100, maximum=MAX_LIST)
    rows = query.order_by(am.AccessGrant.granted_at.desc()).limit(limit)
    return [grant_dict(row) for row in rows]


def rewi_access_grant_revoke(context, data_dict):
    """End a grant now (Data Managers and Administrators of the owning
    organization).

    :param id: grant id
    :param note: shown to the grantee (optional)
    """
    toolkit.check_access('rewi_access_grant_revoke', context, data_dict)
    actor = _actor(context)
    grant = _get(am.AccessGrant, data_dict.get('id'))
    if grant.revoked_at is not None:
        raise _error('id', toolkit._('This grant was already revoked.'))
    note = _text(data_dict, 'note')
    grant.revoked_at = am.now()
    grant.revoked_by = actor.id
    pkg = model.Package.get(grant.package_id)
    org_id = pkg.owner_org if pkg is not None else None
    audit.write_audit(actor.id, 'rewi_access_grant_revoke', 'access_grant',
                      grant.id, org_id,
                      {'package_id': grant.package_id,
                       'user_id': grant.user_id, 'note': note,
                       'was_active': grant.expires_at > grant.revoked_at},
                      commit=False)
    model.Session.commit()
    if pkg is not None:
        mail.send(model.User.get(grant.user_id),
                  toolkit._('Access to {} withdrawn').format(
                      pkg.title or pkg.name),
                  'grant_revoked.txt',
                  _mail_vars(package=pkg, note=note,
                             org=model.Group.get(org_id)))
    return grant_dict(grant)


# -- membership requests ------------------------------------------------------

def rewi_membership_request_create(context, data_dict):
    """Ask to join an organization (R18). Grants nothing by itself (R26).

    :param org_id: organization id or name (``id`` is accepted too)
    :param requested_role: ``member`` (Viewer, default) or ``editor``
        (Data Manager)
    :param message: why (optional)
    """
    org_ref = data_dict.get('org_id') or data_dict.get('id')
    toolkit.check_access('rewi_membership_request_create', context,
                         {'org_id': org_ref})
    user = _actor(context)
    org = _organization(org_ref)
    if policy.is_org_member(user, org.id) and not user.sysadmin:
        raise _error('org_id', toolkit._('You are already a member.'))
    role = data_dict.get('requested_role') or 'member'
    if role not in cfg.REQUESTABLE_ROLES:
        raise _error('requested_role', toolkit._(
            'Ask to join as Viewer or Data Manager.'))
    duplicate = toolkit._('You already asked to join this organization.')
    if am.pending_membership(user.id, org.id) is not None:
        raise _error('org_id', duplicate)
    req = am.MembershipRequest(org_id=org.id, user_id=user.id,
                               message=_text(data_dict, 'message'),
                               requested_role=role, status=am.PENDING)
    model.Session.add(req)
    model.Session.flush()
    audit.write_audit(user.id, 'rewi_membership_request_create',
                      'membership_request', req.id, org.id,
                      {'user_id': user.id, 'requested_role': role},
                      commit=False)
    _commit_or_validation_error('org_id', duplicate)
    mail.send_many(
        mail.administrators(org.id),
        toolkit._('Membership request for {}').format(org.title or org.name),
        'membership_request_new.txt',
        _mail_vars(request=req, org=org, requester=user,
                   role_label=cfg.ROLE_LABELS.get(role, role)))
    return membership_dict(req)


@toolkit.side_effect_free
def rewi_membership_request_list(context, data_dict):
    """Membership requests.

    :param org_id: an organization's queue (its Administrators)
    :param status: pending, approved, denied or withdrawn (optional)
    :param limit: at most this many, newest first (default 100)
    Without org_id: the caller's own requests.
    """
    toolkit.check_access('rewi_membership_request_list', context, data_dict)
    user = _actor(context)
    query = model.Session.query(am.MembershipRequest)
    org_ref = data_dict.get('org_id') or data_dict.get('id')
    if org_ref:
        query = query.filter(am.MembershipRequest.org_id == _organization(
            org_ref).id)
    else:
        query = query.filter(am.MembershipRequest.user_id == _target_user(
            user, data_dict).id)
    status = data_dict.get('status')
    if status:
        if status not in am.MEMBERSHIP_STATUSES:
            raise _error('status', toolkit._('Unknown status.'))
        query = query.filter(am.MembershipRequest.status == status)
    limit = _int(data_dict, 'limit', 100, maximum=MAX_LIST)
    rows = query.order_by(am.MembershipRequest.created.desc()).limit(limit)
    return [membership_dict(row) for row in rows]


def rewi_membership_request_decide(context, data_dict):
    """Approve or deny a membership request (organization Administrators;
    R27).

    Approval calls ``organization_member_create`` as the deciding
    Administrator, so CKAN's own ``membership`` check applies a second time.

    :param id: request id
    :param decision: ``approve`` or ``deny``
    :param role: ``member`` (Viewer), ``editor`` (Data Manager) or ``admin``
        (Administrator); approve only, default the requested role
    :param note: shown to the requester (optional)
    """
    toolkit.check_access('rewi_membership_request_decide', context,
                         data_dict)
    actor = _actor(context)
    req = _get(am.MembershipRequest, data_dict.get('id'))
    decision = data_dict.get('decision')
    if decision not in DECISIONS:
        raise _error('decision', toolkit._('Choose approve or deny.'))
    if req.status != am.PENDING:
        raise _error('id', toolkit._('This request was already {}.').format(
            req.status))
    org = _organization(req.org_id)
    requester = model.User.get(req.user_id)
    if requester is None or requester.state != 'active':
        raise _error('id', toolkit._('The requesting account no longer '
                                     'exists.'))
    role = data_dict.get('role') or req.requested_role
    if role not in cfg.ROLES:
        raise _error('role', toolkit._('Unknown role.'))
    note = _text(data_dict, 'note')
    if decision == 'approve':
        member_context = {'user': actor.name, 'auth_user_obj': actor,
                          'ignore_auth': False}
        toolkit.get_action('organization_member_create')(
            member_context, {'id': org.id, 'username': requester.name,
                             'role': role})
        req.decided_role = role
    req.status = 'approved' if decision == 'approve' else 'denied'
    req.decided_by = actor.id
    req.decided_at = am.now()
    req.decision_note = note
    audit.write_audit(actor.id, 'rewi_membership_request_decide',
                      'membership_request', req.id, org.id,
                      {'user_id': req.user_id, 'decision': decision,
                       'role': role if decision == 'approve' else None,
                       'note': note}, commit=False)
    model.Session.commit()
    mail.send(requester,
              toolkit._('Your request to join {}').format(
                  org.title or org.name),
              'membership_request_decided.txt',
              _mail_vars(request=req, org=org,
                         role_label=cfg.ROLE_LABELS.get(role, role)))
    return membership_dict(req)


def rewi_membership_request_withdraw(context, data_dict):
    """The requester withdraws a pending membership request.

    :param id: request id
    """
    toolkit.check_access('rewi_membership_request_withdraw', context,
                         data_dict)
    actor = _actor(context)
    req = _get(am.MembershipRequest, data_dict.get('id'))
    if req.status != am.PENDING:
        raise _error('id', toolkit._('This request was already {}.').format(
            req.status))
    req.status = 'withdrawn'
    req.decided_by = actor.id
    req.decided_at = am.now()
    audit.write_audit(actor.id, 'rewi_membership_request_withdraw',
                      'membership_request', req.id, req.org_id,
                      {'user_id': req.user_id}, commit=False)
    model.Session.commit()
    return membership_dict(req)


# -- download statistics (R23) ------------------------------------------------

STATS_BY_MONTH = sa.text("""
    SELECT to_char(date_trunc('month', ts AT TIME ZONE 'UTC'), 'YYYY-MM')
               AS month,
           coalesce(tier, 'unknown') AS tier, channel, count(*) AS n
    FROM rewi_download_event
    WHERE org_id = :org_id AND ts >= :since
    GROUP BY 1, 2, 3
    ORDER BY 1, 2, 3
""")
STATS_TOP = sa.text("""
    SELECT resource_id, count(*) AS n
    FROM rewi_download_event
    WHERE org_id = :org_id AND ts >= :since
    GROUP BY resource_id
    ORDER BY n DESC, resource_id
    LIMIT :limit
""")
STATS_USERS = sa.text("""
    SELECT count(DISTINCT user_id)
    FROM rewi_download_event
    WHERE org_id = :org_id AND ts >= :since AND user_id IS NOT NULL
""")


def months_ago(at: datetime.datetime, months: int) -> datetime.datetime:
    """The first instant of the month ``months - 1`` months before ``at``'s
    month, so ``months=12`` covers this month and the eleven before it."""
    index = at.year * 12 + (at.month - 1) - (months - 1)
    return datetime.datetime(index // 12, index % 12 + 1, 1,
                             tzinfo=datetime.timezone.utc)


@toolkit.side_effect_free
def rewi_download_stats(context, data_dict):
    """Downloads of an organization's data (R23; component insights).

    :param org_id: organization id or name
    :param months: whole calendar months to cover, this one included
        (default 12, at most 120)
    :returns: ``{by_month: [{month, tier, channel, n}], top_resources:
        [{resource_id, name, n}], distinct_users: int}``
    """
    toolkit.check_access('rewi_download_stats', context, data_dict)
    org = _organization(data_dict.get('org_id') or data_dict.get('id'))
    months = _int(data_dict, 'months', 12, maximum=120)
    params = {'org_id': org.id, 'since': months_ago(am.now(), months)}
    by_month = [
        {'month': row.month, 'tier': row.tier, 'channel': row.channel,
         'n': int(row.n)}
        for row in model.Session.execute(STATS_BY_MONTH, params)]
    top = []
    for row in model.Session.execute(STATS_TOP, dict(params, limit=10)):
        resource = model.Resource.get(row.resource_id) \
            if row.resource_id else None
        top.append({'resource_id': row.resource_id,
                    'name': (resource.name or resource.id)
                    if resource is not None else row.resource_id,
                    'n': int(row.n)})
    users = model.Session.execute(STATS_USERS, params).scalar() or 0
    return {'by_month': by_month, 'top_resources': top,
            'distinct_users': int(users)}


# -- governance ---------------------------------------------------------------

@toolkit.side_effect_free
def rewi_governance_show(context, data_dict):
    """The merged governance timeline of a dataset (architecture.md 5.4).

    :param id: dataset id or name
    :param limit: at most this many entries, newest first (default 200)
    :returns: ``{package_id, detailed, entries: [...]}``; ``detailed`` is
        False for people outside the owning organization, who see only the
        activity stream without snapshot detail.
    """
    toolkit.check_access('rewi_governance_show', context, data_dict)
    from ckanext.rewi_schemas.access import governance
    pkg = _package(data_dict.get('id'))
    limit = _int(data_dict, 'limit', 200, maximum=1000)
    return governance.timeline(context, pkg, limit)


# -- organization chains (R28) ------------------------------------------------

def _refuse_groups(data_dict) -> None:
    if data_dict.get('groups'):
        raise toolkit.ValidationError({'groups': [toolkit._(
            'Organizations are flat: they cannot belong to other '
            'organizations or groups.')]})


@toolkit.chained_action
def organization_create(original_action, context, data_dict):
    from ckanext.rewi_schemas.access import hidden_orgs
    _refuse_groups(data_dict)
    hidden_orgs.apply_form_value(context, data_dict)
    return original_action(context, data_dict)


@toolkit.chained_action
def organization_update(original_action, context, data_dict):
    from ckanext.rewi_schemas.access import hidden_orgs
    _refuse_groups(data_dict)
    hidden_orgs.apply_form_value(context, data_dict)
    return original_action(context, data_dict)


@toolkit.chained_action
def member_create(original_action, context, data_dict):
    """R28 also for internal calls that skip auth."""
    if data_dict.get('object_type') == 'group':
        for ref in (data_dict.get('id'), data_dict.get('object')):
            group = model.Group.get(ref) if ref else None
            if group is not None and group.is_organization:
                raise toolkit.ValidationError({'object_type': [toolkit._(
                    'Organizations cannot contain other organizations or '
                    'groups.')]})
    new_member = _new_org_member(data_dict)
    result = original_action(context, data_dict)
    if new_member is not None:
        from ckanext.rewi_schemas.access import org_activity
        actor = _context_user_id(context)
        org_activity.member_added(new_member[0], actor, new_member[1],
                                  data_dict.get('capacity'))
    return result


def _new_org_member(data_dict) -> Optional[tuple]:
    """(org id, user id) when this member_create adds a user who is not
    yet an active member of an organization; None for role changes and
    anything else (org_activity "member added")."""
    if data_dict.get('object_type') != 'user':
        return None
    group = model.Group.get(data_dict.get('id')) if data_dict.get('id') \
        else None
    user = model.User.get(data_dict.get('object')) \
        if data_dict.get('object') else None
    if group is None or not group.is_organization or user is None:
        return None
    existing = (model.Session.query(model.Member)
                .filter(model.Member.group_id == group.id,
                        model.Member.table_name == 'user',
                        model.Member.table_id == user.id,
                        model.Member.state == 'active').first())
    return None if existing is not None else (group.id, user.id)


def _context_user_id(context) -> Optional[str]:
    user = context.get('auth_user_obj')
    if isinstance(user, model.User):
        return user.id
    name = context.get('user')
    found = model.User.get(name) if name else None
    return found.id if found is not None else None


@toolkit.chained_action
def package_patch(original_action, context, data_dict):
    """Record which top-level keys the caller sent. package_patch hands
    package_update the stored dataset merged with them, so without this a
    validator cannot tell a sent value from a stored one
    (``rewi_aggregate_default``: leaving Public resets the contribution
    unless the save sent it). The previous value is restored afterwards, so
    a context reused for another call does not carry the keys over."""
    key = cfg.SENT_KEYS_CONTEXT
    previous = context.get(key)
    context[key] = frozenset(data_dict or ())
    try:
        return original_action(context, data_dict)
    finally:
        if previous is None:
            context.pop(key, None)
        else:
            context[key] = previous


@toolkit.chained_action
@toolkit.side_effect_free
def datastore_search(original_action, context, data_dict):
    """E6: core datastore_search skips its auth check entirely for
    ``_table_metadata`` (the list of every table, of every tier), so the
    chained auth function never runs for it. Only sysadmins and internal
    calls may read it."""
    from ckanext.rewi_schemas.access.auth import TABLE_METADATA
    if data_dict.get('resource_id') == TABLE_METADATA:
        # The chained auth function refuses everyone but sysadmins (and
        # internal ignore_auth calls); this also satisfies CKAN's check
        # that every action calls its auth function.
        toolkit.check_access('datastore_search', context, data_dict)
    return original_action(context, data_dict)


@toolkit.side_effect_free
def rewi_study_area_preview(context, data_dict):
    """Clean and generalise a study area for the form's preview, without
    saving anything (see study_area.preview). GeoJSON, KML or KMZ."""
    from ckanext.rewi_schemas.access import geo, study_area
    toolkit.check_access('rewi_study_area_preview', context, data_dict)
    try:
        return study_area.preview(data_dict)
    except geo.GeometryError as exc:
        raise _error('geometry', str(exc))


def get_actions(loaded_plugins=None) -> Dict[str, Any]:
    """Actions to register. Chains onto other plugins' actions (datastore,
    activity) only when those plugins are loaded: CKAN refuses a chain with
    nothing to chain onto."""
    from ckanext.rewi_schemas.access import activity, redaction
    loaded = set(loaded_plugins or ())
    actions = {
        'rewi_access_request_create': rewi_access_request_create,
        'rewi_access_request_list': rewi_access_request_list,
        'rewi_access_request_show': rewi_access_request_show,
        'rewi_access_request_decide': rewi_access_request_decide,
        'rewi_access_request_withdraw': rewi_access_request_withdraw,
        'rewi_access_grant_list': rewi_access_grant_list,
        'rewi_access_grant_revoke': rewi_access_grant_revoke,
        'rewi_membership_request_create': rewi_membership_request_create,
        'rewi_membership_request_list': rewi_membership_request_list,
        'rewi_membership_request_decide': rewi_membership_request_decide,
        'rewi_membership_request_withdraw': rewi_membership_request_withdraw,
        'rewi_download_stats': rewi_download_stats,
        'rewi_governance_show': rewi_governance_show,
        'rewi_study_area_preview': rewi_study_area_preview,
        'organization_create': organization_create,
        'organization_update': organization_update,
        'member_create': member_create,
        'package_patch': package_patch,
    }
    actions.update(redaction.get_actions())
    from ckanext.rewi_schemas.access import verification, hidden_orgs
    actions['user_create'] = verification.user_create
    actions.update(hidden_orgs.get_actions())
    if 'datastore' in loaded:
        actions['datastore_search'] = datastore_search
    if 'activity' in loaded:
        actions.update(activity.get_actions())
    if 'comments' in loaded:
        from ckanext.rewi_schemas.access import comments
        actions.update(comments.get_actions())
    return actions
