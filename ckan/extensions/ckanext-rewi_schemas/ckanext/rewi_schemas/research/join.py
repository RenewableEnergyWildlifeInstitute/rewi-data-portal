# encoding: utf-8
""""Request to Join" a research project (client request 2026-11-20).

Anyone with an active account who cannot already link work to a project
(links.can_link) may ask to join it as a person. Administrators of the
project's lead organization (and sysadmins) approve or deny. Approval adds
the person to the project's ``project_members`` with the role chosen then,
which lets them link their datasets and papers (links.can_link) and lists
the project under their projects. Their own organization is never added or
named, so a member of a hidden organization (access/hidden_orgs.py) can
take part without that organization being discoverable.

The requests are in ``rewi_project_join_request`` (access/model.py); every
step is written to ``rewi_audit`` and mailed (requester's email included,
as for membership requests, to help spot fake accounts).
"""
import logging
from typing import Any, Dict, List, Optional

import ckan.model as model
from ckan.plugins import toolkit

from ckanext.rewi_schemas.research import config as cfg
from ckanext.rewi_schemas.research import links

log = logging.getLogger(__name__)

ROLES = ('PI', 'Co-I', 'Data Manager', 'Field Lead', 'Contributor')
DEFAULT_ROLE = 'Contributor'
DECISIONS = ('approve', 'deny')


def _am():
    from ckanext.rewi_schemas.access import model as am
    return am


def _error(field: str, message: str) -> toolkit.ValidationError:
    return toolkit.ValidationError({field: [message]})


def _project(ref: Any) -> model.Package:
    project = links.get_project(ref)
    if project is None:
        raise toolkit.ObjectNotFound(toolkit._('Project not found'))
    return project


def _actor(context) -> model.User:
    user = links.context_user(context)
    if user is None:
        raise toolkit.NotAuthorized(toolkit._('Log in first.'))
    return user


def can_decide(user: Optional[model.User], project: model.Package) -> bool:
    """Administrators of the lead organization, and sysadmins."""
    if user is None:
        return False
    if user.sysadmin:
        return True
    if not project.owner_org:
        return False
    import ckan.authz as authz
    return authz.has_user_permission_for_group_or_org(
        project.owner_org, user.name, 'membership')


def pending_for(user: Optional[model.User], project: model.Package
                ) -> Optional[Any]:
    if user is None:
        return None
    am = _am()
    return (model.Session.query(am.ProjectJoinRequest)
            .filter(am.ProjectJoinRequest.user_id == user.id,
                    am.ProjectJoinRequest.project_id == project.id,
                    am.ProjectJoinRequest.status == am.PENDING).first())


def can_request(user: Optional[model.User], project: model.Package) -> bool:
    return bool(user is not None and user.state == 'active'
                and project.state == 'active'
                and not links.can_link(user, project))


def _user_summary(user_id: Optional[str], with_email: bool = False
                  ) -> Optional[Dict[str, Any]]:
    user = model.User.get(user_id) if user_id else None
    if user is None:
        return None
    out = {'id': user.id, 'name': user.name,
           'display_name': user.display_name}
    if with_email:
        out['email'] = user.email
        out['created'] = user.created.isoformat() if user.created else None
    return out


def request_dict(req) -> Dict[str, Any]:
    """Only the requester and the deciders can read these, so the
    requester's email is included."""
    out = req.as_dict()
    project = model.Package.get(req.project_id)
    out['project'] = {'id': project.id, 'name': project.name,
                      'title': project.title} if project else None
    out['user'] = _user_summary(req.user_id, with_email=True)
    out['decider'] = _user_summary(req.decided_by)
    return out


def _deciders(project: model.Package) -> List[model.User]:
    from ckanext.rewi_schemas.access import mail
    return mail.administrators(project.owner_org)


def _mail(users, subject, template, **extra) -> None:
    from ckanext.rewi_schemas.access import mail
    try:
        mail.send_many(users, subject, template, extra)
    except Exception:
        log.exception('Project join mail "%s" not sent', subject)


