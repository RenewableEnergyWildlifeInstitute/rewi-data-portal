# encoding: utf-8
"""package_search parameters for unified search (plain Python).

Implements architecture.md 8: one relevance-ranked ``package_search`` over
datasets, projects and papers, with the type tabs as a filter on
``dataset_type`` and the facet list below. Kept free of CKAN imports so the
query building can be unit-tested, and so the ``rewi_search`` action and the
``/search`` page build exactly the same query.
"""
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from ckanext.rewi_schemas.research import config as cfg

#: Tabs on /search: key -> dataset_type filter (None = all three types).
TABS = (
    ('all', None),
    ('datasets', cfg.DATASET),
    ('projects', cfg.PROJECT),
    ('papers', cfg.PAPER),
)
TAB_KEYS = tuple(key for key, _ in TABS)
#: Accepted synonyms, so API callers can pass the dataset type itself.
_TAB_ALIASES = {cfg.DATASET: 'datasets', cfg.PROJECT: 'projects',
                cfg.PAPER: 'papers', '': 'all'}

#: Facets from architecture.md 8, in display order.
FACET_FIELDS = (
    'dataset_type', 'organization', 'rewi_access_tier', 'rewi_package_type',
    'rewi_package_validation_status', 'research_project', 'rewi_taxa',
    'rewi_states', 'res_format', 'tags', 'year', 'rewi_taxon_groups',
)

#: Facets whose values are lists (a dataset's taxa, its states). They are
#: indexed one value per term under ``cfg.list_key(name)`` (indexing.py),
#: because the stock schema's catch-all field holds one string per key; the
#: public name (``rewi_taxa``) is what URLs, the API and the page use.
LIST_FACETS = ('rewi_taxa', 'rewi_states', 'rewi_taxon_groups')

#: List facets offered as one checklist (the Taxa filter: species and
#: their taxon groups): checking several values, of either, finds the
#: records that carry ANY of them (OR); other facets, and several values
#: of the other facets, still narrow the search (AND). Their counts come
#: from a search without their own filter (actions.rewi_search), so the
#: list keeps every value that could be added.
ANY_OF_FACETS = ('rewi_taxa', 'rewi_taxon_groups')


def solr_field(name: str) -> str:
    """The index key behind a public facet name."""
    return cfg.list_key(name) if name in LIST_FACETS else name


def public_facets(result: Dict[str, Any]) -> Dict[str, Any]:
    """Rename a package_search result's list-facet keys back to their
    public names, in place."""
    for key in ('facets', 'search_facets'):
        facets = result.get(key)
        if not isinstance(facets, dict):
            continue
        for name in LIST_FACETS:
            if solr_field(name) in facets:
                value = facets.pop(solr_field(name))
                if isinstance(value, dict) and 'title' in value:
                    value['title'] = name
                facets[name] = value
    return result


#: Sort options on /search: (value, label). ``score desc`` first, so a plain
#: query is relevance-ranked across all three types.
SORT_OPTIONS = (
    ('score desc, metadata_modified desc', 'Relevance'),
    ('title_string asc', 'Name ascending'),
    ('title_string desc', 'Name descending'),
    ('metadata_modified desc', 'Last modified'),
)
DEFAULT_SORT = SORT_OPTIONS[0][0]

MAX_ROWS = 1000

#: Request arguments that are not facet filters.
RESERVED_ARGS = frozenset(['q', 'tab', 'sort', 'page', 'rows', 'start',
                           'ext_bbox', 'fq'])


def all_types_fq() -> str:
    return '+dataset_type:({})'.format(' OR '.join(cfg.SEARCH_TYPES))


def normalize_tab(tab: Optional[str]) -> str:
    """A key of TABS; unknown values fall back to 'all'."""
    tab = (tab or '').strip().lower()
    tab = _TAB_ALIASES.get(tab, tab)
    return tab if tab in TAB_KEYS else 'all'


def tab_fq(tab: str) -> str:
    dataset_type = dict(TABS).get(normalize_tab(tab))
    return '+dataset_type:{}'.format(dataset_type) if dataset_type else ''


def quote_value(value: str) -> str:
    """A Solr phrase for an exact-match filter value."""
    return '"{}"'.format(str(value).replace('\\', '\\\\').replace('"', '\\"'))


def field_fq(field: str, value: str) -> str:
    return '+{}:{}'.format(field, quote_value(value))


def facet_filters(args: Iterable[Tuple[str, str]],
                  facet_fields: Sequence[str] = FACET_FIELDS
                  ) -> List[Tuple[str, str]]:
    """(field, value) pairs from request arguments naming a facet.

    Only facet fields are accepted, so a crafted URL cannot filter on
    arbitrary index keys (e.g. probe ``permission_labels``).
    """
    allowed = set(facet_fields)
    filters = []
    for key, value in args:
        if key in allowed and value not in (None, ''):
            filters.append((key, value))
    return filters


def _int(value: Any, default: int, low: int, high: int) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return max(low, min(high, number))


def build_search(q: Optional[str] = None, tab: Optional[str] = None,
                 fq: Optional[str] = None, rows: Any = None,
                 start: Any = None, sort: Optional[str] = None,
                 ext_bbox: Optional[str] = None,
                 filters: Iterable[Tuple[str, str]] = (),
                 facet_limit: int = 500) -> Dict[str, Any]:
    """The package_search data_dict for one unified search.

    ``fq`` is ANDed with the type restriction; it can narrow the search but
    never widen it beyond datasets, projects and papers.
    """
    parts = [all_types_fq(), tab_fq(tab or '')]
    any_of: Dict[str, List[str]] = {}
    for field, value in filters:
        if field in ANY_OF_FACETS:
            any_of.setdefault(field, []).append(value)
        else:
            parts.append(field_fq(solr_field(field), value))
    clauses = ['{}:({})'.format(
        solr_field(field), ' OR '.join(quote_value(v) for v in values))
        for field, values in any_of.items()]
    if clauses:
        # Taxa and taxon groups are one checklist (the Taxa filter): a
        # record matching any checked species or group matches.
        parts.append('+({})'.format(' OR '.join(clauses)))
    if fq:
        parts.append('+({})'.format(fq.strip()))
    data_dict: Dict[str, Any] = {
        'q': (q or '').strip(),
        'fq': ' '.join(part for part in parts if part),
        'rows': _int(rows, cfg.search_rows(), 0, MAX_ROWS),
        'start': _int(start, 0, 0, 10 ** 6),
        'sort': sort if sort else DEFAULT_SORT,
        'facet.field': [solr_field(f) for f in FACET_FIELDS],
        'facet.limit': facet_limit,
        'facet.mincount': 1,
        'include_private': True,
    }
    if ext_bbox:
        data_dict['extras'] = {'ext_bbox': ext_bbox}
    return data_dict


def type_counts(search_facets: Dict[str, Any]) -> Dict[str, int]:
    """{tab key: count} from a dataset_type facet, with 'all' as the sum."""
    counts = {key: 0 for key in TAB_KEYS}
    items = (search_facets.get('dataset_type') or {}).get('items') or []
    for item in items:
        tab = _TAB_ALIASES.get(item.get('name'))
        if tab:
            counts[tab] = item.get('count', 0)
    counts['all'] = sum(counts[key] for key in TAB_KEYS if key != 'all')
    return counts
