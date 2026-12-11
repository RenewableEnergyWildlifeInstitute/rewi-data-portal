# encoding: utf-8
"""The organization dashboard (R23; architecture.md 10.3).

What an organization sees about its contributions and how often they are
used, assembled from:

- **CKAN search** (as the caller, so component access's redaction applies):
  datasets by tier, package type, package validation and resource
  validation, the failing ones with links to their reports, and the
  "aggregate use" nudge;
- **the Warehouse** (as wh_mart, through the SECURITY DEFINER functions
  ``mart.org_load_status``, ``mart.org_row_counts`` and
  ``mart.org_unresolved_facility``): load status, rows loaded and facility
  keys to review. This part is the same for every member, so it is cached
  (cache.py) per organization;
- **component access** (actions, if loaded): pending access and membership
  requests, active grants with their expiries, downloads per month by tier
  and channel, the top downloaded resources and the number of distinct
  downloading users (never their names). The request queues and grants
  are only returned to the roles access lets see them; for others they
  are ``None``;
- **CKAN tracking** (``tracking_summary``, filled by the nightly ``ckan
  tracking update``): page views;
- **activity**: the organization's recent activity.

Each source fails on its own: a missing plugin or an unreachable Warehouse
leaves its panel empty (``available: False``) rather than breaking the page.
"""
import csv
import datetime
import io
import logging
from collections import Counter
from typing import Any, Dict, Iterable, List, Optional

from ckan.plugins import toolkit

from ckanext.rewi_schemas.insights import cache, queries
from ckanext.rewi_schemas.insights import config as cfg

log = logging.getLogger(__name__)

TIER_FIELD = 'rewi_access_tier'
TYPE_FIELD = 'rewi_package_type'
PACKAGE_STATUS_FIELD = 'rewi_package_validation_status'
AGGREGATE_FIELD = 'rewi_allow_aggregate_use'
FACETS = (TIER_FIELD, TYPE_FIELD, PACKAGE_STATUS_FIELD)
#: Tiers whose datasets feed the logged-in insights and the R25 model only
#: when the owner opts in (client question 3, decided 2026-12-08: opt-in, false).
#: Tiers whose owner may opt in to pooling (PRIVATE never pools, client
#: decision 2026-12-11).
OPT_IN_TIERS = ('meta_only',)
RECENT_ACTIVITY = 10
TOP_PAGES = 10
UNRESOLVED_SHOWN = 100

#: Columns of the CSV export, one row per dataset.
CSV_COLUMNS = (
    'name', 'title', 'url', 'access_tier', 'package_type',
    'package_validation_status', 'resources', 'resources_failed',
    'allow_aggregate_use', 'warehouse_status', 'warehouse_loaded_at',
    'warehouse_rows', 'unresolved_facility_keys', 'page_views_total',
    'page_views_30d', 'metadata_modified',
)


