# encoding: utf-8
"""Who may download what (architecture.md 6.4, E3; R2, R20, R21).

One rule, used by every channel (the download view, the datastore API and
dump, validation reports, URL redaction, templates):

====================  =====================================================
anonymous             never (R2)
sysadmin              yes
org member, any role  yes (Viewers read all of their org's data, R22)
``private``           no one else
``public``            any logged-in user (R2, R20), unless under embargo
``meta_only``, or     an active grant for the dataset or resource
``public`` under      (``revoked_at IS NULL AND expires_at > now()``, R21),
embargo               or being listed in ``project_members`` of the
                      dataset's research project (architecture.md 7.3)
====================  =====================================================

An embargo (``rewi_embargo_until``, embargo.py) suspends only the "any
logged-in user" rule of Public (client decision 2026-12-14): the dataset is
then shared like a Restricted Access one, so grants and project members
keep working, and access requests are accepted (:func:`takes_requests`).

The package always comes from the ``Resource`` row, never from the URL, so
``/dataset/<public>/resource/<private-resource>/download`` cannot borrow the
public dataset's tier.
"""
from typing import Dict, Iterable, NamedTuple, Optional, Set

import ckan.authz as authz
import ckan.model as model

from ckanext.rewi_schemas.access import config as cfg
from ckanext.rewi_schemas.access import embargo
from ckanext.rewi_schemas.access import model as access_model


class Decision(NamedTuple):
    allowed: bool
    reason: str
    tier: Optional[str] = None
    grant_id: Optional[str] = None


def tier_of(pkg: model.Package) -> str:
    """The dataset's tier; records without one (legacy rows, types that
    have no tier field) fall back to ``private`` when CKAN's flag says so
    and otherwise to the conservative default, META-ONLY."""
    tier = (pkg.extras or {}).get(cfg.TIER_FIELD)
    if tier in cfg.TIERS:
        return tier
    return cfg.PRIVATE if pkg.private else cfg.DEFAULT_TIER


def user_object(user) -> Optional[model.User]:
    """A ``model.User`` for a name, id, user object or AnonymousUser."""
    if user is None:
        return None
    if isinstance(user, model.User):
        return user if user.is_active else None
    if isinstance(user, str):
        found = model.User.get(user) if user else None
        return found if found is not None and found.is_active else None
    # flask-login's current_user proxy / AnonymousUser
    name = getattr(user, 'name', None)
    if not getattr(user, 'is_authenticated', False) or not name:
        return None
    return user_object(name)


def is_org_member(user: Optional[model.User], org_id: Optional[str]) -> bool:
    """Any role in the owning organization (Viewer, Data Manager, Admin)."""
    if user is None or not org_id:
        return False
    return authz.has_user_permission_for_group_or_org(org_id, user.name,
                                                      'read')


def is_member_or_sysadmin(user: Optional[model.User],
                          org_id: Optional[str]) -> bool:
    if user is None:
        return False
    return bool(user.sysadmin) or is_org_member(user, org_id)


def hidden_package(user, pkg: Optional[model.Package]) -> bool:
    """Whether ``pkg``'s very existence must be hidden from ``user`` (E1,
    R21): a PRIVATE dataset is visible only to the owning organization and
    sysadmins. Used to collapse CKAN's NotAuthorized (403, which names the
    package id) to NotFound (404) for reads of a private dataset a
    non-member asked for by name, so it is indistinguishable from one that
    does not exist and its id never leaks."""
    if pkg is None:
        return False
    if tier_of(pkg) != cfg.PRIVATE:
        return False
    return not is_member_or_sysadmin(user_object(user), pkg.owner_org)


def hidden_from_context(context: Dict, package_ref: Optional[str]) -> bool:
    """:func:`hidden_package` for the caller of an action, resolving the
    dataset from a name or id (the ``NotAuthorized`` only reached us
    because the row exists)."""
    pkg = model.Package.get(package_ref) if package_ref else None
    user = context.get('auth_user_obj') or context.get('user') or None
    return hidden_package(user, pkg)


def decide(user, resource: Optional[model.Resource]) -> Decision:
    """Whether ``user`` may download ``resource`` right now."""
    if resource is None or resource.state == 'deleted':
        return Decision(False, 'not_found')
    pkg = resource.package
    if pkg is None or pkg.state == 'deleted':
        return Decision(False, 'not_found')
    return decide_for_package(user, pkg, resource.id)


