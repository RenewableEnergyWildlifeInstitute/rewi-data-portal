# encoding: utf-8
"""The catalog mirror (catalog.*, literature.*, lineage.unvalidated_blob)
against PostGIS, fed with package_show-shaped dicts."""
import json
import uuid

from . import helpers


def _pkg(**kwargs):
    pkg = {
        'id': str(uuid.uuid4()), 'name': 'ds-' + uuid.uuid4().hex[:6],
        'title': 'A dataset', 'type': 'dataset', 'state': 'active',
        'owner_org': str(uuid.uuid4()), 'private': False,
        'rewi_access_tier': 'meta_only', 'rewi_allow_aggregate_use': False,
        'rewi_location_precision': 'county',
        'rewi_package_type': 'camtrap_dp_1_0_2',
        'rewi_package_validation_status': 'success',
        'rewi_facilities': ['sol-tx-0042'],
        'temporal_start': '2024-03-01', 'temporal_end': '2024-04-12',
        'metadata_modified': '2026-10-01T12:00:00',
        # The generalised area covering Tom Green County (and a sliver of
        # nothing else); never the exact one.
        'spatial': json.dumps({'type': 'Polygon', 'coordinates': [[
            [-101.2, 31.1], [-100.2, 31.1], [-100.2, 31.6], [-101.2, 31.6],
            [-101.2, 31.1]]]}),
        'rewi_spatial_exact': json.dumps({'type': 'Point',
                                          'coordinates': [-100.44, 31.45]}),
        'resources': [],
    }
    pkg.update(kwargs)
    return pkg


def _upsert(engine, pkg, resolve=None):
    from ckanext.rewi_schemas.warehouse import catalog
    row = catalog.package_row(pkg, resolve)
    with engine.begin() as conn:
        previous = catalog.upsert_package(conn, row)
    return row, previous


def test_package_row_mirrors_tier_study_and_generalised_area(warehouse,
                                                             boundaries):
    from ckanext.rewi_schemas.warehouse import catalog
    project = str(uuid.uuid4())
    pkg = _pkg(research_project=project)
    row, previous = _upsert(warehouse['loader'], pkg)
    assert previous is None
    assert catalog.aggregates_changed(previous, row)
    stored = helpers.rows(
        warehouse['loader'],
        'SELECT access_tier, allow_aggregate_use, location_precision, '
        'research_project_id::text, study_id::text, package_type, '
        'facility_codes, state_fips, temporal_start::text, '
        'ST_AsText(ST_PointOnSurface(spatial_public)) FROM catalog.package '
        'WHERE id = CAST(:i AS uuid)', i=pkg['id'])[0]
    assert stored[:8] == ('meta_only', False, 'county', project, project,
                          'camtrap_dp_1_0_2', ['SOL-TX-0042'], ['48'])
    assert stored[8] == '2024-03-01'
    # The exact point is not what was stored.
    assert stored[9] != 'POINT(-100.44 31.45)'


def test_study_is_the_dataset_without_a_project(warehouse):
    pkg = _pkg()
    _upsert(warehouse['loader'], pkg)
    assert helpers.scalar(
        warehouse['loader'], 'SELECT study_id::text FROM catalog.package '
        'WHERE id = CAST(:i AS uuid)', i=pkg['id']) == pkg['id']


def test_project_names_are_resolved_to_ids(warehouse):
    project_id = str(uuid.uuid4())
    pkg = _pkg(research_project='my-project')
    _upsert(warehouse['loader'], pkg,
            lambda name: project_id if name == 'my-project' else None)
    assert helpers.scalar(
        warehouse['loader'], 'SELECT research_project_id::text FROM '
        'catalog.package WHERE id = CAST(:i AS uuid)', i=pkg['id']) \
        == project_id


