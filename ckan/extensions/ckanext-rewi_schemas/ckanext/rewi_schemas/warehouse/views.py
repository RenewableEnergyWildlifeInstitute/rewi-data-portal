# encoding: utf-8
"""Sysadmin pages of the Warehouse.

- ``/ckan-admin/warehouse``: recent loads (with failures), the facility
  review queue (``lineage.unresolved_facility``), file-only uploads still
  waiting for their hash, and a facility search that leads to the dossier;
- ``/ckan-admin/warehouse/facility/<code>``: the R3 facility dossier, read
  through the wh_dossier role (architecture.md 1.5), with the rows behind
  each count one domain at a time (``?domain=...``).

Both are sysadmin-only. The overview reads lineage through wh_loader; the
dossier never uses anything but the two dossier functions.
"""
import logging

import sqlalchemy as sa
from flask import Blueprint, request

import ckan.authz as authz
from ckan.common import current_user
from ckan.plugins import toolkit

from ckanext.rewi_schemas.warehouse import db, dossier
from ckanext.rewi_schemas.warehouse import config as wh_config

log = logging.getLogger(__name__)

warehouse = Blueprint('rewi_warehouse', __name__)

RECENT_LOADS = 50
SEARCH_LIMIT = 25


def _require_sysadmin():
    name = getattr(current_user, 'name', None)
    if not name or not authz.is_sysadmin(name):
        toolkit.abort(403, toolkit._('Only sysadmins can open the '
                                     'Warehouse pages.'))


def _overview(conn, query):
    loads = [dict(r) for r in conn.execute(sa.text(
        'SELECT l.load_id, l.package_id::text AS package_id, p.name AS '
        'package_name, p.title AS package_title, l.package_type, l.status, '
        'l.started_at, l.finished_at, l.row_counts, l.warnings, '
        'l.triggered_by FROM lineage.load_run l LEFT JOIN catalog.package p '
        'ON p.id = l.package_id ORDER BY l.load_id DESC LIMIT :n'),
        {'n': RECENT_LOADS}).mappings()]
    status_counts = dict(conn.execute(sa.text(
        'SELECT status, count(*) FROM lineage.load_run GROUP BY status'
    )).fetchall())
    unresolved = [dict(r) for r in conn.execute(sa.text(
        "SELECT u.package_id::text AS package_id, p.name AS package_name, "
        "u.role, u.value, u.n_rows, f.facility_code AS suggested_code "
        "FROM lineage.unresolved_facility u LEFT JOIN catalog.package p ON "
        "p.id = u.package_id LEFT JOIN core.facility f ON f.facility_id = "
        "u.suggested_facility_id WHERE u.status = 'open' ORDER BY "
        "u.created_at DESC LIMIT 100")).mappings()]
    pending_hashes = conn.execute(sa.text(
        "SELECT count(*) FROM lineage.unvalidated_blob WHERE sha256 IS NULL "
        "AND url_type = 'upload'")).scalar()
    facility_counts = dict(conn.execute(sa.text(
        'SELECT source, count(*) FROM core.facility GROUP BY source'
    )).fetchall())
    facilities = []
    if query:
        pattern = '%{}%'.format(query.replace('\\', '\\\\')
                                .replace('%', '\\%').replace('_', '\\_'))
        facilities = [dict(r) for r in conn.execute(sa.text(
            'SELECT facility_code, name, technology, source, '
            'location_confidential FROM core.facility WHERE facility_code '
            'ILIKE :p OR name ILIKE :p ORDER BY facility_code LIMIT :n'),
            {'p': pattern, 'n': SEARCH_LIMIT}).mappings()]
    return {'loads': loads, 'status_counts': status_counts,
            'unresolved': unresolved, 'pending_hashes': pending_hashes,
            'facility_counts': facility_counts, 'facilities': facilities}


@warehouse.route('/ckan-admin/warehouse')
def admin():
    _require_sysadmin()
    query = (request.args.get('q') or '').strip()
    extra = {'query': query, 'configured': db.is_configured('loader'),
             'error': None}
    if extra['configured']:
        try:
            with db.get_engine('loader').connect() as conn:
                extra.update(_overview(conn, query))
        except sa.exc.SQLAlchemyError as exc:
            log.exception('Warehouse overview failed')
            extra['error'] = str(exc).splitlines()[0]
    return toolkit.render('rewi_warehouse/admin.html', extra)


@warehouse.route('/ckan-admin/warehouse/facility/<code>')
def facility(code):
    _require_sysadmin()
    domain = request.args.get('domain') or ''
    if domain and domain not in dossier.DOMAINS:
        toolkit.abort(400, toolkit._('Unknown domain'))
    limit = wh_config.int_option(wh_config.PREFIX + 'dossier_detail_limit')
    try:
        engine = db.get_engine('dossier')
    except db.WarehouseNotConfigured:
        toolkit.abort(503, toolkit._('The Warehouse is not configured.'))
    try:
        with engine.connect() as conn:
            counts = dossier.counts(conn, code)
            if counts is None:
                toolkit.abort(404, toolkit._('Facility not found'))
            info = (dossier.detail(conn, code, 'facility', 1) or [{}])[0]
            rows = dossier.detail(conn, code, domain, limit) if domain \
                else []
    except sa.exc.OperationalError as exc:
        log.exception('Dossier of %s failed', code)
        toolkit.abort(503, toolkit._('The dossier query failed: {}').format(
            str(exc).splitlines()[0]))
    columns = []
    for row in rows:
        for key in row:
            if key not in columns:
                columns.append(key)
    return toolkit.render('rewi_warehouse/facility.html', {
        'code': code, 'facility': info, 'counts': counts, 'domain': domain,
        'rows': rows, 'columns': columns, 'limit': limit,
        'domains': dossier.DOMAINS,
    })


def get_blueprints():
    return [warehouse]
