# encoding: utf-8
"""``evidence`` queue jobs of the Warehouse: promotion, retraction, blob
hashing and replays (architecture.md 5.2-5.4).

- :func:`promote_package` is enqueued by the plugin's
  ``after_package_validation`` when a package validated successfully with a
  fingerprint the Warehouse has not loaded yet. It runs loader.run_load and
  then step 7 of architecture.md 5.3: merges ``rewi_states``, ``rewi_taxa``
  and ``temporal_start`` / ``temporal_end`` into the dataset with the
  blanks-only rule of ``packages.derive.merge`` (an owner's value is never
  overwritten), re-checks the data's facility codes (a facility package's
  codes are known only now), and writes the data's extent as ``spatial``
  (generalised by component access's validator) and
  ``rewi_warehouse_load_id``, all with ``context['rewi_internal']``, so no
  hook re-validates or re-promotes.
- :func:`retract_package` follows a dataset deletion.
- :func:`hash_blob` records the sha256 of an unvalidated or supplementary
  upload in ``lineage.unvalidated_blob`` (never parsing it, R10).
- :func:`rebuild` replays the latest succeeded load of a package from the
  input archive.

Every load, failure and retraction is written to ``rewi_audit`` through
component access's ``write_audit`` (``warehouse.load`` / ``warehouse.fail``
/ ``warehouse.retract``), when that plugin is installed.
"""
import importlib.util
import json
import logging
import os
import uuid
from typing import Any, Dict, Iterable, List, Optional

import sqlalchemy as sa

import ckan.model as model
from ckan.plugins import toolkit

from ckanext.rewi_schemas import registry
from ckanext.rewi_schemas.warehouse import archive as wh_archive
from ckanext.rewi_schemas.warehouse import catalog, db, loader, taxa
from ckanext.rewi_schemas.warehouse import config as wh_config

log = logging.getLogger(__name__)

QUEUE = wh_config.QUEUE
REPLACEABLE_JOB_STATES = frozenset(['queued', 'deferred', 'scheduled'])
AUDIT_LOAD = 'warehouse.load'
AUDIT_FAIL = 'warehouse.fail'
AUDIT_RETRACT = 'warehouse.retract'


# -- CKAN access ----------------------------------------------------------------

def internal_context() -> Dict[str, Any]:
    """Site user, ignore_auth and ``rewi_internal`` (component packages'
    shared definition), so our writes trigger no validation."""
    from ckanext.rewi_schemas.packages.jobs import internal_context as ctx
    return ctx()


def show_package(package_id: str) -> Optional[Dict[str, Any]]:
    try:
        return toolkit.get_action('package_show')(internal_context(),
                                                  {'id': package_id})
    except toolkit.ObjectNotFound:
        return None


def resolve_package_id(ref: str) -> Optional[str]:
    """A dataset/project id from an id or a name (old links)."""
    pkg = model.Package.get(ref) if ref else None
    return pkg.id if pkg is not None else None


def package_info(pkg: Dict[str, Any]) -> loader.PackageInfo:
    info = loader.PackageInfo.from_dict(pkg)
    if pkg.get('research_project') and not info.research_project_id:
        info.research_project_id = resolve_package_id(pkg['research_project'])
    return info


def input_files(pkg: Dict[str, Any]) -> List[loader.InputFile]:
    """The dataset's resources as loader inputs (local filestore paths for
    uploads, URLs for links), using component packages' role rules."""
    from ckanext.rewi_schemas.packages import jobs as package_jobs
    files = []
    for res in pkg.get('resources') or []:
        if res.get('state', 'active') != 'active':
            continue
        role = package_jobs.resource_role(res)
        if not role or role in registry.BLOB_ROLES:
            continue
        files.append(loader.InputFile(
            resource_id=res['id'], role=role,
            path=package_jobs.local_path(res),
            format=(res.get('format') or 'csv').strip().lower() or 'csv',
            name=res.get('name') or '',
            size=_int(res.get('size')),
            last_modified=res.get('last_modified') or res.get('created'),
            validation_status=res.get('validation_status')))
    return files


