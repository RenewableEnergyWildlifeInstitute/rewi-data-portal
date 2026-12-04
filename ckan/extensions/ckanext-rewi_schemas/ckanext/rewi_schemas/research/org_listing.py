# encoding: utf-8
"""Organizations as the viewer may see them (architecture.md 8).

The only module that calls ``organization_list``, so access to organization
data has one path to audit. Every call runs with the caller's context:
never ``ignore_auth``, and rewi_access's chained ``organization_list``
(access/hidden_orgs.py) removes hidden organizations before CKAN sorts and
pages them. Record counts come from the viewer's ``package_search`` and
never from CKAN's ``package_count``, which ignores access levels.

Imports only the toolkit and ``search_params``; the views and helpers both
use it (a test pins that it never imports ``research.views``).
"""
import logging
from typing import Any, Dict, List

from ckan.plugins import toolkit as tk

from ckanext.rewi_schemas.research import search_params

log = logging.getLogger(__name__)


def org_list(context: Dict[str, Any], **params: Any) -> List[Any]:
    """``organization_list`` as the viewer.

    A rejected parameter (bad sort or limit) gives an empty list and a log
    line. Database and permission errors are not caught: they surface as
    errors rather than as "no organizations".
    """
    try:
        return tk.get_action('organization_list')(dict(context), params)
    except tk.ValidationError:
        log.warning('organization_list rejected %r', params, exc_info=True)
        return []


def visible_org_names(context: Dict[str, Any], q: str = '') -> List[str]:
    """Names of the organizations the viewer can see, matching ``q`` (by
    name, title or description). CKAN caps a names-only list at 1000."""
    return org_list(context, q=q or '')


def org_page(context: Dict[str, Any], q: str, sort: str, limit: int,
             offset: int) -> List[Dict[str, Any]]:
    """One page of organization dicts for the Organizations tab, without
    ``package_count`` (search_params.ORG_LIST_FLAGS)."""
    orgs = org_list(context, q=q or '', sort=sort, all_fields=True,
                    limit=limit, offset=offset,
                    **search_params.ORG_LIST_FLAGS)
    for org in orgs:
        org.pop('package_count', None)
    return orgs


def org_type_counts(context: Dict[str, Any], names: List[str]
                    ) -> Dict[str, Dict[str, int]]:
    """{org name: {'datasets': n, 'projects': n, 'papers': n}} as the
    viewer's package_search counts them: one rows=0 search per type,
    limited to ``names`` (which come from organization_list, not from the
    request)."""
    if not names:
        return {}
    org_fq = 'organization:({})'.format(
        ' OR '.join(search_params.quote_value(n) for n in names))
    counts: Dict[str, Dict[str, int]] = {name: {} for name in names}
    for tab, _type in search_params.TABS[1:]:
        data_dict = search_params.build_search(tab=tab, fq=org_fq, rows=0)
        data_dict['facet.field'] = ['organization']
        data_dict['facet.limit'] = len(names)
        result = tk.get_action('package_search')(dict(context), data_dict)
        facet = (result.get('search_facets') or {}).get('organization') or {}
        for item in facet.get('items') or []:
            if item.get('name') in counts:
                counts[item['name']][tab] = item.get('count', 0)
    for name in names:
        for tab, _type in search_params.TABS[1:]:
            counts[name].setdefault(tab, 0)
    return counts
