# encoding: utf-8
"""REWI Observational packages in the Warehouse (renewable_wildlife_obs.*): search
effort, EIA facility links, taxa and access (architecture.md 1.3-1.6),
against a real PostGIS database but without CKAN."""
import pytest
import sqlalchemy as sa

from . import helpers

PLOT = 'rewi_observational_1_0_0'
#: The example's only location, LOC-T01, and its site SITE-A.
LOCATION = (-115.0040, 35.0021)


def _load(warehouse, request, settings, fetch=None):
    from ckanext.rewi_schemas.warehouse import loader
    helpers.mirror_request(warehouse['loader'], request)
    result = loader.run_load(warehouse['loader'], request, settings, fetch)
    assert result.status == 'succeeded', result.error
    return result


def _request(registry_types, tmp_path, changes=None, **kwargs):
    """The example package, with ``changes`` (role -> row function)."""
    paths = {role: helpers.variant(tmp_path, PLOT, role, change)
             for role, change in (changes or {}).items()}
    return helpers.make_request(registry_types, PLOT, paths=paths, **kwargs)


def _eia(code, site='SITE-A'):
    def change(rows):
        for row in rows:
            if row['siteID'] == site:
                row.update(eiaStatus='assigned', eiaPlantCode=str(code))
        return rows
    return change


def _add_alias(engine, facility_id, alias):
    with engine.begin() as conn:
        conn.execute(sa.text(
            'INSERT INTO core.facility_alias (facility_id, alias) VALUES '
            '(CAST(:f AS uuid), :a)'), {'f': facility_id, 'a': alias})


def _row(engine, sql, **params):
    with engine.connect() as conn:
        row = conn.execute(sa.text(sql), params).mappings().first()
    return dict(row) if row else None


def _matches(engine, package_id):
    """facility_match of every plot table's rows, by table."""
    return {table: {r[0] for r in helpers.rows(
        engine, 'SELECT facility_match FROM renewable_wildlife_obs.{} WHERE package_id = '
        'CAST(:p AS uuid)'.format(table), p=package_id)}
        for table in ('site', 'sampling_location', 'survey', 'observation')}


# -- the example ---------------------------------------------------------------

def test_example_loads_into_the_plot_schema(warehouse, registry_types,
                                            settings, tmp_path):
    request = helpers.make_request(registry_types, PLOT)
    result = _load(warehouse, request, settings)
    assert result.row_counts == {
        'renewable_wildlife_obs.site': 1, 'core.site': 1, 'renewable_wildlife_obs.sampling_location': 1,
        'renewable_wildlife_obs.sampling_location_habitat': 0, 'renewable_wildlife_obs.sampling_location_management': 0,
        'renewable_wildlife_obs.sampling_location_group': 0, 'renewable_wildlife_obs.taxon': 1, 'renewable_wildlife_obs.survey': 1, 'renewable_wildlife_obs.survey_covariate': 2,
        'renewable_wildlife_obs.observation': 2}
    assert result.warnings == []
    # No facility anywhere near: every location goes to the review queue.
    assert result.facility_matches == {'sampling_locations': {
        'explicit': 0, 'alias': 0, 'spatial': 0, 'none': 1}}
    assert helpers.rows(
        warehouse['loader'], 'SELECT value, n_rows FROM '
        'lineage.unresolved_facility') == [('LOC-T01 (35.00210, -115.00400)',
                                            1)]
    # Lineage on every row; the location became the cross-domain site.
    loader = warehouse['loader']
    for table in ('site', 'sampling_location', 'taxon', 'survey', 'survey_covariate',
                  'observation'):
        assert helpers.rows(
            loader, 'SELECT DISTINCT load_id, owner_org_id::text FROM '
            'renewable_wildlife_obs.{}'.format(table)) == [(result.load_id,
                                          request.package.owner_org_id)]
    site = _row(loader, 'SELECT * FROM core.site')
    assert (site['site_key'], site['site_role']) == ('LOC-T01', 'inside')
    location = _row(loader, 'SELECT * FROM renewable_wildlife_obs.sampling_location')
    assert location['core_site_id'] == site['site_id']
    assert (location['site_id'], location['facility_element'],
            location['length_m']) == ('SITE-A', 'pvArray', 250)
    observations = helpers.rows(
        loader, 'SELECT observation_id, opportunistic, survey_id, '
        "to_char(event_start AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI') "
        'FROM renewable_wildlife_obs.observation ORDER BY 1')
    assert observations == [
        ('OBS-0001', False, 'SURV-001', '2023-03-02 15:30'),
        ('OBS-0002', False, 'SURV-001', '2023-03-02 15:30')]


