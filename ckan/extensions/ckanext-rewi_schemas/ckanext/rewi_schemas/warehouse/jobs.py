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
- :func:`withdraw_package` follows a dataset that stopped contributing or
  went under embargo: its rows go, its catalog row stays (architecture.md
  5.3 step 10, 6.7). :func:`follow_eligibility` decides, after every save,
  whether a dataset now needs promoting or withdrawing; the nightly
  ``sync-catalog --full`` does the same for every dataset
  (:func:`reconcile_action`), with the rules of eligibility.py.
- :func:`hash_blob` records the sha256 of an unvalidated or supplementary
  upload in ``lineage.unvalidated_blob`` (never parsing it, R10).
- :func:`rebuild` replays the latest succeeded load of a package from the
  input archive.

Every load, failure, retraction and withdrawal is written to ``rewi_audit``
through component access's ``write_audit`` (``warehouse.load`` /
``warehouse.fail`` / ``warehouse.retract`` / ``warehouse.withdraw``), when
that plugin is installed.
"""
import importlib.util
import json
import logging
import os
import uuid
from typing import Any, Dict, Iterable, List, Optional, Tuple

import sqlalchemy as sa

import ckan.model as model
from ckan.plugins import toolkit

from ckanext.rewi_schemas import registry
from ckanext.rewi_schemas.warehouse import archive as wh_archive
from ckanext.rewi_schemas.warehouse import catalog, db, eligibility, loader
from ckanext.rewi_schemas.warehouse import taxa
from ckanext.rewi_schemas.warehouse import config as wh_config

log = logging.getLogger(__name__)

QUEUE = wh_config.QUEUE
REPLACEABLE_JOB_STATES = frozenset(['queued', 'deferred', 'scheduled'])
AUDIT_LOAD = 'warehouse.load'
AUDIT_FAIL = 'warehouse.fail'
AUDIT_RETRACT = 'warehouse.retract'
AUDIT_WITHDRAW = 'warehouse.withdraw'
PROMOTE = 'promote'
WITHDRAW = 'withdraw'


# -- CKAN access ----------------------------------------------------------------

def internal_context() -> Dict[str, Any]:
    """Site user, ignore_auth and ``rewi_internal`` (component packages'
    shared definition), so our writes trigger no validation."""
    from ckanext.rewi_schemas.packages.jobs import internal_context as ctx
    return ctx()


def show_package(package_id: str) -> Optional[Dict[str, Any]]:
    """package_show as the site, with ``organization.rewi_hidden`` added
    (access/hidden_orgs.py; package_show's organization has no extras) for
    the catalog mirror. Read here, inside CKAN's transaction: the mirror
    itself runs after the commit, when CKAN's session must not be used."""
    try:
        pkg = toolkit.get_action('package_show')(internal_context(),
                                                 {'id': package_id})
    except toolkit.ObjectNotFound:
        return None
    org = pkg.get('organization')
    if isinstance(org, dict) and org.get('id'):
        try:
            from ckanext.rewi_schemas.access import hidden_orgs
            pkg['organization'] = dict(
                org, rewi_hidden=hidden_orgs.is_hidden(org['id']))
        except Exception:  # noqa: BLE001 - rewi_access not loaded
            pass
    return pkg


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


def enqueue_withdrawal(package_id: str, reason: Optional[str] = None
                       ) -> str:
    return enqueue(withdraw_package, [package_id, reason],
                   wh_config.WITHDRAW_JOB_PREFIX + package_id,
                   'Warehouse withdrawal {}'.format(package_id))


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


def promote_package(package_id: str, fingerprint: str, force: bool = False
                    ) -> Optional[Dict[str, Any]]:
    """The promotion job (architecture.md 5.3). Returns the LoadResult as a
    dict, or None when there was nothing to do: the dataset changed, is not
    valid at ``fingerprint``, is not eligible (not contributed, under
    embargo; eligibility.py) or, unless ``force``, is already loaded at
    ``fingerprint``."""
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
    elig = eligibility.for_package(pkg, validation_status=latest.status)
    if not elig.loadable:
        log.info('Package %s not promoted: %s', package_id,
                 eligibility.REASON_TEXT[elig.reason])
        return None
    if not force and last_loaded_fingerprint(package_id) == fingerprint:
        log.info('Package %s is already loaded at %s', package_id,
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
        # Outside analysts' grants (decision 5, 2026-12-15): an
        # organization whose data first load into an active grant's scope
        # is told at once. Never raises; the nightly sync catches up.
        from ckanext.rewi_schemas.warehouse.analysts import notify
        notify.after_load(pkg['id'], pkg.get('owner_org'))
    elif result.status == 'refused':
        # Switched off (or put under embargo) while loading: the
        # withdrawal that change enqueued is audited instead.
        log.info('Load %s of %s refused: %s', result.load_id, pkg['id'],
                 result.error)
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


def withdraw_package(package_id: str, reason: Optional[str] = None
                     ) -> Dict[str, int]:
    """Delete the rows of a dataset that stopped contributing or went
    under embargo and mark its load withdrawn; catalog.package keeps
    mirroring it (loader.withdraw). Idempotent: a dataset with no current
    load is left alone and nothing is audited."""
    engine = db.get_engine('loader')
    deleted = loader.withdraw(engine, package_id,
                              _type_of_last_load(package_id), reason)
    if any(deleted.values()):
        pkg_obj = model.Package.get(package_id)
        pkg = {'owner_org': pkg_obj.owner_org} if pkg_obj is not None \
            else None
        audit(AUDIT_WITHDRAW, pkg, package_id,
              {'deleted': deleted, 'reason': reason})
        enqueue_mart_refresh()
    log.info('Withdrew %s (%s): %s', package_id, reason, deleted)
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
        # A replay repeats a load that once passed validation, so only
        # contribution and embargo decide (eligibility.Eligibility
        # .keeps_load); a dataset that may not keep its rows loses them.
        elig = eligibility.for_package(pkg)
        if not elig.keeps_load:
            withdraw_package(pid, elig.withdraw_reason)
            outcome[pid] = 'withdrawn: {}'.format(
                eligibility.REASON_TEXT[elig.withdraw_reason])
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


# -- eligibility -----------------------------------------------------------------

def is_warehoused(pkg: Dict[str, Any]) -> bool:
    ptype = registry.get_type(pkg.get('rewi_package_type'))
    return ptype is not None and ptype.is_warehoused


def reconcile_action(pkg: Dict[str, Any], load: Optional[Dict[str, Any]]
                     ) -> Optional[Tuple[str, Optional[str]]]:
    """What a dataset needs so the Warehouse matches its eligibility:
    ``(WITHDRAW, reason)`` when it has a current ``load`` it may not keep,
    ``(PROMOTE, fingerprint)`` when it is loadable and its current files
    are not loaded, else None. ``load`` is its current (succeeded)
    lineage.load_run, or None."""
    if (pkg.get('type') or 'dataset') != 'dataset':
        return None
    elig = eligibility.for_package(pkg)
    if load is not None and not elig.keeps_load:
        return WITHDRAW, elig.withdraw_reason
    if elig.loadable and is_warehoused(pkg):
        from ckanext.rewi_schemas.packages.fingerprint import \
            compute_fingerprint
        fingerprint = compute_fingerprint(pkg)
        if load is None or load.get('fingerprint') != fingerprint:
            return PROMOTE, fingerprint
    return None


def follow_eligibility(pkg: Dict[str, Any],
                       eligible_before: Optional[bool] = None
                       ) -> Optional[str]:
    """After a dataset is saved: enqueue its withdrawal (contribution
    stopped, embargo set) right away, independent of the catalog mirror;
    if the current load cannot be read, a dataset that may not keep one is
    withdrawn anyway (the job is idempotent). Enqueue its promotion only
    when the save made it eligible (``eligible_before`` is False: it was
    not contributed, or under embargo, per the mirror's previous row); a
    newly validated version is promoted by ``after_package_validation``."""
    if (pkg.get('type') or 'dataset') != 'dataset' or \
            pkg.get('state') == 'deleted':
        return None
    try:
        load = loader.latest_load(db.get_engine('loader'), pkg['id'])
    except Exception:
        log.warning('Could not read the load of %s', pkg['id'],
                    exc_info=True)
        elig = eligibility.for_package(pkg)
        if elig.keeps_load:
            return None
        load = {'fingerprint': None}
    action = reconcile_action(pkg, load)
    if action is None:
        return None
    kind, arg = action
    if kind == PROMOTE and eligible_before is not False:
        return None
    try:
        if kind == WITHDRAW:
            enqueue_withdrawal(pkg['id'], arg)
        else:
            enqueue_promotion(pkg['id'], arg)
    except Exception:
        log.warning('Could not enqueue %s of %s; the nightly sync-catalog '
                    'will', kind, pkg['id'], exc_info=True)
        return None
    return kind


# -- catalog mirror -------------------------------------------------------------

def sync_record(conn, pkg: Dict[str, Any]) -> Dict[str, Any]:
    """Mirror one CKAN record; returns what follow-up jobs are needed."""
    outcome = {'refresh_marts': False, 'hash': [], 'retract': False,
               'eligible_before': None}
    if pkg.get('state') == 'deleted':
        catalog.delete_record(conn, pkg['id'])
        outcome['retract'] = pkg.get('type', 'dataset') == 'dataset'
        outcome['refresh_marts'] = True
        return outcome
    if pkg.get('organization'):
        catalog.upsert_organization(conn, pkg['organization'])
    kind = pkg.get('type') or 'dataset'
    if kind in ('project', 'paper'):
        if kind == 'project':
            catalog.upsert_project(conn, pkg)
        else:
            catalog.upsert_paper(conn, pkg, resolve_package_id)
        # The marts count projects and papers too (mart.public_stats, the
        # home page's stat cards): a project made Public was not counted
        # until some dataset changed (2026-12-15). The refresh is
        # debounced, and projects and papers change rarely.
        outcome['refresh_marts'] = True
    else:
        row = catalog.package_row(pkg, resolve_package_id)
        previous = catalog.upsert_package(conn, row)
        outcome['refresh_marts'] = catalog.aggregates_changed(previous, row)
        if previous is not None:
            # Whether the dataset could keep a load before this save.
            outcome['eligible_before'] = bool(previous[1]) and \
                not eligibility.is_embargoed(previous[2])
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
                 full: bool = False, dry_run: bool = False
                 ) -> Dict[str, int]:
    """Re-mirror CKAN into catalog.* (``ckan rewi-warehouse sync-catalog``).

    ``full`` also retracts Warehouse rows of datasets CKAN no longer has
    (purged) or has deleted, and reconciles eligibility both ways
    (:func:`reconcile_action`): datasets loaded but no longer eligible are
    withdrawn now, eligible datasets whose current files are not loaded are
    queued for promotion. So the mirror and the facts converge nightly.

    ``dry_run`` writes nothing and enqueues nothing: it only counts what
    ``full`` would retract, withdraw and promote.
    """
    if dry_run:
        return reconcile_plan(package_ids)
    engine = db.get_engine('loader')
    query = model.Session.query(model.Package.id).filter(
        model.Package.type.in_(['dataset', 'project', 'paper']))
    if package_ids:
        ids = [resolve_package_id(p) or p for p in package_ids]
    else:
        ids = [row[0] for row in query.all()]
    stats = {'synced': 0, 'deleted': 0, 'retracted': 0, 'withdrawn': 0,
             'promotions_queued': 0, 'failed': 0}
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
            if full:
                _reconcile_one(engine, pkg, stats)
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


def _reconcile_one(engine, pkg: Dict[str, Any], stats: Dict[str, int]
                   ) -> None:
    try:
        action = reconcile_action(pkg, loader.latest_load(engine, pkg['id']))
        if action is None:
            return
        kind, arg = action
        if kind == WITHDRAW:
            withdraw_package(pkg['id'], arg)
            stats['withdrawn'] += 1
        else:
            enqueue_promotion(pkg['id'], arg)
            stats['promotions_queued'] += 1
    except Exception:
        stats['failed'] += 1
        log.exception('Eligibility reconcile of %s failed', pkg['id'])


def reconcile_plan(package_ids: Optional[Iterable[str]] = None
                   ) -> Dict[str, int]:
    """What ``sync-catalog --full`` would do, without doing it: datasets
    to retract (deleted or purged), to withdraw (loaded, no longer
    eligible) and to promote (eligible, current files not loaded)."""
    engine = db.get_engine('loader')
    if package_ids:
        ids = [resolve_package_id(p) or p for p in package_ids]
    else:
        ids = [row[0] for row in model.Session.query(model.Package.id).filter(
            model.Package.type == 'dataset').all()]
    plan = {'retract': 0, 'withdraw': 0, 'promote': 0, 'unchanged': 0}
    for pid in ids:
        pkg = show_package(pid)
        load = loader.latest_load(engine, pid)
        if pkg is None or pkg.get('state') == 'deleted':
            plan['retract' if load is not None else 'unchanged'] += 1
            continue
        action = reconcile_action(pkg, load)
        plan[action[0] if action else 'unchanged'] += 1
    if not package_ids:
        known = set(ids)
        with engine.connect() as conn:
            loaded = [r[0] for r in conn.execute(sa.text(
                "SELECT DISTINCT package_id::text FROM lineage.load_run "
                "WHERE status = 'succeeded'"))]
        plan['retract'] += sum(1 for pid in loaded if pid not in known)
    return plan
