# encoding: utf-8
"""alembic environment for the Wildlife Evidence Warehouse (rewi_evidence).

Run through ``ckan rewi-warehouse upgrade`` (warehouse/migrate.py), which
passes the wh_owner URL from ``rewi.warehouse.owner_url`` in
``config.attributes['rewi_url']``. Run by hand with plain ``alembic``, the
URL comes from ``sqlalchemy.url`` in the ini file or the REWI_WH_OWNER_URL
environment variable.

There is no autogenerate: the schema is written as SQL (warehouse/sql/), so
``target_metadata`` is None.
"""
import os

from alembic import context
from sqlalchemy import create_engine, pool

config = context.config
VERSION_TABLE = 'rewi_warehouse_version'


def _url() -> str:
    url = (config.attributes.get('rewi_url')
           or config.get_main_option('sqlalchemy.url')
           or os.environ.get('REWI_WH_OWNER_URL'))
    if not url:
        raise RuntimeError(
            'No Warehouse URL: set rewi.warehouse.owner_url (CKAN) or '
            'REWI_WH_OWNER_URL')
    return url


def run_migrations_offline() -> None:
    context.configure(url=_url(), target_metadata=None,
                      literal_binds=True, version_table=VERSION_TABLE,
                      transaction_per_migration=True)
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connection = config.attributes.get('connection')
    if connection is not None:
        # A caller (tests) supplied an open connection.
        context.configure(connection=connection, target_metadata=None,
                          version_table=VERSION_TABLE,
                          transaction_per_migration=True)
        with context.begin_transaction():
            context.run_migrations()
        return
    engine = create_engine(_url(), poolclass=pool.NullPool)
    try:
        with engine.connect() as conn:
            context.configure(connection=conn, target_metadata=None,
                              version_table=VERSION_TABLE,
                              transaction_per_migration=True)
            with context.begin_transaction():
                context.run_migrations()
    finally:
        engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
