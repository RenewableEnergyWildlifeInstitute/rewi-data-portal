# encoding: utf-8
"""Study areas: reading, cleaning and generalising them
(architecture.md 6.6, E17).

An owner gives a dataset's (or project's) study area as GeoJSON, KML or KMZ.
:func:`clean` turns it into one trustworthy shapely geometry: the input is
never trusted (size, nesting, NaN, coordinate system and vertex count are
all checked before any expensive geometry work), and nothing but the
coordinates survives, so names, descriptions and other properties in a file
never reach the portal. The owner's organization (and people holding an
access grant) see that cleaned geometry.

Everyone else sees :func:`generalize` of it: one box per state around the
*county clusters* (or states) the area lies in. Three rules keep a box from
saying more than "somewhere in this cluster of counties":

- **Small areas use one unit.** A site, short transect or small plot (under
  :data:`SMALL_AREA_KM` across) is placed in the single county containing
  its representative point, never in the envelope of every county it
  touches, which would pin it to the county line.
- **Coastal sites use the nearest county** (within :data:`COAST_KM`) rather
  than the degree grid, which would describe "on the coast in this cell".
- **Minimum size.** Counties smaller than :data:`MIN_AREA_KM2` are merged
  with neighbours into fixed clusters (``geo/county_clusters.json``,
  rebuilt by :func:`build_county_clusters`), so every site in a cluster gets
  the same box. Grid cells outside the United States are widened at high
  latitude for the same reason.

The boundaries are the Census 1:20m cartographic files bundled in ``geo/``
(see its README), loaded once per process into shapely STRtrees.
"""
import io
import json
import math
import os
import re
import threading
import zipfile
from typing import Any, Dict, List, Optional, Sequence, Tuple

HERE = os.path.dirname(os.path.abspath(__file__))
GEO_DIR = os.path.join(HERE, 'geo')
FILES = {
    'county': os.path.join(GEO_DIR, 'us_counties_20m.geojson'),
    'state': os.path.join(GEO_DIR, 'us_states_20m.geojson'),
}
CLUSTERS_FILE = os.path.join(GEO_DIR, 'county_clusters.json')
#: Grid (degrees) for geometries outside every bundled unit, widened at
#: high latitude so a cell is never smaller than MIN_AREA_KM2.
FALLBACK_GRID = {'county': 0.5, 'state': 2.0}
PRECISIONS = ('exact', 'county', 'state')

# -- limits (input is never trusted) -------------------------------------------
MAX_BYTES = 1000000          # raw text (or KMZ file) size
MAX_KMZ_UNCOMPRESSED = 5000000
MAX_FEATURES = 1000
MAX_DEPTH = 4                # FeatureCollection > Feature > GeometryCollection > geometry
HARD_MAX_VERTICES = 50000    # rejected before any geometry work
MAX_VERTICES = 5000          # stored geometries are simplified to this
DECIMALS = 6                 # about 0.1 m
# -- generalisation -----------------------------------------------------------
MIN_AREA_KM2 = 2500.0
SMALL_AREA_KM = 10.0
COAST_KM = 50.0
#: North America, for the "latitude and longitude swapped?" warning.
NORTH_AMERICA = (-180.0, 5.0, -50.0, 84.0)

GEOMETRY_TYPES = ('Point', 'MultiPoint', 'LineString', 'MultiLineString',
                  'Polygon', 'MultiPolygon')
_ACCEPTED_CRS = ('urn:ogc:def:crs:OGC:1.3:CRS84', 'urn:ogc:def:crs:OGC::CRS84',
                 'EPSG:4326', 'urn:ogc:def:crs:EPSG::4326',
                 'urn:ogc:def:crs:EPSG:4326')

_lock = threading.Lock()
_layers: Dict[str, Tuple[Any, List[Any], List[Dict[str, Any]]]] = {}
_clusters: Dict[str, Any] = {}


class GeometryError(ValueError):
    """The value is not a usable study area. The message is meant for the
    person who gave it."""


# -- reading ------------------------------------------------------------------

def _reject_constant(name):
    raise GeometryError('The file contains {}; coordinates must be '
                        'numbers.'.format(name))


