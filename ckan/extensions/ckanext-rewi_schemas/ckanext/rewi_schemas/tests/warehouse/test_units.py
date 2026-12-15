# encoding: utf-8
"""Plain-Python tests of the Warehouse helpers (no database, no CKAN)."""
import configparser
import io
import json
import os
import struct
import zipfile

import pytest

from . import helpers

REPO_CKAN = os.path.abspath(os.path.join(helpers.EXT_DIR, '..', '..', '..',
                                         '..'))
#: The repository copy, else the one the image bakes in (Dockerfile).
INI = next((path for path in (
    os.path.join(REPO_CKAN, 'config', 'ckan.ini.d', '40-warehouse.ini'),
    '/srv/app/config/ckan.ini.d/40-warehouse.ini') if os.path.exists(path)),
    None)


# -- staging: Table Schema -> SQL ---------------------------------------------------

def test_pg_types_follow_the_table_schema():
    from ckanext.rewi_schemas.warehouse import staging
    assert staging.pg_type({'type': 'integer'}) == 'bigint'
    assert staging.pg_type({'type': 'datetime'}) == 'timestamptz'
    assert staging.pg_type({'type': 'object'}) == 'jsonb'
    assert staging.pg_type({}) == 'text'


def test_cast_expression_handles_missing_values_and_booleans():
    from ckanext.rewi_schemas.warehouse import staging
    sql = staging.cast_expression(
        {'type': 'boolean', 'trueValues': ['yes'], 'falseValues': ['no']},
        '"b"', ['', 'NA'])
    assert sql.startswith('CASE WHEN "b" IS NULL OR btrim("b") IN')
    assert "'NA'" in sql and "IN ('yes')" in sql and "IN ('no')" in sql


def test_cast_expression_numbers():
    from ckanext.rewi_schemas.warehouse import staging
    sql = staging.cast_expression(
        {'type': 'number', 'groupChar': ',', 'decimalChar': ';'}, '"n"', [])
    assert "replace(btrim(\"n\"), ',', '')" in sql
    assert "';', '.'" in sql and 'double precision' in sql
    assert 'bigint' in staging.cast_expression({'type': 'integer',
                                                'bareNumber': False},
                                               '"i"', [])


@pytest.mark.parametrize('fmt,expected', [
    ('%Y-%m-%dT%H:%M:%S%z', 'CAST(btrim("d") AS timestamptz)'),
    ('any', 'CAST(btrim("d") AS timestamptz)'),
    ('%d/%m/%Y %H:%M', "to_timestamp(btrim(\"d\"), 'DD/MM/YYYY HH24:MI')"),
])
def test_datetime_formats(fmt, expected):
    from ckanext.rewi_schemas.warehouse import staging
    assert staging.cast_expression({'type': 'datetime', 'format': fmt},
                                   '"d"', []) == expected


def test_strftime_literals_are_quoted():
    from ckanext.rewi_schemas.warehouse import staging
    assert staging._pg_pattern('%Y-%m-%dT%H') == 'YYYY-MM-DD"T"HH24'
    assert staging._pg_pattern('%Q') is None


def test_table_names_are_safe():
    from ckanext.rewi_schemas.warehouse import staging
    assert staging.table_name(12, 'reference-data') == \
        'staging."r12_reference_data"'
    assert staging.table_name(3, 'a"b; drop') == 'staging."r3_a_b__drop"'


def test_select_list_keeps_unknown_columns_and_fills_absent_ones():
    from ckanext.rewi_schemas.warehouse import staging
    schema = {'fields': [{'name': 'a', 'type': 'integer'},
                         {'name': 'b', 'type': 'string'}]}
    items = staging.select_list(schema, ['a', 'extra'])
    assert items[0] == '"_src_row"'
    assert any(item.endswith('AS "b"') and 'NULL::text' in item
               for item in items)
    assert items[-1] == '"extra"'


def test_header_sniffing(tmp_path):
    from ckanext.rewi_schemas.warehouse import staging
    path = tmp_path / 'semi.csv'
    path.write_bytes(b'\xef\xbb\xbfa;b;c\n1;2;3\n')
    assert staging.read_header(str(path)) == (['a', 'b', 'c'], ';')


# -- facility resolution helpers ---------------------------------------------------

