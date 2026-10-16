# encoding: utf-8
"""Running the Warehouse's own alembic environment.

The Warehouse is a separate database (rewi_evidence) with its own migration
history, so it cannot use ``ckan db upgrade -p``: that runs against CKAN's
database. ``ckan rewi-warehouse upgrade`` builds an alembic ``Config`` here
and runs it as wh_owner (``rewi.warehouse.owner_url``).

Version locations are the built-in ``alembic/versions`` plus, for every
package type loaded from outside this extension (``rewi.package_types.
extra_paths`` or an ``IRewiPackageType`` plugin), a ``warehouse_migrations/``
directory next to its ``package_type.yaml``, if there is one. That is how a
pip-installable type adds its own Warehouse tables (R13) without editing this
code: its revisions declare ``depends_on = 'wh0001_initial'`` and a branch
label of their own, and ``upgrade`` targets every head.
"""
import os
from typing import Iterable, List, Optional

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT_LOCATION = os.path.join(HERE, 'alembic')
BUILTIN_VERSIONS = os.path.join(SCRIPT_LOCATION, 'versions')
SQL_DIR = os.path.join(HERE, 'sql')
DATA_DIR = os.path.join(HERE, 'data')
#: Directory name a third-party package type uses for its revisions.
TYPE_MIGRATIONS_DIR = 'warehouse_migrations'
#: alembic's version table lives in public (wh_owner owns the database and
#: therefore public on PG15+), so it exists before any Warehouse schema does.
VERSION_TABLE = 'rewi_warehouse_version'


def type_migration_dirs(package_types: Optional[Iterable] = None) -> List[str]:
    """``warehouse_migrations/`` of every non-built-in package type."""
    if package_types is None:
        from ckanext.rewi_schemas import registry
        package_types = registry.ensure_loaded().values()
    dirs = []
    for ptype in package_types:
        if getattr(ptype, 'source', 'builtin') == 'builtin':
            continue
        path = os.path.join(ptype.base_dir, TYPE_MIGRATIONS_DIR)
        if os.path.isdir(path):
            dirs.append(path)
    return sorted(set(dirs))


def alembic_config(url: str, extra_locations: Optional[Iterable[str]] = None,
                   attributes: Optional[dict] = None):
    """An alembic Config for the Warehouse at ``url``.

    The URL travels in ``config.attributes`` rather than the ini option, so
    a password containing ``%`` survives ConfigParser interpolation.
    """
    from alembic.config import Config
    cfg = Config()
    cfg.set_main_option('script_location', SCRIPT_LOCATION)
    locations = [BUILTIN_VERSIONS] + list(extra_locations or [])
    cfg.set_main_option('version_locations', ' '.join(locations))
    cfg.attributes['rewi_url'] = url
    cfg.attributes.update(attributes or {})
    return cfg


def _config_for(url: Optional[str], include_types: bool,
                attributes: Optional[dict]):
    if not url:
        from ckanext.rewi_schemas.warehouse import config as wh_config
        url = wh_config.url('owner')
    if not url:
        raise RuntimeError('rewi.warehouse.owner_url is not set')
    extra = type_migration_dirs() if include_types else []
    return alembic_config(url, extra, attributes)


def upgrade(url: Optional[str] = None, revision: str = 'heads',
            include_types: bool = True, attributes: Optional[dict] = None):
    from alembic import command
    command.upgrade(_config_for(url, include_types, attributes), revision)


def downgrade(revision: str, url: Optional[str] = None,
              include_types: bool = True, attributes: Optional[dict] = None):
    from alembic import command
    command.downgrade(_config_for(url, include_types, attributes), revision)


def current_heads(url: Optional[str] = None) -> List[str]:
    """Revisions the database is at (empty before the first upgrade)."""
    import sqlalchemy as sa
    from alembic.runtime.migration import MigrationContext
    cfg = _config_for(url, False, None)
    engine = sa.create_engine(cfg.attributes['rewi_url'])
    try:
        with engine.connect() as conn:
            context = MigrationContext.configure(
                conn, opts={'version_table': VERSION_TABLE})
            return list(context.get_current_heads())
    finally:
        engine.dispose()


def script_heads(include_types: bool = True) -> List[str]:
    from alembic.script import ScriptDirectory
    extra = type_migration_dirs() if include_types else []
    cfg = alembic_config('postgresql://unused', extra)
    return list(ScriptDirectory.from_config(cfg).get_heads())


def run_sql_file(bind, name: str) -> None:
    """Execute ``sql/<name>`` on an alembic bind in one round trip.

    The raw DBAPI cursor is used without parameters, so ``%`` in the SQL
    (format() calls in PL/pgSQL) is never taken as a placeholder.
    """
    with open(os.path.join(SQL_DIR, name), encoding='utf-8') as fh:
        sql = fh.read()
    cursor = bind.connection.cursor()
    try:
        cursor.execute(sql)
    finally:
        cursor.close()
