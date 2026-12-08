# encoding: utf-8
"""API actions for package types and package validation.

``rewi_package_type_list`` and ``rewi_package_type_show`` are anonymous, so
anyone can see which formats the portal accepts (R32) before signing up.
``rewi_package_validation_show`` returns reports that contain cell values;
its auth function is deliberately registered under the same name so
component ``access`` can chain it with the download rule (E7).
"""
import json
from typing import Any, Dict

from ckan.plugins import toolkit

from ckanext.rewi_schemas import registry
from ckanext.rewi_schemas.packages import importer
from ckanext.rewi_schemas.packages import model as pv_model
from ckanext.rewi_schemas.packages.fingerprint import compute_fingerprint


def _summary(ptype: registry.PackageType) -> Dict[str, Any]:
    return {
        'key': ptype.key,
        'title': ptype.title,
        'description': ptype.description,
        'version': ptype.version,
        'conforms_to': ptype.conforms_to,
        'source': ptype.source,
        'roles': [
            {'role': spec.role, 'title': spec.label,
             'required': spec.required, 'formats': list(spec.formats),
             'template_key': ptype.template_key(spec.role)}
            for spec in ptype.resources.values()],
        'supplementary_allowed': ptype.supplementary_allowed,
        'warehoused': ptype.is_warehoused,
    }


UNVALIDATED_SUMMARY = {
    'key': registry.UNVALIDATED,
    'title': 'Other data – not a data package (unvalidated)',
    'description': (
        'Any file in any format. Stored as a file only: not checked against '
        'a schema and not included in the Wildlife Evidence Warehouse.'),
    'version': None,
    'conforms_to': None,
    'source': 'builtin',
    'roles': [],
    'supplementary_allowed': False,
    'warehoused': False,
}


@toolkit.side_effect_free
def rewi_package_type_list(context, data_dict):
    """List registered package types.

    :param include_unvalidated: also list the ``unvalidated`` pseudo-type
        (optional, default False)
    :type include_unvalidated: bool
    :rtype: list of dicts
    """
    toolkit.check_access('rewi_package_type_list', context, data_dict)
    types = [_summary(registry.get_type(key)) for key in registry.type_keys()]
    if toolkit.asbool(data_dict.get('include_unvalidated', False)):
        types.append(dict(UNVALIDATED_SUMMARY))
    return types


@toolkit.side_effect_free
def rewi_package_type_show(context, data_dict):
    """Full description of one package type, including each role's Table
    Schema and the README (Markdown).

    :param id: the type key, e.g. ``camtrap_dp_1_0_2``
    :type id: string
    """
    toolkit.check_access('rewi_package_type_show', context, data_dict)
    key = toolkit.get_or_bust(data_dict, 'id')
    if key == registry.UNVALIDATED:
        return dict(UNVALIDATED_SUMMARY, readme='')
    ptype = registry.get_type(key)
    if ptype is None:
        raise toolkit.ObjectNotFound('Package type not found: {}'.format(key))
    result = ptype.to_dict()
    result['readme'] = ptype.readme()
    return result


def rewi_package_import(context, data_dict):
    """Create resources in a dataset from a Frictionless data package.

    :param id: the dataset id or name
    :type id: string
    :param package_type: type key; defaults to the dataset's type. If it
        differs, the dataset's type is changed first (subject to the type
        lock)
    :type package_type: string
    :param upload: a ``datapackage.json`` or a ``.zip`` (multipart upload)
    :returns: ``{package_id, package_type, resources: [...], warnings: [...],
        filled: [...]}``; ``filled`` names the blank dataset fields filled
        from the package's files (architecture.md 4.7)
    """
    package_id = toolkit.get_or_bust(data_dict, 'id')
    toolkit.check_access('rewi_package_import', context, {'id': package_id})
    return importer.import_package(
        context, package_id, data_dict.get('package_type'),
        data_dict.get('upload'))


