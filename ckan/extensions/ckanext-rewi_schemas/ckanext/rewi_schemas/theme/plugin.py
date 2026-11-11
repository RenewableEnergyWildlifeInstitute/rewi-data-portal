"""``rewi_theme``: rewi.org styling for the portal (R7; home stats for R24).

Implements architecture.md section 11. The plugin is listed first in
``ckan.plugins`` so its templates win; every override therefore uses
``{% ckan_extends %}`` and ``super()`` so templates shipped by the other REWI
plugins (and by ckanext-tracking, which also extends
``snippets/package_item.html``) still contribute their blocks.
"""
import ckan.plugins.toolkit as tk
from ckan import plugins

from ckanext.rewi_schemas.theme import cli, helpers


def _no_blog():
    from flask import request
    if (request.endpoint or '').startswith('pages.blog'):
        tk.abort(404)


class RewiThemePlugin(plugins.SingletonPlugin):
    plugins.implements(plugins.IConfigurer)
    plugins.implements(plugins.IConfigDeclaration)
    plugins.implements(plugins.ITemplateHelpers)
    plugins.implements(plugins.IClick)
    plugins.implements(plugins.IMiddleware, inherit=True)

    # IClick

    def get_commands(self):
        # `ckan rewi-theme ensure-pages`: the /pages/about and /pages/tiers
        # pages the header and footer link to (theme/pages.py).
        return cli.get_commands()

    # IMiddleware

    def make_middleware(self, app, config):
        # ckanext-pages always registers its blog (/blog, /blog_edit, ...)
        # and has no setting to turn it off. The portal has no blog, so
        # those routes are 404s.
        if hasattr(app, 'before_request'):
            app.before_request(_no_blog)
        return app

    # IConfigurer

    def update_config(self, config):
        # Paths are resolved relative to this file, which already lives in
        # theme/, so 'templates' here is architecture.md's 'theme/templates'.
        tk.add_template_directory(config, 'templates')
        # public/ serves /rewi/tokens.css (the app contract, section 10.4)
        # and the self-hosted fonts under /fonts/.
        tk.add_public_directory(config, 'public')
        tk.add_resource('assets', 'rewi_theme')

    # IConfigDeclaration

    def declare_config_options(self, declaration, key):
        declaration.annotate('rewi_theme')
        rewi_theme = key.rewi.theme
        declaration.declare_bool(rewi_theme.typekit_enabled, False).set_description(
            "Load REWI's Typekit kit (URW Form). Leave false until REWI has "
            'added the portal domain to the kit; Barlow is used otherwise.')
        declaration.declare(rewi_theme.typekit_kit,
                            helpers.DEFAULT_TYPEKIT_KIT).set_description(
            'Typekit kit id.')
        declaration.declare(rewi_theme.about_url, '/pages/about').set_description(
            'Target of the About link (a ckanext-pages page by default).')
        declaration.declare(rewi_theme.contact_url,
                            helpers.DEFAULT_CONTACT_URL).set_description(
            'Target of the footer Contact link.')
        declaration.declare(rewi_theme.hero_image_url,
                            helpers.DEFAULT_HERO_IMAGE_URL).set_description(
            'Background photo behind the home-page hero.')

    # ITemplateHelpers

    def get_helpers(self):
        return helpers.get_helpers()
