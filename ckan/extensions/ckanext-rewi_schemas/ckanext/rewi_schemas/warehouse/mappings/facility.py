# encoding: utf-8
"""REWI facility v1 -> core.facility, core.facility_alias,
facility.characteristics and facility.infrastructure_unit.

A facility package is the source of facility codes, so it is handled
differently from the other types:

- ``core.facility`` rows are upserted by ``facility_code``, never deleted
  and re-created, so their ``facility_id`` (the cross-domain join key) stays
  stable across reloads and every camera deployment, tag deployment and
  paper keeps pointing at the right facility.
- A code already registered by *another* package is left alone and
  reported as a warning (first registration wins; the owners must agree
  who maintains it). A code seeded from USWTDB/USPVDB is taken over.
- Facilities from META-ONLY or PRIVATE packages are ``location_confidential``
  (``rewi.warehouse.confidential_tiers``), so public maps show their county
  centroid only (architecture.md 6.6).
- Codes that disappeared from the package are deleted at the end of the
  load (their links elsewhere become NULL, i.e. unresolved).
- ``eia_plant_code`` becomes the alias ``EIA-<code>``, the form seeding
  uses, so other packages can name the facility as ``EIA-<code>`` (alias
  step of architecture.md 1.6). An EIA alias must name one facility: if
  ``EIA-<code>`` already belongs to a *different* facility (a seeded
  USWTDB/USPVDB facility, another package's, or another row of this
  package), the load fails with an error naming both facility codes and
  the previous load stays current. Registering the facility under the
  holder's own code (a seeded code is taken over) is not a conflict.
"""
import sqlalchemy as sa

from ckanext.rewi_schemas.warehouse import catalog, loader
from ckanext.rewi_schemas.warehouse.mappings.common import (
    count_rows, execute, point)

MAPPING_VERSION = '1'

#: Most EIA conflicts listed in the load error.
MAX_EIA_CONFLICTS = 5

#: What loader.withdraw leaves in place when the register is withdrawn
#: (an embargo; registers are always contributed): every other package's
#: facility matches point at these facilities and resolve through these
#: aliases, so removing them would break other contributors' data. The
#: characteristics and infrastructure units are withdrawn.
KEEP_ON_WITHDRAW = ('core.facility', 'core.facility_alias')


def delete_slice(conn, ctx):
    """Everything but core.facility itself (see the module docstring)."""
    params = {'p': ctx.package_id}
    deleted = {}
    for table, column in (('facility.characteristics', 'package_id'),
                          ('facility.infrastructure_unit', 'package_id'),
                          ('core.facility_alias', 'source_package_id')):
        deleted[table] = conn.execute(sa.text(
            'DELETE FROM {} WHERE {} = CAST(:p AS uuid)'.format(
                table, column)), params).rowcount
    return deleted


def retract(conn, package_id):
    """A facility that USWTDB/USPVDB also lists reverts to that source
    instead of disappearing; the generic sweep deletes the others."""
    reverted = conn.execute(sa.text(
        "UPDATE core.facility SET source = CASE WHEN uswtdb_ids IS NOT NULL "
        "THEN 'uswtdb' ELSE 'uspvdb' END, package_id = NULL, resource_id = "
        "NULL, owner_org_id = NULL, load_id = NULL, src_row = NULL, "
        "location_confidential = false WHERE package_id = CAST(:p AS uuid) "
        "AND (uswtdb_ids IS NOT NULL OR uspvdb_id IS NOT NULL)"),
        {'p': package_id}).rowcount
    return {'core.facility(reverted)': reverted}


#: The polygonal part of ``footprint_wkt`` in EPSG:5070, NULL if none.
_FOOTPRINT = (
    "(SELECT CASE WHEN g IS NULL OR ST_IsEmpty(g) THEN NULL ELSE g END "
    "FROM (SELECT CASE WHEN nullif(btrim(s.\"footprint_wkt\"), '') IS NULL "
    "THEN NULL ELSE ST_Multi(ST_CollectionExtract(ST_MakeValid("
    "ST_Transform(ST_SetSRID(ST_GeomFromText(s.\"footprint_wkt\"), 4326), "
    "5070)), 3)) END AS g) z)")


