# encoding: utf-8
"""Keep file locations and exact study areas away from people who may not
have them (architecture.md 6.4 E4, E5 and 6.6).

- **Show (E4).** ``after_dataset_show`` replaces each resource ``url`` the
  caller may not download with the gated ``/download`` URL, and drops
  ``rewi_spatial_exact`` for anyone outside the owning organization. Calls
  with ``ignore_auth`` (the search indexer, jobs, the site user) see the
  stored values.
- **Search (E4, E5).** CKAN 2.11's ``before_dataset_search`` and
  ``after_dataset_search`` hooks receive no context, so they cannot tell a
  web visitor from a background job running as the site user. The same
  work is therefore done in a chained ``package_search`` action, which has
  the caller's context: non-sysadmins may only ask Solr for whitelisted
  ``fl`` and ``facet.field`` values, and every returned dataset is redacted
  exactly as on show.
- **Index (E5).** ``before_dataset_index`` drops ``res_url`` (and with it
  Solr's ``urls`` copy field) and the exact geometry, so neither can be
  searched for, and indexes ``rewi_access_tier`` for facets. The stored
  ``validated_data_dict`` copy is left whole on purpose: CKAN 2.11's
  package_show serves it (``use_cache``) when it is current, members
  included, so stripping it would hide the exact area from its owners.
  Every action that returns Solr's copy is redacted instead.
- **Other read actions.** CKAN 2.11 has read actions that dictize datasets
  or resources without ``after_dataset_show``: ``resource_search``,
  ``current_package_list_with_resources`` (which calls the package_search
  *function*, past the chain), ``dataset_followee_list`` and
  ``followee_list``. Each is chained here and redacted the same way.
"""
import logging
from typing import Any, Dict, Iterable, List, Optional, Set

from ckan.plugins import toolkit

from ckanext.rewi_schemas.access import config as cfg
from ckanext.rewi_schemas.access import policy

log = logging.getLogger(__name__)

#: Solr fields any caller may request through ``fl``: CKAN's own metadata
#: fields, none of which holds a file location or the exact geometry. The
#: stored ``data_dict`` / ``validated_data_dict`` blobs are excluded because
#: they bypass redaction; without ``fl`` CKAN returns them redacted.
CORE_FL = frozenset([
    'id', 'name', 'title', 'notes', 'url', 'version', 'author',
    'author_email', 'maintainer', 'maintainer_email', 'state', 'type',
    'dataset_type', 'owner_org', 'organization', 'groups', 'tags',
    'license_id', 'license', 'metadata_created', 'metadata_modified',
    'num_resources', 'num_tags', 'res_name', 'res_description',
    'res_format', 'res_type', 'spatial', 'private', 'site_id', 'index_id',
    'entity_type', 'title_string', 'score', 'capacity',
])
#: Facets any caller may request: CKAN's defaults plus the REWI index keys
#: of architecture.md section 8 and the resource validation status the org
#: dashboard counts.
CORE_FACETS = frozenset([
    'organization', 'groups', 'tags', 'res_format', 'license_id',
    'dataset_type', 'type',
])
REWI_INDEX_KEYS = frozenset([
    'rewi_access_tier', 'rewi_package_type',
    'rewi_package_validation_status', 'research_project',
    'research_projects', 'rewi_taxa', 'rewi_states', 'year', 'paper_doi',
    'validation_status', 'rewi_facilities',
    # ckanext-validation's resource-status key (its before_index writes the
    # resource validation_status list as vocab_validation_status); lets the
    # org dashboard facet on it instead of counting fetched datasets.
    'vocab_validation_status',
    # rewi_research indexes its list fields with rewi.research.
    # solr_list_prefix (default 'vocab_', no Solr schema change), so the
    # field actually holding a paper's research_projects is this one.
    'vocab_research_projects',
    # A dataset's taxa and states, one term per value (research
    # indexing.py), behind the rewi_taxa / rewi_states facets.
    'vocab_rewi_taxa', 'vocab_rewi_states', 'vocab_rewi_taxon_groups',
])

#: Notes about where the uploaded data disagrees with the owner's values
#: (rewi_schemas packages/derive.py). They may name values from the data
#: itself, so only members see them, as with the exact geometry.
NOTES_FIELD = 'rewi_derived_notes'

