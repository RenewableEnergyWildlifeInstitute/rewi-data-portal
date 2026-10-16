# encoding: utf-8
"""A minimal ESRI shapefile reader (polygons and points) in pure Python.

The boundary files the Warehouse loads (Census cartographic boundaries, EPA
ecoregions, NABCI BCRs) are published as zipped shapefiles. Neither GDAL nor
pyshp is in the CKAN image, and adding GDAL would cost hundreds of
megabytes, so this module reads exactly what those files use:

- ``.shp`` shape types Null (0), Point (1), Polygon (5), PolygonZ (15),
  PolygonM (25); Z and M values are ignored;
- ``.dbf`` fields of type C, N, F, L and D, decoded with the ``.cpg``
  encoding (latin-1 when there is none);
- ``.prj`` mapped to an EPSG code for the few systems those files use.

Polygons come back as lists of rings; :func:`rings_to_multipolygon` groups
them into polygons (outer rings run clockwise in a shapefile, holes
counter-clockwise) with shapely.
"""
import io
import os
import re
import struct
import zipfile
from dataclasses import dataclass, field
from typing import Any, Dict, Iterator, List, Optional, Sequence, Tuple

Ring = List[Tuple[float, float]]

NULL, POINT, POLYGON, POLYGON_Z, POLYGON_M = 0, 1, 5, 15, 25
POLYGON_TYPES = (POLYGON, POLYGON_Z, POLYGON_M)


class ShapefileError(ValueError):
    """The file is not a shapefile this reader understands."""


@dataclass
class Record:
    attributes: Dict[str, Any]
    shape_type: int
    rings: List[Ring] = field(default_factory=list)
    point: Optional[Tuple[float, float]] = None


@dataclass
class DbfField:
    name: str
    kind: str
    length: int
    decimals: int


def read_dbf(data: bytes, encoding: str = 'latin-1'
             ) -> Tuple[List[DbfField], List[Optional[Dict[str, Any]]]]:
    """Fields and records of a dBASE III table (None for a deleted row)."""
    if len(data) < 32:
        raise ShapefileError('dbf file is truncated')
    n_records, header_len, record_len = struct.unpack('<IHH', data[4:12])
    fields: List[DbfField] = []
    pos = 32
    while pos < header_len - 1 and data[pos] != 0x0D:
        name = data[pos:pos + 11].split(b'\0', 1)[0].decode('ascii', 'replace')
        kind = chr(data[pos + 11])
        fields.append(DbfField(name, kind, data[pos + 16], data[pos + 17]))
        pos += 32
    records = []
    offset = header_len
    for _ in range(n_records):
        raw = data[offset:offset + record_len]
        offset += record_len
        if len(raw) < record_len:
            break
        if raw[:1] == b'*':
            # Deleted rows keep their shape in the .shp, so keep the slot.
            records.append(None)
            continue
        record, col = {}, 1
        for fld in fields:
            cell = raw[col:col + fld.length]
            col += fld.length
            record[fld.name] = _dbf_value(fld, cell, encoding)
        records.append(record)
    return fields, records


def _dbf_value(fld: DbfField, cell: bytes, encoding: str) -> Any:
    text = cell.decode(encoding, 'replace').strip().strip('\0')
    if fld.kind in ('N', 'F'):
        if not text or set(text) <= {'*'}:
            return None
        try:
            return int(text) if fld.decimals == 0 and '.' not in text \
                else float(text)
        except ValueError:
            try:
                return float(text)
            except ValueError:
                return None
    if fld.kind == 'L':
        return {'Y': True, 'T': True, 'N': False, 'F': False}.get(
            text[:1].upper())
    if fld.kind == 'D':
        return '{}-{}-{}'.format(text[:4], text[4:6], text[6:8]) \
            if len(text) == 8 else None
    return text or None


def read_shp(data: bytes) -> Iterator[Tuple[int, List[Ring],
                                             Optional[Tuple[float, float]]]]:
    """(shape_type, rings, point) for every record of a ``.shp`` file."""
    if len(data) < 100 or struct.unpack('>i', data[:4])[0] != 9994:
        raise ShapefileError('not a shapefile (bad file code)')
    pos = 100
    end = len(data)
    while pos + 8 <= end:
        _number, length_words = struct.unpack('>ii', data[pos:pos + 8])
        content = data[pos + 8:pos + 8 + 2 * length_words]
        pos += 8 + 2 * length_words
        if len(content) < 4:
            break
        shape_type = struct.unpack('<i', content[:4])[0]
        if shape_type == NULL:
            yield NULL, [], None
        elif shape_type == POINT:
            yield POINT, [], struct.unpack('<2d', content[4:20])
        elif shape_type in POLYGON_TYPES:
            yield shape_type, _polygon_rings(content), None
        else:
            raise ShapefileError(
                'unsupported shape type {}'.format(shape_type))


