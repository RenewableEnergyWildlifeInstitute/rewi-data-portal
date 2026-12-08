# encoding: utf-8
"""Study area maintenance (architecture.md 6.6, E17).

:func:`reclean_all` re-runs the stored study area of every dataset and
project through :func:`geo.clean` and :func:`geo.generalize_with_places`:

- the exact geometry stored before cleaning existed kept the raw text
  given, including a file's names and notes; it is replaced by the cleaned
  geometry;
- ``spatial`` is recomputed from that exact geometry, never from the stored
  ``spatial`` (security review L6), so a change to the generalisation rules
  (county clusters, one box per state) reaches every record at once;
- a project's ``spatial`` was free text shown to everyone: it becomes the
  exact geometry and only its county/state boxes are published. Text that
  cannot be read is blanked, never left public;
- ``rewi_spatial_source`` is backfilled: ``data`` for Warehouse datasets,
  ``harvest`` for harvested records, ``upload`` for everything else.

The rows are written directly (no package_update), so no activity is
created and no hook fires, then the search index is rebuilt for each
changed record. Idempotent: a second run changes nothing.
"""
import base64
import binascii
import json
import logging
from typing import Any, Dict, List, Optional

import ckan.model as model

from ckanext.rewi_schemas.access import config as cfg
from ckanext.rewi_schemas.access import geo

log = logging.getLogger(__name__)

TYPES = ('dataset', 'project')


def _backfilled_source(extras: Dict[str, Any]) -> str:
    if extras.get(cfg.SOURCE_FIELD):
        return extras[cfg.SOURCE_FIELD]
    if extras.get('rewi_warehouse_load_id'):
        return 'data'
    if extras.get(cfg.HARVEST_FIELD):
        return 'harvest'
    return 'upload'


def recleaned(pkg_type: str, extras: Dict[str, Any]
              ) -> Optional[Dict[str, Optional[str]]]:
    """The study area extras ``extras`` should hold ({key: value, None to
    delete}), or None when nothing needs to change."""
    source = extras.get(cfg.EXACT_FIELD) or extras.get('spatial')
    if not source:
        return None
    precision = extras.get(cfg.PRECISION_FIELD) or 'county'
    if pkg_type == 'project' and precision not in ('county', 'state'):
        precision = 'county'
    if precision == 'exact' and extras.get(cfg.TIER_FIELD) not in (
            cfg.PUBLIC, None):
        precision = 'county'
    try:
        geom, _warnings = geo.clean(source)
        public, places = geo.generalize_with_places(geom, precision)
    except geo.GeometryError as exc:
        log.warning('Unreadable study area blanked: %s', exc)
        wanted = {cfg.EXACT_FIELD: None, 'spatial': None,
                  cfg.PLACES_FIELD: None, cfg.SOURCE_FIELD: None}
    else:
        wanted = {
            cfg.EXACT_FIELD: json.dumps(geo.to_geojson(geom)),
            'spatial': json.dumps(public),
            cfg.PLACES_FIELD: geo.describe(
                places, 'state' if precision == 'state' else 'county')
            or None,
            cfg.SOURCE_FIELD: _backfilled_source(extras),
            cfg.PRECISION_FIELD: precision,
        }
    changes = {k: v for k, v in wanted.items() if extras.get(k) != v}
    return changes or None


def reclean_all(dry_run: bool = False) -> Dict[str, int]:
    from ckan.lib.search import rebuild
    counts = {'checked': 0, 'changed': 0, 'blanked': 0}
    packages = (model.Session.query(model.Package)
                .filter(model.Package.type.in_(TYPES))
                .filter(model.Package.state != 'deleted').all())
    changed_ids = []
    for pkg in packages:
        extras = dict(pkg.extras or {})
        counts['checked'] += 1
        changes = recleaned(pkg.type, extras)
        if not changes:
            continue
        counts['changed'] += 1
        if changes.get('spatial', '') is None:
            counts['blanked'] += 1
        if dry_run:
            continue
        for key, value in changes.items():
            if value is None:
                pkg.extras.pop(key, None)
            else:
                pkg.extras[key] = value
        changed_ids.append(pkg.id)
    if not dry_run:
        model.Session.commit()
        for package_id in changed_ids:
            rebuild(package_id)
    return counts


# -- exact shapes next to restricted datasets ---------------------------------

def project_has_restricted(project_ref: Optional[str],
                           exclude_id: Optional[str] = None) -> bool:
    """True when the research project ``project_ref`` (id or name) has an
    active dataset, other than ``exclude_id``, that is not PUBLIC.

    A PUBLIC dataset shown with its exact shape next to such a dataset can
    reveal the restricted dataset's sites (security review H4, S5), so
    choosing ``exact`` there needs a confirmation (client decision
    2026-11-20, option 2). Reveals only a yes/no to people who can add
    datasets; the project page already counts restricted datasets."""
    if not project_ref:
        return False
    project = model.Package.get(project_ref)
    project_id = project.id if project is not None else project_ref
    linked = (model.Session.query(model.Package.id)
              .join(model.PackageExtra,
                    model.PackageExtra.package_id == model.Package.id)
              .filter(model.Package.type == 'dataset',
                      model.Package.state == 'active',
                      model.PackageExtra.key == cfg.PROJECT_FIELD,
                      model.PackageExtra.value == project_id))
    for (package_id,) in linked:
        if package_id == exclude_id:
            continue
        pkg = model.Package.get(package_id)
        tier = (pkg.extras or {}).get(cfg.TIER_FIELD)
        if pkg.private or (tier or cfg.DEFAULT_TIER) != cfg.PUBLIC:
            return True
    return False


