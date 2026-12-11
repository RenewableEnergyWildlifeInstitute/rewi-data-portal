# encoding: utf-8
"""Turn a harvested DCAT record into a valid REWI dataset (R14).

Harvested records are other catalogs' metadata, republished here so the
unified search, the coverage map and the crosswalk see them. They are never
data packages, so architecture.md section 9 fixes how they are stored:

- ``rewi_package_type = unvalidated`` (never promoted, R10) and
  ``rewi_access_tier = public`` (we republish metadata only);
- ``rewi_harvest_source`` = the source URL, which also waives the
  unvalidated acknowledgement, the research-project requirement and the
  tier licence rule (PUBLIC is CC BY-SA 4.0), so the **source licence is
  kept**;
- ``owner_org`` = the harvest source's organization
  ("Harvested – <source>");
- states and taxa derived from coverage text and keywords (derive.py).

Everything a remote catalog may send that REWI's validators would reject
(internal pipeline fields, malformed tags, e-mails, dates, geometries) is
repaired or dropped here, because a ValidationError would silently lose the
whole record from the harvest.

``prepare`` and ``from_datajson`` are plain Python; ``enrich_graph`` needs
rdflib and the profile.
"""
import json
import re
from typing import Any, Callable, Dict, Iterable, List, Optional

from ckanext.rewi_schemas.dcat import derive

UNVALIDATED = 'unvalidated'
TIER_PUBLIC = 'public'
BLOB_ROLE = 'blob'

#: Default rewi_location_precision for harvested records. 'exact' because
#: the geometry is already public at the source and is public metadata here
#: too (tier public); generalising it to county envelopes would only
#: distort someone else's record. Configurable: rewi.dcat.harvest.location_precision.
#: A record naming a taxon on REWI's sensitive-taxa list is still shown at
#: county level (access/validators.py, access/sensitive_taxa.py).
DEFAULT_LOCATION_PRECISION = 'exact'
LOCATION_PRECISIONS = ('exact', 'county', 'state')

#: Licence used when the source states none. Configurable:
#: rewi.dcat.harvest.default_license.
DEFAULT_LICENSE = 'notspecified'

#: Fields only the REWI pipeline may write (rewi_internal_only) or that
#: describe local uploads; a harvested value is meaningless or rejected.
INTERNAL_FIELDS = (
    'rewi_package_validated_at', 'rewi_warehouse_load_id',
    'rewi_package_validation_status', 'rewi_unvalidated_ack',
    'rewi_spatial_exact', 'rewi_spatial_source', 'rewi_spatial_places',
    'rewi_spatial_confirmed',
    'private',
)
#: Resource keys that only apply to files validated here.
INTERNAL_RESOURCE_FIELDS = (
    'validation_template', 'rewi_resource_role', 'schema',
    'validation_options', 'validation_status', 'validation_timestamp',
    'url_type',
)

#: Dataset fields of the shared contract plus CKAN core fields. Used to
#: move same-named extras to the root (CKAN rejects an extra that shadows a
#: schema field) when the live scheming schema is not available.
CONTRACT_FIELDS = frozenset("""
    title name notes owner_org license_id url version author author_email
    maintainer maintainer_email tag_string rewi_access_tier rewi_package_type
    rewi_unvalidated_ack rewi_package_validation_status
    rewi_package_validated_at rewi_allow_aggregate_use rewi_location_precision
    rewi_spatial_exact rewi_spatial_source rewi_spatial_places
    rewi_spatial_confirmed
    research_project rewi_facilities spatial
    temporal_start temporal_end rewi_taxa rewi_states rewi_harvest_source
    rewi_warehouse_load_id contact_name contact_email
""".split())

#: Keys package_create accepts besides the schema fields.
CORE_KEYS = frozenset("""
    id name title type private owner_org extras resources tags groups
    license_id url version notes author author_email maintainer
    maintainer_email state
""".split())

