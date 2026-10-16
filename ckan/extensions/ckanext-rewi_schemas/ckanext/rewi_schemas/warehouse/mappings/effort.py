# encoding: utf-8
"""REWI effort v1 -> effort.survey_effort (+ core.site).

Carcass searches, acoustic detector nights, telemetry tag-days and point
counts. Camera-trap effort is never typed in: it is derived from Camtrap
deployments (``effort.v_camtrap_effort``). Each ``site_id`` becomes a
``core.site`` of the package with its ``site_role``; each row is linked to
a facility (``facility_code``, aliases, the dataset's facilities, then its
point) and to the dataset's research project.
"""
from ckanext.rewi_schemas.warehouse.mappings.common import (
    execute, point, site_role)

MAPPING_VERSION = '1'
SLICE_TABLES = ['effort.survey_effort', 'core.site']


def load(conn, staging, ctx):
    effort = staging['effort']
    facility = ctx.resolve_facilities(conn, 'effort', key_column='effort_id')
    params = ctx.params('effort')
    counts = {}
    counts['core.site'] = execute(conn, """
        INSERT INTO core.site (site_key, facility_id, site_role, geom,
                               {lineage})
        SELECT DISTINCT ON (e."site_id") e."site_id", f.facility_id,
               {role}, {point}, CAST(:package_id AS uuid),
               CAST(:resource_id AS uuid), CAST(:owner_org_id AS uuid),
               :load_id, CAST(e._src_row AS integer)
          FROM {effort} e
          JOIN {facility} f ON f.src_row = e._src_row
         ORDER BY e."site_id", e._src_row
    """.format(lineage=ctx.lineage_columns(), role=site_role('e."site_role"'),
               point=point('e', 'latitude', 'longitude'), effort=effort,
               facility=facility), params)
    counts['effort.survey_effort'] = execute(conn, """
        INSERT INTO effort.survey_effort (effort_id, facility_id,
            facility_match, site_id, project_id, method, start_ts, end_ts,
            effort_value, effort_unit, target_taxa, notes, {lineage})
        SELECT e."effort_id", f.facility_id, f.facility_match, s.site_id,
               CAST(:project_id AS uuid), e."method", e."start_ts",
               e."end_ts", e."effort_value", e."effort_unit",
               e."target_taxa", e."notes", {values}
          FROM {effort} e
          JOIN {facility} f ON f.src_row = e._src_row
          LEFT JOIN core.site s ON s.package_id = CAST(:package_id AS uuid)
                               AND s.site_key = e."site_id"
         ORDER BY e._src_row
    """.format(lineage=ctx.lineage_columns(), values=ctx.lineage_values('e'),
               effort=effort, facility=facility), params)
    return counts
