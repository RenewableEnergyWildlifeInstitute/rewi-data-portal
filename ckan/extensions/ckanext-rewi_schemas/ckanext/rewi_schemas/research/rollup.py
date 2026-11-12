# encoding: utf-8
"""What a project inherits from its datasets: focal taxa, states and
methods (the data-package types they were collected as).

Only datasets whose metadata is public count (PUBLIC and META-ONLY); a
PRIVATE dataset's species and states must not show on a project page that
everyone can read (E1, R21). The roll-up is shown on the project page and
indexed with the project (indexing.py), so a project is found by the Taxa
and States filters of the datasets it holds. Creating, editing or deleting
a dataset reindexes its project; moving it to another project (or out of
one) reindexes both (actions.package_update, plugin hooks).
"""
import logging
from typing import Dict, Iterable, List, Optional

import ckan.model as model

from ckanext.rewi_schemas.research import config as cfg
from ckanext.rewi_schemas.research.indexing import as_list

log = logging.getLogger(__name__)

#: Data-package types that say nothing about how the data was collected.
NOT_A_METHOD = ('', 'unvalidated', 'legacy_table_v1')


def _extras(pkg: model.Package) -> Dict[str, str]:
    return pkg.extras or {}


def project_datasets(project_id: str) -> List[model.Package]:
    """Active datasets of a project whose metadata is public."""
    rows = (model.Session.query(model.Package)
            .join(model.PackageExtra,
                  model.PackageExtra.package_id == model.Package.id)
            .filter(model.Package.type == cfg.DATASET,
                    model.Package.state == 'active',
                    model.PackageExtra.key == cfg.DATASET_PROJECT_FIELD,
                    model.PackageExtra.value == project_id)
            .all())
    return [pkg for pkg in rows
            if not pkg.private
            and _extras(pkg).get('rewi_access_tier') != 'private']


def reindex(project_id: Optional[str]) -> None:
    """Reindex one project, whose index document carries its datasets'
    taxa, states and taxon groups (indexing.py). Never raises: the
    dataset change that triggered it must not fail on this."""
    if not project_id:
        return
    try:
        from ckan.lib.search import rebuild
        rebuild(project_id)
    except Exception:
        log.exception('Reindexing project %s failed', project_id)


def dataset_project(ref: Optional[str]) -> Optional[str]:
    """The project a dataset belongs to now, read from the database."""
    pkg = model.Package.get(ref) if ref else None
    if pkg is None or pkg.type != cfg.DATASET:
        return None
    return _extras(pkg).get(cfg.DATASET_PROJECT_FIELD) or None


def _union(lists: Iterable[Iterable[str]]) -> List[str]:
    seen: List[str] = []
    for values in lists:
        for value in values:
            if value and value not in seen:
                seen.append(value)
    return sorted(seen, key=str.lower)


def method_label(type_key: str) -> str:
    from ckanext.rewi_schemas import registry
    ptype = registry.get_type(type_key)
    return ptype.title if ptype is not None else type_key


def project_rollup(project_id: str, own_taxa: Iterable[str] = ()
                   ) -> Dict[str, List[str]]:
    """``{taxa, states, methods}``: the project's own focal taxa plus those
    of its datasets, the datasets' states, and their collection methods."""
    datasets = project_datasets(project_id) if project_id else []
    types = _union([[_extras(p).get('rewi_package_type') or '']
                    for p in datasets])
    return {
        'taxa': _union([as_list(own_taxa)] + [
            as_list(_extras(p).get('rewi_taxa')) for p in datasets]),
        'states': _union(as_list(_extras(p).get('rewi_states'))
                         for p in datasets),
        'methods': [method_label(t) for t in types
                    if t not in NOT_A_METHOD],
    }
