/* Facility-code suggestions on project and paper forms (architecture.md
 * section 7.2).
 *
 * rewi-facility-codes (on the wrapper of scheming's multiple_text inputs)
 *   As the user types in any of the field's inputs, asks warehouse's
 *   rewi_facility_autocomplete action for matching facilities and offers
 *   their codes through one shared <datalist>. Inputs added later with
 *   scheming's "Add" button are covered too, because the handlers are
 *   delegated from the wrapper rather than bound to each input.
 *
 *   The action belongs to the warehouse component, so its result is read
 *   leniently: a list, or an object holding ``results`` or ``facilities``,
 *   of items with ``facility_code`` (or ``code``) and optional ``name`` and
 *   ``state``. If the action is missing (404) or refuses (400/403), the
 *   module stops asking and the inputs stay plain text boxes.
 *
 * Options (data-module-*):
 *   field     the field name shared by the inputs (rewi_facilities)
 *   api_url   URL of /api/3/action/rewi_facility_autocomplete
 *   min_chars characters typed before asking (default 2)
 *   limit     suggestions per request (default 10)
 */
this.ckan.module('rewi-facility-codes', function ($) {
  'use strict';

  var DELAY_MS = 250;

  function itemsOf(result) {
    if ($.isArray(result)) { return result; }
    if (result && $.isArray(result.results)) { return result.results; }
    if (result && $.isArray(result.facilities)) { return result.facilities; }
    return [];
  }

  return {
    options: {
      field: 'rewi_facilities',
      api_url: null,
      min_chars: 2,
      limit: 10
    },

    initialize: function () {
      $.proxyAll(this, /_on/);
      if (!this.options.api_url) { return; }
      this.disabled = false;
      this.timer = null;
      this.request = null;
      this.listId = 'rewi-facility-codes-' + this.options.field;
      this.list = $('#' + this.listId);
      if (!this.list.length) {
        this.list = $('<datalist>').attr('id', this.listId)
          .appendTo(this.el);
      }
      this.selector = 'input[name="' + this.options.field + '"]';
      this.el.on('focusin', this.selector, this._onFocus);
      this.el.on('input', this.selector, this._onInput);
    },

    _onFocus: function (event) {
      $(event.target).attr({list: this.listId, autocomplete: 'off'});
    },

    _onInput: function (event) {
      if (this.disabled) { return; }
      var text = $.trim($(event.target).val() || '');
      window.clearTimeout(this.timer);
      if (text.length < this.options.min_chars) { return; }
      this.timer = window.setTimeout(function () {
        this._lookup(text);
      }.bind(this), DELAY_MS);
    },

    _lookup: function (text) {
      if (this.request) { this.request.abort(); }
      this.request = $.ajax({
        url: this.options.api_url,
        data: {q: text, limit: this.options.limit},
        dataType: 'json'
      }).done(this._onResult).fail(this._onFail);
    },

    _onFail: function (xhr) {
      // Aborted requests (status 0, superseded by newer typing) and server
      // errors are passing; a 4xx means the action is absent or refuses.
      if (xhr && xhr.status >= 400 && xhr.status < 500) {
        this.disabled = true;
      }
    },

    _onResult: function (body) {
      var list = this.list.empty();
      $.each(itemsOf(body && body.result), function (_i, item) {
        if (!item) { return; }
        var code = item.facility_code || item.code;
        if (!code) { return; }
        var label = [item.name, item.state]
          .filter(function (part) { return part; }).join(', ');
        $('<option>').attr('value', code).attr('label', label || code)
          .text(label || code).appendTo(list);
      });
    }
  };
});
