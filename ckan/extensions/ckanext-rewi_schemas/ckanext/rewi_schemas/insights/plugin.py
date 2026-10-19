# encoding: utf-8
"""``rewi_insights``: high-level visualisations and dashboards (R15, R23,
R24, R25; architecture.md 10.1-10.3).

- **Marts** (``marts/*.sql``, ``marts.py``, ``jobs.py``): materialized views
  and SECURITY DEFINER functions in the Warehouse's ``mart`` schema, which
  apply the tier rules of architecture.md 10.2 and the 5/3 rule. Built and
  refreshed as wh_owner by ``ckan rewi-insights refresh-marts`` (cron) and
  by the ``rewi-marts`` job component warehouse enqueues after loads.
- **Actions** (``actions.py``): ``rewi_stats_public``,
  ``rewi_stats_coverage``, ``rewi_stats_registered``,
  ``rewi_stats_project_effort`` and ``rewi_org_dashboard``; mart reads are
  cached in Redis for ``rewi.insights.cache_seconds``.
- **Pages** (``views.py``): /insights, /insights/coverage,
  /insights/explore and /organization/<id>/dashboard (+ ``.csv``), drawn
  with the vendored Leaflet 1.9.4 and Vega / Vega-Lite / vega-embed.
- **Helpers**: ``h.rewi_public_stats()`` (component theme's home cards) and
  ``h.rewi_insight_list()`` (the Explore menu).
- **IRewiInsight** (component apps-platform, when importable): registers the
  three insight pages on the /apps gallery.

The web process reads the Warehouse only as wh_mart. Without Warehouse URLs
the pages and actions still work and say the data is not available yet.
"""
import logging

from ckan import plugins
from ckan.plugins import toolkit

from ckanext.rewi_schemas.insights import (actions, auth, cli, helpers,
                                           views)
from ckanext.rewi_schemas.insights import config as cfg

log = logging.getLogger(__name__)

try:  # component apps-platform; optional (architecture.md 10.4)
    from ckanext.rewi_schemas.apps.interfaces import IRewiInsight
except ImportError:  # pragma: no cover - rewi_apps not installed
    IRewiInsight = None


class RewiInsightsPlugin(plugins.SingletonPlugin):
    plugins.implements(plugins.IConfigurer)
    plugins.implements(plugins.IConfigDeclaration)
    plugins.implements(plugins.IActions)
    plugins.implements(plugins.IAuthFunctions)
    plugins.implements(plugins.IBlueprint)
    plugins.implements(plugins.IClick)
    plugins.implements(plugins.ITemplateHelpers)
    if IRewiInsight is not None:
        plugins.implements(IRewiInsight)

    # IConfigurer

    def update_config(self, config_):
        # Relative to this file: insights/templates, insights/public
        # (Leaflet's images), insights/assets (webassets library
        # "rewi_insights").
        toolkit.add_template_directory(config_, 'templates')
        toolkit.add_public_directory(config_, 'public')
        toolkit.add_resource('assets', 'rewi_insights')

    # IConfigDeclaration

    def declare_config_options(self, declaration, key):
        declaration.annotate('REWI insights (rewi_insights)')
        insights = key.rewi.insights
        defaults = cfg.DEFAULTS
        prefix = cfg.PREFIX
        declaration.declare_int(
            insights.min_studies, defaults[prefix + 'min_studies']
        ).set_description(
            'The 5/3 rule: a logged-in dashboard cell is shown only with at '
            'least this many studies (a research project, or the dataset '
            'when it has none). Changing it rebuilds the marts on the next '
            'refresh.')
        declaration.declare_int(
            insights.min_owners, defaults[prefix + 'min_owners']
        ).set_description(
            'The 5/3 rule: ... and from at least this many owning '
            'organizations.')
        declaration.declare_int(
            insights.cache_seconds, defaults[prefix + 'cache_seconds']
        ).set_description('Seconds an insights action result is kept in '
                          'Redis; 0 disables the cache.')
        declaration.declare_int(
            insights.dashboard_max_datasets,
            defaults[prefix + 'dashboard_max_datasets']).set_description(
            'Datasets read per organization dashboard view.')
        declaration.declare_int(
            insights.dashboard_months, defaults[prefix + 'dashboard_months']
        ).set_description('Months of downloads and page views on the '
                          'organization dashboard.')

    # IActions / IAuthFunctions

    def get_actions(self):
        return actions.get_actions()

    def get_auth_functions(self):
        return auth.get_auth_functions()

    # IBlueprint

    def get_blueprint(self):
        return views.get_blueprints()

    # IClick

    def get_commands(self):
        return cli.get_commands()

    # ITemplateHelpers

    def get_helpers(self):
        return helpers.get_helpers()

    # IRewiInsight

    def rewi_insights(self):
        return [dict(page) for page in helpers.INSIGHT_PAGES]
