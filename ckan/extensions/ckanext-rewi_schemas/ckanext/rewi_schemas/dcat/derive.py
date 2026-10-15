# encoding: utf-8
"""Derive ``rewi_states`` and ``rewi_taxa`` from harvested metadata (R14).

External catalogs describe coverage as free text, codes or URIs
(``dct:spatial "Travis County, Texas"``, ``"US-TX"``, ``"48453"``) and list
species among ordinary keywords. The portal's facets and coverage map need
two-letter state codes and scientific names, so harvesting normalises both
here. Everything is plain Python: the rules are tested without CKAN and run
identically for the RDF harvester (``after_parsing``) and the DCAT-US
``data.json`` harvester (the chained ``package_create``).

The rules are deliberately conservative. A missed state or taxon only means
a harvested record is missing from one facet; a wrong one would put it on
the coverage map in the wrong place. Hence:

- two-letter codes are accepted only in unambiguous positions (the whole
  value, ``US-TX``, ``US.TX`` or after a comma, upper case only), so the
  words "in", "or" and "me" never become Indiana, Oregon and Maine;
- FIPS codes are accepted as a whole value (2-digit state or 5-digit
  county), after an explicit ``fips`` marker, or as the last path segment of
  a census.gov URI;
- a keyword is a taxon only if it is explicitly prefixed (``taxon:``,
  ``species:``, ``scientificName:``) or is a well-formed binomial or
  trinomial that does not look like an English phrase.
"""
import re
from collections import OrderedDict
from typing import Dict, Iterable, List, NamedTuple, Optional


class State(NamedTuple):
    code: str   # USPS code, the value stored in rewi_states
    fips: str   # 2-digit Census FIPS code
    name: str


#: States, DC and the inhabited territories, by USPS code. FIPS codes are
#: the Census Bureau's (note the gaps at 03, 07, 14, 43 and 52).
STATES: Dict[str, State] = OrderedDict((s.code, s) for s in [
    State('AL', '01', 'Alabama'), State('AK', '02', 'Alaska'),
    State('AZ', '04', 'Arizona'), State('AR', '05', 'Arkansas'),
    State('CA', '06', 'California'), State('CO', '08', 'Colorado'),
    State('CT', '09', 'Connecticut'), State('DE', '10', 'Delaware'),
    State('DC', '11', 'District of Columbia'), State('FL', '12', 'Florida'),
    State('GA', '13', 'Georgia'), State('HI', '15', 'Hawaii'),
    State('ID', '16', 'Idaho'), State('IL', '17', 'Illinois'),
    State('IN', '18', 'Indiana'), State('IA', '19', 'Iowa'),
    State('KS', '20', 'Kansas'), State('KY', '21', 'Kentucky'),
    State('LA', '22', 'Louisiana'), State('ME', '23', 'Maine'),
    State('MD', '24', 'Maryland'), State('MA', '25', 'Massachusetts'),
    State('MI', '26', 'Michigan'), State('MN', '27', 'Minnesota'),
    State('MS', '28', 'Mississippi'), State('MO', '29', 'Missouri'),
    State('MT', '30', 'Montana'), State('NE', '31', 'Nebraska'),
    State('NV', '32', 'Nevada'), State('NH', '33', 'New Hampshire'),
    State('NJ', '34', 'New Jersey'), State('NM', '35', 'New Mexico'),
    State('NY', '36', 'New York'), State('NC', '37', 'North Carolina'),
    State('ND', '38', 'North Dakota'), State('OH', '39', 'Ohio'),
    State('OK', '40', 'Oklahoma'), State('OR', '41', 'Oregon'),
    State('PA', '42', 'Pennsylvania'), State('RI', '44', 'Rhode Island'),
    State('SC', '45', 'South Carolina'), State('SD', '46', 'South Dakota'),
    State('TN', '47', 'Tennessee'), State('TX', '48', 'Texas'),
    State('UT', '49', 'Utah'), State('VT', '50', 'Vermont'),
    State('VA', '51', 'Virginia'), State('WA', '53', 'Washington'),
    State('WV', '54', 'West Virginia'), State('WI', '55', 'Wisconsin'),
    State('WY', '56', 'Wyoming'), State('AS', '60', 'American Samoa'),
    State('GU', '66', 'Guam'), State('MP', '69', 'Northern Mariana Islands'),
    State('PR', '72', 'Puerto Rico'), State('VI', '78', 'U.S. Virgin Islands'),
])

