# encoding: utf-8
"""Write ``lineage.external_identifier`` rows in the Evidence Warehouse.

Harvest GUIDs, ``dct:identifier`` values and DOIs let the Warehouse (and
analysts) recognise the same study arriving from two catalogs
(architecture.md sections 1.3 and 9). The rows are written with the
Warehouse loader role (``wh_loader``), whose engine component ``warehouse``
provides in ``ckanext.rewi_schemas.warehouse.db``.

The Warehouse is derived data, so a missing or unreachable Warehouse must
never fail a harvest: when the engine cannot be obtained, or the table does
not exist yet, the write is logged and skipped and ``ckan rewi-warehouse
sync-catalog --full`` can recreate the rows later from CKAN.
"""
import importlib
import logging
from typing import Dict, Iterable, List, Optional

log = logging.getLogger(__name__)

# Where component ``warehouse`` keeps its engine accessors.
WAREHOUSE_DB_MODULE = 'ckanext.rewi_schemas.warehouse.db'
TABLE = 'lineage.external_identifier'
#: The schemes architecture.md section 1.3 allows.
SCHEMES = frozenset(['doi', 'dct_identifier', 'harvest_guid',
                     'movebank_study_id'])
VALUE_MAX = 2000


class Skipped(Exception):
    """The write was skipped; the message says why."""


def loader_engine():
    """The ``wh_loader`` SQLAlchemy engine, or None.

    Tries the names component ``warehouse`` may expose in warehouse/db.py,
    so this module works whichever accessor style that module settles on:
    ``loader_engine()``, ``get_loader_engine()``, ``get_engine('loader')``
    or ``engine('loader')``.
    """
    # import_module resolves through sys.modules by full dotted name. A
    # ``from package import db`` would instead read the attribute off an
    # already-imported warehouse package, so a module that was unloaded or
    # blocked (sys.modules entry None) would still be returned.
    try:
        db = importlib.import_module(WAREHOUSE_DB_MODULE)
    except Exception as exc:  # ImportError, or a config error at import
        log.debug('Warehouse db module unavailable: %s', exc)
        return None
    for name in ('loader_engine', 'get_loader_engine'):
        accessor = getattr(db, name, None)
        if callable(accessor):
            return accessor()
    for name in ('get_engine', 'engine'):
        accessor = getattr(db, name, None)
        if callable(accessor):
            return accessor('loader')
    return None


def clean_rows(rows: Iterable[Dict[str, str]]) -> List[Dict[str, str]]:
    """Validated, de-duplicated ``{'scheme', 'value'}`` rows.

    Raises ValueError for an unknown scheme: a typo would otherwise write
    identifiers nobody ever looks up.
    """
    out: List[Dict[str, str]] = []
    for row in rows or []:
        scheme = (row.get('scheme') or '').strip()
        value = (str(row.get('value') or '')).strip()
        if scheme not in SCHEMES:
            raise ValueError('Unknown identifier scheme {!r}; expected one of '
                             '{}'.format(scheme, ', '.join(sorted(SCHEMES))))
        if not value:
            continue
        if len(value) > VALUE_MAX:
            raise ValueError('Identifier longer than {} characters'.format(
                VALUE_MAX))
        item = {'scheme': scheme, 'value': value}
        if item not in out:
            out.append(item)
    return out


def replace_identifiers(package_id: str, rows: List[Dict[str, str]],
                        schemes: Optional[Iterable[str]] = None,
                        engine=None) -> int:
    """Make the package's rows for ``schemes`` equal ``rows``.

    ``schemes`` defaults to the schemes present in ``rows`` plus the three
    harvest schemes, so an identifier that disappeared at the source is
    removed too. Runs in one transaction. Returns the number of rows
    written; raises Skipped when the Warehouse is unavailable.
    """
    from sqlalchemy import bindparam, text
    from sqlalchemy.exc import SQLAlchemyError

    engine = engine if engine is not None else loader_engine()
    if engine is None:
        raise Skipped('no Warehouse loader engine configured')
    default = {'doi', 'dct_identifier', 'harvest_guid'}
    schemes = sorted((default if schemes is None else set(schemes))
                     | {r['scheme'] for r in rows})
    delete = text(
        'DELETE FROM {} WHERE package_id = CAST(:package_id AS uuid) '
        'AND scheme IN :schemes'.format(TABLE)
    ).bindparams(bindparam('schemes', expanding=True))
    insert = text(
        'INSERT INTO {} (package_id, scheme, value) '
        'VALUES (CAST(:package_id AS uuid), :scheme, :value)'.format(TABLE))
    try:
        with engine.begin() as conn:
            conn.execute(delete, {'package_id': package_id,
                                  'schemes': schemes})
            for row in rows:
                conn.execute(insert, {'package_id': package_id,
                                      'scheme': row['scheme'],
                                      'value': row['value']})
    except SQLAlchemyError as exc:
        raise Skipped('Warehouse write failed: {}'.format(
            str(exc).splitlines()[0])) from exc
    return len(rows)
