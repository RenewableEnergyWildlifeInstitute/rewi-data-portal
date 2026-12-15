# encoding: utf-8
"""Telling organizations that a Warehouse grant covers their data
(architecture.md 6.7; client decisions 5 and 8, 2026-12-15).

Each organization is told once per grant (``rewi_warehouse_grant_org``):

- at approval, every organization with data in the grant's scope
  (:func:`notify_grant`, from the decide action);
- straight away when an organization's data first load into an active
  grant's scope (:func:`after_load`, from the evidence worker's
  load-success path);
- the nightly ``analyst-logins sync`` catches up anything missed
  (:func:`notify_grant` for every active grant).

Writes go through the session the caller passes: ``model.Session`` in
actions and jobs, ``side_session()`` in the load path. The claim
(``UPDATE ... SET notified_at = now() WHERE notified_at IS NULL``) makes
concurrent callers send one email between them.
"""
import json
import logging
from typing import Any, Dict, Iterable, List, Optional, Set

import sqlalchemy as sa

import ckan.model as model
from ckan.plugins import toolkit

from ckanext.rewi_schemas.access import mail
from ckanext.rewi_schemas.access import model as am

log = logging.getLogger(__name__)

AUDIT = 'warehouse_access.org_notified'


def _loader():
    from ckanext.rewi_schemas.warehouse import db
    return db.get_engine('loader')


def orgs_in_scope(scope: Dict[str, Any]) -> Dict[str, int]:
    """{organization id: datasets in scope} for a grant scope."""
    with _loader().connect() as conn:
        rows = conn.execute(sa.text(
            'SELECT owner_org_id::text, count(*) FROM catalog.package WHERE '
            'id = ANY (catalog.ext_package_ids_for(CAST(:s AS jsonb))) AND '
            'owner_org_id IS NOT NULL GROUP BY 1'),
            {'s': json.dumps(scope or {})}).fetchall()
    return {r[0]: int(r[1]) for r in rows}


def package_in_scope(package_id: str, scope: Dict[str, Any]) -> bool:
    with _loader().connect() as conn:
        return bool(conn.execute(sa.text(
            'SELECT CAST(:p AS uuid) = ANY (catalog.ext_package_ids_for('
            'CAST(:s AS jsonb)))'),
            {'p': package_id, 's': json.dumps(scope or {})}).scalar())


def _claim(session, grant_id: str, org_id: str) -> bool:
    """Record the organization on the grant; True if this caller should
    send the notice (nobody has yet)."""
    session.execute(sa.text(
        'INSERT INTO rewi_warehouse_grant_org (grant_id, org_id, '
        'first_seen_at) VALUES (:g, :o, now()) ON CONFLICT DO NOTHING'),
        {'g': grant_id, 'o': org_id})
    claimed = session.execute(sa.text(
        'UPDATE rewi_warehouse_grant_org SET notified_at = now() WHERE '
        'grant_id = :g AND org_id = :o AND notified_at IS NULL RETURNING 1'),
        {'g': grant_id, 'o': org_id}).fetchall()
    return bool(claimed)


def _send(grant: am.WarehouseGrant, req: Optional[am.WarehouseAccessRequest],
          org: model.Group, datasets: int, first_load: bool) -> int:
    from ckanext.rewi_schemas.warehouse.analysts.actions import scope_lines
    return mail.send_many(
        mail.administrators(org.id),
        toolkit._('Warehouse access covering {}\'s data').format(
            org.title or org.name),
        'warehouse_org_notice.txt',
        {'grant': grant, 'request': req, 'org': org, 'datasets': datasets,
         'first_load': first_load,
         'expires': grant.expires_at.strftime('%Y-%m-%d'),
         'scope_lines': scope_lines(grant.scope)})


def notify_orgs(session, grant: am.WarehouseGrant,
                orgs: Dict[str, int], first_load: bool = False) -> List[str]:
    """Tell each organization of ``orgs`` not told yet about ``grant``;
    commits ``session`` after each. Returns the organizations told."""
    req = session.query(am.WarehouseAccessRequest).get(grant.request_id) \
        if grant.request_id else None
    told = []
    for org_id, datasets in sorted(orgs.items()):
        org = model.Group.get(org_id)
        if org is None or not org.is_organization:
            continue
        if not _claim(session, grant.id, org_id):
            session.commit()
            continue
        sent = _send(grant, req, org, datasets, first_load)
        session.add(am.Audit(
            actor_id=None, action=AUDIT, object_type='warehouse_grant',
            object_id=grant.id, org_id=org_id,
            detail={'grant_id': grant.id, 'datasets': datasets,
                    'recipients': sent, 'first_load': first_load}))
        session.commit()
        told.append(org_id)
    return told


def notify_grant(grant_id: str, session=None) -> List[str]:
    """Every organization with data in the grant's scope now (approval and
    the nightly catch-up)."""
    session = session or model.Session
    grant = session.query(am.WarehouseGrant).get(grant_id)
    if grant is None or not grant.is_active():
        return []
    return notify_orgs(session, grant, orgs_in_scope(grant.scope or {}))


def active_grants(session) -> List[am.WarehouseGrant]:
    return (session.query(am.WarehouseGrant)
            .filter(am.WarehouseGrant.revoked_at.is_(None),
                    am.WarehouseGrant.expires_at > am.now()).all())


def after_load(package_id: str, org_id: Optional[str]) -> List[str]:
    """A dataset's load succeeded: tell its organization at once about
    every active grant whose scope it now falls in, if not told before
    (decision 5). Never raises: the nightly sync is the fallback."""
    if not org_id:
        return []
    from ckanext.rewi_schemas.side_session import side_session
    told: List[str] = []
    try:
        with side_session() as session:
            for grant in active_grants(session):
                known = session.query(am.WarehouseGrantOrg).get(
                    (grant.id, org_id))
                if known is not None and known.notified_at is not None:
                    continue
                if not package_in_scope(package_id, grant.scope or {}):
                    continue
                if notify_orgs(session, grant, {org_id: 1},
                               first_load=True):
                    told.append(grant.id)
    except Exception:
        log.exception('Could not notify %s of Warehouse grants after the '
                      'load of %s; the nightly sync will retry', org_id,
                      package_id)
    return told


def covered_org_ids(session, grant_id: str) -> Set[str]:
    return {r[0] for r in session.query(am.WarehouseGrantOrg.org_id).filter(
        am.WarehouseGrantOrg.grant_id == grant_id)}


def all_org_ids(session, grant_ids: Iterable[str]) -> Dict[str, Set[str]]:
    result: Dict[str, Set[str]] = {}
    for grant_id, org_id in session.query(
            am.WarehouseGrantOrg.grant_id, am.WarehouseGrantOrg.org_id
    ).filter(am.WarehouseGrantOrg.grant_id.in_(list(grant_ids))):
        result.setdefault(grant_id, set()).add(org_id)
    return result
