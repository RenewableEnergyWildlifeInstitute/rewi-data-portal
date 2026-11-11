"""``rewi_theme``: rewi.org styling for the portal (R7; home stats for R24).

Implements architecture.md section 11. The plugin is listed first in
``ckan.plugins`` so its templates win; every override therefore uses
``{% ckan_extends %}`` and ``super()`` so templates shipped by the other REWI
plugins (and by ckanext-tracking, which also extends
``snippets/package_item.html``) still contribute their blocks.
"""
import ckan.plugins.toolkit as tk
from ckan import plugins

from ckanext.rewi_schemas.theme import cli, helpers, synthesis

try:  # ckanext-pages; the theme must still load on a bare CKAN
    from ckanext.pages.interfaces import IPagesSchema
except ImportError:  # pragma: no cover
    IPagesSchema = None


class RewiThemePlugin(plugins.SingletonPlugin):
    plugins.implements(plugins.IConfigurer)
    plugins.implements(plugins.IConfigDeclaration)
    plugins.implements(plugins.ITemplateHelpers)
    plugins.implements(plugins.IClick)
    if IPagesSchema is not None:
        plugins.implements(IPagesSchema, inherit=True)

    # IPagesSchema

    def update_pages_schema(self, schema):
        # Synthesis: a blog post's topic, kept in the page's extras.
        schema[synthesis.TOPIC_FIELD] = [
            tk.get_validator('ignore_missing'),
            tk.get_validator('unicode_safe'),
            synthesis.topic_validator,
        ]
        return schema

    # IClick

    def get_commands(self):
        # `ckan rewi-theme ensure-pages`: the /pages/about and /pages/tiers
        # pages the header and footer link to (theme/pages.py).
        return cli.get_commands()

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
        declaration.declare_list(rewi_theme.synthesis_topics, [
            'wind-and-wildlife', 'solar-and-biodiversity']).set_description(
            'Synthesis menu topics: ckanext-pages page names, in order. '
            'Each page lists the blog posts tagged with it.')
        declaration.declare(rewi_theme.contact_url,
                            helpers.DEFAULT_CONTACT_URL).set_description(
            'Target of the footer Contact link.')
        declaration.declare(rewi_theme.hero_image_url,
                            helpers.DEFAULT_HERO_IMAGE_URL).set_description(
            'Background photo behind the home-page hero.')

    # ITemplateHelpers

    def get_helpers(self):
        return helpers.get_helpers()