@pytest.mark.parametrize('value,pattern,code', [
    ('facility:SOL-TX-0042', 'facility:(?P<code>[A-Z0-9-]+)', 'SOL-TX-0042'),
    ('grp1 | facility:WND-WY-0007', 'facility:(?P<code>[A-Z0-9-]+)',
     'WND-WY-0007'),
    ('nothing here', 'facility:(?P<code>[A-Z0-9-]+)', None),
    ('sol-tx-0042', None, 'SOL-TX-0042'),
    (' SOL-TX-0042 ', '^(?P<code>[A-Z0-9-]+)$', 'SOL-TX-0042'),
    ('SOL TX', '^(?P<code>[A-Z0-9-]+)$', None),
    ('SOL-TX-0042', '^(?P<code>[A-Z0-9-]+)$', 'SOL-TX-0042'),
    ('', None, None),
])
def test_extract_code(value, pattern, code):
    from ckanext.rewi_schemas.warehouse import facilities
    assert facilities.extract_code(value, pattern) == code


def test_unresolved_values_group_by_label():
    from ckanext.rewi_schemas.warehouse import facilities
    rows = [facilities.Candidate(1, 'facility:X'),
            facilities.Candidate(2, 'facility:X'),
            facilities.Candidate(3, None, 1.0, 2.0),
            facilities.Candidate(4, 'ok', method='explicit')]
    groups = facilities.unresolved_values(rows, lambda r: 'row {}'.format(
        r.src_row))
    assert sorted((k, len(v)) for k, v in groups.items()) == [
        ('facility:X', 2), ('row 3', 1)]


# -- loader helpers ---------------------------------------------------------------

def test_retention_keeps_two_data_loads_and_running_ones():
    from ckanext.rewi_schemas.warehouse import loader
    rows = [('p', 1, 'superseded'), ('p', 2, 'failed'), ('p', 3, 'superseded'),
            ('p', 4, 'succeeded'), ('p', 5, 'running'), ('q', 7, 'failed'),
            ('r', 9, 'retracted')]
    assert loader.plan_retention(rows, 2) == {'p': [3, 4, 5], 'q': [],
                                              'r': [9]}


def test_select_inputs_rules(registry_types):
    from ckanext.rewi_schemas.warehouse import loader
    request = helpers.make_request(registry_types, 'camtrap_dp_1_0_2')
    extra = loader.InputFile(resource_id='x', role='supplementary', path='/x')
    request.files.append(extra)
    assert set(loader.select_inputs(request)) == {'deployments', 'media',
                                                  'observations'}
    request.files.append(request.files[0])
    with pytest.raises(loader.LoadError):
        loader.select_inputs(request)


def test_slice_tables_default_to_reversed_targets(registry_types):
    from ckanext.rewi_schemas.warehouse import loader

    class Bare(object):
        pass
    ptype = registry_types.get_type('rewi_facility_v1')
    assert loader.slice_tables(Bare, ptype) == [
        'facility.infrastructure_unit', 'facility.characteristics',
        'core.facility_alias', 'core.facility']


def test_every_builtin_mapping_is_importable(registry_types):
    from ckanext.rewi_schemas.warehouse import loader
    for key in registry_types.type_keys():
        ptype = registry_types.get_type(key)
        if ptype.warehouse:
            module, function = loader.load_mapping(ptype.warehouse['mapping'])
            assert callable(function)
            assert getattr(module, 'MAPPING_VERSION', None)


# -- taxa ---------------------------------------------------------------------------

def test_gbif_match_parsing():
    from ckanext.rewi_schemas.warehouse import taxa
    assert taxa.parse_match({'matchType': 'NONE'}) is None
    assert taxa.parse_match({'matchType': 'FUZZY', 'confidence': 50,
                             'usageKey': 1, 'canonicalName': 'X'}) is None
    synonym = taxa.parse_match({
        'matchType': 'EXACT', 'confidence': 98, 'usageKey': 11,
        'canonicalName': 'Old name', 'status': 'SYNONYM', 'rank': 'SPECIES',
        'speciesKey': 22, 'species': 'New name', 'class': 'Aves'})
    assert (synonym['gbif_key'], synonym['scientific_name'],
            synonym['class']) == (22, 'New name', 'Aves')
    assert taxa.clean_names([' Canis  latrans', 'Canis latrans', '', None]) \
        == ['Canis latrans']


