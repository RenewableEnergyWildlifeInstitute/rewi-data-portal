# encoding: utf-8
"""Actions and auth of Warehouse access requests and grants
(architecture.md 6.7; client decisions 2026-12-15).

==========================================  ===================================
action                                      who
==========================================  ===================================
rewi_warehouse_access_request_create        any logged-in, active account with
                                            an email address, not a sysadmin
rewi_warehouse_access_request_list          own requests; sysadmins: all
rewi_warehouse_access_request_withdraw      the requester (pending only)
rewi_warehouse_access_request_decide        sysadmins
rewi_warehouse_access_request_revoke        sysadmins (ends a grant)
rewi_warehouse_grant_list                   own grants; members of an
                                            organization: grants covering it
                                            (``org_id``); sysadmins: all
rewi_warehouse_grant_password_link          the grant's user or a sysadmin
rewi_warehouse_grant_set_password           the grant's user, with the link
rewi_warehouse_grant_extract_request        the grant's user
==========================================  ===================================

Every state change writes its ``rewi_audit`` row (``warehouse_access.*``)
in the same transaction. Mail is sent after the commit and never undoes it.
Logins are never touched here: the web process has no wh_provisioner
credentials, so it enqueues jobs on the ``evidence`` queue (analysts/jobs.py).
"""
import base64
import binascii
import datetime
import hashlib
import logging
import re
import secrets
import struct
from typing import Any, Dict, List, Optional

import ckan.authz as authz
import ckan.model as model
from ckan.plugins import toolkit

from ckanext.rewi_schemas.access import audit, mail
from ckanext.rewi_schemas.access import model as am
from ckanext.rewi_schemas.warehouse.analysts import config as cfg
from ckanext.rewi_schemas.warehouse.analysts import gatekeeper
from ckanext.rewi_schemas.warehouse.analysts import scope as scopes

log = logging.getLogger(__name__)

AUDIT = 'warehouse_access.'
DECISIONS = ('approve', 'deny')
MAX_LIST = 500
#: Tolerance when an end date is compared with the cap.
CAP_TOLERANCE = datetime.timedelta(hours=36)
SSH_KEY_TYPES = ('ssh-ed25519', 'ssh-rsa', 'ecdsa-sha2-nistp256',
                 'ecdsa-sha2-nistp384', 'ecdsa-sha2-nistp521',
                 'sk-ssh-ed25519@openssh.com',
                 'sk-ecdsa-sha2-nistp256@openssh.com')
_SSH_RE = re.compile(r'^(\S+) ([A-Za-z0-9+/]+={0,3})(?: ([^\r\n]{0,200}))?$')


def _error(field: str, message: str) -> toolkit.ValidationError:
    return toolkit.ValidationError({field: [message]})


def _user(context) -> Optional[model.User]:
    user = context.get('auth_user_obj')
    if user is not None and getattr(user, 'id', None):
        return user
    name = context.get('user')
    return model.User.get(name) if name else None


def _actor(context) -> model.User:
    user = _user(context)
    if user is None:
        raise toolkit.NotAuthorized(toolkit._('You must be logged in.'))
    return user


def _text(data_dict, key: str, limit: int = 5000,
          required: Optional[str] = None) -> Optional[str]:
    value = data_dict.get(key)
    value = str(value).strip() if value not in (None, '') else ''
    if len(value) > limit:
        raise _error(key, toolkit._('At most {} characters.').format(limit))
    if not value and required:
        raise _error(key, required)
    return value or None


def _bool(value: Any) -> bool:
    return toolkit.asbool(value) if value not in (None, '') else False


def _get(cls, object_id: Optional[str]):
    row = model.Session.query(cls).get(object_id) if object_id else None
    if row is None:
        raise toolkit.ObjectNotFound(toolkit._('Not found'))
    return row


def _now() -> datetime.datetime:
    return am.now()


def _end_of_day(day: datetime.date) -> datetime.datetime:
    return datetime.datetime(day.year, day.month, day.day, 23, 59, 59,
                             tzinfo=datetime.timezone.utc)


