# encoding: utf-8
"""Package-level validation job (architecture.md section 5.2).

``maybe_enqueue`` is called from the plugin's dataset and resource hooks.
It computes the data fingerprint and, when it differs from the last
recorded validation, enqueues ``validate_package`` on the ``evidence``
queue under the job id ``rewi-validate-<package_id>``. A newer fingerprint
replaces a job that has not started yet, which is the debounce: ten quick
uploads produce one package validation, not ten.

``validate_package`` then waits for per-resource validation to settle,
validates the files as one Data Package, appends a
``rewi_package_validation`` row, writes the status back onto the dataset
with ``context['rewi_internal'] = True`` (so the hooks do not fire again),
together with the fields a valid package fills from its data
(``derive.py``: blanks only), and notifies every ``IRewiPackageValidation``
implementer. The Warehouse
promotion job hangs off that notification.
"""
import logging
import os
import time
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

from sqlalchemy import event

import ckan.model as model
from ckan import plugins
from ckan.plugins import toolkit

from ckanext.rewi_schemas import registry
from ckanext.rewi_schemas.interfaces import IRewiPackageValidation
from ckanext.rewi_schemas.packages import derive
from ckanext.rewi_schemas.packages import model as pv_model
from ckanext.rewi_schemas.packages import validation
from ckanext.rewi_schemas.packages.fingerprint import compute_fingerprint

log = logging.getLogger(__name__)

QUEUE = 'evidence'
JOB_ID_PREFIX = 'rewi-validate-'

#: Resource validation states (ckanext-validation fork StatusTypes plus the
#: plain 'pending' some callers write) that mean "not finished yet".
PENDING_STATUSES = frozenset(['created', 'running', 'pending'])
#: rq states in which a job can still be replaced by a newer one.
REPLACEABLE_JOB_STATES = frozenset(['queued', 'deferred', 'scheduled'])

#: Keep in sync with plugin.declare_config_options.
RETRY_SECONDS_OPTION = 'rewi.validation.pending_retry_seconds'
MAX_ATTEMPTS_OPTION = 'rewi.validation.pending_max_attempts'
JOB_TIMEOUT_OPTION = 'rewi.validation.package_job_timeout'
LIMIT_ERRORS_OPTION = 'rewi.validation.package_limit_errors'


def _config_int(key: str, default: int) -> int:
    try:
        return int(toolkit.config.get(key) or default)
    except (TypeError, ValueError):
        return default


def job_id_for(package_id: str) -> str:
    return JOB_ID_PREFIX + package_id


def internal_context() -> Dict[str, Any]:
    """Context for writes made by the pipeline itself.

    ``rewi_internal`` stops our own hooks re-enqueueing, and tells
    ckanext-validation (through can_validate) not to re-validate every
    resource just because a status field changed.
    """
    site_user = toolkit.get_action('get_site_user')({'ignore_auth': True}, {})
    return {'user': site_user['name'], 'ignore_auth': True,
            'rewi_internal': True, 'use_cache': False}


def show_package(package_id: str) -> Dict[str, Any]:
    """package_show as the site user, bypassing the search-index cache so
    the fingerprint is computed from the database."""
    return toolkit.get_action('package_show')(
        internal_context(), {'id': package_id})


# -- enqueueing --------------------------------------------------------------

def _existing_job(job_id: str):
    from ckan.lib import jobs as ckan_jobs
    try:
        return ckan_jobs.job_from_id(job_id)
    except KeyError:
        return None


