# encoding: utf-8
"""Camtrap DP 1.0.2 -> camtrap.deployment / media / observation.

- Facilities are resolved per deployment (architecture.md 1.6): the
  ``deploymentGroups`` value ``facility:<code>``, then aliases and the
  dataset's ``rewi_facilities``, then the deployment point within
  ``spatial_match_m`` of a facility.
- Each ``locationID`` (or the deployment, when it has none) becomes a
  ``core.site`` whose role comes from a ``site_role:<inside|edge|control|
  reference>`` deployment tag, as in the shipped example.
- ``scientificName`` is linked to ``core.taxon`` through the GBIF match the
  loader made; the verbatim name is always kept.
- Media files are never fetched: ``file_path`` keeps the uploader's link.
"""
from ckanext.rewi_schemas.warehouse import taxa
from ckanext.rewi_schemas.warehouse.mappings.common import (
    col, count_rows, execute, point, site_role, tag_value)

MAPPING_VERSION = '1'
SLICE_TABLES = ['camtrap.observation', 'camtrap.media', 'camtrap.deployment',
                'core.site']


def _site_key(alias: str) -> str:
    return ("coalesce(nullif(btrim({}), ''), {})".format(
        col(alias, 'locationID'), col(alias, 'deploymentID')))


def load(conn, staging, ctx):
    deployments = staging['deployments']
    media = staging['media']
    observations = staging['observations']
    counts = {}

    facility = ctx.resolve_facilities(conn, 'deployments',
                                      key_column='deploymentID')
    params = ctx.params('deployments')

    counts['core.site'] = execute(conn, """
        INSERT INTO core.site (site_key, facility_id, site_role, geom,
                               {lineage})
        SELECT DISTINCT ON (site_key) site_key, facility_id, role, geom,
               CAST(:package_id AS uuid), CAST(:resource_id AS uuid),
               CAST(:owner_org_id AS uuid), :load_id, src_row
          FROM (SELECT {site_key} AS site_key, f.facility_id,
                       {role} AS role, {point} AS geom,
                       CAST(d._src_row AS integer) AS src_row
                  FROM {deployments} d
                  JOIN {facility} f ON f.src_row = d._src_row) s
         ORDER BY site_key, src_row
    """.format(lineage=ctx.lineage_columns(), site_key=_site_key('d'),
               role=site_role(tag_value(col('d', 'deploymentTags'),
                                        'site_role')),
               point=point('d', 'latitude', 'longitude'),
               deployments=deployments, facility=facility), params)

    counts['camtrap.deployment'] = execute(conn, """
        INSERT INTO camtrap.deployment (
            deployment_id, location_id, location_name, latitude, longitude,
            geom, coordinate_uncertainty, deployment_start, deployment_end,
            setup_by, camera_id, camera_model, camera_delay, camera_height,
            camera_depth, camera_tilt, camera_heading, detection_distance,
            timestamp_issues, bait_use, feature_type, habitat,
            deployment_groups, deployment_tags, deployment_comments,
            site_id, facility_id, facility_match, {lineage})
        SELECT d."deploymentID", d."locationID", d."locationName",
               d."latitude", d."longitude", {point},
               d."coordinateUncertainty", d."deploymentStart",
               d."deploymentEnd", d."setupBy", d."cameraID",
               d."cameraModel", d."cameraDelay", d."cameraHeight",
               d."cameraDepth", d."cameraTilt", d."cameraHeading",
               d."detectionDistance", d."timestampIssues", d."baitUse",
               d."featureType", d."habitat", d."deploymentGroups",
               d."deploymentTags", d."deploymentComments",
               s.site_id, f.facility_id, f.facility_match, {values}
          FROM {deployments} d
          JOIN {facility} f ON f.src_row = d._src_row
          LEFT JOIN core.site s ON s.package_id = CAST(:package_id AS uuid)
                               AND s.site_key = {site_key}
         ORDER BY d._src_row
    """.format(lineage=ctx.lineage_columns(),
               point=point('d', 'latitude', 'longitude'),
               values=ctx.lineage_values('d'), deployments=deployments,
               facility=facility, site_key=_site_key('d')), params)

    counts['camtrap.media'] = execute(conn, """
        INSERT INTO camtrap.media (
            media_id, deployment_pk, deployment_id, capture_method,
            timestamp, file_path, file_public, file_name, file_mediatype,
            exif_data, favorite, media_comments, {lineage})
        SELECT m."mediaID", d.deployment_pk, m."deploymentID",
               m."captureMethod", m."timestamp", m."filePath",
               m."filePublic", m."fileName", m."fileMediatype",
               CAST(m."exifData" AS text), m."favorite", m."mediaComments",
               {values}
          FROM {media} m
          JOIN camtrap.deployment d
            ON d.package_id = CAST(:package_id AS uuid)
           AND d.deployment_id = m."deploymentID"
         ORDER BY m._src_row
    """.format(lineage=ctx.lineage_columns(), values=ctx.lineage_values('m'),
               media=media), ctx.params('media'))

    taxa_table = ctx.taxa_table(conn)
    counts['camtrap.observation'] = execute(conn, """
        INSERT INTO camtrap.observation (
            observation_id, deployment_pk, deployment_id, media_pk, media_id,
            event_id, event_start, event_end, observation_level,
            observation_type, camera_setup_type, scientific_name, taxon_id,
            count, life_stage, sex, behavior, individual_id,
            individual_position_radius, individual_position_angle,
            individual_speed, bbox_x, bbox_y, bbox_width, bbox_height,
            classification_method, classified_by, classification_timestamp,
            classification_probability, observation_tags,
            observation_comments, {lineage})
        SELECT o."observationID", d.deployment_pk, o."deploymentID",
               m.media_pk, o."mediaID", o."eventID", o."eventStart",
               o."eventEnd", o."observationLevel", o."observationType",
               o."cameraSetupType", o."scientificName", t.taxon_id,
               o."count", o."lifeStage", o."sex", o."behavior",
               o."individualID", o."individualPositionRadius",
               o."individualPositionAngle", o."individualSpeed", o."bboxX",
               o."bboxY", o."bboxWidth", o."bboxHeight",
               o."classificationMethod", o."classifiedBy",
               o."classificationTimestamp", o."classificationProbability",
               o."observationTags", o."observationComments", {values}
          FROM {observations} o
          JOIN camtrap.deployment d
            ON d.package_id = CAST(:package_id AS uuid)
           AND d.deployment_id = o."deploymentID"
          LEFT JOIN camtrap.media m
            ON m.package_id = CAST(:package_id AS uuid)
           AND m.media_id = o."mediaID"
          LEFT JOIN {taxa_table} t
            ON t.verbatim_name = {name}
         ORDER BY o._src_row
    """.format(lineage=ctx.lineage_columns(), values=ctx.lineage_values('o'),
               observations=observations, taxa_table=taxa_table,
               name=taxa.normalised('o."scientificName"')),
        ctx.params('observations'))

    for role, table, target in (('media', media, 'camtrap.media'),
                                ('observations', observations,
                                 'camtrap.observation')):
        staged = count_rows(conn, table)
        if staged != counts[target]:
            ctx.warn('{}: {} of {} rows loaded (rows referring to unknown '
                     'deployments were skipped)'.format(
                         role, counts[target], staged))
    return counts
