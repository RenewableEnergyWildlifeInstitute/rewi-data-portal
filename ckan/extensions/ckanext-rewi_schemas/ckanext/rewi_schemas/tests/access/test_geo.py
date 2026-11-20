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
        # A 0.5 degree cell at 51.5N is under 2,500 km2, so it is widened.
        assert county == (-1.0, 51.0, 0.0, 52.0)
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


# -- study area hardening (security review, docs/developer/study-area-plan.md)

def _county(geoid):
    _tree, geoms, props = geo._layer('county')
    return geoms[[p['GEOID'] for p in props].index(geoid)]


def _square(lon, lat, half=0.01):
    return {'type': 'Polygon', 'coordinates': [[
        [lon - half, lat - half], [lon + half, lat - half],
        [lon + half, lat + half], [lon - half, lat + half],
        [lon - half, lat - half]]]}


def _cluster_bounds(geoid):
    from shapely.ops import unary_union
    of, members = geo._cluster_index()
    _tree, geoms, _props = geo._layer('county')
    return unary_union([geoms[i] for i in members[of[geoid]]]).bounds


class TestSmallAreasUseOneUnit(object):
    """A site must never be pinned to a county line by the envelope of the
    counties it touches."""

    def _shared_point(self):
        travis, williamson = _county('48453'), _county('48491')
        line = travis.intersection(williamson)
        return line.interpolate(0.5, normalized=True)

    def test_small_polygon_straddling_two_counties(self):
        point = self._shared_point()
        envelope, places = geo.generalize_with_places(
            _square(point.x, point.y, 0.02), 'county')
        assert envelope['type'] == 'Polygon'
        assert len(places) == 1
        bounds = _bounds(envelope)
        assert bounds in (
            pytest.approx(_cluster_bounds('48453'), abs=1e-4),
            pytest.approx(_cluster_bounds('48491'), abs=1e-4))

    def test_point_on_a_county_line(self):
        point = self._shared_point()
        envelope = geo.generalize(
            {'type': 'Point', 'coordinates': [point.x, point.y]}, 'county')
        assert _bounds(envelope) in (
            pytest.approx(_cluster_bounds('48453'), abs=1e-4),
            pytest.approx(_cluster_bounds('48491'), abs=1e-4))

    def test_short_transect_across_a_line(self):
        point = self._shared_point()
        line = {'type': 'LineString', 'coordinates': [
            [point.x - 0.02, point.y - 0.02], [point.x + 0.02,
                                               point.y + 0.02]]}
        _envelope, places = geo.generalize_with_places(line, 'county')
        assert len(places) == 1

    def test_offshore_point_uses_the_nearest_county_not_the_grid(self):
        # Just off Cape Hatteras, NC (Dare County, 37055).
        offshore = {'type': 'Point', 'coordinates': [-75.42, 35.2]}
        envelope, places = geo.generalize_with_places(offshore, 'county')
        assert places and places[0]['state'] == 'NC'
        assert 'Dare' in places[0]['names']
        assert _bounds(envelope) == pytest.approx(
            _cluster_bounds('37055'), abs=1e-4)

    def test_far_offshore_falls_back_to_the_grid(self):
        far = {'type': 'Point', 'coordinates': [-70.0, 30.0]}
        envelope, places = geo.generalize_with_places(far, 'county')
        assert places == []
        assert _bounds(envelope) == (-70.0, 30.0, -69.5, 30.5)

    def test_small_site_straddling_a_grid_line_gets_one_cell(self):
        site = _square(-0.5, 51.75, 0.01)    # on the -0.5 meridian
        minx, miny, maxx, maxy = _bounds(geo.generalize(site, 'county'))
        assert maxx - minx == 1.0 and maxy - miny == 1.0


