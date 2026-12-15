# encoding: utf-8
"""Who may link what to a research project (architecture.md 7.3).

One rule, used by the ``rewi_can_link_project`` validator and by the
``rewi_project_choices`` helper that fills the form's project select, so the
form never offers a project the save would then refuse:

    The editing user is a sysadmin, a member (any role) of the project's
    ``owner_org`` or of one of its ``partner_orgs``, or is listed in its
    ``project_members``.

This stops anyone from attaching spam or hostile records to someone else's
project. Being listed in ``project_members`` also lets a person download the
project's Restricted Access and embargoed datasets (access/policy.py,
architecture.md 7.3); partner organizations' members only if listed.

Everything reads the database rather than the search index, so a decision
never depends on whether Solr has caught up.
"""
from typing import Any, Dict, Iterable, List, Optional, Set

import ckan.model as model

from ckanext.rewi_schemas.research import config as cfg
from ckanext.rewi_schemas.research.indexing import as_list, as_records
from ckanext.rewi_schemas.research.search_params import quote_value


def _active(pkg: Optional[model.Package],
            dataset_type: str) -> Optional[model.Package]:
    if pkg is None or pkg.type != dataset_type or pkg.state != 'active':
        return None
    return pkg


def get_project(ref: Any) -> Optional[model.Package]:
    """The active project with this id or name, else None."""
    if not isinstance(ref, str) or not ref.strip():
        return None
    return _active(model.Package.get(ref.strip()), cfg.PROJECT)


def get_dataset(ref: Any) -> Optional[model.Package]:
    """The active dataset (type ``dataset``) with this id or name."""
    if not isinstance(ref, str) or not ref.strip():
        return None
    return _active(model.Package.get(ref.strip()), cfg.DATASET)


def get_user(ref: Any) -> Optional[model.User]:
    """The active user with this id or name, else None."""
    if not isinstance(ref, str) or not ref.strip():
        return None
    user = model.User.get(ref.strip())
    if user is None or user.state != 'active':
        return None
    return user


def get_organization(ref: Any) -> Optional[model.Group]:
    if not isinstance(ref, str) or not ref.strip():
        return None
    group = model.Group.get(ref.strip())
    if group is None or not group.is_organization or group.state != 'active':
        return None
    return group


def context_user(context: Dict[str, Any]) -> Optional[model.User]:
    """The user an action runs as (``auth_user_obj`` or ``user``)."""
    user = context.get('auth_user_obj')
    if isinstance(user, model.User):
        return user if user.state == 'active' else None
    return get_user(context.get('user') or '')


def current_user() -> Optional[model.User]:
    """The logged-in user of the current request, or None (anonymous, or
    outside a request: CLI, background job)."""
    from ckan.plugins import toolkit
    try:
        user = toolkit.current_user
        if not user or getattr(user, 'is_anonymous', True):
            return None
        name = getattr(user, 'name', None)
    except (RuntimeError, AttributeError, TypeError):
        return None
    return get_user(name) if name else None


def user_org_ids(user: Optional[model.User]) -> Set[str]:
    """Ids of the active organizations ``user`` belongs to, in any role.

    Queried directly rather than through ``User.get_group_ids``, which
    caches on the user object for the session and keeps deleted
    organizations.
    """
    if user is None:
        return set()
    rows = model.Session.query(model.Member.group_id).join(
        model.Group, model.Group.id == model.Member.group_id).filter(
        model.Member.table_name == 'user',
        model.Member.table_id == user.id,
        model.Member.state == 'active',
        model.Group.is_organization.is_(True),
        model.Group.state == 'active',
    )
    return {row[0] for row in rows}


def partner_org_ids(project: model.Package) -> List[str]:
    return as_list((project.extras or {}).get(cfg.PARTNER_ORGS_FIELD))


def member_refs(project: model.Package) -> List[Dict[str, Any]]:
    """The stored ``project_members`` records ({user, role})."""
    return as_records((project.extras or {}).get(cfg.MEMBERS_FIELD))


