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
from urllib.parse import urlencode

import ckan.model as model
import ckan.plugins as plugins
import ckan.plugins.toolkit as tk

from ckanext.rewi_schemas.research import (
    actions,
    cli,
    helpers,
    indexing,
    links,
    minting,
    rollup,
    search_params,
    validators,
    views,
)
from ckanext.rewi_schemas.research import config as cfg

log = logging.getLogger(__name__)


def _user_id(ref):
    user = links.get_user(ref)
    return user.id if user is not None else None


#: Values of the Type filter on organization pages.
TYPE_FACET_LABELS = {cfg.DATASET: 'Datasets', cfg.PROJECT: 'Research projects',
                     cfg.PAPER: 'Papers'}


def _project_list_facets():
    """Taxa and States filters for the Projects search, keyed by their
    index keys (indexing.py), which the stock search page filters on."""
    return {cfg.list_key('rewi_taxa'): tk._('Taxa'),
            cfg.list_key('rewi_states'): tk._('States')}


def _organization_lands_on_about():
    """An organization's own URL opens its About tab. Its Datasets tab
    links to the same URL with a query (``?q=``), as do its filters, sort
    and pages, so those still show the list."""
    from flask import request
    if request.endpoint == 'organization.read' and not request.args:
        return tk.redirect_to(tk.url_for(
            'organization.about', id=(request.view_args or {}).get('id')))
    return None


#: Old listing endpoints -> the /search tab they now open.
_LISTING_ENDPOINTS = {'{}.search'.format(t): search_params.tab_for_type(t)
                      for t in cfg.SEARCH_TYPES}
_ORG_INDEX_ENDPOINT = 'organization.index'


def _listing_pages_to_search():
    """The old listing pages (/dataset, /project, /paper, /organization)
    answer with a 302 to the matching tab of /search (architecture.md 8),
    carrying over the filters /search has. When some were dropped, the
    page says so (GET only, so a HEAD request leaves no notice waiting in
    the session). The target is always /search: nothing in the request
    picks the redirect's destination. Off with
    rewi.search.redirect_listing_pages = false."""
    from flask import request
    if request.method not in ('GET', 'HEAD'):
        return None
    endpoint = request.endpoint
    if endpoint in _LISTING_ENDPOINTS:
        tab = _LISTING_ENDPOINTS[endpoint]
        args, dropped = search_params.map_listing_args(
            request.args.items(multi=True),
            [value for value, _label in search_params.SORT_OPTIONS])
    elif endpoint == _ORG_INDEX_ENDPOINT:
        tab = search_params.ORGS_TAB
        args, dropped = search_params.map_org_index_args(
            request.args.items(multi=True))
    else:
        return None
    if not cfg.redirect_listing_pages():
        return None
    # CKAN marks an anonymous response public unless it rendered a
    # template, and a redirect renders none. This one may put a notice in
    # the visitor's session, so a shared cache must not keep it (the flag
    # makes CKAN send 'private'; apps/views.py does the same).
    request.environ['__no_cache__'] = True
    if dropped and request.method == 'GET':
        tk.h.flash_notice(tk._(
            'Some filters from the old link are not available here.'))
    return tk.redirect_to(tk.url_for('rewi_research.search') + '?'
                          + urlencode([('tab', tab)] + args))