def test_reloading_replaces_and_retract_removes_the_slice(
        warehouse, registry_types, settings, tmp_path):
    from ckanext.rewi_schemas.warehouse import loader
    first = helpers.make_request(registry_types, PLOT)
    _load(warehouse, first, settings)
    second = _request(registry_types, tmp_path,
                      {'observations': lambda rows: rows[:1]},
                      package_id=first.package.id, fingerprint='e' * 40)
    result = _load(warehouse, second, settings)
    engine = warehouse['loader']
    assert helpers.rows(engine, 'SELECT DISTINCT load_id FROM '
                        'renewable_wildlife_obs.observation') == [(result.load_id,)]
    assert helpers.scalar(engine, 'SELECT count(*) FROM renewable_wildlife_obs.survey') == 1
    assert helpers.scalar(engine, 'SELECT count(*) FROM core.site') == 1

    deleted = loader.retract(engine, first.package.id,
                             registry_types.get_type(PLOT))
    assert deleted['renewable_wildlife_obs.observation'] == 1
    assert deleted['renewable_wildlife_obs.survey'] == 1
    for table in ('renewable_wildlife_obs.site', 'renewable_wildlife_obs.sampling_location', 'renewable_wildlife_obs.sampling_location_habitat',
                  'renewable_wildlife_obs.sampling_location_management', 'renewable_wildlife_obs.sampling_location_group',
                  'renewable_wildlife_obs.taxon', 'renewable_wildlife_obs.survey', 'renewable_wildlife_obs.survey_covariate',
                  'renewable_wildlife_obs.observation', 'core.site'):
        assert helpers.scalar(engine, 'SELECT count(*) FROM ' + table) == 0


# -- location detail, ;-lists and covariate instruments ------------------------

def _append(*new_rows):
    def change(rows):
        return list(rows) + [dict(r) for r in new_rows]
    return change


def _set(column, value):
    def change(rows):
        for row in rows:
            row[column] = value
        return rows
    return change


def test_location_detail_lists_and_instruments_load(warehouse, registry_types,
                                                     settings, tmp_path):
    changes = {
        'sampling_location_habitats': _append(
            {'samplingLocationID': 'LOC-T01', 'habitatClass': 'panelRows',
             'rank': '1', 'percentCover': '60'},
            {'samplingLocationID': 'LOC-T01', 'habitatClass': 'desert',
             'rank': '2', 'percentCover': '40'}),
        'sampling_location_management': _append(
            {'samplingLocationID': 'LOC-T01', 'validFrom': '2022-01-01',
             'validTo': '2022-12-31', 'managementMethods': 'none',
             'mowingsPerYear': '', 'seedMixType': 'notSeeded'},
            {'samplingLocationID': 'LOC-T01', 'validFrom': '2023-01-01',
             'validTo': '', 'managementMethods': 'prescribedFire;mown',
             'mowingsPerYear': '0.5', 'seedMixType': 'native'}),
        'sampling_location_groups': _append(
            {'samplingLocationID': 'LOC-T01', 'groupType': 'block',
             'groupID': 'BLOCK-1'}),
        'survey_covariates': _append(
            {'surveyID': 'SURV-001',
             'variable': 'globeTemperatureBetweenRows',
             'statistic': 'instantaneous', 'value': '71.5', 'unit': 'degC',
             'source': 'inSituMeasurement', 'instrument': 'Kestrel 5400'}),
        'observations': _set('behavior', 'flying;basking'),
    }
    result = _load(warehouse, _request(registry_types, tmp_path, changes),
                   settings)
    assert result.warnings == []
    assert (result.row_counts['renewable_wildlife_obs.sampling_location_habitat'],
            result.row_counts['renewable_wildlife_obs.sampling_location_management'],
            result.row_counts['renewable_wildlife_obs.sampling_location_group'],
            result.row_counts['renewable_wildlife_obs.survey_covariate']) == (2, 2, 1, 3)
    engine = warehouse['loader']
    sampling_location_pk = helpers.scalar(engine, 'SELECT sampling_location_pk FROM '
                                 'renewable_wildlife_obs.sampling_location')
    assert helpers.rows(
        engine, 'SELECT habitat_class, rank, percent_cover, sampling_location_pk '
        'FROM renewable_wildlife_obs.sampling_location_habitat ORDER BY rank') == [
            ('panelRows', 1, 60, sampling_location_pk), ('desert', 2, 40, sampling_location_pk)]
    assert helpers.rows(
        engine, "SELECT to_char(valid_from, 'YYYY-MM-DD'), "
        "to_char(valid_to, 'YYYY-MM-DD'), management_methods, "
        'mowings_per_year, seed_mix_type FROM renewable_wildlife_obs.sampling_location_management '
        'ORDER BY valid_from') == [
            ('2022-01-01', '2022-12-31', ['none'], None, 'notSeeded'),
            ('2023-01-01', None, ['prescribedFire', 'mown'], 0.5, 'native')]
    assert helpers.rows(engine, 'SELECT group_type, group_id FROM '
                        'renewable_wildlife_obs.sampling_location_group') == [('block', 'BLOCK-1')]
    assert helpers.rows(
        engine, 'SELECT variable, value, instrument FROM '
        "renewable_wildlife_obs.survey_covariate WHERE variable LIKE 'globe%'") == [
            ('globeTemperatureBetweenRows', 71.5, 'Kestrel 5400')]
    assert helpers.rows(engine, 'SELECT DISTINCT behavior FROM '
                        'renewable_wildlife_obs.observation') == [(['flying', 'basking'],)]


