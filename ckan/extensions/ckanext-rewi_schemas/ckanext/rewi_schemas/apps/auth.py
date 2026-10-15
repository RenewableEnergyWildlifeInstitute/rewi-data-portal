# encoding: utf-8
"""The audience decision behind ``GET /rewi/app-auth/<slug>`` (enforcement point E16).

Caddy's ``forward_auth`` asks this endpoint about every request to
``/apps/<slug>/*`` and only proxies to the app on a 2xx. The decision is kept
here as plain functions over plain values, with no Flask or CKAN imports, so
the whole audience x user matrix can be unit tested without a CKAN stack; the
view in views.py only gathers the inputs and turns the result into a response.
"""
import collections

#: Headers Caddy copies from our 200 response onto the request it proxies to
#: the app (``copy_headers`` in the generated apps.caddy). Apps trust only
#: these; Caddy strips any client-sent ``X-Rewi-*`` before forward_auth runs.
HEADER_USER_ID = 'X-Rewi-User-Id'
HEADER_USER_NAME = 'X-Rewi-User-Name'
HEADER_SYSADMIN = 'X-Rewi-Sysadmin'
IDENTITY_HEADERS = (HEADER_USER_ID, HEADER_USER_NAME, HEADER_SYSADMIN)


#: What the view knows about the requester. ``is_org_member`` is a callable so
#: the (database) membership lookup only happens for org_member apps.
Requester = collections.namedtuple(
    'Requester', 'authenticated user_id user_name sysadmin is_org_member')

ANONYMOUS = Requester(False, None, None, False, lambda: False)

#: status: 200, 401, 403 or 404. headers: dict to set on the response.
#: reason: short machine-readable cause, for logs and the response body.
Decision = collections.namedtuple('Decision', 'status headers reason')


def identity_headers(requester):
    """The identity headers for a 200. Anonymous users get empty values.

    Empty (not absent) headers on a public app mean an app can tell "nobody
    logged in" from "header missing because the proxy is misconfigured".
    """
    if not requester.authenticated:
        return {HEADER_USER_ID: '', HEADER_USER_NAME: '',
                HEADER_SYSADMIN: 'false'}
    return {
        HEADER_USER_ID: requester.user_id or '',
        HEADER_USER_NAME: requester.user_name or '',
        HEADER_SYSADMIN: 'true' if requester.sysadmin else 'false',
    }


def allowed(audience, requester):
    """Whether ``requester`` may use something restricted to ``audience``.

    Also used to filter the gallery and IRewiInsight pages, so a card is shown
    exactly when its link would work. Sysadmins pass every audience: they
    administer the organisations and must be able to check any app works.
    An unknown audience value is treated as the most restrictive, never the
    least (fail closed).
    """
    if audience == 'public':
        return True
    if not requester.authenticated:
        return False
    if audience == 'logged_in':
        return True
    return bool(requester.sysadmin or requester.is_org_member())


def decide(app, requester):
    """Map (registry entry or None, requester) to a Decision.

    * unknown or disabled slug -> 404 (the view passes ``app=None``);
    * public -> 200 for everyone;
    * logged_in -> 200 if authenticated, else 401 (Caddy redirects to login);
    * org_member -> 200 if a member of any organisation (or sysadmin), 401 if
      anonymous (logging in might fix it), else 403 (it would not).
    """
    if app is None:
        return Decision(404, {}, 'unknown_app')
    audience = app.get('audience')
    if allowed(audience, requester):
        return Decision(200, identity_headers(requester), 'ok')
    if not requester.authenticated:
        return Decision(401, {}, 'login_required')
    return Decision(403, {}, 'not_org_member')
