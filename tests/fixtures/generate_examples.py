#!/usr/bin/env python3
"""Deterministic example datasets for the demo seed: Camtrap DP 1.0.2 and
REWI Observational 1.0.0 packages, some valid and some broken on
purpose, so the portal's validation can be seen passing and failing.

    python3 tests/fixtures/generate_examples.py          write the files
    python3 tests/fixtures/generate_examples.py --check  fail if stale

Files go to ``ckan/extensions/ckanext-rewi_schemas/ckanext/rewi_schemas/
seed/data/examples/<dataset>/<role>.csv`` (committed: the seed runs inside
the CKAN image, where tests/ does not exist). ``seed.plan.EXAMPLE_DATASETS``
lists them with the outcome each one must have, and
``seed/tests/test_examples.py`` validates every one with the portal's own
package validation and asserts that outcome.

The data are invented. Coordinates are kept away from the demo facilities,
so the Warehouse resolves no facility for them. Only the standard library
is used; each dataset is seeded from its name, so the bytes are stable.
"""
import argparse
import csv
import datetime as dt
import io
import os
import random
import sys
from typing import Dict, List, Sequence, Tuple

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
OUT = os.path.join(REPO, 'ckan', 'extensions', 'ckanext-rewi_schemas',
                   'ckanext', 'rewi_schemas', 'seed', 'data', 'examples')

Rows = List[Dict[str, object]]
Files = Dict[str, Tuple[Sequence[str], Rows]]

# -- Camtrap DP 1.0.2 --------------------------------------------------------

DEPLOYMENT_FIELDS = (
    'deploymentID', 'locationID', 'locationName', 'latitude', 'longitude',
    'coordinateUncertainty', 'deploymentStart', 'deploymentEnd', 'setupBy',
    'cameraID', 'cameraModel', 'cameraDelay', 'cameraHeight', 'cameraDepth',
    'cameraTilt', 'cameraHeading', 'detectionDistance', 'timestampIssues',
    'baitUse', 'featureType', 'habitat', 'deploymentGroups',
    'deploymentTags', 'deploymentComments')
MEDIA_FIELDS = (
    'mediaID', 'deploymentID', 'captureMethod', 'timestamp', 'filePath',
    'filePublic', 'fileName', 'fileMediatype', 'exifData', 'favorite',
    'mediaComments')
OBSERVATION_FIELDS = (
    'observationID', 'deploymentID', 'mediaID', 'eventID', 'eventStart',
    'eventEnd', 'observationLevel', 'observationType', 'cameraSetupType',
    'scientificName', 'count', 'lifeStage', 'sex', 'behavior',
    'individualID', 'individualPositionRadius', 'individualPositionAngle',
    'individualSpeed', 'bboxX', 'bboxY', 'bboxWidth', 'bboxHeight',
    'classificationMethod', 'classifiedBy', 'classificationTimestamp',
    'classificationProbability', 'observationTags', 'observationComments')


def _iso(moment: dt.datetime) -> str:
    return moment.isoformat(timespec='seconds')


