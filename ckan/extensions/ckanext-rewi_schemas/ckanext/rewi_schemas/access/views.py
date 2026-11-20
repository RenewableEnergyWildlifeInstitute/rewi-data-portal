# encoding: utf-8
"""Pages of rewi_access (architecture.md 5.4, 6.3, 6.5).

- ``/dataset/<id>/request-access`` (GET form, POST): ask for META-ONLY
  files;
- ``/organization/<id>/access-requests``: the owners' queue and grants;
- ``/access-request/<id>/decide``, ``/access-request/<id>/withdraw``,
  ``/access-grant/<id>/revoke`` (POST);
- ``/user/<name>/access``: someone's own requests, grants and membership
  requests;
- ``/organization/<id>/request-membership`` (GET form, POST);
- ``/organization/<id>/membership-requests``: the Administrators' queue;
- ``/membership-request/<id>/decide``, ``/membership-request/<id>/withdraw``
  (POST);
- ``/dataset/<id>/governance``: the merged governance timeline.

Every page is a thin shell over the actions, which hold all the rules;
every form posts ``h.csrf_input()`` (E12). Anonymous visitors are sent to
the login page instead of being shown a 403.
"""
from typing import Any, Dict

from flask import Blueprint, request

from ckan.plugins import toolkit

from ckanext.rewi_schemas.access import config as cfg
from ckanext.rewi_schemas.access import model as am

bp = Blueprint('rewi_access', __name__)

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


def _show_or_abort(action: str, data_dict: Dict[str, Any]):
    try:
        return _call(action, data_dict)
    except toolkit.ObjectNotFound:
        return toolkit.abort(404, toolkit._('Not found'))
    except toolkit.NotAuthorized:
        return toolkit.abort(403, toolkit._('Not authorized to see this '
                                            'page'))


def _form() -> Dict[str, Any]:
    return {k: v for k, v in request.form.items() if k != '_csrf_token'}


def _error_text(exc: toolkit.ValidationError) -> str:
    parts = []
    for field, messages in (exc.error_dict or {}).items():
        if isinstance(messages, (list, tuple)):
            messages = '; '.join(str(m) for m in messages)
        parts.append('{}: {}'.format(field, messages))
    return ' '.join(parts) or str(exc)


def _back(default: str) -> Any:
    """Redirect to the local ``came_from`` the form sent, or ``default``."""
    came_from = request.form.get('came_from') or ''
    if came_from.startswith('/') and not came_from.startswith('//'):
        return toolkit.redirect_to(came_from)
    return toolkit.redirect_to(default)


def _post_action(action: str, data_dict: Dict[str, Any], success: str,
                 default: str):
    try:
        _call(action, data_dict)
    except toolkit.ObjectNotFound:
        return toolkit.abort(404, toolkit._('Not found'))
    except toolkit.NotAuthorized:
        return toolkit.abort(403, toolkit._('Not authorized'))
    except toolkit.ValidationError as exc:
        h.flash_error(_error_text(exc))
    else:
        h.flash_success(success)
    return _back(default)


def _org_page(endpoint: str, cls, object_id: str) -> str:
    """The organization queue a request or grant belongs to, as the place
    to return to after a decision."""
    import ckan.model as model
    row = model.Session.query(cls).get(object_id)
    org_id = getattr(row, 'org_id', None)
    if row is not None and org_id is None:  # grants carry only the package
        pkg = model.Package.get(row.package_id)
        org_id = pkg.owner_org if pkg is not None else None
    group = model.Group.get(org_id) if org_id else None
    if group is None:
        return h.url_for('home.index')
    return h.url_for(endpoint, id=group.name)


def _dataset_url(pkg: Dict[str, Any]) -> str:
    return h.url_for('{}.read'.format(pkg.get('type') or 'dataset'),
                     id=pkg['name'])


# -- META-ONLY requests -------------------------------------------------------

@bp.route('/dataset/<id>/request-access', methods=['GET', 'POST'])
def request_access(id: str):
    if not _logged_in():
        return _login()
    pkg = _show_or_abort('package_show', {'id': id})
    errors: Dict[str, Any] = {}
    data: Dict[str, Any] = {
        'requested_days': cfg.default_grant_days(),
        'resource_id': request.args.get('resource_id', ''),
    }
    if request.method == 'POST':
        data = _form()
        data['package_id'] = pkg['id']
        try:
            _call('rewi_access_request_create', data)
        except toolkit.NotAuthorized as exc:
            h.flash_error(str(exc) or toolkit._('You cannot request access '
                                                'to this dataset.'))
            return toolkit.redirect_to(_dataset_url(pkg))
        except toolkit.ValidationError as exc:
            errors = exc.error_dict
        else:
            h.flash_success(toolkit._(
                'Your request has been sent to {}. You will get an email '
                'when they decide.').format(
                    (pkg.get('organization') or {}).get('title')
                    or toolkit._('the owners')))
            return toolkit.redirect_to(_dataset_url(pkg))
    return toolkit.render('rewi_access/request_access.html', {
        'pkg_dict': pkg, 'pkg': pkg, 'data': data, 'errors': errors,
        'tier': pkg.get(cfg.TIER_FIELD),
        'grant_days': h.rewi_grant_days(),
    })


