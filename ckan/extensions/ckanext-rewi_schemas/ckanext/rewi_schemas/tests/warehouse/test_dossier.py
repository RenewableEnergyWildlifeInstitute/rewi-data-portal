# encoding: utf-8
"""The canonical R3 query, core.facility_dossier (architecture.md 1.5)."""
import uuid

import sqlalchemy as sa

from . import helpers

CAMTRAP = 'camtrap_dp_1_0_2'
PLOT = 'rewi_observational_1_0_0'


def _load(warehouse, registry_types, settings, type_key, **kwargs):
    from ckanext.rewi_schemas.warehouse import loader
    request = helpers.make_request(registry_types, type_key, **kwargs)
    helpers.mirror_request(warehouse['loader'], request)
    result = loader.run_load(warehouse['loader'], request, settings)
    assert result.status == 'succeeded', result.error
    return request


def _dossier(engine, code):
    from ckanext.rewi_schemas.warehouse import dossier
    with engine.connect() as conn:
        return {c['measure']: c['value'] for c in dossier.counts(conn, code)}


def test_counts_have_no_fan_out_with_two_datasets_on_one_facility(
        warehouse, registry_types, settings):
    """Two camera-trap datasets, the facility register, its operations, a
    REWI Observational survey, a paper and an unvalidated file all on
    SOL-TX-0042: every count must equal its own table's count, not a
    product of joins."""
    _load(warehouse, registry_types, settings, 'rewi_facility_v1')
    first = _load(warehouse, registry_types, settings, CAMTRAP)
    _load(warehouse, registry_types, settings, CAMTRAP)
    _load(warehouse, registry_types, settings, 'rewi_operations_v1')
    # The plot example lies in California; the dataset names the facility.
    _load(warehouse, registry_types, settings, PLOT,
          facility_codes=['SOL-TX-0042'])
    fid = helpers.scalar(warehouse['loader'], "SELECT facility_id::text FROM "
                         "core.facility WHERE facility_code = 'SOL-TX-0042'")
    with warehouse['loader'].begin() as conn:
        paper = str(uuid.uuid4())
        conn.execute(sa.text(
            'INSERT INTO literature.paper_facility (paper_id, facility_code, '
            "facility_id) VALUES (CAST(:p AS uuid), 'SOL-TX-0042', "
            'CAST(:f AS uuid))'), {'p': paper, 'f': fid})
        conn.execute(sa.text(
            'INSERT INTO lineage.unvalidated_blob (resource_id, package_id, '
            'facility_codes, facility_ids) VALUES (gen_random_uuid(), '
            "gen_random_uuid(), ARRAY['SOL-TX-0042'], "
            'ARRAY[CAST(:f AS uuid)])'), {'f': fid})

    counts = _dossier(warehouse['dossier'], 'SOL-TX-0042')
    one_dataset_days = helpers.scalar(
        warehouse['loader'], 'SELECT sum(effort_days) FROM '
        'effort.v_camtrap_effort WHERE package_id = CAST(:p AS uuid)',
        p=first.package.id)
    assert counts['camtrap_observations'] == 12
    assert counts['camtrap_deployment_days'] == round(
        float(2 * one_dataset_days), 2)
    assert counts['gps_fixes'] == 0
    assert counts['characteristic_versions'] == 2
    assert counts['operations_events'] == 2
    assert counts['plot_surveys'] == 1
    # 14 search minutes x 2 observers.
    assert counts['plot_person_hours'] == round(28 / 60, 2)
    assert counts['plot_observations'] == 2
    assert counts['papers'] == 1
    assert counts['unvalidated_blobs'] == 1

    wind = _dossier(warehouse['dossier'], 'wnd-wy-0007')  # case-insensitive
    assert wind['characteristic_versions'] == 1
    assert wind['camtrap_observations'] == 0
    # By id as well as by code.
    assert _dossier(warehouse['dossier'], fid) == counts


def test_unknown_facility_has_no_dossier(warehouse):
    from ckanext.rewi_schemas.warehouse import dossier
    with warehouse['dossier'].connect() as conn:
        assert dossier.counts(conn, 'NOPE-0000') is None


def test_detail_rows_per_domain(warehouse, registry_types, settings):
    from ckanext.rewi_schemas.warehouse import dossier
    _load(warehouse, registry_types, settings, 'rewi_facility_v1')
    _load(warehouse, registry_types, settings, CAMTRAP)
    _load(warehouse, registry_types, settings, 'rewi_movement_v1')
    with warehouse['dossier'].connect() as conn:
        facility = dossier.detail(conn, 'SOL-TX-0042', 'facility')
        assert facility[0]['facility_code'] == 'SOL-TX-0042'
        assert facility[0]['has_footprint'] is True
        assert 'geom' not in facility[0]
        observations = dossier.detail(conn, 'SOL-TX-0042',
                                      'camtrap_observations', limit=4)
        assert len(observations) == 4
        deployments = dossier.detail(conn, 'SOL-TX-0042',
                                     'camtrap_deployments')
        assert {d['deployment_id'] for d in deployments} == {
            'dep-inside-01', 'dep-control-01'}
        assert all(d['effort_days'] > 0 for d in deployments)
        fixes = dossier.detail(conn, 'WND-WY-0007', 'gps_fixes')
        assert len(fixes) == 5
        units = dossier.detail(conn, 'SOL-TX-0042', 'infrastructure_units')
        assert {u['unit_id'] for u in units} == {'SOL-TX-0042-B01',
                                                 'SOL-TX-0042-B02'}


def test_plot_detail_rows(warehouse, registry_types, settings):
    from ckanext.rewi_schemas.warehouse import dossier
    _load(warehouse, registry_types, settings, 'rewi_facility_v1')
    _load(warehouse, registry_types, settings, PLOT,
          facility_codes=['SOL-TX-0042'])
    with warehouse['dossier'].connect() as conn:
        surveys = dossier.detail(conn, 'SOL-TX-0042', 'plot_surveys')
        assert [(s['survey_id'], float(s['person_minutes']),
                 float(s['length_searched_m'])) for s in surveys] == [
            ('SURV-001', 28.0, 250.0)]
        observations = dossier.detail(conn, 'SOL-TX-0042',
                                      'plot_observations')
        assert {o['observation_id'] for o in observations} == {
            'OBS-0001', 'OBS-0002'}
        locations = dossier.detail(conn, 'SOL-TX-0042', 'sampling_locations')
        assert [loc['sampling_location_id'] for loc in locations] == ['LOC-T01']
        for row in surveys + observations + locations:
            assert 'geom' not in row and 'resource_id' not in row
            assert 'eia_plant_code' not in row


def test_dossier_role_cannot_read_rows_directly(warehouse):
    import pytest
    with pytest.raises(sa.exc.ProgrammingError):
        helpers.scalar(warehouse['dossier'],
                       'SELECT count(*) FROM camtrap.observation')
