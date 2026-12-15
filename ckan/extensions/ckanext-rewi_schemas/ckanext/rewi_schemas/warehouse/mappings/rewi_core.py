# encoding: utf-8
"""The parts of a REWI package every REWI type shares -> core.* tables.

REWI Observational, REWI Camera Trap and REWI Passive Acoustic packages all
carry the standard's ``sites`` (with ``site_facilities``),
``sampling_locations`` (with ``sampling_location_dimensions``,
``_facilities``, ``_solar_arrays``, ``_habitats``, ``_management`` and
``_groups``) and ``taxa``. Their rows go to the shared tables of wh0008
(sql/0008_core_sampling_locations_up.sql), one set per package:

- ``core.rewi_site``: ``sites`` joined with ``site_facilities``;
- ``core.site``: one row per sampling location, the cross-domain site that
  effort and covariates key on;
- ``core.sampling_location``: ``sampling_locations`` with their dimensions,
  facility details, solar arrays and fencing folded in;
- ``core.sampling_location_habitat``, ``_management``, ``_group``;
- ``core.package_taxon``: the package's taxon list, verbatim, with the
  ``core.taxon`` match.

**Facilities** are resolved per sampling location (architecture.md 1.6).
The reference is the location's site's EIA plant code as ``EIA-<code>``
(``site_facilities.eiaPlantCode``, one row per site), which resolves at the
alias step, so every location of a site with a known plant gets that
facility with ``facility_match = alias``. Without one (or when the code
names no facility) come the dataset's ``rewi_facilities``, then the location
point within ``spatial_match_m`` of a facility, then the review queue,
labelled with the reference or with the location and its point. The
manifest cannot spell the ``EIA-`` prefix (an ``explicit`` pattern can only
cut a code out of a field), so the mapping builds the reference column
itself; the spatial columns come from the manifest. Facilities are never
created here: only facility packages and seeding register them.

A site takes the facility most of its locations resolved to. Each location
becomes a ``core.site`` (``site_key`` = ``samplingLocationID``): ``inside``
for a location on a facility site's infrastructure, ``control`` for one
marked ``notOnFacility`` at a facility site, and ``reference`` for every
location of a non-facility site.

**Taxa**: ``scientificName`` is linked to ``core.taxon`` through the GBIF
match the loader made for the manifest's ``taxon_field``; names it did not
match are linked when ``core.taxon_match`` already knows them. The verbatim
name is always kept.

Type mappings call :func:`load` first, then write their own tables against
the rows it wrote (:data:`SAMPLING_LOCATION_JOIN`, :func:`taxon_id_sql`).
"""
from dataclasses import dataclass, field
from typing import Dict

from ckanext.rewi_schemas.warehouse import taxa
from ckanext.rewi_schemas.warehouse.mappings.common import (
    execute, point, staged_or_empty, text_list)

SITE = 'core.rewi_site'
CORE_SITE = 'core.site'
SAMPLING_LOCATION = 'core.sampling_location'
SAMPLING_LOCATION_HABITAT = 'core.sampling_location_habitat'
SAMPLING_LOCATION_MANAGEMENT = 'core.sampling_location_management'
SAMPLING_LOCATION_GROUP = 'core.sampling_location_group'
PACKAGE_TAXON = 'core.package_taxon'
#: The shared tables, children first (what a reload clears, in order).
SLICE_TABLES = [SAMPLING_LOCATION_GROUP, SAMPLING_LOCATION_MANAGEMENT,
                SAMPLING_LOCATION_HABITAT, SAMPLING_LOCATION, PACKAGE_TAXON,
                SITE, CORE_SITE]

#: Column added to the staged sampling locations: the facility reference
#: of the location's site.
REFERENCE_COLUMN = '_rewi_facility_ref'
#: siteType values that are energy facilities (vocabularies/site-types.csv).
FACILITY_SITE_TYPES = ('solarFacility', 'windFacility', 'transmission')
#: Facility matches from best to worst (picks a site's facility).
MATCH_RANK = ("CASE {} WHEN 'explicit' THEN 0 WHEN 'alias' THEN 1 "
              "WHEN 'spatial' THEN 2 ELSE 3 END")
#: Columns of sampling_location_dimensions, for a type without that role.
DIMENSION_FIELDS = [
    {'name': 'samplingLocationID', 'type': 'string'},
    {'name': 'length_m', 'type': 'number'},
    {'name': 'width_m', 'type': 'number'},
    {'name': 'radius_m', 'type': 'number'},
    {'name': 'truncationDistance_m', 'type': 'number'},
    {'name': 'shape', 'type': 'string'},
    {'name': 'designArea_m2', 'type': 'number'}]