def parse_end(value: Any, field: str, at: datetime.datetime
              ) -> datetime.datetime:
    """An end date (YYYY-MM-DD, end of that day UTC, or an ISO datetime)
    in the future and at most ``max_days`` ahead."""
    if isinstance(value, datetime.datetime):
        end = value if value.tzinfo else value.replace(
            tzinfo=datetime.timezone.utc)
    elif isinstance(value, datetime.date):
        end = _end_of_day(value)
    else:
        text = str(value or '').strip()
        try:
            if re.match(r'^\d{4}-\d{2}-\d{2}$', text):
                end = _end_of_day(datetime.date.fromisoformat(text))
            else:
                end = datetime.datetime.fromisoformat(text.replace('Z',
                                                                   '+00:00'))
                if end.tzinfo is None:
                    end = end.replace(tzinfo=datetime.timezone.utc)
        except ValueError:
            raise _error(field, toolkit._('Use a date such as 2027-06-30.')
                         ) from None
    if end <= at:
        raise _error(field, toolkit._('The end date must be in the future.'))
    cap = at + datetime.timedelta(days=cfg.max_days())
    if end > cap + CAP_TOLERANCE:
        raise _error(field, toolkit._(
            'Access lasts at most {} days (until {}). To continue after '
            'that, send a new request.').format(cfg.max_days(),
                                                cap.strftime('%Y-%m-%d')))
    return min(end, _end_of_day(cap.date()))


def check_ssh_key(value: Optional[str]) -> Optional[str]:
    """The key, normalised to one line, or a ValidationError."""
    if not value:
        return None
    key = ' '.join(value.strip().split())
    if len(key) > 16384:
        raise _error('ssh_public_key', toolkit._('That key is too long.'))
    match = _SSH_RE.match(key)
    message = toolkit._('Paste one OpenSSH public key, the line that '
                        'starts with ssh-ed25519 or ssh-rsa (the .pub file). '
                        'Never paste a private key.')
    if 'PRIVATE KEY' in value.upper():
        raise _error('ssh_public_key', message)
    if not match or match.group(1) not in SSH_KEY_TYPES:
        raise _error('ssh_public_key', message)
    try:
        blob = base64.b64decode(match.group(2), validate=True)
        (length,) = struct.unpack('>I', blob[:4])
        declared = blob[4:4 + length].decode('ascii')
    except (binascii.Error, struct.error, UnicodeDecodeError, ValueError):
        raise _error('ssh_public_key', message) from None
    if declared != match.group(1) or len(blob) < 4 + length + 16:
        raise _error('ssh_public_key', message)
    if match.group(1) == 'ssh-rsa' and len(blob) < 270:
        raise _error('ssh_public_key', toolkit._(
            'RSA keys must have at least 2048 bits; an ed25519 key is '
            'better.'))
    return key


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode('utf-8')).hexdigest()


def _new_link(grant: am.WarehouseGrant, at: datetime.datetime) -> str:
    """A fresh one-time link token (32 random bytes); only its hash is
    stored. Any earlier link stops working."""
    token = secrets.token_urlsafe(32)
    grant.password_token_hash = token_hash(token)
    grant.password_token_expires_at = at + datetime.timedelta(
        days=cfg.link_days())
    return token


def password_url(token: str) -> str:
    return mail.site_url('/warehouse-access/password/' + token)


# -- dicts ------------------------------------------------------------------------

def _user_summary(user_id: Optional[str]) -> Optional[Dict[str, Any]]:
    user = model.User.get(user_id) if user_id else None
    if user is None:
        return None
    return {'id': user.id, 'name': user.name,
            'display_name': user.display_name}


def request_dict(req: am.WarehouseAccessRequest, with_key: bool = False
                 ) -> Dict[str, Any]:
    result = req.as_dict(with_key=with_key)
    result['requester'] = _user_summary(req.requester_id)
    return result


