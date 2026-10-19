# encoding: utf-8
"""GeoJSON for the coverage and explore maps.

State shapes come from the bundled Census 1:20m file
(``assets/geo/us_states_20m.geojson``) and are joined to mart rows by state
FIPS code here, in the web process: the marts stay small and the polygons are
read from disk once per process. Hexagons carry their own geometry from
``mart.coverage_hex50k``.

Every function returns an RFC 7946 FeatureCollection; extra information
(filters, thresholds, freshness) goes in a ``rewi`` foreign member, which
GeoJSON readers ignore.
"""
import json
import os
import threading
from typing import Any, Dict, Iterable, List, Optional

GEO_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                       'assets', 'geo')
STATES_FILE = os.path.join(GEO_DIR, 'us_states_20m.geojson')

_lock = threading.Lock()
_states: Optional[Dict[str, Dict[str, Any]]] = None


def states(path: str = STATES_FILE) -> Dict[str, Dict[str, Any]]:
    """``{state_fips: {'stusps', 'name', 'geometry'}}`` from the bundled
    file, loaded once per process."""
    global _states
    if path != STATES_FILE:
        return _read_states(path)
    with _lock:
        if _states is None:
            _states = _read_states(path)
        return _states


def _read_states(path: str) -> Dict[str, Dict[str, Any]]:
    with open(path, encoding='utf-8') as fh:
        collection = json.load(fh)
    out = {}
    for feature in collection.get('features', []):
        props = feature.get('properties') or {}
        fips = str(props.get('GEOID') or props.get('STATEFP') or '')
        if not fips:
            continue
        out[fips.zfill(2)] ={'stusps': props.get('STUSPS'), 'name': props.get('NAME'),
                     'geometry': feature.get('geometry')}
    return out


def feature_collection(features: List[Dict[str, Any]],
                       meta: Optional[Dict[str, Any]] = None
                       ) -> Dict[str, Any]:
    collection: Dict[str, Any] = {'type': 'FeatureCollection',
                                  'features': features}
    if meta is not None:
        collection['rewi'] = meta
    return collection


def state_features(rows: Iterable[Dict[str, Any]],
                   empty: Optional[Dict[str, Any]] = None,
                   include_all: bool = True,
                   geometry: bool = True) -> List[Dict[str, Any]]:
    """One Feature per state: its mart row's values as properties.

    :param empty: properties for states without a row (e.g. zeros on the
        coverage map, ``released: False`` on the explore map). With
        ``include_all`` every bundled state is returned, so a map can draw
        states without data (or suppressed ones) differently.
    :param geometry: False returns ``geometry: null`` features (API callers
        that only want the numbers).
    """
    by_fips = {}
    for row in rows:
        fips = str(row.get('state_fips') or '').zfill(2)
        by_fips[fips] = row
    shapes = states()
    fips_list = sorted(set(shapes) | set(by_fips)) if include_all \
        else sorted(by_fips)
    features = []
    for fips in fips_list:
        shape = shapes.get(fips)
        row = by_fips.get(fips)
        if row is None and not include_all:
            continue
        props: Dict[str, Any] = {
            'state_fips': fips,
            'stusps': (shape or {}).get('stusps'),
            'state': (shape or {}).get('name'),
        }
        if row is not None:
            props.update({k: v for k, v in row.items()
                          if k not in ('geom', 'geometry')})
        elif empty:
            props.update(empty)
        features.append({
            'type': 'Feature',
            'id': fips,
            'properties': props,
            'geometry': (shape or {}).get('geometry') if geometry else None,
        })
    return features


def hex_features(rows: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Features from ``mart.coverage_hex50k`` rows whose ``geom`` is GeoJSON
    text (``ST_AsGeoJSON``)."""
    features = []
    for row in rows:
        geom = row.get('geom')
        if isinstance(geom, str):
            geom = json.loads(geom)
        props = {k: v for k, v in row.items() if k != 'geom'}
        features.append({
            'type': 'Feature',
            'id': '{}:{}'.format(row.get('hex_i'), row.get('hex_j')),
            'properties': props,
            'geometry': geom,
        })
    return features
