# encoding: utf-8
"""Load ``crosswalk.yaml`` and render it as the developer crosswalk page.

``crosswalk.yaml`` is the single source of truth for how REWI fields map to
DCAT-US 3, DCAT-AP 3 and schema.org (architecture.md section 9). The RDF
profile reads its handler rows; ``ckan rewi-dcat crosswalk-doc`` renders all
rows to Markdown; the tests round-trip the ``roundtrip`` rows. Keeping one
file stops the documentation, the code and the tests from drifting apart.

Plain Python (PyYAML only), so the docs tooling and the unit tests run
without CKAN.
"""
import os
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
CROSSWALK_PATH = os.path.join(HERE, 'crosswalk.yaml')

#: Columns every row must carry; they are the columns of the rendered table.
REQUIRED_COLUMNS = ('rewi_field', 'dcat_us_3', 'dcat_ap_3', 'schema_org',
                    'notes')

#: Handlers implemented by profiles.RewiDCATProfile. A row naming any other
#: handler is a typo that would silently drop a mapping, so loading fails.
KNOWN_HANDLERS = frozenset([
    'access_tier', 'package_type', 'research_project', 'paper_type',
    'related_datasets', 'doi', 'states', 'taxa', 'validation_status',
    'restricted_distribution', 'license',
])


class CrosswalkError(ValueError):
    """crosswalk.yaml is malformed."""


@dataclass(frozen=True)
class Row:
    """One crosswalk row."""
    rewi_field: str
    dcat_us_3: str
    dcat_ap_3: str
    schema_org: str
    notes: str
    handler: Optional[str] = None
    predicate: Optional[str] = None
    applies_to: Optional[Tuple[str, ...]] = None
    roundtrip: bool = False
    fields: Tuple[str, ...] = ()
    extra: Dict[str, Any] = field(default_factory=dict)

    def applies(self, dataset_type: Optional[str]) -> bool:
        return (self.applies_to is None
                or (dataset_type or 'dataset') in self.applies_to)

    @property
    def roundtrip_fields(self) -> Tuple[str, ...]:
        """CKAN fields compared by the round-trip test for this row."""
        if not self.roundtrip:
            return ()
        return self.fields or (self.rewi_field,)

    def get(self, key: str, default: Any = None) -> Any:
        return self.extra.get(key, default)


#: URI templates every crosswalk must define (see ``uris`` in the YAML).
URI_KINDS = ('dataset', 'project', 'paper', 'package_type')
_PLACEHOLDER_RE = re.compile(r'\{(\w+)\}')


@dataclass(frozen=True)
class Crosswalk:
    prefixes: Dict[str, str]
    rows: Tuple[Row, ...]
    uris: Dict[str, str] = field(default_factory=dict)

    def uri(self, kind: str, base: str, **values: str) -> str:
        """The URI of a local record, e.g. ``uri('project', base, name=n)``."""
        return self.uris[kind].format(base=base.rstrip('/'), **values)

    def match_uri(self, uri: str, base: str) -> Optional[Tuple[str, str]]:
        """``(kind, value)`` when ``uri`` is one of this portal's record URIs.

        ``value`` is the single placeholder the template names (an id, a
        name or a package-type key). URIs of other portals give None: a
        harvested link to someone else's project is not a link to ours.
        """
        if not uri:
            return None
        text = str(uri).strip().rstrip('/')
        for kind in URI_KINDS:
            pattern = _template_regex(self.uris[kind], base)
            match = pattern.match(text)
            if match:
                return kind, match.group('value')
        return None

    def expand(self, curie: str) -> str:
        """``dct:accessRights`` -> full IRI; a full IRI is returned as is."""
        if curie.startswith(('http://', 'https://')):
            return curie
        prefix, sep, local = curie.partition(':')
        if not sep or prefix not in self.prefixes:
            raise CrosswalkError('Unknown prefix in {!r}'.format(curie))
        return self.prefixes[prefix] + local

    def handled_rows(self) -> List[Row]:
        return [row for row in self.rows if row.handler]

    def row(self, handler: str) -> Row:
        for row in self.rows:
            if row.handler == handler:
                return row
        raise KeyError(handler)

    def roundtrip_fields(self) -> List[str]:
        fields: List[str] = []
        for row in self.rows:
            for name in row.roundtrip_fields:
                if name not in fields:
                    fields.append(name)
        return fields


_ROW_KEYS = set(REQUIRED_COLUMNS) | {
    'handler', 'predicate', 'applies_to', 'roundtrip', 'fields'}