def _org_names(ids, reveal_hidden: bool = False) -> Dict[str, str]:
    """Organization titles; hidden organizations (access/hidden_orgs.py)
    show as "Withheld" unless ``reveal_hidden`` (sysadmins)."""
    if not ids:
        return {}
    from ckanext.rewi_schemas.access import hidden_orgs
    rows = model.Session.query(model.Group.id, model.Group.title,
                               model.Group.name).filter(
        model.Group.id.in_(list(ids))).all()
    return {r[0]: (r[1] or r[2]) if reveal_hidden or
            not hidden_orgs.is_hidden(r[0]) else toolkit._('Withheld')
            for r in rows}


def scope_lines(scope: Optional[Dict[str, Any]],
                reveal_hidden: bool = False) -> List[str]:
    scope = scope or {}
    return scopes.describe(scope, _org_names(scope.get('org_ids'),
                                             reveal_hidden),
                           scopes.state_names())


def grant_dict(grant: am.WarehouseGrant,
               req: Optional[am.WarehouseAccessRequest] = None,
               with_key: bool = False) -> Dict[str, Any]:
    result = grant.as_dict()
    req = req or (model.Session.query(am.WarehouseAccessRequest).get(
        grant.request_id) if grant.request_id else None)
    if req is not None:
        result['request'] = request_dict(req, with_key=with_key)
        result['analyst'] = req.full_name
        result['institution'] = req.institution
        result['purpose'] = req.purpose
    result['user'] = _user_summary(grant.user_id)
    result['scope_lines'] = scope_lines(grant.scope, reveal_hidden=with_key)
    result['ended'] = 'revoked' if grant.revoked_at else (
        'expired' if grant.expires_at <= _now() else None)
    return result


def _audit(actor_id, action, object_type, object_id, org_id=None,
           detail=None):
    audit.write_audit(actor_id, AUDIT + action, object_type, object_id,
                      org_id, detail or {}, commit=False)


def sysadmins() -> List[model.User]:
    return (model.Session.query(model.User)
            .filter(model.User.sysadmin.is_(True),
                    model.User.state == 'active',
                    model.User.name != (toolkit.config.get('ckan.site_id')
                                        or '')).all())


# -- requests ---------------------------------------------------------------------

def _pending(user_id: str) -> Optional[am.WarehouseAccessRequest]:
    return (model.Session.query(am.WarehouseAccessRequest)
            .filter(am.WarehouseAccessRequest.requester_id == user_id,
                    am.WarehouseAccessRequest.status == am.PENDING).first())


def rewi_warehouse_access_request_create(context, data_dict):
    """Ask REWI for access to the Evidence Warehouse.

    :param full_name: your name (required)
    :param institution: (required)
    :param position: your role or position (optional)
    :param purpose: what the analysis is for (required)
    :param data_wanted: the kinds of data you want (optional)
    :param wanted_until: end date, at most ``rewi.warehouse_access.max_days``
        ahead (required)
    :param ssh_public_key: an OpenSSH public key for the tunnel (optional)
    :param terms_accepted: must be true (docs/access-terms/warehouse)
    """
    toolkit.check_access('rewi_warehouse_access_request_create', context,
                         data_dict)
    user = _actor(context)
    if user.sysadmin:
        raise _error('id', toolkit._('Sysadmins already have full access.'))
    if _pending(user.id) is not None:
        raise _error('id', toolkit._('You already have a pending request.'))
    at = _now()
    full_name = _text(data_dict, 'full_name', 200, toolkit._(
        'Enter your name.'))
    institution = _text(data_dict, 'institution', 300, toolkit._(
        'Enter your institution.'))
    purpose = _text(data_dict, 'purpose', 5000, toolkit._(
        'Describe the purpose of the analysis.'))
    if not data_dict.get('wanted_until'):
        raise _error('wanted_until', toolkit._('Choose an end date.'))
    wanted_until = parse_end(data_dict.get('wanted_until'), 'wanted_until',
                             at)
    key = check_ssh_key(_text(data_dict, 'ssh_public_key', 20000))
    if not _bool(data_dict.get('terms_accepted')):
        raise _error('terms_accepted', toolkit._(
            'You must accept the Warehouse access terms.'))
    req = am.WarehouseAccessRequest(
        requester_id=user.id, full_name=full_name, institution=institution,
        position=_text(data_dict, 'position', 300), purpose=purpose,
        data_wanted=_text(data_dict, 'data_wanted', 5000),
        wanted_until=wanted_until, ssh_public_key=key,
        terms_version=cfg.terms_version(), terms_accepted=True,
        status=am.PENDING, created=at)
    model.Session.add(req)
    model.Session.flush()
    _audit(user.id, 'request_create', 'warehouse_access_request', req.id,
           detail={'terms_version': req.terms_version,
                   'wanted_until': wanted_until.isoformat(),
                   'ssh_key': bool(key)})
    try:
        model.Session.commit()
    except Exception:
        model.Session.rollback()
        raise _error('id', toolkit._('You already have a pending request.')
                     ) from None
    mail.send_many(sysadmins(), toolkit._('Warehouse access request from {}'
                                          ).format(full_name),
                   'warehouse_request_new.txt',
                   {'request': req, 'requester': user})
    return request_dict(req)