BY_FIPS: Dict[str, State] = {s.fips: s for s in STATES.values()}

#: Name variants beyond the official names, mapped to USPS codes. "Washington"
#: alone means the state; the DC spellings are matched first because the
#: longest name always wins (see _NAME_RE).
_NAME_ALIASES = {
    'Washington, D.C.': 'DC', 'Washington D.C.': 'DC', 'Washington, DC': 'DC',
    'Washington DC': 'DC', 'US Virgin Islands': 'VI', 'Virgin Islands': 'VI',
    'Commonwealth of Puerto Rico': 'PR',
}


def _name_table() -> Dict[str, str]:
    table = {s.name.lower(): s.code for s in STATES.values()}
    table.update({k.lower(): v for k, v in _NAME_ALIASES.items()})
    return table


_NAMES = _name_table()
#: Longest names first, so "West Virginia" is consumed before "Virginia" and
#: "Washington, DC" before "Washington". Word boundaries keep "Kansas" out of
#: "Arkansas".
_NAME_RE = re.compile(
    r'(?<![\w])(' + '|'.join(re.escape(n) for n in sorted(
        _NAMES, key=len, reverse=True)) + r')(?![\w])',
    re.IGNORECASE)

_ISO_RE = re.compile(r'\bUS[-.]([A-Z]{2})\b')
_AFTER_COMMA_RE = re.compile(r',\s*([A-Z]{2})(?=\s*(?:$|[,;)]|\d{5}\b|USA?\b))')
_CITY_AFTER_RE = re.compile(r'\s+(?:City|Beach|Springs)\b')
_FIPS_MARKER_RE = re.compile(r'fips\W{0,3}(\d{5}|\d{2})(?!\d)', re.IGNORECASE)
_DIGITS_RE = re.compile(r'^\s*(\d{5}|\d{2})\s*$')
_CENSUS_URI_RE = re.compile(r'census\.gov/.*?(\d{5}|\d{2})/?$', re.IGNORECASE)


def _state_for_fips(digits: str) -> Optional[State]:
    """A 2-digit state or 5-digit county FIPS code -> its state."""
    return BY_FIPS.get(digits[:2])


def states_in_value(value: Optional[str]) -> List[str]:
    """USPS codes found in one dct:spatial value (text, code or URI).

    Order follows first appearance; duplicates are dropped.
    """
    found: List[str] = []

    def add(code):
        if code in STATES and code not in found:
            found.append(code)

    if not value:
        return found
    text = str(value).strip()
    if text.upper() == text and text in STATES:
        add(text)
        return found
    match = _DIGITS_RE.match(text)
    if match:
        state = _state_for_fips(match.group(1))
        if state:
            add(state.code)
        return found
    if text.lower().startswith(('http://', 'https://')):
        match = _CENSUS_URI_RE.search(text)
        if match and _state_for_fips(match.group(1)):
            add(_state_for_fips(match.group(1)).code)
        for match in _ISO_RE.finditer(text):
            add(match.group(1))
        return found
    for match in _FIPS_MARKER_RE.finditer(text):
        state = _state_for_fips(match.group(1))
        if state:
            add(state.code)
    for match in _ISO_RE.finditer(text):
        add(match.group(1))
    for match in _AFTER_COMMA_RE.finditer(text):
        add(match.group(1))
    for match in _NAME_RE.finditer(text):
        code = _NAMES[match.group(1).lower()]
        # "Kansas City, MO", "Virginia Beach", "Texas City": a city named
        # after a state says nothing about that state. New York City is in
        # New York.
        if code != 'NY' and _CITY_AFTER_RE.match(text, match.end()):
            continue
        add(code)
    return found


