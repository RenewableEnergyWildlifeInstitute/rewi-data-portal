# encoding: utf-8
"""Notification mail for the request, grant and membership workflows
(architecture.md 6.3, 6.5).

Every message goes through ``ckan.lib.mailer.mail_user`` with a plain-text
body rendered from ``templates/emails/rewi_access/<name>.txt``. Mail is a
courtesy: a missing address or an SMTP failure is logged and never undoes
the decision it reports (the decision is already committed, and the
requester and owners can always see the state on the site).
"""
import logging
from typing import Any, Dict, Iterable, List, Optional

import ckan.model as model
from ckan.plugins import toolkit

log = logging.getLogger(__name__)

TEMPLATE_DIR = 'emails/rewi_access/'


def site_url(path: str = '') -> str:
    base = (toolkit.config.get('ckan.site_url') or '').rstrip('/')
    return base + path


_env = None


def _environment():
    """A plain Jinja environment for the text bodies.

    Not ``toolkit.render``: that needs a Flask request, which the API
    callers in jobs, the CLI and tests do not always have, and it
    HTML-escapes values, which would garble a plain-text mail
    (``O&#39;Brien``). The bodies use no CKAN helpers.
    """
    global _env
    if _env is None:
        import os
        from jinja2 import Environment, FileSystemLoader, StrictUndefined
        here = os.path.dirname(os.path.abspath(__file__))
        _env = Environment(
            loader=FileSystemLoader(os.path.join(here, 'templates')),
            autoescape=False, undefined=StrictUndefined,
            keep_trailing_newline=True)
    return _env


def _render(template: str, extra_vars: Dict[str, Any]) -> str:
    variables = dict(extra_vars, site_title=toolkit.config.get(
        'ckan.site_title') or 'REWI', site_url=site_url())
    return _environment().get_template(TEMPLATE_DIR + template).render(
        **variables)


def send(user: Optional[model.User], subject: str, template: str,
         extra_vars: Dict[str, Any]) -> bool:
    """Mail one user. Returns True if the message was handed to SMTP."""
    if user is None or not user.email or user.state != 'active':
        return False
    from ckan.lib import mailer
    try:
        body = _render(template, dict(extra_vars, recipient=user))
        mailer.mail_user(user, subject, body)
    except Exception:
        # MailerException, a template error or an unreachable SMTP server:
        # log it, keep the decision.
        log.exception('rewi_access: mail "%s" to %s not sent', subject,
                      user.name)
        return False
    return True


def send_many(users: Iterable[model.User], subject: str, template: str,
              extra_vars: Dict[str, Any]) -> int:
    return sum(1 for user in users
               if send(user, subject, template, extra_vars))


def org_users(org_id: Optional[str],
              capacities: Iterable[str]) -> List[model.User]:
    """Active members of ``org_id`` with one of ``capacities``."""
    if not org_id:
        return []
    return (model.Session.query(model.User)
            .join(model.Member, model.Member.table_id == model.User.id)
            .filter(model.Member.group_id == org_id,
                    model.Member.table_name == 'user',
                    model.Member.state == 'active',
                    model.Member.capacity.in_(list(capacities)),
                    model.User.state == 'active')
            .all())


def access_managers(org_id: Optional[str]) -> List[model.User]:
    """Who decides access requests: Administrators and Data Managers."""
    return org_users(org_id, ('admin', 'editor'))


def administrators(org_id: Optional[str]) -> List[model.User]:
    """Who decides membership requests (R27)."""
    return org_users(org_id, ('admin',))
