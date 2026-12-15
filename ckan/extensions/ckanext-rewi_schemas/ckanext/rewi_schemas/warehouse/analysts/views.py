# encoding: utf-8
"""Pages of Warehouse access (architecture.md 6.7).

- ``/warehouse-access/request`` (GET form, POST): ask for access;
- ``/user/<name>/warehouse-access``: the requester's requests and grants,
  with the database login, a new password link and the download;
- ``/warehouse-access/password/<token>`` (GET form, POST): the one-time
  link to set the login's password;
- ``/warehouse-access/grant/<id>/download``: the grant's extract, for that
  grant's user only;
- ``/ckan-admin/warehouse-access``: the sysadmins' review queue and grants;
- POST endpoints for withdraw, decide, revoke, new link and prepare
  download.

Thin shells over analysts/actions.py; every form posts ``h.csrf_input()``.
"""
import datetime
import os
from typing import Any, Dict

from flask import Blueprint, request, send_file

import ckan.model as model
from ckan.plugins import toolkit

from ckanext.rewi_schemas.access import audit
from ckanext.rewi_schemas.access import model as am
from ckanext.rewi_schemas.warehouse.analysts import actions
from ckanext.rewi_schemas.warehouse.analysts import config as cfg
from ckanext.rewi_schemas.warehouse.analysts import jobs
from ckanext.rewi_schemas.warehouse.analysts import scope as scopes

bp = Blueprint('rewi_warehouse_access', __name__)
h = toolkit.h


def _context() -> Dict[str, Any]:
    user = toolkit.current_user
    return {'user': getattr(user, 'name', '') or '',
            'auth_user_obj': user if getattr(user, 'is_authenticated',
                                             False) else None}


def _logged_in() -> bool:
    return bool(getattr(toolkit.current_user, 'is_authenticated', False))


def _login():
    from ckanext.rewi_schemas.access.middleware import login_redirect
    return login_redirect()


def _call(action: str, data_dict: Dict[str, Any]):
    return toolkit.get_action(action)(_context(), data_dict)


def _form() -> Dict[str, Any]:
    data: Dict[str, Any] = {}
    for key in request.form:
        if key == '_csrf_token':
            continue
        values = request.form.getlist(key)
        data[key] = values if len(values) > 1 or key in (
            'package_types', 'org_ids', 'state_fips') else values[0]
    return data


def _errors(exc: toolkit.ValidationError) -> Dict[str, Any]:
    return {k: (v if isinstance(v, list) else [v])
            for k, v in (exc.error_dict or {}).items()}


def _error_text(exc: toolkit.ValidationError) -> str:
    return ' '.join('; '.join(str(m) for m in v) for v in
                    _errors(exc).values()) or str(exc)


def _my_page() -> str:
    return h.url_for('rewi_warehouse_access.user_page',
                     name=toolkit.current_user.name)


def _post(action: str, data: Dict[str, Any], success: str, back: str):
    try:
        _call(action, data)
    except toolkit.ObjectNotFound:
        return toolkit.abort(404, toolkit._('Not found'))
    except toolkit.NotAuthorized:
        return toolkit.abort(403, toolkit._('Not authorized'))
    except toolkit.ValidationError as exc:
        h.flash_error(_error_text(exc))
    else:
        h.flash_success(success)
    return toolkit.redirect_to(back)


def _today_plus(days: int) -> str:
    return (datetime.datetime.now(datetime.timezone.utc).date() +
            datetime.timedelta(days=days)).isoformat()


# -- requesting -------------------------------------------------------------------

