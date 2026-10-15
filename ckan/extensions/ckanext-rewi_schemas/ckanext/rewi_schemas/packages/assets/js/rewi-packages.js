/* REWI data-package type form behaviour (architecture.md section 4.5).
 *
 * rewi-package-type   (dataset form, on the "Data package type" select)
 *   Shows the "I understand these files will not be validated" checkbox only
 *   while "Other data - not a data package" is selected. The server-side
 *   validator rewi_unvalidated_ack_required stays authoritative; this only
 *   keeps the form uncluttered.
 *
 * rewi-template-filter (resource form, on the "Role in the data package" select)
 *   1. Removes roles that belong to another package type than the dataset's
 *      (the server already filters when it knows the dataset; this covers
 *      forms rendered without one).
 *   2. When a file is chosen and no role is selected yet, pre-selects the
 *      role whose name matches the file name, e.g. "observations.csv" ->
 *      observations. The uploader can still change it.
 */
this.ckan.module('rewi-package-type', function ($) {
  'use strict';
  return {
    initialize: function () {
      $.proxyAll(this, /_on/);
      this.form = this.el.closest('form');
      this.el.on('change', this._onChange);
      this._onChange();
    },

    _onChange: function () {
      var type = this.el.val();
      this.form.find('[data-rewi-show-for-type]').each(function () {
        var wrapper = $(this);
        var show = wrapper.attr('data-rewi-show-for-type') === type;
        wrapper.toggle(show);
        if (!show) {
          wrapper.find('input[type=checkbox]').prop('checked', false);
        }
      });
    }
  };
});

this.ckan.module('rewi-template-filter', function ($) {
  'use strict';

  /* "Camtrap_Observations (2).CSV" -> "camtrap_observations" */
  function stem(filename) {
    var base = String(filename || '').split(/[\\/]/).pop();
    base = base.replace(/\.[^.]*$/, '').replace(/\s*\(\d+\)$/, '');
    return base.toLowerCase().replace(/[\s-]+/g, '_');
  }

  function roleOf(value) {
    var parts = String(value || '').split('/');
    return parts.length === 2 ? parts[1].toLowerCase().replace(/-/g, '_') : '';
  }

  return {
    options: {
      packageType: ''
    },

    initialize: function () {
      $.proxyAll(this, /_on/);
      this._filter();
      this.form = this.el.closest('form');
      this.form.on('change', '#field-resource-upload, #field-resource-url',
                   this._onFile);
    },

    _filter: function () {
      var type = this.options.packageType;
      if (!type) {
        return;
      }
      this.el.find('option').each(function () {
        var optionType = $(this).attr('data-package-type');
        if (optionType && optionType !== type && !this.selected) {
          $(this).remove();
        }
      });
    },

    _onFile: function (event) {
      if (this.el.val()) {
        return;
      }
      var name = stem(event.target.files && event.target.files.length ?
                      event.target.files[0].name : event.target.value);
      if (!name) {
        return;
      }
      var match = null;
      this.el.find('option').each(function () {
        var role = roleOf(this.value);
        if (role && (name === role || name.slice(-role.length - 1) === '_' + role)) {
          match = this.value;
          return false;
        }
      });
      if (match) {
        this.el.val(match).trigger('change');
      }
    }
  };
});
