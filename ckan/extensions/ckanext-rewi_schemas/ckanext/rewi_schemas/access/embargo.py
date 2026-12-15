# encoding: utf-8
"""Embargo dates (architecture.md 6.7; client decision 2026-12-14).

A dataset is **under embargo** while today's UTC date is before
``rewi_embargo_until``: the embargo ends at 00:00 UTC on that date. Until
then the "any logged-in user" rule of Public is suspended (policy.py) and
the data are not loaded into the Evidence Warehouse
(warehouse/eligibility.py, which reads the same functions). Org members,
sysadmins, grantees and project members keep their downloads.

Pure functions (no CKAN, no database), so the download rule, the
validator, the Warehouse and the nightly ``lift-embargoes`` agree.
"""
import datetime
from typing import Any, Optional

UNTIL_FIELD = 'rewi_embargo_until'
REASON_FIELD = 'rewi_embargo_reason'

#: Audit actions (access/audit.py, governance.py).
SET = 'dataset.embargo_set'
EXTEND = 'dataset.embargo_extend'
SHORTEN = 'dataset.embargo_shorten'
LIFT = 'dataset.embargo_lift'
ENDED = 'dataset.embargo_ended'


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


def until_of_dict(pkg_dict: Any) -> Optional[str]:
    """``rewi_embargo_until`` of a package dict: a top-level field
    (scheming) or an ``extras`` entry (plain ``package_dictize``)."""
    if not isinstance(pkg_dict, dict):
        return None
    value = pkg_dict.get(UNTIL_FIELD)
    if value in (None, '') and isinstance(pkg_dict.get('extras'), list):
        value = next((e.get('value') for e in pkg_dict['extras']
                      if isinstance(e, dict)
                      and e.get('key') == UNTIL_FIELD), None)
    return value or None


def dict_embargoed(pkg_dict: Any,
                   today: Optional[datetime.date] = None) -> bool:
    return is_embargoed(until_of_dict(pkg_dict), today)


def change_action(old: Any, new: Any,
                  today: Optional[datetime.date] = None) -> Optional[str]:
    """The audit action for a change of ``rewi_embargo_until`` from
    ``old`` to ``new``: set, extend, shorten or lift; None when nothing
    changed that matters. A date that has passed is no embargo: replacing
    it sets a new one, and clearing it lifts nothing (the nightly
    ``lift-embargoes`` already recorded the end)."""
    old_date, new_date = as_date(old), as_date(new)
    if old_date == new_date:
        return None
    old_active = is_embargoed(old_date, today)
    if new_date is None:
        return LIFT if old_active else None
    if not old_active:
        return SET
    return EXTEND if new_date > old_date else SHORTEN