# -- search effort -------------------------------------------------------------

def _surveys(rows):
    """Four surveys of LOC-T01, one per effort rule (the example's is the
    first)."""
    base = rows[0]
    rows.append(dict(base, surveyID='SURV-002',
                     eventStart='2023-03-09T07:30:00-08:00',
                     eventEnd='2023-03-09T08:10:00-08:00',
                     searchDuration_min='', observerCount='',
                     secondaryObserverIDs='TECH-02; TECH-03;',
                     proportionSearched='0.5'))
    rows.append(dict(base, surveyID='SURV-003',
                     eventStart='2023-03-16T07:30:00-08:00',
                     eventEnd='2023-03-16T08:00:00-08:00',
                     searchDuration_min='20', observerCount='',
                     secondaryObserverIDs='', proportionSearched='',
                     searchedArea_m2='1200'))
    rows.append(dict(base, surveyID='SURV-004',
                     eventStart='2023-03-23T07:30:00-08:00',
                     eventEnd='2023-03-23T07:35:00-08:00',
                     surveyStatus='aborted', detectionsRecorded='false'))
    return rows


def test_search_effort_is_derived_per_survey(warehouse, registry_types,
                                             settings, tmp_path):
    request = _request(registry_types, tmp_path, {'surveys': _surveys})
    _load(warehouse, request, settings)
    engine = warehouse['loader']
    rows = {r[0]: tuple(None if v is None else float(v) if not
                        isinstance(v, str) else v for v in r[1:])
            for r in helpers.rows(
                engine, 'SELECT survey_id, search_minutes, '
                'search_minutes_source, observers, observers_source, '
                'person_minutes, length_searched_m, area_searched_m2, '
                'area_source FROM renewable_wildlife_obs.survey')}
    # Reported 14 min x 2 observers over the whole 250 m transect.
    assert rows['SURV-001'] == (14.0, 'reported', 2.0, 'reported', 28.0,
                                250.0, None, None)
    # Blank time and people: 40 min event span, 1 + two observer codes
    # (the empty code after the last ';' does not count), half the length.
    assert rows['SURV-002'] == (40.0, 'event_span', 3.0, 'observer_ids',
                                120.0, 125.0, None, None)
    # A variable-area plot: the searched area as reported.
    assert rows['SURV-003'] == (20.0, 'reported', 1.0, 'observer_ids', 20.0,
                                None, 1200.0, 'reported')
    # Aborted surveys are kept but carry no effort.
    assert helpers.rows(
        engine, 'SELECT method, effort_unit, source_key, effort_value FROM '
        "effort.v_all_effort WHERE method = 'plot_survey' ORDER BY 4") == [
        ('plot_survey', 'person_minutes', str(sk), pm) for sk, pm in
        helpers.rows(engine, "SELECT survey_pk, person_minutes FROM "
                     "renewable_wildlife_obs.survey WHERE survey_status <> 'aborted' "
                     'ORDER BY 2')]
    assert helpers.scalar(engine, 'SELECT count(*) FROM effort.v_plot_effort'
                          ) == 3
    assert helpers.scalar(engine, 'SELECT count(*) FROM effort.v_all_effort'
                          ) == 3


