-- 0001_initial_up.sql: the Wildlife Evidence Warehouse (rewi_evidence),
-- architecture.md 1.3 (schemas and tables), 1.4 (roles, grants, row
-- security) and 1.5 (the facility dossier). Applied by the alembic revision
-- wh0001_initial as wh_owner (`ckan rewi-warehouse upgrade`), never by hand.
--
-- Conventions used throughout:
--   * Every row-level domain table carries the lineage columns package_id,
--     resource_id, owner_org_id, load_id and src_row, a surrogate bigint key
--     and UNIQUE (package_id, <source key>): a Camtrap deploymentID is only
--     unique inside one package.
--   * Column names are the snake_case form of the source standard's names
--     (Camtrap DP deploymentID -> deployment_id, Movebank location-lat ->
--     location_lat), so SQL never needs quoted identifiers.
--   * Geometry: points and the public facility location in EPSG:4326,
--     facility footprints and distance matching in EPSG:5070 (metres, CONUS
--     Albers).
--   * The extensions postgis and pg_trgm and the roles come from
--     deploy/postgres/initdb/30_evidence.sql (superuser work).

SET LOCAL search_path = pg_catalog, public;
SET LOCAL client_min_messages = warning;

CREATE SCHEMA catalog;
CREATE SCHEMA core;
CREATE SCHEMA camtrap;
CREATE SCHEMA movement;
CREATE SCHEMA facility;
CREATE SCHEMA operations;
CREATE SCHEMA effort;
CREATE SCHEMA literature;
CREATE SCHEMA lineage;
CREATE SCHEMA staging;
CREATE SCHEMA covariates;
CREATE SCHEMA mart;
CREATE SCHEMA sim;

COMMENT ON SCHEMA catalog IS 'Mirror of CKAN metadata for every dataset, project and paper (metadata only, R10).';
COMMENT ON SCHEMA core IS 'Facilities, sites, taxa and boundaries: the cross-domain join keys.';
COMMENT ON SCHEMA staging IS 'Per-load scratch tables r<load_id>_<role>, dropped after each load.';
COMMENT ON SCHEMA mart IS 'Materialized views and functions for the web and the apps (component insights).';

-- ---------------------------------------------------------------------------
-- catalog: CKAN metadata mirror (written by the rewi_warehouse hooks)
-- ---------------------------------------------------------------------------

