# encoding: utf-8
"""REWI Observational 1.0.0 -> renewable_wildlife_obs.* (+ core.site).

- **Facilities** are resolved per location (architecture.md 1.6). The
  reference is the location's site's EIA plant code as ``EIA-<code>``
  (``site_facilities.eiaPlantCode``, one row per site), which resolves at
  the alias step, so every location of a site with a known plant gets that
  facility with ``facility_match = alias``. Without one (or when the code
  names no facility) come the dataset's ``rewi_facilities``, then the
  location point within ``spatial_match_m`` of a facility, then the review
  queue, labelled with the reference or with the location and its point.
  The manifest cannot spell the ``EIA-`` prefix (an ``explicit`` pattern
  can only cut a code out of a field), so the mapping builds the reference
  column itself; the spatial columns come from the manifest. Facilities are
  never created here: only facility packages and seeding register them.
- A site takes the facility most of its locations resolved to; surveys and
  observations take their location's (an opportunistic sighting without a
  location takes its site's).
- Each location becomes a ``core.site`` (``site_key`` = ``samplingLocationID``).
  Its role: ``inside`` for a location on a facility site's infrastructure,
  ``control`` for one marked ``notOnFacility`` at a facility site, and
  ``reference`` for every location of a non-facility site.
- **Search effort** is derived per survey as the standard's user guide
  defines it (time x people x coverage); see the comment on ``renewable_wildlife_obs.survey``
  in sql/0003_plot_surveys_up.sql. effort.v_plot_effort reads it.
- **Taxa**: ``scientificName`` is linked to ``core.taxon`` through the GBIF
  match the loader made for ``observations``; names only the opportunistic
  sightings or the taxon list use are linked when ``core.taxon_match``
  already knows them. The verbatim name is always kept.
- ``sampling_location_dimensions`` (plot size and shape) and the facility tables
  ``sampling_location_facilities`` and ``sampling_location_solar_arrays`` (tracking type,
  panel density, planting, grading and fencing) are folded into ``renewable_wildlife_obs.sampling_location``, one row each per
  location.
- ``sampling_location_habitats``, ``sampling_location_management`` and ``sampling_location_groups``
  go to their own tables keyed to ``renewable_wildlife_obs.sampling_location``.
- **Not loaded** (validated and archived only; the Warehouse has no tables
  for them yet): ``site_references``, ``turbines``, ``transmission_lines``,
  ``curtailment_regimes``, ``turbine_curtailment_regimes``,
  ``sampling_location_turbines`` and ``sampling_location_powerlines``. A load whose
  package has rows in them says so in a warning (``NOT_LOADED``).
- Fields holding several ``;``-separated vocabulary values
  (``"rewi:separator"``: ``behavior``, ``managementMethods``) become
  ``text[]``.
"""
import sqlalchemy as sa

from ckanext.rewi_schemas.warehouse import staging as wh_staging
from ckanext.rewi_schemas.warehouse import taxa
from ckanext.rewi_schemas.warehouse.mappings.common import (
    count_rows, execute, point)

MAPPING_VERSION = '4'
SLICE_TABLES = ['renewable_wildlife_obs.observation', 'renewable_wildlife_obs.survey_covariate', 'renewable_wildlife_obs.survey',
                'renewable_wildlife_obs.sampling_location_group', 'renewable_wildlife_obs.sampling_location_management',
                'renewable_wildlife_obs.sampling_location_habitat', 'renewable_wildlife_obs.sampling_location', 'renewable_wildlife_obs.taxon',
                'renewable_wildlife_obs.site', 'core.site']
#: Column the mapping adds to the staged locations: the facility reference
#: of the location's site.
REFERENCE_COLUMN = '_rewi_facility_ref'
#: siteType values that are energy facilities (vocabularies/site-types.csv).
FACILITY_SITE_TYPES = ('solarFacility', 'windFacility', 'transmission')
#: Optional roles of the standard with no Warehouse table yet.
NOT_LOADED = ('site_references', 'turbines', 'transmission_lines',
              'curtailment_regimes', 'turbine_curtailment_regimes',
              'sampling_location_turbines', 'sampling_location_powerlines')
_MATCH_RANK = ("CASE {} WHEN 'explicit' THEN 0 WHEN 'alias' THEN 1 "
               "WHEN 'spatial' THEN 2 ELSE 3 END")