def test_design_area_drives_the_area_searched(warehouse, registry_types,
                                              settings, tmp_path):
    """designArea_m2 wins; else length x width; else the circle (all from
    sampling_location_dimensions)."""
    def locations(rows):
        rows.append(dict(rows[0], samplingLocationID='LOC-P01'))
        rows.append(dict(rows[0], samplingLocationID='LOC-C01'))
        return rows

    def dimensions(rows):
        base = rows[0]
        rows[0] = dict(base, designArea_m2='5000')
        rows.append(dict(base, samplingLocationID='LOC-P01', length_m='40',
                         width_m='25', truncationDistance_m='',
                         designArea_m2=''))
        rows.append(dict(base, samplingLocationID='LOC-C01', length_m='',
                         radius_m='10', truncationDistance_m='',
                         designArea_m2=''))
        return rows

    def surveys(rows):
        base = dict(rows[0], proportionSearched='0.5')
        return [dict(base, surveyID='S-' + loc, samplingLocationID=loc)
                for loc in ('LOC-T01', 'LOC-P01', 'LOC-C01')]

    def observations(rows):
        return [dict(row, surveyID='S-LOC-T01') for row in rows]

    def covariates(rows):
        return [dict(row, surveyID='S-LOC-T01') for row in rows]

    request = _request(registry_types, tmp_path, {
        'sampling_locations': locations, 'sampling_location_dimensions': dimensions,
        'surveys': surveys, 'observations': observations,
        'survey_covariates': covariates})
    _load(warehouse, request, settings)
    areas = dict(helpers.rows(
        warehouse['loader'], 'SELECT sampling_location_id, area_searched_m2 FROM '
        'renewable_wildlife_obs.survey'))
    assert float(areas['LOC-T01']) == 2500.0
    assert float(areas['LOC-P01']) == 500.0
    assert float(areas['LOC-C01']) == pytest.approx(157.08, abs=0.01)


def test_location_facility_tables_fold_into_the_location(
        warehouse, registry_types, settings, tmp_path):
    """sampling_location_facilities and sampling_location_solar_arrays add to the location's
    row; a location without dimensions keeps blank ones."""
    def locations(rows):
        rows.append(dict(rows[0], samplingLocationID='LOC-P02'))
        return rows

    changes = {
        'sampling_locations': locations,
        'sampling_location_facilities': _append(
            {'samplingLocationID': 'LOC-T01', 'plantingContext': 'restorationArea',
             'graded': 'true'}),
        'sampling_location_solar_arrays': _append(
            {'samplingLocationID': 'LOC-T01', 'trackingType': 'singleAxisTracking',
             'panelDensity': '0.4'}),
    }
    result = _load(warehouse, _request(registry_types, tmp_path, changes),
                   settings)
    assert result.warnings == []
    assert helpers.rows(
        warehouse['loader'], 'SELECT sampling_location_id, length_m, planting_context, '
        'graded, tracking_type, panel_density FROM renewable_wildlife_obs.sampling_location '
        'ORDER BY 1') == [
            ('LOC-P02', None, None, None, None, None),
            ('LOC-T01', 250, 'restorationArea', True, 'singleAxisTracking', 0.4)]


def test_tables_without_a_warehouse_table_are_reported_not_loaded(
        warehouse, registry_types, settings, tmp_path):
    changes = {
        'turbines': _append(
            {'turbineID': 'T-1', 'siteID': 'SITE-A', 'latitude': '35.0',
             'longitude': '-115.0'}),
        'sampling_location_turbines': _append(
            {'samplingLocationID': 'LOC-T01', 'turbineID': 'T-1',
             'distanceToTurbine_m': '40'}),
    }
    result = _load(warehouse, _request(registry_types, tmp_path, changes),
                   settings)
    assert sorted(w.split(':')[0] for w in result.warnings) == [
        'sampling_location_turbines', 'turbines']
    assert all('not loaded' in w for w in result.warnings)