def _load_json(text: str) -> Any:
    try:
        return json.loads(text, parse_constant=_reject_constant)
    except GeometryError:
        raise
    except (ValueError, RecursionError) as exc:
        raise GeometryError('Not valid GeoJSON: {}'.format(
            str(exc).split(':')[0])) from None


def _number(value: Any) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise GeometryError('Coordinates must be numbers.')
    if not math.isfinite(value):
        raise GeometryError('Coordinates must be finite numbers.')
    return float(value)


def _position(value: Any) -> Tuple[float, float]:
    """(lon, lat); Z and M values are dropped."""
    if not isinstance(value, (list, tuple)) or len(value) < 2:
        raise GeometryError('A position must have a longitude and a '
                            'latitude.')
    return _number(value[0]), _number(value[1])


def _positions(value: Any, depth: int) -> Any:
    """Nested coordinate arrays of the given depth, checked iteratively
    enough: GeoJSON coordinates are at most 3 levels below a position."""
    if depth == 0:
        return _position(value)
    if not isinstance(value, list):
        raise GeometryError('Coordinates are not arrays as GeoJSON '
                            'requires.')
    return [_positions(item, depth - 1) for item in value]


_COORD_DEPTH = {'Point': 0, 'MultiPoint': 1, 'LineString': 1,
                'MultiLineString': 2, 'Polygon': 2, 'MultiPolygon': 3}


def _check_crs(obj: Dict[str, Any]) -> None:
    crs = obj.get('crs')
    if crs is None:
        return
    name = ''
    if isinstance(crs, dict):
        name = str(((crs.get('properties') or {}).get('name')) or '')
    if name not in _ACCEPTED_CRS:
        raise GeometryError(
            'This file uses a map projection the portal cannot read ({}). '
            'Save it again in WGS 84 (EPSG:4326), for example in QGIS with '
            'Export > Save Features As and CRS "EPSG:4326 - WGS 84".'.format(
                name or 'unknown'))


def _geojson_geometries(root: Any) -> List[Dict[str, Any]]:
    """Plain geometry dicts in a GeoJSON object, walked without recursion
    and with a depth limit; everything but type and coordinates is
    dropped."""
    if not isinstance(root, dict):
        raise GeometryError('Not a GeoJSON object.')
    _check_crs(root)
    out: List[Dict[str, Any]] = []
    stack = [(root, 1)]
    features = 0
    while stack:
        obj, depth = stack.pop()
        if depth > MAX_DEPTH:
            raise GeometryError('The GeoJSON is nested too deeply.')
        if not isinstance(obj, dict):
            raise GeometryError('Not a GeoJSON object.')
        kind = obj.get('type')
        if kind == 'FeatureCollection':
            items = obj.get('features')
            if not isinstance(items, list):
                raise GeometryError('A FeatureCollection needs a list of '
                                    'features.')
            features += len(items)
            if features > MAX_FEATURES:
                raise GeometryError(
                    'The file has more than {:,} shapes. Upload just the '
                    'outline of your study area, not every site or '
                    'track.'.format(MAX_FEATURES))
            stack.extend((item, depth + 1) for item in reversed(items))
        elif kind == 'Feature':
            if obj.get('geometry') is not None:
                stack.append((obj['geometry'], depth + 1))
        elif kind == 'GeometryCollection':
            items = obj.get('geometries')
            if not isinstance(items, list):
                raise GeometryError('A GeometryCollection needs a list of '
                                    'geometries.')
            stack.extend((item, depth + 1) for item in reversed(items))
        elif kind in GEOMETRY_TYPES:
            out.append({'type': kind, 'coordinates': _positions(
                obj.get('coordinates'), _COORD_DEPTH[kind])})
        else:
            raise GeometryError('Unsupported GeoJSON type: {}'.format(
                str(kind)[:40]))
    if not out:
        raise GeometryError('The file contains no shapes.')
    return out


_KML_COORDS = re.compile(r'[\s]+')


def _local(tag: str) -> str:
    return tag.rsplit('}', 1)[-1]