@toolkit.side_effect_free
def rewi_warehouse_access_request_list(context, data_dict):
    """Warehouse access requests: the caller's own, or for sysadmins all
    of them (``all=true``) or one user's (``user_id``).

    :param status: pending, approved, denied, withdrawn or expired
    :param limit: default 100, newest first
    """
    toolkit.check_access('rewi_warehouse_access_request_list', context,
                         data_dict)
    user = _actor(context)
    query = model.Session.query(am.WarehouseAccessRequest)
    if user.sysadmin and _bool(data_dict.get('all')):
        pass
    elif user.sysadmin and data_dict.get('user_id'):
        target = model.User.get(data_dict['user_id'])
        if target is None:
            raise toolkit.ObjectNotFound(toolkit._('User not found'))
        query = query.filter(
            am.WarehouseAccessRequest.requester_id == target.id)
    else:
        query = query.filter(am.WarehouseAccessRequest.requester_id == user.id)
    status = data_dict.get('status')
    if status:
        if status not in am.WAREHOUSE_REQUEST_STATUSES:
            raise _error('status', toolkit._('Unknown status.'))
        query = query.filter(am.WarehouseAccessRequest.status == status)
    limit = min(int(data_dict.get('limit') or 100), MAX_LIST)
    rows = query.order_by(am.WarehouseAccessRequest.created.desc()).limit(
        limit)
    return [request_dict(r, with_key=bool(user.sysadmin)) for r in rows]


def rewi_warehouse_access_request_withdraw(context, data_dict):
    """The requester withdraws a pending request.

    :param id: request id
    """
    toolkit.check_access('rewi_warehouse_access_request_withdraw', context,
                         data_dict)
    actor = _actor(context)
    req = _get(am.WarehouseAccessRequest, data_dict.get('id'))
    if req.status != am.PENDING:
        raise _error('id', toolkit._('This request was already {}.').format(
            req.status))
    req.status = 'withdrawn'
    req.decided_by = actor.id
    req.decided_at = _now()
    _audit(actor.id, 'withdraw', 'warehouse_access_request', req.id)
    model.Session.commit()
    return request_dict(req)


def _login_name(data_dict, requester: model.User) -> str:
    name = (data_dict.get('login_name') or '').strip() or \
        gatekeeper.login_name_for(requester.name)
    if not gatekeeper.valid_login_name(name):
        raise _error('login_name', toolkit._(
            'A login name is wha_ followed by a lower-case letter and up to '
            '39 lower-case letters, digits or _.'))
    if model.Session.query(am.WarehouseGrant).filter(
            am.WarehouseGrant.login_name == name).first() is not None:
        raise _error('login_name', toolkit._(
            'That login name was used before; choose another, e.g. {}_2.'
        ).format(name[:40]))
    if _role_exists(name):
        # e.g. a REWI staff login made by deploy/bin/add-analyst.sh.
        raise _error('login_name', toolkit._(
            'A database login with that name already exists; choose '
            'another.'))
    return name