# -- facilities ----------------------------------------------------------------

def test_site_eia_plant_code_links_every_location_by_alias(
        warehouse, registry_types, settings, tmp_path):
    """site_facilities.eiaPlantCode -> EIA-<n> -> the facility holding that
    alias, however far away it is (architecture.md 1.6)."""
    fid = helpers.add_facility(warehouse['loader'], 'SOL-CA-E65511',
                               -117.648, 35.051)
    _add_alias(warehouse['loader'], fid, 'EIA-65511')
    request = _request(registry_types, tmp_path,
                       {'site_facilities': _eia(65511)})
    result = _load(warehouse, request, settings)
    assert result.facility_matches['sampling_locations']['alias'] == 1
    engine = warehouse['loader']
    assert _matches(engine, request.package.id) == {
        'site': {'alias'}, 'sampling_location': {'alias'}, 'survey': {'alias'},
        'observation': {'alias'}}
    assert helpers.rows(engine, 'SELECT DISTINCT facility_id::text FROM '
                        'renewable_wildlife_obs.survey') == [(fid,)]
    assert helpers.scalar(engine, 'SELECT eia_plant_code FROM renewable_wildlife_obs.site'
                          ) == 65511
    assert helpers.scalar(engine, 'SELECT facility_id::text FROM core.site'
                          ) == fid
    # The facility's survey effort, by facility.
    assert helpers.rows(engine, 'SELECT facility_id::text, sum(effort_value)'
                        ' FROM effort.v_all_effort GROUP BY 1') == [(fid, 28)]
    # The load never registers or changes facilities and aliases.
    assert helpers.scalar(engine, 'SELECT count(*) FROM core.facility') == 1
    assert helpers.rows(engine, 'SELECT alias, source_package_id FROM '
                        'core.facility_alias') == [('EIA-65511', None)]
    assert helpers.scalar(engine, 'SELECT count(*) FROM '
                          'lineage.unresolved_facility') == 0


def test_unknown_eia_code_falls_back_to_the_location_point(
        warehouse, registry_types, settings, tmp_path):
    near = helpers.add_facility(warehouse['loader'], 'SOL-CA-0900',
                                LOCATION[0] + 0.005, LOCATION[1])
    request = _request(registry_types, tmp_path,
                       {'site_facilities': _eia(99999)})
    result = _load(warehouse, request, settings)
    assert result.facility_matches['sampling_locations']['spatial'] == 1
    assert _matches(warehouse['loader'], request.package.id)['survey'] == {
        'spatial'}
    assert helpers.scalar(warehouse['loader'], 'SELECT facility_id::text '
                          'FROM renewable_wildlife_obs.sampling_location') == near


def test_unknown_eia_code_is_queued_for_review(warehouse, registry_types,
                                               settings, tmp_path):
    request = _request(registry_types, tmp_path,
                       {'site_facilities': _eia(99999)})
    _load(warehouse, request, settings)
    assert helpers.rows(warehouse['loader'], 'SELECT role, value, n_rows FROM'
                        ' lineage.unresolved_facility') == [
        ('sampling_locations', 'EIA-99999', 1)]
    assert _matches(warehouse['loader'], request.package.id)['site'] == {
        'none'}


def test_dataset_facilities_link_when_the_data_names_none(
        warehouse, registry_types, settings):
    fid = helpers.add_facility(warehouse['loader'], 'SOL-CA-0103',
                               -117.648, 35.051, confidential=True)
    request = helpers.make_request(registry_types, PLOT,
                                   facility_codes=['SOL-CA-0103'])
    _load(warehouse, request, settings)
    assert helpers.rows(warehouse['loader'], 'SELECT DISTINCT facility_id::'
                        'text, facility_match FROM renewable_wildlife_obs.observation') == [
        (fid, 'alias')]