@bp.route('/warehouse-access/request', methods=['GET', 'POST'])
def request_form():
    if not _logged_in():
        return _login()
    user = toolkit.current_user
    data: Dict[str, Any] = {'full_name': user.fullname or '',
                            'wanted_until': _today_plus(cfg.max_days())}
    errors: Dict[str, Any] = {}
    if request.method == 'POST':
        data = _form()
        try:
            _call('rewi_warehouse_access_request_create', data)
        except toolkit.NotAuthorized as exc:
            return toolkit.abort(403, str(exc) or toolkit._('Not authorized'))
        except toolkit.ValidationError as exc:
            errors = _errors(exc)
        else:
            h.flash_success(toolkit._(
                'Request sent. REWI will email you when it is decided.'))
            return toolkit.redirect_to(_my_page())
    pending = actions._pending(user.id) if not user.sysadmin else None
    active = model.Session.query(am.WarehouseGrant).filter(
        am.WarehouseGrant.user_id == user.id,
        am.WarehouseGrant.revoked_at.is_(None),
        am.WarehouseGrant.expires_at > am.now()).first()
    return toolkit.render('rewi_warehouse_access/request.html', {
        'data': data, 'errors': errors, 'pending': pending,
        'active_grant': active, 'max_days': cfg.max_days(),
        'max_date': _today_plus(cfg.max_days()), 'min_date': _today_plus(1),
        'terms_version': cfg.terms_version(),
        'is_sysadmin': bool(user.sysadmin)})


@bp.route('/warehouse-access/request/<id>/withdraw', methods=['POST'])
def withdraw(id: str):
    if not _logged_in():
        return _login()
    return _post('rewi_warehouse_access_request_withdraw', {'id': id},
                 toolkit._('Request withdrawn.'), _my_page())


@bp.route('/user/<name>/warehouse-access')
def user_page(name: str):
    if not _logged_in():
        return _login()
    target = model.User.get(name)
    current = toolkit.current_user
    if target is None:
        return toolkit.abort(404, toolkit._('User not found'))
    is_myself = target.id == current.id
    if not is_myself and not current.sysadmin:
        return toolkit.abort(403, toolkit._('Not authorized to see this '
                                            'page'))
    which = {} if is_myself else {'user_id': target.id}
    user_dict = toolkit.get_action('user_show')(_context(), {'id': target.id})
    return toolkit.render('rewi_warehouse_access/user.html', {
        'user_dict': user_dict, 'is_myself': is_myself,
        'about_formatted': h.render_markdown(user_dict.get('about') or ''),
        'requests': _call('rewi_warehouse_access_request_list', which),
        'grants': _call('rewi_warehouse_grant_list', which),
        'database': cfg.database_name(),
    })


# -- password ---------------------------------------------------------------------

@bp.route('/warehouse-access/password/<token>', methods=['GET', 'POST'])
def password(token: str):
    if not _logged_in():
        return _login()
    grant = actions.grant_for_token(token)
    errors: Dict[str, Any] = {}
    if grant is not None and grant.user_id != toolkit.current_user.id:
        return toolkit.abort(403, toolkit._(
            'This link belongs to another account. Log in as the person '
            'it was sent to.'))
    if grant is not None and request.method == 'POST':
        try:
            _call('rewi_warehouse_grant_set_password', {
                'token': token,
                'password': request.form.get('password') or '',
                'password_confirm': request.form.get('password_confirm') or ''})
        except toolkit.ValidationError as exc:
            errors = _errors(exc)
        else:
            h.flash_success(toolkit._(
                'Password saved. Your login will be ready in a minute; we '
                'will email you when it is.'))
            return toolkit.redirect_to(_my_page())
    return toolkit.render('rewi_warehouse_access/password.html', {
        'grant': actions.grant_dict(grant) if grant is not None else None,
        'errors': errors, 'min_length': 14})


@bp.route('/warehouse-access/grant/<id>/password-link', methods=['POST'])
def password_link(id: str):
    if not _logged_in():
        return _login()
    back = request.form.get('came_from') or _my_page()
    if not back.startswith('/') or back.startswith('//'):
        back = _my_page()
    return _post('rewi_warehouse_grant_password_link', {'id': id},
                 toolkit._('A new link was emailed. Earlier links no longer '
                           'work.'), back)


# -- downloads --------------------------------------------------------------------

@bp.route('/warehouse-access/grant/<id>/extract', methods=['POST'])
def prepare_extract(id: str):
    if not _logged_in():
        return _login()
    return _post('rewi_warehouse_grant_extract_request', {'id': id},
                 toolkit._('Your download is being prepared. We will email '
                           'you when it is ready.'), _my_page())


