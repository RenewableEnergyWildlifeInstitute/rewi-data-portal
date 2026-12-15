# encoding: utf-8
"""``evidence`` queue jobs of Warehouse access (architecture.md 6.7).

Only ckan-worker-evidence and ckan-cron hold the wh_provisioner URL, so
everything that touches a login runs here, never in the web process:

- :func:`provision_login`: create the login (or set its new password) from
  the SCRAM verifier the analyst's password became, then delete the
  verifier;
- :func:`end_grant`: after a revocation or expiry, drop the login (open
  sessions end), delete the extract and ask the maintainers to remove the
  SSH tunnel account;
- :func:`build_extract`: the grant's download (analysts/extract.py), kept
  privately under ``rewi.warehouse_access.extract_path`` with a random name.

Each job is idempotent; the nightly ``analyst-logins sync`` retries what
failed.
"""
import datetime
import logging
import os
import re
import secrets
from typing import Any, Dict, List, Optional

import ckan.model as model
from ckan.plugins import toolkit

from ckanext.rewi_schemas.access import audit, mail
from ckanext.rewi_schemas.access import model as am
from ckanext.rewi_schemas.warehouse.analysts import config as cfg
from ckanext.rewi_schemas.warehouse.analysts import gatekeeper

log = logging.getLogger(__name__)

AUDIT = 'warehouse_access.'
JOB_PREFIX = 'rewi-wha-'
EXTRACT_NAME = re.compile(r'^[0-9a-f]{32}\.zip$')


def _enqueue(fn, grant_id: str, kind: str) -> Optional[str]:
    from ckanext.rewi_schemas.warehouse import jobs as wh_jobs
    try:
        return wh_jobs.enqueue(fn, [grant_id],
                               '{}{}-{}'.format(JOB_PREFIX, kind, grant_id),
                               'Warehouse access {} {}'.format(kind,
                                                               grant_id))
    except Exception:
        log.warning('Could not enqueue %s of Warehouse grant %s; the nightly '
                    'sync will do it', kind, grant_id, exc_info=True)
        return None


def enqueue_provision(grant_id: str) -> Optional[str]:
    return _enqueue(provision_login, grant_id, 'provision')


def enqueue_end(grant_id: str) -> Optional[str]:
    return _enqueue(end_grant, grant_id, 'end')


def enqueue_extract(grant_id: str) -> Optional[str]:
    return _enqueue(build_extract, grant_id, 'extract')


def _audit(action: str, grant: am.WarehouseGrant,
           detail: Optional[Dict[str, Any]] = None) -> None:
    audit.write_audit(None, AUDIT + action, 'warehouse_grant', grant.id,
                      None, dict(detail or {}, user_id=grant.user_id,
                                 login_name=grant.login_name), commit=False)


def _grant(grant_id: str) -> Optional[am.WarehouseGrant]:
    model.Session.expire_all()
    return model.Session.query(am.WarehouseGrant).get(grant_id)


# -- logins -----------------------------------------------------------------------

def provision_login(grant_id: str, engine=None) -> str:
    """Create the grant's login, or set its new password. Returns
    'created', 'password_set', 'failed', 'inactive' or 'nothing'."""
    grant = _grant(grant_id)
    if grant is None or grant.download_only or not grant.login_name:
        return 'nothing'
    if not grant.is_active():
        grant.pending_verifier = None
        model.Session.commit()
        return 'inactive'
    verifier = grant.pending_verifier
    if not verifier:
        return 'nothing'
    try:
        eng = engine or gatekeeper.engine()
        existing = {r['role_name'] for r in gatekeeper.list_logins(eng)}
        if grant.login_name in existing:
            gatekeeper.set_password(eng, grant.login_name, verifier,
                                    grant.expires_at)
            outcome = 'password_set'
        else:
            gatekeeper.create_login(eng, grant.login_name, verifier,
                                    grant.expires_at, grant.scope or {},
                                    grant.id)
            outcome = 'created'
    except Exception as exc:
        model.Session.rollback()
        grant = _grant(grant_id)
        grant.provision_status = 'failed'
        grant.last_error = gatekeeper.short_error(exc)
        _audit('login_failed', grant, {'error': grant.last_error})
        model.Session.commit()
        log.warning('Warehouse login %s not provisioned: %s',
                    grant.login_name, grant.last_error)
        return 'failed'
    first = grant.login_created_at is None
    grant.pending_verifier = None
    grant.provision_status = 'active'
    grant.last_error = None
    if outcome == 'created':
        grant.login_created_at = am.now()
    _audit('login_created' if outcome == 'created' else 'password_changed',
           grant, {'valid_until': grant.expires_at.isoformat()})
    model.Session.commit()
    if first or outcome == 'password_set':
        mail.send(model.User.get(grant.user_id),
                  toolkit._('Your Warehouse login is ready'),
                  'warehouse_login_ready.txt',
                  {'grant': grant, 'database': cfg.database_name(),
                   'expires': grant.expires_at.strftime('%Y-%m-%d'),
                   'changed': outcome == 'password_set'})
    return outcome