@bp.route('/organization/<id>/access-requests')
def org_access_requests(id: str):
    if not _logged_in():
        return _login()
    org = _show_or_abort('organization_show',
                         {'id': id, 'include_datasets': False})
    status = request.args.get('status') or 'pending'
    data = {'org_id': org['id']}
    if status != 'all':
        data['status'] = status
    requests_ = _show_or_abort('rewi_access_request_list', data)
    grants = _show_or_abort('rewi_access_grant_list',
                            {'org_id': org['id'], 'active_only': True})
    return toolkit.render('rewi_access/org_access_requests.html', {
        'group_dict': org, 'group_type': org.get('type') or 'organization',
        'requests': requests_, 'grants': grants, 'status': status,
        'statuses': ('pending', 'approved', 'denied', 'withdrawn',
                     'expired', 'all'),
        'grant_days': h.rewi_grant_days(),
    })


@bp.route('/access-request/<id>/decide', methods=['POST'])
def decide_access_request(id: str):
    if not _logged_in():
        return _login()
    data = _form()
    data['id'] = id
    decision = data.get('decision')
    message = toolkit._('Request approved.') if decision == 'approve' \
        else toolkit._('Request declined.')
    return _post_action('rewi_access_request_decide', data, message,
                        _org_page('rewi_access.org_access_requests',
                                  am.AccessRequest, id))


@bp.route('/access-request/<id>/withdraw', methods=['POST'])
def withdraw_access_request(id: str):
    if not _logged_in():
        return _login()
    return _post_action('rewi_access_request_withdraw', {'id': id},
                        toolkit._('Request withdrawn.'),
                        h.url_for('rewi_access.user_access',
                                  name=toolkit.current_user.name))


@bp.route('/access-grant/<id>/revoke', methods=['POST'])
def revoke_grant(id: str):
    if not _logged_in():
        return _login()
    data = _form()
    data['id'] = id
    return _post_action('rewi_access_grant_revoke', data,
                        toolkit._('Access revoked.'),
                        _org_page('rewi_access.org_access_requests',
                                  am.AccessGrant, id))


@bp.route('/user/<name>/access')
def user_access(name: str):
    if not _logged_in():
        return _login()
    user_dict = _show_or_abort('user_show', {'id': name})
    current = toolkit.current_user
    is_myself = user_dict['name'] == current.name
    if not is_myself and not current.sysadmin:
        return toolkit.abort(403, toolkit._('Not authorized to see this '
                                            'page'))
    target = {} if is_myself else {'user_id': user_dict['id']}
    return toolkit.render('rewi_access/user_access.html', {
        'user_dict': user_dict, 'is_myself': is_myself,
        'is_sysadmin': bool(current.sysadmin),
        'about_formatted': h.render_markdown(user_dict.get('about') or ''),
        'requests': _show_or_abort('rewi_access_request_list', target),
        'grants': _show_or_abort('rewi_access_grant_list', target),
        'memberships': _show_or_abort('rewi_membership_request_list',
                                      target),
    })


# -- membership ---------------------------------------------------------------

@bp.route('/organization/<id>/request-membership', methods=['GET', 'POST'])
def request_membership(id: str):
    if not _logged_in():
        return _login()
    org = _show_or_abort('organization_show',
                         {'id': id, 'include_datasets': False})
    org_url = h.url_for('{}.read'.format(org.get('type') or 'organization'),
                        id=org['name'])
    errors: Dict[str, Any] = {}
    data: Dict[str, Any] = {'requested_role': 'member'}
    if request.method == 'POST':
        data = _form()
        data['org_id'] = org['id']
        try:
            _call('rewi_membership_request_create', data)
        except toolkit.NotAuthorized as exc:
            h.flash_error(str(exc) or toolkit._('You cannot ask to join '
                                                'this organization.'))
            return toolkit.redirect_to(org_url)
        except toolkit.ValidationError as exc:
            errors = exc.error_dict
        else:
            h.flash_success(toolkit._(
                'Your request has been sent to the Administrators of {}.'
            ).format(org.get('title') or org['name']))
            return toolkit.redirect_to(org_url)
    return toolkit.render('rewi_access/request_membership.html', {
        'group_dict': org, 'group_type': org.get('type') or 'organization',
        'data': data, 'errors': errors,
        'roles': [{'value': r, 'text': h.rewi_role_label(r)}
                  for r in cfg.REQUESTABLE_ROLES],
        'pending': h.rewi_pending_membership(org['id']),
    })


