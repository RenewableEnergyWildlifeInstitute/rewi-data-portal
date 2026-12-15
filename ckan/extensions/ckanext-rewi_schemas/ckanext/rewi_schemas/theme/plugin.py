"""``rewi_theme``: rewi.org styling for the portal (R7; home stats for R24).

Implements architecture.md section 11. The plugin is listed first in
``ckan.plugins`` so its templates win; every override therefore uses
``{% ckan_extends %}`` and ``super()`` so templates shipped by the other REWI
plugins (and by ckanext-tracking, which also extends
``snippets/package_item.html``) still contribute their blocks.
"""
import ckan.plugins.toolkit as tk
from ckan import plugins

from ckanext.rewi_schemas.theme import helpers, nav, views


class RewiThemePlugin(plugins.SingletonPlugin):
    plugins.implements(plugins.IConfigurer)
    plugins.implements(plugins.IConfigDeclaration)
    plugins.implements(plugins.ITemplateHelpers)
    plugins.implements(plugins.IBlueprint)
    plugins.implements(plugins.IPackageController, inherit=True)

    # IPackageController

    def before_dataset_search(self, search_params):
        # An organization's Datasets tab lists datasets only: research
        # projects and papers have their own tabs, and the sidebar, the About
        # tab and the dashboard count datasets only (helpers
        # .rewi_org_dataset_count). CKAN's organization read view searches
        # by owner_org alone, so its list said "24 datasets found" beside a
        # sidebar of 13 (UX review, 2026-12-15).
        return org_tab_datasets_only(search_params)

    # IBlueprint

    def get_blueprint(self):
        # Permanent redirects from the retired ckanext-pages URLs
        # (/pages/about, /pages/tiers, /pages/getting-started).
        return views.get_blueprints()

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
        declaration.declare(rewi_theme.about_url,
                            nav.DEFAULT_ABOUT_PATH).set_description(
            "Target of the About link (the home page's About section by "
            'default).')
        declaration.declare(rewi_theme.contact_url,
                            helpers.DEFAULT_CONTACT_URL).set_description(
            'Target of the footer Contact link.')
        declaration.declare(rewi_theme.hero_image_url,
                            helpers.DEFAULT_HERO_IMAGE_URL).set_description(
            'Background photo behind the home-page hero.')

    # ITemplateHelpers

    def get_helpers(self):
        return helpers.get_helpers()


def org_tab_datasets_only(search_params):
    """Add ``+dataset_type:dataset`` to the search behind an organization's
    Datasets tab (the ``organization.read`` view: an ``owner_org`` filter
    and no type filter). Any other search, including ones on that page that
    already name a type, is left as it is."""
    from flask import has_request_context, request
    if not has_request_context() or request.endpoint != 'organization.read':
        return search_params
    fq = search_params.get('fq') or ''
    if 'owner_org:' not in fq or 'type:' in fq:
        return search_params
    search_params['fq'] = fq + ' +dataset_type:dataset'
    return search_params