def is_listed_member(user: Optional[model.User],
                     project: model.Package) -> bool:
    """True when ``user`` appears in ``project_members``.

    Members are stored by user name (readable on the edit form) but a name
    can change, so each stored reference is resolved to a user.
    """
    if user is None:
        return False
    for record in member_refs(project):
        ref = str(record.get('user') or '').strip()
        if not ref:
            continue
        if ref in (user.id, user.name):
            return True
        found = get_user(ref)
        if found is not None and found.id == user.id:
            return True
    return False


def can_link(user: Optional[model.User], project: model.Package) -> bool:
    """The linking rule (module docstring)."""
    if user is None:
        return False
    if user.sysadmin:
        return True
    project_orgs = set(partner_org_ids(project))
    if project.owner_org:
        project_orgs.add(project.owner_org)
    if project_orgs & user_org_ids(user):
        return True
    return is_listed_member(user, project)


def linkable_projects_fq(user: Optional[model.User]) -> Optional[str]:
    """A Solr filter for the projects ``user`` may link, or None when the
    user may link none (anonymous)."""
    if user is None:
        return None
    base = '+dataset_type:{}'.format(cfg.PROJECT)
    if user.sysadmin:
        return base
    clauses = ['{}:{}'.format(cfg.list_key('project_member_ids'),
                              quote_value(user.id))]
    org_ids = sorted(user_org_ids(user))
    if org_ids:
        values = ' OR '.join(quote_value(org_id) for org_id in org_ids)
        clauses.append('owner_org:({})'.format(values))
        clauses.append('{}:({})'.format(cfg.list_key('partner_org_ids'),
                                        values))
    return '{} +({})'.format(base, ' OR '.join(clauses))


def paper_with_doi(doi: str, own_id: Optional[str]) -> Optional[model.Package]:
    """Another active or draft paper that already has ``doi``.

    Checked in the database rather than with package_search (fq=paper_doi):
    the index would miss private and draft papers and anything saved
    moments ago.
    """
    rows = model.Session.query(model.Package).join(
        model.PackageExtra,
        model.PackageExtra.package_id == model.Package.id).filter(
        model.PackageExtra.key == cfg.DOI_FIELD,
        model.PackageExtra.value == doi,
        model.Package.type == cfg.PAPER,
        model.Package.state != 'deleted',
    )
    for pkg in rows:
        if pkg.id != own_id and (pkg.extras or {}).get(cfg.DOI_FIELD) == doi:
            return pkg
    return None


def ids_fq(field: str, ids: Iterable[str]) -> str:
    """``+field:("a" OR "b")`` for a non-empty list of ids."""
    return '+{}:({})'.format(
        field, ' OR '.join(quote_value(value) for value in ids))


# -- Private datasets stay out of projects and papers ------------------------
# (client decision 2026-12-14, architecture.md 7.2)

PRIVATE_TIER = 'private'


def is_private_dataset(pkg: Optional[model.Package]) -> bool:
    """Whether ``pkg`` is a Private dataset (its tier, or CKAN's flag for a
    record without one)."""
    if pkg is None:
        return False
    tier = (pkg.extras or {}).get(cfg.TIER_FIELD)
    if tier:
        return tier == PRIVATE_TIER
    return bool(pkg.private)


def papers_listing(dataset_id: str) -> List[model.Package]:
    """Papers (not deleted) whose ``related_datasets`` hold ``dataset_id``,
    read from the database."""
    if not dataset_id:
        return []
    rows = model.Session.query(model.Package).join(
        model.PackageExtra,
        model.PackageExtra.package_id == model.Package.id).filter(
        model.PackageExtra.key == cfg.RELATED_DATASETS_FIELD,
        model.PackageExtra.value.contains(dataset_id),
        model.Package.type == cfg.PAPER,
        model.Package.state != 'deleted',
    ).order_by(model.Package.title)
    return [pkg for pkg in rows if dataset_id in as_list(
        (pkg.extras or {}).get(cfg.RELATED_DATASETS_FIELD))]
