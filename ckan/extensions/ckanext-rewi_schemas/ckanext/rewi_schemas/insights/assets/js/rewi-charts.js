/*
 * Vega-Lite charts of /insights and the organization dashboard.
 *
 * The page renders each chart's data server-side as JSON next to an empty
 * container:
 *
 *   <div data-rewi-chart="bar" data-title="Datasets by access tier"></div>
 *   <script type="application/json">[{"label": "Public", "value": 12}]</script>
 *
 * Forms (dataviz method): a ranked horizontal bar in one hue for counts by
 * category ("bar"); stacked monthly columns for a count split by up to three
 * series in fixed categorical order ("monthly"). Each chart has hover
 * tooltips (vega-embed's default handler) and the same numbers in a table on
 * the page, so colour is never the only channel.
 */
(function (R) {
  'use strict';
  if (!window.vegaEmbed) { return; }

  var FONT = getComputedStyle(document.body).fontFamily || 'Barlow, sans-serif';
  var CONFIG = {
    font: FONT,
    background: null,
    view: {stroke: null},
    axis: {labelColor: '#5c6f7c', titleColor: '#5c6f7c', gridColor: '#e7eaeb',
           domainColor: '#adb7bd', tickColor: '#adb7bd', labelFontSize: 12,
           titleFontSize: 12, titleFontWeight: 'normal'},
    legend: {labelColor: '#33394c', titleColor: '#5c6f7c', labelFontSize: 12,
             orient: 'top', title: null, symbolType: 'square'},
    bar: {cornerRadiusEnd: 4}
  };

  function data(el) {
    var script = el.nextElementSibling;
    if (!script || script.type !== 'application/json') { return []; }
    try { return JSON.parse(script.textContent) || []; } catch (e) { return []; }
  }

  /* Whole-number ticks only: at most one tick per unit of the largest
     value (counts of 3 get ticks 0..3, not 0, 0.5, 1 ... printed as 0 0 1). */
  function tickCount(max) {
    return Math.max(1, Math.min(5, Math.ceil(max || 0)));
  }

  function barSpec(values, title) {
    var max = Math.max.apply(null, values.map(function (v) { return Number(v.value) || 0; }));
    return {
      $schema: 'https://vega.github.io/schema/vega-lite/v5.json',
      description: title,
      width: 'container',
      height: {step: 26},
      autosize: {type: 'fit-x', contains: 'padding'},
      data: {values: values},
      mark: {type: 'bar', color: R.CATEGORICAL[0], height: {band: 0.7}},
      encoding: {
        y: {field: 'label', type: 'nominal', sort: '-x', title: null,
            axis: {labelLimit: 220, ticks: false, domain: false}},
        x: {field: 'value', type: 'quantitative', title: null,
            axis: {tickCount: tickCount(max), format: ',d'}},
        tooltip: [{field: 'label', title: title},
                  {field: 'value', title: 'Count', format: ','}]
      },
      config: CONFIG
    };
  }

  function monthlySpec(values, title, series) {
    var totals = {};
    values.forEach(function (v) { totals[v.month] = (totals[v.month] || 0) + (Number(v.n) || 0); });
    var max = Math.max.apply(null, Object.keys(totals).map(function (k) { return totals[k]; }).concat([0]));
    return {
      $schema: 'https://vega.github.io/schema/vega-lite/v5.json',
      description: title,
      width: 'container',
      height: 220,
      autosize: {type: 'fit-x', contains: 'padding'},
      data: {values: values},
      mark: {type: 'bar', stroke: '#ffffff', strokeWidth: 2},
      encoding: {
        x: {field: 'month', type: 'ordinal', title: null,
            axis: {labelAngle: 0, labelOverlap: 'greedy'}},
        y: {field: 'n', type: 'quantitative', aggregate: 'sum', title: null,
            axis: {tickCount: tickCount(max), format: ',d'}},
        color: {field: 'series', type: 'nominal',
                scale: {domain: series, range: R.CATEGORICAL.slice(0, Math.max(series.length, 1))}},
        order: {field: 'order', type: 'quantitative'},
        tooltip: [{field: 'month', title: 'Month'}, {field: 'series', title: 'Series'},
                  {field: 'n', title: 'Count', aggregate: 'sum', format: ','}]
      },
      config: CONFIG
    };
  }

  document.querySelectorAll('[data-rewi-chart]').forEach(function (el) {
    var values = data(el);
    var title = el.getAttribute('data-title') || '';
    if (!values.length) { return; }
    var spec;
    if (el.getAttribute('data-rewi-chart') === 'monthly') {
      /* Series in fixed order (data-series), at most three: the validated
         categorical slots; anything else folds into the last. */
      var series = JSON.parse(el.getAttribute('data-series') || '[]').slice(0, 3);
      values.forEach(function (v) {
        if (series.indexOf(v.series) === -1) { v.series = series[series.length - 1] || v.series; }
        v.order = series.indexOf(v.series);
      });
      spec = monthlySpec(values, title, series);
    } else {
      spec = barSpec(values, title);
    }
    window.vegaEmbed(el, spec, {actions: false, renderer: 'svg'}).catch(function (error) {
      el.textContent = '';
      if (window.console) { window.console.warn('rewi chart failed', error); }
    });
  });
}(window.RewiInsights));
