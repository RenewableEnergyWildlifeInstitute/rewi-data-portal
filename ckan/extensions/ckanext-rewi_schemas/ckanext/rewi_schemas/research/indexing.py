# encoding: utf-8
"""Search-index keys for projects, papers and dataset links (plain Python).

``before_dataset_index`` receives the dataset as CKAN dictized it, with every
scheming extra copied to a top-level key as its *stored text*: lists and
repeating subfields arrive as JSON strings. This module turns those into the
keys unified search and the project pages query (architecture.md 7.3, 8):

========================  =================================================
``research_project``      dataset: its project id (single value)
``research_projects``     list: a dataset's project, a paper's projects, a
                          project's own id, so one filter finds everything
                          linked to a project
``related_datasets``      list: a paper's dataset ids
``project_member_ids``    list: user ids of a project's members
``partner_org_ids``       list: a project's partner organization ids
``rewi_taxa``,            list: any record's taxa and states, one term per
``rewi_states``           value (the facets of /search; the raw JSON text
                          is dropped). A project gets its own focal taxa
                          plus its datasets' taxa and states (rollup.py)
``rewi_taxon_groups``     list: the group paths of those taxa, parents
                          included (``Mammals``, ``Mammals/Bats``)
``paper_doi``             a paper's normalised DOI
``year``                  paper: publication year; project: start year;
                          dataset: first year of data
``text``                  author names, journal and DOI appended
========================  =================================================

List keys are written under ``config.list_key(name)`` because CKAN's stock
Solr schema has no multi-valued catch-all field (see config.py).

The raw JSON text of the list and composite fields is dropped from the index
document: as one huge single-valued string it is useless for filtering, and
a long author list could exceed Solr's 32 KB term limit. The full values are
still in ``data_dict`` / ``validated_data_dict``.
"""
import json
import re
from typing import Any, Callable, Dict, Iterable, List, Optional

from ckanext.rewi_schemas.research import config as cfg
from ckanext.rewi_schemas.research.citation import author_names
from ckanext.rewi_schemas.research import taxon_groups
from ckanext.rewi_schemas.research.doi import InvalidIdentifier, normalize_doi

#: Index-document keys whose stored JSON text is replaced by list keys.
RAW_COMPOSITE_KEYS = (
    cfg.PAPER_PROJECTS_FIELD, cfg.RELATED_DATASETS_FIELD,
    cfg.PARTNER_ORGS_FIELD, cfg.MEMBERS_FIELD, cfg.AUTHORS_FIELD,
)

#: Keys package_show adds for display (minting.after_dataset_show). Solr
#: would read the ``rewi_doi`` dict as a child document and refuse it.
DISPLAY_KEYS = ('rewi_doi',)

#: A project's people (principal investigator), dropped from its index
#: document so that projects cannot be searched by person. The member list
#: is in RAW_COMPOSITE_KEYS; its user ids stay under project_member_ids,
#: which only the signed-in user's own "My projects" page queries.
PEOPLE_KEYS = ('principal_investigator', 'extras_principal_investigator')

#: List fields of every record type, indexed one value per term.
LIST_FIELDS = ('rewi_taxa', 'rewi_states')

_YEAR_RE = re.compile(r'^\s*(\d{4})')

UserResolver = Callable[[str], Optional[str]]
#: (project id, the project's own focal taxa) -> {taxa, states, methods}
#: of the project and its datasets (rollup.project_rollup).
Rollup = Callable[[str, List[str]], Dict[str, List[str]]]


def as_list(value: Any) -> List[str]:
    """A list of non-blank strings from a list, JSON text or a delimited
    string (``;``, ``|``, ``,`` or newlines, as typed into a form or CSV)."""
    if value in (None, ''):
        return []
    if isinstance(value, str):
        text = value.strip()
        if text.startswith('['):
            try:
                value = json.loads(text)
            except ValueError:
                value = [text]
        else:
            value = re.split(r'[;|,\n\r]+', text)
    if not isinstance(value, (list, tuple)):
        value = [value]
    items = []
    for item in value:
        if isinstance(item, str):
            item = item.strip()
        if item not in (None, '') and item not in items:
            items.append(item)
    return items


def as_records(value: Any) -> List[Dict[str, Any]]:
    """Repeating-subfield values (JSON text or a list of dicts)."""
    if isinstance(value, str):
        try:
            value = json.loads(value) if value.strip() else []
        except ValueError:
            return []
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, dict)]


def year_of(value: Any) -> Optional[str]:
    """The four-digit year at the start of a year or ISO date value."""
    if value in (None, ''):
        return None
    match = _YEAR_RE.match(str(value))
    return match.group(1) if match else None


