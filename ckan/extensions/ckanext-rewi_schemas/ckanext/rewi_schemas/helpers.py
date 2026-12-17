# encoding: utf-8
"""Template helpers for package types (ITemplateHelpers).

``rewi_validation_template_choices`` keeps the name of the original helper
so ``rewi_dataset.json`` and any overridden form snippet keep working; it is
now filtered to the parent dataset's type.
"""
import json
import logging
from typing import Any, Dict, List, Optional, Tuple

import ckan.model as model
from ckan.plugins import toolkit

from ckanext.rewi_schemas import registry
from ckanext.rewi_schemas.packages import report_messages

log = logging.getLogger(__name__)

STATE_LABELS = {
    'unvalidated': 'Unvalidated',
    'pending': 'Validation pending',
    'success': 'Valid data package',
    'failure': 'Failed package validation',
}


def _view_args() -> Dict[str, Any]:
    """Route arguments of the current request, or {} outside a request
    (CLI, background jobs, scheming_dataset_schema_show via the API)."""
    try:
        return dict(toolkit.request.view_args or {})
    except (RuntimeError, AttributeError, TypeError):
        return {}


def _form_dataset_type() -> Optional[str]:
    """Package type of the dataset whose resource form is being rendered.

    Read from the route (``/dataset/<id>/resource/new`` and
    ``.../resource/<resource_id>/edit``) because scheming passes the helper
    only the field definition. Returns None when no dataset is in context.
    """
    pkg_id = _view_args().get('id')
    if not pkg_id:
        return None
    pkg = model.Package.get(pkg_id)
    if pkg is None:
        return None
    return pkg.extras.get('rewi_package_type') or None


def _current_template() -> Optional[str]:
    resource_id = _view_args().get('resource_id')
    if not resource_id:
        return None
    resource = model.Resource.get(resource_id)
    if resource is None:
        return None
    return (resource.extras or {}).get('validation_template') or None


def rewi_validation_template_choices(field: Dict[str, Any]) -> List[Dict]:
    """Resource-form choices: the dataset type's roles plus supplementary.

    Without a dataset in context every role of every type is returned and
    the ``rewi-template-filter`` JS module filters client-side. A legacy
    stem already stored on the resource being edited is kept as a choice,
    so saving the form does not silently clear it.
    """
    type_key = _form_dataset_type()
    choices = registry.template_choices(type_key)
    current = _current_template()
    if current and current not in {c['value'] for c in choices}:
        try:
            ptype, role, _text = registry.resolve_template(current)
        except registry.UnknownTemplateError:
            pass
        else:
            label = ptype.resources[role].label if ptype else role
            choices.insert(0, {'value': current,
                               'label': '{} (legacy)'.format(label),
                               'package_type': ptype.key if ptype else ''})
    # package_type and role ride along for the rewi_template_select form
    # snippet (data-package-type and data-role on each option, read by the
    # rewi-template-filter JS); scheming ignores extra keys. The legacy
    # choice gets no role, so it is never picked from a file name.
    return [{'value': c['value'], 'label': c['label'],
             'package_type': c.get('package_type', ''),
             'role': c.get('role', '')} for c in choices]


def rewi_form_package_type() -> Optional[str]:
    """Package type of the dataset in the current form route, for the
    resource form's JS filter."""
    return _form_dataset_type()


def rewi_package_type_choices(field: Optional[Dict[str, Any]] = None
                              ) -> List[Dict[str, str]]:
    """Dataset-form choices; 'Other data - not a data package' is last.
    Unlisted types appear only for sysadmins, or when the dataset being
    edited already has that type."""
    return registry.type_choices(include_unlisted=_viewer_is_sysadmin(),
                                 keep=_form_dataset_type())


def _viewer_is_sysadmin() -> bool:
    return bool(getattr(toolkit.current_user, 'sysadmin', False))


def rewi_package_type_show(key: Optional[str]) -> Optional[Dict[str, Any]]:
    """Summary of a type for templates (no schemas), or None."""
    from ckanext.rewi_schemas.packages.actions import (
        UNVALIDATED_SUMMARY, _summary)
    if key == registry.UNVALIDATED:
        return dict(UNVALIDATED_SUMMARY)
    ptype = registry.get_type(key)
    return _summary(ptype) if ptype else None


def rewi_package_validation_state(pkg: Dict[str, Any]) -> Optional[str]:
    """pending | success | failure | unvalidated, or None for datasets
    without a package type (projects, papers, pre-registry datasets)."""
    type_key = (pkg or {}).get('rewi_package_type')
    if type_key == registry.UNVALIDATED:
        return 'unvalidated'
    if not type_key:
        return None
    status = pkg.get('rewi_package_validation_status')
    return status if status in STATE_LABELS else 'pending'


