# encoding: utf-8
"""Location generalisation (architecture.md 6.6) and the bundled Census
boundaries in access/geo/. Plain Python plus shapely: no CKAN needed."""
import json

import pytest

shapely = pytest.importorskip('shapely')

from ckanext.rewi_schemas.access import geo  # noqa: E402

AUSTIN = {'type': 'Point', 'coordinates': [-97.7431, 30.2672]}  # Travis, TX


def _bounds(geometry):
    from shapely.geometry import shape
    return shape(geometry).bounds


class TestBundledBoundaries(object):

    @pytest.mark.parametrize('level,count', [('county', 3222),
                                             ('state', 52)])
    def test_counts_and_validity(self, level, count):
        _tree, geoms, props = geo._layer(level)
        assert len(geoms) == len(props) == count
        assert all(g.is_valid and not g.is_empty for g in geoms)
        assert all(p.get('GEOID') and p.get('NAME') for p in props)

    def test_known_units(self):
        from shapely.geometry import shape
        point = shape(AUSTIN)
        counties = geo.units_for(point, 'county')
        assert [c['GEOID'] for c in counties] == ['48453']
        assert counties[0]['NAME'] == 'Travis'
        states = geo.units_for(point, 'state')
        assert [s['STUSPS'] for s in states] == ['TX']

    def test_readme_documents_the_sources(self):
        import os
        with open(os.path.join(geo.GEO_DIR, 'README.md'),
                  encoding='utf-8') as fh:
            readme = fh.read()
        for name in ('us_counties_20m.geojson', 'us_states_20m.geojson',
                     'sha256'):
            assert name in readme


class TestGeneralize(object):

    def test_county_envelope_contains_the_site_and_hides_it(self):
        envelope = geo.generalize(AUSTIN, 'county')
        assert envelope['type'] == 'Polygon'
        minx, miny, maxx, maxy = _bounds(envelope)
        lon, lat = AUSTIN['coordinates']
        assert minx < lon < maxx and miny < lat < maxy
        # Travis County is roughly 0.8 x 0.6 degrees
        assert 0.5 < maxx - minx < 1.2 and 0.4 < maxy - miny < 1.0

    def test_state_is_coarser_than_county(self):
        county = _bounds(geo.generalize(AUSTIN, 'county'))
        state = _bounds(geo.generalize(AUSTIN, 'state'))
        assert state[0] < county[0] and state[2] > county[2]
        # Texas spans about 13 degrees of longitude
        assert state[2] - state[0] > 10

    def test_exact_returns_the_geometry(self):
        assert geo.generalize(json.dumps(AUSTIN), 'exact') == AUSTIN

    def test_feature_and_collection_inputs(self):
        feature = {'type': 'Feature', 'properties': {}, 'geometry': AUSTIN}
        collection = {'type': 'FeatureCollection', 'features': [feature]}
        expected = geo.generalize(AUSTIN, 'county')
        assert geo.generalize(feature, 'county') == expected
        assert geo.generalize(collection, 'county') == expected

    def test_area_along_a_county_line_does_not_pull_in_the_neighbour(self):
        """A study area that only touches a neighbour shares no area with
        it: generalised to its own county only."""
        _tree, geoms, props = geo._layer('county')
        travis = geoms[[p['GEOID'] for p in props].index('48453')]
        envelope = geo.generalize(json.loads(json.dumps(
            travis.__geo_interface__)), 'county')
        assert _bounds(envelope) == pytest.approx(travis.bounds, abs=1e-3)

    def test_outside_the_united_states_snaps_to_a_grid(self):
        london = {'type': 'Point', 'coordinates': [-0.1276, 51.5072]}
        county = _bounds(geo.generalize(london, 'county'))
        assert county == (-0.5, 51.5, 0.0, 52.0)
        state = _bounds(geo.generalize(london, 'state'))
        assert state == (-2.0, 50.0, 0.0, 52.0)

    @pytest.mark.parametrize('value', [
        'not json', '[1, 2]', {'type': 'Point'},
        {'type': 'Point', 'coordinates': [500, 30]},
        {'type': 'FeatureCollection', 'features': []},
        {'type': 'Polygon', 'coordinates': []},
    ])
    def test_bad_input(self, value):
        with pytest.raises(geo.GeometryError):
            geo.generalize(value, 'county')

    def test_unknown_precision(self):
        with pytest.raises(geo.GeometryError):
            geo.generalize(AUSTIN, 'city')

    def test_same_geometry(self):
        assert geo.same_geometry(json.dumps(AUSTIN), AUSTIN)
        assert geo.same_geometry('{"type":"Point","coordinates":[1,2]}',
                                 '{"type": "Point", "coordinates": [1, 2]}')
        assert not geo.same_geometry(AUSTIN, None)
        assert geo.same_geometry(None, '')