# -- catalog --------------------------------------------------------------------------

def test_catalog_value_helpers():
    from ckanext.rewi_schemas.warehouse import catalog
    assert catalog.as_list('["A", "B", "A"]') == ['A', 'B']
    assert catalog.as_list('a, b') == ['a', 'b']
    assert catalog.as_list([{'id': 'x'}, {'name': 'y'}]) == ['x', 'y']
    assert catalog.as_list(None) == []
    assert catalog.uuid_or_none('NOT-A-UUID') is None
    assert catalog.date_or_none('2024') == '2024-01-01'
    assert catalog.date_or_none('2024-05-06T07:00') == '2024-05-06'
    assert catalog.geojson_or_none('{"type": "Feature", "geometry": '
                                   '{"type": "Point", "coordinates": [1, 2]}}'
                                   ) == '{"type": "Point", "coordinates": [1, 2]}'
    assert catalog.geojson_or_none('not json') is None


def test_package_row_never_uses_the_exact_geometry():
    from ckanext.rewi_schemas.warehouse import catalog
    row = catalog.package_row({
        'id': '6f1c1f4e-1111-4222-8333-444455556666', 'name': 'x',
        'spatial': '{"type": "Point", "coordinates": [0, 0]}',
        'rewi_spatial_exact': '{"type": "Point", "coordinates": [9, 9]}',
        'rewi_access_tier': 'meta_only', 'rewi_allow_aggregate_use': 'false',
        'research_project': ''})
    assert json.loads(row['spatial'])['coordinates'] == [0, 0]
    assert row['study_id'] == row['id']
    assert row['allow_aggregate_use'] is False


# -- archive ------------------------------------------------------------------------

def test_archive_copies_and_hashes(tmp_path):
    from ckanext.rewi_schemas.warehouse import archive
    source = tmp_path / 'in.csv'
    source.write_bytes(b'a,b\n1,2\n')
    info = archive.archive_input(str(source), str(tmp_path / 'p' / '1'),
                                 'rid', 'CSV')
    assert info['path'].endswith(os.path.join('p', '1', 'rid.csv'))
    assert info['size'] == 8
    assert info['sha256'] == archive.sha256_of(str(source))
    linked = archive.archive_input(info['path'], str(tmp_path / 'p' / '2'),
                                   'rid', 'csv', link=True)
    assert linked['sha256'] == info['sha256']
    with pytest.raises(archive.ArchiveError):
        archive.archive_input(str(source), str(tmp_path / 'p' / '3'), 'rid',
                              'csv', max_bytes=4)
    assert archive.archived_loads(str(tmp_path)) == {'p': {1, 2, 3}}
    removed = archive.prune(str(tmp_path), {'p': [2]})
    assert len(removed) == 2
    assert archive.archived_loads(str(tmp_path)) == {'p': {2}}


# -- shapefile and boundaries ---------------------------------------------------------

