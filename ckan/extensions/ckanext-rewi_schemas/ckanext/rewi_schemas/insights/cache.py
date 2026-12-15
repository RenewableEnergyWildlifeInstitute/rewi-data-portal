# encoding: utf-8
"""The Redis cache in front of the insights actions (architecture.md 10.1).

Results are kept for ``rewi.insights.cache_seconds`` (600 s), keyed by
action name and parameters. Two rules keep it from ever serving something
it should not:

- only results that are the same for every caller who may see them are
  cached. The actions cache their Warehouse reads (identical for everyone
  allowed to call the action) and compute anything that depends on the
  caller (the organization dashboard's request queues, for instance) live;
- a refresh of the marts bumps a generation number that is part of every
  key, so new numbers show up at once instead of after the TTL.

Redis being down, or a value that does not serialise, only means the work
is done again: the cache never makes an action fail.
"""
import hashlib
import json
import logging
from typing import Any, Callable, Dict, Optional

log = logging.getLogger(__name__)

PREFIX = 'rewi:insights'


def _redis():
    from ckan.lib.redis import connect_to_redis
    return connect_to_redis()


def _site_id() -> str:
    try:
        from ckan.plugins import toolkit
        return toolkit.config.get('ckan.site_id') or 'default'
    except Exception:  # noqa: BLE001 - no CKAN config (unit tests)
        return 'default'


def _ttl() -> int:
    from ckanext.rewi_schemas.insights import config as cfg
    try:
        return cfg.settings().cache_seconds
    except Exception:  # noqa: BLE001 - no CKAN config (unit tests)
        return 0


def generation_key(site_id: Optional[str] = None) -> str:
    return '{}:{}:generation'.format(PREFIX, site_id or _site_id())


def cache_key(action: str, params: Dict[str, Any], generation: int = 0,
              site_id: Optional[str] = None) -> str:
    """A stable key: parameter order and types do not matter."""
    canonical = json.dumps({str(k): ('' if v is None else str(v))
                            for k, v in (params or {}).items()},
                           sort_keys=True)
    digest = hashlib.sha1(canonical.encode('utf-8')).hexdigest()
    return '{}:{}:{}:{}:{}'.format(PREFIX, site_id or _site_id(),
                                   generation, action, digest)


def jsonable(value: Any) -> Any:
    """``value`` as plain JSON types (dates and Decimals become strings or
    numbers), so a cached and a fresh result look exactly alike."""
    def default(obj):
        try:
            from decimal import Decimal
            if isinstance(obj, Decimal):
                return int(obj) if obj == obj.to_integral_value() \
                    else float(obj)
        except Exception:  # noqa: BLE001
            pass
        return str(obj)
    return json.loads(json.dumps(value, default=default))


def _generation(conn) -> int:
    try:
        return int(conn.get(generation_key()) or 0)
    except (TypeError, ValueError):
        return 0


def cached(action: str, params: Dict[str, Any], compute: Callable[[], Any],
           ttl: Optional[int] = None,
           cacheable: Callable[[Any], bool] = lambda value: True) -> Any:
    """``compute()``'s result, from Redis when a fresh copy is there.

    :param cacheable: results for which it returns False (e.g. "the marts
        are not built yet") are returned but not stored, so the page does
        not keep saying so for ten minutes after the first refresh.
    """
    ttl = _ttl() if ttl is None else ttl
    if ttl <= 0:
        return jsonable(compute())
    conn = key = None
    try:
        conn = _redis()
        key = cache_key(action, params, _generation(conn))
        hit = conn.get(key)
        if hit is not None:
            return json.loads(hit)
    except Exception:  # noqa: BLE001 - Redis down: compute instead
        log.debug('Insights cache unavailable for %s', action, exc_info=True)
        conn = None
    value = jsonable(compute())
    if conn is not None and key is not None and cacheable(value):
        try:
            conn.setex(key, ttl, json.dumps(value))
        except Exception:  # noqa: BLE001
            log.debug('Could not cache %s', action, exc_info=True)
    return value


def invalidate() -> bool:
    """Start a new generation: every cached insights result is stale.

    Called after the marts were refreshed. Old keys simply expire.
    """
    try:
        _redis().incr(generation_key())
        return True
    except Exception:  # noqa: BLE001
        log.warning('Could not invalidate the insights cache', exc_info=True)
        return False


def forget(action: str, params: Dict[str, Any]) -> bool:
    """Drop one cached result (of the current generation), e.g. an
    organization's Warehouse panel after a contribution from its
    dashboard."""
    try:
        conn = _redis()
        conn.delete(cache_key(action, params, _generation(conn)))
        return True
    except Exception:  # noqa: BLE001
        log.debug('Could not forget %s', action, exc_info=True)
        return False
