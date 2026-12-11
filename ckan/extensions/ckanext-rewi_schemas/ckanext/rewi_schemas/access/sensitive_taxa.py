# encoding: utf-8
"""REWI's list of sensitive taxa: taxa whose exact locations must not be
published (docs/developer/study-area-plan.md, client decision 6, built
2026-12-08).

A dataset whose ``rewi_taxa`` name a listed taxon may not use the
``exact`` location precision (``validators.rewi_generalize_spatial``): a
person's save is refused, and pipeline and harvest writes are coarsened to
``county`` with an owner-only note.

The list is ``core/vocabularies/sensitive-taxa.csv`` of the REWI portal
standards, maintained by REWI scientists, with the columns
``scientificName,taxonRank,reason,status,addedInVersion``. The vendor
script (ckan/tools/vendor_rewi_standards.py) copies the core vocabularies
into the solar observational package type, so that is where the portal reads it
from, for every dataset whatever its type. ``rewi.sensitive_taxa.path``
points elsewhere (tests, or a deployment that keeps a newer list).

Matching ignores case and repeated spaces:

- a ``genus`` row covers every name whose first word is the genus;
- a ``species`` or ``subspecies`` row covers the name itself and every
  longer name that starts with it (subspecies, varieties, an author);
- any other rank matches the name exactly;
- ``deprecated`` rows are ignored.

The file is read again when it changes. A list that cannot be read is an
error (:class:`ListUnavailable`), never an empty list: the validators then
treat exact as unavailable, so a broken path cannot open the gate.
"""
import csv
import logging
import os
import threading
from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Optional, Tuple

log = logging.getLogger(__name__)

CONFIG_KEY = 'rewi.sensitive_taxa.path'
HERE = os.path.dirname(os.path.abspath(__file__))
#: Where the vendor script puts the standards' core vocabularies.
DEFAULT_PATH = os.path.join(
    os.path.dirname(HERE), 'package_types', 'rewi_solar_observational_1_0_0',
    'vocabularies', 'sensitive-taxa.csv')

GENUS = 'genus'
#: Ranks whose row also covers longer names (infraspecific ones).
PREFIX_RANKS = ('species', 'subspecies')
DEPRECATED = 'deprecated'


class ListUnavailable(RuntimeError):
    """The sensitive-taxa list could not be read."""


@dataclass(frozen=True)
class Entry:
    name: str
    rank: str
    reason: str = ''


def _norm(text: Any) -> str:
    return ' '.join(str(text or '').split()).lower()


def path() -> str:
    """The list in use: ``rewi.sensitive_taxa.path``, or the vendored one."""
    try:
        from ckan.plugins import toolkit
        configured = toolkit.config.get(CONFIG_KEY)
    except Exception:  # no CKAN config (pure-Python tests)
        configured = None
    return str(configured).strip() if configured else DEFAULT_PATH


_cache: Dict[str, Tuple[Tuple[int, int], List[Entry]]] = {}
_lock = threading.Lock()


def read(csv_path: str) -> List[Entry]:
    """The active rows of one list file. Raises ListUnavailable."""
    try:
        with open(csv_path, newline='', encoding='utf-8-sig') as fh:
            reader = csv.DictReader(fh)
            if 'scientificName' not in (reader.fieldnames or []):
                raise ListUnavailable(
                    '{} has no scientificName column'.format(csv_path))
            entries = []
            for row in reader:
                name = _norm(row.get('scientificName'))
                if not name or _norm(row.get('status')) == DEPRECATED:
                    continue
                entries.append(Entry(name=name,
                                     rank=_norm(row.get('taxonRank')),
                                     reason=(row.get('reason') or '').strip()))
            return entries
    except (OSError, UnicodeDecodeError, csv.Error) as exc:
        raise ListUnavailable('{}: {}'.format(csv_path, exc)) from None


def entries(csv_path: Optional[str] = None) -> List[Entry]:
    """The active rows of the list in use, re-read when the file changes.
    Raises ListUnavailable."""
    csv_path = csv_path or path()
    try:
        stat = os.stat(csv_path)
    except OSError as exc:
        log.error('Sensitive-taxa list unavailable: %s', exc)
        raise ListUnavailable('{}: {}'.format(csv_path, exc)) from None
    stamp = (stat.st_mtime_ns, stat.st_size)
    with _lock:
        cached = _cache.get(csv_path)
        if cached and cached[0] == stamp:
            return cached[1]
    try:
        rows = read(csv_path)
    except ListUnavailable:
        log.error('Sensitive-taxa list unavailable: %s', csv_path,
                  exc_info=True)
        raise
    with _lock:
        _cache[csv_path] = (stamp, rows)
    return rows


def covers(entry: Entry, taxon: str) -> bool:
    """Whether a list row covers one taxon name (already normalised)."""
    if not taxon:
        return False
    if entry.rank == GENUS:
        return taxon.split(' ', 1)[0] == entry.name
    if entry.rank in PREFIX_RANKS:
        return taxon == entry.name or taxon.startswith(entry.name + ' ')
    return taxon == entry.name


def matches(taxa: Iterable[Any], rows: Optional[List[Entry]] = None
            ) -> List[str]:
    """The given taxon names (as given) that the list covers, in order.
    Raises ListUnavailable when the list cannot be read and there are
    taxa to check."""
    names = []
    for taxon in taxa or []:
        text = ' '.join(str(taxon or '').split())
        if text and text not in names:
            names.append(text)
    if not names:
        return []
    rows = entries() if rows is None else rows
    return [name for name in names
            if any(covers(entry, _norm(name)) for entry in rows)]
