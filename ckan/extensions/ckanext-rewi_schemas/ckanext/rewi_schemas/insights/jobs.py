# encoding: utf-8
"""Background work of the insights component.

``refresh_marts`` is the job component warehouse enqueues on queue
``evidence`` with the debounced id ``rewi-marts`` after every load,
retraction, and change of a dataset's tier or aggregate-use flag
(``warehouse.config.MARTS_JOB``); cron also runs it nightly through
``ckan rewi-insights refresh-marts`` (architecture.md 12.3).

It connects as wh_owner (``rewi.warehouse.owner_url``): only the owner of a
materialized view may refresh it, and only the owner can read the fact
tables under row security (the ``analyst_read`` policy names wh_owner).
"""
import logging
from typing import Any, Dict

from ckanext.rewi_schemas.insights import cache, marts
from ckanext.rewi_schemas.insights import config as cfg

log = logging.getLogger(__name__)


def _owner_engine():
    from ckanext.rewi_schemas.warehouse import db
    return db.get_engine('owner')


def refresh_marts(recreate: bool = False,
                  only_if_stale: bool = False) -> Dict[str, Any]:
    """Refresh every mart CONCURRENTLY, in dependency order, as wh_owner.

    Builds them first when they are missing or were built from other SQL or
    thresholds (see ``marts.refresh``), then starts a new cache generation
    so the pages show the new numbers at once.

    :returns: ``{action, views, seconds, sql_hash, reason}``
    """
    result = marts.refresh(_owner_engine(), cfg.settings(), recreate=recreate,
                           only_if_stale=only_if_stale)
    if result.action == 'none':
        return {'action': 'none', 'views': [], 'seconds': {},
                'sql_hash': result.sql_hash, 'reason': result.reason}
    cache.invalidate()
    log.info('Insights marts %s: %s', result.action,
             result.reason or ', '.join(result.views))
    return {'action': result.action, 'views': result.views,
            'seconds': result.seconds, 'sql_hash': result.sql_hash,
            'reason': result.reason}
