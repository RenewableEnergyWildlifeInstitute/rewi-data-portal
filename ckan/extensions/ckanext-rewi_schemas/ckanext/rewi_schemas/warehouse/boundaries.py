# encoding: utf-8
"""Reference boundaries: core.us_state, us_county, ecoregion_l3 and bcr.

``ckan rewi-warehouse load-boundaries`` downloads the published files into
``<storage_path>/evidence_boundaries/`` (``rewi.warehouse.boundaries_path``),
checks each against the sha256 recorded below, and loads them. The files are
never shipped in the image or the repository. Downloads are skipped when a
cached copy already has the right hash, and the data revision
``wh0002_reference_data`` loads whatever verified files are already cached,
so a rebuilt Warehouse gets its boundaries back without the network.

The pinned hashes identify one vintage of each file. When a publisher
replaces a file, the check fails loudly instead of silently loading
different geometry; update the URL and hash here (or pass ``--url`` and
``--sha256``) after reviewing the new vintage.

The NABCI Bird Conservation Regions have no stable download URL (Birds
Canada serves them through a web form), so ``bcr`` has no default: set
``rewi.warehouse.bcr_url`` and ``rewi.warehouse.bcr_sha256``, or pass
``--file`` with a local copy of the BCR terrestrial shapefile zip.
"""
import hashlib
import logging
import os
import shutil
import tempfile
import urllib.request
from dataclasses import dataclass, field, replace
from typing import Callable, Dict, Iterable, List, Optional, Sequence

import sqlalchemy as sa

from ckanext.rewi_schemas.warehouse import shapefile

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Source:
    """One boundary layer: where it comes from and how it maps to a table."""
    layer: str
    table: str
    url: str
    sha256: str
    filename: str
    stem: Optional[str]
    key_fields: Sequence[str]
    columns: Dict[str, Sequence[str]] = field(default_factory=dict)
    licence: str = ''
    default_srid: Optional[int] = None
    key_type: Callable = str


SOURCES: Dict[str, Source] = {
    'state': Source(
        layer='state', table='core.us_state',
        url='https://www2.census.gov/geo/tiger/GENZ2023/shp/cb_2023_us_state_500k.zip',
        sha256='4a9b4f5cf993cd23738ac49b58fbb556f1f097fcf5e404a9dc10348dd41f7432',
        filename='cb_2023_us_state_500k.zip', stem='cb_2023_us_state_500k',
        key_fields=('STATEFP', 'GEOID'),
        columns={'stusps': ('STUSPS',), 'name': ('NAME',)},
        licence='US Census Bureau cartographic boundary file (public domain)'),
    'county': Source(
        layer='county', table='core.us_county',
        url='https://www2.census.gov/geo/tiger/GENZ2023/shp/cb_2023_us_county_500k.zip',
        sha256='99d6597b1fc7767deef62e01d28d8b5dcbd578e151855f7dc0d173cbf5bf0868',
        filename='cb_2023_us_county_500k.zip', stem='cb_2023_us_county_500k',
        key_fields=('GEOID',),
        columns={'state_fips': ('STATEFP',), 'name': ('NAME',)},
        licence='US Census Bureau cartographic boundary file (public domain)'),
    'ecoregion_l3': Source(
        layer='ecoregion_l3', table='core.ecoregion_l3',
        url='https://dmap-prod-oms-edc.s3.us-east-1.amazonaws.com/ORD/Ecoregions/us/us_eco_l3.zip',
        sha256='9a65f63cf10d7386aa0d2b0f39c9d0ac3d51bf742eb59d750abcf65ecc12f633',
        filename='us_eco_l3.zip', stem='us_eco_l3',
        key_fields=('US_L3CODE',),
        columns={'name': ('US_L3NAME',), 'na_l3code': ('NA_L3CODE',),
                 'l2_code': ('NA_L2CODE',), 'l2_name': ('NA_L2NAME',),
                 'l1_code': ('NA_L1CODE',), 'l1_name': ('NA_L1NAME',)},
        licence='US EPA Level III ecoregions (public domain)'),
    'bcr': Source(
        layer='bcr', table='core.bcr', url='', sha256='',
        filename='bcr_terrestrial_shape.zip', stem=None,
        key_fields=('BCR', 'BCR_CODE', 'BCRNUMBER'),
        columns={'bcr_name': ('BCRNAME', 'BCR_NAME', 'LABEL', 'NAME')},
        licence='NABCI Bird Conservation Regions (Birds Canada); check the '
                'distribution terms of the copy you load',
        default_srid=4326, key_type=int),
}
#: Load order: states before counties (the facility trigger uses both).
ORDER = ('state', 'county', 'ecoregion_l3', 'bcr')


class BoundaryError(RuntimeError):
    """A download, checksum or load problem."""


def sha256_of(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, 'rb') as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b''):
            digest.update(chunk)
    return digest.hexdigest()


def with_overrides(source: Source, url: Optional[str] = None,
                   sha256: Optional[str] = None) -> Source:
    return replace(source, url=url or source.url,
                   sha256=(sha256 or source.sha256).lower())


def cached_path(source: Source, directory: str) -> str:
    return os.path.join(directory, source.filename)


def verified_cache(source: Source, directory: str) -> Optional[str]:
    """The cached file if it exists and matches the pinned hash."""
    path = cached_path(source, directory)
    if source.sha256 and os.path.isfile(path) \
            and sha256_of(path) == source.sha256:
        return path
    return None