def enqueue_validation(package_id: str, fingerprint: str,
                       attempt: int = 0) -> Optional[str]:
    """Enqueue validate_package, replacing a queued job for the same
    dataset. Returns the job id used."""
    job_id = job_id_for(package_id)
    if attempt:
        # A retry is enqueued by the running job itself, so it needs its own
        # id: reusing the running job's id would let rq's bookkeeping for
        # the finishing job overwrite the new one.
        job_id = '{}-retry{}'.format(job_id, attempt)
    else:
        try:
            existing = _existing_job(job_id)
            if existing is not None:
                state = str(getattr(existing.get_status(), 'value',
                                    existing.get_status()))
                if state in REPLACEABLE_JOB_STATES:
                    existing.delete()
                elif state == 'started':
                    job_id = '{}-{}'.format(job_id, fingerprint[:12])
        except Exception:
            # Redis hiccups must never break a dataset save; at worst the
            # job runs twice and the second one is a no-op.
            log.warning('Could not inspect job %s', job_id, exc_info=True)
    toolkit.enqueue_job(
        validate_package, [package_id, fingerprint], {'attempt': attempt},
        title='Package validation {}'.format(package_id),
        queue=QUEUE,
        # 'timeout' is the key ckan.lib.jobs.enqueue_job itself fills from
        # ckan.jobs.timeout; the rq in the CKAN 2.11 image rejects the
        # newer 'job_timeout' spelling in enqueue_call.
        rq_kwargs={'job_id': job_id,
                   'timeout': _config_int(JOB_TIMEOUT_OPTION, 1800)})
    log.info('Enqueued package validation %s (fingerprint %s)',
             job_id, fingerprint)
    return job_id


def _after_commit(callback) -> None:
    """Run ``callback`` once the current transaction commits.

    The dataset hooks (after_dataset_create/update, after_resource_delete)
    fire before CKAN commits. Enqueueing there would let a fast worker read
    the old rows, see a stale fingerprint and exit; nothing would then
    re-trigger validation. If the transaction rolls back the listener dies
    with the request's session.
    """
    event.listen(model.Session(), 'after_commit',
                 lambda session: callback(), once=True)


def maybe_enqueue(context: Dict[str, Any], package_id: str,
                  defer: bool = False) -> Optional[str]:
    """Enqueue package validation if the dataset's data changed.

    Returns the fingerprint that was (or will be) enqueued, else None.
    """
    if context.get('rewi_internal') or not package_id:
        return None
    try:
        pkg = show_package(package_id)
    except toolkit.ObjectNotFound:
        return None
    if pkg.get('state') == 'deleted':
        return None
    ptype = registry.get_type(pkg.get('rewi_package_type'))
    if ptype is None:
        # unvalidated, untyped or a type that failed to load: nothing to do.
        return None
    fingerprint = compute_fingerprint(pkg)

    # Several hooks fire for one user action (resource_update ->
    # package_update -> after_dataset_update, then after_resource_update);
    # only the first needs to enqueue.
    seen = context.setdefault('_rewi_enqueued', {})
    if seen.get(pkg['id']) == fingerprint:
        return fingerprint
    last = pv_model.latest(pkg['id'])
    if last is not None and last.fingerprint == fingerprint:
        return None
    if last is None and not has_data_resources(pkg):
        # A dataset that has just been created (stage 1 of the form) has no
        # files yet. Validating it would only record a "required resource
        # missing" failure; it stays 'pending' until the first data file.
        return None
    seen[pkg['id']] = fingerprint

    def enqueue():
        try:
            enqueue_validation(pkg['id'], fingerprint)
        except Exception:
            log.exception('Could not enqueue package validation for %s',
                          pkg['id'])

    if defer:
        _after_commit(enqueue)
    else:
        enqueue()
    return fingerprint


# -- the job -----------------------------------------------------------------

def resource_role(resource: Dict[str, Any]) -> Optional[str]:
    """Role from rewi_resource_role, else derived from the template key
    (resources saved before roles existed)."""
    role = resource.get('rewi_resource_role')
    if role:
        return role
    key = resource.get('validation_template')
    if not key:
        return None
    try:
        return registry.resolve_template(key)[1]
    except registry.UnknownTemplateError:
        return None


def has_data_resources(pkg: Dict[str, Any]) -> bool:
    """True when at least one active resource plays a data role."""
    return any(resource_role(res) not in registry.BLOB_ROLES
               and resource_role(res) is not None
               for res in pkg.get('resources') or []
               if res.get('state', 'active') == 'active')


def _pending(resource: Dict[str, Any]) -> bool:
    if resource.get('validation_status') in PENDING_STATUSES:
        return True
    try:
        result = toolkit.get_action('resource_validation_show')(
            {'ignore_auth': True}, {'resource_id': resource['id']})
    except (KeyError, toolkit.ObjectNotFound):
        # validation plugin not loaded, or no async run was ever queued.
        return False
    except Exception:
        log.debug('resource_validation_show failed for %s', resource['id'],
                  exc_info=True)
        return False
    return (result or {}).get('status') in PENDING_STATUSES