def test_rewi_states_win_over_the_envelope(warehouse, boundaries):
    pkg = _pkg(rewi_states=['WY'])
    _upsert(warehouse['loader'], pkg)
    assert helpers.scalar(
        warehouse['loader'], 'SELECT state_fips FROM catalog.package WHERE '
        'id = CAST(:i AS uuid)', i=pkg['id']) == ['56']


def test_public_data_always_counts_for_aggregates(warehouse):
    from ckanext.rewi_schemas.warehouse import catalog
    pkg = _pkg(rewi_access_tier='public', rewi_allow_aggregate_use=False)
    row, _ = _upsert(warehouse['loader'], pkg)
    assert row['allow_aggregate_use'] is True
    # Client decision 2026-12-14: Restricted Access and Private data are
    # contributed when the owner ticks "Contribute", not otherwise.
    pkg['rewi_access_tier'] = 'meta_only'
    pkg['rewi_allow_aggregate_use'] = 'true'
    row, previous = _upsert(warehouse['loader'], pkg)
    assert previous == ('public', True)
    assert row['allow_aggregate_use'] is True
    assert catalog.aggregates_changed(previous, row)
    pkg['rewi_access_tier'] = 'private'
    row, previous = _upsert(warehouse['loader'], pkg)
    assert previous == ('meta_only', True)
    assert row['allow_aggregate_use'] is True
    assert catalog.aggregates_changed(previous, row)
    row, previous = _upsert(warehouse['loader'], pkg)
    assert not catalog.aggregates_changed(previous, row)
    pkg['rewi_allow_aggregate_use'] = False
    row, previous = _upsert(warehouse['loader'], pkg)
    assert previous == ('private', True)
    assert row['allow_aggregate_use'] is False
    assert catalog.aggregates_changed(previous, row)


def test_facility_registers_always_count(warehouse):
    pkg = _pkg(rewi_access_tier='meta_only', rewi_allow_aggregate_use=False,
               rewi_package_type='rewi_facility_v1')
    row, _ = _upsert(warehouse['loader'], pkg)
    assert row['allow_aggregate_use'] is True


def test_unvalidated_files_are_registered_as_blobs(warehouse):
    from ckanext.rewi_schemas.warehouse import catalog
    fid = helpers.add_facility(warehouse['loader'], 'SOL-TX-0042', -100.44,
                               31.45)
    upload = {'id': str(uuid.uuid4()), 'url_type': 'upload',
              'name': 'report.pdf', 'format': 'PDF', 'size': 1234,
              'last_modified': '2026-10-01T00:00:00',
              'rewi_resource_role': 'blob', 'state': 'active'}
    link = {'id': str(uuid.uuid4()), 'url_type': '', 'name': 'site',
            'format': 'HTML', 'rewi_resource_role': 'blob',
            'state': 'active'}
    pkg = _pkg(rewi_package_type='unvalidated', resources=[upload, link])
    with warehouse['loader'].begin() as conn:
        to_hash = catalog.sync_blobs(conn, pkg)
    assert to_hash == [upload['id']]
    rows = helpers.rows(
        warehouse['loader'], 'SELECT resource_id::text, mimetype, size, '
        'facility_ids::text[] FROM lineage.unvalidated_blob ORDER BY name')
    assert {r[0] for r in rows} == {upload['id'], link['id']}
    assert [r[3] for r in rows] == [[fid], [fid]]

    with warehouse['loader'].begin() as conn:
        catalog.record_blob_hash(conn, upload['id'], 'ab' * 32, 1234)
        # Unchanged file: no new hash needed.
        assert catalog.sync_blobs(conn, pkg) == []
        # Replaced file and a removed link.
        upload['last_modified'] = '2026-10-02T00:00:00'
        pkg['resources'] = [upload]
        assert catalog.sync_blobs(conn, pkg) == [upload['id']]
    assert helpers.rows(warehouse['loader'], 'SELECT resource_id::text, '
                        'sha256 FROM lineage.unvalidated_blob') == [
        (upload['id'], None)]


