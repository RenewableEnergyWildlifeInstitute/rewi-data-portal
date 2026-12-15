# encoding: utf-8
"""Template helpers of the rewi_insights plugin.

- ``h.rewi_public_stats()``: the headline numbers (``rewi_stats_public``,
  Redis-cached), used by component theme's home-page stat cards and the
  /insights page;
- ``h.rewi_insight_list()``: the insight pages for the header's Explore menu
  (component theme) in the IRewiInsight shape ``{slug, title, blueprint,
  access, icon, description}``: this plugin's pages plus those of any other
  plugin implementing IRewiInsight;
- ``h.rewi_insights_number(value)``: thousands separators for the pages;
- ``h.rewi_insights_label(key)`` / ``h.rewi_insights_labels()``: humane
  labels for type, technology, tier and status keys (the latter for the
  pages' JavaScript).
"""
import logging
from typing import Any, Dict, List

from ckan.plugins import toolkit

log = logging.getLogger(__name__)

#: This plugin's insight pages (architecture.md 10.3-10.4).
INSIGHT_PAGES = (
    {'slug': 'insights', 'title': 'Portal statistics',
     'blueprint': 'rewi_insights.index', 'access': 'public',
     'icon': 'chart-column',
     'description': 'How much data the portal holds: datasets by access '
                    'tier and type, projects, papers, species and survey '
                    'effort.'},
    {'slug': 'coverage', 'title': 'US data coverage',
     'blueprint': 'rewi_insights.coverage', 'access': 'public',
     'icon': 'map',
     'description': 'Where in the United States the portal has data, by '
                    'state and on a 50 km grid, by technology and year.'},
    {'slug': 'explore', 'title': 'Explore by state and species',
     'blueprint': 'rewi_insights.explore', 'access': 'logged_in',
     'icon': 'table',
     'description': 'Studies, owners and survey effort per state and the '
                    'species detected per region, where at least 5 studies '
                    'from 3 owners contribute.'},
)

#: Labels for keys the marts use as filter values.
LABELS = {
    'all': 'All',
    'unknown': 'Not specified',
    'mixed': 'Several technologies',
    'solar_pv': 'Solar PV',
    'wind_onshore': 'Onshore wind',
    'wind_offshore': 'Offshore wind',
    'storage': 'Energy storage',
    'transmission': 'Transmission',
    'reference_site': 'Reference site',
    'other': 'Other',
    'public': 'Public',
    'meta_only': 'Restricted Access',
    'private': 'Private',
    'unvalidated': 'Unvalidated',
    'camtrap_dp_1_0_2': 'Camera trap (Camtrap DP 1.0.2)',
    'rewi_movement_v1': 'Animal movement',
    'rewi_facility_v1': 'Facility characteristics',
    'rewi_operations_v1': 'Facility operations',
    'rewi_observational_1_0_0': 'Observational surveys (REWI 1.0.0)',
    'rewi_passive_acoustic_1_0_0': 'Acoustic detector surveys (REWI 1.0.0)',
    'rewi_camera_trap_1_0_0': 'Camera trap surveys (REWI 1.0.0)',
    'success': 'Valid',
    'failure': 'Failed validation',
    'pending': 'Validation pending',
    'error': 'Validation error',
    'none': 'Not validated',
    'succeeded': 'Loaded',
    'failed': 'Load failed',
    'running': 'Loading',
    'superseded': 'Superseded',
    'retracted': 'Retracted',
    'withdrawn': 'Withdrawn',
    'refused': 'Not loaded (not eligible)',
    'not_loaded': 'Not loaded',
    'not_contributed': 'Not contributed',
    'embargoed': 'Under embargo',
    'loaded': 'In the Warehouse',
    'not_contributed_valid': 'Valid, not contributed',
    'not_contributed_other': 'Not contributed',
    'waiting': 'Contributed, waiting',
    'not_warehoused': 'Not a data package',
    'validation_failed': 'Validation failed',
    'validation_pending': 'Validation pending',
    'loading': 'Loading',
    'load_failed': 'Load failed',
    'queued': 'Waiting to be loaded',
    'state': 'State',
    'bcr': 'Bird Conservation Region',
}


def rewi_public_stats() -> Dict[str, Any]:
    """The public statistics; ``{}`` if they cannot be read at all."""
    try:
        # The same numbers for everyone, so no user is passed (CKAN fills
        # it in from the request when there is one).
        return toolkit.get_action('rewi_stats_public')({}, {})
    except Exception:  # noqa: BLE001 - the home page must render anyway
        log.exception('rewi_stats_public failed')
        return {}



