# encoding: utf-8
"""Export -> parse round trip for every ``roundtrip: true`` crosswalk row.

A record serialised with ``dcat_us_3 rewi_dcat`` and parsed back with the
same profiles must give the same value for each field the crosswalk marks
as round-trippable. This is what lets one REWI portal harvest another (or a
test instance harvest production) without losing the REWI fields.
"""
import io

import pytest
from werkzeug.datastructures import FileStorage

from ckanext.rewi_schemas.dcat import crosswalk

from .conftest import BASE_URI, ckan_markers

pytestmark = ckan_markers()

BASE_URI_CATALOG = BASE_URI + '/catalog.ttl'


def normalise(field, value):
    if value in (None, '', []):
        return None
    if field in ('rewi_states', 'rewi_taxa', 'related_datasets'):
        if isinstance(value, str):
            from ckanext.rewi_schemas.dcat.harvest import as_list
            value = as_list(value)
        return sorted(value)
    if field == 'doi':
        return value.lower()
    if field in ('temporal_start', 'temporal_end'):
        return str(value)[:10]
    return value


def field_value(dataset_dict, field):
    from ckanext.rewi_schemas.dcat.profiles import get_value
    return get_value(dataset_dict, field)


def assert_round_trip(original, parsed, fields):
    compared = []
    for field in fields:
        expected = normalise(field, field_value(original, field))
        if expected is None:
            continue
        assert normalise(field, field_value(parsed, field)) == expected, field
        compared.append(field)
    return compared


@pytest.fixture
def full_dataset(make_dataset, make_project):
    from ckan.tests import helpers
    project = make_project()
    pkg = make_dataset(
        tier='meta_only',
        research_project=project['id'],
        rewi_states=['TX', 'NM'],
        rewi_taxa=['Odocoileus virginianus', 'Canis latrans'],
        temporal_start='2021-03-01',
        temporal_end='2022-02-28',
        contact_name='Field Lead',
        contact_email='lead@example.org',
        tags=[{'name': 'camera trap'}],
    )
    return helpers.call_action('package_show', id=pkg['id'])


def test_dataset_round_trip(full_dataset, serialize, parse):
    _graph, text = serialize(full_dataset)
    (parsed,) = parse(text)
    fields = crosswalk.get().roundtrip_fields()
    compared = assert_round_trip(full_dataset, parsed, fields)
    # Every dataset-level round-trip row was exercised.
    assert set(compared) >= {
        'rewi_access_tier', 'rewi_package_type', 'research_project',
        'rewi_states', 'rewi_taxa', 'rewi_package_validation_status',
        'temporal_start', 'temporal_end', 'license_id', 'title', 'notes',
        'contact_name', 'contact_email'}
    # Taxa travel as keywords too, but come back only as rewi_taxa.
    tags = {t['name'] for t in parsed.get('tags', [])}
    assert tags == {'camera trap'}


def test_paper_round_trip(make_dataset, make_paper, serialize, parse):
    from ckan.tests import helpers
    cited = make_dataset()
    paper = make_paper(related_datasets=[cited['id']],
                       rewi_taxa=['Lasiurus cinereus'])
    paper = helpers.call_action('package_show', id=paper['id'])
    _graph, text = serialize(paper)
    (parsed,) = parse(text, dataset_type='paper')
    compared = assert_round_trip(paper, parsed,
                                 crosswalk.get().roundtrip_fields())
    assert {'doi', 'related_datasets', 'rewi_taxa', 'license_id'} <= \
        set(compared)


def test_rows_not_round_tripped_are_documented():
    """A row may opt out of the round trip only with a reason in notes."""
    for row in crosswalk.get().rows:
        if not row.roundtrip:
            assert len(row.notes) > 10, row.rewi_field