def _kml_coordinates(text: Optional[str]) -> List[Tuple[float, float]]:
    points = []
    for chunk in _KML_COORDS.split((text or '').strip()):
        if not chunk:
            continue
        parts = chunk.split(',')
        if len(parts) < 2:
            raise GeometryError('KML coordinates must be "lon,lat[,alt]".')
        try:
            lon, lat = float(parts[0]), float(parts[1])
        except ValueError:
            raise GeometryError('KML coordinates must be numbers.') from None
        points.append((_number(lon), _number(lat)))
    return points


def _kml_geometries(text: str) -> List[Dict[str, Any]]:
    """Points, lines and polygons of a KML document. Names, descriptions,
    styles and extended data are ignored. Documents with a DOCTYPE or
    entity declarations are refused before parsing (entity expansion and
    external entities)."""
    head = text[:4096].upper()
    if '<!DOCTYPE' in head or '<!ENTITY' in text.upper():
        raise GeometryError('KML files with a DOCTYPE or entities are not '
                            'accepted.')
    import xml.etree.ElementTree as ET
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        raise GeometryError('Not valid KML: {}'.format(exc)) from None
    out: List[Dict[str, Any]] = []
    for element in root.iter():
        name = _local(element.tag)
        if name == 'Point':
            for child in element:
                if _local(child.tag) == 'coordinates':
                    coords = _kml_coordinates(child.text)
                    if coords:
                        out.append({'type': 'Point',
                                    'coordinates': coords[0]})
        elif name == 'LineString':
            for child in element:
                if _local(child.tag) == 'coordinates':
                    out.append({'type': 'LineString', 'coordinates':
                                _kml_coordinates(child.text)})
        elif name == 'Polygon':
            rings = {'outer': [], 'inner': []}
            for boundary in element:
                kind = _local(boundary.tag)
                key = 'outer' if kind == 'outerBoundaryIs' else (
                    'inner' if kind == 'innerBoundaryIs' else None)
                if key is None:
                    continue
                for node in boundary.iter():
                    if _local(node.tag) == 'coordinates':
                        rings[key].append(_kml_coordinates(node.text))
            if rings['outer']:
                out.append({'type': 'Polygon',
                            'coordinates': rings['outer'][:1] +
                            rings['inner']})
        if len(out) > MAX_FEATURES:
            raise GeometryError(
                'The file has more than {:,} shapes. Upload just the outline '
                'of your study area.'.format(MAX_FEATURES))
    if not out:
        raise GeometryError('The KML file contains no points, lines or '
                            'polygons.')
    return out


def _kmz_text(data: bytes) -> str:
    """The main KML document of a KMZ (zip) archive, with size limits."""
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise GeometryError('Not a valid KMZ file.') from None
    entries = [i for i in archive.infolist()
               if i.filename.lower().endswith('.kml') and not i.is_dir()]
    if not entries:
        raise GeometryError('The KMZ file contains no KML document.')
    entry = next((i for i in entries if i.filename.lower() == 'doc.kml'),
                 entries[0])
    if entry.file_size > MAX_KMZ_UNCOMPRESSED:
        raise GeometryError('The KML document in this KMZ file is too large.')
    with archive.open(entry) as fh:
        raw = fh.read(MAX_KMZ_UNCOMPRESSED + 1)
    if len(raw) > MAX_KMZ_UNCOMPRESSED:
        raise GeometryError('The KML document in this KMZ file is too large.')
    return raw.decode('utf-8', errors='replace')


def read(value: Any, fmt: Optional[str] = None) -> List[Dict[str, Any]]:
    """Geometry dicts from GeoJSON (text or dict), KML text, or KMZ bytes.
    ``fmt`` ('geojson', 'kml', 'kmz') is guessed when not given."""
    if isinstance(value, (bytes, bytearray)):
        if len(value) > MAX_BYTES:
            raise GeometryError('The file is larger than 1 MB.')
        if fmt == 'kmz' or bytes(value[:2]) == b'PK':
            return _kml_geometries(_kmz_text(bytes(value)))
        value = bytes(value).decode('utf-8', errors='replace')
    if isinstance(value, str):
        if len(value.encode('utf-8')) > MAX_BYTES:
            raise GeometryError(
                'The file is larger than 1 MB. Upload just the outline of '
                'your study area, not every site or track.')
        text = value.strip()
        if not text:
            raise GeometryError('The study area is empty.')
        if fmt == 'kml' or text.startswith('<'):
            return _kml_geometries(text)
        value = _load_json(text)
    return _geojson_geometries(value)