def maintainers() -> List[model.User]:
    from ckanext.rewi_schemas.warehouse.analysts.actions import sysadmins
    return sysadmins()


def _tunnel_notice(grant: am.WarehouseGrant, how: str) -> None:
    if grant.download_only or grant.tunnel_notice_sent_at is not None:
        return
    req = model.Session.query(am.WarehouseAccessRequest).get(
        grant.request_id) if grant.request_id else None
    user = model.User.get(grant.user_id)
    mail.send_many(maintainers(),
                   toolkit._('Remove the SSH tunnel account of {}').format(
                       grant.login_name),
                   'warehouse_tunnel_removal.txt',
                   {'grant': grant, 'request': req, 'how': how,
                    'username': user.name if user else grant.user_id})
    grant.tunnel_notice_sent_at = am.now()


def drop_login(grant: am.WarehouseGrant, engine=None) -> bool:
    """Drop an ended grant's login; True when it is gone."""
    if not grant.login_name or grant.provision_status in ('dropped', 'none'):
        return True
    try:
        eng = engine or gatekeeper.engine()
        result = gatekeeper.drop_login(eng, grant.login_name)
    except Exception as exc:
        model.Session.rollback()
        grant = _grant(grant.id)
        grant.provision_status = 'dropping'
        grant.last_error = gatekeeper.short_error(exc)
        model.Session.commit()
        log.warning('Warehouse login %s not dropped: %s', grant.login_name,
                    grant.last_error)
        return False
    grant.provision_status = 'dropped'
    grant.login_dropped_at = am.now()
    grant.pending_verifier = None
    grant.last_error = None
    _audit('login_dropped', grant, {'result': result})
    model.Session.commit()
    return True


def end_grant(grant_id: str, engine=None) -> Dict[str, Any]:
    """After a revocation or expiry: drop the login, delete the extract,
    and ask the maintainers to remove the tunnel account (once)."""
    grant = _grant(grant_id)
    if grant is None or grant.is_active():
        return {'ended': False}
    how = 'revoked' if grant.revoked_at else 'expired'
    dropped = drop_login(grant, engine)
    grant = _grant(grant_id)
    deleted = delete_extract(grant)
    _tunnel_notice(grant, how)
    model.Session.commit()
    return {'ended': True, 'dropped': dropped, 'extract_deleted': deleted}


# -- extracts ---------------------------------------------------------------------

def extract_path(grant: am.WarehouseGrant) -> Optional[str]:
    name = grant.extract_file or ''
    if not EXTRACT_NAME.match(name):
        return None
    return os.path.join(cfg.extract_dir(), name)


def delete_extract(grant: am.WarehouseGrant) -> bool:
    """Delete the grant's extract file, if any; True if a file went."""
    path = extract_path(grant)
    removed = False
    if path and os.path.exists(path):
        os.remove(path)
        removed = True
    if grant.extract_file or grant.extract_status in ('queued', 'building',
                                                      'ready', 'failed'):
        grant.extract_file = None
        grant.extract_status = 'deleted'
    return removed