def _int(value) -> Optional[int]:
    try:
        return int(value) if value not in (None, '') else None
    except (TypeError, ValueError):
        return None


def taxon_fetcher(settings: wh_config.Settings):
    if not settings.gbif_enabled:
        return None
    return taxa.gbif_fetcher(settings.gbif_match_url, settings.gbif_timeout)


def audit(action: str, pkg: Optional[Dict[str, Any]], package_id: str,
          detail: Dict[str, Any]) -> None:
    """rewi_audit row through component access, if it is installed. The
    actor is the site user: the pipeline acts on the uploader's behalf."""
    try:
        from ckanext.rewi_schemas.access.audit import write_audit
    except ImportError:
        log.info('rewi_audit unavailable; %s %s not audited', action,
                 package_id)
        return
    try:
        site_user = toolkit.get_action('get_site_user')(
            {'ignore_auth': True}, {})
        write_audit(site_user.get('id'), action, 'package', package_id,
                    (pkg or {}).get('owner_org'),
                    json.loads(json.dumps(detail, default=str)))
    except Exception:
        model.Session.rollback()
        log.exception('Could not audit %s for %s', action, package_id)


# -- enqueueing -------------------------------------------------------------------

def _existing_job(job_id: str):
    from ckan.lib import jobs as ckan_jobs
    try:
        return ckan_jobs.job_from_id(job_id)
    except KeyError:
        return None


def enqueue(fn, args: List[Any], job_id: str, title: str,
            timeout: Optional[int] = None) -> str:
    """Enqueue on ``evidence``, replacing a not-yet-started job with the
    same id (the debounce: ten saves, one job)."""
    try:
        existing = _existing_job(job_id)
        if existing is not None:
            state = str(getattr(existing.get_status(), 'value',
                                existing.get_status()))
            if state in REPLACEABLE_JOB_STATES:
                existing.delete()
            elif state == 'started':
                # The running job works on older data; queue a fresh one
                # beside it rather than reusing its id.
                job_id = '{}-{}'.format(job_id, uuid.uuid4().hex[:8])
    except Exception:
        log.warning('Could not inspect job %s', job_id, exc_info=True)
    rq_kwargs = {'job_id': job_id}
    if timeout:
        rq_kwargs['timeout'] = timeout
    toolkit.enqueue_job(fn, args, title=title, queue=QUEUE,
                        rq_kwargs=rq_kwargs)
    return job_id


def enqueue_promotion(package_id: str, fingerprint: str) -> str:
    return enqueue(promote_package, [package_id, fingerprint],
                   wh_config.PROMOTE_JOB_PREFIX + package_id,
                   'Warehouse promotion {}'.format(package_id),
                   wh_config.int_option(wh_config.PREFIX +
                                        'promote_job_timeout'))


def enqueue_retraction(package_id: str) -> str:
    return enqueue(retract_package, [package_id],
                   wh_config.RETRACT_JOB_PREFIX + package_id,
                   'Warehouse retraction {}'.format(package_id))


def enqueue_blob_hash(resource_id: str) -> str:
    return enqueue(hash_blob, [resource_id],
                   wh_config.BLOB_JOB_PREFIX + resource_id,
                   'Unvalidated file hash {}'.format(resource_id))


def enqueue_mart_refresh() -> bool:
    """Ask component insights to refresh its marts (debounced job id
    ``rewi-marts``). A no-op when insights is not installed: the Warehouse
    must work without it."""
    module = wh_config.MARTS_JOB.rsplit('.', 1)[0]
    try:
        if importlib.util.find_spec(module) is None:
            return False
    except (ImportError, ValueError):
        return False
    try:
        toolkit.enqueue_job(wh_config.MARTS_JOB, queue=QUEUE,
                            rq_kwargs={'job_id': wh_config.MARTS_JOB_ID})
        return True
    except Exception:
        log.warning('Could not enqueue the mart refresh', exc_info=True)
        return False


# -- jobs -------------------------------------------------------------------------

def last_loaded_fingerprint(package_id: str) -> Optional[str]:
    load = loader.latest_load(db.get_engine('loader'), package_id)
    return load.get('fingerprint') if load else None