class TestMinimumArea(object):

    def test_every_cluster_is_large_enough(self):
        from shapely.ops import unary_union
        _of, members = geo._cluster_index()
        _tree, geoms, _props = geo._layer('county')
        for cluster, indices in members.items():
            area = geo._area_km2(unary_union([geoms[i] for i in indices]))
            assert area >= geo.MIN_AREA_KM2, cluster

    def test_sites_in_one_cluster_share_one_box(self):
        of, members = geo._cluster_index()
        cluster = next(c for c, m in members.items() if len(m) > 1)
        _tree, geoms, _props = geo._layer('county')
        boxes = set()
        for index in members[cluster]:
            p = geoms[index].representative_point()
            boxes.add(json.dumps(geo.generalize(
                {'type': 'Point', 'coordinates': [p.x, p.y]}, 'county')))
        assert len(boxes) == 1

    def test_clusters_file_is_up_to_date(self):
        with open(geo.CLUSTERS_FILE, encoding='utf-8') as fh:
            stored = json.load(fh)
        assert stored['min_area_km2'] == geo.MIN_AREA_KM2
        assert stored['clusters'] == geo.build_county_clusters()

    @pytest.mark.parametrize('lat', [52.0, 60.2, 70.3])
    def test_grid_cells_at_high_latitude(self, lat):
        from shapely.geometry import shape
        box = geo.generalize({'type': 'Point', 'coordinates': [20.3, lat]},
                             'county')
        assert geo._area_km2(shape(box)) >= geo.MIN_AREA_KM2

    def test_equal_area_measure(self):
        # Texas is about 696,000 km2 (Census, total area incl. water).
        _tree, geoms, props = geo._layer('state')
        texas = geoms[[p['STUSPS'] for p in props].index('TX')]
        assert 660000 < geo._area_km2(texas) < 700000


class TestOneBoxPerState(object):

    def test_line_across_two_states_gives_two_boxes(self):
        # Texarkana-ish: a 60 km line from Texas into Arkansas.
        line = {'type': 'LineString', 'coordinates': [[-94.3, 33.4],
                                                      [-93.7, 33.5]]}
        envelope, places = geo.generalize_with_places(line, 'county')
        assert envelope['type'] == 'MultiPolygon'
        assert [p['state'] for p in places] == ['AR', 'TX']
        state, state_places = geo.generalize_with_places(line, 'state')
        assert state['type'] == 'MultiPolygon'
        assert [p['state'] for p in state_places] == ['AR', 'TX']

    def test_describe(self):
        places = [{'state': 'NM', 'names': ['Eddy', 'Lea']},
                  {'state': 'TX', 'names': ['Travis']}]
        assert geo.describe(places, 'county') == \
            'Eddy and Lea counties, NM; Travis County, TX'
        assert geo.describe(places, 'state') == 'NM; TX'
        many = [{'state': 'TX', 'names': list('ABCDEF')}]
        assert geo.describe(many, 'county') == \
            'A, B, C, D and 2 more counties, TX'


