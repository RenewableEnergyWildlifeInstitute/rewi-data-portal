# encoding: utf-8
"""REWI movement v1 (Movebank attribute names) -> movement.*.

- ``reference-data``: one row per tag deployment, giving ``movement.animal``
  (per ``animal-id``, taxon matched through GBIF), ``movement.tag`` (per
  ``tag-id``) and ``movement.tag_deployment``, which carries the facility
  link (``study-site`` = ``facility:<code>``, aliases, the dataset's
  facilities, then the deploy-on point).
- ``gps``: one ``movement.gps_fix`` per fix, attached to the tag deployment
  of the same tag and animal whose deploy-on/off window contains the fix
  (the latest one starting before it). Yearly partitions are created first.
"""
import sqlalchemy as sa

from ckanext.rewi_schemas.warehouse import taxa
from ckanext.rewi_schemas.warehouse.mappings.common import (
    count_rows, execute, point)

MAPPING_VERSION = '1'
SLICE_TABLES = ['movement.gps_fix', 'movement.tag_deployment',
                'movement.tag', 'movement.animal']


def load(conn, staging, ctx):
    reference = staging['reference-data']
    gps = staging['gps']
    counts = {}
    params = ctx.params('reference-data')
    taxa_table = ctx.taxa_table(conn)

    counts['movement.animal'] = execute(conn, """
        INSERT INTO movement.animal (animal_id, animal_taxon, taxon_id,
            animal_sex, animal_life_stage, animal_mass, {lineage})
        SELECT DISTINCT ON (r."animal-id") r."animal-id", r."animal-taxon",
               t.taxon_id, r."animal-sex", r."animal-life-stage",
               r."animal-mass", {values}
          FROM {reference} r
          LEFT JOIN {taxa_table} t ON t.verbatim_name = {name}
         ORDER BY r."animal-id", r._src_row
    """.format(lineage=ctx.lineage_columns(), values=ctx.lineage_values('r'),
               reference=reference, taxa_table=taxa_table,
               name=taxa.normalised('r."animal-taxon"')), params)

    counts['movement.tag'] = execute(conn, """
        INSERT INTO movement.tag (tag_id, tag_manufacturer_name, tag_model,
                                  {lineage})
        SELECT DISTINCT ON (r."tag-id") r."tag-id",
               r."tag-manufacturer-name", r."tag-model", {values}
          FROM {reference} r
         ORDER BY r."tag-id", r._src_row
    """.format(lineage=ctx.lineage_columns(), values=ctx.lineage_values('r'),
               reference=reference), params)

    facility = ctx.resolve_facilities(conn, 'reference-data',
                                      key_column='tag-id')
    counts['movement.tag_deployment'] = execute(conn, """
        INSERT INTO movement.tag_deployment (tag_pk, animal_pk, tag_id,
            animal_id, deploy_on_date, deploy_off_date, deploy_on_latitude,
            deploy_on_longitude, geom, attachment_type, study_site,
            deployment_comments, facility_id, facility_match, {lineage})
        SELECT tg.tag_pk, a.animal_pk, r."tag-id", r."animal-id",
               r."deploy-on-date", r."deploy-off-date",
               r."deploy-on-latitude", r."deploy-on-longitude", {point},
               r."attachment-type", r."study-site", r."deployment-comments",
               f.facility_id, f.facility_match, {values}
          FROM {reference} r
          JOIN {facility} f ON f.src_row = r._src_row
          JOIN movement.tag tg ON tg.package_id = CAST(:package_id AS uuid)
                              AND tg.tag_id = r."tag-id"
          JOIN movement.animal a ON a.package_id = CAST(:package_id AS uuid)
                                AND a.animal_id = r."animal-id"
         ORDER BY r._src_row
    """.format(lineage=ctx.lineage_columns(), values=ctx.lineage_values('r'),
               point=point('r', 'deploy-on-latitude', 'deploy-on-longitude'),
               reference=reference, facility=facility), params)

    years = [row[0] for row in conn.execute(sa.text(
        'SELECT DISTINCT CAST(extract(year FROM "timestamp" AT TIME ZONE '
        "'UTC') AS integer) FROM {} WHERE \"timestamp\" IS NOT NULL".format(
            gps)))]
    ctx.ensure_gps_partitions(conn, years)

    counts['movement.gps_fix'] = execute(conn, """
        INSERT INTO movement.gps_fix (tag_deployment_pk, event_id, visible,
            event_time, location_long, location_lat, geom, gps_hdop,
            gps_satellite_count, height_above_ellipsoid, sensor_type,
            tag_local_identifier, individual_local_identifier, {lineage})
        SELECT td.tag_deployment_pk, g."event-id", g."visible",
               g."timestamp", g."location-long", g."location-lat", {point},
               g."gps:hdop", g."gps:satellite-count",
               g."height-above-ellipsoid", g."sensor-type",
               g."tag-local-identifier", g."individual-local-identifier",
               {values}
          FROM {gps} g
          LEFT JOIN LATERAL (
                SELECT t.tag_deployment_pk FROM movement.tag_deployment t
                 WHERE t.package_id = CAST(:package_id AS uuid)
                   AND t.tag_id = g."tag-local-identifier"
                   AND t.animal_id = g."individual-local-identifier"
                   AND t.deploy_on_date <= g."timestamp"
                   AND (t.deploy_off_date IS NULL
                        OR g."timestamp" <= t.deploy_off_date)
                 ORDER BY t.deploy_on_date DESC LIMIT 1) td ON true
         WHERE g."timestamp" IS NOT NULL
         ORDER BY g._src_row
    """.format(lineage=ctx.lineage_columns(), values=ctx.lineage_values('g'),
               point=point('g', 'location-lat', 'location-long'), gps=gps),
        ctx.params('gps'))

    orphans = conn.execute(sa.text(
        'SELECT count(*) FROM movement.gps_fix WHERE package_id = '
        'CAST(:p AS uuid) AND tag_deployment_pk IS NULL'),
        {'p': ctx.package_id}).scalar()
    if orphans:
        ctx.warn('{} GPS fixes fall outside every tag deployment window and '
                 'are not linked to a facility'.format(orphans))
    staged = count_rows(conn, gps)
    if staged != counts['movement.gps_fix']:
        ctx.warn('gps: {} of {} fixes loaded'.format(
            counts['movement.gps_fix'], staged))
    return counts
