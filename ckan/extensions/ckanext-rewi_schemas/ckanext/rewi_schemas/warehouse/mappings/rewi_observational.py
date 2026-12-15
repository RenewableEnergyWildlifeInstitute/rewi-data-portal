# encoding: utf-8
"""REWI Observational 1.0.0 -> core.* (shared REWI tables) and
renewable_wildlife_obs.* (surveys, observations).

- **Sites, sampling locations and taxa** are loaded by
  :mod:`.rewi_core`, as for every REWI type: ``core.rewi_site``,
  ``core.site`` (one per sampling location), ``core.sampling_location``
  (with ``sampling_location_dimensions``, ``sampling_location_facilities``
  and ``sampling_location_solar_arrays`` folded in),
  ``core.sampling_location_habitat``, ``_management``, ``_group`` and
  ``core.package_taxon``; facilities are resolved per sampling location
  from the site's EIA plant code, the dataset's facilities, then the point.
- Surveys and observations take their sampling location's facility (an
  opportunistic sighting without a location takes its site's).
- **Search effort** is derived per survey as the standard's user guide
  defines it (time x people x coverage); see the comment on
  ``renewable_wildlife_obs.survey`` in sql/0003_plot_surveys_up.sql.
  effort.v_plot_effort reads it.
- **Taxa**: ``scientificName`` is linked to ``core.taxon`` through the GBIF
  match the loader made for ``taxa``; names only the opportunistic
  sightings use are linked when ``core.taxon_match`` already knows them.
  The verbatim name is always kept.
- **Not loaded** (validated and archived only; the Warehouse has no tables
  for them yet): ``site_references``, ``turbines``, ``transmission_lines``,
  ``curtailment_regimes``, ``turbine_curtailment_regimes``,
  ``sampling_location_turbines`` and ``sampling_location_powerlines``. A load whose
  package has rows in them says so in a warning (``NOT_LOADED``).
- Fields holding several ``;``-separated vocabulary values
  (``"rewi:separator"``: ``behavior``, ``managementMethods``) become
  ``text[]``.
"""
from ckanext.rewi_schemas.warehouse.mappings import rewi_core
from ckanext.rewi_schemas.warehouse.mappings.common import (
    count_rows, execute, point, staged_or_empty, text_list)

MAPPING_VERSION = '5'
SLICE_TABLES = ['renewable_wildlife_obs.observation',
                'renewable_wildlife_obs.survey_covariate',
                'renewable_wildlife_obs.survey'] + rewi_core.SLICE_TABLES
#: Optional roles of the standard with no Warehouse table yet.
NOT_LOADED = ('site_references', 'turbines', 'transmission_lines',
              'curtailment_regimes', 'turbine_curtailment_regimes',
              'sampling_location_turbines', 'sampling_location_powerlines')


