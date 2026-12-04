# encoding: utf-8
"""Names and settings shared by every rewi_research module.

The options are declared (with these defaults) in
``plugin.RewiResearchPlugin.declare_config_options`` and set in
``ckan/config/ckan.ini.d/30-research.ini``. Reading them through these small
functions keeps the defaults in one place and lets the pure-Python tests run
without a CKAN config.
"""
from typing import Any

#: CKAN dataset types this component adds (scheming schemas
#: ``rewi_project.json`` and ``rewi_paper.json``), plus the core one.
PROJECT = 'project'
PAPER = 'paper'
DATASET = 'dataset'
SEARCH_TYPES = (DATASET, PROJECT, PAPER)

#: Field names (shared contract and architecture.md 7.2).
DATASET_PROJECT_FIELD = 'research_project'
PAPER_PROJECTS_FIELD = 'research_projects'
RELATED_DATASETS_FIELD = 'related_datasets'
PARTNER_ORGS_FIELD = 'partner_orgs'
MEMBERS_FIELD = 'project_members'
AUTHORS_FIELD = 'authors'
DOI_FIELD = 'doi'
HARVEST_FIELD = 'rewi_harvest_source'
TIER_FIELD = 'rewi_access_tier'

#: Roles a project member can hold (architecture.md 7.2).
MEMBER_ROLES = ('PI', 'Co-I', 'Data Manager', 'Field Lead', 'Contributor')

DEFAULTS = {
    # Crossref's "polite pool" contact; empty sends no mailto.
    'rewi.crossref.mailto': '',
    'rewi.crossref.timeout': 10,
    # CKAN's stock Solr schema (ckan/ckan-solr:2.11-solr9-spatial) has no
    # multi-valued catch-all string field: ``*`` is single-valued and only
    # ``vocab_*`` is a multi-valued string. List-valued index keys are
    # therefore written as ``vocab_<name>``. Set this to '' once the Solr
    # schema declares research_projects, project_member_ids and
    # partner_org_ids as multiValued strings.
    'rewi.research.solr_list_prefix': 'vocab_',
    # Upper bound on the projects offered in a "Research project" select.
    'rewi.research.max_project_choices': 500,
    # Results per page on /search and /dashboard/projects.
    'rewi.research.search_rows': 20,
    # Datasets and papers listed on a project page before "see all".
    'rewi.research.project_page_rows': 20,
    # Send the old listing pages (/dataset, /project, /paper,
    # /organization) to the matching tab of /search (302). False brings the
    # stock CKAN pages back, as a rollback with no code change.
    'rewi.search.redirect_listing_pages': True,
}


def _get(key: str) -> Any:
    try:
        from ckan.plugins import toolkit
        value = toolkit.config.get(key)
    except Exception:  # no CKAN config (pure-Python tests)
        value = None
    return DEFAULTS[key] if value is None else value


def _int(key: str) -> int:
    try:
        return int(_get(key))
    except (TypeError, ValueError):
        return int(DEFAULTS[key])


def crossref_mailto() -> str:
    return (_get('rewi.crossref.mailto') or '').strip()


def crossref_timeout() -> int:
    return _int('rewi.crossref.timeout')


def solr_list_prefix() -> str:
    return (_get('rewi.research.solr_list_prefix') or '').strip()


def max_project_choices() -> int:
    return _int('rewi.research.max_project_choices')


def search_rows() -> int:
    return _int('rewi.research.search_rows')


def project_page_rows() -> int:
    return _int('rewi.research.project_page_rows')


def list_key(name: str) -> str:
    """Solr field holding the list-valued index key ``name``."""
    return solr_list_prefix() + name


def redirect_listing_pages() -> bool:
    value = _get('rewi.search.redirect_listing_pages')
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in ('true', 'yes', 'on', '1')
