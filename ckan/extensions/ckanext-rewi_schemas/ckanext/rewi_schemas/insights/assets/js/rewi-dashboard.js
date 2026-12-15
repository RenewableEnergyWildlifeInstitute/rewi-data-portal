/* Organization dashboard: the consent dialog before contributing to the
 * Evidence Warehouse (client decision 2026-12-15; access/consent.py).
 *
 * Without JavaScript (or without <dialog> support) the form keeps its
 * required consent checkbox, so nothing is posted without consent. With
 * it, that checkbox is hidden and every Contribute button, and "Contribute
 * selected", first opens a native modal <dialog>: it takes the focus,
 * Escape or Cancel closes it and puts the focus back on the button, and
 * only "I confirm, contribute" ticks the consent and submits the form with
 * the button that was pressed. The server still refuses a POST without
 * consent=yes (insights/views.py org_dashboard_contribute).
 */
(function () {
  'use strict';

  function setup(form) {
    var dialog = form.querySelector('[data-rewi-consent-dialog]');
    var inline = form.querySelector('[data-rewi-consent-inline]');
    var consent = form.querySelector('input[name=consent]');
    var status = form.querySelector('[data-rewi-contribute-status]');
    var what = form.querySelector('[data-rewi-consent-what]');
    if (!dialog || !consent || typeof dialog.showModal !== 'function') {
      return;
    }
    var cap = parseInt(form.getAttribute('data-cap'), 10) || 25;
    var pending = null;
    var confirmed = false;

    inline.hidden = true;
    consent.required = false;
    consent.checked = false;

    function say(text) {
      if (status) {
        status.textContent = text || '';
      }
    }

    form.addEventListener('submit', function (event) {
      if (confirmed) {
        return;
      }
      event.preventDefault();
      pending = event.submitter || null;
      say('');
      if (pending && pending.name === 'only') {
        what.textContent = form.getAttribute('data-msg-one') + ' ' +
          (pending.getAttribute('data-title') || '');
      } else {
        var chosen = form.querySelectorAll('input[name=package_id]:checked');
        if (!chosen.length) {
          say(form.getAttribute('data-msg-none'));
          return;
        }
        if (chosen.length > cap) {
          say(form.getAttribute('data-msg-cap'));
          return;
        }
        what.textContent = form.getAttribute('data-msg-many') + ' ' +
          chosen.length;
      }
      dialog.showModal();
    });

    dialog.querySelector('[data-rewi-consent-cancel]')
      .addEventListener('click', function () {
        dialog.close();
      });

    dialog.querySelector('[data-rewi-consent-confirm]')
      .addEventListener('click', function () {
        consent.checked = true;
        confirmed = true;
        dialog.close();
        if (typeof form.requestSubmit === 'function') {
          form.requestSubmit(pending || undefined);
          return;
        }
        if (pending && pending.name) {
          var copy = document.createElement('input');
          copy.type = 'hidden';
          copy.name = pending.name;
          copy.value = pending.value;
          form.appendChild(copy);
        }
        form.submit();
      });

    dialog.addEventListener('close', function () {
      if (!confirmed) {
        consent.checked = false;
        if (pending) {
          pending.focus();
        }
      }
    });
  }

  var forms = document.querySelectorAll('[data-rewi-contribute-form]');
  for (var i = 0; i < forms.length; i++) {
    setup(forms[i]);
  }
}());
