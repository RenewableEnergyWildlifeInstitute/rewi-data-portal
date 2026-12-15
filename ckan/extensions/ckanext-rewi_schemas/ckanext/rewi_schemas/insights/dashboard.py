# encoding: utf-8
"""The organization dashboard (R23; architecture.md 10.3).

What an organization sees about its contributions and how often they are
used, assembled from:

- **CKAN search** (as the caller, so component access's redaction applies):
  datasets by tier, package type, package validation and resource
  validation, the failing ones with links to their reports;
- **Evidence Warehouse contribution** (:func:`contribution_panel`, the
  search above joined to the Warehouse's load status): what is in the
  Warehouse, valid datasets not contributed (with a Contribute button for
  Administrators, Data Managers and sysadmins, :func:`contribute`),
  contributed datasets still waiting and why, and embargoes;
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
from ckanext.rewi_schemas.warehouse import eligibility

log = logging.getLogger(__name__)

TIER_FIELD = 'rewi_access_tier'
TYPE_FIELD = 'rewi_package_type'
PACKAGE_STATUS_FIELD = 'rewi_package_validation_status'
AGGREGATE_FIELD = 'rewi_allow_aggregate_use'
EMBARGO_FIELD = 'rewi_embargo_until'
EMBARGO_REASON_FIELD = 'rewi_embargo_reason'
HARVEST_FIELD = 'rewi_harvest_source'
VALIDATED_AT_FIELD = 'rewi_package_validated_at'
FACETS = (TIER_FIELD, TYPE_FIELD, PACKAGE_STATUS_FIELD)
RECENT_ACTIVITY = 10
TOP_PAGES = 10
UNRESOLVED_SHOWN = 100

#: Columns of the CSV export, one row per dataset.
CSV_COLUMNS = (
    'name', 'title', 'url', 'access_tier', 'package_type',
    'package_validation_status', 'resources', 'resources_failed',
    'allow_aggregate_use', 'contributed', 'embargo_until',
    'warehouse_state', 'warehouse_status', 'warehouse_loaded_at',
    'warehouse_rows', 'unresolved_facility_keys', 'page_views_total',
    'page_views_30d', 'metadata_modified',
)


def _iso(value: Any) -> Optional[str]:
    day = eligibility.as_date(value)
    return day.isoformat() if day else None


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
    return {
        'count': count,
        'truncated': count > len(datasets),
        'by_tier': _facet_counts(result, TIER_FIELD) or dict(tiers),
        'by_type': _facet_counts(result, TYPE_FIELD) or dict(types),
        'by_package_validation': _facet_counts(result, PACKAGE_STATUS_FIELD)
        or dict(statuses),
        'by_resource_validation': dict(resource_status),
        'failing': failing,
        'items': [{'id': d.get('id'), 'name': d.get('name'),
                   'title': d.get('title') or d.get('name'),
                   'access_tier': d.get(TIER_FIELD),
                   'package_type': d.get(TYPE_FIELD),
                   'package_validation_status': d.get(PACKAGE_STATUS_FIELD),
                   # The effective contribution, the forced rule included
                   # (warehouse/eligibility.py).
                   'allow_aggregate_use': eligibility.contributed(d),
                   'embargo_until': _iso(d.get(EMBARGO_FIELD)),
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


# -- Evidence Warehouse contribution ----------------------------------------------

#: Roles that may contribute from the dashboard (Administrators, Data
#: Managers, sysadmins). Viewers see the panel read-only.
CONTRIBUTOR_ROLES = ('admin', 'editor', 'sysadmin')
#: Most datasets one "Contribute selected" may change.
CONTRIBUTE_CAP = 25
#: Where a contribution change came from, in its audit detail (shown as
#: "from the dashboard" on the Governance tab).
AUDIT_VIA = 'org_dashboard'

#: States of :func:`contribution_state`.
LOADED = 'loaded'
NOT_CONTRIBUTED_VALID = 'not_contributed_valid'
NOT_CONTRIBUTED_OTHER = 'not_contributed_other'
WAITING = 'waiting'
#: Unvalidated files and harvested records: never loaded, whatever the
#: contribution says.
NOT_WAREHOUSED = 'not_warehoused'
#: Why a contributed dataset is not in the Warehouse yet, in the order
#: they are checked.
WAIT_EMBARGOED = 'embargoed'
WAIT_VALIDATION_FAILED = 'validation_failed'
WAIT_VALIDATION_PENDING = 'validation_pending'
WAIT_LOADING = 'loading'
WAIT_LOAD_FAILED = 'load_failed'
WAIT_QUEUED = 'queued'
FAILED_VALIDATION = ('failure', 'error')


def contribution_state(pkg: Dict[str, Any],
                       load_row: Optional[Dict[str, Any]] = None,
                       today: Optional[datetime.date] = None
                       ) -> Dict[str, Optional[str]]:
    """Where a dataset stands with the Evidence Warehouse:
    ``{'state': ..., 'reason': ...}``.

    :param pkg: a ``package_search`` / ``package_show`` dict
    :param load_row: its ``mart.org_load_status`` row, if any
    :param today: the UTC date (the embargo ends at 00:00 UTC on its date,
        so ``today == embargo_until`` is no longer embargoed)

    States: ``loaded`` (a current load the dataset may keep),
    ``not_contributed_valid`` (validated, not harvested, not contributed:
    the Contribute button), ``not_contributed_other``, ``not_warehoused``
    (unvalidated files and harvested records) and ``waiting`` with a reason:
    embargoed, validation_failed, validation_pending, loading, load_failed
    or queued.
    """
    load_row = load_row or {}
    harvested = bool(pkg.get(HARVEST_FIELD))
    if harvested or pkg.get(TYPE_FIELD) == 'unvalidated':
        return {'state': NOT_WAREHOUSED, 'reason': None}
    found = eligibility.for_package(pkg, today=today)
    if not found.contributed:
        return {'state': NOT_CONTRIBUTED_VALID if found.valid
                else NOT_CONTRIBUTED_OTHER, 'reason': None}
    if load_row.get('current_load_id') and found.keeps_load:
        return {'state': LOADED, 'reason': None}
    if found.embargoed:
        reason = WAIT_EMBARGOED
    elif pkg.get(PACKAGE_STATUS_FIELD) in FAILED_VALIDATION:
        reason = WAIT_VALIDATION_FAILED
    elif not found.valid:
        reason = WAIT_VALIDATION_PENDING
    elif load_row.get('status') == 'running':
        reason = WAIT_LOADING
    elif load_row.get('status') in ('failed', 'refused'):
        reason = WAIT_LOAD_FAILED
    else:
        reason = WAIT_QUEUED
    return {'state': WAITING, 'reason': reason}


def warehouse_state(state: Dict[str, Optional[str]]) -> str:
    """One word for the CSV: the waiting reason, else the state
    (``not_contributed`` for both kinds)."""
    if state['state'] == WAITING:
        return state['reason'] or WAITING
    if state['state'] in (NOT_CONTRIBUTED_VALID, NOT_CONTRIBUTED_OTHER):
        return 'not_contributed'
    return state['state']


def _row(pkg: Dict[str, Any]) -> Dict[str, Any]:
    return {'id': pkg.get('id'), 'name': pkg.get('name'),
            'title': pkg.get('title') or pkg.get('name'),
            'access_tier': pkg.get(TIER_FIELD)}


def _today(today: Optional[datetime.date]) -> datetime.date:
    return today or eligibility.today_utc()


def _exact_counts(context: Dict[str, Any], org_id: str,
                  today: datetime.date) -> Optional[Dict[str, int]]:
    """Exact counts by search, for an organization with more datasets than
    the dashboard lists (CKAN's package_search has no ``facet.query``, so
    one ``rows=0`` search each). Only run when the list is truncated."""
    contributed = ('(rewi_allow_aggregate_use:true OR rewi_access_tier:public'
                   ' OR rewi_package_type:rewi_facility_v1)')
    warehoused = ('-rewi_package_type:unvalidated '
                  '-rewi_harvest_source:[* TO *]')
    queries_ = {
        NOT_CONTRIBUTED_VALID: '-{} +rewi_package_validation_status:success '
                               '{}'.format(contributed, warehoused),
        'contributed': '+{} {}'.format(contributed, warehoused),
        'embargoed': '+rewi_embargo_until:{{"{}" TO *]'.format(
            today.isoformat()),
    }
    out = {}
    try:
        for key, fq in queries_.items():
            out[key] = int(toolkit.get_action('package_search')(
                _fresh(context), {
                    'fq': '+owner_org:"{}" +dataset_type:dataset {}'.format(
                        org_id, fq),
                    'include_private': True, 'include_drafts': False,
                    'rows': 0})['count'])
    except Exception:  # noqa: BLE001 - fall back to the listed datasets
        log.warning('Dashboard contribution counts failed', exc_info=True)
        return None
    return out


def contribution_panel(context: Dict[str, Any], org_id: str,
                       search: Dict[str, Any], datasets: Dict[str, Any],
                       warehouse: Dict[str, Any], role: Optional[str],
                       today: Optional[datetime.date] = None
                       ) -> Dict[str, Any]:
    """The "Evidence Warehouse contribution" panel, from the dashboard's
    search (the datasets the caller sees) and the cached Warehouse load
    status. Also sets ``warehouse_state`` on ``datasets['items']``.

    The lists cover the datasets the dashboard lists; the four counts are
    exact (from the same search, or :func:`_exact_counts` when the list is
    truncated; ``exact`` is False if those failed).
    """
    today = _today(today)
    from ckanext.rewi_schemas.access import config as access_cfg
    reminder_days = access_cfg.embargo_reminder_days()
    available = bool(warehouse.get('available'))
    loads = {str(r.get('package_id')): r for r in warehouse.get('loads', [])}
    states = {}
    not_contributed: List[Dict[str, Any]] = []
    waiting: List[Dict[str, Any]] = []
    embargoes: List[Dict[str, Any]] = []
    for pkg in search.get('results') or []:
        state = contribution_state(pkg, loads.get(str(pkg.get('id'))), today)
        states[pkg.get('id')] = state
        if state['state'] == NOT_CONTRIBUTED_VALID:
            not_contributed.append(dict(
                _row(pkg), validated_at=_iso(pkg.get(VALIDATED_AT_FIELD))))
        elif state['state'] == WAITING:
            waiting.append(dict(_row(pkg), reason=state['reason']))
        if eligibility.is_embargoed(pkg.get(EMBARGO_FIELD), today):
            until = eligibility.as_date(pkg.get(EMBARGO_FIELD))
            days_left = (until - today).days
            found = eligibility.for_package(pkg, today=until)
            embargoes.append(dict(
                _row(pkg), until=until.isoformat(), days_left=days_left,
                ending_soon=days_left <= reminder_days,
                reason=(pkg.get(EMBARGO_REASON_FIELD) or '').strip() or None,
                # Loaded when the embargo ends, if nothing else changes.
                will_load=state['state'] != NOT_WAREHOUSED
                and found.loadable))
    for item in datasets.get('items', []):
        state = states.get(item['id'])
        if state is not None:
            item['warehouse_state'] = warehouse_state(state)
    embargoes.sort(key=lambda e: e['until'])
    truncated = bool(datasets.get('truncated'))
    loaded_rows = [r for r in warehouse.get('loads', [])
                   if r.get('in_warehouse', bool(r.get('current_load_id')))]
    if truncated:
        # Every member sees all the organization's datasets.
        loaded = len(loaded_rows) if available else None
    else:
        loaded = sum(1 for st in states.values()
                     if st['state'] == LOADED) if available else None
    counts = {'loaded': loaded,
              'not_contributed_valid': len(not_contributed),
              'waiting': len(waiting) if available else None,
              'embargoed': len(embargoes)}
    exact = True
    if truncated:
        extra = _exact_counts(context, org_id, today)
        if extra is None:
            exact = False
        else:
            counts['not_contributed_valid'] = extra[NOT_CONTRIBUTED_VALID]
            counts['embargoed'] = extra['embargoed']
            if loaded is not None:
                counts['waiting'] = max(extra['contributed'] - loaded, 0)
    if not available:
        # Without the load status, "waiting" cannot be told from "loaded".
        waiting = [w for w in waiting if w['reason'] in (
            WAIT_EMBARGOED, WAIT_VALIDATION_FAILED, WAIT_VALIDATION_PENDING)]
    return {
        'counts': counts,
        'exact': exact,
        'lists_truncated': truncated,
        'warehouse_available': available,
        'not_contributed': not_contributed,
        'waiting': waiting,
        'embargoes': embargoes,
        'can_contribute': role in CONTRIBUTOR_ROLES,
        'cap': CONTRIBUTE_CAP,
        'reminder_days': reminder_days,
        'today': today.isoformat(),
    }


def contribute(context: Dict[str, Any], org_id: str,
               package_ids: Iterable[str]) -> List[Dict[str, Any]]:
    """Contribute datasets of ``org_id`` to the Evidence Warehouse, as the
    caller (the dashboard's Contribute buttons, after the consent dialog).

    Each dataset is changed with ``package_patch`` as the user, so the
    normal permission check and validation run; the consent goes with it
    (access/consent.py) and the audit row says ``via: org_dashboard``.
    Loading follows through the save hook (warehouse/plugin.py).

    :returns: one ``{id, name, title, outcome, message}`` per id, outcome
        one of ``contributed``, ``already``, ``other_org``, ``not_found``,
        ``invalid``, ``not_authorized``, ``failed``
    """
    from ckanext.rewi_schemas.access import consent
    results = []
    for package_id in package_ids:
        out = {'id': package_id, 'name': package_id, 'title': package_id,
               'outcome': None, 'message': None}
        results.append(out)
        try:
            pkg = toolkit.get_action('package_show')(
                _fresh(context), {'id': package_id})
        except (toolkit.ObjectNotFound, toolkit.NotAuthorized):
            out['outcome'] = 'not_found'
            continue
        out.update(_row(pkg))
        if pkg.get('owner_org') != org_id or \
                (pkg.get('type') or 'dataset') != 'dataset':
            out['outcome'] = 'other_org'
            continue
        if eligibility.contributed(pkg):
            out['outcome'] = 'already'
            continue
        patch_context = _fresh(context)
        patch_context[consent.VIA_KEY] = AUDIT_VIA
        try:
            # The validation fork's chained package_patch returns None:
            # the dataset is read back below.
            toolkit.get_action('package_patch')(patch_context, {
                'id': pkg['id'], AGGREGATE_FIELD: True,
                consent.FIELD: True})
        except toolkit.NotAuthorized:
            out['outcome'] = 'not_authorized'
            continue
        except toolkit.ValidationError as exc:
            out['outcome'] = 'invalid'
            out['message'] = _error_summary(exc)
            continue
        shown = toolkit.get_action('package_show')(
            _fresh(context), {'id': pkg['id']})
        out['outcome'] = 'contributed' if eligibility.contributed(shown) \
            else 'failed'
    return results


def _error_summary(exc: Any) -> str:
    errors = getattr(exc, 'error_dict', None) or {}
    parts = []
    for field, messages in errors.items():
        if isinstance(messages, list):
            messages = '; '.join(str(m) for m in messages)
        parts.append('{}: {}'.format(field.replace('_', ' '), messages))
    return ' '.join(parts) or str(exc)


def load_display(row: Dict[str, Any],
                 today: Optional[datetime.date] = None) -> str:
    """The status a ``mart.org_load_status`` row shows on the dashboard:
    ``embargoed`` (with its date), ``withdrawn``, ``not_contributed``, the
    latest load's status, ``unvalidated`` or ``not_loaded``. Rows cached
    before the contribution columns existed fall back to the load status."""
    in_warehouse = row.get('in_warehouse', bool(row.get('current_load_id')))
    status = row.get('status')
    if not in_warehouse and eligibility.is_embargoed(
            row.get('embargo_until'), today):
        return 'embargoed'
    if status == 'withdrawn':
        return 'withdrawn'
    if row.get('contributed') is False and not in_warehouse:
        return 'not_contributed'
    if status:
        return status
    if row.get('package_type') == 'unvalidated':
        return 'unvalidated'
    return 'not_loaded'


def _label_loads(warehouse: Dict[str, Any],
                 today: Optional[datetime.date]) -> None:
    if not warehouse.get('available'):
        return
    for row in warehouse.get('loads', []):
        row['display_status'] = load_display(row, today)
    warehouse['by_status'] = dict(Counter(
        row['display_status'] for row in warehouse.get('loads', [])))


def forget_warehouse(org_id: str) -> None:
    """Drop the organization's cached Warehouse panel, so a contribution
    shows at once (other changes show within the cache's lifetime)."""
    cache.forget('rewi_org_dashboard.warehouse', {'org_id': org_id})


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

def build(context: Dict[str, Any], org: Dict[str, Any],
          today: Optional[datetime.date] = None) -> Dict[str, Any]:
    """The dashboard of ``org`` (an ``organization_show`` dict) for the
    caller in ``context``, whose membership the action has checked."""
    settings = cfg.settings()
    org_id = org['id']
    role = role_of(context, org_id)
    search = search_datasets(context, org_id, settings.dashboard_max_datasets)
    datasets = summarise_datasets(search)
    warehouse = warehouse_panel(org_id)
    _label_loads(warehouse, today)
    contribution = contribution_panel(context, org_id, search, datasets,
                                      warehouse, role, today)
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
    # Outside analysts' Warehouse access covering this organization's data
    # (every member sees it: analyst, institution, purpose, scope, dates).
    warehouse_grants = _optional_action('rewi_warehouse_grant_list', context,
                                        {'org_id': org_id,
                                         'active_only': True})
    views = page_views(ids, settings.dashboard_months)
    for item in views.get('top', []):
        item['name'] = names.get(item['package_id'])
    return {
        'organization': {'id': org_id, 'name': org.get('name'),
                         'title': org.get('title') or org.get('name')},
        'role': role,
        'datasets': datasets,
        'contribution': contribution,
        'warehouse': warehouse,
        'requests': {
            'access_pending': pending_access,
            'access_pending_count': len(pending_access)
            if pending_access is not None else None,
            'membership_pending': pending_membership,
            'membership_pending_count': len(pending_membership)
            if pending_membership is not None else None,
        },
        'grants': grants,
        'warehouse_grants': warehouse_grants,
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
            'contributed': 'true' if item['allow_aggregate_use']
            else 'false',
            'embargo_until': item.get('embargo_until') or '',
            'warehouse_state': item.get('warehouse_state') or '',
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