class TestClean(object):

    def test_properties_crs_bbox_and_foreign_members_are_dropped(self):
        feature = {'type': 'Feature', 'bbox': [0, 0, 1, 1],
                   'properties': {'site': 'SENTINEL-LEK-7'},
                   'secret': 'SENTINEL', 'geometry': {
                       'type': 'Point', 'coordinates': [-97.7, 30.2, 155.0],
                       'note': 'SENTINEL'}}
        geom, warnings = geo.clean({'type': 'FeatureCollection',
                                    'features': [feature]})
        out = json.dumps(geo.to_geojson(geom))
        assert 'SENTINEL' not in out and '155' not in out
        assert geo.to_geojson(geom) == {'type': 'Point',
                                        'coordinates': [-97.7, 30.2]}
        assert warnings == []

    @pytest.mark.parametrize('value', [
        _square(-97.0, 30.0, 0.123456789),
        {'type': 'Polygon', 'coordinates': [[
            [-98, 30], [-97, 31], [-97, 30], [-98, 31], [-98, 30]]]},
        {'type': 'MultiPolygon', 'coordinates': [
            [[[-100.4338, 31.4566], [-100.4338, 31.4502],
              [-100.4471, 31.4502], [-100.4338, 31.4566]]],
            _square(-99.0, 31.0)['coordinates']]},
        {'type': 'LineString', 'coordinates': [[-97, 30], [-96.5, 30.2]]},
    ])
    def test_cleaning_is_idempotent(self, value):
        once = geo.to_geojson(geo.clean(value)[0])
        assert geo.to_geojson(geo.clean(once)[0]) == once
        assert geo.to_geojson(geo.clean(json.dumps(once))[0]) == once

    def test_coordinates_are_rounded(self):
        geom, _w = geo.clean({'type': 'Point',
                              'coordinates': [-97.123456789, 30.987654321]})
        assert geo.to_geojson(geom)['coordinates'] == \
            pytest.approx([-97.123457, 30.987654], abs=1e-9)

    def test_wgs84_crs_is_accepted_and_others_refused(self):
        ok = {'type': 'Point', 'coordinates': [-97.7, 30.2], 'crs': {
            'type': 'name', 'properties': {'name': 'EPSG:4326'}}}
        geo.clean(ok)
        utm = dict(ok, crs={'type': 'name', 'properties': {
            'name': 'urn:ogc:def:crs:EPSG::26913'}})
        with pytest.raises(geo.GeometryError, match='26913'):
            geo.clean(utm)

    def test_projected_coordinates_are_refused(self):
        with pytest.raises(geo.GeometryError, match='WGS 84'):
            geo.clean({'type': 'Point', 'coordinates': [612000, 3567000]})

    def test_geometry_collection_is_flattened(self):
        geom, _w = geo.clean({'type': 'GeometryCollection', 'geometries': [
            {'type': 'Point', 'coordinates': [-97.7, 30.2]},
            _square(-97.0, 30.0)]})
        assert geom.geom_type == 'GeometryCollection'
        assert len(geom.geoms) == 2

    def test_bowtie_is_repaired_without_losing_a_half(self):
        bowtie = {'type': 'Polygon', 'coordinates': [[
            [-98, 30], [-97, 31], [-97, 30], [-98, 31], [-98, 30]]]}
        geom, _w = geo.clean(bowtie)
        assert geom.is_valid
        assert geom.area == pytest.approx(0.5, abs=1e-6)

    def test_large_outline_is_simplified_with_a_warning(self):
        import math
        n = 20000
        ring = [[-97 + 0.5 * math.cos(2 * math.pi * i / n),
                 30 + 0.5 * math.sin(2 * math.pi * i / n)] for i in range(n)]
        ring.append(ring[0])
        geom, warnings = geo.clean({'type': 'Polygon', 'coordinates': [ring]})
        assert 'simplified' in warnings
        assert geo._geom_vertices(geom) <= geo.MAX_VERTICES

    def test_swapped_coordinates_warn(self):
        # Charlotte, NC with latitude and longitude swapped.
        _geom, warnings = geo.clean({'type': 'Point',
                                     'coordinates': [35.2, -80.8]})
        assert 'outside_north_america' in warnings
        with pytest.raises(geo.GeometryError, match='swapped'):
            geo.clean({'type': 'Point', 'coordinates': [30.2, -97.7]})


