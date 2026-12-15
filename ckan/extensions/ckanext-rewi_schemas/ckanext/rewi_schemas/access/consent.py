# encoding: utf-8
"""Consent to contribute a dataset to the Evidence Warehouse (client
decision 4, 2026-12-15; architecture.md 6.7).

Whoever turns on "Contribute to the Evidence Warehouse" for a dataset whose
owner chooses (Restricted Access and Private data; Public data and facility
registers are always contributed) confirms :data:`STATEMENT`: on the dataset
form with the ``rewi_contribution_consent`` checkbox, and on the
organization dashboard in a confirmation dialog. API callers send
``rewi_contribution_consent: true`` with the change.

``validators.rewi_aggregate_default`` enforces it. It is not asked again for
a dataset that already contributes by its owner's choice, nor for pipeline
writes (``rewi_internal``) and harvested records. The answer is never stored
on the dataset: the audit subscribers (access/audit.py) read it from the
action's ``data_dict`` and record it in the ``dataset.aggregate_use_change``
row of the change (``consent: true``). navl validates a copy of the
context, so a validator cannot pass it on that way.
"""
from typing import Any, Dict, Optional

import ckan.model as model

from ckanext.rewi_schemas.access import config as cfg

FIELD = 'rewi_contribution_consent'
#: Context key naming where a contribution change came from (e.g.
#: ``org_dashboard``); recorded as ``via`` in the audit detail.
VIA_KEY = 'rewi_audit_via'

STATEMENT = ('I confirm that I have the appropriate permissions and data '
             'sharing agreements to contribute this data.')
EXPLANATION = ('Contributed data are loaded into the Evidence Warehouse for '
               'pooled statistics, models and approved analysts; rows are '
               'never shown individually.')
DOCS_PATH = '/docs/admin/tiers-and-aggregate-use/#contributing-to-the-evidence-warehouse'

def given(value: Any) -> bool:
    """A ticked box or ``true`` in the API. Anything else, navl's
    ``missing`` included (whose ``str()`` raises), is no."""
    if isinstance(value, bool):
        return value
    if not isinstance(value, str):
        return False
    return value.strip().lower() in ('true', 'on', '1', 'yes', 'y', 't')


def contributes_by_choice(extras: Optional[Dict[str, Any]]) -> bool:
    """Whether stored extras say the owner already chose to contribute
    (contributed while not forced). Such a dataset is not asked again."""
    extras = extras or {}
    if cfg.aggregate_use_forced(extras.get(cfg.TIER_FIELD),
                                extras.get(cfg.TYPE_FIELD)):
        return False
    return cfg.aggregate_use_for(extras.get(cfg.TIER_FIELD),
                                 extras.get(cfg.AGGREGATE_FIELD),
                                 extras.get(cfg.TYPE_FIELD))


def needed_for(data: Optional[Dict[str, Any]]) -> bool:
    """For the dataset form: whether ticking "Contribute" on this dataset
    asks for consent (False when the stored dataset already contributes
    by its owner's choice)."""
    package_id = (data or {}).get('id')
    if not package_id:
        return True
    pkg = model.Package.get(package_id)
    if pkg is None:
        return True
    return not contributes_by_choice(pkg.extras)