#: Joins a staged row (alias ``{}``) to its loaded sampling location ``l``.
SAMPLING_LOCATION_JOIN = (
    'JOIN core.sampling_location l ON l.package_id = '
    'CAST(:package_id AS uuid) AND l.sampling_location_id = '
    '{}."samplingLocationID"')


@dataclass
class CoreLoad:
    """What :func:`load` wrote and staged, for the type mapping."""
    counts: Dict[str, int]
    #: pg_temp table of the facility resolution (``src_row``, ``facility_id``,
    #: ``facility_match``) of the staged sampling locations.
    facility: str
    #: The staged detail tables (an empty one for a role without a file).
    tables: Dict[str, str] = field(default_factory=dict)
    #: pg_temp table of the load's GBIF matches (``verbatim_name``,
    #: ``taxon_id``).
    taxa_table: str = ''


def taxon_id_sql(taxa_table: str, name_expr: str):
    """SQL for the taxon id of a verbatim name: the load's GBIF match, else
    the cached one; returns ``(expression, joins)``."""
    return 'coalesce(t.taxon_id, tm.taxon_id)', (
        'LEFT JOIN {tt} t ON t.verbatim_name = {n} '
        'LEFT JOIN core.taxon_match tm ON tm.verbatim_name = {n}'.format(
            tt=taxa_table, n=taxa.normalised(name_expr)))


def add_eia_references(conn, locations: str, site_facilities: str) -> None:
    """``EIA-<eiaPlantCode>`` of each location's site, on the staged
    locations, for the facility resolution."""
    import sqlalchemy as sa
    conn.execute(sa.text('ALTER TABLE {} ADD COLUMN {} text'.format(
        locations, REFERENCE_COLUMN)))
    conn.execute(sa.text(
        'UPDATE {loc} l SET {ref} = \'EIA-\' || CAST(sf."eiaPlantCode" AS '
        'text) FROM {sf} sf WHERE sf."siteID" = l."siteID" AND '
        'sf."eiaPlantCode" IS NOT NULL'.format(
            loc=locations, ref=REFERENCE_COLUMN, sf=site_facilities)))


def resolve_facilities(conn, ctx, locations: str, site_facilities: str) -> str:
    """Resolve the staged sampling locations' facilities (EIA reference,
    then the dataset's facilities, then the point); the resolution table."""
    add_eia_references(conn, locations, site_facilities)
    return ctx.resolve_facilities(conn, 'sampling_locations',
                                  key_column='samplingLocationID',
                                  value_column=REFERENCE_COLUMN)