def pending_resources(pkg: Dict[str, Any]) -> List[str]:
    return [res['id'] for res in pkg.get('resources') or []
            if resource_role(res) not in registry.BLOB_ROLES
            and resource_role(res) is not None and _pending(res)]


def _format_of(resource: Dict[str, Any], ptype, role: str) -> str:
    fmt = (resource.get('format') or '').strip().lower()
    if not fmt:
        ext = os.path.splitext(urlparse(resource.get('url') or '').path)[1]
        fmt = ext.lstrip('.').lower()
    if not fmt and role in ptype.resources:
        fmt = ptype.resources[role].formats[0]
    return fmt


def local_path(resource: Dict[str, Any]) -> str:
    """Filestore path for uploads, else the URL (frictionless reads both).

    Uses CKAN's own uploader, so the path is exactly where ckanext-validation
    and the Warehouse archiver read from.
    """
    if resource.get('url_type') == 'upload':
        from ckan.lib import uploader
        upload = uploader.get_resource_uploader(resource)
        if isinstance(upload, uploader.ResourceUpload):
            return upload.get_path(resource['id'])
    return resource.get('url') or ''


def resource_files(pkg: Dict[str, Any], ptype) -> List[validation.ResourceFile]:
    files = []
    for res in pkg.get('resources') or []:
        role = resource_role(res)
        files.append(validation.ResourceFile(
            resource_id=res['id'], role=role, path=local_path(res),
            format=_format_of(res, ptype, role or ''),
            name=res.get('name') or res['id']))
    return files


def package_metadata(pkg: Dict[str, Any]) -> Dict[str, Any]:
    """Data Package metadata derived from the dataset, for the profile
    check. Only keys we can fill honestly are set; the rest surface as
    profile warnings."""
    import json
    meta: Dict[str, Any] = {
        'name': validation.package_name(pkg.get('name')),
        'id': pkg.get('id'),
        'title': pkg.get('title'),
        'description': pkg.get('notes'),
        'version': pkg.get('version'),
        'homepage': pkg.get('url'),
        'keywords': [t['name'] for t in pkg.get('tags') or []],
    }
    if pkg.get('metadata_created'):
        created = pkg['metadata_created']
        meta['created'] = created if created.endswith('Z') else created + 'Z'
    if pkg.get('license_id'):
        meta['licenses'] = [{'name': pkg['license_id'],
                             'title': pkg.get('license_title'),
                             'path': pkg.get('license_url')}]
    contributors = []
    for name_key, email_key, role in (('author', 'author_email', 'principalInvestigator'),
                                      ('maintainer', 'maintainer_email', 'contact'),
                                      ('contact_name', 'contact_email', 'contact')):
        if pkg.get(name_key):
            contributors.append({'title': pkg[name_key],
                                 'email': pkg.get(email_key), 'role': role})
    org = pkg.get('organization') or {}
    if org.get('title'):
        contributors.append({'title': org['title'], 'role': 'rightsHolder'})
    if contributors:
        meta['contributors'] = [{k: v for k, v in c.items() if v}
                                for c in contributors]
    if pkg.get('temporal_start'):
        meta['temporal'] = {'start': pkg['temporal_start'],
                            'end': pkg.get('temporal_end') or
                            pkg['temporal_start']}
    if pkg.get('spatial'):
        try:
            meta['spatial'] = json.loads(pkg['spatial'])
        except (TypeError, ValueError):
            pass
    return {k: v for k, v in meta.items() if v not in (None, '', [])}


def notify(package_id: str, status: str, fingerprint: str,
           report: Dict[str, Any]) -> None:
    for plugin in plugins.PluginImplementations(IRewiPackageValidation):
        try:
            plugin.after_package_validation(package_id, status, fingerprint,
                                            report)
        except Exception:
            log.exception('after_package_validation failed in %r', plugin)


