# encoding: utf-8
"""Validate a set of files as one Data Package of a registered type.

Per-resource validation (ckanext-validation) cannot see across tables, so it
misses broken foreign keys (observations -> media -> deployments), missing
required resources and profile violations. This module builds a Data Package
descriptor from the registry's authoritative Table Schemas and the files'
local paths, and runs ``frictionless.Package(...).validate()`` over it.

It knows nothing about CKAN: ``jobs.validate_package`` gathers the files and
writes the result back. That keeps the rules testable in plain Python and
lets ``ckan rewi-types validate-examples`` reuse them for CI.
"""
import logging
import os
import re
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

import jsonschema

from ckanext.rewi_schemas.registry import BLOB_ROLES, PackageType

log = logging.getLogger(__name__)

SUCCESS = 'success'
FAILURE = 'failure'

#: Cap per table so one badly broken file cannot produce a multi-megabyte
#: jsonb report. The counts in ``stats`` stay exact.
MAX_ERRORS_PER_TASK = 100

_NAME_RE = re.compile(r'[^a-z0-9._-]+')


@dataclass(frozen=True)
class ResourceFile:
    """One file to validate: where it is and which role it plays."""
    resource_id: str
    role: Optional[str]
    path: str
    format: str = 'csv'
    name: str = ''


def _issue(kind: str, note: str, **extra) -> Dict[str, Any]:
    issue = {'type': kind, 'note': note}
    issue.update({k: v for k, v in extra.items() if v is not None})
    return issue


def partition_files(ptype: PackageType, files: Sequence[ResourceFile]
                    ) -> Tuple[Dict[str, ResourceFile], List[Dict], List[Dict]]:
    """Map role -> file and report role-level problems.

    Returns (by_role, errors, warnings). Blob roles are dropped silently;
    files without a role are dropped with a warning; unknown roles,
    duplicate roles and missing required roles are errors.
    """
    by_role: Dict[str, ResourceFile] = {}
    errors: List[Dict] = []
    warnings: List[Dict] = []
    for res in files:
        if res.role in BLOB_ROLES:
            continue
        if not res.role:
            warnings.append(_issue(
                'missing-role',
                'Resource {} has no role and was treated as supplementary.'
                .format(res.name or res.resource_id),
                resource_id=res.resource_id))
            continue
        if res.role not in ptype.resources:
            errors.append(_issue(
                'unknown-role',
                'Resource {} has role "{}", which is not part of {}.'.format(
                    res.name or res.resource_id, res.role, ptype.title),
                resource_id=res.resource_id, role=res.role))
            continue
        if res.role in by_role:
            errors.append(_issue(
                'duplicate-role',
                'More than one resource has role "{}" ({} and {}). Combine '
                'them into one file.'.format(
                    res.role, by_role[res.role].name or
                    by_role[res.role].resource_id,
                    res.name or res.resource_id),
                resource_id=res.resource_id, role=res.role))
            continue
        allowed = ptype.resources[res.role].formats
        if res.format and res.format.lower() not in allowed:
            errors.append(_issue(
                'format-error',
                'Resource {} is {}, but role "{}" accepts {}.'.format(
                    res.name or res.resource_id, res.format, res.role,
                    ', '.join(allowed)),
                resource_id=res.resource_id, role=res.role))
            continue
        by_role[res.role] = res
    for role in ptype.required_roles:
        if role not in by_role and not any(
                e.get('role') == role for e in errors):
            errors.append(_issue(
                'missing-resource',
                'Required resource "{}" ({}) is missing.'.format(
                    role, ptype.resources[role].label),
                role=role))
    return by_role, errors, warnings


def package_name(raw: Optional[str]) -> str:
    name = _NAME_RE.sub('-', (raw or 'package').lower()).strip('-._')
    return name or 'package'


