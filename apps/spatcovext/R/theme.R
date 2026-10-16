#' The REWI Bootstrap theme for Shiny apps
#'
#' Built from the portal design tokens (architecture.md section 11; the values
#' are documented in the rewi_theme README and served as CSS custom properties
#' by `/rewi/tokens.css`). Both hosted apps use it, so they match the portal and
#' each other. Contrast rules carry over: small text and links use the darker
#' `#a95510`, never the brand orange, which is for fills and large text.
#'
#' @return a `bslib::bs_theme()` object (Bootstrap 5)
#' @export
rewi_bs_theme <- function() {
  if (!requireNamespace("bslib", quietly = TRUE)) {
    stop("rewi_bs_theme needs the bslib package")
  }
  barlow <- bslib::font_collection("Barlow", "Helvetica Neue", "Arial",
                                   "sans-serif")
  bslib::bs_theme(
    version = 5,
    primary = "#dd7527",    # --rewi-orange
    secondary = "#425563",  # --rewi-slate-alt
    fg = "#32394e",         # --rewi-navy-text
    bg = "#ffffff",
    info = "#1565c0",       # --rewi-focus
    base_font = barlow,
    heading_font = barlow,
    "font-weight-base" = 300,
    "headings-font-weight" = 300,
    "border-radius" = "0",
    "border-radius-sm" = "0",
    "border-radius-lg" = "0",
    "link-color" = "#a95510",           # --rewi-orange-text, 5.26:1 on white
    "input-bg" = "#f7f8f8",             # --rewi-off-white
    "input-focus-border-color" = "#1565c0",
    "navbar-bg" = "#f7f8f8"
  )
}

#' A plain-text 200 response for GET /healthz
#'
#' Shiny has no router, but a function `ui` may return an httpResponse; the
#' apps pair this with `uiPattern = "(/|/healthz)"`. It touches no database or
#' network, so the container healthcheck and uptime monitoring stay cheap and
#' never log anyone in (Caddy proxies /healthz without forward_auth).
#'
#' @return a `shiny::httpResponse()`
#' @export
healthz_response <- function() {
  shiny::httpResponse(
    status = 200L,
    content_type = "text/plain; charset=utf-8",
    content = "ok\n",
    headers = list("Cache-Control" = "no-store"))
}