class TestHostileInput(object):
    """Every one of these must be a GeometryError: never a 500 or a hang."""

    @pytest.mark.parametrize('text', [
        '{"type": "Point", "coordinates": [NaN, 30]}',
        '{"type": "Point", "coordinates": [Infinity, 30]}',
        '{"type": "Point", "coordinates": [-97.7, 30, NaN]}',
        '{"type": "Point", "coordinates": ["-97.7", "30"]}',
        '{"type": "Point", "coordinates": [true, 30]}',
        '{"type": "Topology"}',
        '{"type": "Polygon", "coordinates": [[[0, 0], [1, 1]]]}',
    ])
    def test_bad_values(self, text):
        with pytest.raises(geo.GeometryError):
            geo.clean(text)

    def test_deeply_nested_json(self):
        with pytest.raises(geo.GeometryError):
            geo.clean('[' * 3000 + ']' * 3000)

    def test_deeply_nested_collections(self):
        value = {'type': 'Point', 'coordinates': [-97.7, 30.2]}
        for _ in range(3000):
            value = {'type': 'GeometryCollection', 'geometries': [value]}
        with pytest.raises(geo.GeometryError, match='nested'):
            geo.clean(value)

    def test_over_a_megabyte(self):
        text = json.dumps({'type': 'Point', 'coordinates': [-97.7, 30.2],
                           'pad': 'x' * geo.MAX_BYTES})
        with pytest.raises(geo.GeometryError, match='1 MB'):
            geo.clean(text)

    def test_too_many_features(self):
        point = {'type': 'Feature', 'properties': None, 'geometry': {
            'type': 'Point', 'coordinates': [-97.7, 30.2]}}
        with pytest.raises(geo.GeometryError, match='shapes'):
            geo.clean({'type': 'FeatureCollection',
                       'features': [point] * (geo.MAX_FEATURES + 1)})

    def test_too_many_vertices(self):
        coords = [[-97 + i * 1e-5, 30.0] for i in range(
            geo.HARD_MAX_VERTICES + 1)]
        with pytest.raises(geo.GeometryError, match='points'):
            geo.clean({'type': 'LineString', 'coordinates': coords})

    def test_large_bowtie_is_quick(self):
        """A self-intersecting ring with 20,000 vertices (two crossing
        diagonals of a 1-degree square) is repaired in reasonable time."""
        import time
        n = 10000
        up = [[-98 + i / n, 30 + i / n] for i in range(n)]
        down = [[-97 - i / n, 30 + i / n] for i in range(n)]
        ring = up + [[-97, 30.0]] + down + [[-98, 31.0], up[0]]
        started = time.time()
        geom, _w = geo.clean({'type': 'Polygon', 'coordinates': [ring]})
        assert geom.is_valid and not geom.is_empty
        assert time.time() - started < 10


class TestKml(object):

    KML = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<kml xmlns="http://www.opengis.net/kml/2.2"><Document>'
        '<Placemark><name>SENTINEL lek</name><description>secret'
        '</description><Polygon><outerBoundaryIs><LinearRing><coordinates>'
        '-97.80,30.20,0 -97.70,30.20,0 -97.70,30.30,0 -97.80,30.30,0 '
        '-97.80,30.20,0</coordinates></LinearRing></outerBoundaryIs>'
        '</Polygon></Placemark>'
        '<Placemark><MultiGeometry><Point><coordinates>-97.75,30.25'
        '</coordinates></Point><LineString><coordinates>-97.8,30.2 '
        '-97.7,30.3</coordinates></LineString></MultiGeometry></Placemark>'
        '</Document></kml>')

    def test_kml(self):
        geom, _w = geo.clean(self.KML)
        assert 'SENTINEL' not in json.dumps(geo.to_geojson(geom))
        assert geom.bounds == pytest.approx((-97.8, 30.2, -97.7, 30.3))
        assert geo.generalize(self.KML, 'county') == \
            geo.generalize(AUSTIN, 'county')

    def test_kmz(self):
        import io
        import zipfile
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as zf:
            zf.writestr('files/readme.txt', 'x')
            zf.writestr('doc.kml', self.KML)
        geom, _w = geo.clean(buf.getvalue())
        assert geom.bounds == pytest.approx((-97.8, 30.2, -97.7, 30.3))

    def test_kmz_bomb(self):
        import io
        import zipfile
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as zf:
            zf.writestr('doc.kml', self.KML + ' ' * (
                geo.MAX_KMZ_UNCOMPRESSED + 1))
        assert len(buf.getvalue()) < geo.MAX_BYTES
        with pytest.raises(geo.GeometryError, match='too large'):
            geo.clean(buf.getvalue(), 'kmz')

    @pytest.mark.parametrize('text', [
        '<?xml version="1.0"?><!DOCTYPE kml [<!ENTITY a "aaaa">]>'
        '<kml>&a;</kml>',
        '<kml><Placemark><Point><coordinates>nan,30</coordinates></Point>'
        '</Placemark></kml>',
        '<kml><Placemark><Point><coordinates>abc</coordinates></Point>'
        '</Placemark></kml>',
        '<kml><Document/></kml>',
        '<kml><unclosed>',
        b'PK\x03\x04 not a zip',
    ])
    def test_bad_kml(self, text):
        with pytest.raises(geo.GeometryError):
            geo.clean(text)
