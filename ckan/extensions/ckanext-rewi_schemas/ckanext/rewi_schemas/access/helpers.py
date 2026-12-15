# encoding: utf-8
"""Template helpers of rewi_access (architecture.md 6.2, 6.4 E8, 6.5).

All of them answer for the current visitor (``toolkit.current_user``) and
never raise: a template must render even when a table is missing or the
visitor is anonymous.
"""
import datetime
import logging
from typing import Any, Dict, List, Optional

import ckan.model as model
from ckan.plugins import toolkit

from ckanext.rewi_schemas.access import config as cfg
from ckanext.rewi_schemas.access import model as am
from ckanext.rewi_schemas.access import policy

log = logging.getLogger(__name__)

TIER_INFO = {
    cfg.PUBLIC: {
        'label': 'Public',
        'summary': 'Open data under CC BY-SA 4.0. Any registered user '
                   'can download the files.',
        'icon': 'globe',
    },
    cfg.META_ONLY: {
        'label': 'Restricted Access',
        'summary': 'Owner-managed. The description is public. Files are '
                   'shared on request: the owning organization may grant '
                   'time-limited downloads.',
        'icon': 'lock-open',
    },
    cfg.PRIVATE: {
        'label': 'Private',
        'summary': 'Hidden. Visible only to members of the owning '
                   'organization.',
        'icon': 'lock',
    },
}


def _user() -> Optional[model.User]:
    try:
        return policy.user_object(toolkit.current_user)
    except Exception:  # no request (CLI rendering)
        return None


def rewi_role_label(role: Optional[str]) -> str:
    """REWI's name for a CKAN role (R22): admin = Administrator, editor =
    Data Manager, member = Viewer. Accepts CKAN's display names ("Admin")
    too, as the member lists pass them."""
    if not role:
        return ''
    key = str(role).strip().lower()
    return toolkit._(cfg.ROLE_LABELS.get(key, str(role)))


def rewi_role_options(roles: Optional[List[Dict[str, str]]] = None
                      ) -> List[Dict[str, str]]:
    """``member_roles_list`` options with REWI labels, for member_new."""
    if roles is None:
        roles = [{'value': r} for r in cfg.ROLES]
    return [{'value': r['value'], 'text': rewi_role_label(r['value'])}
            for r in roles]


def rewi_role_descriptions() -> List[Dict[str, str]]:
    return [
        {'role': 'admin', 'label': rewi_role_label('admin'),
         'text': toolkit._('Adds and removes members, approves membership '
                           'requests, and everything a Data Manager can '
                           'do.')},
        {'role': 'editor', 'label': rewi_role_label('editor'),
         'text': toolkit._('Creates, updates and deletes datasets and '
                           'decides access requests.')},
        {'role': 'member', 'label': rewi_role_label('member'),
         'text': toolkit._("Reads and downloads all of the organization's "
                           'data, including Private and Restricted '
                           'Access datasets.')},
    ]


def rewi_can_download(resource_id: Optional[str]) -> bool:
    """E3 for the current visitor (E8 hides previews when False)."""
    try:
        resource = model.Resource.get(resource_id) if resource_id else None
        return policy.decide(_user(), resource).allowed
    except Exception:
        log.warning('rewi_can_download failed for %s', resource_id,
                    exc_info=True)
        return False


def rewi_user_grant(package_id: Optional[str]) -> Optional[Dict[str, Any]]:
    """The visitor's longest-running active grant on a dataset, or None."""
    user = _user()
    if user is None or not package_id:
        return None
    pkg = model.Package.get(package_id)
    if pkg is None:
        return None
    try:
        grants = am.active_grants(user.id, pkg.id)
    except Exception:
        model.Session.rollback()
        return None
    return grants[0].as_dict() if grants else None


def rewi_user_pending_request(package_id: Optional[str]
                              ) -> Optional[Dict[str, Any]]:
    user = _user()
    pkg = model.Package.get(package_id) if package_id else None
    if user is None or pkg is None:
        return None
    try:
        req = am.pending_request(user.id, pkg.id)
    except Exception:
        model.Session.rollback()
        return None
    return req.as_dict() if req is not None else None


def rewi_tier_info(tier: Optional[str]) -> Dict[str, str]:
    """Label, one-sentence summary and icon of a tier (R21)."""
    info = TIER_INFO.get(tier or '', TIER_INFO[cfg.DEFAULT_TIER])
    return {'tier': tier if tier in TIER_INFO else cfg.DEFAULT_TIER,
            'label': toolkit._(info['label']),
            'summary': toolkit._(info['summary']),
            'icon': info['icon']}


def rewi_is_org_member(org_id: Optional[str]) -> bool:
    """Any role in the organization, or sysadmin."""
    return policy.is_member_or_sysadmin(_user(), org_id)


def rewi_can_request_access(pkg: Optional[Dict[str, Any]]) -> bool:
    """Show the "Request access" button: Restricted Access, or Public under
    embargo (policy.takes_requests), and the visitor is anonymous (the
    button leads to login) or a non-member."""
    if not pkg or not policy.takes_requests_dict(pkg):
        return False
    user = _user()
    if user is None:
        return True
    return not policy.is_member_or_sysadmin(user, pkg.get('owner_org'))


def rewi_takes_requests(pkg: Optional[Dict[str, Any]]) -> bool:
    """Restricted Access, or Public under embargo: outsiders get the files
    by grant (or as listed project members), so access requests are
    accepted (architecture.md 6.5, 6.7)."""
    return bool(pkg) and policy.takes_requests_dict(pkg)


