# encoding: utf-8
"""Email verification for self-registered accounts (client request
2026-11-20: make fake sign-ups harder; see docs/admin/membership.md).

A person who registers through the web form gets a ``pending`` account
and an email with a one-time link. CKAN only lets ``active`` users log in
(``default_authenticate`` and flask-login both check it), so the account
cannot be used until the link is opened. Accounts that a sysadmin creates,
invitations (``user_invite``, which have their own set-password link) and
the seed are not affected: only ``user_create`` called by an anonymous
visitor starts verification.

The token is random (``secrets.token_urlsafe``); only its SHA-256 is
stored, in the user's ``plugin_extras`` under ``rewi_access.verify``, with
an expiry (``rewi.access.verification_hours``). Opening the link activates
the account and deletes the token. If mail cannot be sent (no SMTP server,
as in dev), the link is written to the server log so an operator can pass
it on, and ``ckan rewi-access verify-user <name>`` activates an account
by hand.
"""
import datetime
import hashlib
import logging
import secrets
from typing import Any, Dict, Optional

import sqlalchemy as sa

import ckan.model as model
from ckan.plugins import toolkit

from ckanext.rewi_schemas.access import audit
from ckanext.rewi_schemas.access import config as cfg
from ckanext.rewi_schemas.access import mail

log = logging.getLogger(__name__)

EXTRAS_KEY = 'rewi_access'
#: Flask session key: the address a link was just sent to.
SESSION_KEY = 'rewi_verification_sent_to'
VERIFY_KEY = 'verify'


def _now() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc)


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode('utf-8')).hexdigest()


def enabled() -> bool:
    return cfg.email_verification()


def _set_token(user: model.User) -> str:
    token = secrets.token_urlsafe(32)
    extras = dict(user.plugin_extras or {})
    own = dict(extras.get(EXTRAS_KEY) or {})
    own[VERIFY_KEY] = {
        'hash': _hash(token),
        'expires': (_now() + datetime.timedelta(
            hours=cfg.verification_hours())).isoformat(),
    }
    extras[EXTRAS_KEY] = own
    user.plugin_extras = extras
    return token


def _clear_token(user: model.User) -> None:
    extras = dict(user.plugin_extras or {})
    own = dict(extras.get(EXTRAS_KEY) or {})
    own.pop(VERIFY_KEY, None)
    if own:
        extras[EXTRAS_KEY] = own
    else:
        extras.pop(EXTRAS_KEY, None)
    user.plugin_extras = extras or None


def link(token: str) -> str:
    return mail.site_url('/account/verify/' + token)


def _send(user: model.User, token: str) -> bool:
    """Mail the link. ``mail.send`` only mails active users, so this calls
    the mailer directly. On failure the link goes to the log."""
    url = link(token)
    try:
        from ckan.lib import mailer
        body = mail._render('verify_email.txt', {
            'recipient': user, 'link': url,
            'hours': cfg.verification_hours()})
        mailer.mail_recipient(user.display_name, user.email,
                              toolkit._('Activate your account'), body)
        return True
    except Exception:
        log.warning('rewi_access: verification mail to %s not sent; '
                    'activation link: %s', user.name, url, exc_info=True)
        return False


def start(user: model.User) -> bool:
    """Make a new account pending and mail its activation link. Returns
    whether the mail was handed to SMTP."""
    user.state = model.State.PENDING
    token = _set_token(user)
    audit.write_audit(user.id, 'user.verification_sent', 'user', user.id,
                      None, {'email': user.email})
    return _send(user, token)


def _find(token: str) -> Optional[model.User]:
    if not token or len(token) > 200:
        return None
    column = model.User.plugin_extras
    return (model.Session.query(model.User)
            .filter(column[EXTRAS_KEY][VERIFY_KEY]['hash'].astext
                    == _hash(token))
            .first())


def verify(token: str) -> Dict[str, Any]:
    """Activate the account the token belongs to.

    Returns ``{'status': 'verified'|'expired'|'invalid', 'user': name}``.
    """
    user = _find(token)
    if user is None or user.state == model.State.DELETED:
        return {'status': 'invalid', 'user': None}
    record = ((user.plugin_extras or {}).get(EXTRAS_KEY) or {}).get(
        VERIFY_KEY) or {}
    try:
        expires = datetime.datetime.fromisoformat(record.get('expires'))
    except (TypeError, ValueError):
        expires = None
    if expires is None or expires < _now():
        return {'status': 'expired', 'user': user.name}
    _clear_token(user)
    if user.state == model.State.PENDING:
        user.state = model.State.ACTIVE
    audit.write_audit(user.id, 'user.email_verified', 'user', user.id,
                      None, {'email': user.email})
    return {'status': 'verified', 'user': user.name}


def resend(email: str) -> None:
    """A new link for a pending, self-registered account with this
    address. Says nothing about whether one exists (no account
    enumeration): the caller always shows the same message."""
    email = (email or '').strip()
    if not email or len(email) > 320:
        return
    users = (model.Session.query(model.User)
             .filter(sa.func.lower(model.User.email) == email.lower(),
                     model.User.state == model.State.PENDING)
             .all())
    for user in users:
        record = ((user.plugin_extras or {}).get(EXTRAS_KEY) or {}).get(
            VERIFY_KEY)
        if not record:
            continue  # an invitation, not a self-registration
        token = _set_token(user)
        model.Session.commit()
        _send(user, token)


def activate(name: str) -> bool:
    """Activate a pending self-registered account by hand (CLI)."""
    user = model.User.get(name)
    if user is None or user.state != model.State.PENDING:
        return False
    _clear_token(user)
    user.state = model.State.ACTIVE
    audit.write_audit(None, 'user.email_verified', 'user', user.id, None,
                      {'email': user.email, 'by': 'cli'})
    return True


@toolkit.chained_action
def user_create(original_action, context, data_dict):
    """Chained user_create: a self-registration (anonymous caller) starts
    as a pending account with an activation link."""
    result = original_action(context, data_dict)
    if not enabled() or context.get('user') or context.get('ignore_auth'):
        return result
    user = model.User.get(result.get('id')) if isinstance(result, dict) \
        else None
    if user is None or user.sysadmin:
        return result
    start(user)
    result['state'] = user.state
    try:
        # CKAN's register view then sends the visitor to user.me, which
        # would say "Not authorized"; views.after_registration shows the
        # "check your email" page instead.
        from flask import session
        session[SESSION_KEY] = user.email
    except Exception:  # no request (API, tests)
        pass
    return result