def _truthy(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in ('true', '1', 'yes', 'on')


def _optional_action(name: str, context: Dict[str, Any],
                     data_dict: Dict[str, Any]) -> Any:
    """Call ``name`` as the caller; None when it is not loaded or the
    caller's role may not use it (so the panel is simply not shown)."""
    try:
        action = toolkit.get_action(name)
    except (KeyError, AttributeError):
        return None
    try:
        return action(_fresh(context), data_dict)
    except (toolkit.NotAuthorized, toolkit.ObjectNotFound):
        return None
    except Exception:  # noqa: BLE001 - one panel must not break the page
        log.warning('Dashboard panel %s failed', name, exc_info=True)
        return None


def _fresh(context: Dict[str, Any]) -> Dict[str, Any]:
    """A new context for a nested action: CKAN actions write into theirs."""
    out = {'user': context.get('user')}
    if context.get('auth_user_obj') is not None:
        out['auth_user_obj'] = context['auth_user_obj']
    if context.get('ignore_auth'):
        out['ignore_auth'] = True
    return out


def role_of(context: Dict[str, Any], org_id: str) -> Optional[str]:
    """'sysadmin', 'admin', 'editor' or 'member' (None for outsiders)."""
    import ckan.authz as authz
    name = context.get('user')
    if not name:
        return None
    if authz.is_sysadmin(name):
        return 'sysadmin'
    return authz.users_role_for_group_or_org(org_id, name)


# -- datasets (CKAN search) ---------------------------------------------------

def _facet_counts(result: Dict[str, Any], field: str) -> Optional[Dict]:
    facet = (result.get('search_facets') or {}).get(field)
    if not facet:
        return None
    return {item['name']: item['count'] for item in facet.get('items', [])}


def search_datasets(context: Dict[str, Any], org_id: str, rows: int
                    ) -> Dict[str, Any]:
    """The organization's datasets, every tier, as the caller sees them."""
    return toolkit.get_action('package_search')(_fresh(context), {
        'fq': '+owner_org:"{}" +dataset_type:dataset'.format(org_id),
        'include_private': True,
        'include_drafts': False,
        'rows': rows,
        'sort': 'metadata_modified desc',
        'facet': 'true',
        'facet.field': list(FACETS),
        'facet.limit': -1,
    })


def summarise_datasets(result: Dict[str, Any]) -> Dict[str, Any]:
    """Counts by tier, type and validation; failing datasets; the nudge.

    Facet counts cover every dataset; counts computed from the returned
    datasets (resource validation, the nudge) cover the first page only,
    which ``truncated`` says.
    """
    datasets = result.get('results') or []
    count = int(result.get('count') or len(datasets))
    tiers = Counter(d.get(TIER_FIELD) or 'unknown' for d in datasets)
    types = Counter(d.get(TYPE_FIELD) or 'unknown' for d in datasets)
    statuses = Counter(d.get(PACKAGE_STATUS_FIELD) or 'unknown'
                       for d in datasets)
    resource_status: Counter = Counter()
    failing = []
    opt_in_missing = []
    for pkg in datasets:
        failed = []
        for res in pkg.get('resources') or []:
            status = res.get('validation_status') or 'none'
            resource_status[status] += 1
            if status in ('failure', 'error'):
                failed.append({'id': res.get('id'),
                               'name': res.get('name') or res.get('id'),
                               'status': status})
        package_status = pkg.get(PACKAGE_STATUS_FIELD)
        if failed or package_status == 'failure':
            failing.append({'id': pkg.get('id'), 'name': pkg.get('name'),
                            'title': pkg.get('title') or pkg.get('name'),
                            'package_validation_status': package_status,
                            'failing_resources': failed})
        if pkg.get(TIER_FIELD) in OPT_IN_TIERS and \
                not _truthy(pkg.get(AGGREGATE_FIELD)):
            opt_in_missing.append({'id': pkg.get('id'),
                                   'name': pkg.get('name'),
                                   'title': pkg.get('title')
                                   or pkg.get('name'),
                                   'access_tier': pkg.get(TIER_FIELD)})
    return {
        'count': count,
        'truncated': count > len(datasets),
        'by_tier': _facet_counts(result, TIER_FIELD) or dict(tiers),
        'by_type': _facet_counts(result, TYPE_FIELD) or dict(types),
        'by_package_validation': _facet_counts(result, PACKAGE_STATUS_FIELD)
        or dict(statuses),
        'by_resource_validation': dict(resource_status),
        'failing': failing,
        'nudge': {'count': len(opt_in_missing),
                  'datasets': opt_in_missing[:20]},
        'items': [{'id': d.get('id'), 'name': d.get('name'),
                   'title': d.get('title') or d.get('name'),
                   'access_tier': d.get(TIER_FIELD),
                   'package_type': d.get(TYPE_FIELD),
                   'package_validation_status': d.get(PACKAGE_STATUS_FIELD),
                   'allow_aggregate_use': d.get(TIER_FIELD) == 'public'
                   or (d.get(TIER_FIELD) == 'meta_only'
                       and _truthy(d.get(AGGREGATE_FIELD))),
                   'resources': len(d.get('resources') or []),
                   'resources_failed': sum(
                       1 for r in d.get('resources') or []
                       if r.get('validation_status') in ('failure',
                                                         'error')),
                   'metadata_modified': d.get('metadata_modified')}
                  for d in datasets],
    }


# -- Warehouse (mart.org_* functions) -------------------------------------------

def _warehouse(org_id: str) -> Dict[str, Any]:
    try:
        loads = queries.org_load_status(org_id)
        counts = queries.org_row_counts(org_id)
        unresolved = queries.org_unresolved_facility(org_id)
    except queries.MartsUnavailable as exc:
        log.info('Dashboard without Warehouse data: %s', exc)
        return {'available': False}
    by_status = Counter((row.get('status') or 'not_loaded') for row in loads)
    totals: Counter = Counter()
    per_package: Dict[str, Dict[str, int]] = {}
    for row in counts:
        value = int(row.get('value') or 0)
        totals[row['measure']] += value
        per_package.setdefault(str(row['package_id']), {})[
            row['measure']] = value
    unresolved_by_package = Counter(str(r['package_id']) for r in unresolved)
    return {
        'available': True,
        'by_status': dict(by_status),
        'loads': loads,
        'row_totals': dict(sorted(totals.items())),
        'rows_by_package': per_package,
        'unresolved_count': len(unresolved),
        'unresolved_by_package': dict(unresolved_by_package),
        'unresolved': unresolved[:UNRESOLVED_SHOWN],
    }


def warehouse_panel(org_id: str) -> Dict[str, Any]:
    """Cached per organization: the same for every member who may see it."""
    return cache.cached('rewi_org_dashboard.warehouse', {'org_id': org_id},
                        lambda: _warehouse(org_id),
                        cacheable=lambda v: bool(v.get('available')))


# -- page views (tracking_summary) ------------------------------------------------

def first_of_month(today: datetime.date, months: int) -> datetime.date:
    """The first day of the earliest of ``months`` calendar months that end
    with ``today``'s (12 in October 2026: 2025-11-01)."""
    year, month = today.year, today.month - (max(months, 1) - 1)
    while month <= 0:
        month += 12
        year -= 1
    return datetime.date(year, month, 1)


def page_views(package_ids: Iterable[str], months: int) -> Dict[str, Any]:
    """Dataset page views from CKAN's tracking_summary table.

    The table is created by core CKAN's migrations whether or not the
    tracking plugin runs, and filled nightly by ``ckan tracking update``
    (architecture.md 12.3).
    """
    import sqlalchemy as sa
    import ckan.model as model
    ids = [i for i in package_ids if i]
    out: Dict[str, Any] = {'available': True, 'total': 0, 'last_30_days': 0,
                           'by_month': [], 'by_package': {}, 'top': []}
    if not ids:
        return out
    since = first_of_month(datetime.date.today(), months)
    try:
        rows = model.Session.execute(sa.text(
            "SELECT package_id, sum(count) AS total, "
            "sum(count) FILTER (WHERE tracking_date >= current_date - 30) "
            "AS recent FROM tracking_summary WHERE tracking_type = 'page' "
            "AND package_id = ANY(:ids) GROUP BY package_id"),
            {'ids': ids}).fetchall()
        monthly = model.Session.execute(sa.text(
            "SELECT to_char(date_trunc('month', tracking_date), 'YYYY-MM') "
            "AS month, sum(count) AS n FROM tracking_summary WHERE "
            "tracking_type = 'page' AND package_id = ANY(:ids) AND "
            "tracking_date >= :since GROUP BY 1 ORDER BY 1"),
            {'ids': ids, 'since': since}).fetchall()
    except Exception:  # noqa: BLE001 - e.g. a CKAN without the table
        model.Session.rollback()
        log.warning('Could not read tracking_summary', exc_info=True)
        return {'available': False}
    for package_id, total, recent in rows:
        out['by_package'][package_id] = {'total': int(total or 0),
                                         'last_30_days': int(recent or 0)}
        out['total'] += int(total or 0)
        out['last_30_days'] += int(recent or 0)
    out['by_month'] = [{'month': m, 'n': int(n or 0)} for m, n in monthly]
    out['top'] = sorted(({'package_id': k, **v} for k, v in
                         out['by_package'].items()),
                        key=lambda r: -r['total'])[:TOP_PAGES]
    return out


# -- the whole dashboard ----------------------------------------------------------

def build(context: Dict[str, Any], org: Dict[str, Any]) -> Dict[str, Any]:
    """The dashboard of ``org`` (an ``organization_show`` dict) for the
    caller in ``context``, whose membership the action has checked."""
    settings = cfg.settings()
    org_id = org['id']
    search = search_datasets(context, org_id, settings.dashboard_max_datasets)
    datasets = summarise_datasets(search)
    ids = [d['id'] for d in datasets['items']]
    names = {d['id']: d['name'] for d in datasets['items']}
    pending_access = _optional_action('rewi_access_request_list', context, {
        'org_id': org_id, 'status': 'pending'})
    pending_membership = _optional_action(
        'rewi_membership_request_list', context,
        {'org_id': org_id, 'status': 'pending'})
    grants = _optional_action('rewi_access_grant_list', context, {
        'org_id': org_id, 'active_only': True})
    downloads = _optional_action('rewi_download_stats', context, {
        'org_id': org_id, 'months': settings.dashboard_months})
    activity = _optional_action('organization_activity_list', context, {
        'id': org_id, 'limit': RECENT_ACTIVITY})
    views = page_views(ids, settings.dashboard_months)
    for item in views.get('top', []):
        item['name'] = names.get(item['package_id'])
    return {
        'organization': {'id': org_id, 'name': org.get('name'),
                         'title': org.get('title') or org.get('name')},
        'role': role_of(context, org_id),
        'datasets': datasets,
        'nudge': datasets.pop('nudge'),
        'warehouse': warehouse_panel(org_id),
        'requests': {
            'access_pending': pending_access,
            'access_pending_count': len(pending_access)
            if pending_access is not None else None,
            'membership_pending': pending_membership,
            'membership_pending_count': len(pending_membership)
            if pending_membership is not None else None,
        },
        'grants': grants,
        'downloads': downloads,
        'page_views': views,
        'activity': activity,
        'generated_at': datetime.datetime.now(datetime.timezone.utc)
        .isoformat(timespec='seconds'),
    }


def csv_rows(board: Dict[str, Any], dataset_url) -> List[Dict[str, Any]]:
    """One CSV row per dataset, joining the dashboard's panels.

    :param dataset_url: ``f(name) -> absolute URL`` of a dataset page
    """
    warehouse = board.get('warehouse') or {}
    loads = {str(r.get('package_id')): r for r in warehouse.get('loads', [])}
    rows_by_package = warehouse.get('rows_by_package') or {}
    unresolved = warehouse.get('unresolved_by_package') or {}
    views = (board.get('page_views') or {}).get('by_package') or {}
    out = []
    for item in board['datasets']['items']:
        pid = item['id']
        load = loads.get(pid) or {}
        rows = rows_by_package.get(pid) or {}
        out.append({
            'name': item['name'],
            'title': item['title'],
            'url': dataset_url(item['name']),
            'access_tier': item['access_tier'],
            'package_type': item['package_type'],
            'package_validation_status': item['package_validation_status'],
            'resources': item['resources'],
            'resources_failed': item['resources_failed'],
            'allow_aggregate_use': 'true' if item['allow_aggregate_use']
            else 'false',
            'warehouse_status': load.get('status') or (
                'not_loaded' if warehouse.get('available') else ''),
            'warehouse_loaded_at': load.get('current_loaded_at') or '',
            'warehouse_rows': sum(v for k, v in rows.items()
                                  if k != 'unvalidated_files'),
            'unresolved_facility_keys': unresolved.get(pid, 0),
            'page_views_total': (views.get(pid) or {}).get('total', 0),
            'page_views_30d': (views.get(pid) or {}).get('last_30_days', 0),
            'metadata_modified': item['metadata_modified'] or '',
        })
    return out


def to_csv(rows: Iterable[Dict[str, Any]]) -> str:
    """CSV text with a header, safe to open in a spreadsheet.

    Cells starting with ``= + - @`` (or a tab / carriage return) are
    prefixed with an apostrophe, so a dataset title can never run as a
    formula (CSV injection).
    """
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=CSV_COLUMNS,
                            extrasaction='ignore', lineterminator='\r\n')
    writer.writeheader()
    for row in rows:
        writer.writerow({k: _safe_cell(row.get(k)) for k in CSV_COLUMNS})
    return buffer.getvalue()


def _safe_cell(value: Any) -> Any:
    if value is None:
        return ''
    if isinstance(value, str) and value[:1] in ('=', '+', '-', '@', '\t',
                                                '\r'):
        return "'" + value
    return value
