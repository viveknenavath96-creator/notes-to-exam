/* ==========================================================================
   Notes-to-Exam · theme.js
   Shared Light / Dark theme controller, loaded on every page (homepage, auth,
   auth/confirm, dashboard, admin).

   - First-time visitors always start in Light Mode. The tiny inline script in
     each page's <head> applies the saved value before first paint, so there is
     no flash of the wrong theme.
   - The student's choice is saved in localStorage under "nte.theme" and is
     restored on every page and on the next visit.
   - Every page exposes a visible toggle button (#themeToggle). The visible icon
     shows the theme you will switch TO (moon in Light Mode, sun in Dark Mode).
   ========================================================================== */
(function () {
  'use strict';

  var KEY = 'nte.theme';
  var root = document.documentElement;

  function normalise(value) {
    return value === 'dark' ? 'dark' : 'light';
  }

  function current() {
    return normalise(root.getAttribute('data-theme'));
  }

  function readStored() {
    try { return normalise(localStorage.getItem(KEY)); } catch (e) { return 'light'; }
  }

  function buttons() {
    return document.querySelectorAll('[data-theme-toggle], #themeToggle');
  }

  function syncButtons(theme) {
    var nextLabel = theme === 'dark' ? 'Switch to light theme' : 'Switch to dark theme';
    var list = buttons();
    for (var i = 0; i < list.length; i++) {
      var btn = list[i];
      btn.setAttribute('aria-label', nextLabel);
      btn.setAttribute('title', nextLabel);
      btn.setAttribute('aria-pressed', theme === 'dark' ? 'true' : 'false');
      btn.setAttribute('data-current-theme', theme);
    }
  }

  function apply(theme, persist) {
    var t = normalise(theme);
    root.setAttribute('data-theme', t);
    try { root.style.colorScheme = t; } catch (e) {}
    if (persist) {
      try { localStorage.setItem(KEY, t); } catch (e) {}
    }
    var meta = document.querySelector('meta[name="theme-color"]');
    if (meta) meta.setAttribute('content', t === 'dark' ? '#14120E' : '#F3EEE2');
    syncButtons(t);
    try {
      window.dispatchEvent(new CustomEvent('nte:theme', { detail: { theme: t } }));
    } catch (e) {}
    return t;
  }

  function toggle() {
    return apply(current() === 'dark' ? 'light' : 'dark', true);
  }

  function init() {
    // Reflect whatever the pre-paint head script already chose (never re-reads
    // the OS colour scheme: first-time visitors stay in Light Mode).
    apply(current(), false);
    var list = buttons();
    for (var i = 0; i < list.length; i++) {
      if (list[i].getAttribute('data-theme-bound') === '1') continue;
      list[i].setAttribute('data-theme-bound', '1');
      list[i].addEventListener('click', function (e) {
        e.preventDefault();
        toggle();
      });
    }
  }

  // Shared API. core.js and page scripts use window.NTE.theme / NTE.applyTheme.
  window.NTE = window.NTE || {};
  window.NTE.theme = { key: KEY, apply: apply, toggle: toggle, current: current, init: init };
  window.NTE.applyTheme = function (theme, persist) { return apply(theme, persist !== false); };

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }

  // Keep other open tabs in sync when the theme is changed in one of them.
  window.addEventListener('storage', function (e) {
    if (e && e.key === KEY) apply(readStored(), false);
  });
})();
