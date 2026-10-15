# encoding: utf-8
"""Fingerprint of the data in a dataset (architecture.md section 5.2, step 1).

Package validation is expensive and its result feeds the Warehouse, so it
must re-run whenever the *data* changes and never because someone fixed a
typo in the description. The fingerprint is therefore a sha1 over, per active
resource, the tuple

    (resource_id, last_modified, size, validation_status,
     validation_template, url)

sorted, plus the dataset's package type. ``last_modified`` and ``size`` move
on every new upload; ``validation_status`` moves when the async resource
validation finishes, which is what re-triggers package validation after a
large upload; ``validation_template`` moves when a role changes.

``url`` is added to the architecture's five-tuple: for linked (non-upload)
resources ``last_modified`` and ``size`` are blank, so without it a changed
link would only be noticed through the pending->success status flip, which
lands back on the old fingerprint. Uploads keep their url unless re-uploaded,
so metadata-only edits still leave the fingerprint unchanged.
"""
import hashlib
import json
from typing import Any, Dict, Iterable

FINGERPRINT_FIELDS = ('id', 'last_modified', 'size', 'validation_status',
                      'validation_template', 'url')


def _value(resource: Dict[str, Any], key: str) -> str:
    value = resource.get(key)
    return '' if value is None else str(value)


def resource_tuples(resources: Iterable[Dict[str, Any]]):
    return sorted(
        tuple(_value(res, key) for key in FINGERPRINT_FIELDS)
        for res in resources or []
        if res.get('state', 'active') == 'active'
    )


def compute_fingerprint(pkg_dict: Dict[str, Any]) -> str:
    """sha1 hex digest of the dataset's data-bearing state."""
    payload = json.dumps({
        'package_type': pkg_dict.get('rewi_package_type') or '',
        'resources': resource_tuples(pkg_dict.get('resources')),
    }, sort_keys=True, separators=(',', ':'))
    return hashlib.sha1(payload.encode('utf-8')).hexdigest()
