# encoding: utf-8
"""Actions for unified search, project summaries and DOI prefill
(architecture.md 7, 8; R5, R16).

- ``rewi_search``: one package_search over datasets, projects and papers
  with the facets of architecture.md 8 (anonymous; permission labels apply);
- ``rewi_project_summary``: how many datasets and papers a project has, and
  how many of them the caller cannot see. Counts only, never titles;
- ``rewi_paper_from_doi``: paper fields prefilled from Crossref (logged in).
"""
import logging
from typing import Any, Dict

import ckan.model as model
from ckan.plugins import toolkit

from ckanext.rewi_schemas.access import policy
from ckanext.rewi_schemas.research import config as cfg
from ckanext.rewi_schemas.research import crossref, links, search_params
from ckanext.rewi_schemas.research.doi import InvalidIdentifier, normalize_doi
from ckanext.rewi_schemas.research.search_params import quote_value

log = logging.getLogger(__name__)


def _user_context(context: Dict[str, Any]) -> Dict[str, Any]:
    """A fresh context for nested actions, as the caller.

    package_search pops keys from and adds keys to the context it gets, so
    reusing the caller's would leak state between the two searches below.
    """
    return {'model': model, 'session': model.Session,
            'user': context.get('user'),
            'auth_user_obj': context.get('auth_user_obj')}


def _count(context: Dict[str, Any], fq: str) -> int:
    result = toolkit.get_action('package_search')(context, {
        'q': '', 'fq': fq, 'rows': 0, 'include_private': True})
    return int(result.get('count') or 0)


# -- rewi_search --------------------------------------------------------------

def _any_of_counts(context, data_dict, tab, filters, result) -> None:
    """Recount the Taxa checklist's facets (search_params.ANY_OF_FACETS:
    species and taxon groups) without their own filters, so checking one
    taxon or group does not hide the others."""
    names = search_params.ANY_OF_FACETS
    if any(field in names for field, _value in filters):
        others = [(f, v) for f, v in filters if f not in names]
        recount = search_params.build_search(
            q=data_dict.get('q'), tab=tab, fq=data_dict.get('fq'), rows=0,
            ext_bbox=data_dict.get('ext_bbox'), filters=others)
        recount['facet.field'] = [search_params.solr_field(n) for n in names]
        facets = search_params.public_facets(toolkit.get_action(
            'package_search')(_user_context(context), recount))
        for key in ('facets', 'search_facets'):
            for name in names:
                if name in (facets.get(key) or {}):
                    result.setdefault(key, {})[name] = facets[key][name]


@toolkit.side_effect_free
def rewi_search(context, data_dict):
    """Unified search over datasets, projects and papers (R16).

    :param q: free-text query
    :param tab: ``all`` (default), ``datasets``, ``projects`` or ``papers``
        (the dataset type itself is accepted too)
    :param fq: extra Solr filter, ANDed with the type restriction
    :param rows: results per page (default ``rewi.research.search_rows``)
    :param start: offset of the first result
    :param sort: Solr sort (default relevance, then last modified)
    :param ext_bbox: ``minx,miny,maxx,maxy`` (ckanext-spatial)
    :param filters: optional {facet field: value or [values]} to filter on

    Returns package_search's result plus ``tab`` and ``type_counts``
    ({all, datasets, projects, papers}) for the tab labels.
    """
    toolkit.check_access('rewi_search', context, data_dict)
    filters = []
    raw_filters = data_dict.get('filters') or {}
    if not isinstance(raw_filters, dict):
        raise toolkit.ValidationError({'filters': [
            'Expected an object of facet field: value(s)']})
    for field, values in raw_filters.items():
        for value in values if isinstance(values, list) else [values]:
            filters.append((field, value))
    filters = search_params.facet_filters(filters)
    tab = search_params.normalize_tab(data_dict.get('tab'))
    search = search_params.build_search(
        q=data_dict.get('q'), tab=tab, fq=data_dict.get('fq'),
        rows=data_dict.get('rows'), start=data_dict.get('start'),
        sort=data_dict.get('sort'), ext_bbox=data_dict.get('ext_bbox'),
        filters=filters)
    result = toolkit.get_action('package_search')(
        _user_context(context), search)

    if tab == 'all':
        counts = search_params.type_counts(result.get('search_facets') or {})
    else:
        # The tab filter hides the other types from the facet, so their
        # tab counts come from one more (rows=0) query without it.
        everything = search_params.build_search(
            q=data_dict.get('q'), tab='all', fq=data_dict.get('fq'),
            rows=0, ext_bbox=data_dict.get('ext_bbox'), filters=filters)
        everything['facet.field'] = ['dataset_type']
        counts = search_params.type_counts(toolkit.get_action(
            'package_search')(_user_context(context), everything).get(
            'search_facets') or {})
    search_params.public_facets(result)
    _any_of_counts(context, data_dict, tab, filters, result)
    result['tab'] = tab
    result['type_counts'] = counts
    return result


# -- rewi_project_summary -----------------------------------------------------

def _project_or_404(ref) -> model.Package:
    project = links.get_project(ref)
    if project is None:
        raise toolkit.ObjectNotFound(toolkit._('Project not found'))
    return project


def datasets_fq(project_id: str) -> str:
    return '+dataset_type:{} +{}:{}'.format(
        cfg.DATASET, cfg.DATASET_PROJECT_FIELD, quote_value(project_id))


def papers_fq(project_id: str) -> str:
    return '+dataset_type:{} +{}:{}'.format(
        cfg.PAPER, cfg.list_key('research_projects'), quote_value(project_id))