CREATE TABLE catalog.organization (
    id uuid PRIMARY KEY,
    name text NOT NULL,
    title text,
    state text,
    synced_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE catalog.package (
    id uuid PRIMARY KEY,
    name text NOT NULL,
    title text,
    type text NOT NULL DEFAULT 'dataset',
    owner_org_id uuid,
    state text NOT NULL DEFAULT 'active',
    private boolean NOT NULL DEFAULT false,
    access_tier text CHECK (access_tier IN ('public', 'meta_only', 'private')),
    allow_aggregate_use boolean NOT NULL DEFAULT false,
    location_precision text CHECK (location_precision IN ('exact', 'county', 'state')),
    research_project_id uuid,
    -- A "study" for the 5-studies/3-owners rule: the research project, or the
    -- dataset itself when it has none (architecture.md 7.3; client question 2).
    study_id uuid NOT NULL,
    package_type text,
    validation_status text,
    harvest_source text,
    facility_codes text[] NOT NULL DEFAULT '{}',
    -- Facilities the loaded rows resolved to (set by promotion).
    facility_ids uuid[] NOT NULL DEFAULT '{}',
    technology text,
    taxa text[] NOT NULL DEFAULT '{}',
    state_fips text[] NOT NULL DEFAULT '{}',
    spatial_public geometry(Geometry, 4326),
    temporal_start date,
    temporal_end date,
    metadata_modified timestamptz,
    warehouse_load_id bigint,
    synced_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX package_owner_org_idx ON catalog.package (owner_org_id);
CREATE INDEX package_project_idx ON catalog.package (research_project_id);
CREATE INDEX package_state_fips_idx ON catalog.package USING gin (state_fips);
CREATE INDEX package_spatial_idx ON catalog.package USING gist (spatial_public);

CREATE TABLE catalog.project (
    id uuid PRIMARY KEY,
    name text NOT NULL,
    title text,
    owner_org_id uuid,
    partner_org_ids uuid[] NOT NULL DEFAULT '{}',
    state text NOT NULL DEFAULT 'active',
    private boolean NOT NULL DEFAULT false,
    access_tier text,
    project_status text,
    start_date date,
    end_date date,
    facility_codes text[] NOT NULL DEFAULT '{}',
    spatial_public geometry(Geometry, 4326),
    metadata_modified timestamptz,
    synced_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE catalog.paper (
    id uuid PRIMARY KEY,
    name text NOT NULL,
    title text,
    doi text,
    year integer,
    journal text,
    citation text,
    open_access boolean,
    owner_org_id uuid,
    state text NOT NULL DEFAULT 'active',
    metadata_modified timestamptz,
    synced_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX paper_doi_idx ON catalog.paper (lower(doi));

-- ---------------------------------------------------------------------------
-- core: boundaries, facilities, sites, taxa
-- ---------------------------------------------------------------------------

-- Census cartographic boundaries 1:500k, loaded by `ckan rewi-warehouse
-- load-boundaries` (the files are fetched with sha256 checks, not shipped).
CREATE TABLE core.us_state (
    state_fips char(2) PRIMARY KEY,
    stusps char(2) NOT NULL UNIQUE,
    name text NOT NULL,
    geom geometry(MultiPolygon, 4326) NOT NULL,
    geom_5070 geometry(MultiPolygon, 5070) NOT NULL,
    source text
);
CREATE INDEX us_state_geom_idx ON core.us_state USING gist (geom);
CREATE INDEX us_state_geom_5070_idx ON core.us_state USING gist (geom_5070);

CREATE TABLE core.us_county (
    county_fips char(5) PRIMARY KEY,
    state_fips char(2) NOT NULL,
    name text NOT NULL,
    geom geometry(MultiPolygon, 4326) NOT NULL,
    geom_5070 geometry(MultiPolygon, 5070) NOT NULL,
    source text
);
CREATE INDEX us_county_geom_idx ON core.us_county USING gist (geom);
CREATE INDEX us_county_state_idx ON core.us_county (state_fips);

-- NABCI Bird Conservation Regions.
CREATE TABLE core.bcr (
    bcr integer PRIMARY KEY,
    bcr_name text,
    geom geometry(MultiPolygon, 4326) NOT NULL,
    geom_5070 geometry(MultiPolygon, 5070) NOT NULL,
    source text
);
CREATE INDEX bcr_geom_idx ON core.bcr USING gist (geom);

-- EPA Level III ecoregions (US).
CREATE TABLE core.ecoregion_l3 (
    eco_l3 text PRIMARY KEY,
    name text NOT NULL,
    na_l3code text,
    l2_code text,
    l2_name text,
    l1_code text,
    l1_name text,
    geom geometry(MultiPolygon, 4326) NOT NULL,
    geom_5070 geometry(MultiPolygon, 5070) NOT NULL,
    source text
);
CREATE INDEX ecoregion_l3_geom_idx ON core.ecoregion_l3 USING gist (geom);

CREATE TABLE core.facility (
    facility_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    facility_code text NOT NULL UNIQUE CHECK (facility_code ~ '^[A-Z0-9-]+$'),
    name text,
    technology text CHECK (technology IN ('solar_pv', 'wind_onshore', 'wind_offshore',
                                          'storage', 'transmission', 'reference_site', 'other')),
    capacity_mw numeric,
    status text,
    commercial_operation_date date,
    geom geometry(MultiPolygon, 5070),
    centroid geometry(Point, 4326),
    location_confidential boolean NOT NULL DEFAULT false,
    -- County centroid when confidential, else the centroid (trigger below).
    geom_public geometry(Point, 4326),
    state_fips char(2),
    county_fips char(5),
    bcr integer,
    eco_l3 text,
    uswtdb_ids integer[],
    uspvdb_id integer,
    -- Footprint, else the centroid, in metres: what spatial matching uses.
    match_geom geometry(Geometry, 5070),
    source text NOT NULL DEFAULT 'package'
        CHECK (source IN ('package', 'uswtdb', 'uspvdb', 'manual')),
    package_id uuid,
    resource_id uuid,
    owner_org_id uuid,
    load_id bigint,
    src_row integer,
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX facility_match_geom_idx ON core.facility USING gist (match_geom);
CREATE INDEX facility_package_idx ON core.facility (package_id);
CREATE INDEX facility_name_trgm_idx ON core.facility USING gin (name gin_trgm_ops);
CREATE INDEX facility_code_trgm_idx ON core.facility USING gin (facility_code gin_trgm_ops);

-- Derived location columns, computed for every writer (packages, USWTDB,
-- USPVDB seeding, analysts) so they can never disagree.
CREATE FUNCTION core.facility_derive() RETURNS trigger
LANGUAGE plpgsql
SET search_path = pg_catalog, public
AS $fn$
DECLARE
    pt geometry;
    v_county char(5);
    v_state char(2);
    v_bcr integer;
    v_eco text;
BEGIN
    IF NEW.centroid IS NULL AND NEW.geom IS NOT NULL THEN
        NEW.centroid := ST_Transform(ST_PointOnSurface(NEW.geom), 4326);
    END IF;
    NEW.match_geom := coalesce(NEW.geom::geometry, ST_Transform(NEW.centroid, 5070));
    pt := NEW.centroid;
    IF pt IS NOT NULL THEN
        -- Boundaries override what a writer supplied, but a point outside
        -- every loaded boundary (or before load-boundaries ran) keeps it.
        SELECT c.county_fips, c.state_fips INTO v_county, v_state
          FROM core.us_county c WHERE ST_Intersects(c.geom, pt) LIMIT 1;
        IF v_state IS NULL THEN
            SELECT s.state_fips INTO v_state
              FROM core.us_state s WHERE ST_Intersects(s.geom, pt) LIMIT 1;
        END IF;
        SELECT b.bcr INTO v_bcr FROM core.bcr b WHERE ST_Intersects(b.geom, pt) LIMIT 1;
        SELECT e.eco_l3 INTO v_eco FROM core.ecoregion_l3 e WHERE ST_Intersects(e.geom, pt) LIMIT 1;
        NEW.county_fips := coalesce(v_county, NEW.county_fips);
        NEW.state_fips := coalesce(v_state, NEW.state_fips);
        NEW.bcr := coalesce(v_bcr, NEW.bcr);
        NEW.eco_l3 := coalesce(v_eco, NEW.eco_l3);
    END IF;
    IF pt IS NULL THEN
        NEW.geom_public := NULL;
    ELSIF NOT NEW.location_confidential THEN
        NEW.geom_public := pt;
    ELSE
        -- Commercially sensitive sites are shown at their county's centroid;
        -- without county boundaries, at a 0.5 degree grid cell centre.
        SELECT ST_PointOnSurface(c.geom) INTO NEW.geom_public
          FROM core.us_county c WHERE c.county_fips = NEW.county_fips;
        IF NEW.geom_public IS NULL THEN
            NEW.geom_public := ST_SetSRID(ST_MakePoint(
                floor(ST_X(pt) * 2) / 2 + 0.25, floor(ST_Y(pt) * 2) / 2 + 0.25), 4326);
        END IF;
    END IF;
    NEW.updated_at := now();
    RETURN NEW;
END
$fn$;

CREATE TRIGGER facility_derive BEFORE INSERT OR UPDATE ON core.facility
    FOR EACH ROW EXECUTE FUNCTION core.facility_derive();

CREATE TABLE core.facility_alias (
    facility_alias_pk bigint GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
    facility_id uuid NOT NULL REFERENCES core.facility ON DELETE CASCADE,
    alias text NOT NULL,
    source_package_id uuid,
    UNIQUE (facility_id, alias)
);
CREATE INDEX facility_alias_upper_idx ON core.facility_alias (upper(alias));
CREATE INDEX facility_alias_package_idx ON core.facility_alias (source_package_id);

CREATE TABLE core.site (
    site_id bigint GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
    site_key text NOT NULL,
    facility_id uuid REFERENCES core.facility ON DELETE SET NULL,
    site_role text CHECK (site_role IN ('inside', 'edge', 'control', 'reference')),
    geom geometry(Point, 4326),
    package_id uuid NOT NULL,
    resource_id uuid,
    owner_org_id uuid,
    load_id bigint NOT NULL,
    src_row integer,
    UNIQUE (package_id, site_key)
);
CREATE INDEX site_facility_idx ON core.site (facility_id);
CREATE INDEX site_geom_idx ON core.site USING gist (geom);

CREATE TABLE core.taxon (
    taxon_id bigint GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
    scientific_name text NOT NULL,
    rank text,
    gbif_key bigint UNIQUE,
    itis_tsn integer,
    vernacular_en text,
    kingdom text,
    class text,
    "order" text,
    family text,
    matched_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX taxon_name_idx ON core.taxon (scientific_name);

-- Cache of GBIF backbone matches by verbatim name, including names GBIF
-- could not match (taxon_id NULL), so each name is looked up once.
CREATE TABLE core.taxon_match (
    verbatim_name text PRIMARY KEY,
    taxon_id bigint REFERENCES core.taxon ON DELETE SET NULL,
    match_type text,
    confidence integer,
    matched_at timestamptz NOT NULL DEFAULT now()
);

-- ---------------------------------------------------------------------------
-- camtrap: Camtrap DP 1.0.2 (facility link at deployment level)
-- ---------------------------------------------------------------------------

CREATE TABLE camtrap.deployment (
    deployment_pk bigint GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
    deployment_id text NOT NULL,
    location_id text,
    location_name text,
    latitude double precision,
    longitude double precision,
    geom geometry(Point, 4326),
    coordinate_uncertainty integer,
    deployment_start timestamptz,
    deployment_end timestamptz,
    setup_by text,
    camera_id text,
    camera_model text,
    camera_delay integer,
    camera_height double precision,
    camera_depth double precision,
    camera_tilt integer,
    camera_heading integer,
    detection_distance double precision,
    timestamp_issues boolean,
    bait_use boolean,
    feature_type text,
    habitat text,
    deployment_groups text,
    deployment_tags text,
    deployment_comments text,
    site_id bigint REFERENCES core.site ON DELETE SET NULL,
    facility_id uuid REFERENCES core.facility ON DELETE SET NULL,
    facility_match text NOT NULL DEFAULT 'none'
        CHECK (facility_match IN ('explicit', 'alias', 'spatial', 'none')),
    package_id uuid NOT NULL,
    resource_id uuid,
    owner_org_id uuid,
    load_id bigint NOT NULL,
    src_row integer,
    UNIQUE (package_id, deployment_id)
);
CREATE INDEX deployment_facility_idx ON camtrap.deployment (facility_id);
CREATE INDEX deployment_geom_idx ON camtrap.deployment USING gist (geom);

CREATE TABLE camtrap.media (
    media_pk bigint GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
    media_id text NOT NULL,
    deployment_pk bigint NOT NULL REFERENCES camtrap.deployment ON DELETE CASCADE,
    deployment_id text NOT NULL,
    capture_method text,
    timestamp timestamptz,
    -- The uploader's URL or path; media files are never stored (R30).
    file_path text,
    file_public boolean,
    file_name text,
    file_mediatype text,
    exif_data text,
    favorite boolean,
    media_comments text,
    package_id uuid NOT NULL,
    resource_id uuid,
    owner_org_id uuid,
    load_id bigint NOT NULL,
    src_row integer,
    UNIQUE (package_id, media_id)
);
CREATE INDEX media_deployment_idx ON camtrap.media (deployment_pk);

CREATE TABLE camtrap.observation (
    observation_pk bigint GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
    observation_id text NOT NULL,
    deployment_pk bigint NOT NULL REFERENCES camtrap.deployment ON DELETE CASCADE,
    deployment_id text NOT NULL,
    media_pk bigint REFERENCES camtrap.media ON DELETE CASCADE,
    media_id text,
    event_id text,
    event_start timestamptz,
    event_end timestamptz,
    observation_level text,
    observation_type text,
    camera_setup_type text,
    scientific_name text,
    taxon_id bigint REFERENCES core.taxon ON DELETE SET NULL,
    count integer,
    life_stage text,
    sex text,
    behavior text,
    individual_id text,
    individual_position_radius double precision,
    individual_position_angle double precision,
    individual_speed double precision,
    bbox_x double precision,
    bbox_y double precision,
    bbox_width double precision,
    bbox_height double precision,
    classification_method text,
    classified_by text,
    classification_timestamp timestamptz,
    classification_probability double precision,
    observation_tags text,
    observation_comments text,
    package_id uuid NOT NULL,
    resource_id uuid,
    owner_org_id uuid,
    load_id bigint NOT NULL,
    src_row integer,
    UNIQUE (package_id, observation_id)
);
CREATE INDEX observation_deployment_idx ON camtrap.observation (deployment_pk);
CREATE INDEX observation_taxon_time_idx ON camtrap.observation (taxon_id, event_start);
CREATE INDEX observation_event_start_brin ON camtrap.observation USING brin (event_start);

-- ---------------------------------------------------------------------------
-- movement: Movebank Attribute Dictionary names
-- ---------------------------------------------------------------------------

CREATE TABLE movement.animal (
    animal_pk bigint GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
    animal_id text NOT NULL,
    animal_taxon text,
    taxon_id bigint REFERENCES core.taxon ON DELETE SET NULL,
    animal_sex text,
    animal_life_stage text,
    animal_mass double precision,
    package_id uuid NOT NULL,
    resource_id uuid,
    owner_org_id uuid,
    load_id bigint NOT NULL,
    src_row integer,
    UNIQUE (package_id, animal_id)
);

CREATE TABLE movement.tag (
    tag_pk bigint GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
    tag_id text NOT NULL,
    tag_manufacturer_name text,
    tag_model text,
    package_id uuid NOT NULL,
    resource_id uuid,
    owner_org_id uuid,
    load_id bigint NOT NULL,
    src_row integer,
    UNIQUE (package_id, tag_id)
);

CREATE TABLE movement.tag_deployment (
    tag_deployment_pk bigint GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
    tag_pk bigint NOT NULL REFERENCES movement.tag ON DELETE CASCADE,
    animal_pk bigint NOT NULL REFERENCES movement.animal ON DELETE CASCADE,
    tag_id text NOT NULL,
    animal_id text NOT NULL,
    deploy_on_date timestamptz NOT NULL,
    deploy_off_date timestamptz,
    deploy_on_latitude double precision,
    deploy_on_longitude double precision,
    geom geometry(Point, 4326),
    attachment_type text,
    study_site text,
    deployment_comments text,
    site_id bigint REFERENCES core.site ON DELETE SET NULL,
    facility_id uuid REFERENCES core.facility ON DELETE SET NULL,
    facility_match text NOT NULL DEFAULT 'none'
        CHECK (facility_match IN ('explicit', 'alias', 'spatial', 'none')),
    package_id uuid NOT NULL,
    resource_id uuid,
    owner_org_id uuid,
    load_id bigint NOT NULL,
    src_row integer,
    UNIQUE (package_id, tag_id, animal_id, deploy_on_date)
);
CREATE INDEX tag_deployment_facility_idx ON movement.tag_deployment (facility_id);

-- One partition per calendar year (UTC), created on demand by the loader
-- through core.ensure_gps_partition. The partition key must be part of every
-- unique constraint, hence (gps_fix_pk, event_time).
CREATE TABLE movement.gps_fix (
    gps_fix_pk bigint GENERATED BY DEFAULT AS IDENTITY,
    tag_deployment_pk bigint REFERENCES movement.tag_deployment ON DELETE CASCADE,
    event_id bigint NOT NULL,
    visible boolean,
    event_time timestamptz NOT NULL,
    location_long double precision,
    location_lat double precision,
    geom geometry(Point, 4326),
    gps_hdop double precision,
    gps_satellite_count integer,
    height_above_ellipsoid double precision,
    sensor_type text,
    tag_local_identifier text,
    individual_local_identifier text,
    package_id uuid NOT NULL,
    resource_id uuid,
    owner_org_id uuid,
    load_id bigint NOT NULL,
    src_row integer,
    PRIMARY KEY (gps_fix_pk, event_time),
    UNIQUE (package_id, event_id, event_time)
) PARTITION BY RANGE (event_time);
CREATE INDEX gps_fix_tag_deployment_idx ON movement.gps_fix (tag_deployment_pk);
CREATE INDEX gps_fix_event_time_brin ON movement.gps_fix USING brin (event_time);

-- ---------------------------------------------------------------------------
-- facility: dated characteristics (the R25 "Y" inputs) and units
-- ---------------------------------------------------------------------------

CREATE TABLE facility.characteristics (
    characteristics_pk bigint GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
    facility_id uuid REFERENCES core.facility ON DELETE CASCADE,
    facility_code text NOT NULL,
    valid_from date NOT NULL,
    valid_to date,
    panel_mount text,
    panel_height_min_m double precision,
    row_spacing_m double precision,
    ground_cover_ratio double precision,
    fence_type text,
    fence_height_m double precision,
    wildlife_permeable_fence boolean,
    vegetation_cover text,
    total_area_ha double precision,
    lighting text,
    turbine_count integer,
    hub_height_m double precision,
    rotor_diameter_m double precision,
    package_id uuid NOT NULL,
    resource_id uuid,
    owner_org_id uuid,
    load_id bigint NOT NULL,
    src_row integer,
    UNIQUE (package_id, facility_code, valid_from)
);
CREATE INDEX characteristics_facility_idx ON facility.characteristics (facility_id, valid_from);

CREATE TABLE facility.infrastructure_unit (
    unit_pk bigint GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
    unit_id text NOT NULL,
    facility_id uuid REFERENCES core.facility ON DELETE CASCADE,
    facility_code text NOT NULL,
    unit_type text NOT NULL,
    geom geometry(Geometry, 4326),
    capacity_mw double precision,
    hub_height_m double precision,
    rotor_diameter_m double precision,
    commissioned_date date,
    decommissioned_date date,
    package_id uuid NOT NULL,
    resource_id uuid,
    owner_org_id uuid,
    load_id bigint NOT NULL,
    src_row integer,
    UNIQUE (package_id, unit_id)
);
CREATE INDEX infrastructure_unit_facility_idx ON facility.infrastructure_unit (facility_id);

-- ---------------------------------------------------------------------------
-- operations and effort
-- ---------------------------------------------------------------------------

CREATE TABLE operations.schedule (
    schedule_pk bigint GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
    event_id text NOT NULL,
    facility_id uuid REFERENCES core.facility ON DELETE SET NULL,
    facility_code text,
    facility_match text NOT NULL DEFAULT 'none'
        CHECK (facility_match IN ('explicit', 'alias', 'spatial', 'none')),
    unit_pk bigint REFERENCES facility.infrastructure_unit ON DELETE SET NULL,
    unit_id text,
    activity_type text NOT NULL CHECK (activity_type IN ('curtailment', 'mowing', 'grazing',
        'herbicide', 'construction', 'maintenance', 'lighting', 'operation')),
    start_ts timestamptz NOT NULL,
    end_ts timestamptz,
    rrule text,
    parameters jsonb,
    notes text,
    package_id uuid NOT NULL,
    resource_id uuid,
    owner_org_id uuid,
    load_id bigint NOT NULL,
    src_row integer,
    UNIQUE (package_id, event_id)
);
CREATE INDEX schedule_facility_idx ON operations.schedule (facility_id, start_ts);

CREATE TABLE effort.survey_effort (
    survey_effort_pk bigint GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
    effort_id text NOT NULL,
    facility_id uuid REFERENCES core.facility ON DELETE SET NULL,
    facility_match text NOT NULL DEFAULT 'none'
        CHECK (facility_match IN ('explicit', 'alias', 'spatial', 'none')),
    site_id bigint REFERENCES core.site ON DELETE SET NULL,
    project_id uuid,
    method text NOT NULL CHECK (method IN ('camtrap', 'carcass_search', 'acoustic',
                                           'telemetry', 'point_count', 'other')),
    start_ts timestamptz NOT NULL,
    end_ts timestamptz NOT NULL,
    effort_value numeric NOT NULL,
    effort_unit text NOT NULL,
    target_taxa text,
    notes text,
    package_id uuid NOT NULL,
    resource_id uuid,
    owner_org_id uuid,
    load_id bigint NOT NULL,
    src_row integer,
    UNIQUE (package_id, effort_id)
);
CREATE INDEX survey_effort_facility_idx ON effort.survey_effort (facility_id);

-- Camera-trap effort is derived from deployments, never typed in by hand.
-- security_invoker: the caller's row security applies, so granting the view
-- by mistake reveals nothing the fact tables would not.
CREATE VIEW effort.v_camtrap_effort WITH (security_invoker = true) AS
SELECT d.deployment_pk,
       d.package_id,
       d.owner_org_id,
       d.facility_id,
       d.site_id,
       p.research_project_id AS project_id,
       d.deployment_start AS start_ts,
       d.deployment_end AS end_ts,
       greatest(extract(epoch FROM (d.deployment_end - d.deployment_start)), 0)::numeric
           / 86400.0 AS effort_days
  FROM camtrap.deployment d
  LEFT JOIN catalog.package p ON p.id = d.package_id
 WHERE d.deployment_start IS NOT NULL AND d.deployment_end IS NOT NULL;

CREATE VIEW effort.v_all_effort WITH (security_invoker = true) AS
SELECT 'camtrap'::text AS method,
       'camera_days'::text AS effort_unit,
       e.effort_days AS effort_value,
       e.package_id, e.owner_org_id, e.facility_id, e.site_id, e.project_id,
       e.start_ts, e.end_ts,
       'camtrap.deployment'::text AS source_table,
       e.deployment_pk::text AS source_key
  FROM effort.v_camtrap_effort e
UNION ALL
SELECT s.method,
       s.effort_unit,
       s.effort_value,
       s.package_id, s.owner_org_id, s.facility_id, s.site_id, s.project_id,
       s.start_ts, s.end_ts,
       'effort.survey_effort'::text,
       s.effort_id
  FROM effort.survey_effort s;

-- ---------------------------------------------------------------------------
-- literature: paper links (catalog.paper holds the papers)
-- ---------------------------------------------------------------------------

CREATE TABLE literature.paper_dataset (
    paper_id uuid NOT NULL,
    package_id uuid NOT NULL,
    PRIMARY KEY (paper_id, package_id)
);
CREATE INDEX paper_dataset_package_idx ON literature.paper_dataset (package_id);

CREATE TABLE literature.paper_project (
    paper_id uuid NOT NULL,
    project_id uuid NOT NULL,
    PRIMARY KEY (paper_id, project_id)
);
CREATE INDEX paper_project_project_idx ON literature.paper_project (project_id);

CREATE TABLE literature.paper_facility (
    paper_id uuid NOT NULL,
    facility_code text NOT NULL,
    facility_id uuid,
    PRIMARY KEY (paper_id, facility_code)
);
CREATE INDEX paper_facility_facility_idx ON literature.paper_facility (facility_id);

CREATE TABLE literature.paper_taxon (
    paper_id uuid NOT NULL,
    scientific_name text NOT NULL,
    taxon_id bigint,
    PRIMARY KEY (paper_id, scientific_name)
);

-- ---------------------------------------------------------------------------
-- lineage
-- ---------------------------------------------------------------------------

CREATE TABLE lineage.load_run (
    load_id bigint GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
    package_id uuid NOT NULL,
    owner_org_id uuid,
    -- R10, third line of defence: unvalidated data can never be loaded.
    package_type text NOT NULL CHECK (package_type <> 'unvalidated'),
    type_version text,
    mapping_version text,
    fingerprint text,
    status text NOT NULL DEFAULT 'running'
        CHECK (status IN ('running', 'succeeded', 'failed', 'superseded', 'retracted')),
    started_at timestamptz NOT NULL DEFAULT now(),
    finished_at timestamptz,
    row_counts jsonb NOT NULL DEFAULT '{}'::jsonb,
    warnings jsonb NOT NULL DEFAULT '[]'::jsonb,
    triggered_by text,
    ckan_activity_id text
);
-- At most one current load per package.
CREATE UNIQUE INDEX load_run_one_current_idx ON lineage.load_run (package_id)
    WHERE status = 'succeeded';
CREATE INDEX load_run_package_idx ON lineage.load_run (package_id, load_id DESC);
CREATE INDEX load_run_org_idx ON lineage.load_run (owner_org_id, started_at DESC);

CREATE TABLE lineage.resource_version (
    resource_version_pk bigint GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
    resource_id uuid NOT NULL,
    load_id bigint NOT NULL REFERENCES lineage.load_run ON DELETE CASCADE,
    role text,
    sha256 text,
    size bigint,
    last_modified timestamptz,
    validation_status text,
    schema_key text,
    archive_uri text,
    UNIQUE (load_id, resource_id)
);
CREATE INDEX resource_version_resource_idx ON lineage.resource_version (resource_id);

-- Unvalidated files (and supplementary files of typed datasets): hash and
-- metadata only, so the facility dossier can list them. Never parsed (R10).
CREATE TABLE lineage.unvalidated_blob (
    resource_id uuid PRIMARY KEY,
    package_id uuid NOT NULL,
    owner_org_id uuid,
    name text,
    url_type text,
    sha256 text,
    mimetype text,
    size bigint,
    last_modified text,
    facility_codes text[] NOT NULL DEFAULT '{}',
    facility_ids uuid[] NOT NULL DEFAULT '{}',
    registered_at timestamptz NOT NULL DEFAULT now(),
    hashed_at timestamptz
);
CREATE INDEX unvalidated_blob_package_idx ON lineage.unvalidated_blob (package_id);
CREATE INDEX unvalidated_blob_facility_idx ON lineage.unvalidated_blob USING gin (facility_ids);

CREATE TABLE lineage.external_identifier (
    external_identifier_pk bigint GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
    package_id uuid NOT NULL,
    scheme text NOT NULL
        CHECK (scheme IN ('doi', 'dct_identifier', 'harvest_guid', 'movebank_study_id')),
    value text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (package_id, scheme, value)
);
CREATE INDEX external_identifier_value_idx ON lineage.external_identifier (scheme, lower(value));

CREATE TABLE lineage.unresolved_facility (
    unresolved_facility_pk bigint GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
    package_id uuid NOT NULL,
    owner_org_id uuid,
    resource_id uuid,
    role text NOT NULL,
    load_id bigint,
    value text NOT NULL,
    n_rows integer NOT NULL DEFAULT 1,
    suggested_facility_id uuid,
    status text NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'resolved', 'ignored')),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (package_id, role, value)
);
CREATE INDEX unresolved_facility_org_idx ON lineage.unresolved_facility (owner_org_id, status);

-- ---------------------------------------------------------------------------
-- covariates (filled by the r-batch jobs as wh_trainer) and sim (R25)
-- ---------------------------------------------------------------------------

CREATE TABLE covariates.definition (
    variable text PRIMARY KEY,
    unit text,
    details text,
    source text,
    online_link text
);

-- One value per site x buffer x covariate. A site is a core.site, a facility,
-- a camera deployment or a named landscape archetype (apps/jobs/archetypes.csv).
-- No foreign keys: covariates outlive retracted packages and archetypes are
-- not rows anywhere else.
CREATE TABLE covariates.site_covariate (
    site_covariate_pk bigint GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
    site_id bigint,
    facility_id uuid,
    deployment_pk bigint,
    archetype text,
    geom_hash text,
    buffer_m integer,
    covariate text NOT NULL,
    value double precision,
    source text,
    source_year integer,
    computed_at timestamptz NOT NULL DEFAULT now(),
    CHECK (num_nonnulls(site_id, facility_id, deployment_pk, archetype) >= 1)
);
CREATE INDEX site_covariate_facility_idx ON covariates.site_covariate (facility_id);
CREATE INDEX site_covariate_deployment_idx ON covariates.site_covariate (deployment_pk);
CREATE INDEX site_covariate_archetype_idx ON covariates.site_covariate (archetype);
CREATE INDEX site_covariate_site_idx ON covariates.site_covariate (site_id);

CREATE TABLE covariates.cache_index (
    cache_index_pk bigint GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
    geom_hash text NOT NULL,
    scale integer,
    dataset text,
    year integer,
    path text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX cache_index_hash_idx ON covariates.cache_index (geom_hash);

CREATE TABLE sim.model_run (
    run_id bigint GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
    fitted_at timestamptz NOT NULL DEFAULT now(),
    n_studies integer,
    n_owners integer,
    n_deployments integer,
    training_hash text,
    metrics jsonb,
    artifact_path text
);

CREATE TABLE sim.model_species (
    run_id bigint NOT NULL REFERENCES sim.model_run ON DELETE CASCADE,
    scientific_name text NOT NULL,
    taxon_id bigint,
    n_studies integer,
    n_owners integer,
    released boolean NOT NULL DEFAULT false,
    PRIMARY KEY (run_id, scientific_name)
);

CREATE TABLE sim.prediction_cache (
    run_id bigint NOT NULL REFERENCES sim.model_run ON DELETE CASCADE,
    input_hash text NOT NULL,
    result jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (run_id, input_hash)
);

-- ---------------------------------------------------------------------------
-- Row security on every domain fact table (architecture.md 1.4)
-- ---------------------------------------------------------------------------
-- Exactly two policies per table: loader_all (wh_loader, everything) and
-- analyst_read (read only). analyst_read also names wh_owner, because FORCE
-- applies row security to the table owner too, and the owner-run SECURITY
-- DEFINER dossier functions, core.v_facility_public and the insights marts
-- (REFRESH runs as the owner) must see the rows. Any other role that is
-- granted a fact table by mistake sees zero rows.

CREATE FUNCTION core.protect_fact_table(tbl regclass) RETURNS void
LANGUAGE plpgsql
SET search_path = pg_catalog, public
AS $fn$
BEGIN
    EXECUTE format('ALTER TABLE %s ENABLE ROW LEVEL SECURITY', tbl);
    EXECUTE format('ALTER TABLE %s FORCE ROW LEVEL SECURITY', tbl);
    EXECUTE format('DROP POLICY IF EXISTS loader_all ON %s', tbl);
    EXECUTE format('DROP POLICY IF EXISTS analyst_read ON %s', tbl);
    EXECUTE format('CREATE POLICY loader_all ON %s TO wh_loader USING (true) WITH CHECK (true)', tbl);
    EXECUTE format('CREATE POLICY analyst_read ON %s FOR SELECT TO wh_analyst, wh_owner USING (true)', tbl);
END
$fn$;
REVOKE ALL ON FUNCTION core.protect_fact_table(regclass) FROM PUBLIC;

DO $do$
DECLARE
    t text;
BEGIN
    FOREACH t IN ARRAY ARRAY[
        'core.facility', 'core.site',
        'camtrap.deployment', 'camtrap.media', 'camtrap.observation',
        'movement.animal', 'movement.tag', 'movement.tag_deployment', 'movement.gps_fix',
        'facility.characteristics', 'facility.infrastructure_unit',
        'operations.schedule', 'effort.survey_effort'
    ] LOOP
        PERFORM core.protect_fact_table(t::regclass);
    END LOOP;
END
$do$;

-- Creates the partition of movement.gps_fix for one UTC year if missing.
-- SECURITY DEFINER because only the parent's owner may attach partitions; a
-- partition queried directly bypasses the parent's policies, so each one gets
-- its own row security and grants.
CREATE FUNCTION core.ensure_gps_partition(year integer) RETURNS text
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $fn$
DECLARE
    part text := format('gps_fix_%s', year);
    qualified text := format('movement.%I', part);
BEGIN
    IF year < 1900 OR year > 2200 THEN
        RAISE EXCEPTION 'GPS fix year % is out of range', year;
    END IF;
    IF to_regclass(qualified) IS NULL THEN
        EXECUTE format(
            'CREATE TABLE %s PARTITION OF movement.gps_fix FOR VALUES FROM (%L) TO (%L)',
            qualified, make_timestamptz(year, 1, 1, 0, 0, 0, 'UTC'),
            make_timestamptz(year + 1, 1, 1, 0, 0, 0, 'UTC'));
        PERFORM core.protect_fact_table(qualified::regclass);
        EXECUTE format('GRANT SELECT, INSERT, UPDATE, DELETE ON %s TO wh_loader', qualified);
        EXECUTE format('GRANT SELECT ON %s TO wh_analyst', qualified);
    END IF;
    RETURN qualified;
END
$fn$;
REVOKE ALL ON FUNCTION core.ensure_gps_partition(integer) FROM PUBLIC;

-- ---------------------------------------------------------------------------
-- Public facility view and the R3 facility dossier (architecture.md 1.5)
-- ---------------------------------------------------------------------------

-- Runs with the owner's rights (not security_invoker): wh_mart reads public
-- locations of non-confidential facilities without any access to the table.
CREATE VIEW core.v_facility_public AS
SELECT f.facility_code,
       f.name,
       f.technology,
       f.capacity_mw,
       f.status,
       f.state_fips,
       s.stusps AS state,
       f.county_fips,
       f.bcr,
       f.eco_l3,
       ST_X(f.geom_public) AS lon,
       ST_Y(f.geom_public) AS lat,
       f.geom_public
  FROM core.facility f
  LEFT JOIN core.us_state s ON s.state_fips = f.state_fips
 WHERE NOT f.location_confidential
   AND f.geom_public IS NOT NULL;

-- Each count is an independent sub-select, so there is no join fan-out, and
-- links are made at deployment / tag-deployment level, not dataset level.
CREATE FUNCTION core.facility_dossier(facility_id uuid)
RETURNS TABLE (measure text, value numeric)
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $fn$
SELECT 'camtrap_observations', count(*)::numeric FROM camtrap.observation o
  JOIN camtrap.deployment d ON d.deployment_pk = o.deployment_pk WHERE d.facility_id = $1
UNION ALL SELECT 'camtrap_deployment_days', coalesce(sum(effort_days), 0) FROM effort.v_camtrap_effort WHERE facility_id = $1
UNION ALL SELECT 'gps_fixes', count(*) FROM movement.gps_fix g
  JOIN movement.tag_deployment t ON t.tag_deployment_pk = g.tag_deployment_pk WHERE t.facility_id = $1
UNION ALL SELECT 'characteristic_versions', count(*) FROM facility.characteristics WHERE facility_id = $1
UNION ALL SELECT 'operations_events', count(*) FROM operations.schedule WHERE facility_id = $1
UNION ALL SELECT 'survey_effort_rows', count(*) FROM effort.survey_effort WHERE facility_id = $1
UNION ALL SELECT 'papers', count(*) FROM literature.paper_facility WHERE facility_id = $1
UNION ALL SELECT 'unvalidated_blobs', count(*) FROM lineage.unvalidated_blob WHERE $1 = ANY(facility_ids);
$fn$;

-- The same, by facility code (or id as text): what the sysadmin page and
-- `psql` users type. Same name, so wh_dossier still holds EXECUTE on exactly
-- the two dossier functions.
CREATE FUNCTION core.facility_dossier(facility_code text)
RETURNS TABLE (measure text, value numeric)
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $fn$
SELECT d.measure, d.value
  FROM core.facility f,
       LATERAL core.facility_dossier(f.facility_id) d
 WHERE f.facility_code = upper(btrim($1)) OR f.facility_id::text = lower(btrim($1));
$fn$;

-- The rows behind each count (and the facility itself), as JSON, newest
-- first, at most p_limit rows. Geometries are returned as GeoJSON.
CREATE FUNCTION core.facility_dossier_detail(facility_id uuid, domain text, p_limit integer DEFAULT 200)
RETURNS SETOF jsonb
LANGUAGE plpgsql
STABLE
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $fn$
#variable_conflict use_column
DECLARE
    f uuid := $1;
    lim integer := least(greatest(coalesce(p_limit, 200), 1), 5000);
BEGIN
    IF domain = 'facility' THEN
        RETURN QUERY SELECT to_jsonb(x) - 'geom' - 'match_geom' - 'centroid' - 'geom_public'
            || jsonb_build_object('lon', ST_X(x.centroid), 'lat', ST_Y(x.centroid),
                                  'public_lon', ST_X(x.geom_public), 'public_lat', ST_Y(x.geom_public),
                                  'has_footprint', x.geom IS NOT NULL)
          FROM core.facility x WHERE x.facility_id = f;
    ELSIF domain = 'camtrap_observations' THEN
        RETURN QUERY SELECT to_jsonb(o) - 'resource_id'
          FROM camtrap.observation o JOIN camtrap.deployment d ON d.deployment_pk = o.deployment_pk
         WHERE d.facility_id = f ORDER BY o.event_start DESC NULLS LAST LIMIT lim;
    ELSIF domain IN ('camtrap_deployments', 'camtrap_deployment_days') THEN
        RETURN QUERY SELECT (to_jsonb(d) - 'geom') || jsonb_build_object('effort_days', e.effort_days)
          FROM camtrap.deployment d LEFT JOIN effort.v_camtrap_effort e ON e.deployment_pk = d.deployment_pk
         WHERE d.facility_id = f ORDER BY d.deployment_start DESC NULLS LAST LIMIT lim;
    ELSIF domain = 'gps_fixes' THEN
        RETURN QUERY SELECT to_jsonb(g) - 'geom'
          FROM movement.gps_fix g JOIN movement.tag_deployment t ON t.tag_deployment_pk = g.tag_deployment_pk
         WHERE t.facility_id = f ORDER BY g.event_time DESC LIMIT lim;
    ELSIF domain = 'tag_deployments' THEN
        RETURN QUERY SELECT to_jsonb(t) - 'geom'
          FROM movement.tag_deployment t WHERE t.facility_id = f
         ORDER BY t.deploy_on_date DESC LIMIT lim;
    ELSIF domain = 'characteristic_versions' THEN
        RETURN QUERY SELECT to_jsonb(c) FROM facility.characteristics c
         WHERE c.facility_id = f ORDER BY c.valid_from DESC LIMIT lim;
    ELSIF domain = 'infrastructure_units' THEN
        RETURN QUERY SELECT (to_jsonb(u) - 'geom') || jsonb_build_object('geometry', ST_AsGeoJSON(u.geom)::jsonb)
          FROM facility.infrastructure_unit u WHERE u.facility_id = f ORDER BY u.unit_id LIMIT lim;
    ELSIF domain = 'operations_events' THEN
        RETURN QUERY SELECT to_jsonb(s) FROM operations.schedule s
         WHERE s.facility_id = f ORDER BY s.start_ts DESC LIMIT lim;
    ELSIF domain = 'survey_effort_rows' THEN
        RETURN QUERY SELECT to_jsonb(s) FROM effort.survey_effort s
         WHERE s.facility_id = f ORDER BY s.start_ts DESC LIMIT lim;
    ELSIF domain = 'papers' THEN
        RETURN QUERY SELECT to_jsonb(p) || jsonb_build_object('facility_code', pf.facility_code)
          FROM literature.paper_facility pf LEFT JOIN catalog.paper p ON p.id = pf.paper_id
         WHERE pf.facility_id = f ORDER BY p.year DESC NULLS LAST LIMIT lim;
    ELSIF domain = 'unvalidated_blobs' THEN
        RETURN QUERY SELECT to_jsonb(b) FROM lineage.unvalidated_blob b
         WHERE f = ANY(b.facility_ids) ORDER BY b.registered_at DESC LIMIT lim;
    ELSE
        RAISE EXCEPTION 'unknown dossier domain %', domain USING ERRCODE = '22023';
    END IF;
END
$fn$;

CREATE FUNCTION core.facility_dossier_detail(facility_code text, domain text, p_limit integer DEFAULT 200)
RETURNS SETOF jsonb
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $fn$
SELECT d
  FROM core.facility f,
       LATERAL core.facility_dossier_detail(f.facility_id, $2, $3) d
 WHERE f.facility_code = upper(btrim($1)) OR f.facility_id::text = lower(btrim($1));
$fn$;

-- ---------------------------------------------------------------------------
-- Grants (architecture.md 1.4)
-- ---------------------------------------------------------------------------

-- Functions are executable by PUBLIC unless revoked; nothing here should be.
ALTER DEFAULT PRIVILEGES FOR ROLE wh_owner REVOKE EXECUTE ON FUNCTIONS FROM PUBLIC;
REVOKE ALL ON FUNCTION core.facility_derive() FROM PUBLIC;
REVOKE ALL ON FUNCTION core.facility_dossier(uuid) FROM PUBLIC;
REVOKE ALL ON FUNCTION core.facility_dossier(text) FROM PUBLIC;
REVOKE ALL ON FUNCTION core.facility_dossier_detail(uuid, text, integer) FROM PUBLIC;
REVOKE ALL ON FUNCTION core.facility_dossier_detail(text, text, integer) FROM PUBLIC;

-- wh_loader (ckan-worker-evidence and the CKAN hooks): DML on the domain
-- schemas, CREATE in staging for the per-load tables.
GRANT USAGE ON SCHEMA catalog, core, camtrap, movement, facility, operations, effort,
    literature, lineage, staging, covariates TO wh_loader;
GRANT CREATE ON SCHEMA staging TO wh_loader;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA
    catalog, core, camtrap, movement, facility, operations, effort, literature, lineage, covariates
    TO wh_loader;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA
    catalog, core, camtrap, movement, facility, operations, effort, literature, lineage, covariates
    TO wh_loader;
GRANT EXECUTE ON FUNCTION core.ensure_gps_partition(integer) TO wh_loader;
ALTER DEFAULT PRIVILEGES FOR ROLE wh_owner IN SCHEMA
    catalog, core, camtrap, movement, facility, operations, effort, literature, lineage, covariates
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO wh_loader;
ALTER DEFAULT PRIVILEGES FOR ROLE wh_owner IN SCHEMA
    catalog, core, camtrap, movement, facility, operations, effort, literature, lineage, covariates
    GRANT USAGE, SELECT ON SEQUENCES TO wh_loader;

-- wh_mart (CKAN web): the public facility view now; mart.* as component
-- insights creates it (default privileges; insights revokes
-- mart.sim_training_set explicitly).
GRANT USAGE ON SCHEMA core, mart TO wh_mart;
GRANT SELECT ON core.v_facility_public TO wh_mart;
ALTER DEFAULT PRIVILEGES FOR ROLE wh_owner IN SCHEMA mart
    GRANT SELECT ON TABLES TO wh_mart, wh_app;

-- wh_dossier: the two dossier functions and nothing else.
GRANT USAGE ON SCHEMA core TO wh_dossier;
GRANT EXECUTE ON FUNCTION core.facility_dossier(uuid), core.facility_dossier(text),
    core.facility_dossier_detail(uuid, text, integer),
    core.facility_dossier_detail(text, text, integer) TO wh_dossier;

-- wh_app (Shiny): aggregates, sim, covariates and boundaries. No fact tables.
GRANT USAGE ON SCHEMA mart, sim, covariates, core TO wh_app;
GRANT SELECT ON ALL TABLES IN SCHEMA sim, covariates TO wh_app;
GRANT SELECT ON core.us_state, core.us_county, core.bcr, core.ecoregion_l3 TO wh_app;
ALTER DEFAULT PRIVILEGES FOR ROLE wh_owner IN SCHEMA sim, covariates
    GRANT SELECT ON TABLES TO wh_app;

-- wh_trainer (r-batch): reads mart.sim_training_set (granted by insights) and
-- covariates; writes sim.* and covariates.* (append/update, never delete).
GRANT USAGE ON SCHEMA mart, sim, covariates TO wh_trainer;
GRANT SELECT, INSERT, UPDATE ON ALL TABLES IN SCHEMA sim, covariates TO wh_trainer;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA sim, covariates TO wh_trainer;
ALTER DEFAULT PRIVILEGES FOR ROLE wh_owner IN SCHEMA sim, covariates
    GRANT SELECT, INSERT, UPDATE ON TABLES TO wh_trainer;
ALTER DEFAULT PRIVILEGES FOR ROLE wh_owner IN SCHEMA sim, covariates
    GRANT USAGE, SELECT ON SEQUENCES TO wh_trainer;

-- wh_analyst (named analyst logins, R3's "superuser query"): read everything.
GRANT USAGE ON SCHEMA catalog, core, camtrap, movement, facility, operations, effort,
    literature, lineage, staging, covariates, mart, sim TO wh_analyst;
GRANT SELECT ON ALL TABLES IN SCHEMA catalog, core, camtrap, movement, facility, operations,
    effort, literature, lineage, covariates, mart, sim TO wh_analyst;
GRANT EXECUTE ON FUNCTION core.facility_dossier(uuid), core.facility_dossier(text),
    core.facility_dossier_detail(uuid, text, integer),
    core.facility_dossier_detail(text, text, integer) TO wh_analyst;
ALTER DEFAULT PRIVILEGES FOR ROLE wh_owner IN SCHEMA catalog, core, camtrap, movement, facility,
    operations, effort, literature, lineage, covariates, mart, sim
    GRANT SELECT ON TABLES TO wh_analyst;
