-- 060_coverage_hex50k.sql: presence of data on a 50 km hexagon grid (R15;
-- architecture.md 10.2).
--
-- rewi-mart: mart.coverage_hex50k
--
-- ST_HexagonGrid(50000) in EPSG:5070 (CONUS Albers, metres); hexagon (i, j)
-- is the same cell in every row because the grid is anchored at the SRS
-- origin, so ST_Hexagon(50000, i, j) rebuilds it.
--
-- Presence only, from metadata: PUBLIC and META-ONLY datasets through
-- their generalised geometry (catalog.package.spatial_public, never the
-- owner's exact area, architecture.md 6.6), and facilities of the public
-- registry and PUBLIC/META-ONLY packages through geom_public (the county
-- centroid for a confidential facility). No row-derived measure is here.
-- Geometries are clipped to the US and its territories' longitudes and
-- latitudes first, so a harvested record with a world extent cannot paint
-- the whole map.
--
-- Same filter dimensions as mart.coverage_state ('all' / year 0 rows
-- precomputed; facilities on package_type 'all', year 0 only).

SET LOCAL search_path = pg_catalog, public;
SET LOCAL client_min_messages = warning;

DROP MATERIALIZED VIEW IF EXISTS mart.coverage_hex50k CASCADE;

CREATE MATERIALIZED VIEW mart.coverage_hex50k AS
WITH area AS (
    SELECT ST_MakeEnvelope(-179.9, 17.5, -64.0, 71.5, 4326) AS geom
), pkg AS (
    SELECT p.id,
           coalesce(p.package_type, 'unknown') AS package_type,
           coalesce(p.technology, 'unknown') AS technology,
           p.temporal_start, p.temporal_end,
           ST_Transform(ST_Intersection(ST_MakeValid(p.spatial_public), a.geom), 5070) AS geom
      FROM catalog.package p, area a
     WHERE p.state = 'active' AND p.type = 'dataset'
       AND p.access_tier IN ('public', 'meta_only')
       AND p.spatial_public IS NOT NULL
       AND ST_Intersects(p.spatial_public, a.geom)
), pkg_hex AS (
    SELECT pkg.id, pkg.package_type, pkg.technology, pkg.temporal_start, pkg.temporal_end,
           h.i, h.j
      FROM pkg
     CROSS JOIN LATERAL ST_HexagonGrid(50000, pkg.geom) AS h
     WHERE NOT ST_IsEmpty(pkg.geom) AND ST_Intersects(h.geom, pkg.geom)
), pkg_year AS (
    SELECT pkg_hex.*, 0 AS year FROM pkg_hex
    UNION ALL
    SELECT pkg_hex.*, y.year
      FROM pkg_hex
     CROSS JOIN LATERAL (
           SELECT greatest(extract(year FROM pkg_hex.temporal_start)::integer, 1900) AS y0,
                  extract(year FROM coalesce(pkg_hex.temporal_end, pkg_hex.temporal_start))::integer AS y1
           ) r
     CROSS JOIN LATERAL generate_series(
           r.y0, least(r.y1, extract(year FROM now())::integer + 1, r.y0 + 99)) AS y(year)
     WHERE pkg_hex.temporal_start IS NOT NULL
), meta AS (
    SELECT i, j,
           CASE WHEN grouping(package_type) = 1 THEN 'all' ELSE package_type END AS package_type,
           CASE WHEN grouping(technology) = 1 THEN 'all' ELSE technology END AS technology,
           year,
           count(DISTINCT id)::integer AS n_datasets
      FROM pkg_year
     GROUP BY i, j, year, CUBE (package_type, technology)
), fac_hex AS (
    SELECT coalesce(f.technology, 'unknown') AS technology, h.i, h.j
      FROM core.facility f
      LEFT JOIN catalog.package fp ON fp.id = f.package_id
     CROSS JOIN area a
     CROSS JOIN LATERAL ST_HexagonGrid(50000, ST_Transform(f.geom_public, 5070)) AS h
     WHERE f.geom_public IS NOT NULL
       AND ST_Intersects(f.geom_public, a.geom)
       AND (f.package_id IS NULL
            OR (fp.state = 'active' AND fp.access_tier IN ('public', 'meta_only')))
       AND ST_Intersects(h.geom, ST_Transform(f.geom_public, 5070))
), fac AS (
    SELECT i, j,
           'all'::text AS package_type,
           CASE WHEN grouping(technology) = 1 THEN 'all' ELSE technology END AS technology,
           0 AS year,
           count(*)::integer AS n_facilities
      FROM fac_hex
     GROUP BY i, j, ROLLUP (technology)
), keys AS (
    SELECT i, j, package_type, technology, year FROM meta
    UNION SELECT i, j, package_type, technology, year FROM fac
)
SELECT k.i AS hex_i,
       k.j AS hex_j,
       k.package_type,
       k.technology,
       k.year,
       coalesce(m.n_datasets, 0) AS n_datasets,
       CASE WHEN k.package_type = 'all' AND k.year = 0
            THEN coalesce(f.n_facilities, 0) END AS n_facilities,
       ST_Transform(ST_SetSRID(ST_Hexagon(50000, k.i, k.j), 5070), 4326)::geometry(Polygon, 4326) AS geom
  FROM keys k
  LEFT JOIN meta m USING (i, j, package_type, technology, year)
  LEFT JOIN fac f USING (i, j, package_type, technology, year);

CREATE UNIQUE INDEX coverage_hex50k_pk
    ON mart.coverage_hex50k (hex_i, hex_j, package_type, technology, year);
CREATE INDEX coverage_hex50k_filter_idx
    ON mart.coverage_hex50k (package_type, technology, year);

COMMENT ON MATERIALIZED VIEW mart.coverage_hex50k IS
    'Public presence of data on a 50 km hexagon grid (EPSG:5070), metadata of PUBLIC+META-ONLY only (component insights, R15).';

GRANT SELECT ON mart.coverage_hex50k TO wh_mart, wh_app, wh_analyst_ext;