def rewi_embargo(pkg: Optional[Dict[str, Any]]) -> Optional[Dict[str, str]]:
    """``{until, reason}`` while the dataset is under embargo, else None."""
    from ckanext.rewi_schemas.access import embargo
    if not pkg or not embargo.dict_embargoed(pkg):
        return None
    until = embargo.as_date(embargo.until_of_dict(pkg))
    return {'until': until.isoformat(),
            'reason': (pkg.get(embargo.REASON_FIELD) or '').strip()}


def rewi_contribution_consent(data: Optional[Dict[str, Any]] = None
                              ) -> Dict[str, Any]:
    """The consent statement for contributing to the Evidence Warehouse
    (access/consent.py): ``{statement, explanation, docs_url, needed}``.
    ``needed`` is False when the dataset in ``data`` already contributes by
    its owner's choice."""
    from ckanext.rewi_schemas.access import consent
    return {'statement': toolkit._(consent.STATEMENT),
            'explanation': toolkit._(consent.EXPLANATION),
            'docs_url': consent.DOCS_PATH,
            'needed': consent.needed_for(data) if data is not None
            else True}


def rewi_can_request_membership(org_id: Optional[str]) -> bool:
    user = _user()
    if user is None or not org_id:
        return False
    return not policy.is_org_member(user, org_id) and not user.sysadmin


def rewi_pending_membership(org_id: Optional[str]) -> bool:
    user = _user()
    if user is None or not org_id:
        return False
    try:
        return am.pending_membership(user.id, org_id) is not None
    except Exception:
        model.Session.rollback()
        return False


def rewi_can_manage_access(org_id: Optional[str]) -> bool:
    from ckanext.rewi_schemas.access.auth import can_manage_access
    return can_manage_access(_user(), org_id)


def rewi_can_manage_membership(org_id: Optional[str]) -> bool:
    from ckanext.rewi_schemas.access.auth import can_manage_membership
    return can_manage_membership(_user(), org_id)


def rewi_pending_access_count(org_id: Optional[str]) -> int:
    if not org_id:
        return 0
    try:
        return model.Session.query(am.AccessRequest).filter(
            am.AccessRequest.org_id == org_id,
            am.AccessRequest.status == am.PENDING).count()
    except Exception:
        model.Session.rollback()
        return 0


def rewi_pending_membership_count(org_id: Optional[str]) -> int:
    if not org_id:
        return 0
    try:
        return model.Session.query(am.MembershipRequest).filter(
            am.MembershipRequest.org_id == org_id,
            am.MembershipRequest.status == am.PENDING).count()
    except Exception:
        model.Session.rollback()
        return 0


def rewi_grant_days() -> Dict[str, int]:
    return {'default': cfg.default_grant_days(),
            'max': cfg.max_grant_days()}


def rewi_date(value: Any) -> str:
    """``YYYY-MM-DD HH:MM`` UTC for ISO strings and datetimes."""
    from ckanext.rewi_schemas.access.governance import as_utc
    moment = as_utc(value)
    return moment.strftime('%Y-%m-%d %H:%M UTC') if moment else ''


def rewi_date_after(days: Any) -> str:
    """``YYYY-MM-DD`` of today (UTC) plus ``days``, for date inputs."""
    try:
        days = int(days)
    except (TypeError, ValueError):
        days = cfg.default_grant_days()
    return (am.now() + datetime.timedelta(days=days)).strftime('%Y-%m-%d')


def rewi_study_area_map(pkg: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """The dataset page's study area map (study_area.dataset_map), from the
    already-redacted package dict the page was rendered with."""
    from ckanext.rewi_schemas.access import study_area
    try:
        return study_area.dataset_map(pkg or {})
    except Exception:  # the page must render without the map
        log.exception('Study area map failed for %s', (pkg or {}).get('id'))
        return None


def rewi_study_area_tiles() -> str:
    """The tile basemap settings for the map modules, as JSON text ('' when
    tiles are off). Plain str, so Jinja escapes it in an attribute."""
    import json
    tiles = cfg.study_area_tiles()
    return json.dumps(tiles) if tiles else ''


def rewi_verification_hours() -> int:
    return cfg.verification_hours()


def get_helpers() -> Dict[str, Any]:
    from ckanext.rewi_schemas.access import comments
    return {
        'rewi_comments_enabled': comments.rewi_comments_enabled,
        'rewi_comments_readable': comments.rewi_comments_readable,
        'rewi_role_label': rewi_role_label,
        'rewi_role_options': rewi_role_options,
        'rewi_role_descriptions': rewi_role_descriptions,
        'rewi_can_download': rewi_can_download,
        'rewi_user_grant': rewi_user_grant,
        'rewi_user_pending_request': rewi_user_pending_request,
        'rewi_tier_info': rewi_tier_info,
        'rewi_is_org_member': rewi_is_org_member,
        'rewi_can_request_access': rewi_can_request_access,
        'rewi_takes_requests': rewi_takes_requests,
        'rewi_embargo': rewi_embargo,
        'rewi_contribution_consent': rewi_contribution_consent,
        'rewi_can_request_membership': rewi_can_request_membership,
        'rewi_pending_membership': rewi_pending_membership,
        'rewi_can_manage_access': rewi_can_manage_access,
        'rewi_can_manage_membership': rewi_can_manage_membership,
        'rewi_pending_access_count': rewi_pending_access_count,
        'rewi_pending_membership_count': rewi_pending_membership_count,
        'rewi_grant_days': rewi_grant_days,
        'rewi_date': rewi_date,
        'rewi_date_after': rewi_date_after,
        'rewi_study_area_map': rewi_study_area_map,
        'rewi_study_area_tiles': rewi_study_area_tiles,
        'rewi_verification_hours': rewi_verification_hours,
    }
