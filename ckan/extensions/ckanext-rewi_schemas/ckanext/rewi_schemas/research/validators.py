# encoding: utf-8
"""Validators for project and paper links, people and DOIs
(architecture.md 7.2, 7.3; R5).

Registered through IValidators and named in ``schemas/rewi_dataset.json``
(``rewi_research_project_required``, ``rewi_can_link_project``),
``schemas/rewi_project.json`` and ``schemas/rewi_paper.json``.

Links are stored as ids, whatever the client sent (an id, a name or a portal
URL), so renaming a project or dataset never breaks a link. Members are
stored by user name, which is what the edit form shows; the index resolves
them to ids (indexing.py) and the link rule resolves them on every check
(links.py).
"""
import json
from typing import Any, Dict, List, Optional

import ckan.model as model
from ckan.lib.navl.dictization_functions import (
    Invalid,
    StopOnError,
    missing,
    unflatten,
)
from ckan.plugins import toolkit

from ckanext.rewi_schemas.research import config as cfg
from ckanext.rewi_schemas.research import links
from ckanext.rewi_schemas.research.citation import format_citation
from ckanext.rewi_schemas.research.doi import (
    InvalidIdentifier,
    normalize_doi,
    normalize_orcid,
)
from ckanext.rewi_schemas.research.indexing import as_list
from ckanext.rewi_schemas.research.papers_csv import ref_from_url

HARVEST_KEY = (cfg.HARVEST_FIELD,)
ID_KEY = ('id',)

#: Earliest publication year accepted: guards against typos such as 202.
MIN_YEAR = 1600
MAX_YEAR = 2100


def _blank(value: Any) -> bool:
    return value is missing or value is None or value == '' or value == []


def _error(errors, key, message: str) -> None:
    errors.setdefault(key, []).append(message)


def _is_harvested(data) -> bool:
    return not _blank(data.get(HARVEST_KEY))


def _existing_package(data, context) -> Optional[model.Package]:
    """The stored record being updated (its state before this update), or
    None on create."""
    pkg_id = data.get(ID_KEY)
    if _blank(pkg_id):
        return None
    pkg = context.get('package')
    if isinstance(pkg, model.Package) and pkg_id in (pkg.id, pkg.name):
        return pkg
    return model.Package.get(pkg_id)


def _stored_list(data, context, field: str) -> List[str]:
    pkg = _existing_package(data, context)
    if pkg is None:
        return []
    return as_list((pkg.extras or {}).get(field))


def _refs(value: Any) -> List[str]:
    """References from a select (str or list), JSON text or typed text;
    portal URLs are reduced to their last path segment."""
    return [ref_from_url(str(ref)) for ref in as_list(value)]


def _internal(context) -> bool:
    """Writes made by the pipeline itself (packages.jobs.internal_context)
    or by CLI code running without a user."""
    if context.get('rewi_internal'):
        return True
    return bool(context.get('ignore_auth')) and not context.get('user')


# -- datasets: research_project -----------------------------------------------

def rewi_research_project_required(key, data, errors, context):
    """A dataset must name its research project (R5), unless it was
    harvested (harvested records come from catalogues that know nothing of
    our projects) or is Private (Private datasets cannot join projects;
    architecture.md 7.2).

    The pipeline's own status writes (``rewi_internal``) are exempt too, so
    a dataset created before this rule existed can still be validated and
    promoted; the next edit by a person asks for the project.
    """
    if not _blank(data.get(key)):
        return
    if _is_harvested(data) or _internal(context) \
            or _dataset_tier(data, context) == links.PRIVATE_TIER:
        # Private datasets cannot join projects (rewi_private_unlinked).
        data[key] = missing
        return
    _error(errors, key, toolkit._(
        'Choose the research project these data belong to.'))
    raise StopOnError


