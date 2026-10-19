# encoding: utf-8
"""The ``mart.*`` SQL: loading, templating, applying and refreshing.

The marts are plain SQL files in ``marts/`` (architecture.md 10.1), applied
outside alembic because they are derived, disposable objects: dropping and
recreating them loses nothing. This module is CKAN-free on purpose so the
SQL is testable against PostGIS alone and usable from the CLI and the job.

- :func:`load_templates` reads the files in name order (their dependency
  order) and the materialized views each declares (``-- rewi-mart: <name>``
  header lines).
- :func:`render` fills the ``{{min_studies}}`` / ``{{min_owners}}``
  placeholders from :class:`~.config.Settings` and stamps a hash of the
  templates plus thresholds into ``mart.build_info``.
- :func:`apply` runs the whole rendered set in one transaction as
  ``wh_owner``. Every file drops (CASCADE) and recreates its objects, so
  applying twice is the same as applying once.
- :func:`refresh` runs ``REFRESH MATERIALIZED VIEW CONCURRENTLY`` in file
  order, recreating instead when the marts are missing or were built from
  other SQL or thresholds (the hash in ``mart.build_info`` differs).

An advisory lock serialises applies and refreshes across processes, so a
cron refresh and a job refresh never interleave.
"""
import hashlib
import logging
import os
import re
import time
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence

from ckanext.rewi_schemas.insights.config import Settings

log = logging.getLogger(__name__)

MARTS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'marts')

#: pg_advisory_lock key: 'rewi-marts' as a stable 63-bit integer.
LOCK_KEY = int(hashlib.sha256(b'rewi-marts').hexdigest()[:15], 16)

_PLACEHOLDER = re.compile(r'\{\{\s*([a-z_]+)\s*\}\}')
_MART_HEADER = re.compile(r'^--\s*rewi-mart:\s*([a-z_]+\.[a-z0-9_]+)\s*$',
                          re.MULTILINE)
_SAFE_NAME = re.compile(r'^[a-z_]+\.[a-z0-9_]+$')

#: The marts the public pages read; an absent one means "not built yet".
PUBLIC_MARTS = ('mart.public_stats', 'mart.coverage_state',
                'mart.coverage_hex50k')


class MartTemplateError(ValueError):
    """A mart template is malformed or uses an unknown placeholder."""


@dataclass(frozen=True)
class MartFile:
    """One SQL file of ``marts/`` and the materialized views it creates."""
    name: str
    sql: str
    views: tuple = ()


@dataclass
class RefreshResult:
    """What :func:`refresh` did, for logs, the CLI and tests."""
    action: str = 'refresh'  # 'refresh', 'recreate' or 'none' (if_stale)
    views: List[str] = field(default_factory=list)
    seconds: Dict[str, float] = field(default_factory=dict)
    sql_hash: str = ''
    reason: str = ''


def load_templates(directory: str = MARTS_DIR) -> List[MartFile]:
    """The ``*.sql`` files of ``directory`` in name order."""
    files = []
    for name in sorted(os.listdir(directory)):
        if not name.endswith('.sql'):
            continue
        with open(os.path.join(directory, name), encoding='utf-8') as fh:
            sql = fh.read()
        views = tuple(_MART_HEADER.findall(sql))
        for view in views:
            if not _SAFE_NAME.match(view):
                raise MartTemplateError(
                    '{}: bad rewi-mart name {!r}'.format(name, view))
        files.append(MartFile(name=name, sql=sql, views=views))
    if not files:
        raise MartTemplateError('No mart SQL in {}'.format(directory))
    return files


def view_order(files: Sequence[MartFile]) -> List[str]:
    """Materialized views in refresh (= dependency) order."""
    return [view for f in files for view in f.views]


def template_hash(files: Sequence[MartFile], settings: Settings) -> str:
    """Hash of the templates and every value they are rendered with.

    A change to any file or threshold changes it, which is how
    :func:`refresh` knows the marts must be rebuilt (architecture.md 10.2:
    the SQL is templated from the thresholds at --recreate).
    """
    digest = hashlib.sha256()
    for f in files:
        digest.update(f.name.encode('utf-8'))
        digest.update(b'\0')
        digest.update(f.sql.encode('utf-8'))
        digest.update(b'\0')
    digest.update('min_studies={};min_owners={}'.format(
        settings.min_studies, settings.min_owners).encode('utf-8'))
    return digest.hexdigest()


def _values(settings: Settings, sql_hash: str) -> Dict[str, str]:
    for name in ('min_studies', 'min_owners'):
        value = getattr(settings, name)
        # Only integers reach the SQL: the template is never a vehicle for
        # injection, and a threshold below 1 would release everything.
        if not isinstance(value, int) or isinstance(value, bool) or value < 1:
            raise MartTemplateError('{} must be a positive integer, not '
                                    '{!r}'.format(name, value))
    return {'min_studies': str(settings.min_studies),
            'min_owners': str(settings.min_owners),
            'sql_hash': sql_hash}


def render_sql(sql: str, values: Dict[str, str], name: str = '<sql>') -> str:
    """Replace every ``{{key}}``; unknown keys are an error, not a blank."""
    def substitute(match):
        key = match.group(1)
        if key not in values:
            raise MartTemplateError('{}: unknown placeholder {{{{{}}}}}'
                                    .format(name, key))
        return values[key]
    return _PLACEHOLDER.sub(substitute, sql)


def render(settings: Settings, files: Optional[Sequence[MartFile]] = None
           ) -> List[MartFile]:
    """The templates with their placeholders filled."""
    files = list(files) if files is not None else load_templates()
    values = _values(settings, template_hash(files, settings))
    return [MartFile(name=f.name, sql=render_sql(f.sql, values, f.name),
                     views=f.views) for f in files]


