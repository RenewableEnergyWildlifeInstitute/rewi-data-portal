# encoding: utf-8
"""Import a Frictionless data package into an existing dataset (R32).

Tools such as camtraptor, Agouti and movepub already write a
``datapackage.json`` (usually zipped with its CSVs). Re-entering every file
by hand through the resource form would be error-prone, so
``rewi_package_import`` accepts either:

- a ``.zip`` holding ``datapackage.json`` (at the root or inside a single
  top-level folder) and the files it lists; or
- a bare ``datapackage.json`` whose resource paths are URLs.

One CKAN resource is created per descriptor resource. Its role is the
descriptor resource ``name`` when that is a role of the dataset's type, else
``supplementary``. The descriptor itself is kept as a supplementary
resource so the original package-level metadata is not lost.

Files are created through ``resource_create`` so every normal hook runs
(template resolution, access checks, async validation); package validation
is then triggered once by the usual fingerprint change.

Before that, :func:`prefill` reads the files straight from the archive and
fills the dataset's blank descriptive fields (states, taxa, dates,
facilities) under the same blanks-only rule package validation uses
(``derive.py``), so the owner sees them at once. Validation then confirms
or refreshes them.
"""
import io
import json
import logging
import mimetypes
import os
import posixpath
import tempfile
import zipfile
from typing import Any, Dict, List, Optional, Tuple

from werkzeug.datastructures import FileStorage

from ckan.plugins import toolkit

from ckanext.rewi_schemas import registry

log = logging.getLogger(__name__)

DESCRIPTOR_NAME = 'datapackage.json'
MAX_BYTES_OPTION = 'rewi.package_import.max_bytes'
DEFAULT_MAX_BYTES = 1024 * 1024 * 1024


class PackageImportError(toolkit.ValidationError):
    """Raised for an unusable upload; a ValidationError so the API and the
    form show it like any other field error."""

    def __init__(self, message: str):
        super().__init__({'upload': [message]})


def _max_bytes() -> int:
    try:
        return int(toolkit.config.get(MAX_BYTES_OPTION) or DEFAULT_MAX_BYTES)
    except (TypeError, ValueError):
        return DEFAULT_MAX_BYTES


def _read_upload(upload: Any) -> Tuple[str, bytes]:
    """Filename and bytes of a FileStorage / cgi.FieldStorage / file."""
    if upload is None or upload == '':
        raise PackageImportError('Upload a datapackage.json or a .zip file.')
    filename = getattr(upload, 'filename', None) or getattr(
        upload, 'name', '') or ''
    stream = getattr(upload, 'stream', None) or getattr(upload, 'file', None) \
        or upload
    limit = _max_bytes()
    data = stream.read(limit + 1)
    if len(data) > limit:
        raise PackageImportError('The upload is larger than {} bytes.'.format(limit))
    return os.path.basename(filename), data


def _safe_member(base: str, path: str) -> Optional[str]:
    """Zip member name for a descriptor path, or None if it would escape
    the package directory."""
    if not isinstance(path, str) or not path or path.startswith(('/', '\\')):
        return None
    joined = posixpath.normpath(posixpath.join(base, path.replace('\\', '/')))
    if joined.startswith('..') or joined.startswith('/'):
        return None
    if base and not (joined == base or joined.startswith(base + '/')):
        return None
    return joined


def _is_url(path: Any) -> bool:
    return isinstance(path, str) and path.split(':', 1)[0] in ('http', 'https')


def _open_zip(data: bytes) -> Tuple[zipfile.ZipFile, str, Dict[str, Any]]:
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise PackageImportError(
            'The file is not a valid .zip archive.') from None
    total = sum(info.file_size for info in archive.infolist())
    if total > _max_bytes():
        raise PackageImportError(
            'The archive expands to {} bytes, more than the {} byte limit.'
            .format(total, _max_bytes()))
    names = archive.namelist()
    candidates = [n for n in names
                  if posixpath.basename(n) == DESCRIPTOR_NAME
                  and n.count('/') <= 1 and not n.startswith('__MACOSX')]
    if len(candidates) != 1:
        raise PackageImportError(
            'The archive must contain exactly one datapackage.json, at its '
            'root or in a single top-level folder.')
    base = posixpath.dirname(candidates[0])
    try:
        descriptor = json.loads(archive.read(candidates[0]).decode('utf-8'))
    except (ValueError, UnicodeDecodeError):
        raise PackageImportError(
            'datapackage.json is not valid UTF-8 JSON.') from None
    return archive, base, descriptor