def _reindex_project(pkg_dict):
    """Reindex a dataset's (new) project, which carries the dataset's taxa
    and states (rollup.py). The project it left is reindexed by the
    package_update wrapper (actions.py)."""
    if (pkg_dict.get('type') or cfg.DATASET) != cfg.DATASET:
        return
    rollup.reindex(pkg_dict.get(cfg.DATASET_PROJECT_FIELD)
                   or rollup.dataset_project(pkg_dict.get('id')))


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
    plugins.implements(plugins.IFacets, inherit=True)
    plugins.implements(plugins.IMiddleware, inherit=True)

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
        declaration.declare_bool(
            key.rewi.search.redirect_listing_pages,
            cfg.DEFAULTS['rewi.search.redirect_listing_pages']
        ).set_description(
            'Send the old listing pages (/dataset, /project, /paper, '
            '/organization) to the matching tab of /search with a 302. '
            'False restores the stock CKAN pages.')
        doi = key.rewi.doi
        declaration.declare_bool(doi.enabled, False).set_description(
            'Let sysadmins mint DataCite DOIs for datasets and papers '
            '(research/minting.py).')
        declaration.declare(doi.api_url, 'https://api.test.datacite.org'
                            ).set_description(
            'DataCite REST API. The test API mints test DOIs, which never '
            'resolve; https://api.datacite.org is production.')
        declaration.declare(doi.prefix, '').set_description(
            'The DOI prefix of the DataCite repository, e.g. 10.12345.')
        declaration.declare(doi.repository_id, '').set_description(
            'DataCite repository id (its password is read from the '
            'REWI_DATACITE_PASSWORD environment variable, never from an '
            'ini file).')
        declaration.declare(doi.publisher,
                            'Renewable Energy Wildlife Institute'
                            ).set_description(
            'DataCite publisher of every minted DOI.')
        declaration.declare(doi.publisher_ror, '').set_description(
            "The publisher's ROR id (https://ror.org/...), optional.")
        declaration.declare(doi.production_site_url, '').set_description(
            'The production ckan.site_url. With the production API, DOIs '
            'are minted and updated only when ckan.site_url equals it, so a '
            'staging copy cannot repoint real DOIs.')
        declaration.declare_list(doi.package_types, ['dataset', 'paper']
                                 ).set_description(
            'Record types that can get a DOI.')
        declaration.declare_int(doi.timeout, 15).set_description(
            'Seconds to wait for DataCite.')

    # ITemplateHelpers

    def get_helpers(self):
        return helpers.get_helpers()

    # IValidators

    def get_validators(self):
        return validators.get_validators()

    # IActions / IAuthFunctions

    def get_actions(self):
        from ckanext.rewi_schemas.research import join
        return dict(actions.get_actions(), **minting.get_actions(),
                    **join.get_actions())

    def get_auth_functions(self):
        from ckanext.rewi_schemas.research import join
        return dict(actions.get_auth_functions(),
                    **minting.get_auth_functions(),
                    **join.get_auth_functions())

    # IBlueprint

    def get_blueprint(self):
        return views.get_blueprints()

    # IClick

    def get_commands(self):
        return cli.get_commands()

    # IPackageController

    # IMiddleware

    def make_middleware(self, app, config):
        if hasattr(app, 'before_request'):
            app.before_request(_organization_lands_on_about)
            app.before_request(_listing_pages_to_search)
        return app

    # IFacets

    def dataset_facets(self, facets_dict, package_type):
        """Used when rewi.search.redirect_listing_pages is false (the
        stock pages are back). The Projects search (/project) filters by
        Taxa and States (the
        project's focal taxa plus the taxa and states of its datasets,
        rollup.py) and has no Groups filter: the portal does not use
        CKAN groups (projects replace them, architecture.md 7.1)."""
        if package_type != cfg.PROJECT:
            return facets_dict
        facets = {}
        for key, title in facets_dict.items():
            if key == 'groups':
                continue
            facets[key] = title
            if key == 'organization':
                facets.update(_project_list_facets())
        if cfg.list_key('rewi_taxa') not in facets:
            facets.update(_project_list_facets())
        facets_dict.clear()
        facets_dict.update(facets)
        return facets_dict

    def organization_facets(self, facets_dict, organization_type,
                            package_type):
        """An organization's Datasets tab lists its datasets only (the
        theme's before_dataset_search; projects and papers have their own
        tabs), so it has no Type filter; an Access filter (first) picks out
        its Public or Restricted Access datasets. The Organizations filter
        is dropped: it can only name this one; so is Groups, which the
        portal does not use (projects replace CKAN groups, architecture.md
        7.1)."""
        facets = {'rewi_access_tier': tk._('Access')}
        facets.update((k, v) for k, v in facets_dict.items()
                      if k not in ('organization', 'dataset_type',
                                   'rewi_access_tier', 'groups'))
        facets_dict.clear()
        facets_dict.update(facets)
        return facets_dict

    def after_dataset_search(self, search_results, search_params):
        """Readable Type filter values ("Research projects", not
        "project") wherever CKAN builds the filters itself."""
        facets = search_results.get('search_facets') or {}
        for field, labels in (('dataset_type', TYPE_FACET_LABELS),
                              ('rewi_access_tier', helpers.TIER_LABELS)):
            for item in (facets.get(field) or {}).get('items') or []:
                item['display_name'] = tk._(labels.get(
                    item.get('name'), item.get('display_name')))
        # Minted DOIs (minting.py), for search cards and the DCAT catalog.
        minting.after_dataset_search(search_results.get('results') or [])
        return search_results

    def after_dataset_show(self, context, pkg_dict):
        minting.after_dataset_show(context, pkg_dict)

    def after_dataset_create(self, context, pkg_dict):
        _reindex_project(pkg_dict)

    def after_dataset_update(self, context, pkg_dict):
        _reindex_project(pkg_dict)
        minting.after_dataset_update(pkg_dict)

    def after_dataset_delete(self, context, pkg_dict):
        _reindex_project(pkg_dict)
        minting.after_dataset_delete(pkg_dict)

    def before_dataset_index(self, pkg_dict):
        """Project/paper/link index keys (indexing.py). A failure here must
        not stop the record being indexed at all, so it is logged and the
        document indexed without the extra keys."""
        try:
            return indexing.index_keys(pkg_dict, resolve_user=_user_id,
                                       rollup=rollup.project_rollup)
        except Exception:
            log.exception('Research index keys failed for %s',
                          pkg_dict.get('id'))
            return pkg_dict
