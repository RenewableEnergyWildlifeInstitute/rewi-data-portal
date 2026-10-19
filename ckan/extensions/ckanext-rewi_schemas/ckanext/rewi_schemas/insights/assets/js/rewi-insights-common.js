/*
 * Shared helpers of the insight pages (rewi_insights).
 *
 * Included at the top of each page bundle (webassets.yml); defined once even
 * when a page loads two bundles. Everything the pages show comes from the
 * public JSON actions (/api/3/action/rewi_stats_*), so a page never shows
 * what the API would refuse.
 *
 * Colours (dataviz method): one sequential hue, light to dark, for
 * magnitudes on the maps (blue ramp); the second sequential context (the
 * hexagon presence layer) takes orange; categorical series use the first
 * three validated slots (blue, orange, aqua) in fixed order and are always
 * backed by a legend and a table, never colour alone.
 */
(function (root) {
  'use strict';
  if (root.RewiInsights) { return; }

  var R = {};

  /* Sequential blue, 5 classes (steps 100, 250, 400, 550, 700). Zero is
     not a class: it is drawn as the empty-state grey. */
  R.SEQUENTIAL = ['#cde2fb', '#86b6ef', '#3987e5', '#1c5cab', '#0d366b'];
  R.PRESENCE = '#eb6834';
  R.CATEGORICAL = ['#2a78d6', '#eb6834', '#1baf7a'];
  R.EMPTY = '#e7eaeb';
  R.BORDER = '#ffffff';
  R.SUPPRESSED = '#adb7bd';

  R.apiBase = function () {
    var el = document.querySelector('[data-rewi-api-base]');
    var base = el ? el.getAttribute('data-rewi-api-base') : '';
    return (base || '').replace(/\/$/, '') + '/api/3/action/';
  };

  /* GET an action; resolves with its "result", rejects with a message. */
  R.action = function (name, params) {
    var query = [];
    Object.keys(params || {}).forEach(function (key) {
      var value = params[key];
      if (value !== undefined && value !== null && value !== '') {
        query.push(encodeURIComponent(key) + '=' + encodeURIComponent(value));
      }
    });
    var url = R.apiBase() + name + (query.length ? '?' + query.join('&') : '');
    return fetch(url, {credentials: 'same-origin',
                       headers: {'Accept': 'application/json'}})
      .then(function (response) {
        return response.json().then(function (body) {
          if (!response.ok || !body.success) {
            var error = (body && body.error) || {};
            throw new Error(error.message || ('HTTP ' + response.status));
          }
          return body.result;
        });
      });
  };

  R.labels = (function () {
    var el = document.getElementById('rewi-insights-labels');
    try { return el ? JSON.parse(el.textContent) : {}; } catch (e) { return {}; }
  }());

  R.label = function (key) {
    if (key === null || key === undefined || key === '') { return R.labels.unknown || 'Not specified'; }
    if (Object.prototype.hasOwnProperty.call(R.labels, key)) { return R.labels[key]; }
    var text = String(key).replace(/_/g, ' ');
    return text.charAt(0).toUpperCase() + text.slice(1);
  };

  R.number = function (value, digits) {
    if (value === null || value === undefined || value === '') { return '—'; }
    var n = Number(value);
    if (!isFinite(n)) { return String(value); }
    return n.toLocaleString('en-US', {maximumFractionDigits: digits || 0});
  };

  R.escape = function (text) {
    return String(text === null || text === undefined ? '' : text)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  };

  /* Quantile-ish class breaks over the positive values (at most 5 classes,
     never more classes than distinct values). */
  R.breaks = function (values) {
    var positive = values.filter(function (v) { return v > 0; })
      .sort(function (a, b) { return a - b; });
    if (!positive.length) { return []; }
    var distinct = positive.filter(function (v, i) { return i === 0 || v !== positive[i - 1]; });
    var classes = Math.min(5, distinct.length);
    var out = [];
    for (var i = 1; i < classes; i++) {
      var b = positive[Math.floor(i * positive.length / classes)];
      if (out.indexOf(b) === -1) { out.push(b); }
    }
    return out;  /* upper bounds of all classes but the last */
  };

  R.colorFor = function (value, breaks) {
    if (!(value > 0)) { return R.EMPTY; }
    var i = 0;
    while (i < breaks.length && value >= breaks[i]) { i++; }
    var ramp = R.SEQUENTIAL;
    /* Spread the used classes over the ramp, keeping the darkest step. */
    var used = breaks.length + 1;
    var index = Math.round(i * (ramp.length - 1) / Math.max(used - 1, 1));
    return ramp[Math.min(index, ramp.length - 1)];
  };

  /* Legend rows: "0" (the empty grey), then one row per class. */
  R.legendHtml = function (title, breaks, digits) {
    var rows = ['<div class="rewi-legend__title">' + R.escape(title) + '</div>',
                R.legendRow(R.EMPTY, '0')];
    var lowers = [0].concat(breaks);
    lowers.forEach(function (lower, i) {
      var upper = i < breaks.length ? breaks[i] : null;
      var text;
      if (upper === null) {
        text = lower > 0 ? '\u2265 ' + R.number(lower, digits) : '> 0';
      } else {
        text = (lower > 0 ? R.number(lower, digits) : '> 0') + ' \u2013 < ' +
          R.number(upper, digits);
      }
      rows.push(R.legendRow(R.colorFor(lower > 0 ? lower : Number.MIN_VALUE, breaks), text));
    });
    return rows.join('');
  };

  R.legendRow = function (color, text, extraClass) {
    return '<div class="rewi-legend__row"><span class="rewi-legend__swatch' +
      (extraClass ? ' ' + extraClass : '') + '" style="background:' + color +
      '"></span>' + R.escape(text) + '</div>';
  };

  /* A Leaflet map on the US with the theme's defaults. */
  R.map = function (el) {
    var images = el.getAttribute('data-leaflet-images');
    if (images && root.L) { root.L.Icon.Default.imagePath = images; }
    var map = root.L.map(el, {zoomSnap: 0.25, scrollWheelZoom: false,
                              attributionControl: true});
    map.fitBounds([[24.4, -125.0], [49.5, -66.9]]);
    map.attributionControl.setPrefix(false);
    map.attributionControl.addAttribution('US Census Bureau cartographic boundaries');
    return map;
  };

  R.setStatus = function (el, text, isError) {
    if (!el) { return; }
    el.textContent = text || '';
    el.hidden = !text;
    el.classList.toggle('rewi-insights-status--error', !!isError);
  };

  root.RewiInsights = R;
}(window));
