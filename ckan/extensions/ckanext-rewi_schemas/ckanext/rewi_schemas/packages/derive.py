# encoding: utf-8
"""Dataset fields filled from the uploaded data (architecture.md 4.7).

After a package validates, :func:`derive` reads the validated files and
works out what the manifest's ``derive:`` block asks for
(``PackageType.derive``):

- ``rewi_states``: the states the points lie in (``access.geo``, from the
  bundled Census boundaries, so no database is needed);
- ``rewi_taxa``: the distinct names of the taxon column, capped at
  ``loader.MAX_TAXA``;
- ``temporal_start`` / ``temporal_end``: the earliest start and latest end
  date;
- ``rewi_facilities``: the facility codes a column names, kept only when
  the Warehouse knows them (an EIA plant number becomes the facility whose
  alias is ``EIA-<n>``). Unknown codes are left out with a note, because
  the dataset field may only hold known facilities.

:func:`merge` then turns that into a ``package_patch`` under one rule,
shared with the Warehouse write-back (``warehouse.jobs.write_back``):
**fill blanks only**. A field is written when it is blank, or when it still
holds exactly what was derived last time (``rewi_derived_fields`` records
that). Once the owner edits it, it is theirs; when the data disagrees with
it, a note is kept in ``rewi_derived_notes`` for the dataset page.

Plain Python apart from the default facility lookup, so the rules are
testable without CKAN.
"""
import csv
import json
import logging
import os
import re
from dataclasses import dataclass, field
from typing import (Any, Callable, Dict, Iterable, List, Mapping, Optional,
                    Sequence, Set)

log = logging.getLogger(__name__)

#: Dataset field recording what was derived: ``{field: value}``.
RECORD_FIELD = 'rewi_derived_fields'
#: Dataset field holding notes for the owner: ``[{field, kind, values}]``.
NOTES_FIELD = 'rewi_derived_notes'

STATES, TAXA, FACILITIES = 'rewi_states', 'rewi_taxa', 'rewi_facilities'
START, END = 'temporal_start', 'temporal_end'
#: Every field this module may fill, in form order.
FIELDS = (START, END, FACILITIES, TAXA, STATES)
LIST_FIELDS = frozenset([STATES, TAXA, FACILITIES])
#: Compared without regard to case.
UPPER_FIELDS = frozenset([STATES, FACILITIES])

#: Note kinds.
ALSO = 'also'                    # the data has values the owner's list lacks
EARLIER = 'earlier'              # the data starts before temporal_start
LATER = 'later'                  # the data ends after temporal_end
UNKNOWN_FACILITY = 'unknown_facility'
FACILITY_UNCHECKED = 'facility_unchecked'
#: The facility came from a protected column (rewi:sensitive, e.g. the
#: solar observational eiaPlantCode): suggested to the owner, never written to the
#: public rewi_facilities field.
SUGGESTED_FACILITY = 'suggested_facility'
#: The dataset names a taxon on REWI's sensitive-taxa list, so a pipeline
#: or harvest write that asked for an exact study area got ``county``
#: (access/validators.py). Field: ``rewi_location_precision``.
SENSITIVE_TAXON = 'sensitive_taxon'
#: As above, but the list could not be read, so nothing was checked.
SENSITIVE_UNCHECKED = 'sensitive_unchecked'
#: Values kept per note; the rest is counted in ``more``.
MAX_NOTE_VALUES = 10

_DATE = re.compile(r'^\s*(\d{4}-\d{2}-\d{2})')


class LookupUnavailable(RuntimeError):
    """The facility lookup cannot answer (no Warehouse, connection down)."""


#: references -> {upper(reference): facility_code}; raises LookupUnavailable.
FacilityLookup = Callable[[Sequence[str]], Mapping[str, str]]


