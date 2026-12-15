# encoding: utf-8
"""Pages of the rewi_insights plugin (architecture.md 10.3).

====================================  =========================  ==========
page                                  data                       who
====================================  =========================  ==========
/insights                             rewi_stats_public          anyone
/insights/coverage                    rewi_stats_coverage        anyone
/insights/explore                     rewi_stats_registered      logged in
/organization/<id>/dashboard          rewi_org_dashboard         members,
/organization/<id>/dashboard.csv                                 sysadmins
/organization/<id>/dashboard/         package_patch as the user  Admins,
contribute (POST)                                                Data
                                                                 Managers,
                                                                 sysadmins
====================================  =========================  ==========

The pages are server-rendered; the maps and charts fetch the same JSON
actions the API offers (``/api/3/action/...``), so a page never shows
something the API would refuse. Anonymous visitors of /insights/explore are
sent to the login form and come back afterwards; non-members of an
organization get a 403 for its dashboard.
"""
import logging

from flask import Blueprint, make_response, request

from ckan.common import current_user
from ckan.lib import helpers as h
from ckan.plugins import toolkit

from ckanext.rewi_schemas.insights import dashboard

log = logging.getLogger(__name__)

insights = Blueprint('rewi_insights', __name__)


def _context():
    return {'user': current_user.name
            if current_user.is_authenticated else ''}


def _login():
    """302 to the login form, returning to this page afterwards (only local
    paths are followed after login)."""
    came_from = request.full_path
    if came_from.endswith('?'):
        came_from = came_from[:-1]
    return toolkit.redirect_to(toolkit.url_for('user.login',
                                               came_from=came_from))


def index():
    stats = toolkit.get_action('rewi_stats_public')(_context(), {})
    return toolkit.render('rewi_insights/index.html', {'stats': stats})


def coverage():
    return toolkit.render('rewi_insights/coverage.html', {
        'filters': {'level': request.args.get('level') or 'state',
                    'package_type': request.args.get('package_type') or 'all',
                    'technology': request.args.get('technology') or 'all',
                    'year': request.args.get('year') or ''}})


def explore():
    if not current_user.is_authenticated:
        return _login()
    try:
        toolkit.check_access('rewi_stats_registered', _context(), {})
    except toolkit.NotAuthorized:
        return toolkit.abort(403, toolkit._('Not authorized'))
    region_type = request.args.get('region_type') or 'state'
    if region_type not in ('state', 'bcr'):
        region_type = 'state'
    return toolkit.render('rewi_insights/explore.html', {
        'region_type': region_type})


def _org_board(id):
    """(group_dict, board) or an abort: 404 for unknown organizations,
    403 for people who are not members (and the login form for anonymous
    visitors)."""
    context = _context()
    try:
        group_dict = toolkit.get_action('organization_show')(
            dict(context), {'id': id, 'include_datasets': False,
                            'include_users': False})
    except (toolkit.ObjectNotFound, toolkit.NotAuthorized):
        return toolkit.abort(404, toolkit._('Organization not found')), None
    if not current_user.is_authenticated:
        return _login(), None
    try:
        board = toolkit.get_action('rewi_org_dashboard')(
            context, {'org_id': group_dict['id']})
    except toolkit.NotAuthorized:
        return toolkit.abort(403, toolkit._(
            'Only members of this organization can see its dashboard.')), None
    return group_dict, board


def org_dashboard(id):
    group_dict, board = _org_board(id)
    if board is None:
        return group_dict  # the abort or redirect response
    return toolkit.render('rewi_insights/org_dashboard.html', {
        'group_dict': group_dict, 'group_type': group_dict.get('type')
        or 'organization', 'board': board})


def org_dashboard_csv(id):
    group_dict, board = _org_board(id)
    if board is None:
        return group_dict

    def dataset_url(name):
        return toolkit.url_for('dataset.read', id=name, qualified=True)

    body = dashboard.to_csv(dashboard.csv_rows(board, dataset_url))
    response = make_response(body)
    response.headers['Content-Type'] = 'text/csv; charset=utf-8'
    response.headers['Content-Disposition'] = (
        'attachment; filename="{}-dashboard.csv"'.format(group_dict['name']))
    response.headers['Cache-Control'] = 'private, no-store'
    return response