def _shapefile_zip(records, prj='GEOGCS["GCS_WGS_1984",DATUM["D_WGS_1984"]]'):
    """A minimal polygon shapefile: [(attrs, rings)]; attrs {'CODE', 'NAME'}."""
    contents = []
    for number, (_attrs, rings) in enumerate(records, 1):
        points = [p for ring in rings for p in ring]
        parts, offset = [], 0
        for ring in rings:
            parts.append(offset)
            offset += len(ring)
        body = struct.pack('<i4d2i', 5, 0, 0, 0, 0, len(rings), len(points))
        body += struct.pack('<{}i'.format(len(parts)), *parts)
        body += b''.join(struct.pack('<2d', *p) for p in points)
        contents.append(struct.pack('>2i', number, len(body) // 2) + body)
    shp_body = b''.join(contents)
    header = struct.pack('>7i', 9994, 0, 0, 0, 0, 0, (100 + len(shp_body)) //
                         2) + struct.pack('<2i', 1000, 5) + struct.pack(
        '<8d', 0, 0, 0, 0, 0, 0, 0, 0)
    fields = [(b'CODE', b'N', 4, 0), (b'NAME', b'C', 20, 0)]
    record_len = 1 + sum(f[2] for f in fields)
    dbf = struct.pack('<4BIHH20x', 3, 126, 1, 1, len(records),
                      32 + 32 * len(fields) + 1, record_len)
    for name, kind, length, decimals in fields:
        dbf += name.ljust(11, b'\0') + kind + b'\0' * 4 + bytes(
            [length, decimals]) + b'\0' * 14
    dbf += b'\r'
    for attrs, _rings in records:
        dbf += b' ' + str(attrs['CODE']).rjust(4).encode() + \
            attrs['NAME'].encode('utf-8').ljust(20)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w') as archive:
        archive.writestr('test.shp', header + shp_body)
        archive.writestr('test.dbf', dbf)
        archive.writestr('test.prj', prj)
        archive.writestr('test.cpg', 'UTF-8')
    return buffer.getvalue()


SQUARE = [(0, 0), (0, 10), (10, 10), (10, 0), (0, 0)]          # clockwise
HOLE = [(2, 2), (4, 2), (4, 4), (2, 4), (2, 2)]                # counter-cw
ISLAND = [(20, 20), (20, 21), (21, 21), (21, 20), (20, 20)]


def test_shapefile_reader_builds_polygons_with_holes():
    from ckanext.rewi_schemas.warehouse import shapefile
    data = _shapefile_zip([({'CODE': 1, 'NAME': 'Région A'},
                            [SQUARE, HOLE, ISLAND]),
                           ({'CODE': 2, 'NAME': 'B'}, [SQUARE])])
    shp = shapefile.read_zip(data)
    assert shp.srid == 4326
    assert [r.attributes for r in shp.records] == [
        {'CODE': 1, 'NAME': 'Région A'}, {'CODE': 2, 'NAME': 'B'}]
    geometry = shapefile.rings_to_multipolygon(shp.records[0].rings)
    assert len(geometry.geoms) == 2
    assert geometry.area == pytest.approx(100 - 4 + 1)


@pytest.mark.parametrize('prj,srid', [
    ('GEOGCS["GCS_North_American_1983",DATUM["D_North_American_1983"]]',
     4269),
    ('PROJCS["USA_Contiguous_Albers_Equal_Area_Conic_USGS_version",GEOGCS['
     '"GCS_North_American_1983"],PROJECTION["Albers"],'
     'PARAMETER["Central_Meridian",-96.0],PARAMETER["Standard_Parallel_1",'
     '29.5],PARAMETER["Standard_Parallel_2",45.5],PARAMETER['
     '"Latitude_Of_Origin",23.0],UNIT["Meter",1.0]]', 5070),
    ('PROJCS["Something_else",GEOGCS["GCS_WGS_1984"]]', None),
    ('', None),
])
def test_srid_from_prj(prj, srid):
    from ckanext.rewi_schemas.warehouse import shapefile
    assert shapefile.srid_from_prj(prj) == srid


def test_boundary_download_refuses_a_changed_file(tmp_path):
    from ckanext.rewi_schemas.warehouse import boundaries
    source = boundaries.with_overrides(boundaries.SOURCES['state'],
                                       'http://example.invalid/x.zip',
                                       '0' * 64)

    def opener(request, timeout):
        return io.BytesIO(b'not the pinned file')

    with pytest.raises(boundaries.BoundaryError) as raised:
        boundaries.fetch(source, str(tmp_path), opener=opener)
    assert 'sha256 mismatch' in str(raised.value)
    assert os.listdir(str(tmp_path)) == []

    good = b'pinned bytes'
    import hashlib
    pinned = boundaries.with_overrides(source, sha256=hashlib.sha256(
        good).hexdigest())
    path = boundaries.fetch(pinned, str(tmp_path),
                            opener=lambda r, timeout: io.BytesIO(good))
    assert open(path, 'rb').read() == good
    # Cached: no second download.
    assert boundaries.fetch(pinned, str(tmp_path), opener=None) == path


def test_bcr_has_no_unpinned_default():
    from ckanext.rewi_schemas.warehouse import boundaries
    with pytest.raises(boundaries.BoundaryError):
        boundaries.fetch(boundaries.SOURCES['bcr'], '/nonexistent')


def test_census_sources_are_pinned():
    from ckanext.rewi_schemas.warehouse import boundaries
    for layer in ('state', 'county', 'ecoregion_l3'):
        source = boundaries.SOURCES[layer]
        assert source.url.startswith('https://')
        assert len(source.sha256) == 64


# -- seeding ------------------------------------------------------------------------

def test_uswtdb_turbines_are_grouped_into_projects():
    from ckanext.rewi_schemas.warehouse import seeding
    rows = [
        {'case_id': '1', 'eia_id': '65511', 't_state': 'OK', 'p_name': 'A',
         'p_cap': '250', 'xlong': '-99.7', 'ylat': '36.4', 't_offshore': '0',
         'usgs_pr_id': '99'},
        {'case_id': '2', 'eia_id': '65511', 't_state': 'OK', 'p_name': 'A',
         'p_cap': '250', 'xlong': '-99.8', 'ylat': '36.5', 't_offshore': '0',
         'usgs_pr_id': '99'},
        {'case_id': '3', 'eia_id': '', 't_state': 'TX', 'p_name': 'B',
         'p_cap': '', 'xlong': '-100', 'ylat': '31', 't_offshore': '1',
         'usgs_pr_id': ''},
        {'case_id': '4', 't_state': 'WY', 'xlong': '', 'ylat': ''},
    ]
    facilities = {f['facility_code']: f for f in
                  seeding.uswtdb_facilities(rows)}
    assert set(facilities) == {'WND-OK-E65511', 'WND-TX-U3'}
    assert facilities['WND-OK-E65511']['uswtdb_ids'] == [1, 2]
    assert facilities['WND-OK-E65511']['aliases'] == ['USWTDB-PR-99',
                                                      'EIA-65511']
    assert facilities['WND-TX-U3']['technology'] == 'wind_offshore'
    assert seeding.uswtdb_facilities(rows, states=['TX'])[0][
        'facility_code'] == 'WND-TX-U3'


def test_uspvdb_rows_become_facilities():
    from ckanext.rewi_schemas.warehouse import seeding
    rows = [{'case_id': '400011', 'eia_id': '2953', 'p_state': 'OK',
             'p_name': 'Mustang', 'p_cap_ac': '2.5', 'xlong': '-97.6',
             'ylat': '35.4'}]
    (facility,) = seeding.uspvdb_facilities(rows)
    assert facility['facility_code'] == 'SOL-OK-E2953'
    assert facility['uspvdb_id'] == 400011
    assert facility['aliases'] == ['USPVDB-400011', 'EIA-2953']


# -- configuration ---------------------------------------------------------------------

@pytest.mark.skipif(INI is None, reason='40-warehouse.ini not available')
def test_ini_fragment_declares_every_connection_from_the_environment():
    parser = configparser.ConfigParser(interpolation=None)
    parser.read(INI)
    section = parser['app:main']
    for role in ('owner', 'loader', 'mart', 'dossier'):
        assert section['rewi.warehouse.{}_url'.format(role)] == \
            '%(CKAN_REWI_WH_{}_URL)s'.format(role.upper())
    assert section['rewi.warehouse.spatial_match_m'] == '2000'
    # No analyst credentials ever reach CKAN.
    assert not any('analyst' in key for key in section)


def test_settings_from_a_mapping():
    from ckanext.rewi_schemas.warehouse import config
    settings = config.settings({'ckan.storage_path': '/data',
                                'rewi.warehouse.spatial_match_m': '500',
                                'rewi.warehouse.gbif_enabled': 'false'})
    assert settings.archive_root == '/data/evidence_archive'
    assert settings.boundaries_root == '/data/evidence_boundaries'
    assert settings.spatial_match_m == 500.0
    assert settings.gbif_enabled is False
    assert settings.confidential_tiers == ('meta_only', 'private')


def test_sql_files_never_grant_fact_tables_to_app_or_mart():
    from ckanext.rewi_schemas.warehouse import migrate
    with open(os.path.join(migrate.SQL_DIR, '0001_initial_up.sql')) as fh:
        sql = fh.read()
    grants = [line for line in sql.splitlines()
              if line.strip().startswith('GRANT') and
              ('wh_app' in line or 'wh_mart' in line)]
    for line in grants:
        for schema in ('camtrap', 'movement', 'facility.', 'operations',
                       'effort', 'lineage'):
            assert schema not in line, line


# -- eligibility (architecture.md 6.7) ------------------------------------------

def test_embargo_ends_at_midnight_utc_on_the_date():
    import datetime
    from ckanext.rewi_schemas.warehouse import eligibility
    day = datetime.date(2027, 3, 1)
    assert eligibility.is_embargoed('2027-03-02', today=day)
    assert not eligibility.is_embargoed('2027-03-01', today=day)
    assert not eligibility.is_embargoed('2027-02-28', today=day)
    assert not eligibility.is_embargoed(None, today=day)
    assert not eligibility.is_embargoed('', today=day)
    assert not eligibility.is_embargoed('not a date', today=day)
    assert eligibility.is_embargoed(datetime.datetime(2027, 3, 2, 5),
                                    today=day)


def test_loadable_needs_contribution_no_embargo_and_validity():
    import datetime
    from ckanext.rewi_schemas.warehouse import eligibility as el
    day = datetime.date(2027, 3, 1)
    assert el.loadable(True, None, 'success', today=day)
    assert el.loadable(True, '2027-03-01', 'success', today=day)
    for contributed, until, status, reason in (
            (False, None, 'success', el.NOT_CONTRIBUTED),
            (True, '2027-03-02', 'success', el.EMBARGOED),
            (True, None, 'failure', el.NOT_VALID),
            (True, None, None, el.NOT_VALID)):
        result = el.evaluate(contributed, until, status, today=day)
        assert not result.loadable and result.reason == reason
    # A failed re-validation keeps the last good load (5.2 step 5); losing
    # contribution or an embargo does not.
    assert el.evaluate(True, None, 'failure', today=day).keeps_load
    assert not el.evaluate(False, None, 'success', today=day).keeps_load
    assert el.evaluate(True, '2027-04-01', 'success',
                       today=day).withdraw_reason == el.EMBARGOED


def test_package_eligibility_follows_the_contribution_rule():
    from ckanext.rewi_schemas.warehouse import eligibility as el
    base = {'type': 'dataset', 'state': 'active',
            'rewi_package_type': 'camtrap_dp_1_0_2',
            'rewi_package_validation_status': 'success'}
    assert el.for_package(dict(base, rewi_access_tier='public')).loadable
    restricted = dict(base, rewi_access_tier='meta_only',
                      rewi_allow_aggregate_use='false')
    assert el.for_package(restricted).reason == el.NOT_CONTRIBUTED
    assert el.for_package(dict(restricted, rewi_allow_aggregate_use='true')
                          ).loadable
    assert el.for_package(dict(base, rewi_access_tier='private',
                               rewi_allow_aggregate_use=True)).loadable
    # Facility registers are always contributed.
    assert el.for_package(dict(restricted,
                               rewi_package_type='rewi_facility_v1')
                          ).loadable
    # The validation job's verdict wins over the not-yet-written field.
    pending = dict(base, rewi_access_tier='public',
                   rewi_package_validation_status='pending')
    assert not el.for_package(pending).loadable
    assert el.for_package(pending, validation_status='success').loadable
    assert el.for_package(dict(base, rewi_access_tier='public',
                               state='deleted')).reason == el.NOT_ACTIVE
    assert el.for_package(dict(base, rewi_access_tier='public',
                               rewi_embargo_until='2999-01-01')
                          ).reason == el.EMBARGOED


def test_retention_keeps_withdrawn_archives():
    from ckanext.rewi_schemas.warehouse import loader
    plan = loader.plan_retention([('p', 1, 'superseded'), ('p', 2, 'withdrawn'),
                                  ('p', 3, 'refused')])
    assert plan == {'p': [1, 2]}


@pytest.mark.parametrize('kind', ['project', 'paper'])
def test_project_and_paper_syncs_refresh_the_marts(monkeypatch, kind):
    """The marts count projects and papers (mart.public_stats), so a
    project or paper save asks for a refresh, as a dataset change does."""
    pytest.importorskip('ckan.plugins.toolkit')
    from ckanext.rewi_schemas.warehouse import catalog, jobs
    monkeypatch.setattr(catalog, 'upsert_organization', lambda *a, **k: None)
    monkeypatch.setattr(catalog, 'upsert_project', lambda *a, **k: None)
    monkeypatch.setattr(catalog, 'upsert_paper', lambda *a, **k: None)
    outcome = jobs.sync_record(None, {'id': 'x', 'type': kind,
                                      'state': 'active'})
    assert outcome['refresh_marts'] is True
    assert outcome['retract'] is False