def camtrap_study(name: str, tz_hours: int, start: dt.date, days: int,
                  stations: Sequence[Tuple[str, str, float, float, str,
                                           str, str]],
                  species: Sequence[Tuple[str, Sequence[str], int]],
                  events_per_station: int, team: str,
                  camera_model: str) -> Files:
    """A small, valid Camtrap DP study: one deployment per station, one
    image per detection event, media-level observations (and some blanks).

    ``stations``: (id, name, lat, lon, role tag, featureType, habitat).
    ``species``: (scientificName, behaviours, max group size).
    """
    rng = random.Random('rewi-example:' + name)
    tz = dt.timezone(dt.timedelta(hours=tz_hours))
    deployments, media, observations = [], [], []
    for i, (sid, label, lat, lon, role, feature, habitat) in \
            enumerate(stations, 1):
        dep = 'dep-{}'.format(sid)
        begin = dt.datetime.combine(start, dt.time(9 + i % 3, 10 * i),
                                    tzinfo=tz)
        end = begin + dt.timedelta(days=days, hours=5)
        deployments.append({
            'deploymentID': dep, 'locationID': 'loc-' + sid,
            'locationName': label, 'latitude': lat, 'longitude': lon,
            'coordinateUncertainty': 10, 'deploymentStart': _iso(begin),
            'deploymentEnd': _iso(end), 'setupBy': team,
            'cameraID': 'cam-{:04d}'.format(200 + i),
            'cameraModel': camera_model, 'cameraDelay': 0,
            'cameraHeight': 0.6, 'cameraTilt': 0,
            'cameraHeading': rng.choice((0, 90, 180, 270)),
            'detectionDistance': rng.choice((8.0, 10.0, 12.5)),
            'timestampIssues': 'false', 'baitUse': 'false',
            'featureType': feature, 'habitat': habitat,
            'deploymentTags': 'site_role:' + role})
        for e in range(events_per_station):
            moment = begin + dt.timedelta(
                minutes=rng.randrange(60, days * 24 * 60))
            moment = moment.replace(second=rng.randrange(60))
            n = len(media) + 1
            mid = 'med-{:04d}'.format(n)
            blank = rng.random() < 0.15
            media.append({
                'mediaID': mid, 'deploymentID': dep,
                'captureMethod': 'activityDetection',
                'timestamp': _iso(moment),
                'filePath': 'media/{}/IMG_{:04d}.JPG'.format(dep, n),
                'filePublic': 'false', 'fileName': 'IMG_{:04d}.JPG'.format(n),
                'fileMediatype': 'image/jpeg', 'favorite': 'false'})
            row = {'observationID': 'obs-{:04d}'.format(n),
                   'deploymentID': dep, 'mediaID': mid,
                   'eventID': 'evt-{:04d}'.format(n),
                   'eventStart': _iso(moment),
                   'eventEnd': _iso(moment + dt.timedelta(seconds=1)),
                   'observationLevel': 'media',
                   'classificationMethod': 'human',
                   'classifiedBy': team,
                   'classificationTimestamp': _iso(
                       dt.datetime.combine(start + dt.timedelta(days=days + 20),
                                           dt.time(10, 0), tzinfo=tz)),
                   'classificationProbability': 1}
            if blank:
                row['observationType'] = 'blank'
            else:
                taxon, behaviours, most = rng.choice(species)
                row.update(observationType='animal', scientificName=taxon,
                           count=rng.randint(1, most),
                           lifeStage=rng.choice(('adult', 'adult',
                                                 'juvenile')),
                           behavior=rng.choice(behaviours),
                           bboxX=round(rng.uniform(0.05, 0.6), 2),
                           bboxY=round(rng.uniform(0.2, 0.6), 2),
                           bboxWidth=round(rng.uniform(0.08, 0.3), 2),
                           bboxHeight=round(rng.uniform(0.08, 0.3), 2))
            observations.append(row)
    return {'deployments': (DEPLOYMENT_FIELDS, deployments),
            'media': (MEDIA_FIELDS, media),
            'observations': (OBSERVATION_FIELDS, observations)}


def camtrap_examples() -> Dict[str, Files]:
    nv = camtrap_study(
        'demo-camtrap-nv-kit-fox', -7, dt.date(2024, 9, 3), 35,
        [('den-01', 'Kit fox den 1, inside array', 35.6120, -115.3850,
          'inside', 'burrow', 'Creosote scrub between panel rows'),
         ('den-02', 'Kit fox den 2, inside array', 35.6145, -115.3802,
          'inside', 'burrow', 'Creosote scrub between panel rows'),
         ('ref-01', 'Reference den, 1.5 km west', 35.6102, -115.4030,
          'control', 'burrow', 'Undisturbed creosote-bursage scrub')],
        [('Vulpes macrotis', ('foraging', 'resting', 'denning'), 3),
         ('Canis latrans', ('walking', 'foraging'), 2),
         ('Ammospermophilus leucurus', ('foraging', 'running'), 1),
         ('Lepus californicus', ('foraging', 'running'), 1)],
        8, 'Example Desert Ecology LLC', 'Browning-BTC-8E')
    ut = camtrap_study(
        'demo-camtrap-ut-pronghorn', -6, dt.date(2024, 6, 10), 28,
        [('wp-01', 'Water point near turbine row A', 38.4012, -112.9104,
          'inside', 'waterSource', 'Sagebrush steppe, gravel pad edge'),
         ('wp-02', 'Water point near turbine row C', 38.4188, -112.8890,
          'inside', 'waterSource', 'Sagebrush steppe'),
         ('rd-01', 'Access road culvert', 38.4090, -112.8975, 'inside',
          'culvert', 'Road verge, crested wheatgrass'),
         ('ref-01', 'Reference water point, 4 km south', 38.3650,
          -112.9010, 'control', 'waterSource', 'Sagebrush steppe')],
        [('Antilocapra americana', ('drinking', 'walking', 'vigilant'), 6),
         ('Odocoileus hemionus', ('drinking', 'walking'), 3),
         ('Canis latrans', ('walking', 'drinking'), 1),
         ('Lepus californicus', ('foraging',), 1)],
        7, 'Example Wind Biology Group', 'Reconyx-HyperFire2')
    # Broken copies, each failing in a different way.
    bad_values = camtrap_study(
        'demo-camtrap-invalid-values', -6, dt.date(2024, 5, 1), 21,
        [('st-01', 'Fence gap, north side', 33.0510, -97.4402, 'inside',
          'trailGame', 'Mown grass inside fence'),
         ('st-02', 'Fence gap, south side', 33.0466, -97.4398, 'inside',
          'trailGame', 'Mown grass inside fence')],
        [('Odocoileus virginianus', ('walking', 'foraging'), 3),
         ('Procyon lotor', ('walking',), 2)],
        5, 'Example Field Services', 'Reconyx-HyperFire2')
    obs = bad_values['observations'][1]
    obs[0]['observationType'] = 'mammal'          # not in the enum
    obs[1]['count'] = 0                           # minimum is 1
    obs[2]['eventStart'] = '2024-05-03 06:12:00'  # no T, no UTC offset
    dep = bad_values['deployments'][1]
    dep[1]['latitude'] = 133.0466                 # out of range
    bad_links = camtrap_study(
        'demo-camtrap-invalid-links', -6, dt.date(2024, 5, 1), 21,
        [('st-01', 'Culvert under county road', 32.9010, -96.7302,
          'control', 'culvert', 'Riparian strip'),
         ('st-02', 'Pond edge', 32.9032, -96.7350, 'control',
          'waterSource', 'Stock pond margin')],
        [('Procyon lotor', ('walking', 'foraging'), 2),
         ('Didelphis virginiana', ('walking',), 1)],
        5, 'Example Field Services', 'Reconyx-HyperFire2')
    # A deployment deleted after its media and observations were exported:
    # every row of dep-st-02 now points at a deployment that is not there.
    deps = bad_links['deployments'][1]
    bad_links['deployments'] = (DEPLOYMENT_FIELDS,
                                [d for d in deps
                                 if d['deploymentID'] != 'dep-st-02'])
    # And one observation names an image that was never exported.
    bad_links['observations'][1][0]['mediaID'] = 'med-9999'
    return {'demo-camtrap-nv-kit-fox': nv,
            'demo-camtrap-ut-pronghorn': ut,
            'demo-camtrap-invalid-values': bad_values,
            'demo-camtrap-invalid-links': bad_links}