@dataclass
class Derived:
    """What the data says. ``fields`` are the fields this source speaks
    for: their earlier notes are replaced, even when nothing was found."""
    values: Dict[str, Any] = field(default_factory=dict)
    notes: List[Dict[str, Any]] = field(default_factory=list)
    fields: Set[str] = field(default_factory=set)

    def add(self, other: 'Derived') -> None:
        self.values.update(other.values)
        self.notes.extend(other.notes)
        self.fields.update(other.fields)


def max_taxa() -> int:
    from ckanext.rewi_schemas.warehouse.loader import MAX_TAXA
    return MAX_TAXA


# -- reading ------------------------------------------------------------------

def _scan(path: str, columns: Iterable[str]):
    """Yield ``{column: text}`` per row of a CSV file, for the columns that
    exist. Only the needed columns are kept, so large files stay cheap."""
    with open(path, newline='', encoding='utf-8-sig') as fh:
        reader = csv.reader(fh)
        header = next(reader, None) or []
        index = {name: header.index(name) for name in set(columns)
                 if name in header}
        if not index:
            return
        for row in reader:
            yield {name: (row[i].strip() if i < len(row) else '')
                   for name, i in index.items()}


def _float(text: str) -> Optional[float]:
    try:
        value = float(text)
    except (TypeError, ValueError):
        return None
    return value if value == value else None


def _date(text: str) -> Optional[str]:
    match = _DATE.match(text or '')
    return match.group(1) if match else None


def _codes(text: str, spec: Mapping[str, Any]) -> List[str]:
    """The facility references one cell names."""
    if not text:
        return []
    if spec.get('as') == 'eia':
        from ckanext.rewi_schemas.warehouse.facilities import eia_alias
        alias = eia_alias(text)
        return [alias] if alias else []
    pattern = spec.get('pattern')
    if not pattern:
        return [text.upper()]
    codes = []
    for match in re.finditer(pattern, text):
        if 'code' in match.groupdict():
            code = match.group('code')
        elif match.groups():
            code = match.group(1)
        else:
            code = match.group(0)
        if code and code.strip():
            codes.append(code.strip().upper())
    return codes


# -- deriving -------------------------------------------------------------------

def warehouse_lookup(references: Sequence[str]) -> Mapping[str, str]:
    """The default FacilityLookup: ``core.facility`` and its aliases through
    the ``loader`` role the ``evidence`` worker already holds."""
    from ckanext.rewi_schemas.warehouse import db, facilities
    try:
        engine = db.get_engine('loader')
        with engine.connect() as conn:
            return facilities.known_codes(conn, references)
    except db.WarehouseNotConfigured as exc:
        raise LookupUnavailable(str(exc))
    except Exception as exc:
        log.warning('Facility lookup failed', exc_info=True)
        raise LookupUnavailable(str(exc))


def note(field_name: str, kind: str, values: Sequence[Any] = ()
         ) -> Dict[str, Any]:
    values = list(values)
    note = {'field': field_name, 'kind': kind,
            'values': values[:MAX_NOTE_VALUES]}
    if len(values) > MAX_NOTE_VALUES:
        note['more'] = len(values) - MAX_NOTE_VALUES
    return note


def facilities_from_references(references: Iterable[str],
                               lookup: Optional[FacilityLookup]) -> Derived:
    """Known facility codes for the references, with a note for the rest."""
    out = Derived(fields={FACILITIES})
    references = sorted({r for r in references if r})
    if not references:
        return out
    try:
        known = (lookup or warehouse_lookup)(references)
    except LookupUnavailable:
        out.notes.append(note(FACILITIES, FACILITY_UNCHECKED))
        return out
    codes = sorted({known[r.upper()] for r in references
                    if known.get(r.upper())})
    unknown = [r for r in references if not known.get(r.upper())]
    if codes:
        out.values[FACILITIES] = codes
    if unknown:
        out.notes.append(note(FACILITIES, UNKNOWN_FACILITY, unknown))
    return out


