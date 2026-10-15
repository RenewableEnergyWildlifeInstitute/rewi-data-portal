# encoding: utf-8
"""Database lookups the DCAT profile needs, in one replaceable place.

The profile turns ids into URIs (a project id into ``/project/<name>``)
and back, and lists the papers that cite a dataset. Every lookup answers
only for **active, non-private** records: a link to a private project or
dataset must never appear in public RDF (architecture.md E15), so a private
target is treated exactly like a missing one.

Kept apart from profiles.py so the RDF tests can swap these functions for
in-memory fakes and run without a database.
"""
import json
from typing import Dict, List, Optional

from ckan import model

PROJECT_TYPE = 'project'
PAPER_TYPE = 'paper'


def _visible(pkg, dataset_type: Optional[str] = None):
    if pkg is None or pkg.state != 'active' or pkg.private:
        return None
    if dataset_type and pkg.type != dataset_type:
        return None
    return pkg


def project_name(id_or_name: Optional[str]) -> Optional[str]:
    """Name of the public project ``id_or_name``, or None."""
    if not id_or_name:
        return None
    pkg = _visible(model.Package.get(id_or_name), PROJECT_TYPE)
    return pkg.name if pkg else None


def project_id(name: Optional[str]) -> Optional[str]:
    """Id of the public project called ``name``, or None."""
    if not name:
        return None
    pkg = _visible(model.Package.get(name), PROJECT_TYPE)
    return pkg.id if pkg else None


def public_dataset_id(id_or_name: Optional[str]) -> Optional[str]:
    """Id of the active, non-private record ``id_or_name`` (any type)."""
    if not id_or_name:
        return None
    pkg = _visible(model.Package.get(id_or_name))
    return pkg.id if pkg else None


def _as_list(value) -> List[str]:
    """A scheming multi-value as stored in package_extra: JSON list, a
    comma-separated string or a single id."""
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        return [str(v).strip() for v in value if str(v).strip()]
    text = str(value).strip()
    if not text:
        return []
    if text.startswith('['):
        try:
            return [str(v).strip() for v in json.loads(text) if str(v).strip()]
        except ValueError:
            pass
    return [part.strip() for part in text.split(',') if part.strip()]


def papers_citing(dataset_id: str, dataset_name: Optional[str] = None
                  ) -> List[Dict[str, str]]:
    """Public papers whose ``related_datasets`` lists this dataset.

    Returns ``[{'id', 'name'}]`` sorted by name. The LIKE prefilter keeps
    the query cheap; the exact membership test runs in Python, so a dataset
    id that happens to be a substring of another value never matches.
    """
    keys = {k for k in (dataset_id, dataset_name) if k}
    if not keys:
        return []
    like = [model.PackageExtra.value.like('%{}%'.format(k)) for k in keys]
    from sqlalchemy import or_
    rows = (
        model.Session.query(model.Package.id, model.Package.name,
                            model.PackageExtra.value)
        .join(model.PackageExtra,
              model.PackageExtra.package_id == model.Package.id)
        .filter(model.Package.type == PAPER_TYPE)
        .filter(model.Package.state == 'active')
        .filter(model.Package.private.is_(False))
        .filter(model.PackageExtra.key == 'related_datasets')
        .filter(model.PackageExtra.state == 'active')
        .filter(or_(*like))
        .all()
    )
    found = {}
    for pid, name, value in rows:
        if keys & set(_as_list(value)):
            found[pid] = {'id': pid, 'name': name}
    return sorted(found.values(), key=lambda p: p['name'])


def license_register() -> Dict[str, Dict[str, str]]:
    """``{license_id: {'url', 'title'}}`` from CKAN's licence register
    (ckan/config/licenses.json in production)."""
    register = model.Package.get_license_register()
    return {
        license_id: {'url': getattr(lic, 'url', '') or '',
                     'title': getattr(lic, 'title', '') or ''}
        for license_id, lic in register.items()
    }
