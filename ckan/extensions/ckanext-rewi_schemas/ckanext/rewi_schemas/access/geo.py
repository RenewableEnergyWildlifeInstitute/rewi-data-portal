# encoding: utf-8
"""Location generalisation (architecture.md 6.6).

People outside the owning organization see a study area only as the
envelope (bounding box) of the US counties or states it touches. The owner's
geometry is kept in ``rewi_spatial_exact`` for the organization.

The boundaries are the Census 1:20m cartographic files bundled in ``geo/``
(see its README). They are loaded once per process into a shapely STRtree.

Outside the United States there is no county to snap to, so the envelope of
the geometry is widened outward to a coarse degree grid instead (0.5 degree
for ``county``, 2 degrees for ``state``), which hides the location to a
similar degree.
"""
import json
import math
import os
import threading
from typing import Any, Dict, List, Optional, Tuple

HERE = os.path.dirname(os.path.abspath(__file__))
GEO_DIR = os.path.join(HERE, 'geo')
FILES = {
    'county': os.path.join(GEO_DIR, 'us_counties_20m.geojson'),
    'state': os.path.join(GEO_DIR, 'us_states_20m.geojson'),
}
#: Grid (degrees) for geometries outside every bundled unit.
FALLBACK_GRID = {'county': 0.5, 'state': 2.0}
PRECISIONS = ('exact', 'county', 'state')

_lock = threading.Lock()
_layers: Dict[str, Tuple[Any, List[Any], List[Dict[str, Any]]]] = {}


class GeometryError(ValueError):
    """The value is not a usable GeoJSON geometry."""


def parse_geometry(value: Any):
    """A shapely geometry from GeoJSON text or a dict (a bare geometry, a
    Feature or a FeatureCollection)."""
    from shapely.geometry import shape
    from shapely.ops import unary_union
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError as exc:
            raise GeometryError('Not valid JSON: {}'.format(exc)) from None
    if not isinstance(value, dict) or 'type' not in value:
        raise GeometryError('Not a GeoJSON object')
    kind = value['type']
    try:
        if kind == 'Feature':
            return parse_geometry(value.get('geometry'))
        if kind == 'FeatureCollection':
            parts = [parse_geometry(f) for f in value.get('features') or []]
            if not parts:
                raise GeometryError('Empty FeatureCollection')
            return unary_union(parts)
        geom = shape(value)
    except GeometryError:
        raise
    except Exception as exc:
        raise GeometryError('Not a GeoJSON geometry: {}'.format(exc)) \
            from None
    if geom.is_empty:
        raise GeometryError('Empty geometry')
    minx, miny, maxx, maxy = geom.bounds
    if not (-180 <= minx <= maxx <= 180 and -90 <= miny <= maxy <= 90):
        raise GeometryError(
            'Coordinates must be WGS84 longitude/latitude')
    if not geom.is_valid:
        geom = geom.buffer(0)
    return geom


def _layer(level: str):
    """(STRtree, geometries, properties) for 'county' or 'state'."""
    with _lock:
        if level not in _layers:
            from shapely.geometry import shape
            from shapely.strtree import STRtree
            with open(FILES[level], encoding='utf-8') as fh:
                features = json.load(fh)['features']
            geoms = []
            for feature in features:
                geom = shape(feature['geometry'])
                geoms.append(geom if geom.is_valid else geom.buffer(0))
            props = [f['properties'] for f in features]
            _layers[level] = (STRtree(geoms), geoms, props)
        return _layers[level]


def _matching(geom, level: str) -> List[int]:
    """Indices of the units ``geom`` lies in.

    A study area (polygon) counts only where it shares area with a unit:
    one drawn along a county line does not pull in the neighbour. Points and
    lines count wherever they meet a unit, so a site exactly on a boundary
    still generalises to the counties on both sides rather than to nothing.
    """
    tree, geoms, _props = _layer(level)
    areal = geom.geom_type in ('Polygon', 'MultiPolygon')
    matches = []
    for i in tree.query(geom):
        unit = geoms[int(i)]
        if unit.intersects(geom) and not (areal and unit.touches(geom)):
            matches.append(int(i))
    return matches


def units_for(geom, level: str) -> List[Dict[str, Any]]:
    """Properties (GEOID, NAME, ...) of the units ``geom`` lies in."""
    _tree, _geoms, props = _layer(level)
    return [props[i] for i in sorted(_matching(geom, level))]


def _unit_union_bounds(geom, level: str) -> Optional[Tuple[float, ...]]:
    _tree, geoms, _props = _layer(level)
    bounds = None
    for index in _matching(geom, level):
        b = geoms[index].bounds
        bounds = b if bounds is None else (
            min(bounds[0], b[0]), min(bounds[1], b[1]),
            max(bounds[2], b[2]), max(bounds[3], b[3]))
    return bounds


def _snap(bounds: Tuple[float, ...], grid: float) -> Tuple[float, ...]:
    minx, miny, maxx, maxy = bounds
    minx = math.floor(minx / grid) * grid
    miny = math.floor(miny / grid) * grid
    maxx = math.ceil(maxx / grid) * grid
    maxy = math.ceil(maxy / grid) * grid
    if maxx == minx:
        maxx += grid
    if maxy == miny:
        maxy += grid
    return (max(minx, -180.0), max(miny, -90.0),
            min(maxx, 180.0), min(maxy, 90.0))


def _polygon(bounds: Tuple[float, ...]) -> Dict[str, Any]:
    minx, miny, maxx, maxy = (round(v, 4) for v in bounds)
    return {'type': 'Polygon', 'coordinates': [[
        [minx, miny], [maxx, miny], [maxx, maxy], [minx, maxy],
        [minx, miny]]]}


def generalize(value: Any, precision: str) -> Dict[str, Any]:
    """The GeoJSON geometry non-members see for ``value`` at ``precision``.

    ``exact`` returns the geometry unchanged (as a dict). ``county`` and
    ``state`` return a Polygon: the envelope of the units the geometry lies
    in, or a grid-snapped envelope outside the bundled boundaries.
    """
    if precision not in PRECISIONS:
        raise GeometryError('Unknown precision: {}'.format(precision))
    geom = parse_geometry(value)
    if precision == 'exact':
        from shapely.geometry import mapping
        return json.loads(json.dumps(mapping(geom)))
    bounds = _unit_union_bounds(geom, precision)
    if bounds is None:
        bounds = _snap(geom.bounds, FALLBACK_GRID[precision])
    return _polygon(bounds)


def same_geometry(a: Any, b: Any) -> bool:
    """True when two GeoJSON values (text or dicts) describe the same
    geometry, ignoring formatting."""
    if a in (None, '') or b in (None, ''):
        return a in (None, '') and b in (None, '')
    try:
        left = json.loads(a) if isinstance(a, str) else a
        right = json.loads(b) if isinstance(b, str) else b
    except ValueError:
        return a == b
    return left == right