def parse_upload(upload: Any) -> Tuple[Optional[zipfile.ZipFile], str,
                                       Dict[str, Any]]:
    filename, data = _read_upload(upload)
    if filename.lower().endswith('.zip') or data[:4] == b'PK\x03\x04':
        return _open_zip(data)
    try:
        descriptor = json.loads(data.decode('utf-8'))
    except (ValueError, UnicodeDecodeError):
        raise PackageImportError(
            'Upload a datapackage.json (JSON) or a .zip containing one.'
        ) from None
    return None, '', descriptor


def plan_resources(descriptor: Dict[str, Any], ptype: registry.PackageType,
                   archive: Optional[zipfile.ZipFile], base: str
                   ) -> Tuple[List[Dict[str, Any]], List[str]]:
    """Work out what to create, without touching CKAN.

    Returns (plans, warnings). Each plan has name, role, template, format,
    and either ``member`` (a zip member) or ``url``.
    """
    if not isinstance(descriptor, dict) or not isinstance(
            descriptor.get('resources'), list) or not descriptor['resources']:
        raise PackageImportError('datapackage.json has no "resources" list.')
    names = set(archive.namelist()) if archive else set()
    plans, warnings = [], []
    for index, res in enumerate(descriptor['resources']):
        if not isinstance(res, dict):
            warnings.append('Resource #{} is not an object; skipped.'.format(
                index + 1))
            continue
        name = str(res.get('name') or 'resource-{}'.format(index + 1))
        path = res.get('path')
        if isinstance(path, list):
            warnings.append('Resource "{}" is split over several files, which '
                            'is not supported; skipped.'.format(name))
            continue
        if name in ptype.resources:
            role, template = name, ptype.template_key(name)
        else:
            if not ptype.supplementary_allowed:
                raise PackageImportError(
                    'Resource "{}" is not a role of {} and this type does '
                    'not allow supplementary files.'.format(name, ptype.title))
            role, template = registry.SUPPLEMENTARY, registry.SUPPLEMENTARY
            warnings.append('Resource "{}" is not a role of {}; imported as a '
                            'supplementary file.'.format(name, ptype.title))
        plan = {'name': name, 'role': role, 'template': template,
                'format': (res.get('format') or posixpath.splitext(
                    str(path or ''))[1].lstrip('.') or '').lower(),
                'description': res.get('description') or res.get('title')}
        if _is_url(path):
            plan['url'] = path
        elif archive is not None:
            member = _safe_member(base, path)
            if member is None or member not in names:
                raise PackageImportError(
                    'Resource "{}" points to "{}", which is not in the '
                    'archive.'.format(name, path))
            plan['member'] = member
        else:
            raise PackageImportError(
                'Resource "{}" has a local path ("{}"). Upload a .zip with '
                'the files, or use URLs in datapackage.json.'.format(
                    name, path))
        plans.append(plan)
    return plans, warnings


def _file_storage(name: str, payload: bytes) -> FileStorage:
    content_type = mimetypes.guess_type(name)[0] or 'application/octet-stream'
    return FileStorage(stream=io.BytesIO(payload), filename=name,
                       content_type=content_type)


def _child_context(context: Dict[str, Any]) -> Dict[str, Any]:
    child = {k: context[k] for k in ('model', 'session', 'user',
                                     'auth_user_obj') if k in context}
    # Force async resource validation (see plugin.set_create_mode): a sync
    # failure half-way through would leave a partial import. The package
    # check reports every file's problems together instead.
    child['rewi_import'] = True
    return child