def _table(conn, ctx, staging, role):
    """The staging table of ``role``, or an empty one with the same typed
    columns when the package has no file for that optional role."""
    if role in staging:
        return staging[role]
    fields = ctx.ptype.resources[role].descriptor().get('fields') or []
    name = 'pg_temp.{}'.format(wh_staging.quote_ident('_rewi_empty_' + role))
    conn.execute(sa.text('DROP TABLE IF EXISTS {}'.format(name)))
    columns = ''.join('{} {}, '.format(wh_staging.quote_ident(f['name']),
                                       wh_staging.pg_type(f))
                      for f in fields)
    conn.execute(sa.text('CREATE TEMP TABLE {} ({}_src_row bigint) ON COMMIT '
                         'DROP'.format(name, columns)))
    return name


def _add_references(conn, locations, site_facilities):
    """``EIA-<eiaPlantCode>`` of each location's site, on the staged
    locations, for the facility resolution."""
    conn.execute(sa.text('ALTER TABLE {} ADD COLUMN {} text'.format(
        locations, REFERENCE_COLUMN)))
    conn.execute(sa.text(
        'UPDATE {loc} l SET {ref} = \'EIA-\' || CAST(sf."eiaPlantCode" AS '
        'text) FROM {sf} sf WHERE sf."siteID" = l."siteID" AND '
        'sf."eiaPlantCode" IS NOT NULL'.format(
            loc=locations, ref=REFERENCE_COLUMN, sf=site_facilities)))


def _list(expr):
    """SQL for a ``;``-separated text column as ``text[]`` (NULL if blank)."""
    return "string_to_array(nullif({}, ''), ';')".format(expr)


def _taxon_id(taxa_table, name_expr):
    """SQL for the taxon id of a verbatim name: the load's GBIF match, else
    the cached one (needs ``LEFT JOIN core.taxon_match tm``)."""
    return 'coalesce(t.taxon_id, tm.taxon_id)', (
        'LEFT JOIN {tt} t ON t.verbatim_name = {n} '
        'LEFT JOIN core.taxon_match tm ON tm.verbatim_name = {n}'.format(
            tt=taxa_table, n=taxa.normalised(name_expr)))