def _audit(actor_id, action, req, project, detail=None) -> None:
    from ckanext.rewi_schemas.access import audit
    audit.write_audit(actor_id, action, 'project_join_request', req.id,
                      project.owner_org,
                      dict(detail or {}, project_id=project.id,
                           user_id=req.user_id), commit=False)


# -- actions -----------------------------------------------------------------

def rewi_project_join_request_create(context, data_dict):
    """Ask to join a project.

    :param project_id: the project (id or name)
    :param requested_role: one of PI, Co-I, Data Manager, Field Lead,
        Contributor (default Contributor)
    :param message: optional, to the deciders
    """
    toolkit.check_access('rewi_project_join_request_create', context,
                         data_dict)
    user = _actor(context)
    project = _project(data_dict.get('project_id') or data_dict.get('id'))
    if links.can_link(user, project):
        raise _error('project_id', toolkit._(
            'You already work on this project.'))
    if pending_for(user, project) is not None:
        raise _error('project_id', toolkit._(
            'You have already asked to join this project.'))
    role = data_dict.get('requested_role') or DEFAULT_ROLE
    if role not in ROLES:
        raise _error('requested_role', toolkit._('Choose a role.'))
    message = (data_dict.get('message') or '').strip()[:2000] or None
    am = _am()
    req = am.ProjectJoinRequest(project_id=project.id, user_id=user.id,
                                requested_role=role, message=message)
    model.Session.add(req)
    model.Session.flush()
    _audit(user.id, 'rewi_project_join_request_create', req, project,
           {'requested_role': role})
    model.Session.commit()
    _mail(_deciders(project),
          toolkit._('Request to join {}').format(project.title or
                                                project.name),
          'project_join_request_new.txt', request=req, project=project,
          requester=user)
    return request_dict(req)


def rewi_project_join_request_list(context, data_dict):
    """A project's requests (its deciders) or the caller's own.

    :param project_id: optional; without it, the caller's own requests
    :param status: optional filter
    """
    toolkit.check_access('rewi_project_join_request_list', context,
                         data_dict)
    user = _actor(context)
    am = _am()
    query = model.Session.query(am.ProjectJoinRequest)
    if data_dict.get('project_id'):
        project = _project(data_dict['project_id'])
        query = query.filter(am.ProjectJoinRequest.project_id == project.id)
    else:
        query = query.filter(am.ProjectJoinRequest.user_id == user.id)
    if data_dict.get('status'):
        query = query.filter(
            am.ProjectJoinRequest.status == data_dict['status'])
    rows = query.order_by(am.ProjectJoinRequest.created.desc()).limit(
        500).all()
    return [request_dict(row) for row in rows]


def _add_member(project: model.Package, user: model.User,
                role: str) -> None:
    """Append {user, role} to project_members, as the site (the decider's
    approval is the authorisation)."""
    members = [dict(m) for m in links.member_refs(project)
               if isinstance(m, dict)]
    if not any((m.get('user') in (user.name, user.id)) for m in members):
        members.append({'user': user.name, 'role': role})
    site = toolkit.get_action('get_site_user')({'ignore_auth': True}, {})
    toolkit.get_action('package_patch')(
        {'user': site['name'], 'ignore_auth': True},
        {'id': project.id, cfg.MEMBERS_FIELD: members})


