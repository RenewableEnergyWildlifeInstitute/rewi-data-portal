# encoding: utf-8
"""SQLAlchemy engines for the Evidence Warehouse, one per database role.

====== ============= =====================================================
name   role          used by
====== ============= =====================================================
owner  wh_owner      alembic (``ckan rewi-warehouse upgrade``) only
loader wh_loader     ckan-worker-evidence (promotion), the catalog mirror,
                     component dcat's lineage.external_identifier writes
mart   wh_mart       CKAN web: facility autocomplete, insights marts
dossier wh_dossier   CKAN web: the sysadmin facility dossier
====== ============= =====================================================

URLs come from ``rewi.warehouse.<name>_url`` (40-warehouse.ini, resolved
from CKAN_REWI_WH_* environment variables). Engines are created lazily and
cached per URL, so a process that never touches the Warehouse never opens a
connection, and tests that switch URLs get fresh engines.

The read-only roles get a statement timeout on every connection (the
dossier's 30 s promise, architecture.md 1.5), in addition to the role
settings made by deploy/postgres/initdb/30_evidence.sql.
"""
import logging
import threading
from typing import Dict, Optional

import sqlalchemy as sa

from ckanext.rewi_schemas.warehouse import config as wh_config

log = logging.getLogger(__name__)

NAMES = tuple(wh_config.URL_KEYS)
READ_ONLY = frozenset(['mart', 'dossier'])

_lock = threading.Lock()
_engines: Dict[str, sa.engine.Engine] = {}


class WarehouseNotConfigured(RuntimeError):
    """No URL is configured for the requested role."""


def create_engine_for(url: str, name: str = 'loader',
                      statement_timeout_ms: Optional[int] = None
                      ) -> sa.engine.Engine:
    """An engine for ``url``; read-only roles get a statement timeout."""
    connect_args = {'application_name': 'rewi-warehouse-{}'.format(name)}
    if name in READ_ONLY:
        timeout = statement_timeout_ms or wh_config.DEFAULTS[
            wh_config.PREFIX + 'statement_timeout_ms']
        connect_args['options'] = '-c statement_timeout={:d}'.format(
            int(timeout))
    return sa.create_engine(url, pool_pre_ping=True, pool_size=3,
                            max_overflow=5, connect_args=connect_args)


def get_engine(name: str = 'loader') -> sa.engine.Engine:
    """The cached engine for role ``name``.

    Raises WarehouseNotConfigured when its URL is empty, so callers can tell
    "no Warehouse here" (tests, a CKAN without the stack) from a real error.
    """
    if name not in NAMES:
        raise ValueError('Unknown Warehouse role {!r}'.format(name))
    url = wh_config.url(name)
    if not url:
        raise WarehouseNotConfigured(
            '{} is not set'.format(wh_config.URL_KEYS[name]))
    key = '{}|{}'.format(name, url)
    with _lock:
        engine = _engines.get(key)
        if engine is None:
            timeout = None
            if name in READ_ONLY:
                timeout = wh_config.int_option(
                    wh_config.PREFIX + 'statement_timeout_ms')
            engine = create_engine_for(url, name, timeout)
            _engines[key] = engine
        return engine


def _optional(name: str) -> Optional[sa.engine.Engine]:
    try:
        return get_engine(name)
    except WarehouseNotConfigured:
        return None


# The accessors below return None when the role has no URL, which is what
# optional callers (component dcat's lineage writes, the catalog mirror in a
# CKAN without the Warehouse) want. Code that needs the Warehouse calls
# get_engine() and gets WarehouseNotConfigured instead.

def owner_engine() -> Optional[sa.engine.Engine]:
    return _optional('owner')


def loader_engine() -> Optional[sa.engine.Engine]:
    return _optional('loader')


def mart_engine() -> Optional[sa.engine.Engine]:
    return _optional('mart')


def dossier_engine() -> Optional[sa.engine.Engine]:
    return _optional('dossier')


def is_configured(name: str = 'loader') -> bool:
    try:
        return bool(wh_config.url(name))
    except Exception:  # CKAN config not initialised
        return False


def dispose_all() -> None:
    """Close every pooled connection (tests; after a fork)."""
    with _lock:
        for engine in _engines.values():
            engine.dispose()
        _engines.clear()
