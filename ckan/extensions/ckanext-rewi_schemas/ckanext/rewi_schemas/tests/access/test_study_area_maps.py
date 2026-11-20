# encoding: utf-8
"""The page maps' layers (access/study_area.py dataset_map, project_map).

They only ever see package dicts already redacted for the viewer; these
tests pin what they do with them: the exact layer only when the dict has
``rewi_spatial_exact``, PRIVATE datasets never drawn, PUBLIC exact shapes
generalised next to restricted datasets, and nothing but plain JSON text.
"""
import json

import pytest

pytest.importorskip('ckan')

from ckanext.rewi_schemas.access import study_area  # noqa: E402

POINT = {'type': 'Point', 'coordinates': [-97.7431, 30.2672]}
SQUARE = {'type': 'Polygon', 'coordinates': [[
    [-97.8, 30.2], [-97.7, 30.2], [-97.7, 30.3], [-97.8, 30.3],
    [-97.8, 30.2]]]}
BOX = {'type': 'Polygon', 'coordinates': [[
    [-98.2, 30.0], [-97.3, 30.0], [-97.3, 30.6], [-98.2, 30.6],
    [-98.2, 30.0]]]}


def _ds(name, tier, spatial, exact=None, precision='county'):
    pkg = {'name': name, 'title': '<script>x</script>' + name,
           'rewi_access_tier': tier, 'spatial': json.dumps(spatial),
           'rewi_location_precision': precision,
           'rewi_spatial_places': 'Travis County, TX'}
    if exact is not None:
        pkg['rewi_spatial_exact'] = json.dumps(exact)
    return pkg


def _layers(result):
    return json.loads(result['layers'])


class TestDatasetMap(object):

    def test_no_area_no_map(self):
        assert study_area.dataset_map({'name': 'x'}) is None

    def test_outsider_sees_only_the_box(self):
        result = study_area.dataset_map(_ds('a', 'meta_only', BOX))
        assert [l['kind'] for l in _layers(result)] == ['generalised']
        assert not result['sees_exact']
        assert '30.2672' not in result['layers']

    def test_member_or_grantee_sees_the_exact_layer(self):
        result = study_area.dataset_map(_ds('a', 'meta_only', BOX, POINT))
        assert [l['kind'] for l in _layers(result)] == ['generalised',
                                                        'exact']
        assert result['sees_exact']

    def test_public_exact_is_one_layer(self):
        result = study_area.dataset_map(
            _ds('a', 'public', SQUARE, precision='exact'))
        assert [l['kind'] for l in _layers(result)] == ['public']
        assert result['caption'] == 'exact'

    def test_json_is_plain_text(self):
        result = study_area.dataset_map(_ds('a', 'meta_only', BOX))
        assert type(result['layers']) is str
        assert type(result['legend']) is str


class TestProjectMap(object):

    def test_private_datasets_are_counted_not_drawn(self):
        result = study_area.project_map({}, [
            _ds('p', 'private', BOX, POINT),
            _ds('m', 'meta_only', BOX)])
        assert result['hidden_private'] == 1
        assert [r['name'] for r in result['rows']] == ['m']
        assert '30.2672' not in result['layers']

    def test_viewer_specific_exact(self):
        result = study_area.project_map({}, [
            _ds('granted', 'meta_only', BOX, SQUARE),
            _ds('other', 'meta_only', BOX)])
        shown = {r['name']: r['shown'] for r in result['rows']}
        assert shown == {'granted': 'exact shape', 'other': 'county level'}

    def test_public_exact_next_to_restricted_is_generalised(self):
        """Security review H4: an exact public shape must not pin down a
        restricted dataset's sites for viewers without access."""
        public = _ds('veg', 'public', SQUARE, precision='exact')
        result = study_area.project_map({}, [
            public, _ds('lek', 'meta_only', BOX)])
        layers = {l['title']: l for l in _layers(result)}
        assert layers['<script>x</script>veg']['geojson'] != SQUARE
        assert json.dumps(SQUARE['coordinates']) not in result['layers']
        alone = study_area.project_map({}, [public])
        assert _layers(alone)[0]['geojson'] == SQUARE

    def test_project_area_and_facilities(self):
        facilities = {'type': 'FeatureCollection', 'features': [{
            'type': 'Feature', 'geometry': POINT,
            'properties': {'code': 'SOL-TX-1', 'name': 'Sun'}}]}
        result = study_area.project_map(
            {'spatial': json.dumps(BOX)}, [], facilities)
        kinds = [l['kind'] for l in _layers(result)]
        assert kinds == ['project', 'facility']
        assert [r['kind'] for r in json.loads(result['legend'])] == \
            ['project', 'facility']

    def test_nothing_to_draw(self):
        assert study_area.project_map({}, []) is None

    def test_feature_cap(self, monkeypatch):
        monkeypatch.setattr(study_area, 'MAX_PROJECT_FEATURES', 2)
        result = study_area.project_map({}, [
            _ds(str(i), 'meta_only', BOX) for i in range(5)])
        assert len(_layers(result)) == 2
        assert result['not_drawn'] == 3
        assert len(result['rows']) == 5