def _role_exists(name: str) -> bool:
    """Whether the cluster has the role (pg_roles is readable by every
    role; the loader connection is the web process's own)."""
    from ckanext.rewi_schemas.warehouse import db
    if not db.is_configured('loader'):
        return False
    import sqlalchemy as sa
    with db.get_engine('loader').connect() as conn:
        return conn.execute(sa.text(
            'SELECT 1 FROM pg_roles WHERE rolname = :n'), {'n': name}
        ).first() is not None


def known_package_types() -> List[str]:
    from ckanext.rewi_schemas import registry
    return sorted(k for k, t in registry.ensure_loaded().items()
                  if getattr(t, 'is_warehoused', False))


def rewi_warehouse_access_request_decide(context, data_dict):
    """Approve or deny a pending request (sysadmins).

    :param id: request id
    :param decision: ``approve`` or ``deny``
    :param note: to the requester; required to deny (the reason)
    Approve only:
    :param expires_at: end of access (default the requested date; never
        later than it or ``max_days`` ahead)
    :param download_only: no database login, extracts only (default false)
    :param login_name: default ``wha_`` + the sanitised user name
    :param package_types, org_ids, state_fips, taxa, year_from, year_to:
        the scope (see analysts/scope.py; empty = all)
    """
    toolkit.check_access('rewi_warehouse_access_request_decide', context,
                         data_dict)
    actor = _actor(context)
    req = _get(am.WarehouseAccessRequest, data_dict.get('id'))
    decision = data_dict.get('decision')
    if decision not in DECISIONS:
        raise _error('decision', toolkit._('Choose approve or deny.'))
    if req.status != am.PENDING:
        raise _error('id', toolkit._('This request was already {}.').format(
            req.status))
    note = _text(data_dict, 'note', 5000)
    requester = model.User.get(req.requester_id)
    at = _now()
    grant = token = None
    if decision == 'deny':
        if not note:
            raise _error('note', toolkit._('Give the reason; it is emailed '
                                           'to the requester.'))
    else:
        if requester is None or requester.state != 'active':
            raise _error('id', toolkit._('The requester\'s account is not '
                                         'active.'))
        expires = parse_end(data_dict.get('expires_at') or req.wanted_until,
                            'expires_at', at)
        if expires > req.wanted_until + CAP_TOLERANCE:
            raise _error('expires_at', toolkit._(
                'You can shorten the requested period, not extend it '
                '(requested: until {}).').format(
                    req.wanted_until.strftime('%Y-%m-%d')))
        try:
            scope = scopes.normalise(data_dict, known_package_types())
        except scopes.ScopeError as exc:
            raise _error(exc.field, str(exc)) from None
        download_only = _bool(data_dict.get('download_only'))
        grant = am.WarehouseGrant(
            request_id=req.id, user_id=req.requester_id,
            login_name=None if download_only else _login_name(data_dict,
                                                              requester),
            download_only=download_only, scope=scope, granted_by=actor.id,
            granted_at=at, expires_at=expires, note=note,
            provision_status='none' if download_only else
            'awaiting_password', extract_status='none')
        if not download_only:
            token = _new_link(grant, at)
        model.Session.add(grant)
        model.Session.flush()
    req.status = 'approved' if decision == 'approve' else 'denied'
    req.decided_by = actor.id
    req.decided_at = at
    req.decision_note = note
    detail: Dict[str, Any] = {'decision': decision, 'note': note}
    if grant is not None:
        detail.update({'grant_id': grant.id, 'scope': grant.scope,
                       'expires_at': grant.expires_at.isoformat(),
                       'login_name': grant.login_name,
                       'download_only': grant.download_only,
                       'user_id': grant.user_id})
    _audit(actor.id, 'decide', 'warehouse_access_request', req.id,
           detail=detail)
    model.Session.commit()

    mail.send(requester, toolkit._('Your Warehouse access request'),
              'warehouse_request_decided.txt',
              {'request': req, 'grant': grant,
               'link': password_url(token) if token else None,
               'link_days': cfg.link_days(),
               'expires': grant.expires_at.strftime('%Y-%m-%d')
               if grant else None,
               'scope_lines': scope_lines(grant.scope) if grant else []})
    if grant is not None:
        # The organizations whose data the grant covers are told now; the
        # nightly sync catches anything that fails here.
        from ckanext.rewi_schemas.warehouse.analysts import notify
        try:
            notify.notify_grant(grant.id, model.Session)
        except Exception:
            model.Session.rollback()
            log.exception('Could not notify the organizations of Warehouse '
                          'grant %s; the nightly sync will retry', grant.id)
    result = request_dict(req, with_key=True)
    if grant is not None:
        result['grant'] = grant_dict(grant, req)
    return result