CONSENT_VALUE = 'yes'


def _contribute_messages(results):
    """One flash message per outcome, naming the datasets."""
    groups = {}
    for row in results:
        groups.setdefault(row['outcome'], []).append(row)

    def titles(rows):
        return ', '.join('"{}"'.format(r['title']) for r in rows)

    texts = {
        'contributed': (h.flash_success, toolkit._(
            'Contributed to the Evidence Warehouse: {}. Loading follows '
            'automatically.')),
        'already': (h.flash_notice, toolkit._(
            'Already contributed: {}.')),
        'other_org': (h.flash_error, toolkit._(
            'Not a dataset of this organization: {}.')),
        'not_found': (h.flash_error, toolkit._(
            'Not found: {}.')),
        'not_authorized': (h.flash_error, toolkit._(
            'You may not change: {}.')),
        'failed': (h.flash_error, toolkit._(
            'Could not contribute: {}.')),
    }
    for outcome, (flash, text) in texts.items():
        if groups.get(outcome):
            flash(text.format(titles(groups[outcome])))
    for row in groups.get('invalid', []):
        h.flash_error(toolkit._(
            'Could not contribute "{title}": {message} Edit the dataset to '
            'fix it.').format(title=row['title'], message=row['message']))


def org_dashboard_contribute(id):
    """POST: contribute datasets to the Evidence Warehouse (the Contribute
    buttons of the dashboard; Administrators, Data Managers, sysadmins).

    Form: ``package_id`` (repeatable, at most ``dashboard.CONTRIBUTE_CAP``)
    or ``only`` (one row's button), ``consent=yes`` (the consent dialog, or
    the checkbox without JavaScript) and the CSRF token. Each dataset is
    saved as the user (``dashboard.contribute``); the outcome is flashed per
    dataset and the browser goes back to the panel (POST-redirect-GET).
    """
    if not current_user.is_authenticated:
        return _login()
    context = _context()
    try:
        org = toolkit.get_action('organization_show')(
            dict(context), {'id': id, 'include_datasets': False,
                            'include_users': False})
    except (toolkit.ObjectNotFound, toolkit.NotAuthorized):
        return toolkit.abort(404, toolkit._('Organization not found'))
    if dashboard.role_of(context, org['id']) not in \
            dashboard.CONTRIBUTOR_ROLES:
        return toolkit.abort(403, toolkit._(
            'Only Administrators and Data Managers can contribute this '
            'organization\'s datasets.'))
    back = toolkit.url_for('rewi_insights.org_dashboard',
                           id=org['name']) + '#panel-contribution'
    only = (request.form.get('only') or '').strip()
    ids = [only] if only else [
        i.strip() for i in request.form.getlist('package_id') if i.strip()]
    ids = list(dict.fromkeys(ids))
    if not ids:
        h.flash_error(toolkit._('Choose at least one dataset.'))
        return toolkit.redirect_to(back)
    if len(ids) > dashboard.CONTRIBUTE_CAP:
        h.flash_error(toolkit._(
            'Choose at most {} datasets at a time.').format(
                dashboard.CONTRIBUTE_CAP))
        return toolkit.redirect_to(back)
    if request.form.get('consent') != CONSENT_VALUE:
        from ckanext.rewi_schemas.access import consent
        h.flash_error(toolkit._(
            'Nothing was contributed: confirm "{}"').format(
                toolkit._(consent.STATEMENT)))
        return toolkit.redirect_to(back)
    results = dashboard.contribute(context, org['id'], ids)
    dashboard.forget_warehouse(org['id'])
    _contribute_messages(results)
    return toolkit.redirect_to(back)


insights.add_url_rule('/insights', view_func=index, strict_slashes=False)
insights.add_url_rule('/insights/coverage', view_func=coverage)
insights.add_url_rule('/insights/explore', view_func=explore)
insights.add_url_rule('/organization/<id>/dashboard', view_func=org_dashboard)
insights.add_url_rule('/organization/<id>/dashboard.csv',
                      view_func=org_dashboard_csv)
insights.add_url_rule('/organization/<id>/dashboard/contribute',
                      view_func=org_dashboard_contribute, methods=['POST'])


def get_blueprints():
    return [insights]