#: Solr keys removed before indexing (E5, 6.6).
UNINDEXED_KEYS = ('res_url', 'urls', cfg.EXACT_FIELD,
                  'extras_' + cfg.EXACT_FIELD, NOTES_FIELD,
                  'extras_' + NOTES_FIELD)


def allowed_fl() -> Set[str]:
    return set(CORE_FL) | set(REWI_INDEX_KEYS) | cfg.search_extra_fields()


def allowed_facets() -> Set[str]:
    return set(CORE_FACETS) | set(REWI_INDEX_KEYS) | \
        cfg.search_extra_fields()


def download_url(pkg_dict: Dict[str, Any], resource_id: str) -> str:
    """The gated download URL (E2). Built from ``ckan.site_url`` rather than
    ``url_for`` so it also works where there is no request (jobs, CLI)."""
    site_url = (toolkit.config.get('ckan.site_url') or '').rstrip('/')
    return '{}/dataset/{}/resource/{}/download'.format(
        site_url, pkg_dict.get('name') or pkg_dict.get('id'), resource_id)


def redact_package(pkg_dict: Dict[str, Any],
                   access: policy.PackageAccess) -> Dict[str, Any]:
    """Mutate ``pkg_dict`` in place (E4, 6.6) and return it.

    The exact geometry is removed, for everyone but members and grantees
    (:attr:`policy.PackageAccess.sees_exact`), both as a top-level field
    (scheming's package_show) and from an ``extras`` list (plain
    ``package_dictize``, as dataset_followee_list returns it).
    """
    if not access.is_member:
        # The dataset creator's user id is not dataset metadata (R2); it
        # is an account identifier. Handing it to anonymous and non-member
        # callers (``public_user_details = false`` notwithstanding, which
        # does not strip it from package dicts) hands out the ``_user_id``
        # of privileged accounts for session-cookie forgery, so drop it for
        # everyone outside the owning organization (E1, E11, 6.4).
        pkg_dict.pop('creator_user_id', None)
        pkg_dict.pop(NOTES_FIELD, None)
        if isinstance(pkg_dict.get('extras'), list):
            pkg_dict['extras'] = [
                e for e in pkg_dict['extras']
                if not (isinstance(e, dict) and e.get('key') == NOTES_FIELD)]
    if not access.sees_exact:
        pkg_dict.pop(cfg.EXACT_FIELD, None)
        if isinstance(pkg_dict.get('extras'), list):
            pkg_dict['extras'] = [
                e for e in pkg_dict['extras']
                if not (isinstance(e, dict)
                        and e.get('key') == cfg.EXACT_FIELD)]
    for resource in pkg_dict.get('resources') or []:
        if not isinstance(resource, dict) or not resource.get('id'):
            continue
        if access.can_download(resource['id']):
            continue
        if resource.get('url'):
            resource['url'] = download_url(pkg_dict, resource['id'])
    return pkg_dict


def after_dataset_show(context: Dict[str, Any],
                       pkg_dict: Dict[str, Any]) -> None:
    if context.get('ignore_auth'):
        return
    user = context.get('auth_user_obj') or context.get('user') or None
    redact_package(pkg_dict, policy.PackageAccess(user, pkg_dict))


def redact_results(results: Iterable[Any], user) -> None:
    """Redact a page of search results with two queries in total."""
    results = [r for r in results if isinstance(r, dict)]
    if not results:
        return
    batch = policy.BatchAccess(user, results)
    for pkg_dict in results:
        if 'resources' in pkg_dict or cfg.EXACT_FIELD in pkg_dict \
                or 'extras' in pkg_dict:
            redact_package(pkg_dict, batch.for_package(pkg_dict))


def _as_list(value: Any) -> Optional[List[str]]:
    if value is None:
        return None
    if isinstance(value, str):
        return [v for v in value.replace(',', ' ').split() if v]
    if isinstance(value, (list, tuple)):
        return [str(v) for v in value]
    return [str(value)]