# -- grants -----------------------------------------------------------------------

def _can_see_org(user: model.User, org_id: str) -> bool:
    return bool(user.sysadmin) or authz.has_user_permission_for_group_or_org(
        org_id, user.name, 'read')


@toolkit.side_effect_free
def rewi_warehouse_grant_list(context, data_dict):
    """Warehouse grants.

    :param org_id: grants covering an organization's data (its members, in
        any role): only the analyst's name, institution, purpose, scope and
        dates
    :param all: every grant (sysadmins)
    :param active_only: only grants in force (default false)
    Otherwise the caller's own grants (sysadmins: ``user_id``).
    """
    toolkit.check_access('rewi_warehouse_grant_list', context, data_dict)
    user = _actor(context)
    query = model.Session.query(am.WarehouseGrant)
    public_view = False
    if data_dict.get('org_id'):
        org = model.Group.get(data_dict['org_id'])
        if org is None or not org.is_organization:
            raise toolkit.ObjectNotFound(toolkit._('Organization not found'))
        if not _can_see_org(user, org.id):
            raise toolkit.NotAuthorized(toolkit._('Not authorized'))
        covered = model.Session.query(am.WarehouseGrantOrg.grant_id).filter(
            am.WarehouseGrantOrg.org_id == org.id)
        query = query.filter(am.WarehouseGrant.id.in_(covered))
        public_view = not user.sysadmin
    elif user.sysadmin and _bool(data_dict.get('all')):
        pass
    elif user.sysadmin and data_dict.get('user_id'):
        target = model.User.get(data_dict['user_id'])
        if target is None:
            raise toolkit.ObjectNotFound(toolkit._('User not found'))
        query = query.filter(am.WarehouseGrant.user_id == target.id)
    else:
        query = query.filter(am.WarehouseGrant.user_id == user.id)
    if _bool(data_dict.get('active_only')):
        query = query.filter(am.WarehouseGrant.revoked_at.is_(None),
                             am.WarehouseGrant.expires_at > _now())
    limit = min(int(data_dict.get('limit') or 100), MAX_LIST)
    rows = query.order_by(am.WarehouseGrant.granted_at.desc()).limit(limit)
    result = []
    for grant in rows:
        item = grant_dict(grant, with_key=bool(user.sysadmin))
        if public_view:
            # What an organization's members see (dashboard panel).
            item = {k: item.get(k) for k in (
                'id', 'analyst', 'institution', 'purpose', 'scope_lines',
                'granted_at', 'expires_at', 'active', 'ended',
                'download_only')}
        result.append(item)
    return result


def rewi_warehouse_access_request_revoke(context, data_dict):
    """End a Warehouse grant now (sysadmins): its login is dropped (open
    sessions end) and its extract deleted by the evidence worker.

    :param id: grant id (or ``request_id``: the request it came from)
    :param reason: emailed to the analyst (optional)
    """
    toolkit.check_access('rewi_warehouse_access_request_revoke', context,
                         data_dict)
    actor = _actor(context)
    if data_dict.get('id'):
        grant = _get(am.WarehouseGrant, data_dict['id'])
    else:
        grant = (model.Session.query(am.WarehouseGrant).filter(
            am.WarehouseGrant.request_id == data_dict.get('request_id'))
            .first())
        if grant is None:
            raise toolkit.ObjectNotFound(toolkit._('Not found'))
    if grant.revoked_at is not None:
        raise _error('id', toolkit._('This grant was already revoked.'))
    reason = _text(data_dict, 'reason', 2000)
    at = _now()
    was_active = grant.expires_at > at
    grant.revoked_at = at
    grant.revoked_by = actor.id
    grant.revoke_reason = reason
    grant.password_token_hash = None
    grant.pending_verifier = None
    if grant.login_name and grant.provision_status != 'dropped':
        grant.provision_status = 'dropping'
    _audit(actor.id, 'revoke', 'warehouse_grant', grant.id,
           detail={'user_id': grant.user_id, 'reason': reason,
                   'login_name': grant.login_name,
                   'was_active': was_active})
    model.Session.commit()
    from ckanext.rewi_schemas.warehouse.analysts import jobs
    jobs.enqueue_end(grant.id)
    mail.send(model.User.get(grant.user_id),
              toolkit._('Your Warehouse access was revoked'),
              'warehouse_grant_ended.txt',
              {'grant': grant, 'how': 'revoked', 'reason': reason})
    return grant_dict(grant)


