# encoding: utf-8
"""Flask views for ``rewi_apps``: the gallery and the forward_auth endpoint."""
import logging

from flask import Blueprint, make_response, request

import ckan.model as model
import ckan.plugins as plugins
import ckan.plugins.toolkit as tk

from ckanext.rewi_schemas.apps import auth, gallery
from ckanext.rewi_schemas.apps.interfaces import IRewiInsight

log = logging.getLogger(__name__)

blueprint = Blueprint('rewi_apps', __name__)


# --- requester -------------------------------------------------------------

def _is_org_member(user_id):
    """True if the user holds any active role in any active organisation.

    Queried directly instead of via organization_list_for_user: this runs on
    every proxied request to an org_member app, and we need a yes/no, not the
    list (that action also returns *every* org for sysadmins). Pending
    memberships (state != 'active') do not count.
    """
    query = (
        model.Session.query(model.Member.id)
        .join(model.Group, model.Group.id == model.Member.group_id)
        .filter(model.Member.table_name == 'user')
        .filter(model.Member.table_id == user_id)
        .filter(model.Member.state == 'active')
        .filter(model.Group.is_organization.is_(True))
        .filter(model.Group.state == 'active')
    )
    return query.first() is not None


def current_requester():
    """Describe ``toolkit.current_user`` as an auth.Requester.

    The CKAN session cookie arrives here because Caddy's forward_auth copies
    the client's request headers (Cookie included) onto the auth subrequest.
    """
    user = tk.current_user
    if (user is None or not getattr(user, 'is_authenticated', False)
            or not getattr(user, 'is_active', True)):
        return auth.ANONYMOUS
    user_id = user.id
    return auth.Requester(
        authenticated=True,
        user_id=user_id,
        user_name=user.name,
        sysadmin=bool(getattr(user, 'sysadmin', False)),
        is_org_member=lambda: _is_org_member(user_id),
    )


# --- forward_auth ----------------------------------------------------------

def _registry():
    # Imported late to avoid a plugin <-> views import cycle.
    from ckanext.rewi_schemas.apps.plugin import get_registry
    return get_registry()


def login_url(slug):
    return tk.url_for('user.login', came_from=gallery.app_url(slug))


_BODIES = {
    404: 'No such app.\n',
    403: 'This app is available to members of a REWI partner organization.\n',
}


def app_auth(slug):
    """``GET /rewi/app-auth/<slug>`` -- Caddy forward_auth target (E16).

    Only the status code and the three X-Rewi-* headers matter to Caddy. The
    body is for humans: Caddy passes a 403 or 404 through to the browser
    as-is, and the 401 body names the login URL for non-browser clients.
    Responses are never cacheable: the answer depends on the session cookie.
    """
    # CKAN's after_request hook rewrites Cache-Control and would add
    # 'public, max-age=0' for anonymous requests; this flag makes it emit
    # 'private' instead, so the result is 'no-store, private'.
    request.environ['__no_cache__'] = True
    decision = auth.decide(_registry().get(slug), current_requester())
    if decision.status == 200:
        body = 'ok\n'
    elif decision.status == 401:
        body = 'Login required: {}\n'.format(login_url(slug))
    else:
        body = _BODIES[decision.status]

    response = make_response(body, decision.status)
    response.mimetype = 'text/plain'
    for name, value in decision.headers.items():
        response.headers[name] = value
    response.headers['Cache-Control'] = 'no-store'
    response.headers['Vary'] = 'Cookie, Authorization'
    if decision.status == 401:
        response.headers['X-Rewi-Login-Url'] = login_url(slug)
    return response


# --- gallery ---------------------------------------------------------------

def _insight_providers():
    return [(getattr(p, 'name', type(p).__name__), p)
            for p in plugins.PluginImplementations(IRewiInsight)]


def all_cards():
    """Every enabled container app and insight page, before audience filtering.

    Insight pages come first: they are in-portal and load instantly, whereas
    a container app may take a few seconds to start a Shiny session.
    """
    insights = gallery.insight_cards(_insight_providers(), tk.url_for)
    containers = [gallery.container_card(a) for a in _registry().apps()]
    return insights + containers


def rewi_apps():
    """Template helper: the cards the current user may open, insights first."""
    shown, _hidden = gallery.visible(all_cards(), current_requester())
    return shown


def gallery_view():
    """``/apps`` (and ``/insights/apps``): the app gallery (R29).

    Filtered by audience for the current user. Anonymous visitors are told
    how many more apps logging in would reveal, so the restricted apps stay
    discoverable without being listed.
    """
    requester = current_requester()
    shown, hidden = gallery.visible(all_cards(), requester)
    return tk.render('rewi_apps/gallery.html', extra_vars={
        'apps': shown,
        'hidden_count': hidden,
        'is_anonymous': not requester.authenticated,
        'login_url': tk.url_for('user.login', came_from='/apps'),
    })


blueprint.add_url_rule('/apps', 'gallery', gallery_view, strict_slashes=False)
blueprint.add_url_rule('/insights/apps', 'insights_gallery', gallery_view)
blueprint.add_url_rule('/rewi/app-auth/<slug>', 'app_auth', app_auth,
                       methods=['GET', 'HEAD'])


def exempt_from_csrf():
    """Exempt ``app_auth`` from CSRF protection.

    It is GET/HEAD only, which Flask-WTF does not check anyway; the explicit
    exemption keeps it working even if a deployment adds GET to
    WTF_CSRF_METHODS or turns off ckan.csrf_protection.ignore_extensions.
    Best effort: the csrf object's location is a CKAN internal.
    """
    try:
        from ckan.config.middleware.flask_app import csrf
        csrf.exempt(app_auth)
    except Exception as exc:  # pragma: no cover - depends on CKAN internals
        log.warning('Could not exempt app_auth from CSRF: %s', exc)
