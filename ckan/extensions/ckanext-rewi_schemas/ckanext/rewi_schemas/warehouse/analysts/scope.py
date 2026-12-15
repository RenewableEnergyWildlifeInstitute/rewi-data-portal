# encoding: utf-8
"""The scope of a Warehouse grant (client decision 8, 2026-12-15).

A scope is a JSON object stored on the grant (``rewi_warehouse_grant.scope``)
and, for a login, in ``catalog.ext_grant_scope``:

====================  ======================================================
``package_types``     package types (``camtrap_dp_1_0_2``, ...)
``org_ids``           owning organizations (ids)
``state_fips``        two-digit state FIPS codes (``catalog.package.state_fips``)
``taxa``              scientific names, at package level
                      (``catalog.package.taxa``), case-insensitive
``year_from``         first year of the temporal coverage (integer)
``year_to``           last year (integer)
====================  ======================================================

An empty list or a missing key means "all". Whatever the scope, only
contributed, not embargoed datasets with a current load are included
(``catalog.ext_package_ids_for``, migration wh0007). CKAN-free.
"""
import datetime
import re
from typing import Any, Dict, Iterable, List, Optional

KEYS = ('package_types', 'org_ids', 'state_fips', 'taxa', 'year_from',
        'year_to')
_TYPE = re.compile(r'^[a-z][a-z0-9_]{0,99}$')
_UUID = re.compile(r'^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-'
                   r'[0-9a-f]{12}$')
_FIPS = re.compile(r'^[0-9]{2}$')
MIN_YEAR, MAX_YEAR = 1900, 2200


class ScopeError(ValueError):
    def __init__(self, field: str, message: str):
        super().__init__(message)
        self.field = field


def _list(value: Any) -> List[str]:
    if value in (None, ''):
        return []
    if isinstance(value, str):
        value = re.split(r'[\n,;]+', value)
    return [str(v).strip() for v in value if str(v).strip()]


def _year(value: Any, field: str) -> Optional[int]:
    if value in (None, ''):
        return None
    try:
        year = int(value)
    except (TypeError, ValueError):
        raise ScopeError(field, 'A year must be a whole number.') from None
    if not MIN_YEAR <= year <= MAX_YEAR:
        raise ScopeError(field, 'A year must be between {} and {}.'.format(
            MIN_YEAR, MAX_YEAR))
    return year


def normalise(data: Dict[str, Any],
              known_types: Optional[Iterable[str]] = None) -> Dict[str, Any]:
    """A clean scope from form or API input (raises ScopeError)."""
    data = data or {}
    types = sorted(set(_list(data.get('package_types'))))
    for value in types:
        if not _TYPE.match(value) or (known_types is not None
                                      and value not in set(known_types)):
            raise ScopeError('package_types',
                             'Unknown package type: {}'.format(value))
    orgs = sorted(set(v.lower() for v in _list(data.get('org_ids'))))
    for value in orgs:
        if not _UUID.match(value):
            raise ScopeError('org_ids', 'Not an organization id: {}'.format(
                value))
    states = sorted(set(v.zfill(2) for v in _list(data.get('state_fips'))))
    for value in states:
        if not _FIPS.match(value):
            raise ScopeError('state_fips', 'Not a state FIPS code: {}'.format(
                value))
    taxa = []
    for value in _list(data.get('taxa')):
        name = ' '.join(value.split())
        if len(name) > 200:
            raise ScopeError('taxa', 'A species name is too long.')
        if name.lower() not in {t.lower() for t in taxa}:
            taxa.append(name)
    year_from = _year(data.get('year_from'), 'year_from')
    year_to = _year(data.get('year_to'), 'year_to')
    if year_from and year_to and year_from > year_to:
        raise ScopeError('year_to', 'The last year is before the first.')
    return {'package_types': types, 'org_ids': orgs, 'state_fips': states,
            'taxa': taxa, 'year_from': year_from, 'year_to': year_to}


def is_everything(scope: Dict[str, Any]) -> bool:
    return not any((scope or {}).get(k) for k in KEYS)


def describe(scope: Dict[str, Any], org_names: Optional[Dict[str, str]] = None,
             state_names: Optional[Dict[str, str]] = None) -> List[str]:
    """Plain-English lines, e.g. ``['Organizations: Alpha', 'Years: 2020
    to 2023']``; ``['All contributed data']`` for an empty scope."""
    scope = scope or {}
    if is_everything(scope):
        return ['All contributed data']
    lines = []
    if scope.get('package_types'):
        lines.append('Data types: ' + ', '.join(scope['package_types']))
    if scope.get('org_ids'):
        names = org_names or {}
        lines.append('Organizations: ' + ', '.join(
            names.get(o, o) for o in scope['org_ids']))
    if scope.get('state_fips'):
        names = state_names or {}
        lines.append('States: ' + ', '.join(
            names.get(s, s) for s in scope['state_fips']))
    if scope.get('taxa'):
        lines.append('Species: ' + ', '.join(scope['taxa']))
    if scope.get('year_from') or scope.get('year_to'):
        lines.append('Years: {} to {}'.format(
            scope.get('year_from') or 'any', scope.get('year_to') or 'any'))
    return lines


def state_names() -> Dict[str, str]:
    """FIPS code -> state name (component dcat's table)."""
    try:
        from ckanext.rewi_schemas.dcat.derive import BY_FIPS
    except ImportError:
        return {}
    return {fips: state.name for fips, state in BY_FIPS.items()}


def as_utc_date(value: datetime.datetime) -> str:
    return value.astimezone(datetime.timezone.utc).strftime('%Y-%m-%d')
