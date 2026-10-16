/* "Fill in from DOI" on the paper form (architecture.md section 7.2).
 *
 * rewi-doi-prefill (on the wrapper of the DOI input)
 *   Calls the rewi_paper_from_doi action, which asks Crossref, and copies
 *   what it returns into the form. Only empty fields are filled, so nothing
 *   the user typed is overwritten; authors are filled only when no author
 *   name has been entered yet. When the portal already holds a paper with
 *   this DOI, the status line links to it instead of filling the form.
 *
 * Options (data-module-*):
 *   api_url     URL of /api/3/action/rewi_paper_from_doi
 *   paper_base  URL prefix of paper pages (/paper/), honouring root_path
 */
this.ckan.module('rewi-doi-prefill', function ($) {
  'use strict';

  var SIMPLE_FIELDS = ['title', 'journal', 'year', 'volume', 'pages',
                       'notes', 'url'];

  return {
    options: {
      api_url: null,
      paper_base: '/paper/'
    },

    initialize: function () {
      $.proxyAll(this, /_on/);
      this.form = this.el.closest('form');
      this.input = this.el.find('input[name="doi"]');
      this.button = this.el.find('[data-rewi-doi-fill]');
      this.status = this.el.find('[data-rewi-doi-status]');
      this.button.on('click', this._onClick);
      this.input.on('keydown', this._onKeydown);
    },

    _onKeydown: function (event) {
      // Enter in the DOI box looks up the DOI instead of submitting a
      // half-filled form.
      if (event.key === 'Enter') {
        event.preventDefault();
        this._onClick(event);
      }
    },

    _say: function (text, kind) {
      this.status.removeClass('text-danger text-success text-muted')
        .addClass(kind === 'error' ? 'text-danger'
                  : kind === 'ok' ? 'text-success' : 'text-muted')
        .text(text);
    },

    _onClick: function (event) {
      event.preventDefault();
      var doi = $.trim(this.input.val());
      if (!doi) {
        this._say(this._('Enter a DOI first.'), 'error');
        this.input.focus();
        return;
      }
      this.button.prop('disabled', true);
      this._say(this._('Asking Crossref...'), 'info');
      $.ajax({
        url: this.options.api_url,
        data: {doi: doi},
        dataType: 'json'
      }).done(this._onResult).fail(this._onFail).always(this._onDone);
    },

    _onDone: function () {
      this.button.prop('disabled', false);
    },

    _onFail: function (xhr) {
      var body = xhr.responseJSON || {};
      var error = body.error || {};
      var message = error.message ||
        (error.doi && error.doi.join(' ')) ||
        this._('The lookup failed. Fill the fields in by hand.');
      this._say(message, 'error');
    },

    _field: function (name) {
      return this.form.find('[name="' + name + '"]');
    },

    _fillIfEmpty: function (name, value) {
      var field = this._field(name);
      if (!field.length || value === undefined || value === null ||
          value === '' || $.trim(field.val() || '')) {
        return false;
      }
      field.val(value).trigger('change').trigger('input');
      return true;
    },

    _fillAuthors: function (authors) {
      var form = this.form;
      if (!authors || !authors.length) { return false; }
      var named = form.find('input[name^="authors-"][name$="-name"]')
        .filter(function () { return $.trim($(this).val()); });
      if (named.length) { return false; }
      var add = form.find('a[name="authors-repeating-add"]');
      var groups = function () {
        return form.find('.scheming-subfield-group[data-field="authors"]')
          .filter(function () {
            return $(this).find('input[name$="-name"]').length > 0;
          });
      };
      var guard = authors.length + 1;
      while (groups().length < authors.length && add.length && guard--) {
        add.trigger('click');
      }
      groups().each(function (index) {
        var author = authors[index];
        if (!author) { return; }
        var group = $(this);
        group.find('input[name$="-name"]').val(author.name || '');
        group.find('input[name$="-orcid"]').val(author.orcid || '');
        group.find('input[name$="-affiliation"]')
          .val(author.affiliation || '');
      });
      return true;
    },

    _onResult: function (body) {
      var paper = (body && body.result) || {};
      if (paper.existing) {
        var link = $('<a>').attr('href', this.options.paper_base +
          encodeURIComponent(paper.existing.name)).text(paper.existing.title);
        this.status.removeClass('text-muted text-success')
          .addClass('text-danger').empty()
          .append(document.createTextNode(
            this._('This DOI is already in the portal: ')))
          .append(link);
        return;
      }
      var filled = 0;
      var self = this;
      this.input.val(paper.doi || this.input.val());
      $.each(SIMPLE_FIELDS, function (_i, name) {
        if (self._fillIfEmpty(name, paper[name])) { filled += 1; }
      });
      if (paper.license_id &&
          this._field('license_id').find('option[value="' +
            paper.license_id + '"]').length &&
          !this._field('license_id').val()) {
        this._field('license_id').val(paper.license_id).trigger('change');
        filled += 1;
      }
      if (paper.open_access) {
        var box = this._field('open_access');
        if (box.length && !box.prop('checked')) {
          box.prop('checked', true);
          filled += 1;
        }
      }
      if (this._fillAuthors(paper.authors)) { filled += 1; }
      this._say(filled ? this._('Filled in from Crossref. Check the fields ' +
                                'before saving.')
                       : this._('Crossref had nothing to add.'), 'ok');
    }
  };
});