def _providers():
    try:
        from ckanext.rewi_schemas.apps.interfaces import IRewiInsight
    except ImportError:
        return None
    from ckan import plugins
    return list(plugins.PluginImplementations(IRewiInsight))


def rewi_insight_list() -> List[Dict[str, Any]]:
    """Insight pages of every IRewiInsight plugin (this one first), else
    this plugin's own; duplicate slugs keep the first."""
    entries: List[Dict[str, Any]] = []
    providers = _providers()
    if providers is None:
        entries = [dict(e) for e in INSIGHT_PAGES]
    else:
        ordered = sorted(providers,
                         key=lambda p: getattr(p, 'name', '') !=
                         'rewi_insights')
        for plugin in ordered:
            try:
                entries.extend(dict(e) for e in plugin.rewi_insights() or []
                               if isinstance(e, dict))
            except Exception:  # noqa: BLE001 - one plugin must not hide all
                log.exception('IRewiInsight plugin %r failed', plugin)
        if not entries:
            entries = [dict(e) for e in INSIGHT_PAGES]
    seen = set()
    out = []
    for entry in entries:
        slug = entry.get('slug')
        if not slug or slug in seen:
            continue
        seen.add(slug)
        out.append(entry)
    return out


def rewi_insights_number(value: Any, digits: int = 0) -> str:
    """``12,345`` (or ``12,345.6``); '—' for missing values."""
    if value is None or value == '':
        return '—'
    try:
        number = float(value)
    except (TypeError, ValueError):
        return str(value)
    if digits <= 0 or number.is_integer():
        return '{:,}'.format(int(round(number)))
    return '{:,.{}f}'.format(number, digits)


def rewi_insights_label(key: Any) -> str:
    """A label for a mart key (technology, tier, package type, status)."""
    if key is None or key == '':
        return LABELS['unknown']
    key = str(key)
    if key in LABELS:
        return toolkit._(LABELS[key])
    return key.replace('_', ' ').capitalize()


def rewi_insights_counts(counts: Any) -> List[Dict[str, Any]]:
    """``{key: n}`` as rows ``{key, label, value}``, largest first (the
    order of a ranked bar chart and its table)."""
    if not isinstance(counts, dict):
        return []
    rows = []
    for key, value in counts.items():
        try:
            number = float(value)
        except (TypeError, ValueError):
            continue
        rows.append({'key': key, 'label': rewi_insights_label(key),
                     'value': int(number) if number.is_integer() else number})
    return sorted(rows, key=lambda r: (-r['value'], r['label']))


#: Fixed series order of the monthly charts (the categorical slots follow
#: the entity, never its rank).
SERIES_ORDER = ('public', 'meta_only', 'private')


def rewi_insights_monthly(rows: Any, series_key: Any = 'tier',
                          value_key: str = 'n') -> Dict[str, Any]:
    """Monthly rows (``{month, <series_key>, n}``) for a stacked column
    chart: ``{values: [{month, series, n}], series: [labels in fixed
    order]}``. Without ``series_key`` everything is one series."""
    values = []
    keys = set()
    for row in rows or []:
        if not isinstance(row, dict) or not row.get('month'):
            continue
        key = row.get(series_key) if series_key else 'total'
        keys.add(key)
        values.append({'month': str(row['month'])[:7],
                       'series': rewi_insights_label(key)
                       if series_key else toolkit._('Total'),
                       'n': row.get(value_key) or 0})
    ordered = [k for k in SERIES_ORDER if k in keys] + sorted(
        (k for k in keys if k not in SERIES_ORDER), key=str)
    series = [rewi_insights_label(k) if series_key else toolkit._('Total')
              for k in ordered]
    return {'values': sorted(values, key=lambda v: v['month']),
            'series': series}


def rewi_insights_labels() -> Dict[str, str]:
    """Every label, translated, for the pages' JavaScript."""
    return {key: toolkit._(text) for key, text in LABELS.items()}


def get_helpers() -> Dict[str, Any]:
    return {
        'rewi_public_stats': rewi_public_stats,
        'rewi_insight_list': rewi_insight_list,
        'rewi_insights_number': rewi_insights_number,
        'rewi_insights_label': rewi_insights_label,
        'rewi_insights_labels': rewi_insights_labels,
        'rewi_insights_counts': rewi_insights_counts,
        'rewi_insights_monthly': rewi_insights_monthly,
    }