def derive(ptype, paths: Mapping[str, str],
           lookup: Optional[FacilityLookup] = None,
           keys: Optional[Iterable[str]] = None) -> Derived:
    """Derive the fields ``ptype.derive`` names from local files.

    ``paths`` maps role -> local path of the validated file; a role without
    a readable local file is skipped. ``keys`` limits the ``derive:`` keys
    (the Warehouse write-back re-checks only ``rewi_facilities``).
    """
    specs = {key: spec for key, spec in (ptype.derive or {}).items()
             if keys is None or key in set(keys)}
    out = Derived()
    if not specs:
        return out
    columns: Dict[str, Set[str]] = {}
    for spec in specs.values():
        names = {spec.get(k) for k in ('lat', 'lon', 'field', 'start', 'end')}
        columns.setdefault(spec['resource'], set()).update(
            n for n in names if n)

    points: Set[tuple] = set()
    taxa: Set[str] = set()
    refs: Set[str] = set()
    span = {'start': None, 'end': None}
    readable: Set[str] = set()
    for role, wanted in columns.items():
        path = paths.get(role)
        if not path or not os.path.isfile(path):
            continue
        readable.add(role)
        try:
            for row in _scan(path, wanted):
                _visit(specs, role, row, points, taxa, refs, span)
        except (OSError, UnicodeDecodeError, csv.Error):
            log.warning('Cannot read %s for derived fields', path,
                        exc_info=True)

    def has(key):
        return key in specs and specs[key]['resource'] in readable

    if has('rewi_states'):
        from ckanext.rewi_schemas.access import geo
        out.fields.add(STATES)
        states = geo.states_for_points(points)
        if states:
            out.values[STATES] = states
    if has('rewi_taxa'):
        from ckanext.rewi_schemas.warehouse.taxa import clean_names
        out.fields.add(TAXA)
        names = clean_names(taxa)[:max_taxa()]
        if names:
            out.values[TAXA] = names
    if has('temporal'):
        out.fields.update([START, END])
        if span['start']:
            out.values[START] = span['start']
        if span['end']:
            out.values[END] = span['end']
    if has('rewi_facilities'):
        found = facilities_from_references(refs, lookup)
        spec = specs['rewi_facilities']
        protected = set(getattr(ptype, 'protected_fields', ()) or ())
        if (spec['resource'], spec['field']) in protected:
            # Publishing the link would reveal the protected value (a
            # seeded code such as SOL-CA-E65511 embeds the EIA number), so
            # the owner gets a suggestion instead (notes are owner-only).
            codes = found.values.pop(FACILITIES, None)
            if codes:
                found.notes.append(note(FACILITIES, SUGGESTED_FACILITY, codes))
        out.add(found)
    return out


def _visit(specs, role, row, points, taxa, refs, span) -> None:
    spec = specs.get('rewi_states')
    if spec and spec['resource'] == role:
        lat, lon = _float(row.get(spec['lat'])), _float(row.get(spec['lon']))
        if lat is not None and lon is not None and -90 <= lat <= 90 \
                and -180 <= lon <= 180:
            from ckanext.rewi_schemas.access.geo import POINT_DECIMALS
            points.add((round(lon, POINT_DECIMALS),
                        round(lat, POINT_DECIMALS)))
    spec = specs.get('rewi_taxa')
    if spec and spec['resource'] == role and row.get(spec['field']):
        taxa.add(row[spec['field']])
    spec = specs.get('temporal')
    if spec and spec['resource'] == role:
        start = _date(row.get(spec['start']))
        end = _date(row.get(spec.get('end') or spec['start'])) or start
        if start and (span['start'] is None or start < span['start']):
            span['start'] = start
        if end and (span['end'] is None or end > span['end']):
            span['end'] = end
    spec = specs.get('rewi_facilities')
    if spec and spec['resource'] == role:
        refs.update(_codes(row.get(spec['field']), spec))


# -- merging --------------------------------------------------------------------

def _load(value, default):
    if value in (None, ''):
        return default
    if isinstance(value, (dict, list)):
        return value
    try:
        loaded = json.loads(value)
    except (TypeError, ValueError):
        return default
    return loaded if isinstance(loaded, type(default)) else default


