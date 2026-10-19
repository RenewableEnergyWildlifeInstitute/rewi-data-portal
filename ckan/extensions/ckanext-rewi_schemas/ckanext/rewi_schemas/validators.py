# encoding: utf-8
"""Validators for the package-type fields (architecture.md sections 4.5, 4.6).

Registered through IValidators and referenced by name from
``schemas/rewi_dataset.json``. Validators for tiers, spatial generalisation
and project links live with their components (access, research) and are
resolved by name at runtime.
"""
import json
import re
from typing import Any, Optional

import ckan.model as model
from ckan.lib.navl.dictization_functions import Invalid, missing
from ckan.plugins import toolkit

from ckanext.rewi_schemas import registry

TYPE_KEY = ('rewi_package_type',)
HARVEST_KEY = ('rewi_harvest_source',)

#: Values of rewi_package_validation_status (shared contract).
VALIDATION_STATUSES = ('pending', 'success', 'failure', 'unvalidated')

#: What CKAN's boolean_validator (which runs next) stores as True, so the
#: acknowledgement check and the stored value can never disagree. Notably
#: not 'on': the form checkbox posts value="true".
_TRUE = (True, 'true', 'True', 'TRUE', 'yes', 'y', 't', '1')

#: Facility codes such as ``SOL-TX-0042``: the same alphabet the Camtrap
#: manifest's ``facility:(?P<code>[A-Z0-9-]+)`` pattern accepts, so a code
#: typed on the form and one written in deploymentGroups always agree.
FACILITY_CODE_RE = re.compile(r'^[A-Z0-9][A-Z0-9-]{0,63}$')


def _blank(value: Any) -> bool:
    return value is missing or value is None or value == ''


def _existing_package(data, context) -> Optional[model.Package]:
    """The package being updated, or None on create.

    Reads the database row, i.e. the state *before* this update, which is
    exactly what the lock and the guards need to compare against.
    """
    pkg_id = data.get(('id',))
    if _blank(pkg_id):
        # package_create (CKAN assigns the id after validation). A stale
        # context['package'] from an earlier call must not be trusted here.
        return None
    pkg = context.get('package')
    if isinstance(pkg, model.Package) and pkg_id in (pkg.id, pkg.name):
        return pkg
    return model.Package.get(pkg_id)


def _stored(data, context, field: str) -> Optional[str]:
    pkg = _existing_package(data, context)
    if pkg is None:
        return None
    return pkg.extras.get(field)


def rewi_package_type_valid(value, context):
    """The value must be a registered type key or ``unvalidated``."""
    if _blank(value):
        return value
    if not registry.is_known_type_key(value):
        raise Invalid(toolkit._('Unknown data package type: {}').format(value))
    return value


def rewi_package_type_lock(key, data, errors, context):
    """Refuse a type change while the dataset holds data files.

    Each resource's role (and resolved schema) belongs to the old type, so
    changing the type underneath them would leave resources validated
    against one type inside a package of another. Supplementary files carry
    no role-specific meaning, so they do not block the change.
    """
    new = data.get(key)
    pkg = _existing_package(data, context)
    if pkg is None or _blank(new):
        return
    old = pkg.extras.get('rewi_package_type')
    if not old or old == new:
        return
    blocking = [res for res in pkg.resources
                if (res.extras or {}).get('rewi_resource_role')
                != registry.SUPPLEMENTARY]
    if blocking:
        errors[key].append(toolkit._(
            'The data package type cannot be changed while the dataset has '
            '{} data file(s) of the current type. Delete them (or mark them '
            'supplementary) first.').format(len(blocking)))


def rewi_unvalidated_ack_required(key, data, errors, context):
    """Uploaders of unvalidated data must tick the acknowledgement (R9).

    Skipped for harvested records (``rewi_harvest_source`` set): nobody is
    there to tick it, and they show the harvested variant of the warning.
    """
    if data.get(TYPE_KEY) != registry.UNVALIDATED:
        return
    if not _blank(data.get(HARVEST_KEY)):
        return
    if data.get(key) not in _TRUE:
        errors[key].append(toolkit._(
            'Please confirm that you understand these files will not be '
            'validated and will not be included in the Wildlife Evidence '
            'Warehouse.'))