# CKAN's tag rules (ckan.logic.validators.tag_name_validator and
# tag_length_validator).
_TAG_BAD_CHARS = re.compile(r'[^\w \-.]', re.UNICODE)
TAG_MIN, TAG_MAX = 2, 100
# The pattern of ckan.logic.validators.email_validator.
_EMAIL_RE = re.compile(
    r"^[a-zA-Z0-9.!#$%&'*+\/=?^_`{|}~-]+@[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}"
    r"[a-zA-Z0-9])?(?:\.[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?)*$")
_GEOJSON_TYPES = frozenset([
    'Point', 'MultiPoint', 'LineString', 'MultiLineString', 'Polygon',
    'MultiPolygon', 'GeometryCollection'])
_DATE_RE = re.compile(r'^(\d{4})(?:-(\d{2})(?:-(\d{2}))?)?')
_VERSION_MAX = 100


# -- small normalisers --------------------------------------------------------

def as_list(value) -> List[str]:
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        return [str(v).strip() for v in value if str(v).strip()]
    text = str(value).strip()
    if text.startswith('['):
        try:
            return [str(v).strip() for v in json.loads(text) if str(v).strip()]
        except ValueError:
            pass
    return [part.strip() for part in text.split(',') if part.strip()]


def clean_tag(name: Optional[str]) -> Optional[str]:
    """A keyword as a valid CKAN tag, or None if nothing usable is left."""
    text = _TAG_BAD_CHARS.sub(' ', str(name or ''))
    text = ' '.join(text.split())[:TAG_MAX].strip()
    return text if len(text) >= TAG_MIN else None


def clean_email(value: Optional[str]) -> Optional[str]:
    text = (value or '').strip()
    if text.lower().startswith('mailto:'):
        text = text[len('mailto:'):]
    return text if text and _EMAIL_RE.match(text) else None


def _last_day(year: int, month: int) -> int:
    import calendar
    return calendar.monthrange(year, month)[1]


def clean_date(value: Optional[str], end: bool = False) -> Optional[str]:
    """``YYYY-MM-DD`` for the scheming ``date`` preset, or None.

    Date-times are cut to their date (harvested midnight timestamps are
    dates in practice); a bare year or year-month becomes the first day
    (start) or the last day (end) of that period.
    """
    match = _DATE_RE.match(str(value or '').strip())
    if not match:
        return None
    year, month, day = match.groups()
    try:
        year_i = int(year)
        if month is None:
            return '{}-12-31'.format(year) if end else '{}-01-01'.format(year)
        month_i = int(month)
        if not 1 <= month_i <= 12:
            return None
        if day is None:
            day = str(_last_day(year_i, month_i)) if end else '01'
        if not 1 <= int(day) <= _last_day(year_i, month_i):
            return None
    except ValueError:
        return None
    return '{}-{}-{:0>2}'.format(year, month, day)


def clean_geometry(value) -> Optional[str]:
    """A GeoJSON geometry string ckanext-spatial can index, or None."""
    if not value:
        return None
    if isinstance(value, dict):
        geom = value
    else:
        try:
            geom = json.loads(str(value))
        except ValueError:
            return None
    if not isinstance(geom, dict) or geom.get('type') not in _GEOJSON_TYPES:
        return None
    key = 'geometries' if geom['type'] == 'GeometryCollection' else 'coordinates'
    if not geom.get(key):
        return None
    return json.dumps(geom)


def bbox_geometry(text: Optional[str]) -> Optional[str]:
    """DCAT-US ``spatial`` as ``"west,south,east,north"`` -> GeoJSON polygon."""
    parts = [p.strip() for p in str(text or '').split(',')]
    if len(parts) != 4:
        return None
    try:
        west, south, east, north = (float(p) for p in parts)
    except ValueError:
        return None
    if not (-180 <= west <= 180 and -180 <= east <= 180
            and -90 <= south <= 90 and -90 <= north <= 90
            and west <= east and south <= north):
        return None
    ring = [[west, south], [east, south], [east, north], [west, north],
            [west, south]]
    return json.dumps({'type': 'Polygon', 'coordinates': [ring]})


# -- the dataset dict ---------------------------------------------------------