def load(conn, staging, ctx):
    sites = staging['sites']
    locations = staging['sampling_locations']
    surveys = staging['surveys']
    observations = staging['observations']
    site_facilities = _table(conn, ctx, staging, 'site_facilities')
    dimensions = _table(conn, ctx, staging, 'sampling_location_dimensions')
    location_facilities = _table(conn, ctx, staging, 'sampling_location_facilities')
    solar_arrays = _table(conn, ctx, staging, 'sampling_location_solar_arrays')
    habitats = _table(conn, ctx, staging, 'sampling_location_habitats')
    management = _table(conn, ctx, staging, 'sampling_location_management')
    groups = _table(conn, ctx, staging, 'sampling_location_groups')
    covariates = _table(conn, ctx, staging, 'survey_covariates')
    opportunistic = _table(conn, ctx, staging, 'opportunistic_observations')
    taxa_staged = staging['taxa']
    counts = {}

    _add_references(conn, locations, site_facilities)
    facility = ctx.resolve_facilities(conn, 'sampling_locations',
                                      key_column='samplingLocationID',
                                      value_column=REFERENCE_COLUMN)

    counts['renewable_wildlife_obs.site'] = execute(conn, """
        WITH loc AS (
            SELECT l."siteID" AS site_id, f.facility_id, f.facility_match,
                   count(*) OVER (PARTITION BY l."siteID", f.facility_id) AS n
              FROM {locations} l
              JOIN {facility} f ON f.src_row = l._src_row
             WHERE f.facility_id IS NOT NULL
        ), pick AS (
            SELECT DISTINCT ON (site_id) site_id, facility_id, facility_match
              FROM loc
             ORDER BY site_id, n DESC, facility_id, {rank}
        )
        INSERT INTO renewable_wildlife_obs.site (
            site_id, site_type, state_code, county_fips, ecoregion_l2,
            latitude, longitude, geom, coordinate_uncertainty_m,
            site_comments, eia_status, eia_plant_code, facility_phase,
            capacity_mw_ac, project_footprint_area_acres,
            construction_start_date, commercial_operation_date,
            facility_id, facility_match, {lineage})
        SELECT s."siteID", s."siteType", s."stateCode", s."countyFIPS",
               s."ecoregionL2", s."latitude", s."longitude", {point},
               s."coordinateUncertainty_m", s."siteComments",
               sf."eiaStatus", CAST(sf."eiaPlantCode" AS integer),
               sf."facilityPhase", sf."capacityMW_AC",
               sf."projectFootprintArea_acres", sf."constructionStartDate",
               sf."commercialOperationDate", p.facility_id,
               coalesce(p.facility_match, 'none'), {values}
          FROM {sites} s
          LEFT JOIN {site_facilities} sf ON sf."siteID" = s."siteID"
          LEFT JOIN pick p ON p.site_id = s."siteID"
         ORDER BY s._src_row
    """.format(lineage=ctx.lineage_columns(), values=ctx.lineage_values('s'),
               point=point('s', 'latitude', 'longitude'), sites=sites,
               site_facilities=site_facilities, locations=locations,
               facility=facility, rank=_MATCH_RANK.format('facility_match')),
        ctx.params('sites'))

    params = ctx.params('sampling_locations')
    counts['core.site'] = execute(conn, """
        INSERT INTO core.site (site_key, facility_id, site_role, geom,
                               {lineage})
        SELECT l."samplingLocationID", f.facility_id,
               CASE WHEN ps.site_type IS NULL
                         OR ps.site_type NOT IN ({facility_types})
                         THEN 'reference'
                    WHEN l."facilityElement" = 'notOnFacility'
                         THEN 'control'
                    ELSE 'inside' END,
               {point}, {values}
          FROM {locations} l
          JOIN {facility} f ON f.src_row = l._src_row
          LEFT JOIN renewable_wildlife_obs.site ps ON ps.package_id = CAST(:package_id AS uuid)
                                AND ps.site_id = l."siteID"
         ORDER BY l._src_row
    """.format(lineage=ctx.lineage_columns(), values=ctx.lineage_values('l'),
               point=point('l', 'latitude', 'longitude'),
               locations=locations, facility=facility,
               facility_types=', '.join(
                   "'{}'".format(t) for t in FACILITY_SITE_TYPES)), params)

    counts['renewable_wildlife_obs.sampling_location'] = execute(conn, """
        INSERT INTO renewable_wildlife_obs.sampling_location (
            sampling_location_id, site_pk, site_id, parent_sampling_location_id, latitude,
            longitude, geom, coordinate_uncertainty_m, facility_element,
            historical_land_use, established_date, length_m, width_m,
            radius_m, truncation_distance_m, shape, design_area_m2,
            tracking_type, panel_density, planting_context, graded,
            fence_type, fence_height_m, fence_gaps, fence_gap_width_m,
            fence_gap_height_m, fence_gap_comments,
            core_site_id, facility_id, facility_match, {lineage})
        SELECT l."samplingLocationID", ps.site_pk, l."siteID", l."parentSamplingLocationID",
               l."latitude", l."longitude", {point},
               l."coordinateUncertainty_m", l."facilityElement",
               l."historicalLandUse", l."establishedDate", d."length_m",
               d."width_m", d."radius_m", d."truncationDistance_m",
               d."shape", d."designArea_m2", arr."trackingType",
               arr."panelDensity", lf."plantingContext", lf."graded",
               lf."fenceType", lf."fenceHeight_m", lf."fenceGaps",
               lf."fenceGapWidth_m", lf."fenceGapHeight_m", lf."fenceGapComments",
               cs.site_id, f.facility_id, f.facility_match, {values}
          FROM {locations} l
          JOIN {facility} f ON f.src_row = l._src_row
          LEFT JOIN {dimensions} d ON d."samplingLocationID" = l."samplingLocationID"
          LEFT JOIN {location_facilities} lf
            ON lf."samplingLocationID" = l."samplingLocationID"
          LEFT JOIN {solar_arrays} arr ON arr."samplingLocationID" = l."samplingLocationID"
          LEFT JOIN renewable_wildlife_obs.site ps ON ps.package_id = CAST(:package_id AS uuid)
                                AND ps.site_id = l."siteID"
          LEFT JOIN core.site cs ON cs.package_id = CAST(:package_id AS uuid)
                                AND cs.site_key = l."samplingLocationID"
         ORDER BY l._src_row
    """.format(lineage=ctx.lineage_columns(), values=ctx.lineage_values('l'),
               point=point('l', 'latitude', 'longitude'),
               locations=locations, facility=facility, dimensions=dimensions,
               location_facilities=location_facilities,
               solar_arrays=solar_arrays), params)

    loc_join = ('JOIN renewable_wildlife_obs.sampling_location l ON l.package_id = '
                'CAST(:package_id AS uuid) AND l.sampling_location_id = {}."samplingLocationID"')
    counts['renewable_wildlife_obs.sampling_location_habitat'] = execute(conn, """
        INSERT INTO renewable_wildlife_obs.sampling_location_habitat (
            sampling_location_pk, sampling_location_id, habitat_class, rank, percent_cover,
            {lineage})
        SELECT l.sampling_location_pk, h."samplingLocationID", h."habitatClass", h."rank",
               h."percentCover", {values}
          FROM {habitats} h
          {loc_join}
         ORDER BY h._src_row
    """.format(lineage=ctx.lineage_columns(), values=ctx.lineage_values('h'),
               habitats=habitats, loc_join=loc_join.format('h')),
        ctx.params('sampling_location_habitats'))

    counts['renewable_wildlife_obs.sampling_location_management'] = execute(conn, """
        INSERT INTO renewable_wildlife_obs.sampling_location_management (
            sampling_location_pk, sampling_location_id, valid_from, valid_to,
            management_methods, mowings_per_year, seed_mix_type, {lineage})
        SELECT l.sampling_location_pk, m."samplingLocationID", m."validFrom", m."validTo",
               {methods}, m."mowingsPerYear", m."seedMixType", {values}
          FROM {management} m
          {loc_join}
         ORDER BY m._src_row
    """.format(lineage=ctx.lineage_columns(), values=ctx.lineage_values('m'),
               methods=_list('m."managementMethods"'), management=management,
               loc_join=loc_join.format('m')),
        ctx.params('sampling_location_management'))

    counts['renewable_wildlife_obs.sampling_location_group'] = execute(conn, """
        INSERT INTO renewable_wildlife_obs.sampling_location_group (
            sampling_location_pk, sampling_location_id, group_type, group_id, {lineage})
        SELECT l.sampling_location_pk, g."samplingLocationID", g."groupType", g."groupID",
               {values}
          FROM {groups} g
          {loc_join}
         ORDER BY g._src_row
    """.format(lineage=ctx.lineage_columns(), values=ctx.lineage_values('g'),
               groups=groups, loc_join=loc_join.format('g')),
        ctx.params('sampling_location_groups'))

    taxa_table = ctx.taxa_table(conn)
    taxon_id, taxon_join = _taxon_id(taxa_table, 'x."scientificName"')
    counts['renewable_wildlife_obs.taxon'] = execute(conn, """
        INSERT INTO renewable_wildlife_obs.taxon (
            scientific_name, taxon_id, source_taxon_id, taxon_rank, kingdom,
            phylum, class, "order", family, genus, vernacular_name_eng,
            incidental, {lineage})
        SELECT x."scientificName", {taxon_id}, x."taxonID", x."taxonRank",
               x."kingdom", x."phylum", x."class", x."order", x."family",
               x."genus", x."vernacularName_eng", x."incidental", {values}
          FROM {taxa_staged} x
          {taxon_join}
         ORDER BY x._src_row
    """.format(lineage=ctx.lineage_columns(), values=ctx.lineage_values('x'),
               taxon_id=taxon_id, taxon_join=taxon_join,
               taxa_staged=taxa_staged), ctx.params('taxa'))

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
          JOIN renewable_wildlife_obs.sampling_location l ON l.package_id = CAST(:package_id AS uuid)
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

    taxon_id, taxon_join = _taxon_id(taxa_table, 'o."scientificName"')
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
          LEFT JOIN renewable_wildlife_obs.sampling_location l ON l.sampling_location_pk = v.sampling_location_pk
          {taxon_join}
         ORDER BY o._src_row
    """.format(lineage=ctx.lineage_columns(), values=ctx.lineage_values('o'),
               taxon_id=taxon_id, taxon_join=taxon_join,
               behavior=_list('o."behavior"'),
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
          LEFT JOIN renewable_wildlife_obs.site ps ON ps.package_id = CAST(:package_id AS uuid)
                                AND ps.site_id = o."siteID"
          LEFT JOIN renewable_wildlife_obs.sampling_location l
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

    for role, table, written in (
            ('sampling_location_habitats', habitats, counts['renewable_wildlife_obs.sampling_location_habitat']),
            ('sampling_location_management', management,
             counts['renewable_wildlife_obs.sampling_location_management']),
            ('sampling_location_groups', groups, counts['renewable_wildlife_obs.sampling_location_group']),
            ('surveys', surveys, counts['renewable_wildlife_obs.survey']),
            ('survey_covariates', covariates,
             counts['renewable_wildlife_obs.survey_covariate']),
            ('observations', observations, surveyed)):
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
