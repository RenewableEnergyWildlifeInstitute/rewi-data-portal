# encoding: utf-8
"""REWI operations v1 -> operations.schedule.

Each activity is linked to its facility through ``facility_code`` (then
aliases and the dataset's ``rewi_facilities``; the schedule has no point,
so there is no spatial step), and to an infrastructure unit of that
facility when ``unit_id`` names one.
"""
import sqlalchemy as sa

from ckanext.rewi_schemas.warehouse.mappings.common import execute

MAPPING_VERSION = '1'
SLICE_TABLES = ['operations.schedule']


def load(conn, staging, ctx):
    schedule = staging['schedule']
    facility = ctx.resolve_facilities(conn, 'schedule', key_column='event_id')
    count = execute(conn, """
        INSERT INTO operations.schedule (event_id, facility_id, facility_code,
            facility_match, unit_pk, unit_id, activity_type, start_ts, end_ts,
            rrule, parameters, notes, {lineage})
        SELECT s."event_id", f.facility_id, upper(btrim(s."facility_code")),
               f.facility_match, u.unit_pk, s."unit_id", s."activity_type",
               s."start_ts", s."end_ts", nullif(btrim(s."rrule"), ''),
               s."parameters", s."notes", {values}
          FROM {schedule} s
          JOIN {facility} f ON f.src_row = s._src_row
          LEFT JOIN LATERAL (
                SELECT min(i.unit_pk) AS unit_pk
                  FROM facility.infrastructure_unit i
                 WHERE i.unit_id = s."unit_id"
                   AND (f.facility_id IS NULL OR i.facility_id = f.facility_id)
          ) u ON true
         ORDER BY s._src_row
    """.format(lineage=ctx.lineage_columns(), values=ctx.lineage_values('s'),
               schedule=schedule, facility=facility), ctx.params('schedule'))
    unknown_units = conn.execute(sa.text(
        'SELECT count(*) FROM operations.schedule WHERE package_id = '
        "CAST(:p AS uuid) AND nullif(btrim(unit_id), '') IS NOT NULL AND "
        'unit_pk IS NULL'), {'p': ctx.package_id}).scalar()
    if unknown_units:
        ctx.warn('{} schedule rows name an infrastructure unit the Warehouse '
                 'does not know'.format(unknown_units))
    return {'operations.schedule': count}