def _dataset_tier(data, context) -> Optional[str]:
    """The tier this save gives the dataset, or its stored tier when the
    save does not carry one. navl validates ``research_project`` before
    ``rewi_access_tier`` (alphabetical), so this is the submitted value."""
    tier = data.get((cfg.TIER_FIELD,))
    if not _blank(tier):
        return str(tier)
    pkg = _existing_package(data, context)
    if pkg is None:
        return None
    return links.PRIVATE_TIER if links.is_private_dataset(pkg) else \
        (pkg.extras or {}).get(cfg.TIER_FIELD)


def rewi_private_unlinked(key, data, errors, context):
    """A Private dataset cannot join a research project or be listed on a
    paper (client decision 2026-12-14, architecture.md 7.2): a dataset that
    joins a project or a paper must at least have discoverable metadata.

    Runs on the dataset's ``rewi_access_tier``, after ``research_project``
    has been validated (navl is alphabetical). Saving a Private dataset
    with a project, or making a linked dataset Private, is refused with a
    message on the research project; making a dataset that papers list
    Private, with a message on the tier. Pipeline writes
    (``rewi_internal``, e.g. ``ckan rewi-research sever-private-links``)
    and harvested records are exempt.
    """
    if data.get(key) != links.PRIVATE_TIER or _is_harvested(data) \
            or _internal(context):
        return
    project_key = (cfg.DATASET_PROJECT_FIELD,)
    project = data.get(project_key)
    pkg = _existing_package(data, context)
    if not _blank(project):
        stored = (pkg.extras or {}).get(cfg.DATASET_PROJECT_FIELD) \
            if pkg is not None else None
        if stored and stored == project:
            message = toolkit._(
                'This dataset belongs to a research project, and Private '
                'datasets cannot join projects. To make it Private, remove '
                'the research project first (leave the field empty); '
                'otherwise choose Public or Restricted Access.')
        else:
            message = toolkit._(
                'Private datasets cannot join a research project. Choose '
                'Public or Restricted Access, or leave the research project '
                'empty.')
        _error(errors, project_key, message)
    if pkg is None:
        return
    papers = links.papers_listing(pkg.id)
    if papers:
        titles = '; '.join(p.title or p.name for p in papers[:3])
        if len(papers) > 3:
            titles += '; ...'
        _error(errors, key, toolkit._(
            'This dataset is listed on {n} paper(s) ({titles}), and Private '
            'datasets cannot be listed on papers. Ask the papers\' editors '
            'to remove it first, or choose Public or Restricted Access.'
        ).format(n=len(papers), titles=titles))


def _check_links(key, data, errors, context, refs: List[str],
                 previously: List[str]) -> Optional[List[str]]:
    """Project ids for ``refs``, or None after recording errors."""
    user = links.context_user(context)
    ids: List[str] = []
    ok = True
    for ref in refs:
        project = links.get_project(ref)
        if project is None:
            _error(errors, key, toolkit._(
                'Unknown research project: {}').format(ref))
            ok = False
            continue
        if project.id in ids:
            continue
        # An existing link is kept as is: an editor who is not on the
        # project may still edit the rest of the record.
        if project.id not in previously and not _internal(context) \
                and not links.can_link(user, project):
            _error(errors, key, toolkit._(
                'You cannot link datasets to this project'))
            ok = False
            continue
        ids.append(project.id)
    return ids if ok else None


def rewi_can_link_project(key, data, errors, context):
    """Single project link (a dataset's ``research_project``).

    Allowed for sysadmins, members of the project's owner or partner
    organizations and listed project members (links.can_link). Stored as
    the project id. Skipped for harvested records.
    """
    value = data.get(key)
    if _blank(value) or _is_harvested(data):
        return
    refs = _refs(value)
    if len(refs) != 1:
        _error(errors, key, toolkit._('Choose one research project.'))
        return
    previously = _stored_list(data, context, key[-1])
    ids = _check_links(key, data, errors, context, refs, previously)
    if ids:
        data[key] = ids[0]


def rewi_can_link_projects(key, data, errors, context):
    """Several project links (a paper's ``research_projects``), each under
    the same rule as ``rewi_can_link_project``. Stored as a JSON list of
    ids."""
    value = data.get(key)
    if _blank(value):
        data[key] = json.dumps([])
        return
    refs = _refs(value)
    if _is_harvested(data):
        data[key] = json.dumps(refs)
        return
    previously = _stored_list(data, context, key[-1])
    ids = _check_links(key, data, errors, context, refs, previously)
    if ids is not None:
        data[key] = json.dumps(ids)