def _polygon_rings(content: bytes) -> List[Ring]:
    n_parts, n_points = struct.unpack('<ii', content[36:44])
    parts = list(struct.unpack('<{}i'.format(n_parts),
                               content[44:44 + 4 * n_parts]))
    start = 44 + 4 * n_parts
    coords = struct.unpack('<{}d'.format(2 * n_points),
                           content[start:start + 16 * n_points])
    points = list(zip(coords[0::2], coords[1::2]))
    parts.append(n_points)
    return [points[parts[i]:parts[i + 1]] for i in range(n_parts)]


def _ring_area2(ring: Sequence[Tuple[float, float]]) -> float:
    """Twice the signed area (positive = counter-clockwise)."""
    total = 0.0
    for (x1, y1), (x2, y2) in zip(ring, list(ring[1:]) + [ring[0]]):
        total += x1 * y2 - x2 * y1
    return total


def rings_to_multipolygon(rings: List[Ring]):
    """A shapely MultiPolygon from shapefile rings, or None."""
    from shapely.geometry import MultiPolygon, Point, Polygon
    outers, holes = [], []
    for ring in rings:
        if len(ring) < 4:
            continue
        (outers if _ring_area2(ring) < 0 else holes).append(ring)
    if not outers and holes:
        # Some writers ignore the winding rule: treat every ring as outer.
        outers, holes = holes, []
    shells = [Polygon(ring) for ring in outers]
    assigned: List[List[Ring]] = [[] for _ in shells]
    for hole in holes:
        probe = Point(hole[0])
        for index, shell in enumerate(shells):
            if shell.contains(probe) or shell.intersects(probe):
                assigned[index].append(hole)
                break
    polygons = []
    for ring, inner in zip(outers, assigned):
        polygon = Polygon(ring, inner)
        if not polygon.is_valid:
            polygon = polygon.buffer(0)
        if polygon.is_empty:
            continue
        if polygon.geom_type == 'MultiPolygon':
            polygons.extend(polygon.geoms)
        else:
            polygons.append(polygon)
    return MultiPolygon(polygons) if polygons else None


#: Coordinate systems of the files we load, by recognisable .prj content.
_ALBERS_5070 = re.compile(
    r'Albers.*Central_Meridian",\s*-96(\.0+)?\].*Standard_Parallel_1",'
    r'\s*29\.5.*Standard_Parallel_2",\s*45\.5.*Latitude_Of_Origin",'
    r'\s*23(\.0+)?\]', re.IGNORECASE | re.DOTALL)


def srid_from_prj(prj: Optional[str]) -> Optional[int]:
    """EPSG code for a ``.prj`` (WKT1/ESRI), or None when unrecognised."""
    if not prj:
        return None
    text = prj.strip()
    if text.upper().startswith('PROJCS'):
        if _ALBERS_5070.search(text) and 'North_American_1983' in text:
            return 5070
        return None
    if text.upper().startswith('GEOGCS'):
        if 'North_American_1983' in text or 'NAD83' in text:
            return 4269
        if 'WGS_1984' in text or 'WGS84' in text or 'WGS 84' in text:
            return 4326
    return None


@dataclass
class Shapefile:
    records: List[Record]
    fields: List[DbfField]
    srid: Optional[int]
    name: str


def _member(names: List[str], stem: Optional[str], suffix: str
            ) -> Optional[str]:
    candidates = [n for n in names if n.lower().endswith(suffix)
                  and not os.path.basename(n).startswith('._')]
    if stem:
        candidates = [n for n in candidates if os.path.basename(
            n)[:-len(suffix)].lower() == stem.lower()]
    return sorted(candidates)[0] if candidates else None


def read_zip(path_or_bytes, stem: Optional[str] = None) -> Shapefile:
    """Read the shapefile ``stem`` (default: the first) inside a zip."""
    source = io.BytesIO(path_or_bytes) if isinstance(
        path_or_bytes, (bytes, bytearray)) else path_or_bytes
    with zipfile.ZipFile(source) as archive:
        names = archive.namelist()
        shp = _member(names, stem, '.shp')
        if shp is None:
            raise ShapefileError('no .shp {}in archive'.format(
                (stem + ' ') if stem else ''))
        base = os.path.basename(shp)[:-4]
        dbf = _member(names, base, '.dbf')
        if dbf is None:
            raise ShapefileError('{}.dbf missing'.format(base))
        prj = _member(names, base, '.prj')
        cpg = _member(names, base, '.cpg')
        encoding = 'latin-1'
        if cpg:
            declared = archive.read(cpg).decode('ascii', 'replace').strip()
            encoding = 'utf-8' if declared.upper().replace('-', '') in (
                'UTF8', '65001') else (declared or 'latin-1')
        fields, attributes = read_dbf(archive.read(dbf), encoding)
        shapes = list(read_shp(archive.read(shp)))
        srid = srid_from_prj(archive.read(prj).decode('latin-1')) \
            if prj else None
    if len(shapes) != len(attributes):
        raise ShapefileError('{}: {} shapes but {} attribute rows'.format(
            base, len(shapes), len(attributes)))
    records = [Record(attributes=attrs, shape_type=kind, rings=rings,
                      point=point)
               for attrs, (kind, rings, point) in zip(attributes, shapes)
               if attrs is not None]
    return Shapefile(records=records, fields=fields, srid=srid, name=base)