def _blank(value) -> bool:
    if value in (None, '', [], '[]'):
        return True
    return isinstance(value, str) and not value.strip()


def _items(field_name: str, value) -> List[str]:
    if isinstance(value, str):
        value = _load(value, [value]) if value.strip().startswith('[') \
            else [value]
    out = []
    for item in value or []:
        text = ' '.join(str(item).split())
        if field_name in UPPER_FIELDS:
            text = text.upper()
        if text and text not in out:
            out.append(text)
    return out


def list_values(field_name: str, value) -> List[str]:
    """A list field's values, from a list, a JSON list or one string
    (any form a save may carry before scheming's validator runs)."""
    return [] if _blank(value) else _items(field_name, value)


def _norm(field_name: str, value):
    if _blank(value):
        return None
    if field_name in LIST_FIELDS:
        return sorted(_items(field_name, value)) or None
    return str(value).strip()


def same(field_name: str, a, b) -> bool:
    return _norm(field_name, a) == _norm(field_name, b)


def record_of(pkg: Mapping[str, Any]) -> Dict[str, Any]:
    return _load(pkg.get(RECORD_FIELD), {})


def notes_of(pkg: Mapping[str, Any]) -> List[Dict[str, Any]]:
    return [n for n in _load(pkg.get(NOTES_FIELD), [])
            if isinstance(n, dict) and n.get('field')]


def derived_fields(pkg: Mapping[str, Any]) -> List[str]:
    """Fields whose current value is still the one derived from the data
    (the "filled from your data" markers)."""
    record = record_of(pkg)
    return [name for name in FIELDS if name in record
            and not _blank(pkg.get(name))
            and same(name, pkg.get(name), record[name])]


def disagreement(field_name: str, current, derived
                 ) -> Optional[Dict[str, Any]]:
    """A note when the data says more than the owner's value, else None."""
    if field_name in LIST_FIELDS:
        have = set(_items(field_name, current))
        extra = [v for v in _items(field_name, derived) if v not in have]
        return note(field_name, ALSO, extra) if extra else None
    current, derived = _norm(START, current), _norm(START, derived)
    if not current or not derived:
        return None
    if field_name == START and derived < current:
        return note(START, EARLIER, [derived])
    if field_name == END and derived > current:
        return note(END, LATER, [derived])
    return None


def merge(pkg: Mapping[str, Any], derived: Derived) -> Dict[str, Any]:
    """The fields to patch onto ``pkg`` (without ``id``); empty when
    nothing changes.

    For each field the source speaks for, with a value:

    - blank, or still equal to what was derived last time: write the new
      value and record it;
    - anything else is the owner's: leave it, forget the record, and note
      what the data adds (``disagreement``).

    A field the source found nothing for is left alone. Notes of the
    source's fields are replaced; others (another source's) are kept.
    """
    old_record = record_of(pkg)
    old_notes = notes_of(pkg)
    record = dict(old_record)
    notes = [n for n in old_notes if n['field'] not in derived.fields]
    notes.extend(n for n in derived.notes if n['field'] in derived.fields)
    patch: Dict[str, Any] = {}
    for name in FIELDS:
        if name not in derived.fields or _blank(derived.values.get(name)):
            continue
        new = derived.values[name]
        current = pkg.get(name)
        if _blank(current) or (name in record
                               and same(name, current, record[name])):
            if not same(name, current, new):
                patch[name] = new
            record[name] = new
            continue
        record.pop(name, None)
        note = disagreement(name, current, new)
        if note:
            notes.append(note)
    notes.sort(key=lambda n: (FIELDS.index(n['field'])
                              if n['field'] in FIELDS else len(FIELDS),
                              n.get('kind', '')))
    if record != old_record:
        patch[RECORD_FIELD] = json.dumps(record, sort_keys=True)
    if notes != old_notes:
        patch[NOTES_FIELD] = json.dumps(notes)
    return patch
