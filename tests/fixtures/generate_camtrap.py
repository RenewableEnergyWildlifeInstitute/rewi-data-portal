#!/usr/bin/env python3
"""Deterministic synthetic Camtrap DP 1.0.2 studies for the demo seed and
the end-to-end tests.

Why synthetic: the 5/3 disclosure rule (architecture.md 10.2, R25) can
only be shown with many studies from several owners, and the shipped
example has one. Each study here is seeded from its key alone
(``random.Random('rewi-camtrap:<key>')``, string seeding is stable across
Python versions and processes), so the same key always yields the same
bytes.

Two uses:

- ``python3 tests/fixtures/generate_camtrap.py`` writes one directory per
  study in ``seed.plan.SYNTHETIC_STUDIES`` (deployments.csv, media.csv,
  observations.csv) to
  ``ckan/extensions/ckanext-rewi_schemas/ckanext/rewi_schemas/seed/data/
  camtrap/``. The files are committed because the seed runs inside the
  CKAN image, where tests/ does not exist. ``--check`` fails when they are
  stale (the seed's unit tests run the same comparison).
- The e2e validation-flow test imports :func:`generate_study` to build a
  file larger than the synchronous-validation limit (10 MB) and a package
  whose observations break a foreign key.

Coordinates stay well inside each state and away from the demo facilities,
so the Warehouse resolves no facility for them (technology 'unknown') and
writes back the state the plan intends. Only the standard library is used.
"""
import argparse
import csv
import datetime
import io
import os
import random
import sys
from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
SEED_DIR = os.path.join(REPO, 'ckan', 'extensions', 'ckanext-rewi_schemas',
                        'ckanext', 'rewi_schemas', 'seed')
DEFAULT_OUT = os.path.join(SEED_DIR, 'data', 'camtrap')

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


@dataclass(frozen=True)
class StateFrame:
    """Where and when a state's synthetic cameras run."""
    lat: float
    lon: float
    utc_offset_hours: int
    species: Tuple[str, ...]
    habitat: str


#: Anchor points well inside each state (at least ~100 km from any border,
#: and far from the demo facilities SOL-TX-0042, WND-WY-0007, SOL-CA-0103).
STATES: Dict[str, StateFrame] = {
    'TX': StateFrame(31.05, -98.10, -6,
                     ('Odocoileus virginianus', 'Canis latrans',
                      'Sylvilagus floridanus', 'Procyon lotor',
                      'Dasypus novemcinctus', 'Sus scrofa'),
                     'Post oak savanna'),
    'CA': StateFrame(36.75, -119.95, -8,
                     ('Canis latrans', 'Lynx rufus', 'Sylvilagus audubonii',
                      'Odocoileus hemionus', 'Urocyon cinereoargenteus'),
                     'Valley grassland'),
    'WY': StateFrame(43.00, -107.55, -7,
                     ('Antilocapra americana', 'Canis latrans',
                      'Lepus townsendii', 'Odocoileus hemionus',
                      'Taxidea taxus'),
                     'Sagebrush steppe'),
    'CO': StateFrame(39.00, -105.60, -7,
                     ('Odocoileus hemionus', 'Cervus canadensis',
                      'Canis latrans', 'Ursus americanus',
                      'Puma concolor'),
                     'Montane grassland'),
    'AZ': StateFrame(34.30, -111.70, -7,
                     ('Odocoileus hemionus', 'Canis latrans',
                      'Pecari tajacu', 'Lynx rufus', 'Sylvilagus audubonii'),
                     'Semi-desert grassland'),
    'NM': StateFrame(34.40, -106.10, -7,
                     ('Antilocapra americana', 'Canis latrans',
                      'Lepus californicus', 'Vulpes macrotis'),
                     'Shortgrass prairie'),
}

CAMERA_MODELS = ('Reconyx-HyperFire2', 'Browning-BTC-8E', 'Bushnell-CoreDS')
BEHAVIORS = ('foraging', 'travelling', 'vigilance', 'resting')
START = datetime.date(2024, 4, 1)


def _ts(day: datetime.date, seconds: int, offset_hours: int) -> str:
    """ISO 8601 with a fixed UTC offset, as Camtrap DP's datetime format
    (%Y-%m-%dT%H:%M:%S%z) accepts it."""
    zone = datetime.timezone(datetime.timedelta(hours=offset_hours))
    moment = datetime.datetime.combine(day, datetime.time(0, 0), zone) + \
        datetime.timedelta(seconds=seconds)
    return moment.isoformat()