@bp.route('/organization/<id>/membership-requests')
def org_membership_requests(id: str):
    if not _logged_in():
        return _login()
    org = _show_or_abort('organization_show',
                         {'id': id, 'include_datasets': False})
    status = request.args.get('status') or 'pending'
    data = {'org_id': org['id']}
    if status != 'all':
        data['status'] = status
    return toolkit.render('rewi_access/org_membership_requests.html', {
        'group_dict': org, 'group_type': org.get('type') or 'organization',
        'requests': _show_or_abort('rewi_membership_request_list', data),
        'status': status,
        'statuses': ('pending', 'approved', 'denied', 'withdrawn', 'all'),
        'roles': h.rewi_role_options(),
    })


@bp.route('/membership-request/<id>/decide', methods=['POST'])
def decide_membership_request(id: str):
    if not _logged_in():
        return _login()
    data = _form()
    data['id'] = id
    message = toolkit._('Member added.') if data.get('decision') == \
        'approve' else toolkit._('Request declined.')
    return _post_action('rewi_membership_request_decide', data, message,
                        _org_page('rewi_access.org_membership_requests',
                                  am.MembershipRequest, id))


@bp.route('/membership-request/<id>/withdraw', methods=['POST'])
def withdraw_membership_request(id: str):
    if not _logged_in():
        return _login()
    return _post_action('rewi_membership_request_withdraw', {'id': id},
                        toolkit._('Request withdrawn.'),
                        h.url_for('rewi_access.user_access',
                                  name=toolkit.current_user.name))


# -- governance ---------------------------------------------------------------

@bp.route('/dataset/<id>/governance')
def governance(id: str):
    pkg = _show_or_abort('package_show', {'id': id})
    result = _show_or_abort('rewi_governance_show', {'id': pkg['id']})
    return toolkit.render('rewi_access/governance.html', {
        'pkg_dict': pkg, 'pkg': pkg,
        'dataset_type': pkg.get('type') or 'dataset',
        'timeline': result,
    })


#: Census outlines for the study area maps' basemap, served from the
#: portal itself so no third party sees which area a page shows
#: (security review M4). Public data; cached for a day.
BOUNDARY_FILES = {'states': 'state', 'counties': 'county'}


@bp.route('/study-area/boundaries/<level>.geojson')
def study_area_boundaries(level: str):
    from flask import send_file
    from ckanext.rewi_schemas.access import geo
    if level not in BOUNDARY_FILES:
        toolkit.abort(404)
    response = send_file(geo.FILES[BOUNDARY_FILES[level]],
                         mimetype='application/geo+json', max_age=86400)
    response.headers['Cache-Control'] = 'public, max-age=86400'
    return response


# -- email verification (verification.py) -------------------------------------

@bp.before_app_request
def after_registration():
    """Right after a self-registration CKAN redirects to user.me, which
    turns an anonymous visitor away with "Not authorized". Show the
    "check your email" page instead (verification.py)."""
    from flask import session
    from ckanext.rewi_schemas.access import verification
    if request.endpoint != 'user.me' or toolkit.current_user.is_authenticated:
        return None
    email = session.pop(verification.SESSION_KEY, None)
    if not email:
        return None
    return toolkit.render('rewi_access/verify_email.html', {
        'status': 'registered', 'email': email})


@bp.route('/account/verify/<token>')
def verify_email(token: str):
    from ckanext.rewi_schemas.access import verification
    result = verification.verify(token)
    if result['status'] == 'verified':
        h.flash_success(toolkit._(
            'Your email address is confirmed and your account is active. '
            'You can log in now.'))
        return h.redirect_to('user.login')
    return toolkit.render('rewi_access/verify_email.html', {
        'status': result['status']})


@bp.route('/account/verify-resend', methods=['GET', 'POST'])
def verify_resend():
    from ckanext.rewi_schemas.access import verification
    sent = False
    if request.method == 'POST':
        verification.resend(request.form.get('email') or '')
        sent = True
    return toolkit.render('rewi_access/verify_email.html', {
        'status': 'sent' if sent else 'resend'})


def get_blueprints():
    return [bp]