# -- REWI Observational 1.0.0 -------------------------------------------

FIELDS = {
    'sites': ('siteID', 'siteType', 'stateCode', 'countyFIPS', 'ecoregionL2',
              'latitude', 'longitude', 'coordinateUncertainty_m',
              'siteComments'),
    'site_facilities': ('siteID', 'eiaStatus', 'eiaPlantCode',
                        'facilityPhase', 'capacityMW_AC',
                        'projectFootprintArea_acres', 'constructionStartDate',
                        'commercialOperationDate'),
    'taxa': ('scientificName', 'taxonID', 'taxonRank', 'kingdom', 'phylum',
             'class', 'order', 'family', 'genus', 'vernacularName_eng',
             'incidental'),
    'sampling_locations': ('samplingLocationID', 'siteID', 'parentSamplingLocationID',
                           'latitude', 'longitude', 'coordinateUncertainty_m', 'facilityElement',
                  'historicalLandUse', 'establishedDate'),
    'sampling_location_dimensions': ('samplingLocationID', 'length_m', 'width_m', 'radius_m',
                            'truncationDistance_m', 'shape', 'designArea_m2'),
    'sampling_location_facilities': ('samplingLocationID', 'plantingContext', 'graded',
                                     'fenceType', 'fenceHeight_m', 'fenceGaps',
                                     'fenceGapWidth_m', 'fenceGapHeight_m',
                                     'fenceGapComments'),
    'sampling_location_solar_arrays': ('samplingLocationID', 'trackingType', 'panelDensity'),
    'sampling_location_habitats': ('samplingLocationID', 'habitatClass', 'rank',
                          'percentCover'),
    'sampling_location_management': ('samplingLocationID', 'validFrom', 'validTo',
                            'managementMethods', 'mowingsPerYear',
                            'seedMixType'),
    'sampling_location_groups': ('samplingLocationID', 'groupType', 'groupID'),
    'surveys': ('surveyID', 'samplingLocationID', 'eventStart', 'eventEnd',
                'searchDuration_min', 'observerCount', 'surveyStatus',
                'detectionsRecorded', 'primaryObserverID',
                'secondaryObserverIDs', 'proportionSearched',
                'searchedArea_m2', 'areaReductionReason', 'surveyComments'),
    'survey_covariates': ('surveyID', 'variable', 'statistic', 'value',
                          'unit', 'source', 'instrument'),
    'observations': ('observationID', 'surveyID', 'scientificName',
                     'observationType', 'quantity', 'quantityType',
                     'individualID', 'lifeStage', 'sex', 'behavior',
                     'distance_m', 'distanceUncertainty_m',
                     'distanceUncertaintyType', 'detectionIntervalStart_s',
                     'detectionIntervalEnd_s', 'detectedByPrimary',
                     'detectedBySecondary', 'observationComments'),
    'opportunistic_observations': (
        'opportunisticID', 'siteID', 'samplingLocationID', 'eventDate', 'latitude',
        'longitude', 'coordinateUncertainty_m', 'scientificName',
        'observationType', 'quantity', 'quantityType', 'lifeStage', 'sex',
        'observerID', 'opportunisticComments'),
}

