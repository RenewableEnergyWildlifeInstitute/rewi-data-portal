/* "Where were the data collected?" (templates/scheming/form_snippets/
 * rewi_study_area.html; docs/developer/study-area-plan.md, task 3).
 *
 * rewi-study-area (on the fieldset)
 *   Upload a file (GeoJSON, KML or KMZ), draw points, lines and areas, or
 *   paste GeoJSON. Every input goes through the rewi_study_area_preview
 *   action, which cleans it on the server (the browser is never trusted)
 *   and returns the cleaned shape, what everyone else will see, the place
 *   names and warnings. The cleaned GeoJSON is what the form posts in
 *   `spatial`; the validator rewi_generalize_spatial cleans it again on
 *   save. Nothing here is needed for the form to work without JavaScript.
 *
 *   For Warehouse package types the area is filled in from the data, so
 *   the fieldset collapses to one line with "Use my own area instead".
 */
this.ckan.module('rewi-study-area', function ($) {
  'use strict';

  var MAX_BYTES = 1000000;
  var UNVALIDATED = 'unvalidated';

  return {
    options: {boundaries: null, counties: null, project: false,
              hasArea: false, tiles: null},

    initialize: function () {
      $.proxyAll(this, /_on/);
      var el = this.el;
      this.form = el.closest('form');
      this.text = el.find('.rewi-study-area__text');
      this.source = el.find('.rewi-study-area__source');
      this.precision = el.find('#field-rewi_location_precision');
      this.preview = el.find('.rewi-study-area__preview');
      this.status = el.find('.rewi-study-area__status');
      this.result = null;
      this.sensitive = false;
      this.parts = [];
      this.current = [];
      this.mode = null;
      this.own = false;
      this.timer = null;

      el.find('.rewi-study-area__tabs').prop('hidden', false);
      el.find('.rewi-study-area__tab').on('click', this._onTab);
      el.find('.rewi-study-area__tabs').on('keydown', this._onTabKey);
      el.find('#rewi-study-area-file').on('change', this._onFile);
      this.text.on('input', this._onPaste);
      this.precision.on('change', this._onPrecision);
      el.find('input[name=rewi-study-area-view]').on('change', this._onView);
      el.find('[data-draw]').on('click', this._onTool);
      el.find('[data-draw-action]').on('click', this._onDrawAction);
      el.find('.rewi-study-area__remove').on('click', this._onRemove);
      el.find('.rewi-study-area__use-data').on('click', this._onUseData);
      el.find('.rewi-study-area__own').on('click', this._onOwn);
      this.form.on('change', '[name=rewi_access_tier]', this._onTier);
      this.form.on('change', '#field-rewi_package_type', this._onType);
      this.form.on('change', '#field-organizations', this._onOrg);
      this.form.on('change', '#field-research_project', this._onProject);
      this.form.on('change', 'input[name=rewi_taxa]', this._onTaxa);
      this.confirm = el.find('.rewi-study-area__confirm');

      this._onOrg();
      this._tierRule(false);
      this._select(this.text.val().trim() ? 'paste' : 'upload');
      this._onType();
      if (this.text.val().trim()) {
        this._request({geometry: this.text.val()});
      }
    },

    // -- layout ---------------------------------------------------------------

    _select: function (tab) {
      this.el.find('.rewi-study-area__tab').each(function () {
        var on = $(this).attr('data-tab') === tab;
        $(this).attr('aria-selected', on ? 'true' : 'false')
          .attr('tabindex', on ? '0' : '-1');
      });
      this.el.find('.rewi-study-area__panel').each(function () {
        $(this).prop('hidden', $(this).attr('data-panel') !== tab);
      });
      this.tab = tab;
      if (tab === 'draw') {
        this.preview.prop('hidden', false);
        this._map();
      } else {
        this._stopDrawing();
        this.preview.prop('hidden', !this.result);
      }
      if (this.map) { this.map.invalidateSize(); }
    },

    _onTab: function (event) {
      this._select($(event.currentTarget).attr('data-tab'));
    },

    _onTabKey: function (event) {
      var tabs = this.el.find('.rewi-study-area__tab');
      var index = tabs.index(event.target);
      if (index < 0) { return; }
      var step = {ArrowRight: 1, ArrowLeft: -1}[event.key];
      if (!step) { return; }
      event.preventDefault();
      var next = tabs.eq((index + step + tabs.length) % tabs.length);
      next.trigger('focus');
      this._select(next.attr('data-tab'));
    },

    _onOrg: function () {
      var name = $.trim(this.form.find('#field-organizations option:selected')
                        .text());
      this.el.find('.rewi-study-area__org-label').text(name ?
        this._('What {org} sees').replace('{org}', name) :
        this._('What your organization sees'));
    },

    /* Warehouse types fill the area from their data. */
    _onType: function () {
      if (this.options.project === true || this.options.project === 'true') {
        return;
      }
      var type = this.form.find('#field-rewi_package_type').val();
      var warehouse = !!type && type !== UNVALIDATED;
      var hasArea = !!this.text.val().trim();
      var source = this.source.val();
      var collapsed = warehouse && !this.own && (!hasArea || source === 'data');
      // Only the ways of giving an area collapse: the preview of the
      // data's area and the precision choice stay available.
      this.el.find('.rewi-study-area__from-data').prop('hidden', !collapsed);
      this.el.find('.rewi-study-area__from-data-pending').prop('hidden', hasArea);
      this.el.find('.rewi-study-area__from-data-done').prop('hidden', !hasArea);
      this.el.find('.rewi-study-area__inputs').prop('hidden', collapsed);
      this.el.find('.rewi-study-area__use-data').prop('hidden',
        !(warehouse && hasArea && source !== 'data'));
      this.warehouse = warehouse;
    },

    _onOwn: function () {
      this.own = true;
      this._onType();
      if (this.map) { this.map.invalidateSize(); }
    },

    // -- tier and precision ---------------------------------------------------

    _tier: function () {
      var field = this.form.find('[name=rewi_access_tier]');
      if (field.is(':radio')) { return field.filter(':checked').val(); }
      return field.val();
    },

    _tierRule: function (announce) {
      var exact = this.precision.find('option[value=exact]');
      if (!exact.length) { return false; }
      var tier = this._tier();
      var allowed = (!tier || tier === 'public') && !this.sensitive;
      exact.prop('disabled', !allowed);
      if (!allowed && this.precision.val() === 'exact') {
        this.precision.val('county');
        if (announce) {
          this._status(this._('An exact shape is only for public datasets; ' +
            'others will now see the county level.'));
        }
        return true;
      }
      return false;
    },

    _onTier: function () {
      if (this._tierRule(true) || this.result) { this._refresh(); }
    },

    /* Taxa on REWI's sensitive-taxa list make exact unavailable; the
       preview says which (result.sensitive_taxa), and the server refuses
       exact on save too. */
    _taxa: function () {
      return this.form.find('input[name=rewi_taxa]').map(function () {
        return $.trim($(this).val());
      }).get().filter(function (value) { return value; });
    },

    _onTaxa: function () {
      if (this.result) { this._refresh(); }
    },

    _onPrecision: function () {
      if (this.precision.val() !== 'exact') { this._confirm(false); }
      this._refresh();
    },

    _onProject: function () {
      if (this.precision.val() === 'exact') { this._refresh(); }
    },

    /* The "I understand" box for an exact shape in a project that has
       datasets which are not public; the server insists on it too. */
    _confirm: function (needed) {
      this.confirm.prop('hidden', !needed);
      if (!needed) { this.confirm.find('input').prop('checked', false); }
    },

    _refresh: function () {
      if (this.text.val().trim()) {
        this._request({geometry: this.text.val()}, true);
      }
    },

    // -- inputs ---------------------------------------------------------------

    _onFile: function (event) {
      var file = event.target.files && event.target.files[0];
      if (!file) { return; }
      if (file.size > MAX_BYTES) {
        this._status(this._('This file is over 1 MB. Upload just the outline ' +
          'of your study area, not every site or track.'), true);
        return;
      }
      var name = file.name.toLowerCase();
      var format = /\.kmz$/.test(name) ? 'kmz' :
        (/\.kml$/.test(name) ? 'kml' : 'geojson');
      var reader = new FileReader();
      var self = this;
      reader.onerror = function () {
        self._status(self._('The file could not be read.'), true);
      };
      if (format === 'kmz') {
        reader.onload = function () {
          var bytes = new Uint8Array(reader.result);
          var binary = '';
          for (var i = 0; i < bytes.length; i += 0x8000) {
            binary += String.fromCharCode.apply(null, bytes.subarray(i, i + 0x8000));
          }
          self._request({file: window.btoa(binary), format: 'kmz'}, false,
                        'upload');
        };
        reader.readAsArrayBuffer(file);
      } else {
        reader.onload = function () {
          self._request({geometry: reader.result, format: format}, false,
                        'upload');
        };
        reader.readAsText(file);
      }
    },

    _onPaste: function () {
      var self = this;
      window.clearTimeout(this.timer);
      this.timer = window.setTimeout(function () {
        var text = self.text.val().trim();
        if (!text) { self._clear(); return; }
        self._request({geometry: text}, true, 'upload');
      }, 700);
    },

    _onRemove: function () {
      this._clear();
      this.source.val('');
      this._status(this._('The study area will be removed when you save.'));
    },

    _onUseData: function () {
      this._clear();
      this.source.val('data');
      this.own = false;
      this._onType();
    },

    _clear: function () {
      this.text.val('');
      this.result = null;
      this.sensitive = false;
      this.parts = [];
      this._stopDrawing();
      this._draw();
      this.preview.prop('hidden', this.tab !== 'draw');
      this.el.find('.rewi-study-area__summary').text('');
      this.el.find('.rewi-study-area__warnings').empty();
      this.el.find('.rewi-study-area__actions').prop('hidden', true);
      this._onType();
    },

    // -- drawing --------------------------------------------------------------

    _onTool: function (event) {
      var kind = $(event.currentTarget).attr('data-draw');
      this._finishPart(true);
      this.mode = kind;
      this.current = [];
      this.el.find('[data-draw]').each(function () {
        $(this).attr('aria-pressed', $(this).attr('data-draw') === kind ?
                     'true' : 'false');
      });
      this.el.find('.rewi-study-area__draw-help').text(
        kind === 'Point' ? this._('Click on the map to place each point.') :
        kind === 'LineString' ? this._('Click along the line, then Finish shape.') :
        this._('Click each corner of the area, then Finish shape.'));
      this._map();
      this.map.getContainer().style.cursor = 'crosshair';
      this._buttons();
    },

    _onMapClick: function (event) {
      if (!this.mode) { return; }
      var point = [Math.round(event.latlng.lng * 1e6) / 1e6,
                   Math.round(event.latlng.lat * 1e6) / 1e6];
      if (this.mode === 'Point') {
        this.parts.push({type: 'Point', coordinates: point});
        this._drawn();
        return;
      }
      this.current.push(point);
      this._draw();
      this._buttons();
    },

    _onDrawAction: function (event) {
      var action = $(event.currentTarget).attr('data-draw-action');
      if (action === 'undo') {
        this.current.pop();
        this._draw();
      } else if (action === 'finish') {
        this._finishPart(false);
      } else if (action === 'clear') {
        this.parts = [];
        this.current = [];
        this._clear();
      }
      this._buttons();
    },

    _finishPart: function (quiet) {
      var pts = this.current;
      if (this.mode === 'LineString' && pts.length >= 2) {
        this.parts.push({type: 'LineString', coordinates: pts.slice()});
      } else if (this.mode === 'Polygon' && pts.length >= 3) {
        this.parts.push({type: 'Polygon',
                         coordinates: [pts.concat([pts[0]])]});
      } else if (pts.length && !quiet) {
        this._status(this.mode === 'Polygon' ?
          this._('An area needs at least three corners.') :
          this._('A line needs at least two points.'), true);
        return;
      }
      this.current = [];
      if (this.parts.length) { this._drawn(); }
    },

    _drawn: function () {
      var geometry = this.parts.length === 1 ? this.parts[0] :
        {type: 'GeometryCollection', geometries: this.parts.slice()};
      this.text.val(JSON.stringify(geometry));
      this._request({geometry: this.text.val()}, true, 'drawn');
      this._draw();
    },

    _stopDrawing: function () {
      this.mode = null;
      this.current = [];
      if (this.map) { this.map.getContainer().style.cursor = ''; }
      this.el.find('[data-draw]').attr('aria-pressed', 'false');
      this._buttons();
    },

    _buttons: function () {
      var open = this.mode && this.mode !== 'Point' && this.current.length;
      this.el.find('[data-draw-action=undo]').prop('disabled', !open);
      this.el.find('[data-draw-action=finish]').prop('disabled', !open);
    },

    _draw: function () {
      if (!this.map) { return; }
      if (this.sketch) { this.map.removeLayer(this.sketch); }
      var pts = this.current.map(function (p) { return [p[1], p[0]]; });
      var style = window.RewiMap.style('drawing');
      var layers = pts.map(function (p) {
        return L.circleMarker(p, {radius: 4, color: style.color, weight: 2});
      });
      if (pts.length > 1) {
        layers.push(L.polyline(pts, style));
      }
      this.sketch = L.layerGroup(layers).addTo(this.map);
    },

    // -- preview --------------------------------------------------------------

    _map: function () {
      if (this.map || typeof L === 'undefined' || !window.RewiMap) {
        return this.map;
      }
      var el = this.el.find('.rewi-study-area__map')[0];
      this.map = window.RewiMap.create(el, {
        boundaries: this.options.boundaries,
        counties: this.options.counties,
        tiles: this.options.tiles,
        text: {street: this._('Street map'), outlines: this._('Outlines only')}
      });
      this.map.on('click', this._onMapClick);
      window.RewiMap.legend(this.map, [
        {kind: 'exact', text: this._('Exact shape (your organization)')},
        {kind: 'generalised', text: this._('What everyone else sees')}
      ]);
      return this.map;
    },

    _onView: function () { this._show(); },

    _show: function () {
      var map = this._map();
      if (!map || !this.result) { return; }
      if (this.shown) { map.removeLayer(this.shown); }
      var view = this.el.find('input[name=rewi-study-area-view]:checked').val();
      var exact = window.RewiMap.layer(this.result.exact, 'exact');
      var shown = view === 'public' ?
        window.RewiMap.layer(this.result.public, 'generalised') : exact;
      this.shown = L.layerGroup([shown]).addTo(map);
      window.RewiMap.fit(map, [shown], 9);
    },

    _request: function (data, keepTab, source) {
      var self = this;
      data.precision = this.precision.val();
      data.tier = this._tier();
      var project = this.form.find('#field-research_project').val();
      if (project) { data.project = project; }
      var taxa = this._taxa();
      if (taxa.length) { data.taxa = taxa; }
      this._status(this._('Checking the study area…'));
      this.sandbox.client.call('POST', 'rewi_study_area_preview', data,
        function (response) {
          self._status('');
          self.result = response.result;
          self.sensitive = (response.result.sensitive_taxa || []).length > 0;
          self._tierRule(false);
          self.text.val(JSON.stringify(response.result.exact));
          if (source) { self.source.val(source); }
          if (response.result.precision !== self.precision.val()) {
            self.precision.val(response.result.precision);
          }
          self.preview.prop('hidden', false);
          self.el.find('.rewi-study-area__actions').prop('hidden', false);
          self._summary(response.result);
          self._confirm(!!response.result.needs_confirmation);
          self._show();
          self._onType();
        },
        function (xhr) {
          var body = xhr.responseJSON || {};
          var error = body.error || {};
          var message = (error.geometry && error.geometry[0]) ||
            error.message || self._('The study area could not be checked.');
          self._status(message, true);
        });
    },

    _summary: function (result) {
      var text = {
        county: this._('Everyone else sees: a box around {places}.'),
        state: this._('Everyone else sees: a box around {places}.'),
        exact: this._('Everyone sees this exact shape ({places}).')
      }[result.precision] || '';
      this.el.find('.rewi-study-area__summary').text(
        result.places ? text.replace('{places}', result.places) :
        this._('Everyone else sees a box around this area.'));
      var list = this.el.find('.rewi-study-area__warnings').empty();
      var self = this;
      var messages = {
        simplified: this._('We simplified your outline to 5,000 points. ' +
          'Your organization sees this simplified shape.'),
        outside_north_america: this._('This area is outside North America. ' +
          'Latitude and longitude may be swapped.'),
        exact_is_public: this._('Everyone will see this exact shape. Do not ' +
          'choose it for sensitive species, nest or roost sites, or ' +
          'confidential facilities.'),
        exact_restricted_project: this._('This research project also has ' +
          'datasets that are not public. An exact shape here could reveal ' +
          'where their sites are: choose county or state, or confirm below.'),
        several_states: this._('Others see one box per state the area ' +
          'covers.'),
        exact_sensitive_taxon: this._('An exact shape is not available: ' +
          'this dataset names {taxa}, on REWI\'s list of sensitive taxa. ' +
          'Others will see the county level, or choose State.')
      };
      if (this.sensitive && (result.warnings || []).indexOf(
          'exact_sensitive_taxon') < 0) {
        $('<li class="rewi-study-area__sensitive">').text(this._(
          'Exact shape is not available for this dataset: it names {taxa}, ' +
          'on REWI\'s list of sensitive taxa.').replace(
          '{taxa}', result.sensitive_taxa.join(', '))).appendTo(list);
      }
      (result.warnings || []).forEach(function (code) {
        if (!messages[code]) { return; }
        var item = $('<li>').text(messages[code].replace(
          '{taxa}', (result.sensitive_taxa || []).join(', '))).appendTo(list);
        if (code === 'exact_is_public' || code === 'exact_restricted_project' ||
            code === 'exact_sensitive_taxon') {
          item.addClass('rewi-study-area__warn');
        }
        if (code === 'outside_north_america') {
          $('<button type="button" class="btn btn-link">')
            .text(self._('Swap and retry'))
            .on('click', self._onSwap).appendTo(item);
        }
      });
    },

    _onSwap: function () {
      if (!this.result) { return; }
      var swap = function (value) {
        if (typeof value[0] === 'number') { return [value[1], value[0]]; }
        return value.map(swap);
      };
      var flip = function (geometry) {
        if (geometry.type === 'GeometryCollection') {
          return {type: geometry.type,
                  geometries: geometry.geometries.map(flip)};
        }
        return {type: geometry.type, coordinates: swap(geometry.coordinates)};
      };
      this._request({geometry: JSON.stringify(flip(this.result.exact))}, true,
                    this.source.val() || 'upload');
    },

    _status: function (text, isError) {
      this.status.text(text || '').prop('hidden', !text)
        .toggleClass('rewi-study-area__status--error', !!isError);
    }
  };
});
