# encoding: utf-8
"""``rewi_research``: research projects, papers and unified search (R5, R16).

Implements architecture.md sections 7 and 8:

* the ``project`` and ``paper`` dataset types (``schemas/rewi_project.json``
  and ``schemas/rewi_paper.json``, listed in ``scheming.dataset_schemas`` by
  30-research.ini) and the validators that guard their links;
* the index keys that let one package_search rank datasets, projects and
  papers together, and find everything linked to a project;
* ``/search``, ``/dashboard/projects``, the project and paper pages, the DOI
  prefill on the paper form and ``ckan rewi-papers import``.

Projects are dataset types rather than CKAN groups because CKAN 2.11 drops
group links for users who are not members of the group, which would break
linking by partner organizations, and groups are absent from package_search
(architecture.md 7.1).
"""
import logging

import ckan.plugins as plugins
import ckan.plugins.toolkit as tk

from ckanext.rewi_schemas.research import (
    actions,
    cli,
    helpers,
    indexing,
    links,
    validators,
    views,
)
from ckanext.rewi_schemas.research import config as cfg

log = logging.getLogger(__name__)


def _user_id(ref):
    user = links.get_user(ref)
    return user.id if user is not None else None


class RewiResearchPlugin(plugins.SingletonPlugin):
    plugins.implements(plugins.IConfigurer)
    plugins.implements(plugins.IConfigDeclaration)
    plugins.implements(plugins.ITemplateHelpers)
    plugins.implements(plugins.IValidators)
    plugins.implements(plugins.IActions)
    plugins.implements(plugins.IAuthFunctions)
    plugins.implements(plugins.IBlueprint)
    plugins.implements(plugins.IClick)
    plugins.implements(plugins.IPackageController, inherit=True)

    # IConfigurer

    def update_config(self, config_):
        # Relative to this file: research/templates, research/assets.
        tk.add_template_directory(config_, 'templates')
        tk.add_resource('assets', 'rewi_research')

    # IConfigDeclaration

    def declare_config_options(self, declaration, key):
        declaration.annotate('rewi_research')
        crossref = key.rewi.crossref
        declaration.declare(crossref.mailto, '').set_description(
            "Contact address sent to Crossref with DOI lookups (its 'polite "
            "pool'); leave empty to send none.")
        declaration.declare_int(crossref.timeout,
                                cfg.DEFAULTS['rewi.crossref.timeout']
                                ).set_description(
            'Seconds to wait for Crossref before giving up.')
        research = key.rewi.research
        declaration.declare(research.solr_list_prefix,
                            cfg.DEFAULTS['rewi.research.solr_list_prefix']
                            ).set_description(
            'Prefix of list-valued index keys (research_projects, '
            'project_member_ids, partner_org_ids, related_datasets). The '
            "stock CKAN Solr schema's only multi-valued string fields are "
            "vocab_*; set to '' once the schema declares these keys.")
        declaration.declare_int(research.max_project_choices,
                                cfg.DEFAULTS[
                                    'rewi.research.max_project_choices']
                                ).set_description(
            'Most projects offered in a "Research project" select.')
        declaration.declare_int(research.search_rows,
                                cfg.DEFAULTS['rewi.research.search_rows']
                                ).set_description(
            'Results per page on /search and /dashboard/projects.')
        declaration.declare_int(research.project_page_rows,
                                cfg.DEFAULTS[
                                    'rewi.research.project_page_rows']
                                ).set_description(
            'Datasets and papers listed on a project page.')

    # ITemplateHelpers

    def get_helpers(self):
        return helpers.get_helpers()

    # IValidators

    def get_validators(self):
        return validators.get_validators()

    # IActions / IAuthFunctions

    def get_actions(self):
        return actions.get_actions()

    def get_auth_functions(self):
        return actions.get_auth_functions()

    # IBlueprint

    def get_blueprint(self):
        return views.get_blueprints()

    # IClick

    def get_commands(self):
        return cli.get_commands()

    # IPackageController

    def before_dataset_index(self, pkg_dict):
        """Project/paper/link index keys (indexing.py). A failure here must
        not stop the record being indexed at all, so it is logged and the
        document indexed without the extra keys."""
        try:
            return indexing.index_keys(pkg_dict, resolve_user=_user_id)
        except Exception:
            log.exception('Research index keys failed for %s',
                          pkg_dict.get('id'))
            return pkg_dict
