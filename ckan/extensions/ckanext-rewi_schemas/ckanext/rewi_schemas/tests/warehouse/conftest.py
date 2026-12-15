# encoding: utf-8
"""Fixtures for the Warehouse tests.

Most tests here talk to a real PostGIS ``rewi_evidence_test`` database
through the role URLs of the dev compose (``CKAN_TEST_REWI_WH_*_URL``,
promoted to ``CKAN_REWI_WH_*_URL`` by ``rewi-test``) or ``REWI_WH_*_URL``.
They need no CKAN: the loader, mappings, catalog and SQL are CKAN-free on
purpose. Tests that do need CKAN (plugin hooks, actions, pages) live in
test_ckan_*.py and use pytest-ckan's fixtures.

Safety: every URL must name a database ending in ``_test``; the fixtures
truncate the Warehouse tables between tests and refuse anything else.
"""
import os
import uuid
from typing import Dict, Optional

import pytest

from . import helpers

ROLES = ('owner', 'loader', 'mart', 'dossier', 'app')
#: Tables kept between tests: reference data the tests set themselves.
KEEP_TABLES = frozenset(['core.us_state', 'core.us_county', 'core.bcr',
                         'core.ecoregion_l3', 'covariates.definition'])
TRUNCATED_SCHEMAS = ('catalog', 'core', 'camtrap', 'movement', 'facility',
                     'operations', 'effort', 'literature', 'lineage',
                     'covariates', 'sim', 'renewable_wildlife_obs')


def role_url(name: str) -> Optional[str]:
    for key in ('REWI_WH_{}_URL', 'CKAN_REWI_WH_{}_URL'):
        value = os.environ.get(key.format(name.upper()))
        if value:
            return value
    return None


def _check_test_database(url: str) -> None:
    database = url.rsplit('/', 1)[-1].split('?', 1)[0]
    if not database.endswith('_test'):
        pytest.exit('Warehouse tests refuse to run against {!r}: use a '
                    '*_test database'.format(database), returncode=2)


@pytest.fixture(scope='session')
def wh_urls() -> Dict[str, Optional[str]]:
    urls = {name: role_url(name) for name in ROLES}
    if not urls['owner'] or not urls['loader']:
        pytest.skip('No Warehouse test database (set CKAN_REWI_WH_OWNER_URL '
                    'and CKAN_REWI_WH_LOADER_URL, e.g. through `make test`)')
    for url in urls.values():
        if url:
            _check_test_database(url)
    return urls


@pytest.fixture(scope='session')
def wh_engines(wh_urls):
    import sqlalchemy as sa
    engines = {name: sa.create_engine(url) for name, url in wh_urls.items()
               if url}
    yield engines
    for engine in engines.values():
        engine.dispose()


@pytest.fixture(scope='session')
def wh_schema(wh_urls, wh_engines):
    """The Warehouse migrated to head once per session."""
    from ckanext.rewi_schemas.warehouse import migrate
    migrate.upgrade(wh_urls['owner'], include_types=False)
    return wh_urls


def truncate_all(owner_engine) -> None:
    import sqlalchemy as sa
    with owner_engine.begin() as conn:
        tables = [r[0] for r in conn.execute(sa.text(
            "SELECT format('%I.%I', n.nspname, c.relname) FROM pg_class c "
            "JOIN pg_namespace n ON n.oid = c.relnamespace WHERE c.relkind "
            "IN ('r', 'p') AND NOT c.relispartition AND n.nspname = "
            "ANY(:schemas)"), {'schemas': list(TRUNCATED_SCHEMAS)})]
        tables = [t for t in tables if t not in KEEP_TABLES]
        if tables:
            conn.execute(sa.text('TRUNCATE {} RESTART IDENTITY CASCADE'
                                 .format(', '.join(tables))))
        for (table,) in conn.execute(sa.text(
                "SELECT format('staging.%I', tablename) FROM pg_tables "
                "WHERE schemaname = 'staging'")).fetchall():
            conn.execute(sa.text('DROP TABLE IF EXISTS {}'.format(table)))


@pytest.fixture
def warehouse(wh_schema, wh_engines):
    """A clean, migrated Warehouse; yields the engines by role."""
    truncate_all(wh_engines['owner'])
    yield wh_engines


@pytest.fixture
def boundaries(warehouse):
    """Two small 'states' and 'counties' around the example data, so state
    lookups and confidential locations are testable without the Census
    files."""
    helpers.load_test_boundaries(warehouse['loader'])
    yield
    helpers.clear_boundaries(warehouse['loader'])


@pytest.fixture
def settings(tmp_path):
    from ckanext.rewi_schemas.warehouse.config import Settings
    return Settings(storage_path=str(tmp_path), gbif_enabled=False)


@pytest.fixture
def registry_types():
    from ckanext.rewi_schemas import registry
    registry.load_registry(extra_paths=[], include_plugins=False)
    return registry


@pytest.fixture
def org_id():
    return str(uuid.uuid4())