TAXA = {
    'Danaus plexippus': ('Animalia', 'Arthropoda', 'Insecta', 'Lepidoptera',
                         'Nymphalidae', 'Danaus', 'species', 'monarch'),
    'Bombus impatiens': ('Animalia', 'Arthropoda', 'Insecta', 'Hymenoptera',
                         'Apidae', 'Bombus', 'species',
                         'common eastern bumble bee'),
    'Apis mellifera': ('Animalia', 'Arthropoda', 'Insecta', 'Hymenoptera',
                       'Apidae', 'Apis', 'species', 'western honey bee'),
    'Colias philodice': ('Animalia', 'Arthropoda', 'Insecta', 'Lepidoptera',
                         'Pieridae', 'Colias', 'species', 'clouded sulphur'),
    'Uta stansburiana': ('Animalia', 'Chordata', 'Squamata', 'Squamata',
                         'Phrynosomatidae', 'Uta', 'species',
                         'common side-blotched lizard'),
    'Dipsosaurus dorsalis': ('Animalia', 'Chordata', 'Squamata', 'Squamata',
                             'Iguanidae', 'Dipsosaurus', 'species',
                             'desert iguana'),
    'Aspidoscelis tigris': ('Animalia', 'Chordata', 'Squamata', 'Squamata',
                            'Teiidae', 'Aspidoscelis', 'species',
                            'tiger whiptail'),
    'Gopherus agassizii': ('Animalia', 'Chordata', 'Testudines',
                           'Testudines', 'Testudinidae', 'Gopherus',
                           'species', 'Mojave desert tortoise'),
    'Ammodramus savannarum': ('Animalia', 'Chordata', 'Aves',
                              'Passeriformes', 'Passerellidae', 'Ammodramus',
                              'species', 'grasshopper sparrow'),
    'Sturnella magna': ('Animalia', 'Chordata', 'Aves', 'Passeriformes',
                        'Icteridae', 'Sturnella', 'species',
                        'eastern meadowlark'),
    'Spiza americana': ('Animalia', 'Chordata', 'Aves', 'Passeriformes',
                        'Cardinalidae', 'Spiza', 'species', 'dickcissel'),
    'Agelaius phoeniceus': ('Animalia', 'Chordata', 'Aves', 'Passeriformes',
                            'Icteridae', 'Agelaius', 'species',
                            'red-winged blackbird'),
}


def _taxa(names: Sequence[str], incidental: Sequence[str] = ()) -> Rows:
    rows = []
    for name in names:
        k, p, c, o, f, g, rank, common = TAXA[name]
        rows.append({'scientificName': name, 'taxonRank': rank,
                     'kingdom': k, 'phylum': p,
                     'class': 'Reptilia' if c == 'Squamata' or
                     c == 'Testudines' else c,
                     'order': o, 'family': f, 'genus': g,
                     'vernacularName_eng': common,
                     'incidental': 'true' if name in incidental else 'false'})
    return rows


#: Where the builders' combined rows are split (REWI Observational keeps
#: plot dimensions in location_dimensions and solar-array fields in
#: location_solar_arrays): source role -> (detail role, its fields).
SPLIT = {'sampling_locations': 'sampling_location_dimensions',
         'sampling_location_facilities': 'sampling_location_solar_arrays'}


def _split(tables: Dict[str, Rows]) -> Dict[str, Rows]:
    """The builders write one row per location with every location field;
    move the fields of the detail tables into rows of their own (only for
    locations that have a value in one of them)."""
    out = dict(tables)
    for source, detail in SPLIT.items():
        if source not in tables:
            continue
        moved = [f for f in FIELDS[detail] if f != 'samplingLocationID']
        rows, details = [], []
        for row in tables[source]:
            values = {f: row[f] for f in moved if row.get(f) not in (None, '')}
            if values:
                details.append(dict(values, samplingLocationID=row['samplingLocationID']))
            rows.append({k: v for k, v in row.items() if k not in moved})
        out[source] = rows
        if details:
            out[detail] = details
    return out


def _files(**tables: Rows) -> Files:
    return {role: (FIELDS[role], rows) for role, rows in _split(tables).items()}


def _when(day: dt.date, hour: int, minute: int, tz_hours: int) -> dt.datetime:
    return dt.datetime.combine(
        day, dt.time(hour, 0),
        tzinfo=dt.timezone(dt.timedelta(hours=tz_hours))) + dt.timedelta(
            minutes=minute)