def _csv(fields: Sequence[str], rows: Iterable[Dict[str, object]]) -> str:
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=list(fields), lineterminator='\n')
    writer.writeheader()
    for row in rows:
        writer.writerow({k: _cell(row.get(k)) for k in fields})
    return out.getvalue()


def _cell(value: object) -> str:
    if value is None:
        return ''
    if isinstance(value, bool):
        return 'true' if value else 'false'
    return str(value)


def generate_study(key: str, state: str, deployments: int = 3,
                   events_per_deployment: int = 4,
                   media_per_event: int = 2,
                   extra_media_per_deployment: int = 0,
                   orphan_observations: int = 0) -> Dict[str, str]:
    """One study's three tables as CSV text, keyed by Camtrap DP role.

    :param key: the seed; also prefixes every identifier, so studies never
        collide when one package mixes them
    :param state: a key of :data:`STATES`
    :param extra_media_per_deployment: additional time-lapse media rows
        (no observations), used to make a file larger than the
        synchronous-validation limit
    :param orphan_observations: observations whose deploymentID does not
        exist, so package-level validation (foreign keys) fails while every
        table on its own is valid
    """
    frame = STATES[state]
    rnd = random.Random('rewi-camtrap:{}'.format(key))
    prefix = key.lower()
    deployment_rows: List[Dict[str, object]] = []
    media_rows: List[Dict[str, object]] = []
    observation_rows: List[Dict[str, object]] = []
    media_n = 0
    observation_n = 0
    for d in range(1, deployments + 1):
        dep_id = '{}-dep-{:02d}'.format(prefix, d)
        days = rnd.randint(28, 45)
        start = START + datetime.timedelta(days=rnd.randint(0, 10))
        end = start + datetime.timedelta(days=days)
        lat = round(frame.lat + rnd.uniform(-0.3, 0.3), 5)
        lon = round(frame.lon + rnd.uniform(-0.3, 0.3), 5)
        deployment_rows.append({
            'deploymentID': dep_id,
            'locationID': '{}-loc-{:02d}'.format(prefix, d),
            'locationName': '{} camera {}'.format(key.upper(), d),
            'latitude': lat, 'longitude': lon,
            'coordinateUncertainty': rnd.choice((5, 10, 30)),
            'deploymentStart': _ts(start, 9 * 3600 + rnd.randint(0, 7200),
                                   frame.utc_offset_hours),
            'deploymentEnd': _ts(end, 15 * 3600 + rnd.randint(0, 7200),
                                 frame.utc_offset_hours),
            'setupBy': 'Synthetic field team',
            'cameraID': '{}-cam-{:02d}'.format(prefix, d),
            'cameraModel': rnd.choice(CAMERA_MODELS),
            'cameraDelay': 0,
            'cameraHeight': round(rnd.uniform(0.4, 1.0), 2),
            'cameraTilt': 0,
            'cameraHeading': rnd.choice((0, 90, 180, 270)),
            'detectionDistance': round(rnd.uniform(8.0, 15.0), 1),
            'timestampIssues': False, 'baitUse': False,
            'featureType': rnd.choice(('trailGame', None)),
            'habitat': frame.habitat,
            'deploymentTags': 'synthetic:true',
        })
        for e in range(1, events_per_deployment + 1):
            event_id = '{}-evt-{:02d}-{:02d}'.format(prefix, d, e)
            day = start + datetime.timedelta(days=rnd.randint(1, days - 1))
            second = rnd.randint(0, 86400 - 120)
            blank = rnd.random() < 0.15
            species = None if blank else rnd.choice(frame.species)
            for m in range(media_per_event):
                media_n += 1
                media_rows.append(_media(prefix, media_n, dep_id, day,
                                         second + m, frame,
                                         'activityDetection'))
            observation_n += 1
            observation_rows.append({
                'observationID': '{}-obs-{:04d}'.format(prefix,
                                                        observation_n),
                'deploymentID': dep_id,
                'eventID': event_id,
                'eventStart': _ts(day, second, frame.utc_offset_hours),
                'eventEnd': _ts(day, second + media_per_event,
                                frame.utc_offset_hours),
                'observationLevel': 'event',
                'observationType': 'blank' if blank else 'animal',
                'scientificName': species,
                'count': None if blank else rnd.randint(1, 3),
                'lifeStage': None if blank else 'adult',
                'behavior': None if blank else rnd.choice(BEHAVIORS),
                'classificationMethod': 'human',
                'classifiedBy': 'Synthetic technician',
                'classificationProbability': 1,
            })
        for x in range(extra_media_per_deployment):
            media_n += 1
            day = start + datetime.timedelta(days=x % days)
            media_rows.append(_media(prefix, media_n, dep_id, day,
                                     12 * 3600 + (x // days), frame,
                                     'timeLapse'))
    for o in range(orphan_observations):
        observation_n += 1
        observation_rows.append({
            'observationID': '{}-obs-{:04d}'.format(prefix, observation_n),
            'deploymentID': '{}-dep-missing-{:02d}'.format(prefix, o + 1),
            'eventStart': _ts(START, 3600, frame.utc_offset_hours),
            'eventEnd': _ts(START, 3601, frame.utc_offset_hours),
            'observationLevel': 'event', 'observationType': 'animal',
            'scientificName': frame.species[0], 'count': 1,
            'classificationMethod': 'human',
        })
    return {
        'deployments': _csv(DEPLOYMENT_FIELDS, deployment_rows),
        'media': _csv(MEDIA_FIELDS, media_rows),
        'observations': _csv(OBSERVATION_FIELDS, observation_rows),
    }


def _media(prefix: str, n: int, dep_id: str, day: datetime.date,
           second: int, frame: StateFrame, method: str) -> Dict[str, object]:
    name = 'IMG_{:06d}.JPG'.format(n)
    return {
        'mediaID': '{}-med-{:06d}'.format(prefix, n),
        'deploymentID': dep_id,
        'captureMethod': method,
        'timestamp': _ts(day, second, frame.utc_offset_hours),
        # Camtrap media are never hosted (architecture.md 13): a relative
        # path in the uploader's own storage.
        'filePath': 'media/{}/{}'.format(dep_id, name),
        'filePublic': False,
        'fileName': name,
        'fileMediatype': 'image/jpeg',
        'favorite': False,
    }


def large_media_rows_for(target_bytes: int, deployments: int = 3) -> int:
    """How many extra time-lapse rows per deployment push media.csv past
    ``target_bytes`` (about 170 bytes per row)."""
    return target_bytes // (150 * deployments) + 1


# -- the seed's committed files -------------------------------------------------------

def load_plan():
    """seed/plan.py, loaded by path: it imports nothing from CKAN."""
    import importlib.util
    path = os.path.join(SEED_DIR, 'plan.py')
    spec = importlib.util.spec_from_file_location('rewi_seed_plan', path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def seed_files(plan=None) -> Dict[str, str]:
    """``{relative path: text}`` of every synthetic study the plan names."""
    plan = plan or load_plan()
    out: Dict[str, str] = {}
    for study in plan.SYNTHETIC_STUDIES:
        for role, text in generate_study(study.key, study.state).items():
            out['{}/{}.csv'.format(study.key, role)] = text
    return out


def stale_files(out_dir: str, files: Dict[str, str]) -> List[str]:
    stale = []
    for rel, text in sorted(files.items()):
        path = os.path.join(out_dir, rel)
        try:
            with open(path, encoding='utf-8', newline='') as handle:
                if handle.read() == text:
                    continue
        except FileNotFoundError:
            pass
        stale.append(rel)
    return stale


def write_files(out_dir: str, files: Dict[str, str]) -> None:
    for rel, text in sorted(files.items()):
        path = os.path.join(out_dir, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w', encoding='utf-8', newline='') as handle:
            handle.write(text)


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('--out', default=DEFAULT_OUT,
                        help='output directory (default: the seed data)')
    parser.add_argument('--check', action='store_true',
                        help='exit 1 if the files in --out are stale')
    args = parser.parse_args(argv)
    files = seed_files()
    stale = stale_files(args.out, files)
    if args.check:
        for rel in stale:
            print('stale: {}'.format(rel), file=sys.stderr)
        return 1 if stale else 0
    write_files(args.out, files)
    print('{} files for {} studies in {} ({} changed)'.format(
        len(files), len(files) // 3, args.out, len(stale)))
    return 0


if __name__ == '__main__':
    sys.exit(main())
