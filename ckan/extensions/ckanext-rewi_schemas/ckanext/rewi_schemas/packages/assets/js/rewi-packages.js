/* REWI data-package type form behaviour (architecture.md section 4.5).
 *
 * rewi-package-type   (dataset form, on the "Data package type" select)
 *   Shows the "I understand these files will not be validated" checkbox only
 *   while "Other data - not a data package" is selected. The server-side
 *   validator rewi_unvalidated_ack_required stays authoritative; this only
 *   keeps the form uncluttered.
 *
 * rewi-access-tier    (dataset form, on the "Access & license" select)
 *   "Contribute to the Evidence Warehouse" (client decision 2026-12-14) is
 *   shown for every tier. It is ticked and locked while Public is selected,
 *   and for facility registers, which are always contributed. Leaving
 *   Public unticks it, so the owner chooses again for the new tier.
 *   The consent statement that follows it (rewi_contribution_consent.html)
 *   is shown as text while contribution is forced, and as the required
 *   consent checkbox while the owner's own tick is on.
 *   rewi_aggregate_default stays authoritative.
 *
 * rewi-template-filter (resource form, on the "Role in the data package" select)
 *   1. Removes roles that belong to another package type than the dataset's
 *      (the server already filters when it knows the dataset; this covers
 *      forms rendered without one).
 *   2. When a file is chosen (or a URL entered) and no role is selected
 *      yet, pre-selects the one role the file name names, e.g.
 *      "Observations.csv" or "observations_2025.csv" -> observations, and
 *      says so in the select's live status line. A role the uploader chose
 *      is never replaced; a role this module set is replaced when another
 *      file is chosen. stem() and matchRole() mirror file_stem() and
 *      role_for_filename() in registry.py, which are the tested reference
 *      (tests/packages/test_registry.py); keep them in step.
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

this.ckan.module('rewi-access-tier', function ($) {
  'use strict';
  return {
    initialize: function () {
      $.proxyAll(this, /_on/);
      this.form = this.el.closest('form');
      this.packageType = this.form.find('[name=rewi_package_type]');
      this.previousTier = null;
      this.el.on('change', this._onChange);
      this.packageType.on('change', this._onChange);
      this.form.find('[data-rewi-contribution] input[type=checkbox]')
        .on('change', this._onChange);
      this._onChange();
    },

    _onChange: function () {
      var tier = this.el.val();
      var type = this.packageType.val();
      var previous = this.previousTier;
      var consent = this.form.find('[data-rewi-contribution-consent]');
      this.previousTier = tier;
      this.form.find('[data-rewi-contribution]').each(function () {
        var wrapper = $(this);
        var box = wrapper.find('input[type=checkbox]');
        var forcedTier = wrapper.attr('data-rewi-forced-for-tier');
        var forced = forcedTier === tier ||
          (!!type && wrapper.attr('data-rewi-forced-for-type') === type);
        if (forced) {
          box.prop('checked', true);
        } else if (previous === forcedTier && previous !== tier) {
          box.prop('checked', false);
        }
        /* A disabled box is not posted; the server forces the value. */
        box.prop('disabled', forced);
        consent.find('[data-rewi-consent-forced]').prop('hidden', !forced);
        consent.find('[data-rewi-consent-ask]')
          .prop('hidden', forced || !box.prop('checked'));
      });
    }
  };
});

this.ckan.module('rewi-template-filter', function ($) {
  'use strict';

  /* Mirrors registry._name_key: lower case, runs of space/./-/_ as one "_". */
  function nameKey(text) {
    return String(text || '').toLowerCase().replace(/[\s._-]+/g, '_')
      .replace(/^_+|_+$/g, '');
  }

  /* Mirrors registry.file_stem:
     "C:\\x\\Camtrap Observations (2).CSV" -> "camtrap_observations". */
  function stem(filename) {
    var base = String(filename || '').split('#')[0].split('?')[0];
    base = base.split(/[\\/]/).pop();
    base = base.replace(/(.)\.[^.]*$/, '$1').replace(/\s*\(\d+\)$/, '');
    return nameKey(base);
  }

  /* Mirrors registry.role_for_filename: the whole name, else the one role
     found as whole words (dropping roles found only inside a longer match);
     null when there is none or more than one. */
  function matchRole(name, roles) {
    if (!name) {
      return null;
    }
    var byKey = {};
    $.each(roles, function (_i, role) {
      var key = nameKey(role);
      if (key && !byKey.hasOwnProperty(key)) {
        byKey[key] = role;
      }
    });
    if (byKey.hasOwnProperty(name)) {
      return byKey[name];
    }
    var padded = '_' + name + '_';
    var found = $.grep(Object.keys(byKey), function (key) {
      return padded.indexOf('_' + key + '_') !== -1;
    });
    found = $.grep(found, function (key) {
      return !found.some(function (other) {
        return other !== key &&
          ('_' + other + '_').indexOf('_' + key + '_') !== -1;
      });
    });
    return found.length === 1 ? byKey[found[0]] : null;
  }

  return {
    options: {
      packageType: '',
      autoMessage: 'Role set from the file name.'
    },

    initialize: function () {
      $.proxyAll(this, /_on/);
      this._filter();
      this.form = this.el.closest('form');
      this.status = $('#' + this.el.attr('id') + '-auto');
      this.autoValue = null;
      this.form.on('change', '#field-resource-upload, #field-resource-url',
                   this._onFile);
      this.el.on('change', this._onSelect);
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

    /* The uploader picked a role themselves: it is theirs from now on. */
    _onSelect: function () {
      if (this.settingRole) {
        return;
      }
      this.autoValue = null;
      this.status.text('');
    },

    _onFile: function (event) {
      var current = this.el.val();
      if (current && current !== this.autoValue) {
        return;
      }
      var target = event.target;
      var name = stem(target.files && target.files.length ?
                      target.files[0].name : target.value);
      var byRole = {};
      this.el.find('option').each(function () {
        var role = $(this).attr('data-role');
        if (role && !byRole.hasOwnProperty(role)) {
          byRole[role] = this.value;
        }
      });
      var role = matchRole(name, Object.keys(byRole));
      var value = role ? byRole[role] : '';
      if (value === current) {
        return;
      }
      this.settingRole = true;
      this.el.val(value).trigger('change');
      this.settingRole = false;
      this.autoValue = value || null;
      this.status.text(value ? this.options.autoMessage : '');
    }
  };
});