_EIA_CONFLICTS = """
    SELECT CAST(s._src_row AS integer), f.facility_code,
           s."eia_plant_code", h.facility_code, h.source, p.name
      FROM {facilities} s
      JOIN core.facility f ON f.facility_code = upper(btrim(s."facility_code"))
       AND f.package_id = CAST(:p AS uuid)
      JOIN core.facility_alias a
        ON upper(a.alias) = 'EIA-' || s."eia_plant_code"
       AND a.facility_id <> f.facility_id
      JOIN core.facility h ON h.facility_id = a.facility_id
      LEFT JOIN catalog.package p ON p.id = h.package_id
     WHERE s."eia_plant_code" IS NOT NULL
     ORDER BY 1, 4
"""


def _holder(code, source, package_name):
    if source == 'package':
        return '{} (registered by {})'.format(
            code, package_name or 'another package')
    return '{} (seeded from {})'.format(code, (source or '?').upper())


def _check_eia_conflicts(conn, facilities, package_id):
    """Fail the load when an ``eia_plant_code`` names a facility other than
    the row's own (see the module docstring). Runs after this package's
    aliases are written, so a clash with an ``aliases`` entry or between
    two rows of the package is caught too."""
    rows = conn.execute(sa.text(_EIA_CONFLICTS.format(
        facilities=facilities)), {'p': package_id}).fetchall()
    if not rows:
        return
    listed = ['row {}: {} has eia_plant_code {}, but EIA-{} already '
              'belongs to {}'.format(row, code, eia, eia,
                                     _holder(holder, source, name))
              for row, code, eia, holder, source, name
              in rows[:MAX_EIA_CONFLICTS]]
    more = len(rows) - len(listed)
    raise loader.LoadError(
        'An EIA plant code can name only one facility. {}{}. Use the '
        'existing facility_code for that plant (a seeded facility is taken '
        'over) or correct eia_plant_code.'.format(
            '; '.join(listed),
            ' (and {} more)'.format(more) if more else ''))