def rewi_validation_status_guard(key, data, errors, context):
    """Keep ``rewi_package_validation_status`` honest.

    - ``unvalidated`` datasets always read ``unvalidated``;
    - only the pipeline (``context['rewi_internal']``) may write a verdict;
    - anyone else's value is replaced with the stored one, and a dataset
      that has never been validated, or whose type just changed, reads
      ``pending``.
    """
    new_type = data.get(TYPE_KEY)
    if new_type == registry.UNVALIDATED:
        data[key] = 'unvalidated'
        return
    if context.get('rewi_internal'):
        value = data.get(key)
        if value not in VALIDATION_STATUSES:
            errors[key].append(toolkit._('Invalid validation status'))
        return
    if _blank(new_type):
        stored = _stored(data, context, key[0])
        data[key] = stored if stored else missing
        return
    pkg = _existing_package(data, context)
    stored = pkg.extras.get(key[0]) if pkg is not None else None
    old_type = pkg.extras.get('rewi_package_type') if pkg is not None else None
    if stored in ('success', 'failure', 'pending') and old_type == new_type:
        data[key] = stored
    else:
        data[key] = 'pending'


def rewi_internal_only(key, data, errors, context):
    """Pipeline-owned fields (e.g. ``rewi_package_validated_at``): writable
    only with ``context['rewi_internal']``; otherwise the stored value is
    kept, so a form round-trip or API call cannot forge it."""
    if context.get('rewi_internal'):
        return
    stored = _stored(data, context, key[0])
    data[key] = stored if stored else missing


def rewi_validation_template_valid(value, context):
    """Resource field: the key must resolve in the registry.

    Replaces ``scheming_choices`` so that legacy stems stored before package
    types existed (``site_metadata_v1``) stay valid even though the form no
    longer offers them. Resolution is registry lookup only, so a traversal
    attempt such as ``../x`` is just an unknown key.
    """
    if _blank(value):
        return value
    try:
        registry.resolve_template(value)
    except registry.UnknownTemplateError:
        raise Invalid(toolkit._('Unknown validation template: {}').format(
            value)) from None
    return value


def rewi_facility_codes_normalize(value, context):
    """Upper-case, strip and de-duplicate facility codes (``rewi_facilities``).

    Runs after ``scheming_multiple_text``, which has already turned the
    input into a JSON list. Codes are matched against ``core.facility`` by
    the Warehouse (architecture.md section 1.6), so a typo is reported here
    rather than silently becoming an unresolved facility.
    """
    if _blank(value):
        return value
    codes = json.loads(value) if isinstance(value, str) else list(value)
    out, bad = [], []
    for code in codes:
        code = str(code).strip().upper()
        if not code or code in out:
            continue
        if not FACILITY_CODE_RE.match(code):
            bad.append(code)
            continue
        out.append(code)
    if bad:
        raise Invalid(toolkit._(
            'Facility codes use letters, digits and hyphens only, e.g. '
            'SOL-TX-0042. Not valid: {}').format(', '.join(bad)))
    return json.dumps(out)


def get_validators():
    return {
        'rewi_package_type_valid': rewi_package_type_valid,
        'rewi_package_type_lock': rewi_package_type_lock,
        'rewi_unvalidated_ack_required': rewi_unvalidated_ack_required,
        'rewi_validation_status_guard': rewi_validation_status_guard,
        'rewi_internal_only': rewi_internal_only,
        'rewi_validation_template_valid': rewi_validation_template_valid,
        'rewi_facility_codes_normalize': rewi_facility_codes_normalize,
        # Owned by component dcat (dcat/validators.py) but registered here,
        # next to the schema that names it: rewi_dataset.json puts it first
        # on rewi_harvest_source, so the schema needs it wherever
        # rewi_schemas is loaded, even without rewi_dcat.
        'rewi_harvest_source_guard': _harvest_source_guard(),
    }


def _harvest_source_guard():
    from ckanext.rewi_schemas.dcat.validators import \
        rewi_harvest_source_guard
    return rewi_harvest_source_guard