def rewi_validation_state_label(pkg: Dict[str, Any]) -> str:
    state = rewi_package_validation_state(pkg)
    return toolkit._(STATE_LABELS[state]) if state else ''


def rewi_is_unvalidated(pkg: Dict[str, Any],
                        resource: Optional[Dict[str, Any]] = None) -> bool:
    """True when the R9 warning applies: the whole dataset is unvalidated,
    or (with ``resource``) the file is a supplementary blob."""
    if (pkg or {}).get('rewi_package_type') == registry.UNVALIDATED:
        return True
    if resource is not None:
        return resource.get('rewi_resource_role') in registry.BLOB_ROLES
    return False


def rewi_resource_role_label(pkg: Dict[str, Any],
                             resource: Dict[str, Any]) -> str:
    role = (resource or {}).get('rewi_resource_role')
    if not role:
        return ''
    if role in registry.BLOB_ROLES:
        return toolkit._('Supplementary file') if role == \
            registry.SUPPLEMENTARY else toolkit._('Unvalidated file')
    ptype = registry.get_type((pkg or {}).get('rewi_package_type'))
    if ptype and role in ptype.resources:
        return ptype.resources[role].label
    return role


def rewi_resource_schema_name(resource: Dict[str, Any]) -> str:
    """The schema a file is checked against, named as the dataset form
    names it: the data-package type's label (registry.type_choices) and
    the file's role in it, e.g. "Camera trap data package (Camtrap DP
    1.0.2): Deployments". Shown instead of the raw Table Schema JSON."""
    pkg = model.Package.get((resource or {}).get('package_id') or '')
    if pkg is None:
        return ''
    pkg_dict = {'rewi_package_type': (pkg.extras or {}).get(
        'rewi_package_type')}
    ptype = registry.get_type(pkg_dict['rewi_package_type'])
    role = rewi_resource_role_label(pkg_dict, resource)
    if ptype is None:
        return role
    return '{}: {}'.format(ptype.title, role) if role else ptype.title


def rewi_package_validation_latest(package_id: Optional[str]
                                   ) -> Optional[Dict[str, Any]]:
    """Latest package validation run (without its report), or None.

    The report itself contains cell values, so pages link to
    ``rewi_package_validation_show`` (whose auth component access chains)
    rather than embedding it.
    """
    if not package_id:
        return None
    from ckanext.rewi_schemas.packages import model as pv_model
    try:
        row = pv_model.latest(package_id)
    except Exception:  # table missing before `ckan db upgrade -p rewi_schemas`
        log.warning('rewi_package_validation is not readable', exc_info=True)
        model.Session.rollback()
        return None
    return row.as_dict(include_report=False) if row else None


def rewi_plugin_loaded(name: str) -> bool:
    """Whether CKAN plugin ``name`` is loaded (CKAN 2.11 has no template
    helper for it). Lets a template use another component's snippet or
    asset only when that component is there."""
    from ckan import plugins
    return plugins.plugin_loaded(name)


def rewi_derived_fields(pkg: Optional[Dict[str, Any]]) -> List[str]:
    """Fields of ``pkg`` that still hold the value filled from the data
    (packages/derive.py), for the "filled from your data" markers."""
    from ckanext.rewi_schemas.packages import derive
    return derive.derived_fields(pkg or {})


def _join(values: List[Any], more: int = 0) -> str:
    text = ', '.join(str(v) for v in values)
    if more:
        text += toolkit._(' and {n} more').format(n=more)
    return text


