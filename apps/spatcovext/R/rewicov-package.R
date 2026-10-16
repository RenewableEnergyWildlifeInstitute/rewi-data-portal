#' rewicov: spatial covariates for REWI sites and the R25 simulation model
#'
#' The extraction pipeline formerly sourced by the spatCovExt Shiny app
#' (src/extraction-logic.R and src/modules/*.R), now an installable package so
#' the app, the solar camera-trap simulator and the r-batch jobs share one
#' implementation. Exported function names and signatures are unchanged from
#' the sourced scripts.
#'
#' Imports are listed function by function rather than with whole-package
#' `@import`: terra, dplyr and tidyr export clashing names (`extract`,
#' `union`, `intersect`), and selective imports make the winner explicit.
#'
#' @keywords internal
#' @importFrom dplyr %>% bind_rows filter group_by mutate n select slice summarise
#' @importFrom httr GET content headers progress status_code timeout write_disk
#' @importFrom landscapemetrics calculate_lsm
#' @importFrom rlang .data
#' @importFrom rnaturalearth ne_countries
#' @importFrom sf st_area st_as_sf st_bbox st_buffer st_cast st_centroid
#' @importFrom sf st_collection_extract st_crs st_crs<- st_drop_geometry
#' @importFrom sf st_geometry st_geometry_type st_intersection st_intersects
#' @importFrom sf st_layers st_length st_make_valid st_nearest_feature st_read
#' @importFrom sf st_sf st_transform st_union st_zm
#' @importFrom stats setNames
#' @importFrom terra crs ncell rast res sprc vect writeRaster
#' @importFrom terrainr get_tiles
#' @importFrom tools file_ext file_path_sans_ext
#' @importFrom utils unzip
"_PACKAGE"

# Column names used through dplyr non-standard evaluation in the extraction
# code (mutate(uid = ...), filter(ext %in% ...)), declared so R CMD check
# does not report them as undefined globals.
utils::globalVariables(c("area_ha", "base", "ext", "feature_id", "len_m", "name",
                         "uid"))