# -- database work ----------------------------------------------------------------

def _execute_script(conn, sql: str) -> None:
    """Run a multi-statement script through the DBAPI cursor.

    Not ``sa.text``: that would read ``:name`` inside the SQL as bind
    parameters, and dollar-quoted function bodies hold colons and
    semicolons. With no parameters psycopg2 sends the script as one simple
    query, which PostgreSQL runs statement by statement.
    """
    cursor = conn.connection.cursor()
    try:
        cursor.execute(sql)
    finally:
        cursor.close()


def _lock(conn) -> None:
    import sqlalchemy as sa
    conn.execute(sa.text('SELECT pg_advisory_xact_lock(:k)'),
                 {'k': LOCK_KEY})


def built_hash(conn) -> Optional[str]:
    """The hash in ``mart.build_info``, or None when the marts are absent."""
    import sqlalchemy as sa
    if conn.execute(sa.text("SELECT to_regclass('mart.build_info')")
                    ).scalar() is None:
        return None
    return conn.execute(sa.text(
        'SELECT sql_hash FROM mart.build_info WHERE id = 1')).scalar()


def missing_views(conn, views: Sequence[str]) -> List[str]:
    import sqlalchemy as sa
    return [view for view in views if conn.execute(
        sa.text('SELECT to_regclass(:v)'), {'v': view}).scalar() is None]


def apply(engine, settings: Settings,
          files: Optional[Sequence[MartFile]] = None) -> RefreshResult:
    """Drop and recreate every mart object in one transaction (as wh_owner).

    One transaction means readers see either the old marts or the new ones,
    never a half-built schema; DROP ... CASCADE takes exclusive locks, so web
    queries wait for the commit rather than fail.
    """
    files = list(files) if files is not None else load_templates()
    rendered = render(settings, files)
    sql_hash = template_hash(files, settings)
    result = RefreshResult(action='recreate', sql_hash=sql_hash)
    with engine.begin() as conn:
        _lock(conn)
        for f in rendered:
            started = time.monotonic()
            log.debug('Applying mart SQL %s', f.name)
            _execute_script(conn, f.sql)
            result.seconds[f.name] = round(time.monotonic() - started, 3)
        result.views = view_order(rendered)
    log.info('Marts recreated (%s, %d views)', sql_hash[:12],
             len(result.views))
    return result


def refresh(engine, settings: Settings, recreate: bool = False,
            files: Optional[Sequence[MartFile]] = None,
            only_if_stale: bool = False) -> RefreshResult:
    """Refresh every mart, in dependency order, without blocking readers.

    Recreates instead (see :func:`apply`) when asked to, when a mart is
    missing, or when ``mart.build_info`` records a different template hash.
    With ``only_if_stale`` an up-to-date set of marts is left alone
    (``action == 'none'``): the container start uses it so a fresh
    deployment gets its marts at once without re-running every REFRESH on
    each restart.
    Each REFRESH ... CONCURRENTLY runs in its own transaction so readers
    keep the previous rows until each view is swapped; the advisory lock is
    held per view, so a recreate never interleaves with a refresh.
    """
    import sqlalchemy as sa
    files = list(files) if files is not None else load_templates()
    views = view_order(files)
    sql_hash = template_hash(files, settings)
    reason = 'requested' if recreate else ''
    if not reason:
        with engine.connect() as conn:
            current = built_hash(conn)
            missing = missing_views(conn, views)
        if current is None:
            reason = 'marts not built yet'
        elif missing:
            reason = 'missing {}'.format(', '.join(missing))
        elif current != sql_hash:
            reason = 'SQL or thresholds changed'
    if reason:
        log.info('Recreating marts: %s', reason)
        result = apply(engine, settings, files)
        result.reason = reason
        return result
    if only_if_stale:
        return RefreshResult(action='none', sql_hash=sql_hash,
                             reason='up to date')
    result = RefreshResult(action='refresh', sql_hash=sql_hash)
    for view in views:
        started = time.monotonic()
        with engine.begin() as conn:
            _lock(conn)
            conn.execute(sa.text(
                'REFRESH MATERIALIZED VIEW CONCURRENTLY {}'.format(view)))
        result.seconds[view] = round(time.monotonic() - started, 3)
        result.views.append(view)
    with engine.begin() as conn:
        conn.execute(sa.text(
            'UPDATE mart.build_info SET refreshed_at = now() WHERE id = 1'))
    log.info('Marts refreshed: %s', ', '.join(
        '{} {:.1f}s'.format(v, result.seconds[v]) for v in result.views))
    return result


def status(engine, files: Optional[Sequence[MartFile]] = None) -> Dict:
    """Build info and row counts, for ``ckan rewi-insights status``."""
    import sqlalchemy as sa
    files = list(files) if files is not None else load_templates()
    views = view_order(files)
    out: Dict = {'built': False, 'views': {}}
    with engine.connect() as conn:
        if built_hash(conn) is not None:
            row = conn.execute(sa.text(
                'SELECT sql_hash, min_studies, min_owners, created_at, '
                'refreshed_at FROM mart.build_info WHERE id = 1')
            ).mappings().first()
            out.update(built=True, **dict(row))
        for view in views:
            if conn.execute(sa.text('SELECT to_regclass(:v)'),
                            {'v': view}).scalar() is None:
                out['views'][view] = None
            else:
                out['views'][view] = conn.execute(sa.text(
                    'SELECT count(*) FROM {}'.format(view))).scalar()
    return out