def _own_grant(context, data_dict, allow_sysadmin: bool) -> am.WarehouseGrant:
    user = _actor(context)
    grant = _get(am.WarehouseGrant, data_dict.get('id'))
    if grant.user_id != user.id and not (allow_sysadmin and user.sysadmin):
        raise toolkit.NotAuthorized(toolkit._('Not your grant.'))
    return grant


def rewi_warehouse_grant_password_link(context, data_dict):
    """Email a new one-time password link (the analyst forgot the password,
    or the first link expired). Earlier links stop working.

    :param id: grant id
    """
    toolkit.check_access('rewi_warehouse_grant_password_link', context,
                         data_dict)
    actor = _actor(context)
    grant = _own_grant(context, data_dict, allow_sysadmin=True)
    if not grant.is_active() or grant.download_only:
        raise _error('id', toolkit._('This grant has no database login.'))
    token = _new_link(grant, _now())
    _audit(actor.id, 'password_link', 'warehouse_grant', grant.id,
           detail={'login_name': grant.login_name})
    model.Session.commit()
    mail.send(model.User.get(grant.user_id),
              toolkit._('Set your Warehouse password'),
              'warehouse_password_link.txt',
              {'grant': grant, 'link': password_url(token),
               'link_days': cfg.link_days()})
    return grant_dict(grant)


def grant_for_token(token: str) -> Optional[am.WarehouseGrant]:
    if not token or len(token) > 200:
        return None
    grant = (model.Session.query(am.WarehouseGrant)
             .filter(am.WarehouseGrant.password_token_hash ==
                     token_hash(token)).first())
    if grant is None or grant.password_token_expires_at is None or \
            grant.password_token_expires_at <= _now() or \
            not grant.is_active():
        return None
    return grant


def rewi_warehouse_grant_set_password(context, data_dict):
    """Set the password of a Warehouse login, with the one-time link.

    The password is turned into a SCRAM-SHA-256 verifier at once and never
    stored, logged or mailed; the evidence worker sets the verifier on the
    login and then deletes it. The link works once.

    :param token: the link's token
    :param password: at least 14 characters
    :param password_confirm: the same again
    """
    toolkit.check_access('rewi_warehouse_grant_set_password', context,
                         data_dict)
    actor = _actor(context)
    grant = grant_for_token(data_dict.get('token') or '')
    if grant is None:
        raise _error('token', toolkit._(
            'This link has expired or was already used. Ask for a new one on '
            'your Warehouse access page.'))
    if grant.user_id != actor.id:
        raise toolkit.NotAuthorized(toolkit._(
            'This link belongs to another account.'))
    password = data_dict.get('password') or ''
    if password != (data_dict.get('password_confirm') or ''):
        raise _error('password_confirm', toolkit._(
            'The two passwords differ.'))
    problem = gatekeeper.password_problem(password)
    if problem:
        raise _error('password', toolkit._(problem))
    verifier = gatekeeper.scram_verifier(password)
    del password
    data_dict.pop('password', None)
    data_dict.pop('password_confirm', None)
    at = _now()
    grant.pending_verifier = verifier
    grant.password_token_hash = None
    grant.password_token_expires_at = None
    grant.password_set_at = at
    if grant.provision_status in ('awaiting_password', 'failed', 'active',
                                  'queued'):
        grant.provision_status = 'queued'
    _audit(actor.id, 'password_set', 'warehouse_grant', grant.id,
           detail={'login_name': grant.login_name})
    model.Session.commit()
    from ckanext.rewi_schemas.warehouse.analysts import jobs
    jobs.enqueue_provision(grant.id)
    return grant_dict(grant)


