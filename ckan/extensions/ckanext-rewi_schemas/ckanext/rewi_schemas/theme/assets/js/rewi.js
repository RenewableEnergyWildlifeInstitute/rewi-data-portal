/*
 * rewi_theme header behaviour: mobile slide-in menu (page behind it inert
 * while open, outside click closes), slide-down search, the click-to-open
 * Explore and "Logged in: NAME" account dropdowns (one shared disclosure
 * code path), the transparent-until-scrolled home header and a fit check
 * that gives translated nav labels a second row when the desktop bar is
 * too narrow. Escape closes one layer at a time, innermost first. Also
 * makes CKAN's htmx Follow button reachable by keyboard.
 *
 * Plain DOM code with no dependency on CKAN's module loader or jQuery, so it
 * works on every page including ones that load few CKAN assets. All state is
 * reflected in aria-expanded so assistive technology hears the same thing
 * the CSS shows.
 */
(function () {
  'use strict';

  var SCROLL_THRESHOLD = 10;
  var NAME_FLOOR_EM = 4;
  var DESKTOP = '(min-width: 64em)';
  var NEVER_INERT = { SCRIPT: true, LINK: true, STYLE: true, TEMPLATE: true };
  var HX_BUTTON = 'a.btn[hx-post]:not([href])';

  // Tells the CSS that JS runs, so hover-to-open stays a no-JS fallback.
  document.documentElement.classList.add('rewi-js');

  function setExpanded(button, open) {
    if (button) {
      button.setAttribute('aria-expanded', open ? 'true' : 'false');
    }
  }

  function onMediaChange(query, handler) {
    var media = window.matchMedia(query);
    if (media.addEventListener) {
      media.addEventListener('change', handler);
    } else if (media.addListener) {
      media.addListener(handler);
    }
  }

  function initMenu(header, dropdowns) {
    var toggle = header.querySelector('[data-rewi-menu-toggle]');
    if (!toggle) { return null; }
    var panel = document.getElementById(toggle.getAttribute('aria-controls'));
    if (!panel) { return null; }
    // Page content this code made inert, so closing restores only those
    // and leaves any inert attribute set by someone else alone.
    var inerted = [];

    // Every close path (toggle, Escape, outside click, 64em) comes here.
    function set(open) {
      panel.classList.toggle('is-open', open);
      document.body.classList.toggle('rewi-menu-open', open);
      setExpanded(toggle, open);
      if (open) {
        // The panel covers the page, so Tab must not reach what is behind.
        Array.prototype.forEach.call(document.body.children, function (el) {
          if (el === header || el.contains(header) || NEVER_INERT[el.tagName] ||
              el.hasAttribute('inert')) { return; }
          el.setAttribute('inert', '');
          inerted.push(el);
        });
      } else {
        inerted.forEach(function (el) { el.removeAttribute('inert'); });
        inerted = [];
        if (dropdowns) { dropdowns.closeAll(); }
      }
    }

    toggle.addEventListener('click', function () {
      set(toggle.getAttribute('aria-expanded') !== 'true');
    });

    // Clicks on inert content and on the backdrop land on body.
    document.addEventListener('click', function (event) {
      if (panel.classList.contains('is-open') &&
          !panel.contains(event.target) && !toggle.contains(event.target)) {
        set(false);
      }
    });

    // Crossing 64em: switch layout without the panel or search bar
    // sliding across the screen, and leaving mobile width with the menu
    // open would leave the body locked and the page inert.
    onMediaChange(DESKTOP, function (event) {
      header.classList.add('site-header--no-anim');
      if (event.matches) { set(false); }
      window.requestAnimationFrame(function () {
        window.requestAnimationFrame(function () {
          header.classList.remove('site-header--no-anim');
        });
      });
    });

    return {
      close: function () {
        if (!panel.classList.contains('is-open')) { return false; }
        set(false);
        toggle.focus();
        return true;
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

    // Closes without moving focus: below 64em the toggle is hidden and the
    // form lives in the mobile panel, so a bar left open there would keep
    // off-screen Tab stops and swallow the next Escape.
    function dismiss() {
      if (bar.classList.contains('is-open')) { set(false); }
    }
    onMediaChange(DESKTOP, dismiss);

    return {
      close: function () {
        if (!bar.classList.contains('is-open')) { return false; }
        set(false);
        toggle.focus();
        return true;
      },
      dismiss: dismiss
    };
  }

  // Explore and the account menu: disclosure buttons (no ARIA menu roles,
  // no arrow-key roving) that open on click only. Native buttons turn
  // Enter and Space into clicks. onOpen runs whenever one opens.
  function initDropdowns(header, onOpen) {
    var roots = header.querySelectorAll('.nav-list__item--has-children, [data-rewi-dropdown]');
    var desktop = window.matchMedia(DESKTOP);
    var entries = [];

    function set(entry, open) {
      entry.root.classList.toggle('is-open', open);
      setExpanded(entry.toggle, open);
    }

    // Returns true if it closed anything; never moves focus.
    function closeAll(except) {
      var closed = false;
      entries.forEach(function (entry) {
        if (entry.root !== except && entry.root.classList.contains('is-open')) {
          set(entry, false);
          closed = true;
        }
      });
      return closed;
    }

    Array.prototype.forEach.call(roots, function (root) {
      var toggle = root.querySelector('.nav-list__toggle, .account-menu__toggle');
      if (!toggle) { return; }
      var entry = { root: root, toggle: toggle };
      entries.push(entry);
      toggle.addEventListener('click', function () {
        var open = !root.classList.contains('is-open');
        if (open) {
          closeAll(root);
          if (onOpen) { onOpen(); }
        }
        set(entry, open);
      });
      // Tabbing out closes a desktop dropdown, which hangs over the page.
      // Below 64em the panels are static accordions: closing one when
      // mousedown focuses a row below it would move that row up before
      // mouseup, so the tap would miss; they are left to the outside-click
      // handler. So is a null relatedTarget (Safari and macOS click focus,
      // window blur), so a mouse click on Log out is not cut short.
      root.addEventListener('focusout', function (event) {
        var next = event.relatedTarget;
        if (next && !root.contains(next) && desktop.matches) {
          set(entry, false);
        }
      });
    });

    document.addEventListener('click', function (event) {
      var inside = null;
      entries.forEach(function (entry) {
        if (entry.root.contains(event.target)) { inside = entry.root; }
      });
      closeAll(inside);
    });

    onMediaChange(DESKTOP, function () { closeAll(null); });

    return {
      // Escape: close, and give focus back to the toggle if it was inside,
      // so it does not fall to <body>.
      close: function () {
        var closed = false;
        entries.forEach(function (entry) {
          if (!entry.root.classList.contains('is-open')) { return; }
          var had = entry.root.contains(document.activeElement);
          set(entry, false);
          if (had) { entry.toggle.focus(); }
          closed = true;
        });
        return closed;
      },
      closeAll: function () { return closeAll(null); }
    };
  }

  // The desktop bar is one row in which only the account name shrinks.
  // Translated nav labels can be too long for it at 1024-1100px. When
  // the one-row layout overflows, or leaves a cut name narrower than
  // NAME_FLOOR_EM, .site-header--wrap gives the nav a second row instead
  // (rewi.css section 4). Measured without the class every time, so the
  // result depends only on the window width and the labels.
  function initFit(header) {
    var panel = header.querySelector('.primary-nav__panel');
    var account = header.querySelector('.account-cta');
    var name = header.querySelector('.account-menu__name');
    var desktop = window.matchMedia(DESKTOP);
    var ticking = false;
    if (!panel || !account) { return; }

    // The bar's last item ends past the panel (by any fraction of a
    // pixel: scrollWidth rounds), something inside overflows, or a cut
    // name is narrower than the floor.
    function tooWide() {
      var box = panel.getBoundingClientRect();
      var last = (account.lastElementChild || account).getBoundingClientRect();
      var past = window.getComputedStyle(panel).direction === 'rtl' ?
        box.left - last.left : last.right - box.right;
      return past > 0.1 || panel.scrollWidth > panel.clientWidth ||
        (name !== null && name.scrollWidth > name.clientWidth &&
         name.clientWidth < NAME_FLOOR_EM *
           parseFloat(window.getComputedStyle(name).fontSize));
    }

    function fit() {
      ticking = false;
      header.classList.remove('site-header--wrap');
      header.classList.toggle('site-header--wrap',
        desktop.matches && tooWide());
    }

    // In the same frame, but after the 64em change handler has set
    // --no-anim: measuring inside the resize event would compute the new
    // layout first and start the search bar's slide.
    window.addEventListener('resize', function () {
      if (!ticking) {
        ticking = true;
        window.requestAnimationFrame(fit);
      }
    });
    // The web font is wider than the fallback the first pass measured.
    if (document.fonts && document.fonts.ready) {
      document.fonts.ready.then(fit);
    }
    fit();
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

  // CKAN's Follow / Unfollow (snippets/follow_button.html, which has no
  // blocks to override) is an <a hx-post> with no href, so Tab skipped it.
  // Give it a tab stop and button semantics, make Enter and Space click it,
  // and when htmx swaps in the opposite button, put focus back on it.
  function initHtmxButtons() {
    var refocus = false;

    function fix(scope) {
      Array.prototype.forEach.call(scope.querySelectorAll(HX_BUTTON), function (a) {
        a.setAttribute('role', 'button');
        a.setAttribute('tabindex', '0');
      });
    }
    fix(document);

    document.addEventListener('keydown', function (event) {
      var el = event.target;
      if ((event.key === 'Enter' || event.key === ' ') && !event.repeat &&
          el.matches && el.matches(HX_BUTTON)) {
        event.preventDefault();
        el.click();
      }
    });
    document.addEventListener('htmx:beforeSwap', function (event) {
      refocus = event.detail.target.contains(document.activeElement);
    });
    document.addEventListener('htmx:afterSwap', function (event) {
      var next;
      fix(event.detail.target);
      next = refocus && event.detail.target.querySelector(HX_BUTTON);
      if (next) { next.focus(); }
      refocus = false;
    });
  }

  function init() {
    initHtmxButtons();

    var header = document.querySelector('[data-rewi-header]');
    if (!header) { return; }

    var search = initSearch(header);
    // An open dropdown hangs over the desktop search bar's buttons, so
    // opening one closes the bar (focus stays on the dropdown's toggle).
    var dropdowns = initDropdowns(header, function () {
      if (search) { search.dismiss(); }
    });
    var menu = initMenu(header, dropdowns);
    // Innermost first: one Escape closes only the first open layer.
    var closers = [dropdowns, search, menu].filter(Boolean);
    initScroll(header);
    initFit(header);

    document.addEventListener('keydown', function (event) {
      if (event.key === 'Escape' || event.key === 'Esc') {
        closers.some(function (c) { return c.close(); });
      }
    });
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
}());
