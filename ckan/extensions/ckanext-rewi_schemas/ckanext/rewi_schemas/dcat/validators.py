# encoding: utf-8
"""Validators of ``rewi_dcat``.

``rewi_harvest_source`` is more than a label. When it is set, the dataset is
treated as a harvested record:

- the unvalidated acknowledgement is waived (architecture.md section 4.6);
- the research-project requirement is waived (section 7.2);
- the open-licence rule for public data (CC BY 4.0 or CC0) is waived, so
  the source licence is kept (sections 6.1 and 9).

If anyone could write it through the API, an org editor could publish
public data under any licence and without a project just by naming a
"source". ``rewi_harvest_source_guard`` therefore lets the field be set or
changed only by:

- a real harvest import, which the chained package_create/update in
  actions.py marks with ``context['rewi_harvest_import']`` after finding the
  current HarvestObject in the database (nothing in the request can set it);
- the REWI pipeline (``context['rewi_internal']``);
- a sysadmin.

Everyone else may only keep the stored value. The field has no form input,
so an edit-form save leaves it out; ``keep_harvest_source`` puts the stored
value back in the chained package_update before validation starts, so the
record keeps its provenance. An explicit blank clears it (turning the
record into a local dataset) only for the writers above; for everyone else
the validator puts the stored value back.

The validator goes first in the field's chain, before ``ignore_missing``:
``rewi_harvest_source_guard ignore_missing unicode_safe``.
"""
from typing import Any, Optional

from ckan import authz, model
from ckan.lib.navl.dictization_functions import missing

#: Context flag set by actions.py for imports by ckanext-harvest.
HARVEST_CONTEXT_FLAG = 'rewi_harvest_import'
#: The flag the REWI pipeline uses for its own patches (shared contract).
INTERNAL_CONTEXT_FLAG = 'rewi_internal'
FIELD = 'rewi_harvest_source'

MESSAGE = ('Only harvesting sets "Harvested from": it waives the '
           'acknowledgement, research-project and licence rules for '
           'records copied from another catalog.')


def _blank(value: Any) -> bool:
    return value is missing or value is None or str(value).strip() == ''


def stored_harvest_source(id_or_name) -> Optional[str]:
    """The rewi_harvest_source saved on dataset ``id_or_name``, or None."""
    if _blank(id_or_name):
        return None
    pkg = model.Package.get(id_or_name)
    if pkg is None:
        return None
    value = pkg.extras.get(FIELD)
    return None if _blank(value) else value


def _stored_value(data) -> Optional[str]:
    """The value saved on the dataset being updated, or None."""
    package_id = data.get(('id',))
    if _blank(package_id):
        package_id = data.get(('name',))
    return stored_harvest_source(package_id)


def keep_harvest_source(data_dict) -> None:
    """Put a harvested record's stored provenance back into an update that
    leaves it out (the edit form has no input for it).

    Runs in the chained package_update, **before** validation: validators
    of other fields (the acknowledgement, research-project and licence
    rules) look at ``rewi_harvest_source`` before this field's own
    validator would restore it.
    """
    if not isinstance(data_dict, dict) or data_dict.get(FIELD) is not None:
        return  # present, even blank: a deliberate value for the validator
    stored = stored_harvest_source(data_dict.get('id')
                                   or data_dict.get('name'))
    if stored is not None:
        data_dict[FIELD] = stored


def _trusted(context) -> bool:
    return bool(context.get(HARVEST_CONTEXT_FLAG)
                or context.get(INTERNAL_CONTEXT_FLAG))


def rewi_harvest_source_guard(key, data, errors, context):
    value = data.get(key)
    if _trusted(context):
        return
    stored = _stored_value(data)
    sysadmin = authz.is_sysadmin(context.get('user'))
    if _blank(value):
        if stored is not None and not sysadmin:
            data[key] = stored  # only trusted writers may clear it
        return
    if stored is not None and str(value).strip() == stored:
        return
    if sysadmin:
        return
    errors.setdefault(key, []).append(MESSAGE)