@toolkit.side_effect_free
def rewi_package_validation_show(context, data_dict):
    """Latest package-level validation of a dataset, with its report.

    :param id: the dataset id or name
    :type id: string
    :param history: also return up to 20 earlier runs, without reports
        (optional, default False)
    :type history: bool
    :returns: ``{package_id, package_type, status, current_fingerprint,
        stale, validation, history}``; ``validation`` is None if the dataset
        has never been validated. ``stale`` is True when the data changed
        after the latest validation, i.e. a run is pending.
    """
    package_id = toolkit.get_or_bust(data_dict, 'id')
    toolkit.check_access('rewi_package_validation_show', context,
                         {'id': package_id})
    pkg = toolkit.get_action('package_show')(
        {'ignore_auth': True, 'use_cache': False,
         'user': context.get('user')}, {'id': package_id})
    type_key = pkg.get('rewi_package_type')
    current = compute_fingerprint(pkg)
    latest = pv_model.latest(pkg['id'])
    result = {
        'package_id': pkg['id'],
        'package_type': type_key,
        'status': pkg.get('rewi_package_validation_status'),
        'current_fingerprint': current,
        'stale': bool(latest is not None and latest.fingerprint != current),
        'validation': latest.as_dict() if latest else None,
    }
    if type_key == registry.UNVALIDATED:
        result['status'] = 'unvalidated'
    elif registry.get_type(type_key) and (
            latest is None or latest.fingerprint != current):
        result['status'] = 'pending'
    if toolkit.asbool(data_dict.get('history', False)):
        result['history'] = [row.as_dict(include_report=False)
                             for row in pv_model.history(pkg['id'])]
    return result


def _report_dict(report: Any) -> Dict[str, Any]:
    """A validation row's ``report`` column as a dict: ``{}`` for none."""
    if isinstance(report, dict):
        return report
    if report in (None, '', 'null', 'None'):
        return {}
    try:
        value = json.loads(report if isinstance(report, str) else str(report))
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


def _validation_dictize(validation) -> Dict[str, Any]:
    """The fork's ``validation_dictize`` output, tolerating a null report."""
    return {
        'id': validation.id,
        'resource_id': validation.resource_id,
        'status': validation.status,
        'report': _report_dict(validation.report),
        'error': validation.error,
        'created': (validation.created.isoformat()
                    if validation.created else None),
        'finished': (validation.finished.isoformat()
                     if validation.finished else None),
    }


@toolkit.side_effect_free
@toolkit.chained_action
def resource_validation_show(original_action, context, data_dict):
    """ckanext-validation's ``resource_validation_show``, but a row without a
    report is returned with ``report: {}`` instead of failing.

    After a *synchronous* validation passes, the fork (qld-gov-au @
    ea14c1cbab50, ``utils.create_success_validation_job``) records the
    success with ``report = NULL``; its ``validation_dictize`` then runs
    ``json.loads(str(None))`` and every such resource answered HTTP 500
    (and ``packages.jobs`` logged a failure per resource). The auth check
    (chained by component access, E7) runs first, exactly as in the
    original; rows that do have a report go through the original action.
    """
    toolkit.check_access('resource_validation_show', context, data_dict)
    resource_id = data_dict.get('resource_id')
    if resource_id:
        from ckan import model
        from ckanext.validation.validation_status_helper import \
            ValidationStatusHelper
        validation = ValidationStatusHelper().getValidationJob(
            model.Session, resource_id)
        if validation is not None and validation.report is None:
            return _validation_dictize(validation)
    return original_action(context, data_dict)


def get_actions():
    actions = {
        'rewi_package_type_list': rewi_package_type_list,
        'rewi_package_type_show': rewi_package_type_show,
        'rewi_package_import': rewi_package_import,
        'rewi_package_validation_show': rewi_package_validation_show,
    }
    # A chained action needs the action it wraps: only when ckanext-
    # validation is loaded (always in production; some unit tests omit it).
    from ckan import plugins
    if plugins.plugin_loaded('validation'):
        actions['resource_validation_show'] = resource_validation_show
    return actions


# -- auth --------------------------------------------------------------------

@toolkit.auth_allow_anonymous_access
def rewi_package_type_list_auth(context, data_dict):
    return {'success': True}


@toolkit.auth_allow_anonymous_access
def rewi_package_type_show_auth(context, data_dict):
    return {'success': True}


def rewi_package_import_auth(context, data_dict):
    return _delegate('package_update', context, data_dict)


@toolkit.auth_allow_anonymous_access
def rewi_package_validation_show_auth(context, data_dict):
    """Base rule: whoever can see the dataset. Component ``access`` chains
    this (``@toolkit.chained_auth_function``) and ANDs the download rule,
    because reports contain cell values."""
    return _delegate('package_show', context, data_dict)


def _delegate(action, context, data_dict):
    try:
        toolkit.check_access(action, context, {'id': data_dict.get('id')})
    except toolkit.NotAuthorized as exc:
        return {'success': False, 'msg': str(exc) or None}
    return {'success': True}


def get_auth_functions():
    return {
        'rewi_package_type_list': rewi_package_type_list_auth,
        'rewi_package_type_show': rewi_package_type_show_auth,
        'rewi_package_import': rewi_package_import_auth,
        'rewi_package_validation_show': rewi_package_validation_show_auth,
    }