def states_from_values(values: Iterable[Optional[str]]) -> List[str]:
    """USPS codes found in any of ``values``, in first-seen order."""
    found: List[str] = []
    for value in values:
        for code in states_in_value(value):
            if code not in found:
                found.append(code)
    return found


def state(code: str) -> Optional[State]:
    return STATES.get((code or '').strip().upper())


# -- taxa ---------------------------------------------------------------------

_PREFIX_RE = re.compile(
    r'^\s*(?:taxon|species|scientific[ _]?name|sciname)\s*[:=]\s*(.+?)\s*$',
    re.IGNORECASE)
#: Genus + epithet (+ optional infraspecific epithet, with or without a
#: rank marker). Genus: capitalised, letters only. Epithets: lower case.
_BINOMIAL_RE = re.compile(
    r'^([A-Z][a-z]{2,})\s+([a-z][a-z-]{2,})'
    r'(?:\s+(?:(?:subsp|ssp|var)\.\s+)?([a-z][a-z-]{2,}))?$')
#: Endings that mark an English word rather than a Latin epithet
#: ("monitoring", "migration", "surveys", "management", "energy").
_ENGLISH_SUFFIXES = (
    'ing', 'tion', 'sion', 'ment', 'ness', 'ity', 'ies', 'ers', 'ors',
    'ism', 'ist', 'ics', 'ogy', 'ance', 'ence', 'ship', 'ful', 'less',
    'ly', 'ed', 'gy', 'ys', 'ps', 'ts', 'ds', 'ks', 'ry', 'cy',
)
#: Capitalised first words that start ordinary keyword phrases in wildlife
#: and energy catalogs. A genus is never one of these.
_STOP_GENERA = frozenset("""
    acoustic agricultural animal animals annual aquatic area avian bat bats
    biodiversity bird birds camera carbon climate coastal conservation
    data deer desert ecological ecology elk energy environmental federal
    field fish forest grassland habitat insect insects land landscape
    large live mammal mammals marine migratory national natural nest open
    plant plants pollinator pollinators population prairie protected
    public rangeland raptor raptors remote sage small soil solar species
    state survey terrestrial threatened trail tree trees united urban
    vegetation water wetland wild wildlife wind
""".split())
_STOP_EPITHETS = frozenset("""
    data area areas use cover change study project trap traps site sites
    count counts survey map maps plan range zone farm farms park parks
    habitat browse carcass nest roost corridor fence abundance presence
    absence the and for with from data-set dataset datasets
""".split())


def taxon_from_keyword(keyword: Optional[str]) -> Optional[str]:
    """The scientific name a keyword stands for, or None."""
    if not keyword:
        return None
    text = ' '.join(str(keyword).split())
    match = _PREFIX_RE.match(text)
    if match:
        return match.group(1)
    match = _BINOMIAL_RE.match(text)
    if not match:
        return None
    genus, epithet, infra = match.groups()
    if genus.lower() in _STOP_GENERA:
        return None
    for word in (epithet, infra):
        if word is None:
            continue
        if word in _STOP_EPITHETS or word.endswith(_ENGLISH_SUFFIXES):
            return None
    return text


def taxa_from_keywords(keywords: Iterable[Optional[str]]) -> List[str]:
    """Scientific names among ``keywords``, in first-seen order."""
    found: List[str] = []
    for keyword in keywords:
        name = taxon_from_keyword(keyword)
        if name and name not in found:
            found.append(name)
    return found


# -- identifiers ----------------------------------------------------------------

_DOI_RE = re.compile(r'(10\.\d{4,9}/[^\s"<>]+)', re.IGNORECASE)


def doi_in(value: Optional[str]) -> Optional[str]:
    """The DOI in ``value`` (bare, ``doi:``, doi.org URL), lower-cased.

    DOIs are case-insensitive by definition, so lower case is the canonical
    form used for matching and storage.
    """
    if not value:
        return None
    match = _DOI_RE.search(str(value))
    if not match:
        return None
    return match.group(1).rstrip('.,;)').lower()