def fetch(source: Source, directory: str, timeout: int = 300,
          opener: Callable = urllib.request.urlopen) -> str:
    """Download ``source`` into ``directory`` unless a verified copy is
    there; return its path. Refuses a file whose sha256 differs."""
    if not source.url:
        raise BoundaryError(
            'No download URL for {} (set rewi.warehouse.{}_url or pass '
            '--file)'.format(source.layer, source.layer))
    if not source.sha256:
        raise BoundaryError(
            'No sha256 for {}: refusing to load an unpinned file'.format(
                source.layer))
    cached = verified_cache(source, directory)
    if cached:
        log.info('%s: using cached %s', source.layer, cached)
        return cached
    os.makedirs(directory, exist_ok=True)
    handle, tmp = tempfile.mkstemp(prefix='.download-', dir=directory)
    try:
        with os.fdopen(handle, 'wb') as out:
            request = urllib.request.Request(
                source.url, headers={'User-Agent': 'rewi-data-portal'})
            with opener(request, timeout=timeout) as response:
                shutil.copyfileobj(response, out, 1 << 20)
        actual = sha256_of(tmp)
        if actual != source.sha256:
            raise BoundaryError(
                '{}: sha256 mismatch for {} (expected {}, got {}). The '
                'publisher may have replaced the file; review it and update '
                'the pinned hash.'.format(source.layer, source.url,
                                          source.sha256, actual))
        final = cached_path(source, directory)
        os.replace(tmp, final)
        return final
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def _pick(attributes: Dict, names: Iterable[str]):
    lowered = {k.lower(): v for k, v in attributes.items()}
    for name in names:
        value = lowered.get(name.lower())
        if value not in (None, ''):
            return value
    return None


def _rows(source: Source, shp: shapefile.Shapefile, srid: int
          ) -> List[Dict]:
    """One row per key: attributes plus the WKB of each part."""
    rows: Dict[str, Dict] = {}
    for record in shp.records:
        if record.shape_type not in shapefile.POLYGON_TYPES:
            continue
        key = _pick(record.attributes, source.key_fields)
        if key is None:
            continue
        key = source.key_type(key)
        geometry = shapefile.rings_to_multipolygon(record.rings)
        if geometry is None:
            continue
        row = rows.setdefault(str(key), {'key': key, 'parts': []})
        for column, names in source.columns.items():
            if column not in row:
                row[column] = _pick(record.attributes, names)
        row['parts'].append(geometry.wkb)
    return list(rows.values())


_GEOM = ('ST_Multi(ST_CollectionExtract(ST_MakeValid(ST_Union(ARRAY('
         'SELECT ST_Transform(ST_SetSRID(ST_GeomFromWKB(p), :srid), 4326) '
         'FROM unnest(CAST(:parts AS bytea[])) AS p))), 3))')


def _upsert_sql(source: Source) -> sa.sql.elements.TextClause:
    key_column = {'state': 'state_fips', 'county': 'county_fips',
                  'ecoregion_l3': 'eco_l3', 'bcr': 'bcr'}[source.layer]
    columns = list(source.columns)
    names = ', '.join([key_column] + columns + ['geom', 'geom_5070',
                                                 'source'])
    values = ', '.join([':key'] + [':' + c for c in columns]
                       + ['g.geom', 'ST_Transform(g.geom, 5070)', ':source'])
    updates = ', '.join('{0} = EXCLUDED.{0}'.format(c) for c in
                        columns + ['geom', 'geom_5070', 'source'])
    return sa.text(
        'INSERT INTO {table} ({names}) SELECT {values} FROM (SELECT {geom} '
        'AS geom) g ON CONFLICT ({key}) DO UPDATE SET {updates}'.format(
            table=source.table, names=names, values=values, geom=_GEOM,
            key=key_column, updates=updates))


def load_file(conn, source: Source, path: str,
              srid: Optional[int] = None) -> int:
    """Replace ``source.table`` with the polygons in the zip at ``path``.

    Runs on the caller's transaction, so a failure leaves the old rows.
    Returns the number of rows written.
    """
    shp = shapefile.read_zip(path, source.stem)
    srid = srid or shp.srid or source.default_srid
    if not srid:
        raise BoundaryError(
            '{}: cannot tell the coordinate system of {} (unrecognised '
            '.prj); pass --srid'.format(source.layer, path))
    rows = _rows(source, shp, srid)
    if not rows:
        raise BoundaryError('{}: no polygons in {}'.format(source.layer,
                                                           path))
    origin = '{} ({})'.format(os.path.basename(path), sha256_of(path)[:12])
    conn.execute(sa.text('DELETE FROM {}'.format(source.table)))
    statement = _upsert_sql(source)
    for row in rows:
        params = {column: row.get(column) for column in source.columns}
        if source.layer == 'state' and not params.get('stusps'):
            continue
        params.update(key=row['key'], parts=row['parts'], srid=srid,
                      source=origin)
        conn.execute(statement, params)
    if source.layer in ('state', 'county'):
        # Facilities registered before the boundaries existed get their
        # state, county and public location now (the trigger recomputes).
        conn.execute(sa.text(
            'UPDATE core.facility SET centroid = centroid '
            'WHERE centroid IS NOT NULL'))
    log.info('%s: loaded %d rows from %s', source.layer, len(rows), path)
    return len(rows)


def load_cached(conn, directory: str,
                layers: Sequence[str] = ORDER) -> Dict[str, int]:
    """Load every layer whose verified file is already cached (used by the
    data migration; never touches the network)."""
    loaded = {}
    for layer in layers:
        source = SOURCES[layer]
        path = verified_cache(source, directory) if directory else None
        if path:
            loaded[layer] = load_file(conn, source, path)
    return loaded