def load_sites(conn, ctx, sites: str, site_facilities: str, locations: str,
               facility: str) -> int:
    """``sites`` + ``site_facilities`` -> core.rewi_site; a site takes the
    facility most of its locations resolved to."""
    return execute(conn, """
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
        INSERT INTO core.rewi_site (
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
               facility=facility, rank=MATCH_RANK.format('facility_match')),
        ctx.params('sites'))


def link_core_sites(conn, ctx, locations: str, facility: str) -> int:
    """One core.site per sampling location, with its role."""
    return execute(conn, """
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
          LEFT JOIN core.rewi_site ps ON ps.package_id = CAST(:package_id AS uuid)
                                AND ps.site_id = l."siteID"
         ORDER BY l._src_row
    """.format(lineage=ctx.lineage_columns(), values=ctx.lineage_values('l'),
               point=point('l', 'latitude', 'longitude'),
               locations=locations, facility=facility,
               facility_types=', '.join(
                   "'{}'".format(t) for t in FACILITY_SITE_TYPES)),
        ctx.params('sampling_locations'))


def load_sampling_locations(conn, ctx, locations: str, facility: str,
                            dimensions: str, location_facilities: str,
                            solar_arrays: str) -> int:
    """``sampling_locations`` with their dimensions, facility details and
    solar arrays -> core.sampling_location (after core.site)."""
    return execute(conn, """
        INSERT INTO core.sampling_location (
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
          LEFT JOIN core.rewi_site ps ON ps.package_id = CAST(:package_id AS uuid)
                                AND ps.site_id = l."siteID"
          LEFT JOIN core.site cs ON cs.package_id = CAST(:package_id AS uuid)
                                AND cs.site_key = l."samplingLocationID"
         ORDER BY l._src_row
    """.format(lineage=ctx.lineage_columns(), values=ctx.lineage_values('l'),
               point=point('l', 'latitude', 'longitude'),
               locations=locations, facility=facility, dimensions=dimensions,
               location_facilities=location_facilities,
               solar_arrays=solar_arrays), ctx.params('sampling_locations'))


def load_habitats(conn, ctx, habitats: str) -> int:
    return execute(conn, """
        INSERT INTO core.sampling_location_habitat (
            sampling_location_pk, sampling_location_id, habitat_class, rank, percent_cover,
            {lineage})
        SELECT l.sampling_location_pk, h."samplingLocationID", h."habitatClass", h."rank",
               h."percentCover", {values}
          FROM {habitats} h
          {loc_join}
         ORDER BY h._src_row
    """.format(lineage=ctx.lineage_columns(), values=ctx.lineage_values('h'),
               habitats=habitats, loc_join=SAMPLING_LOCATION_JOIN.format('h')),
        ctx.params('sampling_location_habitats'))


def load_management(conn, ctx, management: str) -> int:
    return execute(conn, """
        INSERT INTO core.sampling_location_management (
            sampling_location_pk, sampling_location_id, valid_from, valid_to,
            management_methods, mowings_per_year, seed_mix_type, {lineage})
        SELECT l.sampling_location_pk, m."samplingLocationID", m."validFrom", m."validTo",
               {methods}, m."mowingsPerYear", m."seedMixType", {values}
          FROM {management} m
          {loc_join}
         ORDER BY m._src_row
    """.format(lineage=ctx.lineage_columns(), values=ctx.lineage_values('m'),
               methods=text_list('m."managementMethods"'), management=management,
               loc_join=SAMPLING_LOCATION_JOIN.format('m')),
        ctx.params('sampling_location_management'))


def load_groups(conn, ctx, groups: str) -> int:
    return execute(conn, """
        INSERT INTO core.sampling_location_group (
            sampling_location_pk, sampling_location_id, group_type, group_id, {lineage})
        SELECT l.sampling_location_pk, g."samplingLocationID", g."groupType", g."groupID",
               {values}
          FROM {groups} g
          {loc_join}
         ORDER BY g._src_row
    """.format(lineage=ctx.lineage_columns(), values=ctx.lineage_values('g'),
               groups=groups, loc_join=SAMPLING_LOCATION_JOIN.format('g')),
        ctx.params('sampling_location_groups'))


def load_taxa(conn, ctx, taxa_staged: str, taxa_table: str) -> int:
    """``taxa`` -> core.package_taxon, linked to core.taxon."""
    taxon_id, taxon_join = taxon_id_sql(taxa_table, 'x."scientificName"')
    return execute(conn, """
        INSERT INTO core.package_taxon (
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


def load(conn, staging, ctx) -> CoreLoad:
    """Sites, sampling locations with their detail tables, core.site and
    the taxon list of a REWI package; facilities resolved per location."""
    locations = staging['sampling_locations']
    tables = {
        role: staged_or_empty(conn, ctx, staging, role)
        for role in ('site_facilities', 'sampling_location_facilities',
                     'sampling_location_solar_arrays',
                     'sampling_location_habitats',
                     'sampling_location_management',
                     'sampling_location_groups')}
    tables['sampling_location_dimensions'] = staged_or_empty(
        conn, ctx, staging, 'sampling_location_dimensions',
        fallback_fields=DIMENSION_FIELDS)
    counts = {}

    facility = resolve_facilities(conn, ctx, locations,
                                  tables['site_facilities'])
    counts[SITE] = load_sites(conn, ctx, staging['sites'],
                              tables['site_facilities'], locations, facility)
    counts[CORE_SITE] = link_core_sites(conn, ctx, locations, facility)
    counts[SAMPLING_LOCATION] = load_sampling_locations(
        conn, ctx, locations, facility,
        tables['sampling_location_dimensions'],
        tables['sampling_location_facilities'],
        tables['sampling_location_solar_arrays'])
    counts[SAMPLING_LOCATION_HABITAT] = load_habitats(
        conn, ctx, tables['sampling_location_habitats'])
    counts[SAMPLING_LOCATION_MANAGEMENT] = load_management(
        conn, ctx, tables['sampling_location_management'])
    counts[SAMPLING_LOCATION_GROUP] = load_groups(
        conn, ctx, tables['sampling_location_groups'])

    taxa_table = ctx.taxa_table(conn)
    counts[PACKAGE_TAXON] = load_taxa(conn, ctx, staging['taxa'], taxa_table)
    return CoreLoad(counts=counts, facility=facility, tables=tables,
                    taxa_table=taxa_table)


def detail_checks(core: CoreLoad):
    """``(role, staged table, rows written)`` of the sampling-location
    detail tables, for the type mapping's "rows skipped" warnings."""
    return [
        ('sampling_location_habitats', core.tables['sampling_location_habitats'],
         core.counts[SAMPLING_LOCATION_HABITAT]),
        ('sampling_location_management',
         core.tables['sampling_location_management'],
         core.counts[SAMPLING_LOCATION_MANAGEMENT]),
        ('sampling_location_groups', core.tables['sampling_location_groups'],
         core.counts[SAMPLING_LOCATION_GROUP])]