def _move_extras_to_root(dataset: Dict[str, Any], fields: Iterable[str]):
    """CKAN rejects an extra whose key is a schema field. Move such extras
    to the root (keeping a value already at the root) and drop them."""
    fields = set(fields)
    kept = []
    for extra in dataset.get('extras') or []:
        key = extra.get('key')
        if key in fields:
            if dataset.get(key) in (None, '', []):
                dataset[key] = extra.get('value')
        else:
            kept.append(extra)
    if 'extras' in dataset:
        dataset['extras'] = kept


def _contact_from_list(dataset: Dict[str, Any]):
    """dcat_us_3's scheming parse returns contact points as a repeating
    ``contact`` list; REWI keeps the first one in contact_name/_email."""
    contacts = dataset.get('contact')
    if not isinstance(contacts, list) or not contacts:
        return
    first = contacts[0] if isinstance(contacts[0], dict) else {}
    if not dataset.get('contact_name') and first.get('name'):
        dataset['contact_name'] = first['name']
    if not dataset.get('contact_email') and first.get('email'):
        dataset['contact_email'] = first['email']


def _unknown_to_extras(dataset: Dict[str, Any], fields: Iterable[str]):
    """Keep what the profiles parsed but REWI's schema has no field for
    (``contact``, ``publisher``, ``doi``, ...) as extras: CKAN rejects
    unknown top-level keys, and the crosswalk reads ``doi`` from extras."""
    allowed = set(fields) | CORE_KEYS
    existing = {e.get('key') for e in dataset.get('extras') or []}
    for key in [k for k in dataset if k not in allowed]:
        value = dataset.pop(key)
        if value in (None, '', [], {}) or key in existing:
            continue
        if not isinstance(value, str):
            value = json.dumps(value)
        dataset.setdefault('extras', []).append({'key': key, 'value': value})
        existing.add(key)


def _extra(dataset: Dict[str, Any], key: str):
    for extra in dataset.get('extras') or []:
        if extra.get('key') == key:
            return extra.get('value')
    return None


def _clean_tags(dataset: Dict[str, Any], taxa: Iterable[str]):
    taxa = {t.lower() for t in taxa}
    tags, seen = [], set()
    for tag in dataset.get('tags') or []:
        name = tag.get('name') if isinstance(tag, dict) else tag
        if name and (name.lower() in taxa
                     or (derive.taxon_from_keyword(name) or '').lower()
                     in taxa):
            continue  # it lives in rewi_taxa
        name = clean_tag(name)
        if name and name.lower() not in seen:
            seen.add(name.lower())
            tags.append({'name': name})
    dataset['tags'] = tags


def _clean_resources(dataset: Dict[str, Any]):
    """Harvested distributions are links to the source, never uploads,
    and blobs of an unvalidated dataset (architecture.md section 4.5: role
    ``blob``, no schema). Set here because rewi_schemas applies the blob
    role in its resource hooks, which nested package_create resources skip.
    """
    resources = []
    for resource in dataset.get('resources') or []:
        resource = dict(resource)
        for key in INTERNAL_RESOURCE_FIELDS:
            resource.pop(key, None)
        resource['rewi_resource_role'] = BLOB_ROLE
        resource['schema'] = ''
        if not resource.get('url'):
            resource['url'] = (resource.get('download_url')
                               or resource.get('access_url') or '')
        resources.append(resource)
    dataset['resources'] = resources