def decide_for_package(user, pkg: model.Package,
                       resource_id: Optional[str]) -> Decision:
    tier = tier_of(pkg)
    user = user_object(user)
    if user is None:
        return Decision(False, 'anonymous', tier)
    if user.sysadmin:
        return Decision(True, 'sysadmin', tier)
    if is_org_member(user, pkg.owner_org):
        return Decision(True, 'member', tier)
    if tier == cfg.PRIVATE:
        return Decision(False, 'private', tier)
    embargoed = is_embargoed(pkg)
    if tier == cfg.PUBLIC and not embargoed:
        return Decision(True, 'public', tier)
    grant = access_model.active_grant_for(user.id, pkg.id, resource_id)
    if grant is not None:
        return Decision(True, 'grant', tier, grant.id)
    if is_project_member(user, project_of(pkg)):
        return Decision(True, 'project_member', tier)
    return Decision(False, 'embargoed' if tier == cfg.PUBLIC
                    else 'needs_grant', tier)


def is_embargoed(pkg: model.Package) -> bool:
    """Under embargo now (embargo.py)."""
    return embargo.is_embargoed(
        (pkg.extras or {}).get(embargo.UNTIL_FIELD))


def shared_personally(tier: str, embargoed: bool) -> bool:
    """Whether outsiders reach the files only personally (a grant or
    project membership): Restricted Access, and Public under embargo.
    Private files are never shared outside the organization."""
    return tier == cfg.META_ONLY or (tier == cfg.PUBLIC and embargoed)


def takes_requests(pkg: model.Package) -> bool:
    """Whether the dataset takes access requests (architecture.md 6.5):
    Restricted Access, and Public while under embargo."""
    return shared_personally(tier_of(pkg), is_embargoed(pkg))


def takes_requests_dict(pkg_dict: Dict) -> bool:
    """:func:`takes_requests` for a package dict."""
    return shared_personally(tier_of_dict(pkg_dict),
                             embargo.dict_embargoed(pkg_dict))


def project_of(pkg: model.Package) -> Optional[str]:
    """The id of the dataset's research project, if any."""
    return (pkg.extras or {}).get(cfg.PROJECT_FIELD) or None


def _project_members(project_id: Optional[str]) -> Set[str]:
    """Ids and names of the people listed in the active project's
    ``project_members`` (names as stored, resolved to ids too)."""
    if not project_id:
        return set()
    project = model.Package.get(project_id)
    if project is None or project.type != 'project' or \
            project.state != 'active':
        return set()
    from ckanext.rewi_schemas.research.indexing import as_records
    refs: Set[str] = set()
    for record in as_records((project.extras or {}).get('project_members')):
        ref = str(record.get('user') or '').strip()
        if not ref:
            continue
        refs.add(ref)
        found = model.User.get(ref)
        if found is not None and found.state == 'active':
            refs.update((found.id, found.name))
    return refs


def is_project_member(user: Optional[model.User],
                      project_id: Optional[str]) -> bool:
    """Listed in ``project_members`` of the project (architecture.md 7.3).
    Members of the lead or partner organizations count only if listed."""
    if user is None or not project_id:
        return False
    return bool({user.id, user.name} & _project_members(project_id))


def grant_used(user_id: str, pkg: model.Package,
               resource_id: Optional[str]):
    """The grant a download relied on, or None when the user did not need
    one (public data, members, sysadmins)."""
    if not takes_requests(pkg):
        return None
    user = model.User.get(user_id)
    if user is None or user.sysadmin or is_org_member(user, pkg.owner_org):
        return None
    return access_model.active_grant_for(user_id, pkg.id, resource_id)


def tier_of_dict(pkg_dict: Dict) -> str:
    """:func:`tier_of` for a package dict: scheming's package_show and
    search results carry the tier as a field, plain ``package_dictize``
    (followee lists) in its ``extras`` list."""
    tier = pkg_dict.get(cfg.TIER_FIELD)
    if tier is None and isinstance(pkg_dict.get('extras'), list):
        tier = next((e.get('value') for e in pkg_dict['extras']
                     if isinstance(e, dict)
                     and e.get('key') == cfg.TIER_FIELD), None)
    if tier in cfg.TIERS:
        return tier
    return cfg.PRIVATE if pkg_dict.get('private') else cfg.DEFAULT_TIER


def member_org_ids(user: Optional[model.User]) -> Set[str]:
    """Ids of every organization ``user`` belongs to, in any role.

    Organizations are flat (R28, no cascading roles), so direct
    memberships are the whole answer. One query, for redacting a page of
    search results.
    """
    if user is None:
        return set()
    rows = (model.Session.query(model.Member.group_id)
            .join(model.Group, model.Group.id == model.Member.group_id)
            .filter(model.Member.table_name == 'user',
                    model.Member.table_id == user.id,
                    model.Member.state == 'active',
                    model.Group.is_organization.is_(True),
                    model.Group.state == 'active')
            .all())
    return {row[0] for row in rows}