# -- projects -----------------------------------------------------------------

#: Tier of a project created without one (architecture.md 7.2). A project
#: page holds no data, so the open default fits better than the dataset
#: schema's conservative ``meta_only``.
PROJECT_DEFAULT_TIER = 'public'
PRIVATE_TIER = 'private'


def rewi_project_tier_default(key, data, errors, context):
    """A project's ``rewi_access_tier`` when the caller sent none, and the
    refusal of ``private``.

    The schema's ``"default": "public"`` only preselects the form, so an API
    ``package_create`` without a tier would otherwise fail
    ``scheming_required``. On create the tier becomes public. On update the
    stored tier is kept: a client that leaves the field out of
    ``package_update`` must never change it.

    Projects are never Private (client decision 2026-12-14, architecture.md
    7.2): a project page holds no data. A project still stored as Private
    (from before the upgrade, see ``ckan rewi-research
    sever-private-links``) must be given another tier on its next save.
    Runs before ``scheming_required`` and ``rewi_tier_to_private``.
    """
    if _blank(data.get(key)):
        pkg = _existing_package(data, context)
        stored = (pkg.extras or {}).get(cfg.TIER_FIELD) \
            if pkg is not None else None
        data[key] = stored or PROJECT_DEFAULT_TIER
    if data.get(key) == PRIVATE_TIER:
        _error(errors, key, toolkit._(
            'Projects cannot be Private: a project page is visible to '
            'everyone. Choose Public or Restricted Access.'))
        raise StopOnError


def _owner_org_id(data, context) -> Optional[str]:
    """The lead organization of this save, or the stored one."""
    owner = data.get(('owner_org',))
    if _blank(owner):
        pkg = _existing_package(data, context)
        return pkg.owner_org if pkg is not None else None
    org = links.get_organization(str(owner))
    return org.id if org is not None else str(owner)


def rewi_project_lead_visible(key, data, errors, context):
    """Hidden organizations (access/hidden_orgs.py) cannot lead research
    projects (architecture.md 7.2): everything a hidden organization owns
    must be Private, and projects cannot be. Their people can still be
    listed in other organizations' projects. The error is reported on the
    lead organization field; the tier's own hidden-organization check
    (``rewi_tier_to_private``) is then skipped."""
    from ckanext.rewi_schemas.access import hidden_orgs
    if not hidden_orgs.is_hidden(_owner_org_id(data, context)):
        return
    _error(errors, ('owner_org',), toolkit._(
        'A hidden organization cannot lead a research project: a project '
        'page is visible to everyone and would show the organization\'s '
        'name. Choose a visible organization as the lead; people of the '
        'hidden organization can still be listed as project members.'))
    raise StopOnError


def rewi_user_exists(value, context):
    """A registered, active user, stored by name."""
    if _blank(value):
        return value
    user = links.get_user(str(value))
    if user is None:
        raise Invalid(toolkit._('No user named {}').format(value))
    return user.name


def rewi_partner_orgs(key, data, errors, context):
    """Partner organizations: ids or names in, a JSON list of ids out.

    The lead organization (``owner_org``) is dropped from the list: it
    already has every right a partner gets.
    """
    value = data.get(key)
    if _blank(value):
        data[key] = json.dumps([])
        return
    owner = data.get(('owner_org',))
    owner_org = links.get_organization(owner) if isinstance(owner, str) \
        else None
    ids: List[str] = []
    for ref in _refs(value):
        org = links.get_organization(ref)
        if org is None:
            _error(errors, key, toolkit._(
                'Unknown organization: {}').format(ref))
            continue
        if org.id not in ids and (owner_org is None or org.id != owner_org.id):
            ids.append(org.id)
    data[key] = json.dumps(ids)


# -- papers -------------------------------------------------------------------