# -- preview (the study area widget) ------------------------------------------

#: Warning codes the widget turns into messages.
WARNINGS = ('simplified', 'outside_north_america', 'exact_is_public',
            'exact_restricted_project', 'several_states',
            'exact_sensitive_taxon')


def preview(data_dict: Dict[str, Any]) -> Dict[str, Any]:
    """What a study area becomes, before it is saved.

    ``geometry`` is GeoJSON or KML text, or ``file`` is a base64 KMZ, KML
    or GeoJSON file with ``format`` (geojson|kml|kmz). ``precision`` and
    ``tier`` are the form's current choices, ``project`` the chosen
    research project, ``taxa`` the form's taxa (typed or filled from the
    data). Takes no dataset id and reads nothing stored but whether that
    project has non-public datasets (security review L4): it only cleans
    and generalises what it is given, under geo's limits.

    Returns ``exact`` (the cleaned GeoJSON the owner's organization and
    grantees will see), ``public`` (what everyone else sees), ``places``
    (their names, as text), ``precision`` (after the tier rule),
    ``warnings`` (codes from :data:`WARNINGS`), ``needs_confirmation``
    (an exact shape in a project with non-public datasets) and
    ``sensitive_taxa`` (the given taxa on REWI's sensitive-taxa list:
    exact is then unavailable, whatever was chosen; sensitive_taxa.py).
    Raises GeometryError.
    """
    fmt = (data_dict.get('format') or '').lower() or None
    if fmt not in (None, 'geojson', 'json', 'kml', 'kmz'):
        raise geo.GeometryError('Upload a GeoJSON, KML or KMZ file.')
    if data_dict.get('file'):
        encoded = str(data_dict['file'])
        if len(encoded) > geo.MAX_BYTES * 4 // 3 + 8:
            raise geo.GeometryError('The file is larger than 1 MB.')
        try:
            value: Any = base64.b64decode(encoded, validate=True)
        except (binascii.Error, ValueError):
            raise geo.GeometryError('The file could not be read.') from None
        if fmt != 'kmz':
            value = value.decode('utf-8', errors='replace')
    else:
        value = data_dict.get('geometry')
        if value in (None, ''):
            raise geo.GeometryError('Give a study area.')
    geom, warnings = geo.clean(value, 'geojson' if fmt == 'json' else fmt)
    precision = data_dict.get('precision') or 'county'
    if precision not in geo.PRECISIONS:
        precision = 'county'
    tier = data_dict.get('tier') or cfg.DEFAULT_TIER
    if precision == 'exact' and tier != cfg.PUBLIC:
        precision = 'county'
    sensitive = _sensitive(data_dict.get('taxa'))
    blocked = precision == 'exact' and bool(sensitive)
    if blocked:
        precision = 'county'
    public, places = geo.generalize_with_places(geom, precision)
    warnings: List[str] = list(warnings)
    needs_confirmation = False
    if precision == 'exact':
        warnings.append('exact_is_public')
        if project_has_restricted(data_dict.get('project')):
            warnings.append('exact_restricted_project')
            needs_confirmation = True
    if blocked:
        warnings.append('exact_sensitive_taxon')
    if len(places) > 1:
        warnings.append('several_states')
    return {
        'exact': geo.to_geojson(geom),
        'public': public,
        'places': geo.describe(places, 'state' if precision == 'state'
                               else 'county'),
        'precision': precision,
        'warnings': warnings,
        'needs_confirmation': needs_confirmation,
        'sensitive_taxa': sensitive,
    }


def _sensitive(taxa: Any) -> List[str]:
    """The given taxa on the sensitive-taxa list; all of them when the
    list cannot be read (the save would refuse exact too)."""
    from ckanext.rewi_schemas.access import sensitive_taxa
    from ckanext.rewi_schemas.packages import derive
    names = derive.list_values(derive.TAXA, taxa)[:500]
    try:
        return sensitive_taxa.matches(names)
    except sensitive_taxa.ListUnavailable:
        return names


# -- page maps (dataset inset, project overlay) -------------------------------
#
# Both read geometry ONLY from package dicts that went through the access
# redaction for the current viewer (package_show / package_search without
# ignore_auth): ``rewi_spatial_exact`` is present exactly when the viewer
# may see it (members, sysadmins, active grantees). Never pass ORM rows or
# ignore_auth results here. The JSON returned is plain ``str`` so Jinja
# escapes it in data-module-* attributes (security review L3).

#: The most dataset shapes drawn on one project map.
MAX_PROJECT_FEATURES = 300