def whitelist_search_params(data_dict: Dict[str, Any]) -> Dict[str, Any]:
    """Drop ``fl`` and ``facet.field`` entries outside the whitelist (E5).

    An ``fl`` that loses every entry falls back to ``id`` rather than to
    CKAN's default (whole dataset dicts), so the answer stays the shape the
    caller asked for.
    """
    fl = _as_list(data_dict.get('fl'))
    if fl is not None:
        allowed = allowed_fl()
        kept = [f for f in fl if f in allowed]
        if kept != fl:
            log.info('package_search: dropped fl %s',
                     sorted(set(fl) - set(kept)))
        data_dict['fl'] = kept or (['id'] if fl else fl)
    facets = data_dict.get('facet.field')
    if facets is not None:
        if isinstance(facets, str):
            facets = _parse_facets(facets)
        allowed = allowed_facets()
        data_dict['facet.field'] = [f for f in facets if f in allowed]
    return data_dict


def _parse_facets(value: str) -> List[str]:
    import json
    try:
        parsed = json.loads(value)
    except ValueError:
        return _as_list(value) or []
    return [str(v) for v in parsed] if isinstance(parsed, list) else \
        [str(parsed)]


def _is_sysadmin(context: Dict[str, Any]) -> bool:
    from ckanext.rewi_schemas.access.auth import context_user
    user = context_user(context)
    return bool(user is not None and user.sysadmin)


@toolkit.chained_action
@toolkit.side_effect_free
def package_search(original_action, context, data_dict):
    """E4/E5 for search with the caller's context (see module docstring)."""
    trusted = bool(context.get('ignore_auth')) or _is_sysadmin(context)
    if not trusted:
        data_dict = whitelist_search_params(dict(data_dict))
    result = original_action(context, data_dict)
    if not trusted and isinstance(result, dict):
        user = context.get('auth_user_obj') or context.get('user') or None
        redact_results(result.get('results') or [], user)
    return result


def before_dataset_index(pkg_dict: Dict[str, Any]) -> Dict[str, Any]:
    for key in UNINDEXED_KEYS:
        pkg_dict.pop(key, None)
    pkg_dict[cfg.TIER_FIELD] = policy.tier_of_dict(pkg_dict)
    return pkg_dict


# -- E1: a private dataset is indistinguishable from a missing one ------------

def _not_found_if_hidden(context, package_ref, original_exc):
    """Re-raise a read's ``NotAuthorized`` as ``ObjectNotFound`` when the
    dataset must be hidden from the caller (E1, R21).

    CKAN core resolves the ``Package`` row first and only then checks
    access, so an existing-but-unreadable dataset raises ``NotAuthorized``
    (403) whose message names the package id, while a nonexistent name
    raises ``ObjectNotFound`` (404). That pair is an existence oracle and
    leaks the private id. For a dataset a non-member may not even know of,
    answer exactly as for a missing one: a bare 404, no id. Any other
    ``NotAuthorized`` (a visible PUBLIC/META-ONLY dataset) is left alone.
    """
    if policy.hidden_from_context(context, package_ref):
        raise toolkit.ObjectNotFound()
    raise original_exc


@toolkit.chained_action
@toolkit.side_effect_free
def package_show(original_action, context, data_dict):
    try:
        return original_action(context, data_dict)
    except toolkit.NotAuthorized as exc:
        _not_found_if_hidden(context, data_dict.get('id')
                             or data_dict.get('name'), exc)


@toolkit.chained_action
@toolkit.side_effect_free
def resource_show(original_action, context, data_dict):
    """Same E1 collapse as :func:`package_show`: ``resource_show`` authorises
    through the parent dataset, so a private dataset's resource must look
    missing, not forbidden, to a non-member."""
    try:
        return original_action(context, data_dict)
    except toolkit.NotAuthorized as exc:
        import ckan.model as model
        resource = model.Resource.get(data_dict.get('id') or '')
        pkg = resource.package if resource is not None else None
        if pkg is not None and policy.hidden_package(
                context.get('auth_user_obj') or context.get('user'), pkg):
            raise toolkit.ObjectNotFound()
        raise


# -- read actions that bypass after_dataset_show ------------------------------

