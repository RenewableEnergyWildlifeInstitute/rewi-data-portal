/*
 * rewi_theme header behaviour: mobile slide-in menu, slide-down search,
 * the Explore dropdown and the transparent-until-scrolled home header.
 *
 * Plain DOM code with no dependency on CKAN's module loader or jQuery, so it
 * works on every page including ones that load few CKAN assets. All state is
 * reflected in aria-expanded so assistive technology hears the same thing
 * the CSS shows.
 */
(function () {
  'use strict';

  var SCROLL_THRESHOLD = 10;

  function setExpanded(button, open) {
    if (button) {
      button.setAttribute('aria-expanded', open ? 'true' : 'false');
    }
  }

  function initMenu(header) {
    var toggle = header.querySelector('[data-rewi-menu-toggle]');
    if (!toggle) { return null; }
    var panel = document.getElementById(toggle.getAttribute('aria-controls'));
    if (!panel) { return null; }

    function set(open) {
      panel.classList.toggle('is-open', open);
      document.body.classList.toggle('rewi-menu-open', open);
      setExpanded(toggle, open);
    }

    toggle.addEventListener('click', function () {
      set(toggle.getAttribute('aria-expanded') !== 'true');
    });

    // Leaving mobile width with the menu open would leave the body locked.
    var desktop = window.matchMedia('(min-width: 64em)');
    var onChange = function (event) { if (event.matches) { set(false); } };
    if (desktop.addEventListener) {
      desktop.addEventListener('change', onChange);
    } else if (desktop.addListener) {
      desktop.addListener(onChange);
    }

    return {
      close: function () {
        if (panel.classList.contains('is-open')) {
          set(false);
          toggle.focus();
        }
      }
    };
  }

  function initSearch(header) {
    var toggle = header.querySelector('[data-rewi-search-toggle]');
    if (!toggle) { return null; }
    var bar = document.getElementById(toggle.getAttribute('aria-controls'));
    if (!bar) { return null; }
    var field = bar.querySelector('input[name="q"]');
    var closer = bar.querySelector('[data-rewi-search-close]');

    function set(open) {
      bar.classList.toggle('is-open', open);
      header.classList.toggle('site-header--search-open', open);
      setExpanded(toggle, open);
      if (open && field) {
        // Wait for the slide so the browser does not scroll to the field.
        window.setTimeout(function () { field.focus(); }, 50);
      }
    }

    toggle.addEventListener('click', function () {
      set(!bar.classList.contains('is-open'));
    });
    if (closer) {
      closer.addEventListener('click', function () {
        set(false);
        toggle.focus();
      });
    }

    return {
      close: function () {
        if (bar.classList.contains('is-open')) {
          set(false);
          toggle.focus();
        }
      }
    };
  }

  function initDropdowns(header) {
    var items = header.querySelectorAll('.nav-list__item--has-children');
    var toggles = [];

    Array.prototype.forEach.call(items, function (item) {
      var toggle = item.querySelector('.nav-list__toggle');
      if (!toggle) { return; }
      toggles.push({ item: item, toggle: toggle });
      toggle.addEventListener('click', function () {
        var open = !item.classList.contains('is-open');
        item.classList.toggle('is-open', open);
        setExpanded(toggle, open);
      });
    });

    function closeAll(except) {
      toggles.forEach(function (entry) {
        if (entry.item !== except && entry.item.classList.contains('is-open')) {
          entry.item.classList.remove('is-open');
          setExpanded(entry.toggle, false);
        }
      });
    }

    document.addEventListener('click', function (event) {
      var inside = null;
      toggles.forEach(function (entry) {
        if (entry.item.contains(event.target)) { inside = entry.item; }
      });
      closeAll(inside);
    });

    return { close: function () { closeAll(null); } };
  }

  function initScroll(header) {
    var ticking = false;
    function update() {
      header.classList.toggle('site-header--scrolled',
        window.pageYOffset > SCROLL_THRESHOLD);
      ticking = false;
    }
    window.addEventListener('scroll', function () {
      if (!ticking) {
        ticking = true;
        window.requestAnimationFrame(update);
      }
    }, { passive: true });
    update();
  }

  function init() {
    var header = document.querySelector('[data-rewi-header]');
    if (!header) { return; }

    var closers = [initDropdowns(header), initSearch(header), initMenu(header)]
      .filter(Boolean);
    initScroll(header);

    document.addEventListener('keydown', function (event) {
      if (event.key === 'Escape' || event.key === 'Esc') {
        closers.forEach(function (c) { c.close(); });
      }
    });
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
}());