def area_follows_data(pkg: Dict[str, Any]) -> bool:
    """Whether a load may set the dataset's study area to the data's
    extent. An area the owner uploaded or drew always wins
    (``rewi_spatial_source``); one saved before that field existed counts
    as the owner's unless an earlier load wrote it."""
    source = pkg.get('rewi_spatial_source')
    if source:
        return source == 'data'
    return not pkg.get('spatial') or bool(pkg.get('rewi_warehouse_load_id'))


def derived_from_load(pkg: Dict[str, Any], result: loader.LoadResult,
                      ptype=None):
    """What the load learned, as a ``derive.Derived``: the states from the
    1:500k ``core.us_state``, the taxa as matched scientific names, the time
    span and, for types that derive ``rewi_facilities``, the data's
    facility codes checked again now that the load may have added them.
    A value the load did not find is not spoken for, so an empty result
    never clears a note from package validation."""
    from ckanext.rewi_schemas.packages import derive
    derived = derive.Derived()
    for name, value in ((derive.STATES, result.states),
                        (derive.TAXA, result.taxa),
                        (derive.START, result.temporal_start),
                        (derive.END, result.temporal_end)):
        if value:
            derived.values[name] = value
            derived.fields.add(name)
    if ptype is not None and 'rewi_facilities' in (ptype.derive or {}):
        paths = {item.role: item.path for item in input_files(pkg)}
        try:
            derived.add(derive.derive(ptype, paths,
                                      keys=['rewi_facilities']))
        except Exception:
            log.exception('Could not re-check facilities of %s', pkg['id'])
    return derived


def write_back(pkg: Dict[str, Any], result: loader.LoadResult,
               ptype=None) -> None:
    """Step 7: what the load learned, onto the CKAN dataset. Descriptive
    fields go through ``derive.merge`` (blanks only)."""
    from ckanext.rewi_schemas.packages import derive
    patch: Dict[str, Any] = {'id': pkg['id'],
                             'rewi_warehouse_load_id': str(result.load_id)}
    # The load ran for a while: merge onto the dataset as it is now.
    pkg = show_package(pkg['id']) or pkg
    patch.update(derive.merge(pkg, derived_from_load(pkg, result, ptype)))
    if result.extent and area_follows_data(pkg):
        # The access validator rewi_generalize_spatial keeps this as
        # rewi_spatial_exact and publishes only its county/state boxes.
        patch['spatial'] = result.extent
        patch['rewi_spatial_source'] = 'data'
    try:
        # The validation fork's chained package_patch returns None: never
        # use its return value.
        toolkit.get_action('package_patch')(internal_context(), patch)
    except toolkit.ValidationError as exc:
        log.error('Warehouse write-back to %s rejected: %s', pkg['id'],
                  exc.error_dict)
        retry = {k: v for k, v in patch.items()
                 if k in ('id', 'rewi_warehouse_load_id')}
        try:
            toolkit.get_action('package_patch')(internal_context(), retry)
        except toolkit.ValidationError:
            log.error('Could not record load %s on %s', result.load_id,
                      pkg['id'])


def promote_package(package_id: str, fingerprint: str
                    ) -> Optional[Dict[str, Any]]:
    """The promotion job (architecture.md 5.3). Returns the LoadResult as a
    dict, or None when there was nothing to do."""
    pkg = show_package(package_id)
    if pkg is None or pkg.get('state') == 'deleted':
        log.info('Package %s is gone; nothing to promote', package_id)
        return None
    from ckanext.rewi_schemas.packages.fingerprint import compute_fingerprint
    from ckanext.rewi_schemas.packages import model as pv_model
    current = compute_fingerprint(pkg)
    if current != fingerprint:
        log.info('Package %s changed since validation (%s -> %s); the next '
                 'validation will promote it', package_id, fingerprint,
                 current)
        return None
    latest = pv_model.latest(pkg['id'])
    if latest is None or latest.fingerprint != fingerprint \
            or latest.status != 'success':
        log.info('Package %s has no successful validation of %s', package_id,
                 fingerprint)
        return None
    ptype = registry.get_type(pkg.get('rewi_package_type'))
    request = loader.LoadRequest(
        package=package_info(pkg), ptype=ptype, files=input_files(pkg),
        fingerprint=fingerprint, triggered_by='validation',
        ckan_activity_id=latest.activity_id
        or pv_model.latest_activity_id(pkg['id']))
    return _run(pkg, request)


