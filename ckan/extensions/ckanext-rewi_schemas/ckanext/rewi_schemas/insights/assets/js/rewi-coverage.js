/*
 * /insights/coverage (R15): where in the United States the portal has data.
 *
 * A state choropleth of the chosen measure (rewi_stats_coverage level=state)
 * plus an optional layer of 50 km hexagons with data (level=hex), filtered by
 * package type, technology and year. Every number also appears in the table
 * under the map, so nothing depends on reading colours.
 */
(function (R) {
  'use strict';

  var root = document.getElementById('rewi-coverage');
  if (!root || !window.L) { return; }

  var form = root.querySelector('[data-rewi-filters]');
  var status = root.querySelector('[data-rewi-status]');
  var tableBody = root.querySelector('[data-rewi-table] tbody');
  var freshness = root.querySelector('[data-rewi-freshness]');
  var map = R.map(root.querySelector('[data-rewi-map]'));
  var stateLayer = null;
  var hexLayer = null;
  var legend = L.control({position: 'bottomright'});
  var legendDiv = null;
  var dimensionsLoaded = false;

  var MEASURES = {
    n_datasets: {label: 'Datasets', digits: 0},
    n_projects: {label: 'Research projects', digits: 0},
    n_organizations: {label: 'Organizations', digits: 0},
    n_facilities: {label: 'Facilities', digits: 0},
    n_deployments: {label: 'Camera deployments (public data)', digits: 0},
    camera_days: {label: 'Camera-trap days (public data)', digits: 0},
    n_species: {label: 'Species detected (public data)', digits: 0}
  };

  legend.onAdd = function () {
    legendDiv = L.DomUtil.create('div', 'rewi-legend');
    return legendDiv;
  };
  legend.addTo(map);

  function filters() {
    var data = new FormData(form);
    return {
      package_type: data.get('package_type') || 'all',
      technology: data.get('technology') || 'all',
      year: data.get('year') || '',
      measure: data.get('measure') || 'n_datasets',
      hexes: !!data.get('hexes')
    };
  }

  function fillSelect(name, values, current) {
    var select = form.querySelector('select[name="' + name + '"]');
    if (!select) { return; }
    values.forEach(function (value) {
      var option = document.createElement('option');
      option.value = value;
      option.textContent = name === 'year' ? String(value) : R.label(value);
      select.appendChild(option);
    });
    if (current) { select.value = String(current); }
  }

  function tooltip(props) {
    var lines = ['<strong>' + R.escape(props.state || props.stusps || '') + '</strong>'];
    Object.keys(MEASURES).forEach(function (key) {
      if (props[key] !== null && props[key] !== undefined) {
        lines.push(R.escape(MEASURES[key].label) + ': ' + R.number(props[key]));
      }
    });
    return lines.join('<br>');
  }

  function drawStates(collection, f) {
    var measure = MEASURES[f.measure] ? f.measure : 'n_datasets';
    var values = collection.features.map(function (feat) {
      return Number(feat.properties[measure]) || 0;
    });
    var breaks = R.breaks(values);
    if (stateLayer) { map.removeLayer(stateLayer); }
    stateLayer = L.geoJSON(collection, {
      style: function (feat) {
        return {color: R.BORDER, weight: 1, fillOpacity: 0.9,
                fillColor: R.colorFor(Number(feat.properties[measure]) || 0, breaks)};
      },
      onEachFeature: function (feat, layer) {
        layer.bindTooltip(tooltip(feat.properties), {sticky: true});
        layer.on('mouseover', function () { layer.setStyle({weight: 2.5, color: '#33394c'}); });
        layer.on('mouseout', function () { stateLayer.resetStyle(layer); });
      }
    }).addTo(map);
    stateLayer.bringToBack();
    legendDiv.innerHTML = R.legendHtml(MEASURES[measure].label, breaks,
                                       MEASURES[measure].digits);
    var rows = collection.features.filter(function (feat) {
      var p = feat.properties;
      return (p.n_datasets || p.n_facilities || p.n_deployments);
    }).sort(function (a, b) {
      return (b.properties[measure] || 0) - (a.properties[measure] || 0);
    });
    tableBody.innerHTML = rows.length ? rows.map(function (feat) {
      var p = feat.properties;
      return '<tr><th scope="row">' + R.escape(p.state) + '</th>' +
        ['n_datasets', 'n_projects', 'n_organizations', 'n_facilities',
         'n_deployments', 'camera_days', 'n_species'].map(function (key) {
          return '<td class="rewi-num">' + R.number(p[key]) + '</td>';
        }).join('') + '</tr>';
    }).join('') : '<tr><td colspan="8">' + R.escape(root.getAttribute('data-empty-text')) + '</td></tr>';
  }

  function drawHexes(collection) {
    if (hexLayer) { map.removeLayer(hexLayer); hexLayer = null; }
    if (!collection) { return; }
    hexLayer = L.geoJSON(collection, {
      style: {color: R.PRESENCE, weight: 1, fillColor: R.PRESENCE, fillOpacity: 0.35},
      onEachFeature: function (feat, layer) {
        var p = feat.properties;
        var lines = [R.escape(root.getAttribute('data-hex-text'))];
        lines.push('Datasets: ' + R.number(p.n_datasets));
        if (p.n_facilities !== null && p.n_facilities !== undefined) {
          lines.push('Facilities: ' + R.number(p.n_facilities));
        }
        layer.bindTooltip(lines.join('<br>'), {sticky: true});
      }
    }).addTo(map);
  }

  function load() {
    var f = filters();
    var params = {level: 'state', package_type: f.package_type,
                  technology: f.technology, year: f.year};
    R.setStatus(status, root.getAttribute('data-loading-text'));
    var requests = [R.action('rewi_stats_coverage', params)];
    if (f.hexes) {
      requests.push(R.action('rewi_stats_coverage', Object.assign({}, params, {level: 'hex'})));
    }
    if (window.history && window.history.replaceState) {
      var q = new URLSearchParams();
      ['package_type', 'technology', 'year', 'measure'].forEach(function (k) {
        if (f[k] && f[k] !== 'all' && !(k === 'measure' && f[k] === 'n_datasets')) { q.set(k, f[k]); }
      });
      if (f.hexes) { q.set('hexes', '1'); }
      window.history.replaceState(null, '', window.location.pathname + (q.toString() ? '?' + q : ''));
    }
    Promise.all(requests).then(function (results) {
      var states = results[0];
      var meta = states.rewi || {};
      if (!dimensionsLoaded && meta.dimensions) {
        var initial = JSON.parse(root.getAttribute('data-filters') || '{}');
        fillSelect('package_type', meta.dimensions.package_type || [], initial.package_type);
        fillSelect('technology', meta.dimensions.technology || [], initial.technology);
        fillSelect('year', meta.dimensions.year || [], initial.year);
        dimensionsLoaded = true;
      }
      drawStates(states, f);
      drawHexes(results[1] || null);
      if (freshness) {
        freshness.textContent = meta.refreshed_at
          ? root.getAttribute('data-freshness-text') + ' ' + String(meta.refreshed_at).slice(0, 16).replace('T', ' ') + ' UTC'
          : '';
      }
      R.setStatus(status, meta.available === false ? root.getAttribute('data-unavailable-text') : '');
    }).catch(function (error) {
      R.setStatus(status, root.getAttribute('data-error-text') + ' ' + error.message, true);
    });
  }

  form.addEventListener('change', load);
  form.addEventListener('submit', function (event) { event.preventDefault(); load(); });
  load();
}(window.RewiInsights));