def _readme(grant: am.WarehouseGrant, lines: List[str]) -> str:
    from ckanext.rewi_schemas.access.mail import site_url
    return '\n'.join([
        'REWI Wildlife Evidence Warehouse extract',
        '',
        'Generated: {} UTC'.format(am.now().strftime('%Y-%m-%d %H:%M')),
        'Grant: {}'.format(grant.id),
        'Access ends: {}'.format(grant.expires_at.strftime('%Y-%m-%d')),
        'Scope:',
    ] + ['  ' + line for line in lines] + [
        '',
        'datasets.csv lists the datasets and what to cite: the dataset id',
        '(Private datasets and those of hidden organizations show '
        '"Withheld"),',
        'the package type and version, the mapping version and the load '
        'date.',
        'Each other CSV is one Warehouse table; geometries are WKT, in '
        'EPSG:4326',
        'unless the column name says otherwise.',
        '',
        'Use and share these data only as the Warehouse access terms allow,',
        'and delete them when your access ends:',
        site_url('/docs/access-terms/warehouse/'),
        '',
    ])


def build_extract(grant_id: str) -> str:
    """Build the grant's extract. Returns 'ready', 'failed' or 'skipped'."""
    from ckanext.rewi_schemas.warehouse import db
    from ckanext.rewi_schemas.warehouse.analysts import extract
    from ckanext.rewi_schemas.warehouse.analysts.actions import scope_lines
    grant = _grant(grant_id)
    if grant is None or not grant.is_active() or \
            grant.extract_status not in ('queued', 'failed'):
        return 'skipped'
    grant.extract_status = 'building'
    model.Session.commit()
    directory = cfg.extract_dir()
    os.makedirs(directory, mode=0o700, exist_ok=True)
    name = '{}.zip'.format(secrets.token_hex(16))
    path = os.path.join(directory, name)
    try:
        result = extract.build(
            db.get_engine('loader'), grant.scope or {}, path,
            readme=_readme(grant, scope_lines(grant.scope)),
            max_bytes=cfg.extract_max_bytes())
        os.chmod(path, 0o600)
    except Exception as exc:
        model.Session.rollback()
        grant = _grant(grant_id)
        grant.extract_status = 'failed'
        grant.extract_error = str(exc).splitlines()[0][:300] if isinstance(
            exc, extract.ExtractTooLarge) else toolkit._(
            'The download could not be prepared. Try again later.')
        _audit('extract_failed', grant, {'error': gatekeeper.short_error(
            exc)})
        model.Session.commit()
        log.exception('Extract of Warehouse grant %s failed', grant_id)
        return 'failed'
    grant = _grant(grant_id)
    if grant is None or not grant.is_active():
        # Revoked while building.
        os.remove(path)
        return 'skipped'
    old = extract_path(grant)
    grant.extract_file = name
    grant.extract_status = 'ready'
    grant.extract_size = result.size
    grant.extract_tables = result.tables
    grant.extract_built_at = am.now()
    grant.extract_error = None
    _audit('extract_built', grant, {'size': result.size,
                                    'tables': result.tables,
                                    'datasets': len(result.package_ids),
                                    'excel': result.excel})
    model.Session.commit()
    if old and old != path and os.path.exists(old):
        os.remove(old)
    mail.send(model.User.get(grant.user_id),
              toolkit._('Your Warehouse download is ready'),
              'warehouse_extract_ready.txt',
              {'grant': grant, 'size_mb': round(result.size / 1048576.0, 1)})
    return 'ready'


def stray_extract_files(keep: List[str]) -> List[str]:
    """Extract files no active grant refers to (the nightly sync deletes
    them)."""
    directory = cfg.extract_dir()
    if not os.path.isdir(directory):
        return []
    return [os.path.join(directory, n) for n in os.listdir(directory)
            if n not in keep and (EXTRACT_NAME.match(n) or n.endswith(
                '.part')) and _older_than(os.path.join(directory, n), 1)]


def _older_than(path: str, hours: int) -> bool:
    try:
        age = datetime.datetime.now().timestamp() - os.path.getmtime(path)
    except OSError:
        return False
    return age > hours * 3600