def load(conn, staging, ctx):
    facilities = staging['facilities']
    counts = {}
    confidential = (ctx.package.access_tier or 'private') in \
        ctx.settings.confidential_tiers
    params = ctx.params('facilities', confidential=confidential)

    staged = count_rows(conn, facilities)
    counts['core.facility'] = execute(conn, """
        INSERT INTO core.facility AS f (facility_code, name, technology,
            capacity_mw, status, commercial_operation_date, geom, centroid,
            location_confidential, source, package_id, resource_id,
            owner_org_id, load_id, src_row)
        SELECT upper(btrim(s."facility_code")), s."name", s."technology",
               s."capacity_mw", s."status", s."commercial_operation_date",
               {footprint}, {point}, :confidential, 'package',
               CAST(:package_id AS uuid), CAST(:resource_id AS uuid),
               CAST(:owner_org_id AS uuid), :load_id,
               CAST(s._src_row AS integer)
          FROM {facilities} s
         ORDER BY s._src_row
        ON CONFLICT (facility_code) DO UPDATE SET
            name = EXCLUDED.name, technology = EXCLUDED.technology,
            capacity_mw = EXCLUDED.capacity_mw, status = EXCLUDED.status,
            commercial_operation_date = EXCLUDED.commercial_operation_date,
            geom = EXCLUDED.geom, centroid = EXCLUDED.centroid,
            location_confidential = EXCLUDED.location_confidential,
            source = 'package', package_id = EXCLUDED.package_id,
            resource_id = EXCLUDED.resource_id,
            owner_org_id = EXCLUDED.owner_org_id,
            load_id = EXCLUDED.load_id, src_row = EXCLUDED.src_row
        WHERE f.package_id IS NULL OR f.source <> 'package'
           OR f.package_id = EXCLUDED.package_id
    """.format(footprint=_FOOTPRINT, point=point('s', 'latitude', 'longitude'),
               facilities=facilities), params)
    if counts['core.facility'] != staged:
        taken = [r[0] for r in conn.execute(sa.text(
            'SELECT f.facility_code FROM {} s JOIN core.facility f ON '
            'f.facility_code = upper(btrim(s."facility_code")) WHERE '
            'f.package_id IS DISTINCT FROM CAST(:p AS uuid) ORDER BY 1'
            .format(facilities)), {'p': ctx.package_id})]
        ctx.warn('Facility codes already registered by another package were '
                 'not changed: {}'.format(', '.join(taken)))

    codes = [r[0] for r in conn.execute(sa.text(
        'SELECT upper(btrim("facility_code")) FROM {}'.format(facilities)))]
    removed = conn.execute(sa.text(
        'DELETE FROM core.facility WHERE package_id = CAST(:p AS uuid) AND '
        'NOT (facility_code = ANY(:codes))'),
        {'p': ctx.package_id, 'codes': codes}).rowcount
    if removed:
        ctx.warn('{} facilities no longer in the package were removed'
                 .format(removed))

    counts['core.facility_alias'] = execute(conn, """
        INSERT INTO core.facility_alias (facility_id, alias, source_package_id)
        SELECT DISTINCT f.facility_id, btrim(a.alias),
               CAST(:package_id AS uuid)
          FROM {facilities} s
          JOIN core.facility f ON f.facility_code = upper(btrim(s."facility_code"))
           AND f.package_id = CAST(:package_id AS uuid)
          CROSS JOIN LATERAL unnest(array_cat(
                string_to_array(s."aliases", '|'),
                CASE WHEN s."eia_plant_code" IS NOT NULL
                     THEN ARRAY['EIA-' || s."eia_plant_code"] END)) a(alias)
         WHERE nullif(btrim(a.alias), '') IS NOT NULL
        ON CONFLICT (facility_id, alias) DO NOTHING
    """.format(facilities=facilities), params)
    _check_eia_conflicts(conn, facilities, ctx.package_id)

    if 'characteristics' in staging:
        counts['facility.characteristics'] = execute(conn, """
            INSERT INTO facility.characteristics (facility_id, facility_code,
                valid_from, valid_to, panel_mount, panel_height_min_m,
                row_spacing_m, ground_cover_ratio, fence_type,
                fence_height_m, wildlife_permeable_fence, vegetation_cover,
                total_area_ha, lighting, turbine_count, hub_height_m,
                rotor_diameter_m, {lineage})
            SELECT f.facility_id, upper(btrim(c."facility_code")),
                   c."valid_from", c."valid_to", c."panel_mount",
                   c."panel_height_min_m", c."row_spacing_m",
                   c."ground_cover_ratio", c."fence_type", c."fence_height_m",
                   c."wildlife_permeable_fence", c."vegetation_cover",
                   c."total_area_ha", c."lighting", c."turbine_count",
                   c."hub_height_m", c."rotor_diameter_m", {values}
              FROM {table} c
              LEFT JOIN core.facility f
                ON f.facility_code = upper(btrim(c."facility_code"))
             ORDER BY c._src_row
        """.format(lineage=ctx.lineage_columns(),
                   values=ctx.lineage_values('c'),
                   table=staging['characteristics']),
            ctx.params('characteristics'))

    if 'infrastructure' in staging:
        counts['facility.infrastructure_unit'] = execute(conn, """
            INSERT INTO facility.infrastructure_unit (unit_id, facility_id,
                facility_code, unit_type, geom, capacity_mw, hub_height_m,
                rotor_diameter_m, commissioned_date, decommissioned_date,
                {lineage})
            SELECT u."unit_id", f.facility_id, upper(btrim(u."facility_code")),
                   u."unit_type",
                   coalesce(CASE WHEN nullif(btrim(u."geometry_wkt"), '')
                                 IS NOT NULL THEN ST_MakeValid(ST_SetSRID(
                                 ST_GeomFromText(u."geometry_wkt"), 4326)) END,
                            {point}),
                   u."capacity_mw", u."hub_height_m", u."rotor_diameter_m",
                   u."commissioned_date", u."decommissioned_date", {values}
              FROM {table} u
              LEFT JOIN core.facility f
                ON f.facility_code = upper(btrim(u."facility_code"))
             ORDER BY u._src_row
        """.format(lineage=ctx.lineage_columns(),
                   values=ctx.lineage_values('u'),
                   point=point('u', 'latitude', 'longitude'),
                   table=staging['infrastructure']),
            ctx.params('infrastructure'))

    catalog.relink_facility_codes(conn, codes)
    ctx.facility_ids.update(r[0] for r in conn.execute(sa.text(
        'SELECT facility_id::text FROM core.facility WHERE package_id = '
        'CAST(:p AS uuid)'), {'p': ctx.package_id}))
    return counts