def _geometry(value: Any) -> Optional[Dict[str, Any]]:
    if not value:
        return None
    try:
        geometry = json.loads(value) if isinstance(value, str) else value
    except ValueError:
        return None
    return geometry if isinstance(geometry, dict) and geometry.get(
        'type') else None


def _level(pkg: Dict[str, Any]) -> str:
    return pkg.get(cfg.PRECISION_FIELD) or 'county'


def dataset_map(pkg: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Layers, legend and captions for a dataset page's study area map,
    or None when the dataset has no study area."""
    public = _geometry(pkg.get('spatial'))
    if public is None:
        return None
    level = _level(pkg)
    exact = _geometry(pkg.get(cfg.EXACT_FIELD))
    layers = [{'geojson': public,
               'kind': 'public' if level == 'exact' else 'generalised'}]
    legend = []
    if level == 'exact':
        caption = 'exact'
        legend.append({'kind': 'public', 'text': 'Study area (exact shape)'})
    else:
        caption = level
        legend.append({'kind': 'generalised',
                       'text': 'Shown to everyone at {} level'.format(level)})
        if exact is not None:
            layers.append({'geojson': exact, 'kind': 'exact'})
            legend.append({'kind': 'exact', 'text': 'Exact shape'})
    return {
        'layers': json.dumps(layers),
        'legend': json.dumps(legend),
        'caption': caption,
        'sees_exact': exact is not None and level != 'exact',
        'places': pkg.get(cfg.PLACES_FIELD) or '',
        'source': pkg.get(cfg.SOURCE_FIELD) or '',
    }


def _tier(pkg: Dict[str, Any]) -> str:
    return pkg.get(cfg.TIER_FIELD) or (cfg.PRIVATE if pkg.get('private')
                                       else cfg.META_ONLY)


def project_map(project: Dict[str, Any], datasets: List[Dict[str, Any]],
                facilities: Optional[Dict[str, Any]] = None
                ) -> Optional[Dict[str, Any]]:
    """One map for a project page: the project's study area, its datasets'
    study areas and its facilities (decisions 2026-11-20; plan section 4).

    ``datasets`` are the viewer's redacted search results. PRIVATE datasets
    are never drawn, even for members, only counted. A dataset is drawn
    with its exact shape when the viewer may see it, otherwise at the level
    everyone sees; a PUBLIC dataset shown exactly to everyone is drawn at
    county level for viewers without exact access whenever the project has
    any non-public dataset, so the two cannot be read together to place a
    restricted site (security review H4).
    """
    layers: List[Dict[str, Any]] = []
    rows: List[Dict[str, Any]] = []
    own_exact = _geometry(project.get(cfg.EXACT_FIELD))
    own = own_exact or _geometry(project.get('spatial'))
    if own is not None:
        layers.append({'geojson': own, 'kind': 'project',
                       'title': 'Project study area',
                       'note': 'Exact shape' if own_exact else
                       'Shown at {} level'.format(_level(project))})
    restricted_in_project = any(_tier(d) != cfg.PUBLIC for d in datasets)
    hidden_private = 0
    not_drawn = 0
    for pkg in datasets:
        tier = _tier(pkg)
        if tier == cfg.PRIVATE:
            hidden_private += 1
            continue
        exact = _geometry(pkg.get(cfg.EXACT_FIELD))
        public = _geometry(pkg.get('spatial'))
        level = _level(pkg)
        if exact is not None:
            shape, shown = exact, 'exact shape'
        elif public is not None and level == 'exact' and \
                restricted_in_project:
            try:
                shape = geo.generalize(public, 'county')
            except geo.GeometryError:
                shape = None
            shown = 'county level'
        else:
            shape, shown = public, ('exact shape' if level == 'exact'
                                    else '{} level'.format(level))
        if shape is None:
            continue
        rows.append({'title': pkg.get('title') or pkg.get('name'),
                     'name': pkg.get('name'), 'tier': tier, 'shown': shown,
                     'places': pkg.get(cfg.PLACES_FIELD) or ''})
        if len(rows) > MAX_PROJECT_FEATURES:
            not_drawn += 1
            continue
        layers.append({
            'geojson': shape,
            'kind': 'public' if tier == cfg.PUBLIC else 'restricted',
            'title': rows[-1]['title'],
            'url': '/dataset/{}'.format(pkg.get('name')),
            'note': 'Shown at {}'.format(shown) if shown != 'exact shape'
            else 'Exact shape'})
    if facilities and facilities.get('features'):
        layers.append({'geojson': facilities, 'kind': 'facility'})
    if not layers:
        return None
    kinds = {layer['kind'] for layer in layers}
    legend = [row for row in (
        {'kind': 'project', 'text': 'Project study area'},
        {'kind': 'public', 'text': 'Public dataset'},
        {'kind': 'restricted', 'text': 'Restricted dataset'},
        {'kind': 'facility', 'text': 'Facility'},
    ) if row['kind'] in kinds]
    return {'layers': json.dumps(layers), 'legend': json.dumps(legend),
            'rows': rows, 'hidden_private': hidden_private,
            'not_drawn': not_drawn}