def build_descriptor(ptype: PackageType, by_role: Mapping[str, ResourceFile],
                     name: Optional[str] = None) -> Dict[str, Any]:
    """In-memory datapackage.json for frictionless.

    Schemas always come from the registry, never from the resource's stored
    ``schema`` field, so the package check cannot be weakened by editing a
    resource through the API.
    """
    resources = []
    for role in ptype.resources:
        if role not in by_role:
            continue
        res = by_role[role]
        fmt = (res.format or ptype.resources[role].formats[0]).lower()
        resources.append({
            'name': role,
            'path': res.path,
            'format': fmt,
            'profile': 'tabular-data-resource',
            'schema': ptype.resources[role].descriptor(),
        })
    return {'name': package_name(name), 'resources': resources}


# -- profile check -----------------------------------------------------------

def _permissive_registry(profile: Dict[str, Any]):
    """A referencing registry that resolves every remote $ref to ``{}``.

    The Camtrap profile ``$ref``s the generic Data Package schema by URL.
    Validation must never hit the network from a worker, and frictionless
    already enforces the generic spec, so remote refs are treated as
    permissive.
    """
    try:
        from referencing import Registry, Resource
        from referencing.jsonschema import specification_with
    except ImportError:  # jsonschema < 4.18
        return None
    spec = specification_with(
        profile.get('$schema', 'https://json-schema.org/draft/2020-12/schema'))
    return Registry(retrieve=lambda uri: Resource(contents={},
                                                  specification=spec))


def profile_document(ptype: PackageType, by_role: Mapping[str, ResourceFile],
                     metadata: Optional[Mapping[str, Any]] = None
                     ) -> Dict[str, Any]:
    """The descriptor as it would be exported: canonical schema URLs and
    relative paths, with package-level metadata from the dataset."""
    doc = dict(metadata or {})
    v2 = ptype.spec == 'datapackage-v2'
    if v2:
        # Data Package v2 names the profile in ``$schema``; ``profile`` and
        # the per-resource ``profile`` are v1 only.
        doc.pop('profile', None)
        doc['$schema'] = ptype.conforms_to or doc.get('$schema')
    else:
        doc['profile'] = ptype.conforms_to or doc.get('profile')
    doc['resources'] = []
    for role, res in by_role.items():
        spec = ptype.resources[role]
        fmt = (res.format or spec.formats[0]).lower()
        entry = {
            'name': role,
            'path': '{}.{}'.format(role, fmt),
            'format': fmt,
            'schema': spec.schema_url or spec.descriptor(),
        }
        if not v2:
            entry['profile'] = 'tabular-data-resource'
        doc['resources'].append(entry)
    return doc


def _profile_note(err, path: List[str]) -> str:
    """jsonschema messages embed the whole offending instance; for a
    resources list that is unreadable, so summarise the common cases."""
    where = '/'.join(path) or 'the package'
    if err.validator in ('minItems', 'maxItems'):
        return '{} must have {} {} item(s)'.format(
            where, 'at least' if err.validator == 'minItems' else 'at most',
            err.validator_value)
    if err.validator in ('oneOf', 'anyOf', 'allOf'):
        return '{} does not match the profile'.format(where)
    note = err.message
    return note if len(note) <= 300 else note[:297] + '...'