def test_site_roles_and_opportunistic_sightings(warehouse, registry_types,
                                                settings, tmp_path):
    """A reference site's locations are reference sites; a location marked
    notOnFacility at a facility site is a control. Sightings take their
    location's facility, else their site's."""
    fid = helpers.add_facility(warehouse['loader'], 'SOL-CA-0901',
                               LOCATION[0], LOCATION[1])

    def sites(rows):
        rows.append(dict(rows[0], siteID='SITE-R', siteType='pasture',
                         latitude='35.5', longitude='-115.5'))
        return rows

    def locations(rows):
        rows.append(dict(rows[0], samplingLocationID='LOC-C02',
                         facilityElement='notOnFacility',
                         latitude='35.0031', longitude='-115.0050'))
        rows.append(dict(rows[0], samplingLocationID='LOC-R01', siteID='SITE-R',
                         latitude='35.5', longitude='-115.5'))
        return rows

    def sightings(rows):
        common = {'eventDate': '2023-03-02T09:00:00-08:00',
                  'scientificName': 'Gopherus agassizii',
                  'observationType': 'individual', 'quantity': '1',
                  'quantityType': 'individuals', 'lifeStage': '', 'sex': '',
                  'coordinateUncertainty_m': '', 'opportunisticComments': ''}
        return [
            dict(common, opportunisticID='OPP-1', siteID='SITE-A',
                 samplingLocationID='LOC-R01', latitude='', longitude='',
                 observerID='TECH-01'),
            dict(common, opportunisticID='OPP-2', siteID='SITE-A',
                 samplingLocationID='', latitude='35.0100', longitude='-115.0100',
                 observerID=''),
            dict(common, opportunisticID='OPP-3', siteID='SITE-R',
                 samplingLocationID='', latitude='', longitude='', observerID='')]

    request = _request(registry_types, tmp_path, {
        'sites': sites, 'sampling_locations': locations,
        'opportunistic_observations': sightings})
    result = _load(warehouse, request, settings)
    assert result.row_counts['renewable_wildlife_obs.observation'] == 5
    engine = warehouse['loader']
    assert dict(helpers.rows(engine, 'SELECT site_key, site_role FROM '
                             'core.site')) == {
        'LOC-T01': 'inside', 'LOC-C02': 'control', 'LOC-R01': 'reference'}
    # LOC-R01 is 60 km away: not linked; SITE-R has no linked location.
    rows = {r[0]: r[1:] for r in helpers.rows(
        engine, 'SELECT observation_id, opportunistic, survey_pk IS NULL, '
        'facility_id::text, facility_match, geom IS NOT NULL FROM '
        'renewable_wildlife_obs.observation')}
    assert rows['OPP-1'] == (True, True, None, 'none', False)
    assert rows['OPP-2'] == (True, True, fid, 'spatial', True)
    assert rows['OPP-3'] == (True, True, None, 'none', False)
    assert rows['OBS-0001'][:2] == (False, False)
    assert dict(helpers.rows(engine, 'SELECT site_id, facility_match FROM '
                             'renewable_wildlife_obs.site')) == {'SITE-A': 'spatial',
                                               'SITE-R': 'none'}


# -- taxa ----------------------------------------------------------------------

