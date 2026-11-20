/* Study area maps (docs/developer/study-area-plan.md; architecture.md 6.6,
 * E17).
 *
 * window.RewiMap: shared by the study area form widget and the page maps.
 *   create(el, options)  a Leaflet map with the Census outline basemap:
 *                        US states, plus counties from zoom 6 (loaded
 *                        lazily). Both files come from the portal itself
 *                        (/study-area/boundaries/...), so no third party
 *                        learns which area a page shows. options.tiles
 *                        ({url, attribution, maxZoom}, from the optional
 *                        rewi.study_area.tiles_url) adds a street map with
 *                        a "Street map / Outlines only" switch. Tiles are
 *                        never requested above maxZoom (at most 9, so the
 *                        tile server cannot follow anyone into an exact
 *                        site) and send only the portal's origin as the
 *                        Referer (OSM's usage policy requires one).
 *   style(kind)          line styles: tier by colour AND line style (U9).
 *   layer(geojson, kind, popup)  an L.geoJSON layer in that style; popup
 *                        content is built from DOM text nodes, never HTML
 *                        (security review L3).
 *   legend(map, rows)    a legend control in the theme's .rewi-legend style.
 *
 * rewi-study-area-map (on an empty container element; dataset and project
 * pages). Options (data-module-*), all JSON:
 *   layers    [{geojson, kind, title, url, note}] drawn in order; kind is
 *             one of the style() names.
 *   legend    [{kind, text}]
 *   boundaries / counties   URLs of the outline files.
 * The geometry comes from the already-redacted package dicts the page was
 * rendered with: exact layers are only in the options when the viewer may
 * see them.
 */
