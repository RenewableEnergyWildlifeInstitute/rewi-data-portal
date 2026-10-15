# encoding: utf-8
"""lineage.external_identifier writes (SQLAlchemy against SQLite).

SQLite stands in for PostGIS: an attached database named ``lineage``
gives the schema-qualified table name, and SQLite accepts the
``CAST(... AS uuid)`` the real statement uses.
"""
import sys
import types

import pytest

from ckanext.rewi_schemas.dcat import lineage

sqlalchemy = pytest.importorskip('sqlalchemy')

PKG = '6f1c1a1e-1111-4222-8333-944455556666'


@pytest.fixture
def engine(tmp_path):
    engine = sqlalchemy.create_engine('sqlite:///{}'.format(tmp_path / 'm.db'))
    lineage_path = str(tmp_path / 'lineage.db')

    @sqlalchemy.event.listens_for(engine, 'connect')
    def attach(dbapi_conn, _record):
        dbapi_conn.execute("ATTACH DATABASE '{}' AS lineage".format(
            lineage_path))

    @sqlalchemy.event.listens_for(engine, 'before_cursor_execute',
                                  retval=True)
    def uuid_as_text(conn, cursor, statement, params, context, many):
        # SQLite gives an unknown type NUMERIC affinity, which would turn
        # '6f1c...' into 6; PostgreSQL's uuid keeps the value.
        return statement.replace('AS uuid', 'AS TEXT'), params

    with engine.begin() as conn:
        conn.execute(sqlalchemy.text(
            'CREATE TABLE lineage.external_identifier ('
            'id INTEGER PRIMARY KEY, package_id TEXT NOT NULL, '
            'scheme TEXT NOT NULL, value TEXT NOT NULL)'))
    return engine


def _rows(engine):
    with engine.connect() as conn:
        return sorted(tuple(r) for r in conn.execute(sqlalchemy.text(
            'SELECT package_id, scheme, value FROM lineage.external_identifier')))


class TestCleanRows:
    def test_dedupes_and_strips(self):
        assert lineage.clean_rows([
            {'scheme': 'doi', 'value': ' 10.1/x '},
            {'scheme': 'doi', 'value': '10.1/x'},
            {'scheme': 'harvest_guid', 'value': ''},
        ]) == [{'scheme': 'doi', 'value': '10.1/x'}]

    def test_unknown_scheme(self):
        with pytest.raises(ValueError, match='Unknown identifier scheme'):
            lineage.clean_rows([{'scheme': 'isbn', 'value': '1'}])

    def test_too_long(self):
        with pytest.raises(ValueError):
            lineage.clean_rows([{'scheme': 'doi', 'value': 'x' * 2001}])


class TestReplace:
    def test_writes_rows(self, engine):
        rows = [{'scheme': 'doi', 'value': '10.1/x'},
                {'scheme': 'harvest_guid', 'value': 'g'}]
        assert lineage.replace_identifiers(PKG, rows, engine=engine) == 2
        assert _rows(engine) == [(PKG, 'doi', '10.1/x'),
                                 (PKG, 'harvest_guid', 'g')]

    def test_replaces_harvest_schemes_but_keeps_others(self, engine):
        lineage.replace_identifiers(PKG, [
            {'scheme': 'doi', 'value': 'old'},
            {'scheme': 'movebank_study_id', 'value': '42'}], engine=engine)
        lineage.replace_identifiers(
            PKG, [{'scheme': 'harvest_guid', 'value': 'g'}], engine=engine)
        assert _rows(engine) == [(PKG, 'harvest_guid', 'g'),
                                 (PKG, 'movebank_study_id', '42')]

    def test_explicit_schemes(self, engine):
        lineage.replace_identifiers(PKG, [
            {'scheme': 'doi', 'value': 'a'},
            {'scheme': 'harvest_guid', 'value': 'g'}], engine=engine)
        lineage.replace_identifiers(PKG, [], schemes=['doi'], engine=engine)
        assert _rows(engine) == [(PKG, 'harvest_guid', 'g')]

    def test_other_packages_untouched(self, engine):
        other = '00000000-0000-4000-8000-000000000000'
        lineage.replace_identifiers(
            other, [{'scheme': 'doi', 'value': 'b'}], engine=engine)
        lineage.replace_identifiers(
            PKG, [{'scheme': 'doi', 'value': 'a'}], engine=engine)
        assert (other, 'doi', 'b') in _rows(engine)

    def test_missing_table_is_skipped(self, tmp_path):
        engine = sqlalchemy.create_engine('sqlite://')
        with pytest.raises(lineage.Skipped, match='Warehouse write failed'):
            lineage.replace_identifiers(
                PKG, [{'scheme': 'doi', 'value': 'a'}], engine=engine)

    def test_no_engine_is_skipped(self, monkeypatch):
        monkeypatch.setattr(lineage, 'loader_engine', lambda: None)
        with pytest.raises(lineage.Skipped, match='no Warehouse'):
            lineage.replace_identifiers(PKG, [])


class TestLoaderEngine:
    MODULE = 'ckanext.rewi_schemas.warehouse.db'

    def _install(self, monkeypatch, **attrs):
        package = types.ModuleType('ckanext.rewi_schemas.warehouse')
        module = types.ModuleType(self.MODULE)
        for name, value in attrs.items():
            setattr(module, name, value)
        package.db = module
        monkeypatch.setitem(sys.modules, 'ckanext.rewi_schemas.warehouse',
                            package)
        monkeypatch.setitem(sys.modules, self.MODULE, module)

    def test_absent_module(self, monkeypatch):
        monkeypatch.setitem(sys.modules, self.MODULE, None)
        assert lineage.loader_engine() is None

    @pytest.mark.parametrize('name,takes_role', [
        ('loader_engine', False), ('get_loader_engine', False),
        ('get_engine', True), ('engine', True),
    ])
    def test_accessor_styles(self, monkeypatch, name, takes_role):
        sentinel = object()
        if takes_role:
            accessor = lambda role: sentinel if role == 'loader' else None  # noqa: E731
        else:
            accessor = lambda: sentinel  # noqa: E731
        self._install(monkeypatch, **{name: accessor})
        assert lineage.loader_engine() is sentinel

    def test_module_without_accessor(self, monkeypatch):
        self._install(monkeypatch)
        assert lineage.loader_engine() is None