def test_supplementary_files_of_typed_datasets_are_blobs_too(warehouse):
    from ckanext.rewi_schemas.warehouse import catalog
    data = {'id': str(uuid.uuid4()), 'url_type': 'upload',
            'rewi_resource_role': 'deployments', 'state': 'active'}
    extra = {'id': str(uuid.uuid4()), 'url_type': 'upload',
             'rewi_resource_role': 'supplementary', 'state': 'active'}
    assert [r['resource_id'] for r in catalog.blob_rows(
        _pkg(resources=[data, extra]))] == [extra['id']]


def test_papers_and_projects_are_mirrored_with_links(warehouse):
    from ckanext.rewi_schemas.warehouse import catalog
    fid = helpers.add_facility(warehouse['loader'], 'SOL-TX-0042', -100.44,
                               31.45)
    dataset, project = str(uuid.uuid4()), str(uuid.uuid4())
    paper = {'id': str(uuid.uuid4()), 'name': 'paper-1', 'type': 'paper',
             'title': 'Wildlife at solar', 'doi': '10.1000/xyz',
             'year': '2024', 'open_access': 'true',
             'related_datasets': json.dumps([dataset]),
             'research_projects': [project],
             'rewi_facilities': ['SOL-TX-0042', 'SOL-ZZ-9999'],
             'rewi_taxa': ['Canis latrans']}
    with warehouse['loader'].begin() as conn:
        catalog.upsert_paper(conn, paper)
        catalog.upsert_project(conn, {
            'id': project, 'name': 'proj', 'type': 'project',
            'partner_orgs': json.dumps([str(uuid.uuid4())]),
            'rewi_facilities': ['SOL-TX-0042'], 'start_date': '2024',
            'rewi_access_tier': 'public'})
    assert helpers.rows(warehouse['loader'],
                        'SELECT doi, year, open_access FROM catalog.paper') \
        == [('10.1000/xyz', 2024, True)]
    assert helpers.rows(warehouse['loader'], 'SELECT package_id::text FROM '
                        'literature.paper_dataset') == [(dataset,)]
    assert helpers.rows(warehouse['loader'], 'SELECT project_id::text FROM '
                        'literature.paper_project') == [(project,)]
    assert dict(helpers.rows(
        warehouse['loader'], 'SELECT facility_code, facility_id::text FROM '
        'literature.paper_facility')) == {'SOL-TX-0042': fid,
                                          'SOL-ZZ-9999': None}
    assert helpers.rows(warehouse['loader'], 'SELECT start_date::text FROM '
                        'catalog.project') == [('2024-01-01',)]
    # A facility registered later is linked by code.
    other = helpers.add_facility(warehouse['loader'], 'SOL-ZZ-9999', -100.0,
                                 31.0)
    with warehouse['loader'].begin() as conn:
        catalog.relink_facility_codes(conn, ['SOL-ZZ-9999'])
    assert helpers.scalar(
        warehouse['loader'], "SELECT facility_id::text FROM "
        "literature.paper_facility WHERE facility_code = 'SOL-ZZ-9999'") \
        == other
    with warehouse['loader'].begin() as conn:
        catalog.delete_record(conn, paper['id'])
    assert helpers.scalar(warehouse['loader'], 'SELECT count(*) FROM '
                          'literature.paper_facility') == 0


def test_load_links_record_facilities_and_technology(
        warehouse, registry_types, settings):
    from ckanext.rewi_schemas.warehouse import loader
    request = helpers.make_request(registry_types, 'camtrap_dp_1_0_2')
    helpers.add_facility(warehouse['loader'], 'SOL-TX-0042', -100.44, 31.453)
    _upsert(warehouse['loader'], _pkg(id=request.package.id))
    result = loader.run_load(warehouse['loader'], request, settings)
    assert helpers.rows(
        warehouse['loader'], 'SELECT warehouse_load_id, cardinality('
        'facility_ids), technology FROM catalog.package') == [
            (result.load_id, 1, 'solar_pv')]