class PackageAccess(object):
    """Download decisions for every resource of one dataset at once.

    URL redaction runs on every package_show and on every search result, so
    it answers from one membership check and one grant query per dataset
    instead of one per resource. :class:`BatchAccess` shares those two
    queries across a whole page of search results.
    """

    def __init__(self, user, pkg_dict: Dict,
                 member_orgs: Optional[Set[str]] = None,
                 granted: Optional[Set[Optional[str]]] = None,
                 project_member: Optional[bool] = None):
        self.user = user_object(user)
        self.pkg_id = pkg_dict.get('id')
        self.org_id = pkg_dict.get('owner_org')
        self.tier = tier_of_dict(pkg_dict)
        self.embargoed = embargo.dict_embargoed(pkg_dict)
        self.project_id = project_of_dict(pkg_dict)
        self._member: Optional[bool] = None
        if member_orgs is not None and self.user is not None:
            self._member = bool(self.user.sysadmin) or \
                self.org_id in member_orgs
        self._granted: Optional[Set[Optional[str]]] = granted
        self._project_member: Optional[bool] = project_member

    @property
    def is_member(self) -> bool:
        """Org member or sysadmin: sees everything, including the exact
        location (architecture.md 6.6)."""
        if self._member is None:
            self._member = is_member_or_sysadmin(self.user, self.org_id)
        return self._member

    @property
    def shared_personally(self) -> bool:
        return shared_personally(self.tier, self.embargoed)

    @property
    def is_project_member(self) -> bool:
        if self._project_member is None:
            self._project_member = is_project_member(self.user,
                                                     self.project_id)
        return self._project_member

    @property
    def sees_exact(self) -> bool:
        """Sees the owner's exact study area (``rewi_spatial_exact``):
        members and sysadmins, and the people a Restricted Access (or
        embargoed Public) dataset is shared with personally: an active
        grant or a listing in the project's ``project_members`` (client
        decision 2026-11-20: people who can get the data already have its
        locations). Private datasets are shared with no one else; Public
        ones show the exact shape only when the owner chose ``exact``
        precision, in ``spatial`` itself."""
        if self.is_member:
            return True
        if self.user is None or not self.shared_personally:
            return False
        return bool(self._grants()) or self.is_project_member

    def _grants(self) -> Set[Optional[str]]:
        if self._granted is None:
            self._granted = {
                g.resource_id for g in access_model.active_grants(
                    self.user.id, self.pkg_id)} if self.pkg_id else set()
        return self._granted

    def can_download(self, resource_id: Optional[str]) -> bool:
        """:func:`decide_for_package`, from the dict."""
        if self.user is None:
            return False
        if self.is_member:
            return True
        if self.tier == cfg.PUBLIC and not self.embargoed:
            return True
        if not self.shared_personally:
            return False
        grants = self._grants()
        if None in grants or resource_id in grants:
            return True
        return self.is_project_member

    def downloadable(self, resource_ids: Iterable[str]) -> Set[str]:
        return {rid for rid in resource_ids if self.can_download(rid)}


def project_of_dict(pkg_dict: Dict) -> Optional[str]:
    """:func:`project_of` for a package dict (field or ``extras``)."""
    value = pkg_dict.get(cfg.PROJECT_FIELD)
    if value in (None, '') and isinstance(pkg_dict.get('extras'), list):
        value = next((e.get('value') for e in pkg_dict['extras']
                      if isinstance(e, dict)
                      and e.get('key') == cfg.PROJECT_FIELD), None)
    return value or None


class BatchAccess(object):
    """:class:`PackageAccess` for many datasets with few queries: the
    user's organizations, their grants over the datasets shared
    personally (Restricted Access, embargoed Public), and the projects of
    those datasets."""

    def __init__(self, user, pkg_dicts: Iterable[Dict]):
        self.user = user_object(user)
        pkg_dicts = [p for p in pkg_dicts if isinstance(p, dict)]
        self.member_orgs = member_org_ids(self.user)
        self.grants: Dict[str, Set[Optional[str]]] = {}
        self.projects: Dict[str, bool] = {}
        if self.user is not None and not self.user.sysadmin:
            personal = [p for p in pkg_dicts if p.get('id')
                        and shared_personally(tier_of_dict(p),
                                              embargo.dict_embargoed(p))
                        and p.get('owner_org') not in self.member_orgs]
            self.grants = access_model.granted_resources(
                self.user.id, [p['id'] for p in personal])
            for project_id in {project_of_dict(p) for p in personal} - \
                    {None}:
                self.projects[project_id] = is_project_member(self.user,
                                                              project_id)

    def for_package(self, pkg_dict: Dict) -> PackageAccess:
        return PackageAccess(self.user, pkg_dict,
                             member_orgs=self.member_orgs,
                             granted=self.grants.get(pkg_dict.get('id'),
                                                     set()),
                             project_member=self.projects.get(
                                 project_of_dict(pkg_dict), False))