def _run(pkg: Dict[str, Any], request: loader.LoadRequest
         ) -> Optional[Dict[str, Any]]:
    settings = wh_config.settings()
    try:
        result = loader.run_load(db.get_engine('loader'), request, settings,
                                 taxon_fetcher(settings))
    except loader.LoadRefused as exc:
        log.warning('Promotion of %s refused: %s', pkg['id'], exc)
        audit(AUDIT_FAIL, pkg, pkg['id'], {'refused': str(exc)})
        return None
    detail = {'load_id': result.load_id, 'status': result.status,
              'fingerprint': request.fingerprint,
              'triggered_by': request.triggered_by,
              'row_counts': result.row_counts,
              'facility_matches': result.facility_matches,
              'warnings': result.warnings[:20]}
    if result.status == 'succeeded':
        write_back(pkg, result, request.ptype)
        audit(AUDIT_LOAD, pkg, pkg['id'], detail)
        enqueue_mart_refresh()
    else:
        # The previous load stays current (architecture.md 5.2, step 5).
        audit(AUDIT_FAIL, pkg, pkg['id'], dict(detail, error=result.error))
    return result.to_dict()


def _type_of_last_load(package_id: str):
    with db.get_engine('loader').connect() as conn:
        key = conn.execute(sa.text(
            'SELECT package_type FROM lineage.load_run WHERE package_id = '
            'CAST(:p AS uuid) ORDER BY load_id DESC LIMIT 1'),
            {'p': package_id}).scalar()
    return registry.get_type(key) if key else None


def retract_package(package_id: str) -> Dict[str, int]:
    """Delete a deleted dataset's rows and mark its loads retracted."""
    engine = db.get_engine('loader')
    deleted = loader.retract(engine, package_id,
                             _type_of_last_load(package_id))
    pkg_obj = model.Package.get(package_id)
    pkg = {'owner_org': pkg_obj.owner_org} if pkg_obj is not None else None
    if any(deleted.values()):
        audit(AUDIT_RETRACT, pkg, package_id, {'deleted': deleted})
        enqueue_mart_refresh()
    log.info('Retracted %s: %s', package_id, deleted)
    return deleted


def hash_blob(resource_id: str) -> Optional[str]:
    """sha256 of an uploaded unvalidated/supplementary file."""
    from ckanext.rewi_schemas.packages.jobs import local_path
    try:
        res = toolkit.get_action('resource_show')(internal_context(),
                                                  {'id': resource_id})
    except toolkit.ObjectNotFound:
        return None
    if res.get('url_type') != 'upload':
        return None
    path = local_path(res)
    try:
        digest = wh_archive.sha256_of(path)
        size = os.path.getsize(path)
    except OSError:
        log.warning('Cannot read %s for hashing', path)
        return None
    with db.get_engine('loader').begin() as conn:
        catalog.record_blob_hash(conn, resource_id, digest, size)
    return digest


def rebuild(package_id: Optional[str] = None) -> Dict[str, str]:
    """Replay the latest succeeded load of one package (or of every
    package) from the archive. Returns package_id -> new status."""
    engine = db.get_engine('loader')
    with engine.connect() as conn:
        if package_id:
            ids = [resolve_package_id(package_id) or package_id]
        else:
            ids = [r[0] for r in conn.execute(sa.text(
                "SELECT DISTINCT package_id::text FROM lineage.load_run "
                "WHERE status = 'succeeded' ORDER BY 1"))]
    outcome = {}
    for pid in ids:
        load = loader.latest_load(engine, pid)
        pkg = show_package(pid)
        if load is None or pkg is None or pkg.get('state') == 'deleted':
            outcome[pid] = 'skipped'
            continue
        ptype = registry.get_type(load['package_type'])
        try:
            request = loader.replay_request(engine, package_info(pkg), ptype,
                                            load)
        except loader.LoadError as exc:
            outcome[pid] = 'failed: {}'.format(exc)
            continue
        result = _run(pkg, request)
        outcome[pid] = (result or {}).get('status', 'refused')
    return outcome