(function (root) {
  'use strict';
  var L = root.L;
  var cache = {};

  function token(name, fallback) {
    try {
      var value = root.getComputedStyle(root.document.documentElement)
        .getPropertyValue(name).trim();
      return value || fallback;
    } catch (e) {
      return fallback;
    }
  }

  var STYLES = {
    // What everyone sees of a public / restricted dataset.
    public: function () {
      return {color: token('--rewi-navy', '#33394c'), weight: 2,
              fillOpacity: 0.08, dashArray: null};
    },
    restricted: function () {
      return {color: token('--rewi-orange-text', '#a95510'), weight: 2,
              fillOpacity: 0.06, dashArray: '6 4'};
    },
    // The generalised box shown in previews and on dataset pages.
    generalised: function () {
      return {color: token('--rewi-navy', '#33394c'), weight: 2,
              fillOpacity: 0.1, dashArray: null};
    },
    // The owner's exact shape, only ever in pages for members/grantees.
    exact: function () {
      return {color: token('--rewi-focus', '#1565c0'), weight: 2.5,
              fillOpacity: 0.15, dashArray: '2 5', lineCap: 'round'};
    },
    project: function () {
      return {color: token('--rewi-slate', '#5c6f7c'), weight: 4,
              fill: false, dashArray: '1 7', lineCap: 'round'};
    },
    facility: function () {
      return {color: token('--rewi-navy', '#33394c'), weight: 2,
              fillColor: token('--rewi-orange', '#dd7527'), fillOpacity: 0.9};
    },
    drawing: function () {
      return {color: token('--rewi-orange', '#dd7527'), weight: 2,
              fillOpacity: 0.1, dashArray: '4 4'};
    }
  };

  function style(kind) {
    return (STYLES[kind] || STYLES.generalised)();
  }

  function fetchJson(url) {
    if (!cache[url]) {
      cache[url] = root.fetch(url, {credentials: 'same-origin'})
        .then(function (r) {
          if (!r.ok) { throw new Error(r.status); }
          return r.json();
        });
    }
    return cache[url];
  }

  function outline(weight, color) {
    return {color: color, weight: weight, fill: false, interactive: false};
  }

  function parseTiles(value) {
    if (!value) { return null; }
    if (typeof value === 'string') {
      try { value = JSON.parse(value); } catch (e) { return null; }
    }
    return value && value.url ? value : null;
  }

  function addTiles(map, tiles) {
    var street = L.tileLayer(tiles.url, {
      maxZoom: Math.min(tiles.maxZoom || 9, 9),
      attribution: tiles.attribution || '',
      referrerPolicy: 'strict-origin',
      crossOrigin: false
    });
    var outlines = L.layerGroup();
    street.addTo(map);
    // Fixed, translated names: never data (Leaflet renders them as HTML).
    var bases = {};
    bases[TEXT.street] = street;
    bases[TEXT.outlines] = outlines;
    L.control.layers(bases, null, {position: 'topright', collapsed: false})
      .addTo(map);
    return street;
  }

  var TEXT = {street: 'Street map', outlines: 'Outlines only'};

  function create(el, options) {
    options = options || {};
    var map = L.map(el, {
      zoomSnap: 0.25, scrollWheelZoom: false, attributionControl: true,
      maxZoom: options.maxZoom || 13, minZoom: 2,
      keyboard: true
    });
    map.attributionControl.setPrefix(false);
    map.attributionControl.addAttribution('Boundaries: US Census Bureau');
    map.fitBounds([[24.4, -125.0], [49.5, -66.9]]);
    var tiles = parseTiles(options.tiles);
    if (tiles) {
      if (options.text) {
        TEXT.street = options.text.street || TEXT.street;
        TEXT.outlines = options.text.outlines || TEXT.outlines;
      }
      addTiles(map, tiles);
    }
    var states = null;
    var counties = null;
    if (options.boundaries) {
      fetchJson(options.boundaries).then(function (data) {
        states = L.geoJSON(data, {style: outline(1,
          token('--rewi-edge-region', '#8a969e'))});
        states.addTo(map);
        states.bringToBack();
      }).catch(function () { /* the map still works without outlines */ });
    }
    if (options.counties) {
      var showCounties = function () {
        var wanted = map.getZoom() >= 6;
        if (wanted && !counties) {
          counties = 'loading';
          fetchJson(options.counties).then(function (data) {
            counties = L.geoJSON(data, {style: outline(0.5,
              token('--rewi-border', '#adb7bd'))});
            if (map.getZoom() >= 6) { counties.addTo(map).bringToBack(); }
          }).catch(function () { counties = null; });
        } else if (counties && counties !== 'loading') {
          if (wanted && !map.hasLayer(counties)) {
            counties.addTo(map).bringToBack();
          } else if (!wanted && map.hasLayer(counties)) {
            map.removeLayer(counties);
          }
        }
      };
      map.on('zoomend', showCounties);
    }
    return map;
  }

  /* Popup content from plain text only. */
  function popupNode(props) {
    var box = root.document.createElement('div');
    var title = root.document.createElement(props.url ? 'a' : 'strong');
    title.textContent = props.title || '';
    if (props.url) { title.setAttribute('href', props.url); }
    box.appendChild(title);
    (props.lines || []).forEach(function (line) {
      if (!line) { return; }
      var div = root.document.createElement('div');
      div.textContent = line;
      box.appendChild(div);
    });
    return box;
  }

  function layer(geojson, kind, popup) {
    var s = style(kind);
    return L.geoJSON(geojson, {
      style: function () { return s; },
      pointToLayer: function (feature, latlng) {
        return L.circleMarker(latlng, {
          radius: 6, weight: s.weight, color: s.color,
          dashArray: s.dashArray, fillColor: s.fillColor || s.color,
          fillOpacity: s.fillColor ? s.fillOpacity : 0.35
        });
      },
      onEachFeature: function (feature, item) {
        var content = typeof popup === 'function' ? popup(feature) : popup;
        if (content) { item.bindPopup(popupNode(content)); }
        if (item.setStyle) {
          item.on('mouseover', function () { item.setStyle({weight: s.weight + 2}); });
          item.on('mouseout', function () { item.setStyle({weight: s.weight}); });
        }
      }
    });
  }

  function legend(map, rows) {
    if (!rows || !rows.length) { return null; }
    var control = L.control({position: 'bottomright'});
    control.onAdd = function () {
      var box = L.DomUtil.create('div', 'rewi-legend rewi-map-legend');
      rows.forEach(function (row) {
        var s = style(row.kind);
        var line = L.DomUtil.create('div', 'rewi-legend__row', box);
        var sample = L.DomUtil.create('span', 'rewi-map-legend__line', line);
        sample.style.borderTopColor = s.color;
        sample.style.borderTopWidth = Math.max(2, s.weight) + 'px';
        sample.style.borderTopStyle = s.dashArray ?
          (s.weight >= 4 ? 'dotted' : 'dashed') : 'solid';
        var text = L.DomUtil.create('span', '', line);
        text.textContent = row.text;
      });
      return box;
    };
    control.addTo(map);
    return control;
  }

  function fit(map, layers, maxZoom) {
    var bounds = null;
    layers.forEach(function (item) {
      if (!item || !item.getBounds) { return; }
      var b = item.getBounds();
      if (b.isValid()) { bounds = bounds ? bounds.extend(b) : b; }
    });
    if (bounds) {
      map.fitBounds(bounds, {padding: [20, 20], maxZoom: maxZoom || 9});
    }
  }

  root.RewiMap = {create: create, style: style, layer: layer,
                  legend: legend, fit: fit, popupNode: popupNode};
}(window));

this.ckan.module('rewi-study-area-map', function ($) {
  'use strict';

  function parse(value) {
    if (typeof value === 'string') {
      try { return JSON.parse(value); } catch (e) { return null; }
    }
    return value;
  }

  return {
    options: {layers: null, legend: null, boundaries: null, counties: null,
              tiles: null},

    initialize: function () {
      var layers = parse(this.options.layers) || [];
      if (typeof L === 'undefined' || !layers.length) {
        this.el.hide();
        return;
      }
      var map = window.RewiMap.create(this.el[0], {
        boundaries: this.options.boundaries,
        counties: this.options.counties,
        tiles: this.options.tiles,
        text: {street: this._('Street map'), outlines: this._('Outlines only')}
      });
      var drawn = layers.map(function (item) {
        var geojson = parse(item.geojson);
        if (!geojson) { return null; }
        var popup = item.title ? {
          title: item.title, url: item.url, lines: [item.note]
        } : null;
        if (item.kind === 'facility') {
          popup = function (feature) {
            var p = feature.properties || {};
            return {title: p.name || p.code,
                    lines: [[p.code, p.technology, p.state].filter(Boolean)
                            .join(' · ')]};
          };
        }
        return window.RewiMap.layer(geojson, item.kind, popup).addTo(map);
      });
      window.RewiMap.legend(map, parse(this.options.legend));
      window.RewiMap.fit(map, drawn, 9);
    }
  };
});
