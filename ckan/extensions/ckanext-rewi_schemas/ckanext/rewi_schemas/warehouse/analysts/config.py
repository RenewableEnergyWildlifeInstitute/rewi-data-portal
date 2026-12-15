# encoding: utf-8
"""``rewi.warehouse_access.*``: outside analysts' Warehouse access
(declared in warehouse/plugin.py)."""
import os
from typing import Any

PREFIX = 'rewi.warehouse_access.'

DEFAULTS = {
    # Grants last at most 12 months; renewal is a new request (decision 3).
    PREFIX + 'max_days': 365,
    # Undecided requests expire (ckan rewi-access expire).
    PREFIX + 'request_expiry_days': 60,
    # The one-time password link.
    PREFIX + 'link_days': 7,
    # Analysts are warned this many days before their access ends.
    PREFIX + 'reminder_days': 14,
    # Largest extract, in MB of CSV (decision 9).
    PREFIX + 'extract_max_mb': 200,
    # Where extracts are kept; default <ckan.storage_path>/warehouse_extracts.
    PREFIX + 'extract_path': '',
    # The version of docs/access-terms/warehouse.md a requester accepts.
    PREFIX + 'terms_version': '2026-12-15',
    # Shown to analysts on how to connect (host and port through the SSH
    # tunnel, database name).
    PREFIX + 'database_name': 'rewi_evidence',
}


def _get(key: str) -> Any:
    from ckan.plugins import toolkit
    value = toolkit.config.get(key)
    return DEFAULTS[key] if value in (None, '') else value


def _int(key: str) -> int:
    try:
        return int(_get(key))
    except (TypeError, ValueError):
        return int(DEFAULTS[key])


def max_days() -> int:
    return max(1, min(_int(PREFIX + 'max_days'), 366))


def request_expiry_days() -> int:
    return _int(PREFIX + 'request_expiry_days')


def link_days() -> int:
    return _int(PREFIX + 'link_days')


def reminder_days() -> int:
    return _int(PREFIX + 'reminder_days')


def extract_max_bytes() -> int:
    return _int(PREFIX + 'extract_max_mb') * 1024 * 1024


def terms_version() -> str:
    return str(_get(PREFIX + 'terms_version'))


def database_name() -> str:
    return str(_get(PREFIX + 'database_name'))


def extract_dir() -> str:
    from ckan.plugins import toolkit
    path = _get(PREFIX + 'extract_path')
    if not path:
        path = os.path.join(toolkit.config.get('ckan.storage_path') or
                            '/var/lib/ckan', 'warehouse_extracts')
    return path