def test_taxa_link_to_the_gbif_backbone(warehouse, registry_types, settings,
                                        tmp_path):
    asked = []

    def fetch(name):
        asked.append(name)
        if name == 'Gopherus agassizii':
            return {'usageKey': 2442193, 'canonicalName': 'Gopherus '
                    'agassizii', 'rank': 'SPECIES', 'matchType': 'EXACT',
                    'confidence': 99, 'status': 'ACCEPTED',
                    'kingdom': 'Animalia', 'class': 'Testudines'}
        return {'matchType': 'NONE'}

    # A name only an opportunistic sighting uses, already in the cache.
    engine = warehouse['loader']
    with engine.begin() as conn:
        raven = conn.execute(sa.text(
            "INSERT INTO core.taxon (scientific_name, rank, gbif_key) VALUES "
            "('Corvus corax', 'species', 2482513) RETURNING taxon_id"
        )).scalar()
        conn.execute(sa.text(
            "INSERT INTO core.taxon_match (verbatim_name, taxon_id, "
            "match_type) VALUES ('Corvus corax', :t, 'EXACT')"), {'t': raven})

    def taxa_rows(rows):
        rows.append(dict(rows[0], scientificName='Corvus corax',
                         taxonRank='species', **{'class': 'Aves'},
                         order='Passeriformes', family='Corvidae',
                         genus='Corvus', vernacularName_eng='Common raven',
                         incidental='true'))
        return rows

    def sightings(rows):
        return [{'opportunisticID': 'OPP-1', 'siteID': 'SITE-A',
                 'samplingLocationID': 'LOC-T01',
                 'eventDate': '2023-03-02T09:00:00-08:00', 'latitude': '',
                 'longitude': '', 'coordinateUncertainty_m': '',
                 'scientificName': 'Corvus  corax',
                 'observationType': 'individual', 'quantity': '2',
                 'quantityType': 'individuals', 'lifeStage': '', 'sex': '',
                 'observerID': '', 'opportunisticComments': ''}]

    request = _request(registry_types, tmp_path, {
        'taxa': taxa_rows, 'opportunistic_observations': sightings})
    _load(warehouse, request, settings, fetch)
    assert asked == ['Gopherus agassizii']
    tortoise = helpers.scalar(engine, 'SELECT taxon_id FROM core.taxon WHERE '
                              'gbif_key = 2442193')
    assert dict(helpers.rows(engine, 'SELECT observation_id, taxon_id FROM '
                             'renewable_wildlife_obs.observation')) == {
        'OBS-0001': tortoise, 'OBS-0002': tortoise, 'OPP-1': raven}
    assert dict(helpers.rows(engine, 'SELECT scientific_name, taxon_id FROM '
                             'renewable_wildlife_obs.taxon')) == {
        'Gopherus agassizii': tortoise, 'Corvus corax': raven}
    assert helpers.scalar(engine, "SELECT incidental FROM renewable_wildlife_obs.taxon WHERE "
                          "scientific_name = 'Corvus corax'") is True


# -- access --------------------------------------------------------------------

def test_web_and_app_roles_cannot_read_plot_rows(warehouse, registry_types,
                                                 settings, tmp_path):
    """Exact REWI Observational coordinates and EIA plant codes stay in renewable_wildlife_obs.*, which
    only the loader and analysts read (architecture.md 1.4); the dossier
    leaves renewable_wildlife_obs.site out."""
    fid = helpers.add_facility(warehouse['loader'], 'SOL-CA-E65511',
                               -117.648, 35.051)
    _add_alias(warehouse['loader'], fid, 'EIA-65511')
    request = _request(registry_types, tmp_path,
                       {'site_facilities': _eia(65511)},
                       access_tier='meta_only')
    _load(warehouse, request, settings)
    roles = [r for r in ('mart', 'dossier', 'app') if r in warehouse]
    for role in roles:
        for table in ('renewable_wildlife_obs.site', 'renewable_wildlife_obs.sampling_location', 'renewable_wildlife_obs.sampling_location_habitat',
                      'renewable_wildlife_obs.sampling_location_management', 'renewable_wildlife_obs.sampling_location_group',
                      'renewable_wildlife_obs.survey', 'renewable_wildlife_obs.observation',
                      'effort.v_plot_effort',
                      'effort.v_all_effort', 'core.site'):
            with pytest.raises(sa.exc.ProgrammingError):
                helpers.scalar(warehouse[role],
                               'SELECT count(*) FROM {}'.format(table))
    # The alias stays out of the public facility view.
    assert helpers.rows(warehouse['mart'], 'SELECT facility_code FROM '
                        'core.v_facility_public') == [('SOL-CA-E65511',)]
    columns = {r[0] for r in helpers.rows(
        warehouse['owner'], "SELECT column_name FROM information_schema."
        "columns WHERE table_schema = 'core' AND table_name = "
        "'v_facility_public'")}
    assert not {'alias', 'eia_plant_code', 'uspvdb_id'} & columns
    from ckanext.rewi_schemas.warehouse import dossier
    with warehouse['dossier'].connect() as conn:
        with pytest.raises(ValueError):
            dossier.detail(conn, 'SOL-CA-E65511', 'plot_sites')
        for domain in ('plot_surveys', 'plot_observations',
                       'sampling_locations'):
            for row in dossier.detail(conn, 'SOL-CA-E65511', domain):
                assert not {'geom', 'eia_plant_code', 'resource_id'} & set(
                    row), domain