def derived_patch(package_id: str, ptype,
                  files: List[validation.ResourceFile],
                  lookup: Optional[derive.FacilityLookup] = None
                  ) -> Dict[str, Any]:
    """The fields a valid package fills from its files (architecture.md
    4.7), merged blanks-only onto the dataset as it is now. Never raises:
    a problem here must not lose the validation verdict."""
    try:
        by_role = validation.partition_files(ptype, files)[0]
        derived = derive.derive(ptype, {role: res.path
                                        for role, res in by_role.items()},
                                lookup)
        if not derived.fields:
            return {}
        return derive.merge(show_package(package_id), derived)
    except Exception:
        log.exception('Could not derive dataset fields for %s', package_id)
        return {}


def _write_status(package_id: str, status: str, validated_at: str,
                  extra: Optional[Dict[str, Any]] = None) -> None:
    patch = {
        'id': package_id,
        'rewi_package_validation_status': status,
        'rewi_package_validated_at': validated_at,
    }
    try:
        toolkit.get_action('package_patch')(internal_context(),
                                            dict(patch, **(extra or {})))
        return
    except toolkit.ValidationError as exc:
        if not extra:
            # The history row is already committed, so the verdict is not
            # lost; the dataset simply fails its own schema (e.g. a field
            # made required after it was created) and needs an owner edit.
            log.error('Could not record validation status on %s: %s',
                      package_id, exc.error_dict)
            return
        log.error('Derived fields for %s rejected: %s', package_id,
                  exc.error_dict)
    _write_status(package_id, status, validated_at)


def validate_package(package_id: str, fingerprint: str,
                     attempt: int = 0) -> Optional[Dict[str, Any]]:
    """The ``evidence`` queue job. Returns the report (for tests and the
    CLI), or None when the job had nothing to do."""
    try:
        pkg = show_package(package_id)
    except toolkit.ObjectNotFound:
        log.info('Package %s no longer exists; skipping validation',
                 package_id)
        return None
    if pkg.get('state') == 'deleted':
        return None
    ptype = registry.get_type(pkg.get('rewi_package_type'))
    if ptype is None:
        return None

    current = compute_fingerprint(pkg)
    if current != fingerprint:
        log.info('Package %s changed since job was queued (%s -> %s); a '
                 'newer job will validate it', package_id, fingerprint,
                 current)
        return None

    pending = pending_resources(pkg)
    if pending:
        _retry(package_id, fingerprint, attempt, pending)
        return None

    files = resource_files(pkg, ptype)
    report = validation.validate_files(
        ptype, files,
        metadata=package_metadata(pkg), checks=registry.CHECKS,
        limit_errors=_config_int(LIMIT_ERRORS_OPTION, 1000),
        name=pkg.get('name'))
    status = report['status']

    row = pv_model.record(
        package_id=pkg['id'], fingerprint=fingerprint,
        package_type=ptype.key, type_version=ptype.version,
        status=status, report=report,
        activity_id=pv_model.latest_activity_id(pkg['id']))
    # Only a valid package fills fields: invalid data would fill them with
    # values the owner then has to clean up.
    extra = (derived_patch(pkg['id'], ptype, files)
             if status == validation.SUCCESS else {})
    _write_status(pkg['id'], status, row.created.isoformat(), extra)
    notify(pkg['id'], status, fingerprint, report)
    log.info('Package %s validated as %s (%s)', pkg['id'], status,
             fingerprint)
    return report


def _retry(package_id: str, fingerprint: str, attempt: int,
           pending: List[str]) -> None:
    """Wait, then re-enqueue.

    CKAN 2.11's ``ckan jobs worker`` runs without an rq scheduler, so
    ``enqueue_in`` would never fire; the job sleeps briefly instead. This is
    only a safety net: the normal trigger is ckanext-validation's
    resource_patch of validation_status when the async run finishes, which
    changes the fingerprint and enqueues a fresh job.
    """
    max_attempts = _config_int(MAX_ATTEMPTS_OPTION, 40)
    if attempt >= max_attempts:
        log.warning('Package %s: resources %s still pending after %d '
                    'attempts; giving up until the next change',
                    package_id, pending, attempt)
        return
    time.sleep(_config_int(RETRY_SECONDS_OPTION, 15))
    enqueue_validation(package_id, fingerprint, attempt + 1)
