# encoding: utf-8
"""``rewi_apps``: hosting and discovery of apps beyond core CKAN (R29).

Implements architecture.md section 10.4. Adding an app never means editing
this code:

* a container app (Shiny, Dash, Streamlit, static) is one entry in
  apps/registry.yaml plus ``python3 apps/tools/gen_caddy.py``;
* an in-portal page is a plugin implementing ``IRewiInsight``.

This plugin turns the registry into the ``/apps`` gallery and into the
audience check Caddy's ``forward_auth`` calls before every proxied request
(``GET /rewi/app-auth/<slug>``, enforcement point E16).
"""
import logging

import ckan.plugins as plugins
import ckan.plugins.toolkit as tk

from ckanext.rewi_schemas.apps import views
from ckanext.rewi_schemas.apps.registry import CachedRegistry

log = logging.getLogger(__name__)

#: Config key and default for the registry location. Infra bind-mounts the
#: repo's apps/registry.yaml at the default path (see 80-apps.ini).
REGISTRY_CONFIG_KEY = 'rewi.apps.registry'
DEFAULT_REGISTRY_PATH = '/srv/app/apps/registry.yaml'

_registry = None


def get_registry():
    """The process-wide CachedRegistry for the configured path.

    Rebuilt if the configured path changes (tests switch it with
    ``ckan_config``); otherwise the CachedRegistry's own mtime check picks up
    edits to the file without a restart.
    """
    global _registry
    path = tk.config.get(REGISTRY_CONFIG_KEY) or DEFAULT_REGISTRY_PATH
    if _registry is None or _registry.path != path:
        _registry = CachedRegistry(path)
    return _registry


class RewiAppsPlugin(plugins.SingletonPlugin):
    plugins.implements(plugins.IConfigurer)
    plugins.implements(plugins.IConfigDeclaration)
    plugins.implements(plugins.IBlueprint)
    plugins.implements(plugins.ITemplateHelpers)

    # IConfigurer

    def update_config(self, config):
        tk.add_template_directory(config, 'templates')
        # Serves thumbnails at /rewi-apps/thumbnails/<file>.
        tk.add_public_directory(config, 'public')

    # IConfigDeclaration

    def declare_config_options(self, declaration, key):
        declaration.annotate('rewi_apps')
        declaration.declare(
            key.rewi.apps.registry, DEFAULT_REGISTRY_PATH,
        ).set_description(
            'Path to apps/registry.yaml, the container-app registry read by '
            'the /apps gallery and /rewi/app-auth/<slug>.')

    # IBlueprint

    def get_blueprint(self):
        views.exempt_from_csrf()
        return [views.blueprint]

    # ITemplateHelpers

    def get_helpers(self):
        return {
            'rewi_apps': views.rewi_apps,
        }