def load(conn, staging, ctx):
    surveys = staging['surveys']
    observations = staging['observations']
    core = rewi_core.load(conn, staging, ctx)
    covariates = staged_or_empty(conn, ctx, staging, 'survey_covariates')
    opportunistic = staged_or_empty(conn, ctx, staging,
                                    'opportunistic_observations')
    taxa_table = core.taxa_table
    counts = dict(core.counts)

    counts['renewable_wildlife_obs.survey'] = execute(conn, """
        INSERT INTO renewable_wildlife_obs.survey (
            survey_id, sampling_location_pk, sampling_location_id, event_start, event_end,
            search_duration_min, observer_count, survey_status,
            detections_recorded, primary_observer_id,
            secondary_observer_ids, proportion_searched, searched_area_m2,
            area_reduction_reason, survey_comments, search_minutes,
            search_minutes_source, observers, observers_source,
            person_minutes, area_searched_m2, area_source,
            length_searched_m, core_site_id, facility_id, facility_match,
            {lineage})
        SELECT s."surveyID", l.sampling_location_pk, s."samplingLocationID", s."eventStart",
               s."eventEnd", s."searchDuration_min", s."observerCount",
               s."surveyStatus", s."detectionsRecorded",
               s."primaryObserverID", s."secondaryObserverIDs",
               s."proportionSearched", s."searchedArea_m2",
               s."areaReductionReason", s."surveyComments",
               e.search_minutes,
               CASE WHEN s."searchDuration_min" IS NOT NULL
                    THEN 'reported' ELSE 'event_span' END,
               e.observers,
               CASE WHEN s."observerCount" IS NOT NULL
                    THEN 'reported' ELSE 'observer_ids' END,
               round(e.search_minutes * e.observers, 2),
               round(e.area, 2),
               CASE WHEN s."searchedArea_m2" IS NOT NULL THEN 'reported'
                    WHEN e.area IS NOT NULL THEN 'design' END,
               round(CAST(s."proportionSearched" * l.length_m AS numeric),
                     2),
               l.core_site_id, l.facility_id, l.facility_match, {values}
          FROM {surveys} s
          JOIN core.sampling_location l ON l.package_id = CAST(:package_id AS uuid)
                              AND l.sampling_location_id = s."samplingLocationID"
         CROSS JOIN LATERAL (
               SELECT CASE WHEN s."searchDuration_min" IS NOT NULL
                           THEN CAST(s."searchDuration_min" AS numeric)
                           ELSE round(greatest(CAST(extract(epoch FROM (
                                s."eventEnd" - s."eventStart")) AS numeric),
                                0) / 60.0, 2) END AS search_minutes,
                      coalesce(CAST(s."observerCount" AS integer),
                               1 + CAST((SELECT count(*) FROM unnest(
                                   string_to_array(coalesce(
                                       s."secondaryObserverIDs", ''), ';'))
                                   AS c(code) WHERE btrim(c.code) <> '')
                                   AS integer)) AS observers,
                      CAST(coalesce(s."searchedArea_m2",
                                    s."proportionSearched" * coalesce(
                                        l.design_area_m2,
                                        l.length_m * l.width_m,
                                        pi() * l.radius_m ^ 2))
                           AS numeric) AS area
               ) e
         ORDER BY s._src_row
    """.format(lineage=ctx.lineage_columns(), values=ctx.lineage_values('s'),
               surveys=surveys), ctx.params('surveys'))

    counts['renewable_wildlife_obs.survey_covariate'] = execute(conn, """
        INSERT INTO renewable_wildlife_obs.survey_covariate (
            survey_pk, survey_id, variable, statistic, value, unit, source,
            instrument, {lineage})
        SELECT v.survey_pk, c."surveyID", c."variable", c."statistic",
               c."value", c."unit", c."source", c."instrument", {values}
          FROM {covariates} c
          JOIN renewable_wildlife_obs.survey v ON v.package_id = CAST(:package_id AS uuid)
                            AND v.survey_id = c."surveyID"
         ORDER BY c._src_row
    """.format(lineage=ctx.lineage_columns(), values=ctx.lineage_values('c'),
               covariates=covariates), ctx.params('survey_covariates'))

    taxon_id, taxon_join = rewi_core.taxon_id_sql(taxa_table, 'o."scientificName"')
    surveyed = execute(conn, """
        INSERT INTO renewable_wildlife_obs.observation (
            observation_id, opportunistic, survey_pk, survey_id, sampling_location_pk,
            sampling_location_id, site_pk, site_id, event_start, scientific_name,
            taxon_id, observation_type, quantity, quantity_type,
            individual_id, life_stage, sex, behavior, distance_m,
            distance_uncertainty_m, distance_uncertainty_type,
            detection_interval_start_s, detection_interval_end_s,
            detected_by_primary, detected_by_secondary,
            observation_comments, core_site_id, facility_id, facility_match,
            {lineage})
        SELECT o."observationID", false, v.survey_pk, o."surveyID",
               l.sampling_location_pk, l.sampling_location_id, l.site_pk, l.site_id,
               v.event_start, o."scientificName", {taxon_id},
               o."observationType", o."quantity", o."quantityType",
               o."individualID", o."lifeStage", o."sex", {behavior},
               o."distance_m", o."distanceUncertainty_m",
               o."distanceUncertaintyType", o."detectionIntervalStart_s",
               o."detectionIntervalEnd_s", o."detectedByPrimary",
               o."detectedBySecondary", o."observationComments",
               v.core_site_id, v.facility_id, v.facility_match, {values}
          FROM {observations} o
          JOIN renewable_wildlife_obs.survey v ON v.package_id = CAST(:package_id AS uuid)
                            AND v.survey_id = o."surveyID"
          LEFT JOIN core.sampling_location l ON l.sampling_location_pk = v.sampling_location_pk
          {taxon_join}
         ORDER BY o._src_row
    """.format(lineage=ctx.lineage_columns(), values=ctx.lineage_values('o'),
               taxon_id=taxon_id, taxon_join=taxon_join,
               behavior=text_list('o."behavior"'),
               observations=observations), ctx.params('observations'))

    sightings = execute(conn, """
        INSERT INTO renewable_wildlife_obs.observation (
            observation_id, opportunistic, sampling_location_pk, sampling_location_id, site_pk,
            site_id, event_start, scientific_name, taxon_id,
            observation_type, quantity, quantity_type, life_stage, sex,
            latitude, longitude, geom, coordinate_uncertainty_m,
            observer_id, observation_comments, core_site_id, facility_id,
            facility_match, {lineage})
        SELECT o."opportunisticID", true, l.sampling_location_pk, o."samplingLocationID",
               ps.site_pk, o."siteID", o."eventDate", o."scientificName",
               {taxon_id}, o."observationType", o."quantity",
               o."quantityType", o."lifeStage", o."sex", o."latitude",
               o."longitude", {point}, o."coordinateUncertainty_m",
               o."observerID", o."opportunisticComments", l.core_site_id,
               CASE WHEN l.sampling_location_pk IS NOT NULL THEN l.facility_id
                    ELSE ps.facility_id END,
               CASE WHEN l.sampling_location_pk IS NOT NULL THEN l.facility_match
                    ELSE coalesce(ps.facility_match, 'none') END, {values}
          FROM {opportunistic} o
          LEFT JOIN core.rewi_site ps ON ps.package_id = CAST(:package_id AS uuid)
                                AND ps.site_id = o."siteID"
          LEFT JOIN core.sampling_location l
            ON l.package_id = CAST(:package_id AS uuid)
           AND l.sampling_location_id = o."samplingLocationID"
          {taxon_join}
         ORDER BY o._src_row
    """.format(lineage=ctx.lineage_columns(), values=ctx.lineage_values('o'),
               taxon_id=taxon_id, taxon_join=taxon_join,
               point=point('o', 'latitude', 'longitude'),
               opportunistic=opportunistic),
        ctx.params('opportunistic_observations'))
    counts['renewable_wildlife_obs.observation'] = surveyed + sightings

    for role, table, written in rewi_core.detail_checks(core) + [
            ('surveys', surveys, counts['renewable_wildlife_obs.survey']),
            ('survey_covariates', covariates,
             counts['renewable_wildlife_obs.survey_covariate']),
            ('observations', observations, surveyed)]:
        staged = count_rows(conn, table)
        if staged != written:
            ctx.warn('{}: {} of {} rows loaded (rows referring to unknown '
                     'sampling_locations or surveys were skipped)'.format(
                         role, written, staged))
    for role in NOT_LOADED:
        staged = count_rows(conn, staging[role]) if role in staging else 0
        if staged:
            ctx.warn('{}: {} rows validated and kept with the files, not '
                     'loaded (the Warehouse has no table for them yet)'
                     .format(role, staged))
    return counts