def rewi_derived_notes(pkg: Optional[Dict[str, Any]],
                       data_fields_only: bool = False) -> List[str]:
    """The notes about where the data disagrees with the owner's values, as
    sentences for the dataset page (rewi/snippets/derived_notes.html).

    Also the note that an exact study area was coarsened because the
    dataset names a sensitive taxon (access/validators.py). With
    ``data_fields_only``, only the notes about fields filled from the data
    (the ones the owner may want to copy into the form)."""
    from ckanext.rewi_schemas.packages import derive
    _ = toolkit._
    PRECISION = 'rewi_location_precision'
    messages = {
        (derive.STATES, derive.ALSO): _('Your data also covers {values}.'),
        (derive.TAXA, derive.ALSO): _('Your data also names {values}.'),
        (derive.FACILITIES, derive.ALSO): _(
            'Your data also names the facilities {values}.'),
        (derive.START, derive.EARLIER): _(
            'Your data starts earlier, on {values}.'),
        (derive.END, derive.LATER): _('Your data ends later, on {values}.'),
        (derive.FACILITIES, derive.UNKNOWN_FACILITY): _(
            'Your data names facilities the portal does not know: '
            '{values}. They were not added to Facilities. Check the codes, '
            'or ask a curator to add the facility.'),
        (derive.FACILITIES, derive.SUGGESTED_FACILITY): _(
            'Your data links to the facilities {values}. The link comes '
            'from a sensitive column, so it was not added to Facilities '
            'for you; add it yourself if it may be shown with this '
            'dataset.'),
        (derive.FACILITIES, derive.FACILITY_UNCHECKED): _(
            'The facilities named in your data could not be checked this '
            'time. They will be checked when the data is next validated.'),
        (PRECISION, derive.SENSITIVE_TAXON): _(
            'This dataset names {values}, on REWI\'s list of sensitive '
            'taxa, so its exact study area cannot be shown to others. It '
            'is shown at county level; you can choose State instead.'),
        (PRECISION, derive.SENSITIVE_UNCHECKED): _(
            'The list of sensitive taxa could not be checked, so the study '
            'area is shown at county level instead of its exact shape.'),
    }
    out = []
    for note in derive.notes_of(pkg or {}):
        if data_fields_only and note.get('field') not in derive.FIELDS:
            continue
        template = messages.get((note.get('field'), note.get('kind')))
        if template:
            out.append(template.format(values=_join(
                note.get('values') or [], note.get('more') or 0)))
    return out


def _form_schema() -> Optional[Dict[str, Any]]:
    """Table schema of the template chosen in the submitted resource form,
    or of the resource being edited when the form did not name one."""
    try:
        key = toolkit.request.form.get('validation_template')
    except (RuntimeError, AttributeError, TypeError):
        key = None
    key = key or _current_template()
    if not key:
        return None
    try:
        _ptype, _role, text = registry.resolve_template(key)
        return json.loads(text) if text else None
    except (registry.UnknownTemplateError, ValueError):
        return None


def _form_format() -> str:
    try:
        form, files = toolkit.request.form, toolkit.request.files
    except (RuntimeError, AttributeError, TypeError):
        return ''
    fmt = (form.get('format') or '').strip()
    if fmt:
        return fmt
    upload = files.get('upload')
    filename = getattr(upload, 'filename', '') or form.get('url') or ''
    return filename.rpartition('.')[2] if '.' in filename else ''


def rewi_validation_error_summary(errors: Optional[Dict[str, Any]]
                                  ) -> Tuple[Optional[Dict[str, Any]],
                                             Dict[str, Any]]:
    """Split ckanext-validation's report out of a form's errors.

    Returns ``(summary, other_errors)``: a plain-language summary of the
    report (see packages.report_messages) or None, and the remaining
    errors for the usual list. The report itself is never rendered.
    """
    errors = dict(errors or {})
    reports = errors.pop('validation', None)
    report = reports[0] if isinstance(reports, list) and reports else reports
    if not isinstance(report, dict):
        if reports:
            errors['validation'] = reports
        return None, errors
    try:
        summary = report_messages.summarize(
            report, _form_schema(), _form_format())
    except Exception:  # never let the error box itself fail
        log.exception('could not summarise a validation report')
        summary = {'headline': 'The file did not pass validation.',
                   'file_problems': [], 'header_problems': [],
                   'value_problems': [], 'hidden_count': 0, 'valid': False}
    return summary, errors


def get_helpers():
    return {
        'rewi_derived_fields': rewi_derived_fields,
        'rewi_derived_notes': rewi_derived_notes,
        'rewi_plugin_loaded': rewi_plugin_loaded,
        'rewi_validation_template_choices': rewi_validation_template_choices,
        'rewi_package_type_choices': rewi_package_type_choices,
        'rewi_package_type_show': rewi_package_type_show,
        'rewi_package_validation_state': rewi_package_validation_state,
        'rewi_validation_state_label': rewi_validation_state_label,
        'rewi_is_unvalidated': rewi_is_unvalidated,
        'rewi_resource_role_label': rewi_resource_role_label,
        'rewi_resource_schema_name': rewi_resource_schema_name,
        'rewi_form_package_type': rewi_form_package_type,
        'rewi_package_validation_latest': rewi_package_validation_latest,
        'rewi_validation_error_summary': rewi_validation_error_summary,
    }
