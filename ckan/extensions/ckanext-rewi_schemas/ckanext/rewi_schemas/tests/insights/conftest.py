# encoding: utf-8
# ruff: noqa: F811 - pytest fixtures imported from the warehouse tests
"""Fixtures for the insights tests.

The mart tests talk to a real PostGIS ``rewi_evidence_test`` through the
role URLs of the dev compose (``CKAN_TEST_REWI_WH_*_URL``, promoted to
``CKAN_REWI_WH_*_URL`` by ``rewi-test``) or ``REWI_WH_*_URL``, exactly like
component warehouse's tests, whose fixtures are reused here: ``warehouse``
(a clean, migrated Warehouse) and ``boundaries`` (two test states). They
skip when no test database is configured. Seeding writes catalog and fact
rows directly as wh_loader (helpers.py), so the SQL rules are tested
without CKAN.
"""
import pytest

from ckanext.rewi_schemas.tests.warehouse.conftest import (  # noqa: F401
    boundaries, role_url, truncate_all, warehouse, wh_engines, wh_schema,
    wh_urls)


@pytest.fixture
def settings():
    from ckanext.rewi_schemas.insights.config import Settings
    return Settings(min_studies=5, min_owners=3, cache_seconds=0)


@pytest.fixture
def marts(warehouse, boundaries, settings):
    """The marts built (empty) on a clean Warehouse; call ``refresh()`` after
    seeding."""
    from ckanext.rewi_schemas.insights import marts as mart_sql

    class Marts:
        engines = warehouse

        @staticmethod
        def refresh(**kwargs):
            return mart_sql.refresh(warehouse['owner'],
                                    kwargs.pop('settings', settings),
                                    **kwargs)

    mart_sql.apply(warehouse['owner'], settings)
    return Marts