def _row(raw: Dict[str, Any], index: int, prefixes: Dict[str, str]) -> Row:
    if not isinstance(raw, dict):
        raise CrosswalkError('Row {} is not a mapping'.format(index))
    missing = [c for c in REQUIRED_COLUMNS if not str(raw.get(c) or '').strip()]
    if missing:
        raise CrosswalkError('Row {} ({}) lacks {}'.format(
            index, raw.get('rewi_field'), ', '.join(missing)))
    handler = raw.get('handler')
    if handler is not None and handler not in KNOWN_HANDLERS:
        raise CrosswalkError('Row {} names unknown handler {!r}'.format(
            index, handler))
    if handler and not raw.get('predicate'):
        raise CrosswalkError('Row {} ({}) has a handler but no predicate'
                             .format(index, raw['rewi_field']))
    for key in ('predicate', 'inverse', 'access_predicate',
                'subject_predicate'):
        curie = raw.get(key)
        if curie and not curie.startswith(('http://', 'https://')):
            if curie.partition(':')[0] not in prefixes:
                raise CrosswalkError('Row {} uses unknown prefix in {!r}'
                                     .format(index, curie))
    applies_to = raw.get('applies_to')
    return Row(
        rewi_field=str(raw['rewi_field']),
        dcat_us_3=str(raw['dcat_us_3']).strip(),
        dcat_ap_3=str(raw['dcat_ap_3']).strip(),
        schema_org=str(raw['schema_org']).strip(),
        notes=str(raw['notes']).strip(),
        handler=handler,
        predicate=raw.get('predicate'),
        applies_to=tuple(applies_to) if applies_to else None,
        roundtrip=bool(raw.get('roundtrip', False)),
        fields=tuple(raw.get('fields') or ()),
        extra={k: v for k, v in raw.items() if k not in _ROW_KEYS},
    )


def _template_regex(template: str, base: str):
    """A regex matching ``template`` with ``{base}`` filled in.

    Scheme and a trailing slash on the base are ignored, because base_uri
    is configured as ``https://host`` but links in the wild use either.
    """
    base_text = re.sub(r'^https?://', '', base.rstrip('/'))
    parts = []
    for piece in _PLACEHOLDER_RE.split(template)[::2]:
        parts.append(re.escape(piece))
    names = _PLACEHOLDER_RE.findall(template)
    regex = ''
    for index, piece in enumerate(parts):
        regex += piece
        if index < len(names):
            name = names[index]
            if name == 'base':
                regex += r'https?://' + re.escape(base_text)
            else:
                regex += r'(?P<value>[^/?#]+)'
    return re.compile('^' + regex + '$')


def _uris(raw: Any) -> Dict[str, str]:
    if not isinstance(raw, dict):
        raise CrosswalkError('crosswalk.yaml needs a `uris` mapping')
    missing = [kind for kind in URI_KINDS if not raw.get(kind)]
    if missing:
        raise CrosswalkError('`uris` lacks {}'.format(', '.join(missing)))
    for kind in URI_KINDS:
        names = _PLACEHOLDER_RE.findall(raw[kind])
        if names[:1] != ['base'] or len(names) != 2:
            raise CrosswalkError(
                'uris.{} must be {{base}}/.../{{<one placeholder>}}'.format(
                    kind))
    return {kind: str(raw[kind]) for kind in URI_KINDS}


def load(path: str = CROSSWALK_PATH) -> Crosswalk:
    """Parse and check crosswalk.yaml. Raises CrosswalkError when malformed."""
    with open(path, encoding='utf-8') as fh:
        data = yaml.safe_load(fh) or {}
    if data.get('version') != 1:
        raise CrosswalkError('Unsupported crosswalk version {!r}'.format(
            data.get('version')))
    prefixes = data.get('prefixes') or {}
    rows = tuple(_row(raw, i, prefixes)
                 for i, raw in enumerate(data.get('rows') or []))
    handlers = [r.handler for r in rows if r.handler]
    duplicates = sorted({h for h in handlers if handlers.count(h) > 1})
    if duplicates:
        raise CrosswalkError('Handlers used twice: {}'.format(
            ', '.join(duplicates)))
    return Crosswalk(prefixes=dict(prefixes), rows=rows,
                     uris=_uris(data.get('uris')))


_CACHE: Dict[str, Crosswalk] = {}


def get(path: str = CROSSWALK_PATH) -> Crosswalk:
    """The parsed crosswalk, cached per process (it ships with the code)."""
    if path not in _CACHE:
        _CACHE[path] = load(path)
    return _CACHE[path]


# -- licences -----------------------------------------------------------------

def normalize_license_url(url: Optional[str]) -> str:
    """Comparable form of a licence URL.

    ``https://www.creativecommons.org/licenses/by/4.0/legalcode`` and
    ``http://creativecommons.org/licenses/by/4.0`` describe the same licence;
    both become ``creativecommons.org/licenses/by/4.0``.
    """
    text = (url or '').strip().lower()
    text = re.sub(r'^https?://', '', text)
    text = re.sub(r'^www\.', '', text)
    text = text.split('#', 1)[0].split('?', 1)[0].rstrip('/')
    for suffix in ('/legalcode', '/deed.en', '/deed'):
        if text.endswith(suffix):
            text = text[:-len(suffix)]
    return text.rstrip('/')