def rewi_warehouse_grant_extract_request(context, data_dict):
    """Prepare a download of the grant's data (CSV zip, and Excel when it
    fits) on the evidence worker.

    :param id: grant id
    """
    toolkit.check_access('rewi_warehouse_grant_extract_request', context,
                         data_dict)
    actor = _actor(context)
    grant = _own_grant(context, data_dict, allow_sysadmin=False)
    if not grant.is_active():
        raise _error('id', toolkit._('This grant has ended.'))
    if grant.extract_status in ('queued', 'building'):
        raise _error('id', toolkit._('A download is already being '
                                     'prepared.'))
    grant.extract_status = 'queued'
    grant.extract_requested_at = _now()
    grant.extract_error = None
    _audit(actor.id, 'extract_request', 'warehouse_grant', grant.id)
    model.Session.commit()
    from ckanext.rewi_schemas.warehouse.analysts import jobs
    jobs.enqueue_extract(grant.id)
    return grant_dict(grant)


# -- auth -------------------------------------------------------------------------

def _ok():
    return {'success': True}


def _no(msg):
    return {'success': False, 'msg': msg}


def request_create_auth(context, data_dict):
    user = _user(context)
    if user is None:
        return _no(toolkit._('Log in to ask for Warehouse access.'))
    if user.state != 'active' or not user.email:
        return _no(toolkit._('Your account needs a confirmed email address.'))
    return _ok()


def logged_in_auth(context, data_dict):
    return _ok() if _user(context) is not None else _no(
        toolkit._('You must be logged in.'))


def sysadmin_only_auth(context, data_dict):
    # Sysadmins pass before this runs.
    return _no(toolkit._('Only REWI sysadmins decide Warehouse access.'))


def withdraw_auth(context, data_dict):
    user = _user(context)
    req = model.Session.query(am.WarehouseAccessRequest).get(
        data_dict.get('id') or '')
    if user is not None and req is not None and req.requester_id == user.id:
        return _ok()
    return _no(toolkit._('Only the requester can withdraw a request.'))


def get_actions() -> Dict[str, Any]:
    return {
        'rewi_warehouse_access_request_create':
            rewi_warehouse_access_request_create,
        'rewi_warehouse_access_request_list':
            rewi_warehouse_access_request_list,
        'rewi_warehouse_access_request_withdraw':
            rewi_warehouse_access_request_withdraw,
        'rewi_warehouse_access_request_decide':
            rewi_warehouse_access_request_decide,
        'rewi_warehouse_access_request_revoke':
            rewi_warehouse_access_request_revoke,
        'rewi_warehouse_grant_list': rewi_warehouse_grant_list,
        'rewi_warehouse_grant_password_link':
            rewi_warehouse_grant_password_link,
        'rewi_warehouse_grant_set_password':
            rewi_warehouse_grant_set_password,
        'rewi_warehouse_grant_extract_request':
            rewi_warehouse_grant_extract_request,
    }


def get_auth_functions() -> Dict[str, Any]:
    return {
        'rewi_warehouse_access_request_create': request_create_auth,
        'rewi_warehouse_access_request_list': logged_in_auth,
        'rewi_warehouse_access_request_withdraw': withdraw_auth,
        'rewi_warehouse_access_request_decide': sysadmin_only_auth,
        'rewi_warehouse_access_request_revoke': sysadmin_only_auth,
        'rewi_warehouse_grant_list': logged_in_auth,
        'rewi_warehouse_grant_password_link': logged_in_auth,
        'rewi_warehouse_grant_set_password': logged_in_auth,
        'rewi_warehouse_grant_extract_request': logged_in_auth,
    }