def rewi_project_join_request_decide(context, data_dict):
    """Approve or deny.

    :param id: the request
    :param decision: approve or deny
    :param role: the role to give (default: the one asked for)
    :param note: optional, to the requester
    """
    toolkit.check_access('rewi_project_join_request_decide', context,
                         data_dict)
    actor = _actor(context)
    am = _am()
    req = model.Session.query(am.ProjectJoinRequest).get(data_dict.get('id'))
    if req is None:
        raise toolkit.ObjectNotFound(toolkit._('Request not found'))
    if req.status != am.PENDING:
        raise _error('id', toolkit._('This request was already decided.'))
    decision = data_dict.get('decision')
    if decision not in DECISIONS:
        raise _error('decision', toolkit._('Choose approve or deny.'))
    project = _project(req.project_id)
    requester = model.User.get(req.user_id)
    role = data_dict.get('role') or req.requested_role or DEFAULT_ROLE
    if role not in ROLES:
        raise _error('role', toolkit._('Choose a role.'))
    if decision == 'approve':
        if requester is None or requester.state != 'active':
            raise _error('id', toolkit._(
                'The requester\'s account is no longer active.'))
        _add_member(project, requester, role)
        req.decided_role = role
    req.status = 'approved' if decision == 'approve' else 'denied'
    req.decided_by = actor.id
    req.decided_at = _am().now()
    req.decision_note = (data_dict.get('note') or '').strip()[:2000] or None
    _audit(actor.id, 'rewi_project_join_request_decide', req, project,
           {'decision': decision, 'role': req.decided_role})
    model.Session.commit()
    if requester is not None:
        _mail([requester], toolkit._('Your request to join {}').format(
            project.title or project.name),
            'project_join_request_decided.txt', request=req,
            project=project)
    return request_dict(req)


def rewi_project_join_request_withdraw(context, data_dict):
    """The requester withdraws a pending request.

    :param id: the request
    """
    toolkit.check_access('rewi_project_join_request_withdraw', context,
                         data_dict)
    user = _actor(context)
    am = _am()
    req = model.Session.query(am.ProjectJoinRequest).get(data_dict.get('id'))
    if req is None or req.user_id != user.id:
        raise toolkit.ObjectNotFound(toolkit._('Request not found'))
    if req.status != am.PENDING:
        raise _error('id', toolkit._('This request was already decided.'))
    req.status = 'withdrawn'
    project = _project(req.project_id)
    _audit(user.id, 'rewi_project_join_request_withdraw', req, project)
    model.Session.commit()
    return request_dict(req)


# -- auth ---------------------------------------------------------------------

def _ok():
    return {'success': True}


def _no(msg=None):
    return {'success': False, 'msg': msg or toolkit._('Not authorized')}


def _visible_project(context, ref) -> Optional[model.Package]:
    project = links.get_project(ref)
    if project is None:
        return None
    try:
        toolkit.check_access('package_show', dict(context),
                             {'id': project.id})
    except (toolkit.NotAuthorized, toolkit.ObjectNotFound):
        return None
    return project


def create_auth(context, data_dict):
    user = links.context_user(context)
    if user is None or user.state != 'active':
        return _no(toolkit._('Log in to ask to join a project.'))
    project = _visible_project(context, data_dict.get('project_id')
                               or data_dict.get('id'))
    return _ok() if project is not None else _no()


def list_auth(context, data_dict):
    user = links.context_user(context)
    if user is None:
        return _no()
    if data_dict.get('project_id'):
        project = links.get_project(data_dict['project_id'])
        return _ok() if project is not None and can_decide(
            user, project) else _no()
    return _ok()


def decide_auth(context, data_dict):
    user = links.context_user(context)
    am = _am()
    req = model.Session.query(am.ProjectJoinRequest).get(
        data_dict.get('id')) if data_dict.get('id') else None
    project = links.get_project(req.project_id) if req else None
    return _ok() if project is not None and can_decide(user, project) \
        else _no()


def withdraw_auth(context, data_dict):
    return _ok() if links.context_user(context) is not None else _no()


def get_actions() -> Dict[str, Any]:
    return {
        'rewi_project_join_request_create': rewi_project_join_request_create,
        'rewi_project_join_request_list': rewi_project_join_request_list,
        'rewi_project_join_request_decide': rewi_project_join_request_decide,
        'rewi_project_join_request_withdraw':
            rewi_project_join_request_withdraw,
    }


def get_auth_functions() -> Dict[str, Any]:
    return {
        'rewi_project_join_request_create': create_auth,
        'rewi_project_join_request_list': list_auth,
        'rewi_project_join_request_decide': decide_auth,
        'rewi_project_join_request_withdraw': withdraw_auth,
    }