@toolkit.side_effect_free
def rewi_project_summary(context, data_dict):
    """Dataset and paper counts for a project page (architecture.md 7.3).

    :param id: project id or name

    ``datasets`` and ``papers`` are what the caller can see; the
    ``restricted_*`` counts are linked records hidden from the caller
    (private datasets of other organizations). They are worked out by
    comparing the caller's search with an unrestricted count, so no title,
    name or id of a hidden record ever leaves this function.
    """
    project = _project_or_404(toolkit.get_or_bust(data_dict, 'id'))
    try:
        toolkit.check_access('rewi_project_summary', context,
                             {'id': project.id})
    except toolkit.NotAuthorized:
        # E1: a private project looks missing to a non-member, exactly as
        # in package_show (access/redaction.py), not forbidden.
        if policy.hidden_from_context(context, project.id):
            raise toolkit.ObjectNotFound(toolkit._('Project not found'))
        raise
    as_user = _user_context(context)
    unrestricted = {'model': model, 'session': model.Session,
                    'ignore_auth': True}
    summary = {'id': project.id, 'name': project.name}
    for key, fq in (('datasets', datasets_fq(project.id)),
                    ('papers', papers_fq(project.id))):
        visible = _count(dict(as_user), fq)
        total = _count(dict(unrestricted), fq)
        summary[key] = visible
        summary['restricted_' + key] = max(total - visible, 0)
    summary['restricted'] = (summary['restricted_datasets']
                             + summary['restricted_papers'])
    return summary


# -- rewi_paper_from_doi ------------------------------------------------------

def existing_paper(doi: str):
    """{name, title} of the paper that already has ``doi``, if any."""
    pkg = links.paper_with_doi(doi, None)
    if pkg is None:
        return None
    return {'id': pkg.id, 'name': pkg.name, 'title': pkg.title}


#: Indirection so tests can replace the HTTP call.
fetch_work = crossref.fetch_work


@toolkit.side_effect_free
def rewi_paper_from_doi(context, data_dict):
    """Paper form values prefilled from Crossref.

    :param doi: a DOI, ``doi:`` form or https://doi.org/ link

    Returns only the fields Crossref knows (doi, title, authors, journal,
    year, volume, pages, notes, url, license_id, open_access, citation),
    plus ``existing`` ({id, name, title}) when the portal already has a
    paper with this DOI. The request carries a 10 s timeout and identifies
    the portal with ``rewi.crossref.mailto`` (Crossref's polite pool).
    """
    toolkit.check_access('rewi_paper_from_doi', context, data_dict)
    try:
        doi = normalize_doi(toolkit.get_or_bust(data_dict, 'doi'))
    except InvalidIdentifier as exc:
        raise toolkit.ValidationError({'doi': [str(exc)]}) from exc
    if not doi:
        raise toolkit.ValidationError({'doi': [toolkit._('Missing value')]})
    try:
        message = fetch_work(doi, mailto=cfg.crossref_mailto() or None,
                             timeout=cfg.crossref_timeout())
    except crossref.CrossrefNotFound:
        raise toolkit.ObjectNotFound(toolkit._(
            'Crossref has no record of this DOI. It may be registered '
            'elsewhere (e.g. DataCite); fill the fields in by hand.')) \
            from None
    except crossref.CrossrefError as exc:
        log.warning('Crossref lookup for %s failed: %s', doi, exc)
        raise toolkit.ValidationError({'doi': [toolkit._(
            'Crossref could not be reached just now; try again or fill the '
            'fields in by hand. ({})').format(exc)]}) from exc
    paper = crossref.to_paper(message, doi)
    existing = existing_paper(paper.get('doi', doi))
    if existing:
        paper['existing'] = existing
    return paper


# -- auth ---------------------------------------------------------------------

@toolkit.auth_allow_anonymous_access
def rewi_search_auth(context, data_dict):
    """Anyone; package_search's permission labels decide what is returned."""
    return {'success': True}


@toolkit.auth_allow_anonymous_access
def rewi_project_summary_auth(context, data_dict):
    """Whoever can see the project page itself."""
    try:
        toolkit.check_access('package_show', context,
                             {'id': data_dict.get('id')})
    except toolkit.NotAuthorized:
        return {'success': False,
                'msg': toolkit._('Not authorized to see this project')}
    return {'success': True}


def rewi_paper_from_doi_auth(context, data_dict):
    """Logged-in users (the lookup spends the portal's Crossref goodwill,
    so anonymous visitors cannot drive it). CKAN refuses anonymous callers
    before this runs, because it is not marked allow-anonymous."""
    return {'success': True}


# -- keeping project roll-ups current ---------------------------------------

@toolkit.chained_action
def package_update(original_action, context, data_dict):
    """package_update (and package_patch / package_revise, which call it),
    reindexing the project a dataset leaves. The after-update hook only
    sees the dataset as it is now, so it reindexes the new project; the
    old one is read here, before the change."""
    from ckanext.rewi_schemas.research import rollup
    before = rollup.dataset_project(
        (data_dict or {}).get('id') or (data_dict or {}).get('name'))
    result = original_action(context, data_dict)
    after = (result or {}).get(cfg.DATASET_PROJECT_FIELD) \
        if isinstance(result, dict) else None
    if before and before != after:
        rollup.reindex(before)
    return result


def get_actions():
    return {
        'package_update': package_update,
        'rewi_search': rewi_search,
        'rewi_project_summary': rewi_project_summary,
        'rewi_paper_from_doi': rewi_paper_from_doi,
    }


def get_auth_functions():
    return {
        'rewi_search': rewi_search_auth,
        'rewi_project_summary': rewi_project_summary_auth,
        'rewi_paper_from_doi': rewi_paper_from_doi_auth,
    }