def license_id_for(value: Optional[str],
                   register: Optional[Dict[str, Dict[str, str]]] = None,
                   cw: Optional[Crosswalk] = None) -> str:
    """The CKAN licence id for a licence URL, title or id; '' if blank.

    ``register`` is ``{license_id: {'url': ..., 'title': ...}}`` (CKAN's
    licence register, passed in so this stays CKAN-free). Lookup order:
    a register id, a register URL, a register title, then the crosswalk
    ``aliases`` of the license row. Anything unrecognised is returned
    verbatim: harvested records keep their source licence even when CKAN
    has no entry for it (architecture.md section 9).
    """
    text = (value or '').strip()
    if not text:
        return ''
    register = register or {}
    if text in register:
        return text
    norm = normalize_license_url(text)
    for license_id, info in register.items():
        if info.get('url') and normalize_license_url(info['url']) == norm:
            return license_id
    for license_id, info in register.items():
        if info.get('title') and info['title'].strip().lower() == text.lower():
            return license_id
    cw = cw or get()
    try:
        aliases = cw.row('license').get('aliases') or {}
    except KeyError:
        aliases = {}
    for license_id, urls in aliases.items():
        if norm in {normalize_license_url(u) for u in urls}:
            return license_id
    return text


# -- Markdown -----------------------------------------------------------------

def _cell(text: str) -> str:
    """One Markdown table cell: single line, pipes escaped."""
    return ' '.join(str(text).split()).replace('|', '\\|')


def render_markdown(cw: Optional[Crosswalk] = None) -> str:
    """docs/developer/dcat-crosswalk.md, generated from crosswalk.yaml."""
    cw = cw or get()
    lines = [
        '# DCAT crosswalk',
        '',
        '<!-- Generated by `ckan rewi-dcat crosswalk-doc` from',
        '     ckan/extensions/ckanext-rewi_schemas/ckanext/rewi_schemas/'
        'dcat/crosswalk.yaml.',
        '     Do not edit by hand: change crosswalk.yaml and regenerate. -->',
        '',
        'How each REWI field is published in, and read back from, DCAT '
        '(architecture.md section 9, requirement R14). The portal serves '
        '`/catalog.{ttl,jsonld,rdf,xml}` and `/dataset/<id>.{ttl,jsonld,rdf}` '
        'with the profiles `dcat_us_3 rewi_dcat`; dataset pages embed '
        'schema.org JSON-LD.',
        '',
        '"Handled by" names the code that implements the row: '
        '`dcat_us_3` is ckanext-dcat 2.4.4; `rewi_dcat:<handler>` is '
        '`RewiDCATProfile` in `ckanext/rewi_schemas/dcat/profiles.py`. '
        'Rows marked round-trip are exported and parsed back in the test '
        'suite and must come back unchanged.',
        '',
        'The schema.org column gives the equivalent term. The JSON-LD '
        'embedded in dataset pages comes from ckanext-dcat\'s `schemaorg` '
        'profile, which covers the core CKAN fields only; REWI-only terms '
        'are marked "not in the page JSON-LD".',
        '',
        '| REWI field | DCAT-US 3 | DCAT-AP 3 | schema.org | Handled by '
        '| Round-trip | Notes |',
        '|---|---|---|---|---|---|---|',
    ]
    for row in cw.rows:
        if row.handler:
            handled = '`rewi_dcat:{}`'.format(row.handler)
        else:
            handled = _cell(row.get('handled_by') or '`dcat_us_3`')
        if row.applies_to:
            handled += ' ({})'.format(', '.join(row.applies_to))
        lines.append('| {} | {} | {} | {} | {} | {} | {} |'.format(
            '`{}`'.format(_cell(row.rewi_field)), _cell(row.dcat_us_3),
            _cell(row.dcat_ap_3), _cell(row.schema_org), handled,
            'yes' if row.roundtrip else 'no', _cell(row.notes)))
    lines += ['', '## Record URIs', '', '| Record | URI template |',
              '|---|---|']
    for kind in URI_KINDS:
        lines.append('| {} | `{}` |'.format(kind, cw.uris[kind]))
    lines += ['', '## Prefixes', '', '| Prefix | IRI |', '|---|---|']
    for prefix, iri in sorted(cw.prefixes.items()):
        lines.append('| `{}` | <{}> |'.format(prefix, iri))
    value_rows = [r for r in cw.rows if isinstance(r.get('values'), dict)]
    for row in value_rows:
        lines += ['', '## `{}` values'.format(row.rewi_field), '',
                  '| Value | {} |'.format(row.predicate), '|---|---|']
        for value, iri in row.get('values').items():
            lines.append('| `{}` | <{}> |'.format(value, iri))
    lines += [
        '', '## Harvesting', '',
        'Sources are added at `/harvest` (types `dcat_rdf` for DCAT-AP / '
        'DCAT-US 3 RDF and `dcat_json` for DCAT-US 1.1 `data.json`), each '
        'owned by a sysadmin-created organization named '
        '"Harvested – <source>". Every harvested record becomes an '
        '`unvalidated`, `public` metadata record with '
        '`rewi_harvest_source` set and the source licence kept. States and '
        'taxa are derived from `dct:spatial` and keywords. Harvest GUIDs, '
        '`dct:identifier` values and DOIs are written to '
        '`lineage.external_identifier`; the `rewi_crosswalk_show` action '
        'lists local datasets and papers that share an identifier with a '
        'record.',
        '',
    ]
    return '\n'.join(lines)