def _caller(context: Dict[str, Any]):
    """(trusted, user) for a read action, decided *before* the original
    runs: ``followee_list`` sets ``ignore_auth`` in the caller's context."""
    trusted = bool(context.get('ignore_auth')) or _is_sysadmin(context)
    user = context.get('auth_user_obj') or context.get('user') or None
    return trusted, user


def package_dict_for(pkg) -> Dict[str, Any]:
    """The fields :class:`policy.PackageAccess` reads, from a Package row."""
    from ckanext.rewi_schemas.access import embargo
    extras = pkg.extras or {}
    return {'id': pkg.id, 'name': pkg.name, 'owner_org': pkg.owner_org,
            'private': pkg.private,
            cfg.TIER_FIELD: policy.tier_of(pkg),
            embargo.UNTIL_FIELD: extras.get(embargo.UNTIL_FIELD),
            cfg.PROJECT_FIELD: extras.get(cfg.PROJECT_FIELD)}


def redact_resources(resources: Iterable[Any], user) -> None:
    """Gate the ``url`` of resource dicts from any number of datasets
    (resource_search): one grant query per dataset at most."""
    import ckan.model as model
    resources = [r for r in resources if isinstance(r, dict) and r.get('id')]
    package_ids = {r.get('package_id') for r in resources} - {None}
    packages = {pid: model.Package.get(pid) for pid in package_ids}
    pkg_dicts = {pid: package_dict_for(pkg)
                 for pid, pkg in packages.items() if pkg is not None}
    batch = policy.BatchAccess(user, list(pkg_dicts.values()))
    for resource in resources:
        pkg_dict = pkg_dicts.get(resource.get('package_id'))
        if pkg_dict is None:
            # No dataset row to decide by: never hand out the location.
            resource.pop('url', None)
            continue
        access = batch.for_package(pkg_dict)
        if not access.can_download(resource['id']) and resource.get('url'):
            resource['url'] = download_url(pkg_dict, resource['id'])


@toolkit.chained_action
@toolkit.side_effect_free
def resource_search(original_action, context, data_dict):
    """``resource_search`` reads Resource rows of every non-private dataset
    (META-ONLY included) and anyone may call it. Untrusted callers get gated
    URLs, and may not search *on* ``url``: a substring match there is an
    oracle for the location of a file they may not download."""
    trusted, user = _caller(context)
    if not trusted:
        query = data_dict.get('query')
        terms = [query] if isinstance(query, str) else (query or [])
        if any(str(t).split(':', 1)[0].strip() == 'url' for t in terms):
            raise toolkit.ValidationError({'query': [toolkit._(
                'Searching resources by URL is not available.')]})
    result = original_action(context, data_dict)
    if not trusted and isinstance(result, dict):
        redact_resources(result.get('results') or [], user)
    return result


@toolkit.chained_action
@toolkit.side_effect_free
def current_package_list_with_resources(original_action, context,
                                        data_dict):
    """Calls the package_search function directly, so the package_search
    chain never sees it."""
    trusted, user = _caller(context)
    result = original_action(context, data_dict)
    if not trusted and isinstance(result, list):
        redact_results(result, user)
    return result


@toolkit.chained_action
@toolkit.side_effect_free
def dataset_followee_list(original_action, context, data_dict):
    """package_dictize of the datasets someone follows, no after-show."""
    trusted, user = _caller(context)
    result = original_action(context, data_dict)
    if not trusted and isinstance(result, list):
        redact_results(result, user)
    return result


@toolkit.chained_action
@toolkit.side_effect_free
def followee_list(original_action, context, data_dict):
    """Calls the dataset_followee_list *function* (past the chain above)
    after setting ``ignore_auth`` in this very context, so the caller is
    read first."""
    trusted, user = _caller(context)
    result = original_action(context, data_dict)
    if not trusted and isinstance(result, list):
        redact_results([item.get('dict') for item in result
                        if isinstance(item, dict)
                        and item.get('type') == 'dataset'], user)
    return result


def get_actions() -> Dict[str, Any]:
    return {
        'package_show': package_show,
        'resource_show': resource_show,
        'package_search': package_search,
        'resource_search': resource_search,
        'current_package_list_with_resources':
            current_package_list_with_resources,
        'dataset_followee_list': dataset_followee_list,
        'followee_list': followee_list,
    }