@bp.route('/warehouse-access/grant/<id>/download')
def download(id: str):
    """The extract, for the grant's own user only, while the grant is in
    force. Every download is audited."""
    if not _logged_in():
        return _login()
    grant = model.Session.query(am.WarehouseGrant).get(id)
    user = toolkit.current_user
    if grant is None or grant.user_id != user.id:
        return toolkit.abort(404, toolkit._('Not found'))
    if not grant.is_active():
        return toolkit.abort(403, toolkit._('This grant has ended.'))
    path = jobs.extract_path(grant)
    if grant.extract_status != 'ready' or not path or \
            not os.path.exists(path):
        return toolkit.abort(404, toolkit._('No download is ready.'))
    audit.write_audit(user.id, 'warehouse_access.download',
                      'warehouse_grant', grant.id, None,
                      {'size': grant.extract_size,
                       'built_at': grant.extract_built_at.isoformat()
                       if grant.extract_built_at else None})
    name = 'rewi-warehouse-{}.zip'.format(
        (grant.extract_built_at or am.now()).strftime('%Y%m%d'))
    response = send_file(path, mimetype='application/zip',
                         as_attachment=True, download_name=name,
                         max_age=0)
    response.headers['Cache-Control'] = 'no-store, private'
    request.environ['__no_cache__'] = True
    return response


# -- review (sysadmins) -----------------------------------------------------------

def _require_sysadmin():
    if not _logged_in():
        return _login()
    if not toolkit.current_user.sysadmin:
        return toolkit.abort(403, toolkit._('Only sysadmins can review '
                                            'Warehouse access.'))
    return None


def _org_options():
    rows = (model.Session.query(model.Group.id, model.Group.title,
                                model.Group.name)
            .filter(model.Group.is_organization.is_(True),
                    model.Group.state == 'active')
            .order_by(model.Group.title).all())
    return [{'value': r[0], 'text': r[1] or r[2]} for r in rows]


@bp.route('/ckan-admin/warehouse-access')
def review():
    blocked = _require_sysadmin()
    if blocked is not None:
        return blocked
    requests_ = _call('rewi_warehouse_access_request_list',
                      {'all': True, 'limit': 200})
    pending = [r for r in requests_ if r['status'] == 'pending']
    decided = [r for r in requests_ if r['status'] != 'pending'][:50]
    states = scopes.state_names()
    return toolkit.render('rewi_warehouse_access/review.html', {
        'pending': pending, 'decided': decided,
        'grants': _call('rewi_warehouse_grant_list', {'all': True,
                                                      'limit': 200}),
        'org_options': _org_options(),
        'type_options': actions.known_package_types(),
        'state_options': sorted(states.items(), key=lambda kv: kv[1]),
        'login_names': {r['id']: _default_login(r) for r in pending},
        'max_days': cfg.max_days(),
    })


def _default_login(req: Dict[str, Any]) -> str:
    from ckanext.rewi_schemas.warehouse.analysts import gatekeeper
    name = (req.get('requester') or {}).get('name') or ''
    return gatekeeper.login_name_for(name)


@bp.route('/ckan-admin/warehouse-access/request/<id>/decide',
          methods=['POST'])
def decide(id: str):
    blocked = _require_sysadmin()
    if blocked is not None:
        return blocked
    data = _form()
    data['id'] = id
    decision = data.get('decision')
    success = toolkit._('Request approved.') if decision == 'approve' \
        else toolkit._('Request denied.')
    return _post('rewi_warehouse_access_request_decide', data, success,
                 h.url_for('rewi_warehouse_access.review'))


@bp.route('/ckan-admin/warehouse-access/grant/<id>/revoke', methods=['POST'])
def revoke(id: str):
    blocked = _require_sysadmin()
    if blocked is not None:
        return blocked
    return _post('rewi_warehouse_access_request_revoke',
                 {'id': id, 'reason': request.form.get('reason') or ''},
                 toolkit._('Access revoked. The login is being dropped.'),
                 h.url_for('rewi_warehouse_access.review'))


def get_blueprints():
    return [bp]