def rewi_doi_normalize_unique(key, data, errors, context):
    """Store the canonical DOI (lower case, no resolver prefix) and refuse
    one another paper already has, naming that paper so the user can go to
    it instead of creating a duplicate."""
    value = data.get(key)
    if _blank(value):
        data[key] = ''
        return
    try:
        doi = normalize_doi(str(value))
    except InvalidIdentifier as exc:
        _error(errors, key, str(exc))
        return
    data[key] = doi
    existing = _existing_package(data, context)
    other = links.paper_with_doi(doi, existing.id if existing else None)
    if other is not None:
        _error(errors, key, toolkit._(
            'This DOI is already in the portal: {} (/paper/{})').format(
            other.title, other.name))
        return
    # DOIs the portal minted (minting.py): never on another record, and a
    # record's own cannot be replaced.
    from ckanext.rewi_schemas.research import minting
    problem = minting.check_doi_field(existing.id if existing else None,
                                      doi)
    if problem:
        _error(errors, key, problem)


def rewi_force_public(key, data, errors, context):
    """Paper metadata is always PUBLIC (architecture.md 7.2). Runs before
    ``rewi_tier_to_private`` so the record is never hidden either."""
    data[key] = 'public'


def rewi_orcid(value, context):
    """A bare ORCID iD with a valid check digit, or ''."""
    if _blank(value):
        return ''
    try:
        return normalize_orcid(str(value))
    except InvalidIdentifier as exc:
        raise Invalid(str(exc)) from exc


def rewi_year(value, context):
    """A plausible four-digit publication year, or ''."""
    if _blank(value):
        return ''
    text = str(value).strip()
    if not text.isdigit() or len(text) != 4 \
            or not MIN_YEAR <= int(text) <= MAX_YEAR:
        raise Invalid(toolkit._('Enter the year as four digits, e.g. 2021.'))
    return text


def _can_see(context, package_id: str) -> bool:
    if _internal(context) or context.get('ignore_auth'):
        return True
    try:
        toolkit.check_access('package_show', {
            'user': context.get('user'),
            'auth_user_obj': context.get('auth_user_obj'),
            'model': model}, {'id': package_id})
        return True
    except toolkit.NotAuthorized:
        return False


def rewi_dataset_refs(key, data, errors, context):
    """A paper's ``related_datasets``: names, ids or dataset URLs in, a JSON
    list of ids out.

    A dataset the editor cannot see is reported as unknown, so the form
    cannot be used to probe for private datasets. Links already stored are
    kept without that check. Private datasets are refused (architecture.md
    7.2), stored ones included, except for pipeline writes.
    """
    value = data.get(key)
    if _blank(value):
        data[key] = json.dumps([])
        return
    previously = _stored_list(data, context, key[-1])
    ids: List[str] = []
    for ref in _refs(value):
        dataset = links.get_dataset(ref)
        if dataset is None or (dataset.id not in previously
                               and not _can_see(context, dataset.id)):
            _error(errors, key, toolkit._('Unknown dataset: {}').format(ref))
            continue
        if links.is_private_dataset(dataset) and not _internal(context):
            # Client decision 2026-12-14: only Public and Restricted
            # Access datasets can be listed on a paper.
            _error(errors, key, toolkit._(
                '{} is Private, and Private datasets cannot be listed on a '
                'paper. Remove it, or ask its owner to choose Public or '
                'Restricted Access.').format(ref))
            continue
        if dataset.id not in ids:
            ids.append(dataset.id)
    data[key] = json.dumps(ids)


def _paper_values(data) -> Dict[str, Any]:
    """The submitted paper as a nested dict (authors as a list of dicts)."""
    flat = {k: v for k, v in data.items()
            if k and not str(k[0]).startswith('__') and v is not missing}
    try:
        return unflatten(flat)
    except Exception:  # malformed keys: fall back to top-level values
        return {k[0]: v for k, v in flat.items() if len(k) == 1}


