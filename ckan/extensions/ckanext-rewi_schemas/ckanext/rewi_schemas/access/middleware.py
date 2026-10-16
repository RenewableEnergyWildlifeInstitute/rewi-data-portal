# encoding: utf-8
"""The download gate (architecture.md 6.4, E2; R2, R20, R21).

CKAN's ``ckan.views.resource.download`` serves uploaded files and redirects
to linked ones after checking only ``resource_show``, which anyone who can
see the metadata passes. The view is registered under several endpoints:
``resource.download``, ``dataset_resource.download`` and one
``<type>_resource.download`` per scheming dataset type (``project``,
``paper``). ``make_middleware`` runs after all blueprints are registered,
so replacing every view function that *is* the core view catches all of
them, including types added later.

The wrapper:

1. sends anonymous visitors to the login page (R2);
2. checks ``rewi_resource_download`` (E3) and answers 403 otherwise;
3. lets the core view serve the file or redirect;
4. records a ``rewi_download_event`` (channel ``filestore`` for uploads,
   ``redirect`` for links) when the core view succeeded.
"""
import functools
import logging
from typing import Any, Callable, List

from ckan.plugins import toolkit

log = logging.getLogger(__name__)

#: Marker on our wrapper, so a second make_middleware call (tests build
#: several apps per process) never wraps twice.
WRAPPED_ATTR = '_rewi_download_gate'


def _core_download() -> Callable:
    from ckan.views import resource
    return resource.download


def _flask_app(app: Any) -> Any:
    """The Flask app inside whatever WSGI middleware already wraps it."""
    seen = 0
    while not hasattr(app, 'view_functions') and seen < 10:
        app = getattr(app, 'app', None) or getattr(app, '_wsgi_app', None)
        if app is None:
            return None
        seen += 1
    return app


def download_endpoints(app: Any) -> List[str]:
    core = _core_download()
    flask_app = _flask_app(app)
    if flask_app is None:
        return []
    return sorted(
        endpoint for endpoint, view in flask_app.view_functions.items()
        if view is core or getattr(view, WRAPPED_ATTR, None) is core)


def login_redirect():
    """302 to the login page, returning here afterwards. ``came_from`` is
    the local path: CKAN only follows local URLs after login."""
    from flask import request
    came_from = request.full_path
    if came_from.endswith('?'):
        came_from = came_from[:-1]
    return toolkit.redirect_to(toolkit.url_for('user.login',
                                               came_from=came_from))


def gate(view: Callable) -> Callable:
    """Wrap the core download view with E2/E3."""

    @functools.wraps(view)
    def gated_download(*args: Any, **kwargs: Any):
        import ckan.model as model
        from ckanext.rewi_schemas.access import audit
        from ckanext.rewi_schemas.access.auth import GRANT_KEY

        user = toolkit.current_user
        if not getattr(user, 'is_authenticated', False):
            return login_redirect()
        resource_id = kwargs.get('resource_id')
        resource = model.Resource.get(resource_id) if resource_id else None
        if resource is None or resource.state == 'deleted':
            return toolkit.abort(404, toolkit._('Resource not found'))
        context = {'user': user.name, 'auth_user_obj': user}
        try:
            toolkit.check_access('rewi_resource_download', context,
                                 {'id': resource.id})
        except toolkit.NotAuthorized as exc:
            return toolkit.abort(403, str(exc) or toolkit._(
                'Not authorized to download resource'))

        response = view(*args, **kwargs)
        status = getattr(response, 'status_code', 200)
        if status < 400:
            channel = 'filestore' if resource.url_type == 'upload' \
                else 'redirect'
            audit.record_download(resource, user.id, channel,
                                  context.get(GRANT_KEY))
        return response

    setattr(gated_download, WRAPPED_ATTR, view)
    return gated_download


def make_middleware(app: Any, config: Any) -> Any:
    """IMiddleware: install the gate on every download endpoint."""
    core = _core_download()
    flask_app = _flask_app(app)
    if flask_app is None:
        log.error('rewi_access: no Flask app found; downloads are NOT '
                  'gated')
        return app
    wrapped = []
    for endpoint, view in list(flask_app.view_functions.items()):
        if view is core:
            flask_app.view_functions[endpoint] = gate(view)
            wrapped.append(endpoint)
    if wrapped:
        log.info('rewi_access: download gate on %s', ', '.join(wrapped))
    elif not download_endpoints(flask_app):
        log.error('rewi_access: ckan.views.resource.download is not '
                  'registered; downloads are NOT gated')
    return app