# -- cleaning -----------------------------------------------------------------

def _vertex_count(geoms: Sequence[Dict[str, Any]]) -> int:
    total = 0
    for item in geoms:
        stack = [item['coordinates']]
        while stack:
            current = stack.pop()
            if isinstance(current, tuple):
                total += 1
            else:
                stack.extend(current)
    return total


def _round(geom):
    from shapely import set_precision
    try:
        return set_precision(geom, 10 ** -DECIMALS)
    except Exception:
        return geom


def clean(value: Any, fmt: Optional[str] = None):
    """(shapely geometry, warnings) for a study area given as GeoJSON, KML
    or KMZ. Raises GeometryError with a message for the person who gave
    it."""
    try:
        return _clean(value, fmt)
    except GeometryError:
        raise
    except Exception as exc:  # any shapely or parsing failure
        raise GeometryError('This study area could not be read ({}).'.format(
            exc.__class__.__name__)) from None


def _clean(value: Any, fmt: Optional[str]):
    from shapely import make_valid
    from shapely.geometry import shape
    from shapely.ops import unary_union
    parts = read(value, fmt)
    vertices = _vertex_count(parts)
    if vertices > HARD_MAX_VERTICES:
        raise GeometryError(
            'This study area has {:,} points; the limit is {:,}. Simplify '
            'the outline before uploading it.'.format(vertices,
                                                     HARD_MAX_VERTICES))
    geoms = []
    for part in parts:
        geom = shape(part)
        if geom.is_empty:
            continue
        geoms.append(geom if geom.is_valid else make_valid(geom))
    if not geoms:
        raise GeometryError('The study area is empty.')
    geom = geoms[0] if len(geoms) == 1 else unary_union(geoms)
    if not geom.is_valid:
        geom = make_valid(geom)
    if geom.is_empty:
        raise GeometryError('The study area is empty.')
    minx, miny, maxx, maxy = geom.bounds
    if not (-180 <= minx <= maxx <= 180 and -90 <= miny <= maxy <= 90):
        if -90 <= minx <= maxx <= 90 and -180 <= miny <= maxy <= 180:
            raise GeometryError(
                'Latitudes must be between -90 and 90. Longitude and '
                'latitude may be swapped: GeoJSON lists longitude first.')
        raise GeometryError(
            'Coordinates must be longitude and latitude in WGS 84 '
            '(EPSG:4326). This file may use a projected coordinate '
            'system.')
    warnings = []
    count = _geom_vertices(geom)
    if count > MAX_VERTICES:
        tolerance = 0.0001
        while count > MAX_VERTICES and tolerance < 1:
            geom = geom.simplify(tolerance, preserve_topology=True)
            count = _geom_vertices(geom)
            tolerance *= 2
        warnings.append('simplified')
    geom = _round(geom)
    if not geom.is_valid:
        geom = make_valid(geom)
    if geom.is_empty:
        raise GeometryError('The study area is empty.')
    # Canonical ring start and orientation, so cleaning a cleaned geometry
    # changes nothing (a re-saved area is recognised as unchanged).
    from shapely import normalize
    geom = normalize(geom)
    c = geom.representative_point()
    if not (NORTH_AMERICA[0] <= c.x <= NORTH_AMERICA[2]
            and NORTH_AMERICA[1] <= c.y <= NORTH_AMERICA[3]):
        warnings.append('outside_north_america')
    return geom, warnings


def _geom_vertices(geom) -> int:
    import shapely
    return int(shapely.get_num_coordinates(geom))


def to_geojson(geom) -> Dict[str, Any]:
    from shapely.geometry import mapping
    return json.loads(json.dumps(mapping(geom)))


def parse_geometry(value: Any):
    """A cleaned shapely geometry (kept for callers that only need it)."""
    return clean(value)[0]


# -- boundaries ---------------------------------------------------------------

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


#: Authalic radius of the WGS 84 ellipsoid, in km.
EARTH_KM = 6371.0072


