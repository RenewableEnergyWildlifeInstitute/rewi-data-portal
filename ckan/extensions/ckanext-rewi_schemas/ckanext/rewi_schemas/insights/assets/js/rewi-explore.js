/*
 * /insights/explore (R25, logged in): where are data, by state, with the
 * 5/3 rule; and which species were detected per region.
 *
 * Released states are shaded by the chosen measure; every other state is
 * drawn hatched and labelled "Fewer than 5 studies from 3 owners" (the
 * label comes from the action, so it follows rewi.insights.min_studies /
 * min_owners). Totals are the action's: they add up released cells only.
 */
(function (R) {
  'use strict';

  var root = document.getElementById('rewi-explore');
  if (!root || !window.L) { return; }

  var status = root.querySelector('[data-rewi-status]');
  var form = root.querySelector('[data-rewi-filters]');
  var stateBody = root.querySelector('[data-rewi-states] tbody');
  var stateFoot = root.querySelector('[data-rewi-states] tfoot');
  var detailBody = root.querySelector('[data-rewi-details] tbody');
  var speciesForm = root.querySelector('[data-rewi-species-filters]');
  var speciesBody = root.querySelector('[data-rewi-species] tbody');
  var speciesStatus = root.querySelector('[data-rewi-species-status]');
  var thresholdNote = root.querySelector('[data-rewi-threshold]');
  var map = R.map(root.querySelector('[data-rewi-map]'));
  var layer = null;
  var summary = null;
  var legend = L.control({position: 'bottomright'});
  var legendDiv = null;

  var MEASURES = {
    n_studies: 'Studies',
    n_owners: 'Owning organizations',
    n_datasets: 'Datasets',
    n_deployments: 'Camera deployments',
    camera_days: 'Camera-trap days'
  };

  legend.onAdd = function () {
    legendDiv = L.DomUtil.create('div', 'rewi-legend');
    return legendDiv;
  };
  legend.addTo(map);

  /* The hatch for suppressed states: an SVG pattern in Leaflet's own SVG,
     referenced as the fill (works with the default SVG renderer). */
  function ensureHatch() {
    var svg = map.getPanes().overlayPane.querySelector('svg');
    if (!svg || svg.querySelector('#rewi-hatch')) { return; }
    var ns = 'http://www.w3.org/2000/svg';
    var defs = document.createElementNS(ns, 'defs');
    var pattern = document.createElementNS(ns, 'pattern');
    pattern.setAttribute('id', 'rewi-hatch');
    pattern.setAttribute('patternUnits', 'userSpaceOnUse');
    pattern.setAttribute('width', '8');
    pattern.setAttribute('height', '8');
    pattern.setAttribute('patternTransform', 'rotate(45)');
    var bg = document.createElementNS(ns, 'rect');
    bg.setAttribute('width', '8');
    bg.setAttribute('height', '8');
    bg.setAttribute('fill', '#f7f8f8');
    var line = document.createElementNS(ns, 'line');
    line.setAttribute('x1', '0'); line.setAttribute('y1', '0');
    line.setAttribute('x2', '0'); line.setAttribute('y2', '8');
    line.setAttribute('stroke', R.SUPPRESSED);
    line.setAttribute('stroke-width', '3');
    pattern.appendChild(bg);
    pattern.appendChild(line);
    defs.appendChild(pattern);
    svg.insertBefore(defs, svg.firstChild);
  }

  function measure() {
    var value = new FormData(form).get('measure');
    return MEASURES[value] ? value : 'n_studies';
  }

  function drawMap() {
    var key = measure();
    var features = summary.map.features;
    var released = features.filter(function (f) { return f.properties.released; });
    var breaks = R.breaks(released.map(function (f) { return Number(f.properties[key]) || 0; }));
    var label = summary.thresholds.label;
    if (layer) { map.removeLayer(layer); }
    layer = L.geoJSON(summary.map, {
      style: function (f) {
        if (!f.properties.released) {
          return {color: R.BORDER, weight: 1, fillOpacity: 1, fillColor: 'url(#rewi-hatch)'};
        }
        return {color: R.BORDER, weight: 1, fillOpacity: 0.9,
                fillColor: R.colorFor(Number(f.properties[key]) || 0, breaks)};
      },
      onEachFeature: function (f, l) {
        var p = f.properties;
        var html = '<strong>' + R.escape(p.state || p.stusps) + '</strong><br>';
        if (p.released) {
          html += Object.keys(MEASURES).map(function (k) {
            return R.escape(MEASURES[k]) + ': ' + R.number(p[k]);
          }).join('<br>');
        } else {
          html += R.escape(p.label || label);
        }
        l.bindTooltip(html, {sticky: true});
      }
    }).addTo(map);
    ensureHatch();
    layer.eachLayer(function (l) {
      if (!l.feature.properties.released && l._path) { l._path.setAttribute('fill', 'url(#rewi-hatch)'); }
    });
    legendDiv.innerHTML = R.legendHtml(MEASURES[key], breaks, 0) +
      R.legendRow('url(#rewi-hatch)', label, 'rewi-legend__swatch--hatch');
  }

  function cells(row, keys) {
    return keys.map(function (k) { return '<td class="rewi-num">' + R.number(row[k]) + '</td>'; }).join('');
  }

  function drawTables() {
    var keys = ['n_studies', 'n_owners', 'n_datasets', 'n_deployments', 'camera_days'];
    var empty = '<tr><td colspan="6">' + R.escape(root.getAttribute('data-empty-text')) + '</td></tr>';
    stateBody.innerHTML = summary.states.length ? summary.states.map(function (row) {
      return '<tr><th scope="row">' + R.escape(row.state) + '</th>' + cells(row, keys) + '</tr>';
    }).join('') : empty;
    stateFoot.innerHTML = summary.national ? '<tr><th scope="row">' +
      R.escape(root.getAttribute('data-national-text')) + '</th>' + cells(summary.national, keys) + '</tr>' : '';
    detailBody.innerHTML = summary.details.length ? summary.details.map(function (row) {
      return '<tr><th scope="row">' + R.escape(row.state) + '</th><td>' + R.escape(R.label(row.package_type)) +
        '</td><td>' + R.escape(R.label(row.technology)) + '</td>' + cells(row, keys) + '</tr>';
    }).join('') : '<tr><td colspan="8">' + R.escape(root.getAttribute('data-empty-text')) + '</td></tr>';
    if (thresholdNote) {
      thresholdNote.textContent = summary.thresholds.label;
    }
  }

  function loadSummary() {
    R.setStatus(status, root.getAttribute('data-loading-text'));
    return R.action('rewi_stats_registered', {view: 'state_summary'}).then(function (result) {
      summary = result;
      drawMap();
      drawTables();
      R.setStatus(status, result.available === false ? root.getAttribute('data-unavailable-text') : '');
    }).catch(function (error) {
      R.setStatus(status, root.getAttribute('data-error-text') + ' ' + error.message, true);
    });
  }

  function loadSpecies() {
    var data = new FormData(speciesForm);
    var params = {view: 'species_by_region', region_type: data.get('region_type') || 'state',
                  region_id: data.get('region_id') || ''};
    if (params.region_type !== 'state') { params.region_id = ''; }
    R.setStatus(speciesStatus, root.getAttribute('data-loading-text'));
    R.action('rewi_stats_registered', params).then(function (result) {
      speciesBody.innerHTML = result.rows.length ? result.rows.map(function (row) {
        var name = '<em>' + R.escape(row.scientific_name) + '</em>' +
          (row.vernacular_en ? ' <span class="rewi-muted">(' + R.escape(row.vernacular_en) + ')</span>' : '');
        return '<tr><th scope="row">' + R.escape(row.region_name) + '</th><td>' + name + '</td>' +
          cells(row, ['n_studies', 'n_owners', 'n_deployments', 'detections']) +
          '<td class="rewi-num">' + R.number(row.detections_per_100_days, 2) + '</td></tr>';
      }).join('') : '<tr><td colspan="7">' + R.escape(root.getAttribute('data-species-empty-text')) + '</td></tr>';
      R.setStatus(speciesStatus, result.available === false ? root.getAttribute('data-unavailable-text') : '');
    }).catch(function (error) {
      R.setStatus(speciesStatus, root.getAttribute('data-error-text') + ' ' + error.message, true);
    });
  }

  function fillRegions() {
    var select = speciesForm.querySelector('select[name="region_id"]');
    if (!select || !summary) { return; }
    summary.states.slice().sort(function (a, b) { return a.state < b.state ? -1 : 1; }).forEach(function (row) {
      var option = document.createElement('option');
      option.value = row.state_fips;
      option.textContent = row.state;
      select.appendChild(option);
    });
  }

  form.addEventListener('change', function () { if (summary) { drawMap(); } });
  speciesForm.addEventListener('change', loadSpecies);
  speciesForm.addEventListener('submit', function (e) { e.preventDefault(); loadSpecies(); });
  loadSummary().then(fillRegions);
  loadSpecies();
}(window.RewiInsights));