# -- catalog mirror -------------------------------------------------------------

def sync_record(conn, pkg: Dict[str, Any]) -> Dict[str, Any]:
    """Mirror one CKAN record; returns what follow-up jobs are needed."""
    outcome = {'refresh_marts': False, 'hash': [], 'retract': False}
    if pkg.get('state') == 'deleted':
        catalog.delete_record(conn, pkg['id'])
        outcome['retract'] = pkg.get('type', 'dataset') == 'dataset'
        outcome['refresh_marts'] = True
        return outcome
    if pkg.get('organization'):
        catalog.upsert_organization(conn, pkg['organization'])
    kind = pkg.get('type') or 'dataset'
    if kind == 'project':
        catalog.upsert_project(conn, pkg)
    elif kind == 'paper':
        catalog.upsert_paper(conn, pkg, resolve_package_id)
    else:
        row = catalog.package_row(pkg, resolve_package_id)
        previous = catalog.upsert_package(conn, row)
        outcome['refresh_marts'] = catalog.aggregates_changed(previous, row)
        outcome['hash'] = catalog.sync_blobs(conn, pkg)
    return outcome


def follow_up(outcome: Dict[str, Any], package_id: str) -> None:
    for resource_id in outcome.get('hash') or []:
        try:
            enqueue_blob_hash(resource_id)
        except Exception:
            log.warning('Could not enqueue hashing of %s', resource_id,
                        exc_info=True)
    if outcome.get('retract'):
        try:
            enqueue_retraction(package_id)
        except Exception:
            log.warning('Could not enqueue retraction of %s', package_id,
                        exc_info=True)
    if outcome.get('refresh_marts'):
        enqueue_mart_refresh()


def sync_catalog(package_ids: Optional[Iterable[str]] = None,
                 full: bool = False) -> Dict[str, int]:
    """Re-mirror CKAN into catalog.* (``ckan rewi-warehouse sync-catalog``).

    ``full`` also retracts Warehouse rows of datasets CKAN no longer has
    (purged) or has deleted, so the mirror and the facts converge nightly.
    """
    engine = db.get_engine('loader')
    query = model.Session.query(model.Package.id).filter(
        model.Package.type.in_(['dataset', 'project', 'paper']))
    if package_ids:
        ids = [resolve_package_id(p) or p for p in package_ids]
    else:
        ids = [row[0] for row in query.all()]
    stats = {'synced': 0, 'deleted': 0, 'retracted': 0, 'failed': 0}
    for pid in ids:
        pkg = show_package(pid)
        if pkg is None:
            pkg = {'id': pid, 'state': 'deleted', 'type': 'dataset'}
        try:
            with engine.begin() as conn:
                outcome = sync_record(conn, pkg)
        except Exception:
            stats['failed'] += 1
            log.exception('Catalog sync of %s failed', pid)
            continue
        if pkg.get('state') == 'deleted':
            stats['deleted'] += 1
            if outcome['retract'] and full:
                retract_package(pid)
                stats['retracted'] += 1
        else:
            stats['synced'] += 1
            for resource_id in outcome['hash']:
                hash_blob(resource_id)
    if full and not package_ids:
        known = set(ids)
        with engine.connect() as conn:
            mirrored = [r[0] for r in conn.execute(sa.text(
                'SELECT id::text FROM catalog.package UNION SELECT '
                'package_id::text FROM lineage.load_run WHERE status = '
                "'succeeded' UNION SELECT id::text FROM catalog.project "
                'UNION SELECT id::text FROM catalog.paper'))]
        for pid in mirrored:
            if pid in known:
                continue
            with engine.begin() as conn:
                catalog.delete_record(conn, pid)
            retract_package(pid)
            stats['retracted'] += 1
    return stats