def profile_issues(ptype: PackageType, document: Dict[str, Any]
                   ) -> Tuple[List[Dict], List[Dict]]:
    """Validate ``document`` against the type's vendored profile.

    Violations inside ``resources`` are errors: they mean the files do not
    form a conforming package. Violations of package-level metadata
    (``project``, ``taxonomic``, ...) are warnings, because in the portal
    that metadata comes from the dataset form and is generated at export,
    not uploaded with the files.
    """
    profile = ptype.profile()
    if not profile:
        return [], []
    cls = jsonschema.validators.validator_for(profile)
    registry = _permissive_registry(profile)
    # ``is not None``: an empty Registry is falsy, and without it jsonschema
    # would fetch the remote $refs over the network.
    if registry is not None:
        validator = cls(profile, registry=registry)
    else:  # jsonschema < 4.18: same idea with the legacy RefResolver
        offline = {'http': lambda uri: {}, 'https': lambda uri: {}}
        validator = cls(profile, resolver=jsonschema.RefResolver.from_schema(
            profile, handlers=offline))
    errors, warnings = [], []
    seen = set()
    try:
        for err in validator.iter_errors(document):
            path = [str(p) for p in err.absolute_path]
            issue = _issue('profile-error', _profile_note(err, path),
                           field='/'.join(path) or None)
            # A profile that is allOf several parts (core + plot) can report
            # the same violation once per part.
            fingerprint = (issue['note'], issue.get('field'))
            if fingerprint in seen:
                continue
            seen.add(fingerprint)
            (errors if path[:1] == ['resources'] else warnings).append(issue)
    except Exception as exc:  # an unresolvable $ref in the vendored profile
        if not _is_unresolvable(exc):
            raise
        log.error('Profile of %s cannot be resolved: %s', ptype.key, exc)
        errors.append(_issue(
            'profile-error',
            'The package profile could not be checked (an internal reference '
            'in the {} profile does not resolve). Please report this to the '
            'portal administrators.'.format(ptype.key)))
    return errors, warnings


def _is_unresolvable(exc: BaseException) -> bool:
    """jsonschema wraps referencing's Unresolvable in its own error type;
    recognise both without importing private names."""
    try:
        from referencing.exceptions import Unresolvable
    except ImportError:  # jsonschema < 4.18
        return isinstance(exc, jsonschema.RefResolutionError)
    while exc is not None:
        if isinstance(exc, Unresolvable):
            return True
        exc = exc.__cause__ or exc.__context__
    return False


# -- frictionless ------------------------------------------------------------

def _builtin_check_factory(name: str) -> Optional[Callable]:
    """Factories for the built-in checks that are frictionless Checks
    (registry.BUILTIN_CHECKS); ``foreign_keys`` and ``profile`` are not."""
    from ckanext.rewi_schemas.packages import standard_checks
    return {
        'unique_keys': lambda ptype: standard_checks.unique_keys(),
        'exclusive_minimum': lambda ptype: standard_checks.exclusive_minimum(),
    }.get(name)


def _checklist(ptype: PackageType, checks: Mapping[str, Callable]):
    from frictionless import Checklist
    built = []
    for name in ptype.package_checks:
        factory = checks.get(name) or _builtin_check_factory(name)
        if factory is None:
            continue  # built-in, handled natively or by profile_issues
        made = factory(ptype)
        built.extend(made if isinstance(made, (list, tuple)) else [made])
    return Checklist(checks=built) if built else None


def _task_summary(task: Dict[str, Any], by_role: Mapping[str, ResourceFile]
                  ) -> Dict[str, Any]:
    role = task.get('name')
    res = by_role.get(role)
    errors = task.get('errors') or []
    trimmed = []
    for err in errors[:MAX_ERRORS_PER_TASK]:
        item = {k: err.get(k) for k in (
            'type', 'title', 'note', 'message', 'rowNumber', 'fieldName',
            'fieldNumber', 'cells', 'cell') if err.get(k) is not None}
        trimmed.append(item)
    stats = dict(task.get('stats') or {})
    stats.pop('md5', None)
    return {
        'role': role,
        'resource_id': res.resource_id if res else None,
        'valid': bool(task.get('valid')),
        'stats': stats,
        'errors': trimmed,
        'errors_truncated': len(errors) > MAX_ERRORS_PER_TASK,
        'warnings': list(task.get('warnings') or []),
    }