def _weather(survey: str, rng: random.Random, air: float,
             globe: bool) -> Rows:
    rows = [
        {'surveyID': survey, 'variable': 'skyCover', 'statistic': 'mean',
         'value': rng.randint(0, 4), 'unit': 'okta',
         'source': 'inSituMeasurement', 'instrument': ''},
        {'surveyID': survey, 'variable': 'windSpeed', 'statistic': 'mean',
         'value': round(rng.uniform(0.5, 4.5), 1), 'unit': 'm/s',
         'source': 'onSiteWeatherStation', 'instrument': ''},
        {'surveyID': survey, 'variable': 'airTemperature',
         'statistic': 'mean', 'value': air, 'unit': 'degC',
         'source': 'onSiteWeatherStation', 'instrument': ''}]
    if globe:
        shade = round(air + rng.uniform(1.0, 4.0), 1)
        sun = round(air + rng.uniform(9.0, 18.0), 1)
        rows += [
            {'surveyID': survey, 'variable': 'globeTemperatureUnderPanels',
             'statistic': 'instantaneous', 'value': shade, 'unit': 'degC',
             'source': 'inSituMeasurement', 'instrument': 'Kestrel 5400'},
            {'surveyID': survey, 'variable': 'globeTemperatureBetweenRows',
             'statistic': 'instantaneous', 'value': sun, 'unit': 'degC',
             'source': 'inSituMeasurement', 'instrument': 'Kestrel 5400'}]
    return rows