class TestHarvestOwnCatalog:
    """Export -> harvest -> diff (architecture.md section 9): the portal's
    /catalog.ttl harvested by the real RDF harvester into another
    organization gives records equal to the originals on every field a
    harvested record keeps, and the crosswalk links each copy back."""

    #: Fields a harvested copy keeps. The tier, package type, validation
    #: status and licence rule are reset by the harvest contract (public,
    #: unvalidated, source licence kept) and are asserted separately.
    KEPT = ('title', 'notes', 'rewi_taxa', 'rewi_states', 'temporal_start',
            'temporal_end', 'contact_name', 'contact_email', 'license_id')

    @pytest.fixture
    def originals(self, make_dataset, sysadmin):
        from ckan.tests import helpers
        first = make_dataset(
            title='Solar fence crossings',
            notes='Camera traps on fence gaps.',
            rewi_taxa=['Antilocapra americana'], rewi_states=['TX'],
            temporal_start='2021-03-01', temporal_end='2022-02-28',
            contact_name='Field Lead', contact_email='lead@example.org')
        second = make_dataset(
            tier='meta_only', title='Bat carcass searches',
            notes='Searches under turbines.',
            rewi_taxa=['Lasiurus cinereus'], rewi_states=['WA', 'OR'])
        # An uploaded file: links on gated tiers are refused in production
        # (rewi_access, E13).
        helpers.call_action(
            'resource_create', context={'user': sysadmin['name']},
            package_id=second['id'], url='carcasses.csv',
            name='Carcasses', format='CSV',
            upload=FileStorage(io.BytesIO(b'turbine,count\nT1,2\n'),
                               'carcasses.csv'))
        return [helpers.call_action('package_show', id=p['id'])
                for p in (first, second)]

    @pytest.fixture
    def copies(self, app, originals, monkeypatch, sysadmin):
        from ckan.tests import factories
        from ckanext.dcat.harvesters import DCATRDFHarvester
        from ckanext.dcat.harvesters.base import DCATHarvester
        from ckanext.harvest.tests.factories import (HarvestJobObj,
                                                     HarvestSourceObj)
        from ckanext.harvest.tests.lib import run_harvest_job
        from ckanext.rewi_schemas.dcat import lineage

        catalog = app.get('/catalog.ttl')
        assert catalog.status_code == 200
        monkeypatch.setattr(
            DCATHarvester, '_get_content_and_type',
            lambda self, url, job, page=1, content_type=None:
            (catalog.body, 'turtle'))
        monkeypatch.setattr(lineage, 'replace_identifiers',
                            lambda pid, rows, schemes=None, engine=None:
                            len(rows))
        harvest_org = factories.Organization()
        source = HarvestSourceObj(url=BASE_URI_CATALOG,
                                  source_type='dcat_rdf',
                                  owner_org=harvest_org['id'])
        results = run_harvest_job(HarvestJobObj(source=source, run=False),
                                  DCATRDFHarvester())
        out = {}
        for guid, result in results.items():
            assert result['state'] == 'COMPLETE', (guid, result['errors'])
            dataset = result['dataset']
            assert dataset['owner_org'] == harvest_org['id']
            out[dataset['title']] = dataset
        return out

    def test_kept_fields_survive(self, originals, copies):
        for original in originals:
            copy = copies[original['title']]
            assert copy['id'] != original['id']
            compared = assert_round_trip(original, copy, self.KEPT)
            assert {'title', 'notes', 'rewi_taxa', 'rewi_states'} <= \
                set(compared)

    def test_copies_follow_the_harvest_contract(self, originals, copies):
        for original in originals:
            copy = copies[original['title']]
            assert copy['rewi_package_type'] == 'unvalidated'
            assert copy['rewi_package_validation_status'] == 'unvalidated'
            assert copy['rewi_access_tier'] == 'public'
            assert copy['rewi_harvest_source'] == BASE_URI_CATALOG
            assert not copy.get('rewi_unvalidated_ack')

    def test_restricted_files_are_not_copied(self, originals, copies):
        """Only metadata travels: the meta-only original's distributions
        point at its request page, never at a file."""
        meta = copies['Bat carcass searches']
        (resource,) = meta['resources']
        assert resource['url'] == '{}/dataset/{}/request-access'.format(
            BASE_URI, originals[1]['id'])
        assert '/download/' not in str(meta['resources'])

    def test_crosswalk_links_copy_and_original(self, originals, copies):
        from ckan.tests import helpers
        for original in originals:
            copy = copies[original['title']]
            result = helpers.call_action('rewi_crosswalk_show',
                                         package_id=copy['id'])
            assert original['id'] in [m['id'] for m in result['matches']]