def run_frictionless(ptype: PackageType, descriptor: Dict[str, Any],
                     by_role: Mapping[str, ResourceFile],
                     checks: Mapping[str, Callable],
                     limit_errors: int = 1000
                     ) -> Tuple[List[Dict], List[Dict]]:
    """Return (tasks, package-level errors).

    This is ``Package.validate()`` written out: in frictionless 5.18 that
    method drops its ``checklist`` and ``limit_errors`` arguments (it calls
    ``resource.validate()`` bare), so custom package checks from
    IRewiPackageType would silently never run. Each resource is validated
    as a member of the package, which is what lets frictionless resolve the
    cross-table foreign keys.
    """
    from frictionless import (FrictionlessException, Package, Report,
                              Validator, helpers, system)

    timer = helpers.Timer()
    try:
        # Trusted: paths are absolute local paths chosen by us (CKAN's
        # filestore), not by the uploader, so frictionless's "unsafe path"
        # guard does not apply.
        with system.use_context(trusted=True):
            package = Package(descriptor)
            package.to_descriptor(validate=True)
            validator = Validator()
            reports = [
                validator.validate_resource(
                    resource, checklist=_checklist(ptype, checks),
                    limit_errors=limit_errors)
                for resource in package.resources]
    except FrictionlessException as exc:
        return [], [_issue('package-error', str(exc.error.note
                                                if exc.error else exc))]
    data = Report.from_validation_reports(
        time=timer.time, reports=reports).to_dict()
    package_errors = [
        _issue(err.get('type', 'package-error'), err.get('note', ''))
        for err in data.get('errors') or []]
    tasks = [_task_summary(task, by_role) for task in data.get('tasks') or []]
    return tasks, package_errors


def validate_files(ptype: PackageType, files: Sequence[ResourceFile],
                   metadata: Optional[Mapping[str, Any]] = None,
                   checks: Optional[Mapping[str, Callable]] = None,
                   limit_errors: int = 1000,
                   name: Optional[str] = None) -> Dict[str, Any]:
    """Validate ``files`` as one package of type ``ptype``.

    Returns a JSON-serialisable report whose ``status`` is ``'success'`` or
    ``'failure'``. Never raises for bad data; only programming errors
    propagate.
    """
    by_role, errors, warnings = partition_files(ptype, files)

    if 'profile' in ptype.package_checks:
        prof_errors, prof_warnings = profile_issues(
            ptype, profile_document(ptype, by_role, metadata))
        errors.extend(prof_errors)
        warnings.extend(prof_warnings)

    tasks: List[Dict] = []
    if by_role:
        descriptor = build_descriptor(ptype, by_role, name)
        tasks, package_errors = run_frictionless(
            ptype, descriptor, by_role, checks or {}, limit_errors)
        errors.extend(package_errors)

    valid = not errors and all(task['valid'] for task in tasks)
    if not by_role and not errors:
        # Nothing to validate (e.g. only supplementary files in a type with
        # no required roles): that is a pass, but say so.
        warnings.append(_issue('no-data',
                               'The dataset has no files to validate.'))
    return {
        'valid': valid,
        'status': SUCCESS if valid else FAILURE,
        'package_type': ptype.key,
        'type_version': ptype.version,
        'errors': errors,
        'warnings': warnings,
        'tasks': tasks,
        'stats': {
            'tasks': len(tasks),
            'errors': len(errors) + sum(
                task['stats'].get('errors', len(task['errors']))
                for task in tasks),
        },
    }


def example_files(ptype: PackageType) -> List[ResourceFile]:
    """The files in a type's ``example/``, one per role, by file stem."""
    files = []
    for role, spec in ptype.resources.items():
        for fmt in spec.formats:
            path = os.path.join(ptype.example_dir, '{}.{}'.format(role, fmt))
            if os.path.isfile(path):
                files.append(ResourceFile(resource_id=role, role=role,
                                          path=path, format=fmt, name=role))
                break
    return files


def validate_example(ptype: PackageType,
                     checks: Optional[Mapping[str, Callable]] = None
                     ) -> Dict[str, Any]:
    """Validate a type's shipped example (CI and ``ckan rewi-types
    validate-examples``). Profile warnings about package-level metadata are
    expected here and do not fail the example."""
    import json
    metadata = {}
    descriptor_path = os.path.join(ptype.example_dir, 'datapackage.json')
    if os.path.isfile(descriptor_path):
        with open(descriptor_path, encoding='utf-8') as fh:
            metadata = {k: v for k, v in json.load(fh).items()
                        if k != 'resources'}
    return validate_files(ptype, example_files(ptype), metadata=metadata,
                          checks=checks, name=ptype.key)