def prefill(package_id: str, ptype: registry.PackageType,
            archive: Optional[zipfile.ZipFile], plans: List[Dict[str, Any]],
            lookup=None) -> List[str]:
    """Fill blank dataset fields from the archive's files (architecture.md
    4.7). Returns the fields written. Never raises: the import itself must
    not fail over a pre-fill."""
    from ckanext.rewi_schemas.packages import derive
    from ckanext.rewi_schemas.packages.jobs import (internal_context,
                                                    show_package)
    members = {plan['role']: plan['member'] for plan in plans
               if plan.get('member') and plan['role'] in ptype.resources}
    if archive is None or not members or not ptype.derive:
        return []
    try:
        with tempfile.TemporaryDirectory(prefix='rewi-import-') as tmp:
            paths = {}
            for role, member in members.items():
                path = os.path.join(tmp, '{}.csv'.format(len(paths)))
                with archive.open(member) as src, open(path, 'wb') as dst:
                    while True:
                        chunk = src.read(1 << 20)
                        if not chunk:
                            break
                        dst.write(chunk)
                paths[role] = path
            derived = derive.derive(ptype, paths, lookup)
        patch = derive.merge(show_package(package_id), derived)
        if not patch:
            return []
        toolkit.get_action('package_patch')(internal_context(),
                                            dict(patch, id=package_id))
    except toolkit.ValidationError as exc:
        log.warning('Pre-fill of %s rejected: %s', package_id,
                    exc.error_dict)
        return []
    except Exception:
        log.exception('Could not pre-fill %s from the imported package',
                      package_id)
        return []
    return [name for name in derive.FIELDS if name in patch]


def import_package(context: Dict[str, Any], package_id: str,
                   type_key: Optional[str], upload: Any) -> Dict[str, Any]:
    pkg = toolkit.get_action('package_show')(
        _child_context(context), {'id': package_id})
    current = pkg.get('rewi_package_type')
    type_key = type_key or current
    if type_key == registry.UNVALIDATED or not type_key:
        raise toolkit.ValidationError({'package_type': [
            'Choose a data package type; unvalidated datasets take plain '
            'file uploads instead.']})
    ptype = registry.get_type(type_key)
    if ptype is None:
        raise toolkit.ValidationError({'package_type': [
            'Unknown package type: {}'.format(type_key)]})

    archive, base, descriptor = parse_upload(upload)
    plans, warnings = plan_resources(descriptor, ptype, archive, base)

    if current != type_key:
        # Goes through package_patch so rewi_package_type_lock applies.
        toolkit.get_action('package_patch')(
            _child_context(context),
            {'id': pkg['id'], 'rewi_package_type': type_key})

    created = []
    for plan in plans:
        data = {
            'package_id': pkg['id'],
            'name': plan['name'],
            'description': plan.get('description') or '',
            'format': plan['format'].upper() if plan['format'] else '',
            'validation_template': plan['template'],
        }
        if 'url' in plan:
            data['url'] = plan['url']
        else:
            filename = posixpath.basename(plan['member'])
            data['url'] = filename
            data['upload'] = _file_storage(filename,
                                           archive.read(plan['member']))
        resource = toolkit.get_action('resource_create')(
            _child_context(context), data)
        created.append({'id': resource['id'], 'name': resource.get('name'),
                        'role': resource.get('rewi_resource_role'),
                        'validation_template':
                            resource.get('validation_template')})

    stripped = dict(descriptor)
    resource = toolkit.get_action('resource_create')(
        _child_context(context), {
            'package_id': pkg['id'],
            'name': DESCRIPTOR_NAME,
            'description': 'Descriptor supplied with the imported package.',
            'format': 'JSON',
            'url': DESCRIPTOR_NAME,
            'upload': _file_storage(DESCRIPTOR_NAME, json.dumps(
                stripped, indent=2).encode('utf-8')),
            'validation_template': registry.SUPPLEMENTARY,
        })
    created.append({'id': resource['id'], 'name': DESCRIPTOR_NAME,
                    'role': registry.SUPPLEMENTARY,
                    'validation_template': registry.SUPPLEMENTARY})
    filled = prefill(pkg['id'], ptype, archive, plans)
    return {'package_id': pkg['id'], 'package_type': type_key,
            'resources': created, 'warnings': warnings, 'filled': filled}