def prepare(dataset: Dict[str, Any], source_url: str,
            owner_org: Optional[str] = None,
            schema_fields: Optional[Iterable[str]] = None,
            location_precision: str = DEFAULT_LOCATION_PRECISION,
            default_license: str = DEFAULT_LICENSE,
            license_resolver: Optional[Callable[[str], str]] = None
            ) -> Dict[str, Any]:
    """Make ``dataset`` (a parsed harvest record) a valid REWI dataset.

    Mutates and returns ``dataset``. Idempotent, so the RDF hooks and the
    data.json path can both call it.
    """
    fields = set(schema_fields or CONTRACT_FIELDS)
    _move_extras_to_root(dataset, fields)
    _contact_from_list(dataset)
    for key in INTERNAL_FIELDS:
        dataset.pop(key, None)

    dataset['type'] = 'dataset'
    dataset['private'] = False
    dataset['rewi_package_type'] = UNVALIDATED
    dataset['rewi_access_tier'] = TIER_PUBLIC
    dataset['rewi_harvest_source'] = source_url
    dataset['rewi_allow_aggregate_use'] = True
    if location_precision not in LOCATION_PRECISIONS:
        location_precision = DEFAULT_LOCATION_PRECISION
    dataset['rewi_location_precision'] = location_precision
    if owner_org:
        dataset['owner_org'] = owner_org

    if not (dataset.get('title') or '').strip():
        dataset['title'] = (dataset.get('name') or _extra(dataset, 'guid')
                            or 'Untitled harvested record')

    license_id = (dataset.get('license_id') or '').strip()
    if license_id and license_resolver:
        license_id = license_resolver(license_id)
    dataset['license_id'] = license_id or default_license

    taxa = as_list(dataset.get('rewi_taxa'))
    taxa += [t for t in derive.taxa_from_keywords(
        (t.get('name') if isinstance(t, dict) else t)
        for t in dataset.get('tags') or []) if t not in taxa]
    dataset['rewi_taxa'] = taxa
    _clean_tags(dataset, taxa)
    dataset.pop('tag_string', None)

    dataset['rewi_states'] = [
        s.code for s in (derive.state(c) for c in as_list(
            dataset.get('rewi_states'))) if s]

    for key, end in (('temporal_start', False), ('temporal_end', True)):
        value = clean_date(dataset.get(key), end=end)
        if value:
            dataset[key] = value
        else:
            dataset.pop(key, None)

    geometry = clean_geometry(dataset.get('spatial'))
    if geometry:
        dataset['spatial'] = geometry
    else:
        dataset.pop('spatial', None)

    email = clean_email(dataset.get('contact_email'))
    if email:
        dataset['contact_email'] = email
    else:
        dataset.pop('contact_email', None)
    for key in ('author_email', 'maintainer_email'):
        if dataset.get(key) and not clean_email(dataset[key]):
            dataset.pop(key)

    if dataset.get('version'):
        dataset['version'] = str(dataset['version'])[:_VERSION_MAX]

    _clean_resources(dataset)
    _unknown_to_extras(dataset, fields)
    return dataset


# -- DCAT-US 1.1 data.json ----------------------------------------------------

def _temporal_bounds(text: Optional[str]):
    """ISO 8601 interval ``start/end`` (DCAT-US ``temporal``) -> (start, end).

    Repeating (``R/...``) intervals and durations give no date for that end.
    """
    parts = [p for p in str(text or '').split('/') if p]
    if parts and parts[0].upper().startswith('R'):
        parts = parts[1:]
    start = clean_date(parts[0]) if parts else None
    end = clean_date(parts[1], end=True) if len(parts) > 1 else None
    return start, end


def from_datajson(dcat: Dict[str, Any]) -> Dict[str, Any]:
    """REWI fields from one DCAT-US 1.1 ``data.json`` dataset.

    ckanext-dcat's converter keeps only title, description, keywords,
    publisher and distributions; coverage, period, licence, contact and
    identifiers come from the original record here.
    """
    out: Dict[str, Any] = {}
    spatial = dcat.get('spatial')
    if isinstance(spatial, dict):
        geometry = clean_geometry(spatial)
        spatial_text = None
    else:
        geometry = bbox_geometry(spatial) or clean_geometry(spatial)
        spatial_text = None if geometry else spatial
    if geometry:
        out['spatial'] = geometry
    states = derive.states_from_values([spatial_text] if spatial_text else [])
    if states:
        out['rewi_states'] = states

    start, end = _temporal_bounds(dcat.get('temporal'))
    if start:
        out['temporal_start'] = start
    if end:
        out['temporal_end'] = end

    if dcat.get('license'):
        out['license_id'] = str(dcat['license']).strip()

    contact = dcat.get('contactPoint') or {}
    if isinstance(contact, dict):
        if contact.get('fn'):
            out['contact_name'] = str(contact['fn']).strip()
        email = clean_email(contact.get('hasEmail'))
        if email:
            out['contact_email'] = email

    taxa = derive.taxa_from_keywords(dcat.get('keyword') or [])
    if taxa:
        out['rewi_taxa'] = taxa

    doi = derive.doi_in(dcat.get('identifier'))
    if doi:
        out['doi'] = doi
    return out


