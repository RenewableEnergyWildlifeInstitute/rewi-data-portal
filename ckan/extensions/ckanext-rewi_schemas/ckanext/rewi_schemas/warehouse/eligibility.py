# encoding: utf-8
"""Which datasets the Evidence Warehouse may hold (architecture.md 5.2-5.3,
6.7; client decisions 2026-12-14).

A dataset is **loadable** (may be promoted) when it is

- contributed: ``rewi_allow_aggregate_use``, forced for Public data and
  facility registers (``access.config.aggregate_use_for``);
- not under embargo: embargoed while today's UTC date is before
  ``rewi_embargo_until`` (released at 00:00 UTC on the date);
- valid: its latest package validation succeeded.

A dataset that is already loaded **keeps** its load while it is contributed
and not under embargo. Validity is not required for that: a failed
re-validation leaves the last good load current (architecture.md 5.2,
step 5). Losing contribution or going under embargo withdraws the rows.

Pure functions only (no CKAN, no database), so every caller agrees: the
plugin's ``after_package_validation``, ``jobs.promote_package``, the
catalog mirror and the nightly reconcile, ``jobs.rebuild``, and the loader's
final re-check (``loader.recheck``, against the same rules in SQL:
``catalog.loadable`` / ``catalog.is_embargoed``, migration wh0004).
"""
import datetime
from dataclasses import dataclass
from typing import Any, Dict, Optional

from ckanext.rewi_schemas.access import config as access_config

EMBARGO_FIELD = 'rewi_embargo_until'
VALIDATION_FIELD = 'rewi_package_validation_status'
SUCCESS = 'success'

#: Reasons a dataset is not loadable, in the order they are reported.
NOT_ACTIVE = 'not_active'
NOT_CONTRIBUTED = 'not_contributed'
EMBARGOED = 'embargoed'
NOT_VALID = 'not_valid'

REASON_TEXT = {
    NOT_ACTIVE: 'the dataset is deleted or not a dataset',
    NOT_CONTRIBUTED: 'the dataset is not contributed to the Evidence '
                     'Warehouse',
    EMBARGOED: 'the dataset is under embargo',
    NOT_VALID: 'the latest package validation did not succeed',
}


def today_utc() -> datetime.date:
    return datetime.datetime.now(datetime.timezone.utc).date()


def as_date(value: Any) -> Optional[datetime.date]:
    """A date from a date, a datetime or an ISO string; None otherwise."""
    if value in (None, ''):
        return None
    if isinstance(value, datetime.datetime):
        return value.date()
    if isinstance(value, datetime.date):
        return value
    try:
        return datetime.date.fromisoformat(str(value).strip()[:10])
    except ValueError:
        return None


def is_embargoed(embargo_until: Any,
                 today: Optional[datetime.date] = None) -> bool:
    until = as_date(embargo_until)
    return until is not None and (today or today_utc()) < until


@dataclass(frozen=True)
class Eligibility:
    contributed: bool
    embargoed: bool
    valid: bool
    active: bool = True

    @property
    def loadable(self) -> bool:
        """May be promoted."""
        return self.reason is None

    @property
    def keeps_load(self) -> bool:
        """May keep a current load (validity not required)."""
        return self.active and self.contributed and not self.embargoed

    @property
    def reason(self) -> Optional[str]:
        """Why the dataset is not loadable; None when it is."""
        if not self.active:
            return NOT_ACTIVE
        if not self.contributed:
            return NOT_CONTRIBUTED
        if self.embargoed:
            return EMBARGOED
        if not self.valid:
            return NOT_VALID
        return None

    @property
    def withdraw_reason(self) -> Optional[str]:
        """Why a current load must go; None when it may stay."""
        if not self.active:
            return NOT_ACTIVE
        if not self.contributed:
            return NOT_CONTRIBUTED
        if self.embargoed:
            return EMBARGOED
        return None


def evaluate(contributed: Any, embargo_until: Any, validation_status: Any,
             active: bool = True,
             today: Optional[datetime.date] = None) -> Eligibility:
    return Eligibility(contributed=bool(contributed),
                       embargoed=is_embargoed(embargo_until, today),
                       valid=validation_status == SUCCESS, active=active)


def loadable(contributed: Any, embargo_until: Any, validation_status: Any,
             today: Optional[datetime.date] = None) -> bool:
    return evaluate(contributed, embargo_until, validation_status,
                    today=today).loadable


def contributed(pkg: Dict[str, Any]) -> bool:
    """The effective contribution of a ``package_show`` dict (the forced
    rule included, so records saved before it count correctly)."""
    from ckanext.rewi_schemas.warehouse.catalog import as_bool
    return access_config.aggregate_use_for(
        pkg.get('rewi_access_tier'), as_bool(pkg.get(
            access_config.AGGREGATE_FIELD)), pkg.get('rewi_package_type'))


def for_package(pkg: Dict[str, Any], validation_status: Any = None,
                today: Optional[datetime.date] = None) -> Eligibility:
    """Eligibility of a ``package_show`` dict. ``validation_status``
    overrides the dataset's ``rewi_package_validation_status`` (the
    validation job knows its verdict before the field is written)."""
    status = validation_status if validation_status is not None else \
        pkg.get(VALIDATION_FIELD)
    active = (pkg.get('state') or 'active') == 'active' and \
        (pkg.get('type') or 'dataset') == 'dataset'
    return evaluate(contributed(pkg), pkg.get(EMBARGO_FIELD), status,
                    active=active, today=today)


def for_catalog_row(row: Dict[str, Any],
                    today: Optional[datetime.date] = None) -> Eligibility:
    """Eligibility of a ``catalog.package`` row (mapping)."""
    active = (row.get('state') or 'active') == 'active' and \
        (row.get('type') or 'dataset') == 'dataset'
    return evaluate(row.get('allow_aggregate_use'), row.get('embargo_until'),
                    row.get('validation_status'), active=active, today=today)