def mn_pollinators() -> Files:
    """Pollinator transects in a Minnesota array and paired reference
    prairie: habitats, management with prescribed fire and mowing, pairs,
    globe temperatures, several behaviours per observation."""
    rng = random.Random('rewi-example:demo-solar-mn-pollinators')
    sites = [
        {'siteID': 'MN-SOLAR-1', 'siteType': 'solarFacility',
         'stateCode': 'MN', 'countyFIPS': '27139', 'ecoregionL2': '9.2',
         'latitude': 44.7012, 'longitude': -93.6721,
         'coordinateUncertainty_m': 50,
         'siteComments': 'Example array with a native pollinator planting.'},
        {'siteID': 'MN-PRAIRIE-REF', 'siteType': 'restoredHabitat',
         'stateCode': 'MN', 'countyFIPS': '27139', 'ecoregionL2': '9.2',
         'latitude': 44.6930, 'longitude': -93.6905,
         'coordinateUncertainty_m': 50,
         'siteComments': 'Restored prairie 1.7 km south-west.'}]
    facilities = [{'siteID': 'MN-SOLAR-1', 'eiaStatus': 'notYetAssigned',
                   'facilityPhase': '1', 'capacityMW_AC': 5,
                   'projectFootprintArea_acres': 38,
                   'constructionStartDate': '2019-04-15',
                   'commercialOperationDate': '2019-12-20'}]
    locations, loc_fac, habitats, management, groups = [], [], [], [], []
    for i in (1, 2):
        inside, ref = 'MN-T{}'.format(i), 'MN-R{}'.format(i)
        locations += [
            {'samplingLocationID': inside, 'siteID': 'MN-SOLAR-1',
             'latitude': 44.7012 + i * 0.0011, 'longitude': -93.6721,
             'coordinateUncertainty_m': 5, 'facilityElement': 'pvArray',
             'historicalLandUse': 'rowCrop', 'establishedDate': '2021-05-01',
             'length_m': 100, 'width_m': 4},
            {'samplingLocationID': ref, 'siteID': 'MN-PRAIRIE-REF',
             'latitude': 44.6930 + i * 0.0011, 'longitude': -93.6905,
             'coordinateUncertainty_m': 5, 'facilityElement': 'notOnFacility',
             'historicalLandUse': 'rowCrop', 'establishedDate': '2021-05-01',
             'length_m': 100, 'width_m': 4}]
        loc_fac.append({'samplingLocationID': inside,
                        'trackingType': 'singleAxisTracking',
                        'panelDensity': 0.38,
                        'plantingContext': 'voluntaryPollinatorPlanting',
                        'graded': 'false'})
        habitats += [
            {'samplingLocationID': inside, 'habitatClass': 'panelRows', 'rank': 2,
             'percentCover': 38},
            {'samplingLocationID': inside, 'habitatClass': 'prairie', 'rank': 1,
             'percentCover': 62},
            {'samplingLocationID': ref, 'habitatClass': 'prairie', 'rank': 1,
             'percentCover': 100}]
        management += [
            {'samplingLocationID': inside, 'validFrom': '2019-12-20',
             'validTo': '2021-04-30', 'managementMethods': 'mown',
             'mowingsPerYear': 4, 'seedMixType': 'nonNative'},
            {'samplingLocationID': inside, 'validFrom': '2021-05-01',
             'managementMethods': 'prescribedFire;mown',
             'mowingsPerYear': 1, 'seedMixType': 'native'},
            {'samplingLocationID': ref, 'validFrom': '2018-05-01',
             'managementMethods': 'prescribedFire', 'seedMixType': 'native'}]
        groups += [{'samplingLocationID': inside, 'groupType': 'pair',
                    'groupID': 'PAIR-{}'.format(i)},
                   {'samplingLocationID': ref, 'groupType': 'pair',
                    'groupID': 'PAIR-{}'.format(i)}]
    surveys, covs, obs = [], [], []
    bugs = [('Danaus plexippus', ('nectaring', 'flying;nectaring',
                                  'flying')),
            ('Bombus impatiens', ('nectaring', 'foraging;nectaring')),
            ('Apis mellifera', ('nectaring',)),
            ('Colias philodice', ('flying', 'flying;nectaring'))]
    for d, day in enumerate((dt.date(2024, 7, 9), dt.date(2024, 8, 6))):
        for j, loc in enumerate(('MN-T1', 'MN-R1', 'MN-T2', 'MN-R2')):
            sid = 'MN-S{}{}'.format(d + 1, j + 1)
            start = _when(day, 10 + j // 2, 15 * (j % 2), -5)
            surveys.append({
                'surveyID': sid, 'samplingLocationID': loc, 'eventStart': _iso(start),
                'eventEnd': _iso(start + dt.timedelta(minutes=20)),
                'searchDuration_min': 15, 'observerCount': 1,
                'surveyStatus': 'completed', 'detectionsRecorded': 'true',
                'primaryObserverID': 'MN-OBS-1', 'proportionSearched': 1})
            covs += _weather(sid, rng, round(rng.uniform(24, 29), 1),
                             globe=loc.startswith('MN-T'))
            richer = 1 if loc.startswith('MN-R') else 0
            for k in range(rng.randint(2, 3) + richer):
                taxon, behaviours = rng.choice(bugs)
                obs.append({
                    'observationID': '{}-O{}'.format(sid, k + 1),
                    'surveyID': sid, 'scientificName': taxon,
                    'observationType': 'individual',
                    'quantity': rng.randint(1, 4),
                    'quantityType': 'individuals', 'lifeStage': 'adult',
                    'behavior': rng.choice(behaviours)})
    return _files(
        sites=sites, site_facilities=facilities,
        taxa=_taxa([b[0] for b in bugs]), sampling_locations=locations,
        sampling_location_facilities=loc_fac, sampling_location_habitats=habitats,
        sampling_location_management=management, sampling_location_groups=groups,
        surveys=surveys, survey_covariates=covs, observations=obs)


def ca_lizards() -> Files:
    """Fixed-area lizard plots under panels and between rows in the Mojave,
    in blocks; basking and burrowing; an opportunistic tortoise."""
    rng = random.Random('rewi-example:demo-solar-ca-lizards')
    sites = [{'siteID': 'CA-MOJ-1', 'siteType': 'solarFacility',
              'stateCode': 'CA', 'countyFIPS': '06071',
              'ecoregionL2': '10.2', 'latitude': 34.8402,
              'longitude': -116.0905, 'coordinateUncertainty_m': 100}]
    facilities = [{'siteID': 'CA-MOJ-1', 'eiaStatus': 'notReported',
                   'facilityPhase': '1', 'capacityMW_AC': 120,
                   'projectFootprintArea_acres': 1150,
                   'commercialOperationDate': '2016-03-01'}]
    locations, loc_fac, habitats, management, groups = [], [], [], [], []
    for b in (1, 2, 3):
        for where, element in (('U', 'pvArray'), ('B', 'pvArray')):
            loc = 'CA-B{}{}'.format(b, where)
            locations.append({
                'samplingLocationID': loc, 'siteID': 'CA-MOJ-1',
                'latitude': round(34.8402 + b * 0.002 +
                                  (0.0002 if where == 'B' else 0), 4),
                'longitude': -116.0905, 'coordinateUncertainty_m': 3,
                'facilityElement': element, 'historicalLandUse': 'desert',
                'establishedDate': '2023-02-01', 'length_m': 20,
                'width_m': 20, 'shape': 'rectangle', 'designArea_m2': 400})
            loc_fac.append({'samplingLocationID': loc, 'trackingType': 'fixedAxis',
                            'panelDensity': 0.45,
                            'plantingContext': 'bareGround', 'graded': 'true'})
            if where == 'U':
                habitats.append({'samplingLocationID': loc, 'habitatClass':
                                 'panelRows', 'rank': 1, 'percentCover': 100})
            else:
                habitats += [{'samplingLocationID': loc, 'habitatClass': 'bareGround',
                              'rank': 1, 'percentCover': 80},
                             {'samplingLocationID': loc, 'habitatClass': 'desert',
                              'rank': 2, 'percentCover': 20}]
            management.append({'samplingLocationID': loc, 'validFrom': '2016-03-01',
                               'managementMethods': 'herbicide',
                               'seedMixType': 'notSeeded'})
            groups.append({'samplingLocationID': loc, 'groupType': 'block',
                           'groupID': 'BLOCK-{}'.format(b)})
    lizards = [('Uta stansburiana', ('basking', 'moving', 'basking;moving')),
               ('Dipsosaurus dorsalis', ('basking', 'basking;burrowing')),
               ('Aspidoscelis tigris', ('foraging', 'moving;foraging'))]
    surveys, covs, obs = [], [], []
    n = 0
    for d, day in enumerate((dt.date(2024, 5, 14), dt.date(2024, 6, 11))):
        for loc in [l['samplingLocationID'] for l in locations]:
            n += 1
            sid = 'CA-S{:02d}'.format(n)
            start = _when(day, 8, 5 * (n % 12), -7)
            partial = loc == 'CA-B3B' and d == 1
            surveys.append({
                'surveyID': sid, 'samplingLocationID': loc, 'eventStart': _iso(start),
                'eventEnd': _iso(start + dt.timedelta(minutes=25)),
                'observerCount': 2, 'surveyStatus':
                'partial' if partial else 'completed',
                'detectionsRecorded': 'true',
                'primaryObserverID': 'CA-OBS-1',
                'secondaryObserverIDs': 'CA-OBS-2',
                'proportionSearched': 0.75 if partial else 1,
                'areaReductionReason': 'infrastructure' if partial else '',
                'surveyComments': 'Inverter pad blocked a corner.'
                if partial else ''})
            if loc.endswith('U'):
                covs += _weather(sid, rng, round(rng.uniform(31, 38), 1),
                                 globe=True)
            for k in range(rng.randint(0, 3)):
                taxon, behaviours = rng.choice(lizards)
                obs.append({
                    'observationID': '{}-O{}'.format(sid, k + 1),
                    'surveyID': sid, 'scientificName': taxon,
                    'observationType': 'individual', 'quantity': 1,
                    'quantityType': 'individuals',
                    'lifeStage': rng.choice(('adult', 'adult', 'juvenile')),
                    'behavior': rng.choice(behaviours),
                    'detectedByPrimary': 'true',
                    'detectedBySecondary': rng.choice(('true', 'false'))})
            if not any(o['surveyID'] == sid for o in obs):
                surveys[-1]['detectionsRecorded'] = 'false'
    sightings = [{'opportunisticID': 'CA-OPP-1', 'siteID': 'CA-MOJ-1',
                  'eventDate': _iso(_when(dt.date(2024, 5, 14), 11, 40, -7)),
                  'latitude': 34.8455, 'longitude': -116.0931,
                  'coordinateUncertainty_m': 5,
                  'scientificName': 'Gopherus agassizii',
                  'observationType': 'individual', 'quantity': 1,
                  'quantityType': 'individuals', 'lifeStage': 'adult',
                  'observerID': 'CA-OBS-2',
                  'opportunisticComments': 'Outside the fence, moving west.'}]
    return _files(
        sites=sites, site_facilities=facilities,
        taxa=_taxa([l[0] for l in lizards] + ['Gopherus agassizii'],
                   incidental=['Gopherus agassizii']),
        sampling_locations=locations, sampling_location_facilities=loc_fac,
        sampling_location_habitats=habitats, sampling_location_management=management,
        sampling_location_groups=groups, surveys=surveys, survey_covariates=covs,
        observations=obs, opportunistic_observations=sightings)


def il_birds() -> Files:
    """Grassland bird point counts with distances, clustered points around
    an Illinois array and a hayfield reference; no facility details."""
    rng = random.Random('rewi-example:demo-solar-il-grassland-birds')
    sites = [
        {'siteID': 'IL-SOLAR-7', 'siteType': 'solarFacility',
         'stateCode': 'IL', 'countyFIPS': '17113', 'ecoregionL2': '8.2',
         'latitude': 40.4122, 'longitude': -88.8010,
         'coordinateUncertainty_m': 100},
        {'siteID': 'IL-HAY-REF', 'siteType': 'agriculturalLand',
         'stateCode': 'IL', 'countyFIPS': '17113', 'ecoregionL2': '8.2',
         'latitude': 40.3990, 'longitude': -88.8204,
         'coordinateUncertainty_m': 100}]
    locations, habitats, groups = [], [], []
    for site, prefix, element, habitat, cluster in (
            ('IL-SOLAR-7', 'IL-P', 'pvArray', 'managedHerbaceous', 'ARRAY'),
            ('IL-HAY-REF', 'IL-H', 'notOnFacility', 'agriculture', 'HAY')):
        base = next(s for s in sites if s['siteID'] == site)
        for p in (1, 2, 3):
            loc = '{}{}'.format(prefix, p)
            locations.append({
                'samplingLocationID': loc, 'siteID': site,
                'latitude': round(base['latitude'] + p * 0.0025, 4),
                'longitude': base['longitude'],
                'coordinateUncertainty_m': 5, 'facilityElement': element,
                'historicalLandUse': 'rowCrop', 'radius_m': 100,
                'truncationDistance_m': 100, 'shape': 'circle'})
            habitats.append({'samplingLocationID': loc, 'habitatClass': habitat,
                             'rank': 1, 'percentCover': 100})
            groups.append({'samplingLocationID': loc, 'groupType': 'cluster',
                           'groupID': cluster})
    birds = [('Ammodramus savannarum', 'vocalizing'),
             ('Sturnella magna', 'vocalizing'),
             ('Spiza americana', 'vocalizing'),
             ('Agelaius phoeniceus', 'flying;vocalizing')]
    surveys, covs, obs = [], [], []
    for d, day in enumerate((dt.date(2024, 6, 4), dt.date(2024, 6, 25))):
        for i, loc in enumerate(l['samplingLocationID'] for l in locations):
            sid = 'IL-S{}{}'.format(d + 1, loc[-2:])
            start = _when(day, 5, 40 + 8 * i, -5)
            surveys.append({
                'surveyID': sid, 'samplingLocationID': loc, 'eventStart': _iso(start),
                'eventEnd': _iso(start + dt.timedelta(minutes=5)),
                'searchDuration_min': 5, 'observerCount': 1,
                'surveyStatus': 'completed', 'detectionsRecorded': 'true',
                'primaryObserverID': 'IL-OBS-{}'.format(d + 1),
                'proportionSearched': 1})
            covs += _weather(sid, rng, round(rng.uniform(16, 21), 1),
                             globe=False)
            for k in range(rng.randint(1, 4)):
                taxon, behaviour = rng.choice(birds)
                t0 = rng.choice((0, 60, 120, 180, 240))
                obs.append({
                    'observationID': '{}-O{}'.format(sid, k + 1),
                    'surveyID': sid, 'scientificName': taxon,
                    'observationType': 'call', 'quantity': 1,
                    'quantityType': 'individuals', 'sex': 'male',
                    'behavior': behaviour,
                    'distance_m': rng.choice((15, 25, 40, 60, 85)),
                    'distanceUncertainty_m': 5,
                    'distanceUncertaintyType': 'measurementError',
                    'detectionIntervalStart_s': t0,
                    'detectionIntervalEnd_s': t0 + 60})
    return _files(sites=sites, taxa=_taxa([b[0] for b in birds]),
                  sampling_locations=locations, sampling_location_habitats=habitats,
                  sampling_location_groups=groups, surveys=surveys,
                  survey_covariates=covs, observations=obs)


def solar_invalid_values() -> Files:
    """The Minnesota package with data-entry mistakes in single fields."""
    files = mn_pollinators()
    obs = files['observations'][1]
    obs[0]['behavior'] = 'flying; nectaring'      # space after ;
    obs[1]['behavior'] = 'pollinating'            # not a behaviors value
    files['sampling_location_management'][1][1]['managementMethods'] = 'mowed'
    files['sampling_location_habitats'][1][1]['habitatClass'] = 'grassland'
    files['surveys'][1][2]['proportionSearched'] = 1.5   # above 1
    files['survey_covariates'][1][0]['unit'] = 'oktas'   # not a unit
    return files


def solar_invalid_links() -> Files:
    """The Mojave package with rows that point at nothing and a missing
    required value."""
    files = ca_lizards()
    surveys = files['surveys'][1]
    surveys[3]['samplingLocationID'] = 'CA-B4U'           # no such location
    obs = files['observations'][1]
    obs[0]['scientificName'] = 'Sceloporus magister'   # not in taxa
    files['sampling_location_groups'][1][0]['samplingLocationID'] = 'CA-B9U'
    surveys[0]['primaryObserverID'] = ''          # required
    return files


def solar_examples() -> Dict[str, Files]:
    return {'demo-solar-mn-pollinators': mn_pollinators(),
            'demo-solar-ca-lizards': ca_lizards(),
            'demo-solar-il-grassland-birds': il_birds(),
            'demo-solar-invalid-values': solar_invalid_values(),
            'demo-solar-invalid-links': solar_invalid_links()}


# -- output ------------------------------------------------------------------

def render(fields: Sequence[str], rows: Rows) -> str:
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=list(fields), lineterminator='\n',
                            extrasaction='raise')
    writer.writeheader()
    for row in rows:
        writer.writerow({k: ('' if row.get(k) is None else row.get(k, ''))
                         for k in fields})
    return out.getvalue()


def all_files() -> Dict[str, str]:
    """{relative path: CSV text} for every example dataset."""
    out = {}
    for name, files in {**camtrap_examples(), **solar_examples()}.items():
        for role, (fields, rows) in files.items():
            out[os.path.join(name, role + '.csv')] = render(fields, rows)
    return out


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--check', action='store_true',
                        help='fail if the committed files are stale')
    parser.add_argument('--out', default=OUT)
    args = parser.parse_args(argv)
    wanted = all_files()
    if args.check:
        stale = []
        for rel, text in wanted.items():
            path = os.path.join(args.out, rel)
            try:
                with open(path, encoding='utf-8', newline='') as fh:
                    if fh.read() != text:
                        stale.append(rel)
            except FileNotFoundError:
                stale.append(rel)
        if stale:
            print('stale example files (run tests/fixtures/'
                  'generate_examples.py):\n  ' + '\n  '.join(stale))
            return 1
        return 0
    for rel, text in wanted.items():
        path = os.path.join(args.out, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w', encoding='utf-8', newline='') as fh:
            fh.write(text)
    print('wrote {} files to {}'.format(len(wanted), args.out))
    return 0


if __name__ == '__main__':
    sys.exit(main())