def merge_datajson(dataset: Dict[str, Any], dcat: Dict[str, Any]):
    """Fill ``dataset`` from the raw data.json record without overwriting
    anything the converter already set. ``doi`` is not a dataset schema
    field, so it is kept as an extra (the crosswalk reads it there)."""
    for key, value in from_datajson(dcat).items():
        if key == 'doi':
            if not _extra(dataset, 'doi'):
                dataset.setdefault('extras', []).append(
                    {'key': 'doi', 'value': value})
            continue
        if dataset.get(key) in (None, '', []):
            dataset[key] = value
    return dataset


# -- lineage.external_identifier rows -----------------------------------------

def identifiers(dataset: Dict[str, Any], harvest_guid: Optional[str] = None,
                dct_identifier: Optional[str] = None) -> List[Dict[str, str]]:
    """``[{'scheme', 'value'}]`` for lineage.external_identifier.

    Schemes (architecture.md section 1.3): ``harvest_guid``,
    ``dct_identifier`` and ``doi``. Duplicates are dropped.
    """
    rows: List[Dict[str, str]] = []

    def add(scheme, value):
        value = (str(value).strip() if value is not None else '')
        if value and {'scheme': scheme, 'value': value} not in rows:
            rows.append({'scheme': scheme, 'value': value})

    add('harvest_guid', harvest_guid or _extra(dataset, 'guid'))
    dct_id = dct_identifier or _extra(dataset, 'identifier')
    add('dct_identifier', dct_id)
    doi = (derive.doi_in(dataset.get('doi')) or derive.doi_in(
        _extra(dataset, 'doi')) or derive.doi_in(dct_id))
    add('doi', doi)
    return rows


# -- RDF: after_parsing -------------------------------------------------------

def _spatial_texts(graph, node) -> List[str]:
    """Every string describing one dct:spatial object."""
    from rdflib import BNode, Literal, URIRef
    from rdflib.namespace import RDFS, SKOS
    texts = []
    if isinstance(node, (Literal, URIRef)):
        texts.append(str(node))
    if isinstance(node, (BNode, URIRef)):
        for _p, obj in graph.predicate_objects(node):
            if isinstance(obj, Literal) and obj.datatype is None:
                texts.append(str(obj))
            elif isinstance(obj, URIRef) and _p not in (
                    RDFS.seeAlso, SKOS.inScheme):
                texts.append(str(obj))
    return texts


def enrich_graph(graph) -> int:
    """Derive states and taxa for every dcat:Dataset in ``graph``.

    Adds them in exactly the shape RewiDCATProfile emits (dct:spatial
    locations with skos:notation, dwc:Taxon subjects), so the profile's
    parse step reads derived and native values alike. Geometry literals
    (WKT, GeoJSON) are skipped: only text, codes and URIs name states.
    Returns the number of datasets seen.
    """
    from rdflib.namespace import RDF
    from ckanext.rewi_schemas.dcat.profiles import RewiDCATProfile

    profile = RewiDCATProfile(graph)
    states_row = profile.cw.row('states')
    spatial = profile._p(states_row)
    count = 0
    for dataset_ref in list(graph.subjects(RDF.type, profile.DCAT.Dataset)):
        count += 1
        texts = []
        for node in graph.objects(dataset_ref, spatial):
            texts += _spatial_texts(graph, node)
        codes = derive.states_from_values(
            t for t in texts if not t.lstrip().startswith(('{', 'POLYGON',
                                                           'MULTIPOLYGON',
                                                           'POINT')))
        profile.add_states(dataset_ref, codes, spatial)
        keywords = []
        for keyword in graph.objects(dataset_ref, profile.DCAT.keyword):
            keywords += [k.strip() for k in str(keyword).split(',')]
        profile.add_taxa(dataset_ref, derive.taxa_from_keywords(keywords))
    return count