def rewi_paper_citation(key, data, errors, context):
    """Generate ``citation`` from the other fields (architecture.md 7.2).

    navl runs fields alphabetically, so this sees the raw submitted values;
    format_citation only needs text, and the DOI is normalised here the same
    way its own validator will store it.
    """
    paper = _paper_values(data)
    try:
        paper['doi'] = normalize_doi(paper.get('doi'))
    except InvalidIdentifier:
        paper['doi'] = ''
    authors = paper.get('authors')
    if isinstance(authors, str):
        try:
            paper['authors'] = json.loads(authors)
        except ValueError:
            paper['authors'] = []
    data[key] = format_citation(paper)


def _has_resources(data) -> bool:
    return any(len(k) == 3 and k[0] == 'resources' and k[2] == 'url'
               and not _blank(v) for k, v in data.items())


def rewi_paper_resources_open_access(key, data, errors, context):
    """A paper may carry a PDF only when it is open access (architecture.md
    7.2): otherwise the portal would be redistributing a publisher's
    copyrighted file. Runs after boolean_validator."""
    if data.get(key) is True:
        return
    if _has_resources(data):
        _error(errors, key, toolkit._(
            'Only open-access papers can have a file attached. Tick "Open '
            'access" if the article is openly licensed, or remove the file.'))


#: Repeating-subfield fields whose wholly blank groups are dropped.
COMPOSITE_FIELDS = (cfg.MEMBERS_FIELD, cfg.AUTHORS_FIELD)


def rewi_drop_blank_records(key, data, errors, context):
    """Schema ``after_validators``: drop blank people/author groups.

    The form always offers an empty group (and a removed one posts empty
    inputs); without this every save would store ``{"user": ""}`` records.
    Remaining groups are renumbered from 0, because scheming's
    composite_convert_to unflattens them and navl's unflatten needs
    consecutive indexes. Runs before that conversion (scheming appends it
    after the schema's own after_validators).
    """
    for field in COMPOSITE_FIELDS:
        groups: Dict[Any, Dict[str, Any]] = {}
        for flat_key in [k for k in data if len(k) == 3 and k[0] == field]:
            groups.setdefault(flat_key[1], {})[flat_key[2]] = \
                data.pop(flat_key)
        group_errors: Dict[Any, Dict[str, Any]] = {}
        for flat_key in [k for k in errors if len(k) == 3 and k[0] == field]:
            group_errors.setdefault(flat_key[1], {})[flat_key[2]] = \
                errors.pop(flat_key)
        kept = [old for old, values in sorted(groups.items())
                if any(not _blank(v) and str(v).strip()
                       for v in values.values())]
        for index, old in enumerate(kept):
            for sub, value in groups[old].items():
                data[(field, index, sub)] = value
            for sub, messages in group_errors.get(old, {}).items():
                errors[(field, index, sub)] = messages


def get_validators():
    return {
        'rewi_drop_blank_records': rewi_drop_blank_records,
        'rewi_research_project_required': rewi_research_project_required,
        'rewi_can_link_project': rewi_can_link_project,
        'rewi_can_link_projects': rewi_can_link_projects,
        'rewi_project_tier_default': rewi_project_tier_default,
        'rewi_project_lead_visible': rewi_project_lead_visible,
        'rewi_user_exists': rewi_user_exists,
        'rewi_partner_orgs': rewi_partner_orgs,
        'rewi_doi_normalize_unique': rewi_doi_normalize_unique,
        # Architecture.md 7.2 calls the DOI check rewi_doi_unique.
        'rewi_doi_unique': rewi_doi_normalize_unique,
        'rewi_force_public': rewi_force_public,
        'rewi_orcid': rewi_orcid,
        'rewi_year': rewi_year,
        'rewi_dataset_refs': rewi_dataset_refs,
        'rewi_private_unlinked': rewi_private_unlinked,
        'rewi_paper_citation': rewi_paper_citation,
        'rewi_paper_resources_open_access':
            rewi_paper_resources_open_access,
        'rewi_doi_tier_guard': _doi_tier_guard,
    }


def _doi_tier_guard(key, data, errors, context):
    from ckanext.rewi_schemas.research import minting
    return minting.rewi_doi_tier_guard(key, data, errors, context)