def _extend_text(pkg_dict: Dict[str, Any], values: Iterable[str]) -> None:
    values = [v for v in values if v]
    if not values:
        return
    text = pkg_dict.get('text')
    if text in (None, ''):
        text = []
    elif not isinstance(text, list):
        text = [text]
    pkg_dict['text'] = text + values


def _paper_keys(pkg_dict: Dict[str, Any]) -> Dict[str, Any]:
    keys: Dict[str, Any] = {
        cfg.list_key('research_projects'):
            as_list(pkg_dict.get(cfg.PAPER_PROJECTS_FIELD)),
        cfg.list_key('related_datasets'):
            as_list(pkg_dict.get(cfg.RELATED_DATASETS_FIELD)),
    }
    try:
        doi = normalize_doi(pkg_dict.get(cfg.DOI_FIELD))
    except InvalidIdentifier:
        doi = ''
    if doi:
        keys['paper_doi'] = doi
    year = year_of(pkg_dict.get('year'))
    if year:
        keys['year'] = year
    names = author_names(as_records(pkg_dict.get(cfg.AUTHORS_FIELD)))
    _extend_text(pkg_dict, names + [pkg_dict.get('journal') or '', doi])
    return keys


def _project_keys(pkg_dict: Dict[str, Any],
                  resolve_user: UserResolver) -> Dict[str, Any]:
    member_ids = []
    for member in as_records(pkg_dict.get(cfg.MEMBERS_FIELD)):
        user_id = resolve_user(str(member.get('user') or '').strip())
        if user_id and user_id not in member_ids:
            member_ids.append(user_id)
    keys: Dict[str, Any] = {
        cfg.list_key('project_member_ids'): member_ids,
        cfg.list_key('partner_org_ids'):
            as_list(pkg_dict.get(cfg.PARTNER_ORGS_FIELD)),
        cfg.list_key('research_projects'): [pkg_dict['id']]
        if pkg_dict.get('id') else [],
    }
    year = year_of(pkg_dict.get('start_date'))
    if year:
        keys['year'] = year
    # People are not a way to find projects: the principal investigator is
    # left out of the free text and out of the index document altogether.
    for key in PEOPLE_KEYS:
        pkg_dict.pop(key, None)
    return keys


def _dataset_keys(pkg_dict: Dict[str, Any]) -> Dict[str, Any]:
    keys: Dict[str, Any] = {}
    project = (pkg_dict.get(cfg.DATASET_PROJECT_FIELD) or '').strip() \
        if isinstance(pkg_dict.get(cfg.DATASET_PROJECT_FIELD), str) else ''
    keys[cfg.list_key('research_projects')] = [project] if project else []
    if project:
        keys[cfg.DATASET_PROJECT_FIELD] = project
    year = year_of(pkg_dict.get('temporal_start'))
    if year:
        keys['year'] = year
    return keys


def index_keys(pkg_dict: Dict[str, Any],
               resolve_user: UserResolver = lambda name: None,
               rollup: Optional[Rollup] = None) -> Dict[str, Any]:
    """Mutate ``pkg_dict`` (an index document) in place and return it.

    ``resolve_user`` maps the stored member reference (a user name or id)
    to a user id, or None for an unknown user.
    """
    dataset_type = pkg_dict.get('type') or cfg.DATASET
    if dataset_type == cfg.PAPER:
        keys = _paper_keys(pkg_dict)
    elif dataset_type == cfg.PROJECT:
        keys = _project_keys(pkg_dict, resolve_user)
    else:
        keys = _dataset_keys(pkg_dict)
    for name in LIST_FIELDS:
        keys[cfg.list_key(name)] = as_list(pkg_dict.pop(name, None))
    if dataset_type == cfg.PROJECT and rollup is not None and \
            pkg_dict.get('id'):
        # A project is found by its own focal taxa and by the taxa and
        # states of its datasets.
        inherited = rollup(pkg_dict['id'],
                           as_list(pkg_dict.get('taxa_focus')))
        keys[cfg.list_key('rewi_taxa')] = inherited['taxa']
        keys[cfg.list_key('rewi_states')] = inherited['states']
    # The taxon groups of those taxa, parents included (taxon_groups.py).
    keys[cfg.list_key('rewi_taxon_groups')] = taxon_groups.group_paths(
        keys.get(cfg.list_key('rewi_taxa')) or [])
    for raw in RAW_COMPOSITE_KEYS + DISPLAY_KEYS:
        pkg_dict.pop(raw, None)
    for key, value in keys.items():
        if value in (None, '', []):
            pkg_dict.pop(key, None)
        else:
            pkg_dict[key] = value
    return pkg_dict
