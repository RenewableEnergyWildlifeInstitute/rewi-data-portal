# encoding: utf-8
"""Taxon names resolved against the GBIF backbone, cached in core.taxon.

Every distinct verbatim name a load brings (Camtrap ``scientificName``,
Movebank ``animal-taxon``) is looked up once in ``core.taxon_match``. Names
not seen before are sent to the GBIF species match API
(``rewi.warehouse.gbif_match_url``, default
https://api.gbif.org/v1/species/match); the matched backbone usage is
stored in ``core.taxon`` keyed by its GBIF key, and the verbatim name ->
taxon link in ``core.taxon_match``, including names GBIF could not match,
so they are not asked again.

A network failure never fails a load: the name keeps ``taxon_id NULL`` and
its verbatim text, and is not cached, so the next load asks again
(architecture.md 1.3).
"""
import json
import logging
import urllib.parse
import urllib.request
from typing import Callable, Dict, Iterable, Optional

import sqlalchemy as sa

log = logging.getLogger(__name__)

#: GBIF match types accepted as a resolution. HIGHERRANK (only the genus or
#: family matched) is kept: it still places the record in the taxonomy.
ACCEPTED_MATCH_TYPES = frozenset(['EXACT', 'FUZZY', 'HIGHERRANK'])
MIN_CONFIDENCE = 80


def gbif_fetcher(url: str, timeout: int = 10) -> Callable[[str], Optional[dict]]:
    """A function name -> GBIF match JSON (None on a network error)."""
    def fetch(name: str) -> Optional[dict]:
        query = urllib.parse.urlencode({'name': name, 'verbose': 'false'})
        request = urllib.request.Request(
            '{}?{}'.format(url, query),
            headers={'User-Agent': 'rewi-data-portal (wildlife evidence '
                                   'warehouse)', 'Accept': 'application/json'})
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return json.loads(response.read().decode('utf-8'))
        except Exception as exc:  # network, HTTP or JSON errors alike
            log.warning('GBIF match failed for %r: %s', name, exc)
            return None
    return fetch


def parse_match(data: dict) -> Optional[dict]:
    """core.taxon values from a GBIF match response, or None for no match.

    A synonym is resolved to its accepted species when GBIF says which it
    is (``speciesKey`` / ``species`` at species rank).
    """
    if not data or data.get('matchType') not in ACCEPTED_MATCH_TYPES:
        return None
    if (data.get('confidence') or 0) < MIN_CONFIDENCE:
        return None
    key = data.get('usageKey')
    name = data.get('canonicalName') or data.get('scientificName')
    rank = (data.get('rank') or '').lower() or None
    if data.get('status') == 'SYNONYM' and data.get('speciesKey') \
            and data.get('species') and rank == 'species':
        key, name = data['speciesKey'], data['species']
    elif data.get('acceptedUsageKey'):
        key = data['acceptedUsageKey']
    if not key or not name:
        return None
    return {
        'gbif_key': int(key),
        'scientific_name': name,
        'rank': rank,
        'kingdom': data.get('kingdom'),
        'class': data.get('class'),
        'order': data.get('order'),
        'family': data.get('family'),
        'match_type': data.get('matchType'),
        'confidence': data.get('confidence'),
    }


_UPSERT_TAXON = sa.text(
    'INSERT INTO core.taxon (scientific_name, rank, gbif_key, kingdom, '
    'class, "order", family) VALUES (:scientific_name, :rank, :gbif_key, '
    ':kingdom, :class, :order, :family) '
    'ON CONFLICT (gbif_key) DO UPDATE SET scientific_name = '
    'EXCLUDED.scientific_name, rank = EXCLUDED.rank, kingdom = '
    'EXCLUDED.kingdom, class = EXCLUDED.class, "order" = EXCLUDED."order", '
    'family = EXCLUDED.family, matched_at = now() RETURNING taxon_id')

_UPSERT_MATCH = sa.text(
    'INSERT INTO core.taxon_match (verbatim_name, taxon_id, match_type, '
    'confidence) VALUES (:name, :taxon_id, :match_type, :confidence) '
    'ON CONFLICT (verbatim_name) DO UPDATE SET taxon_id = EXCLUDED.taxon_id, '
    'match_type = EXCLUDED.match_type, confidence = EXCLUDED.confidence, '
    'matched_at = now()')


def clean_names(names: Iterable[Optional[str]]) -> list:
    return sorted({' '.join(str(n).split()) for n in names
                   if n is not None and str(n).strip()})


def resolve(engine, names: Iterable[Optional[str]],
            fetch: Optional[Callable[[str], Optional[dict]]]
            ) -> Dict[str, Optional[int]]:
    """verbatim name -> taxon_id (None when unknown) for every name.

    ``fetch`` is None when GBIF lookups are disabled: cached matches are
    still used. Each new match is committed on its own, outside the load
    transaction, so a cache entry survives a failed load.
    """
    wanted = clean_names(names)
    if not wanted:
        return {}
    with engine.connect() as conn:
        cached = dict(conn.execute(sa.text(
            'SELECT verbatim_name, taxon_id FROM core.taxon_match '
            'WHERE verbatim_name = ANY(:names)'), {'names': wanted}).fetchall())
    result: Dict[str, Optional[int]] = {name: cached.get(name)
                                        for name in wanted}
    if fetch is None:
        return result
    for name in wanted:
        if name in cached:
            continue
        data = fetch(name)
        if data is None:
            continue  # network trouble: try again next load
        parsed = parse_match(data)
        with engine.begin() as conn:
            taxon_id = None
            if parsed is not None:
                taxon_id = conn.execute(_UPSERT_TAXON, parsed).scalar()
            conn.execute(_UPSERT_MATCH, {
                'name': name, 'taxon_id': taxon_id,
                'match_type': (parsed or {}).get('match_type')
                or data.get('matchType') or 'NONE',
                'confidence': (parsed or {}).get('confidence')
                or data.get('confidence')})
        result[name] = taxon_id
    return result


def write_temp_table(conn, mapping: Dict[str, Optional[int]],
                     name: str = '_rewi_taxa') -> str:
    """``pg_temp._rewi_taxa(verbatim_name, taxon_id)`` for mapping joins.
    Mappings normalise whitespace the same way (see :func:`clean_names`)."""
    qualified = 'pg_temp.{}'.format(name)
    conn.execute(sa.text('DROP TABLE IF EXISTS {}'.format(qualified)))
    conn.execute(sa.text(
        'CREATE TEMP TABLE {} (verbatim_name text PRIMARY KEY, taxon_id '
        'bigint) ON COMMIT DROP'.format(name)))
    if mapping:
        names = sorted(mapping)
        conn.execute(sa.text(
            'INSERT INTO {} SELECT * FROM unnest(CAST(:a AS text[]), '
            'CAST(:b AS bigint[]))'.format(qualified)),
            {'a': names, 'b': [mapping[n] for n in names]})
    return qualified


#: SQL normalising a verbatim name like clean_names (for joins).
def normalised(column: str) -> str:
    return "nullif(regexp_replace(btrim({}), '\\s+', ' ', 'g'), '')".format(
        column)