def _equal_area(x, y, z=None):
    """Lambert cylindrical equal-area (km), for shapely.ops.transform.
    Plain arithmetic, so no projection library is needed; areas are exact
    on the authalic sphere, which is ample for a 2,500 km² threshold."""
    import numpy as np
    lon = np.radians(np.asarray(x, dtype=float))
    lat = np.radians(np.asarray(y, dtype=float))
    return EARTH_KM * lon, EARTH_KM * np.sin(lat)


def _area_km2(geom) -> float:
    from shapely.ops import transform
    return transform(_equal_area, geom).area


def _km_between(lon1, lat1, lon2, lat2) -> float:
    """Great-circle distance (haversine), in km."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * \
        math.sin(dl / 2) ** 2
    return 2 * EARTH_KM * math.asin(min(1.0, math.sqrt(a)))


def _extent_km(geom) -> float:
    """Largest side of the geometry's box, in km: its height, or its width
    along the parallel closest to the equator (the widest)."""
    minx, miny, maxx, maxy = geom.bounds
    lat = 0.0 if miny <= 0 <= maxy else min(abs(miny), abs(maxy))
    width = _km_between(minx, lat, maxx, lat) if maxx - minx < 180 else \
        math.pi * EARTH_KM * math.cos(math.radians(lat))
    return max(width, _km_between(minx, miny, minx, maxy))


def build_county_clusters(min_area_km2: float = MIN_AREA_KM2
                          ) -> Dict[str, str]:
    """{county GEOID: cluster id}: every county smaller than
    ``min_area_km2`` (equal-area) is merged with neighbours, preferring the
    same state and the smallest neighbouring cluster, until its cluster is
    large enough. Counties without a land neighbour (islands, DC) join the
    nearest cluster, in the same state when there is one. Deterministic, so
    ``geo/county_clusters.json`` can be rebuilt and compared."""
    _tree, geoms, props = _layer('county')
    tree = _tree
    n = len(geoms)
    area = [_area_km2(g) for g in geoms]
    neighbours: List[List[int]] = [[] for _ in range(n)]
    for i, geom in enumerate(geoms):
        grown = geom.buffer(0.001)
        for j in tree.query(grown):
            j = int(j)
            if j != i and props[j]['STATEFP'] == props[i]['STATEFP'] and \
                    grown.intersects(geoms[j]):
                neighbours[i].append(j)
    parent = list(range(n))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    size = {i: area[i] for i in range(n)}
    members = {i: [i] for i in range(n)}
    order = sorted(range(n), key=lambda i: props[i]['GEOID'])

    def merge(a, b, into_b=False):
        """Merge clusters a and b; the root is the lower GEOID, or b when
        ``into_b`` (an island joining a mainland cluster keeps its id)."""
        if not into_b:
            a, b = sorted([a, b], key=lambda c: props[c]['GEOID'])
        else:
            a, b = b, a
        parent[b] = a
        size[a] += size.pop(b)
        members[a] += members.pop(b)

    changed = True
    while changed:
        changed = False
        for i in order:
            root = find(i)
            if root != i or size[root] >= min_area_km2:
                continue
            candidates = {find(j) for m in members[root]
                          for j in neighbours[m]} - {root}
            if not candidates:
                continue
            merge(root, min(candidates, key=lambda c: (size[c],
                                                       props[c]['GEOID'])))
            changed = True
    # Islands and the like: the nearest cluster (same state first).
    # Repeated until none is left, since two small islands can merge into
    # one cluster that is still too small.
    from shapely.ops import unary_union
    while True:
        small = sorted((r for r in size if size[r] < min_area_km2),
                       key=lambda r: props[r]['GEOID'])
        if not small or len(size) == 1:
            break
        root = small[0]
        shape_ = unary_union([geoms[m] for m in members[root]])
        others = [r for r in size if r != root]
        same = [r for r in others
                if props[r]['STATEFP'] == props[root]['STATEFP']]
        pool = same or others

        def distance(r):
            return min(shape_.distance(geoms[m]) for m in members[r])
        merge(root, min(pool, key=lambda r: (distance(r),
                                             props[r]['GEOID'])),
              into_b=True)
    return {props[i]['GEOID']: props[find(i)]['GEOID'] for i in range(n)}


def _cluster_index():
    """(GEOID -> cluster id, cluster id -> county indices)."""
    with _lock:
        if not _clusters:
            with open(CLUSTERS_FILE, encoding='utf-8') as fh:
                mapping = json.load(fh)['clusters']
            _clusters['of'] = mapping
    _tree, _geoms, props = _layer('county')
    if 'members' not in _clusters:
        members: Dict[str, List[int]] = {}
        for index, prop in enumerate(props):
            cluster = _clusters['of'].get(prop['GEOID'], prop['GEOID'])
            members.setdefault(cluster, []).append(index)
        _clusters['members'] = members
    return _clusters['of'], _clusters['members']


# -- generalising -------------------------------------------------------------

def _matching(geom, level: str) -> List[int]:
    """Indices of the units a (large) area lies in: a polygon counts only
    where it shares area with a unit, points and lines wherever they meet
    one."""
    tree, geoms, _props = _layer(level)
    areal = geom.geom_type in ('Polygon', 'MultiPolygon')
    matches = []
    for i in tree.query(geom):
        unit = geoms[int(i)]
        if unit.intersects(geom) and not (areal and unit.touches(geom)):
            matches.append(int(i))
    return matches


def _containing(geom, level: str) -> List[int]:
    """The one unit a small area is placed in: the unit containing its
    representative point, else the nearest unit within COAST_KM."""
    tree, geoms, _props = _layer(level)
    point = geom.representative_point()
    for i in tree.query(point):
        if geoms[int(i)].covers(point):
            return [int(i)]
    nearest = tree.nearest(point)
    if nearest is None:
        return []
    from shapely.ops import nearest_points
    target = nearest_points(point, geoms[int(nearest)])[1]
    km = _km_between(point.x, point.y, target.x, target.y)
    return [int(nearest)] if km <= COAST_KM else []


def units_for(geom, level: str) -> List[Dict[str, Any]]:
    """Properties (GEOID, NAME, ...) of the units ``geom`` is placed in."""
    _tree, _geoms, props = _layer(level)
    return [props[i] for i in sorted(_units(geom, level))]


def _units(geom, level: str) -> List[int]:
    if _extent_km(geom) < SMALL_AREA_KM:
        return _containing(geom, level)
    return _matching(geom, level)


def _grid(geom, precision: str) -> Tuple[float, ...]:
    """A grid-snapped box for an area outside every unit, widened until it
    is at least MIN_AREA_KM2 (cells shrink towards the poles)."""
    from shapely.geometry import box
    if _extent_km(geom) < SMALL_AREA_KM:
        # One cell, never the pair a small site straddling a line touches.
        geom = geom.representative_point()
    grid = FALLBACK_GRID[precision]
    bounds = _snap(geom.bounds, grid)
    while _area_km2(box(*bounds)) < MIN_AREA_KM2 and grid < 8:
        grid *= 2
        bounds = _snap(geom.bounds, grid)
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


def _ring(bounds: Tuple[float, ...]) -> List[List[List[float]]]:
    minx, miny, maxx, maxy = (round(v, 4) for v in bounds)
    return [[[minx, miny], [maxx, miny], [maxx, maxy], [minx, maxy],
             [minx, miny]]]


def _union_bounds(boxes: List[Tuple[float, ...]]) -> Tuple[float, ...]:
    return (min(b[0] for b in boxes), min(b[1] for b in boxes),
            max(b[2] for b in boxes), max(b[3] for b in boxes))


def _boxes_by_state(geom, precision: str):
    """[(state code, bounds, [county or state names])], one per state."""
    if precision == 'state':
        _t, geoms, props = _layer('state')
        out = []
        for i in sorted(_units(geom, 'state'),
                        key=lambda k: props[k]['STUSPS']):
            out.append((props[i]['STUSPS'], geoms[i].bounds,
                        [props[i]['NAME']]))
        return out
    _t, geoms, props = _layer('county')
    of, members = _cluster_index()
    clusters = []
    for i in _units(geom, 'county'):
        cluster = of.get(props[i]['GEOID'], props[i]['GEOID'])
        if cluster not in clusters:
            clusters.append(cluster)
    by_state: Dict[str, Dict[str, Any]] = {}
    state_codes = _state_codes()
    for cluster in clusters:
        # A cluster is boxed with its home state (its id's state), even
        # when it reaches over a state line (DC, some islands): splitting
        # it would leave a box smaller than MIN_AREA_KM2.
        code = state_codes.get(cluster[:2], '')
        for index in members.get(cluster, []):
            entry = by_state.setdefault(code, {'boxes': [], 'names': []})
            entry['boxes'].append(geoms[index].bounds)
            if props[index]['NAME'] not in entry['names']:
                entry['names'].append(props[index]['NAME'])
    return [(code, _union_bounds(entry['boxes']), sorted(entry['names']))
            for code, entry in sorted(by_state.items())]


#: Points are rounded to this many decimals (about 1 km) before the state
#: lookup, so a GPS track of a million fixes costs a few thousand lookups.
#: The 1:20m boundaries are no finer than that.
POINT_DECIMALS = 2


def states_for_points(points) -> List[str]:
    """Sorted USPS codes of the states the (lon, lat) ``points`` lie in.

    Uses the bundled 1:20m state boundaries, so it needs no database: a
    point is placed in the state that contains it, else the nearest state
    within COAST_KM (coastal sites, which the generalised outline can
    miss). Points outside every state are ignored. The Warehouse may refine
    the result with its 1:500k ``core.us_state`` after a load.
    """
    from shapely.geometry import Point
    _t, _g, props = _layer('state')
    seen, codes = set(), set()
    for lon, lat in points:
        key = (round(lon, POINT_DECIMALS), round(lat, POINT_DECIMALS))
        if key in seen:
            continue
        seen.add(key)
        for index in _containing(Point(lon, lat), 'state'):
            codes.add(props[index]['STUSPS'])
    return sorted(codes)


def _state_codes() -> Dict[str, str]:
    _t, _g, props = _layer('state')
    return {p.get('STATEFP') or p['GEOID']: p['STUSPS'] for p in props}


def generalize_with_places(value: Any, precision: str):
    """(GeoJSON geometry, places) that non-members see.

    ``exact`` returns the cleaned geometry. ``county`` and ``state`` return
    one box per state (a Polygon, or a MultiPolygon for several states)
    around the county clusters or states the area lies in, or a widened
    grid cell outside the bundled boundaries. ``places`` is
    ``[{'state': 'NM', 'names': [...]}]``, the units the boxes stand for,
    for text descriptions.
    """
    if precision not in PRECISIONS:
        raise GeometryError('Unknown precision: {}'.format(precision))
    geom = value if hasattr(value, 'geom_type') else clean(value)[0]
    if precision == 'exact':
        places = [{'state': code, 'names': names} for code, _b, names in
                  _boxes_by_state(geom, 'county')]
        return to_geojson(geom), places
    boxes = _boxes_by_state(geom, precision)
    if not boxes:
        return {'type': 'Polygon',
                'coordinates': _ring(_grid(geom, precision))}, []
    places = [{'state': code, 'names': names} for code, _b, names in boxes]
    if len(boxes) == 1:
        return {'type': 'Polygon', 'coordinates': _ring(boxes[0][1])}, places
    return {'type': 'MultiPolygon',
            'coordinates': [_ring(b) for _c, b, _n in boxes]}, places


def generalize(value: Any, precision: str) -> Dict[str, Any]:
    """The GeoJSON geometry non-members see for ``value`` at
    ``precision`` (see :func:`generalize_with_places`)."""
    return generalize_with_places(value, precision)[0]


def describe(places: List[Dict[str, Any]], precision: str,
             max_names: int = 4) -> str:
    """"Eddy and Lea counties, NM; Travis County, TX" for display."""
    parts = []
    for place in places or []:
        names = list(place.get('names') or [])
        state = place.get('state') or ''
        if precision == 'state' or not names:
            parts.append(state)
            continue
        shown = names[:max_names]
        more = len(names) - len(shown)
        if len(shown) == 1 and not more:
            text = '{} County'.format(shown[0])
        else:
            text = ', '.join(shown[:-1]) + (
                ' and ' + shown[-1] if not more else ', ' + shown[-1])
            text += ' counties' if not more else \
                ' and {} more counties'.format(more)
        parts.append('{}, {}'.format(text, state) if state else text)
    return '; '.join(parts)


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
