/* ==========================================================================
   Notes-to-Exam · core.js
   Shared state, DOM helpers, API, theme, navigation, tabs, hero constellation.
   ========================================================================== */
(function () {
  'use strict';

  const NTE = window.NTE = window.NTE || {};
  NTE.hooks = { overview: [], tab: {} };
  NTE.storageKeys = { attempts: 'nte.attempts.v1', theme: 'nte.theme', prefs: 'nte.prefs.v1' };

  NTE.state = {
    overview: null,
    tab: 'ask',
    askFilter: [],
    askBusy: false,
    chat: [],
    prefs: { mode: 'mock', counts: { mcq: 5, truefalse: 3, short: 2 }, docIds: [], topics: [] },
    quiz: null,
    quizAnswers: {},
    quizChecks: {},
    quizResult: null,
    quizView: 'builder',
    quizTimer: null,
    quizDeadline: 0,
    quizStartedAt: 0,
    quizIndex: 0,
    quizSubmitting: false,
    attempts: [],
    sample: null,
    sampleLoading: false,
    currentAttemptId: null,
    resultFilter: 'all',
    loading: {},
    user: null,                 // {id, email, full_name} from Supabase Auth
    defaultScopeKind: 'empty',  // 'empty' | 'user' | 'demo'
    authChecked: false,         // true once the initial GET /api/auth/me finished
    redirectingToLogin: false,  // guards against duplicate/looping redirects
    overviewError: null,        // last error from loading the private overview
  };

  const $ = (sel, root) => (root || document).querySelector(sel);
  const $$ = (sel, root) => Array.from((root || document).querySelectorAll(sel));
  NTE.$ = $; NTE.$$ = $$;

  function esc(value) {
    return String(value == null ? '' : value)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  }
  NTE.esc = esc;

  function formatPrompt(text) {
    return esc(text).replace(/_{4,}/g, '<span class="blank">______</span>');
  }
  NTE.formatPrompt = formatPrompt;

  function stripMd(text) {
    return String(text || '').replace(/[*_`#>]/g, '').replace(/\s+/g, ' ').trim();
  }
  NTE.stripMd = stripMd;

  const prefersReduced = () => window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  NTE.prefersReduced = prefersReduced;

  /* ------------------------------------------------------------------ icons */
  const P = {
    spark: '<path d="M12 2.5l2.2 6.1 6.3 2.2-6.3 2.2L12 19.5l-2.2-6.5L3.5 10.8l6.3-2.2L12 2.5Z"/><path d="M19 16.5l.8 2.2 2.2.8-2.2.8-.8 2.2-.8-2.2-2.2-.8 2.2-.8.8-2.2Z"/>',
    arrowRight: '<path d="M5 12h13M13 6l6 6-6 6"/>',
    arrowLeft: '<path d="M19 12H6M11 6l-6 6 6 6"/>',
    send: '<path d="M4.5 12h14M12.5 6l6 6-6 6"/>',
    book: '<path d="M4 5.5A1.5 1.5 0 0 1 5.5 4H10v16H5.5A1.5 1.5 0 0 1 4 18.5zM10 4h4v16h-4zM14 4.6l3.5-.9a1.5 1.5 0 0 1 1.8 1.1l2 12.1a1.5 1.5 0 0 1-1.2 1.7l-2.9.7"/>',
    check: '<path d="M5 12.5l4.5 4.5L19 7.5"/>',
    x: '<path d="M6 6l12 12M18 6L6 18"/>',
    copy: '<rect x="9" y="9" width="11" height="11" rx="2"/><path d="M5 15V6a2 2 0 0 1 2-2h9"/>',
    external: '<path d="M14 4h6v6M20 4l-9 9M10 5H5v14h14v-5"/>',
    download: '<path d="M12 4v11M7 11l5 5 5-5M5 20h14"/>',
    trash: '<path d="M4 7h16M9 7V4.5h6V7M7 7l1 12.5h8L17 7M10 11v5M14 11v5"/>',
    upload: '<path d="M12 16V5M7 9l5-5 5 5M5 20h14"/>',
    clock: '<circle cx="12" cy="12" r="8.5"/><path d="M12 7.5V12l3 2"/>',
    flag: '<path d="M5 21V4M5 5h11l-2.2 3.8L16 13H5"/>',
    refresh: '<path d="M20 11a8 8 0 0 0-14.5-4.2L4 8.5M4 4v4.5h4.5M4 13a8 8 0 0 0 14.5 4.2L20 15.5M20 20v-4.5h-4.5"/>',
    target: '<circle cx="12" cy="12" r="8.5"/><circle cx="12" cy="12" r="4.5"/><circle cx="12" cy="12" r="1" fill="currentColor"/>',
    play: '<path d="M7 4.5l12 7.5-12 7.5z"/>',
    eye: '<path d="M2.5 12S6 5.5 12 5.5 21.5 12 21.5 12 18 18.5 12 18.5 2.5 12 2.5 12Z"/><circle cx="12" cy="12" r="3"/>',
    file: '<path d="M6 3.5h8l4.5 4.5v12.5H6z"/><path d="M14 3.5V8h4.5"/>',
    note: '<path d="M5 4.5h14v11l-4 4H5z"/><path d="M15 19.5v-4h4M8.5 9h7M8.5 12.5h4.5"/>',
    plus: '<path d="M12 5v14M5 12h14"/>',
    minus: '<path d="M5 12h14"/>',
    chevL: '<path d="M14.5 6l-6 6 6 6"/>',
    chevR: '<path d="M9.5 6l6 6-6 6"/>',
    alert: '<path d="M12 4l9 15.5H3z"/><path d="M12 10v4.5M12 17.2v.3"/>',
    bulb: '<path d="M9 18h6M10 21h4M12 3a6.5 6.5 0 0 0-4 11.6c.7.6 1 1.4 1 2.4h6c0-1 .3-1.8 1-2.4A6.5 6.5 0 0 0 12 3Z"/>',
    list: '<path d="M8.5 6.5H20M8.5 12H20M8.5 17.5H20M4 6.5h.01M4 12h.01M4 17.5h.01"/>',
    layers: '<path d="M12 3.5l9 4.8-9 4.8-9-4.8z"/><path d="M3 12.2l9 4.8 9-4.8M3 16l9 4.8 9-4.8"/>',
    chart: '<path d="M4 19.5V5M4 19.5h16M8 15l3.5-4 3 2.5L19 8"/>',
    grid: '<rect x="4" y="4" width="7" height="7" rx="1.5"/><rect x="13" y="4" width="7" height="7" rx="1.5"/><rect x="4" y="13" width="7" height="7" rx="1.5"/><rect x="13" y="13" width="7" height="7" rx="1.5"/>',
    text: '<path d="M5 6.5h14M5 11h14M5 15.5h9M5 20h6"/>',
    tf: '<path d="M5 7h14M12 7v12M8 19h8"/>',
    lock: '<rect x="5.5" y="11" width="13" height="9" rx="2"/><path d="M8.5 11V8a3.5 3.5 0 0 1 7 0v3"/>',
    trophy: '<path d="M8 4h8v5a4 4 0 0 1-8 0zM8 5.5H5v1.8A2.7 2.7 0 0 0 7.7 10M16 5.5h3v1.8A2.7 2.7 0 0 1 16.3 10M12 13v4M8.5 20.5h7M10 17.5h4"/>',
    undo: '<path d="M8 8H4V4M4 8a8 8 0 1 1-1 7"/>',
  };
  function icon(name, cls) {
    const body = P[name] || P.spark;
    return `<svg class="${cls || ''}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${body}</svg>`;
  }
  NTE.icon = icon;

  /* ------------------------------------------------------------------ format */
  NTE.fmt = {
    int(n) { return Number(n || 0).toLocaleString('en-US'); },
    pct(n) { const v = Number(n || 0); return (Math.abs(v - Math.round(v)) < 0.05 ? Math.round(v) : v.toFixed(1)) + '%'; },
    num(n) { const v = Number(n || 0); return Number.isInteger(v) ? String(v) : v.toFixed(2).replace(/0$/, ''); },
    plural(n, one, many) { return `${n} ${n === 1 ? one : (many || one + 's')}`; },
    date(iso) {
      try {
        const d = new Date(iso);
        return d.toLocaleDateString('en-US', { month: 'short', day: 'numeric' }) + ' · ' +
          d.toLocaleTimeString('en-US', { hour: 'numeric', minute: '2-digit' });
      } catch (e) { return ''; }
    },
    mmss(totalSec) {
      const s = Math.max(0, Math.floor(totalSec));
      return String(Math.floor(s / 60)).padStart(2, '0') + ':' + String(s % 60).padStart(2, '0');
    },
    statusLabel(status) {
      return status === 'developing' ? 'Developing' : status === 'strong' ? 'Strong' : 'Needs work';
    },
  };

  // ------------------------------------------------------------------ auth state
  NTE.csrfToken = function () {
    const meta = document.querySelector('meta[name="csrf-token"]');
    return meta ? (meta.getAttribute('content') || '') : '';
  };
  NTE.setUser = function (user) {
    NTE.state.user = user || null;
    window.NTE.user = NTE.state.user;
    return NTE.state.user;
  };
  NTE.getUser = function () { return NTE.state.user || null; };
  NTE.isLoggedIn = function () { return !!(NTE.state.user && NTE.state.user.id); };
  NTE.getUserDocIds = function () { return []; };
  NTE.setUserDocIds = function () { /* source ownership is enforced on the server */ };

  // Resolves once the initial GET /api/auth/me check has finished, so clicks made during
  // boot are judged against the real session instead of a not-yet-loaded user.
  let authCheckedResolve = null;
  NTE.authReady = new Promise(function (resolve) { authCheckedResolve = resolve; });
  NTE.afterAuthCheck = function (fn) { NTE.authReady.then(fn); };
  NTE.markAuthChecked = function () {
    if (NTE.state.authChecked) return;
    NTE.state.authChecked = true;
    if (authCheckedResolve) authCheckedResolve();
  };

  // Studio tabs on the homepage are student-only activities.
  NTE.studentTabs = ['ask', 'practice', 'progress', 'library'];

  NTE.isAuthPage = function () {
    return /^\/auth(\/|\?|$)/.test(window.location.pathname || '');
  };

  // Single client-side entry point for "you need to sign in": remembers the page or tab
  // that was requested, never redirects from the auth pages and never fires twice.
  NTE.redirectToLogin = function (next) {
    if (NTE.state.redirectingToLogin || NTE.isAuthPage()) return;
    let target = next || (window.location.pathname + window.location.search + window.location.hash);
    if (typeof target !== 'string' || target.charAt(0) !== '/' || target.indexOf('//') === 0
        || target.indexOf('\\') >= 0 || /[\u0000-\u001f\u007f]/.test(target)) target = '/';
    NTE.state.redirectingToLogin = true;
    window.location.assign('/auth?mode=login&next=' + encodeURIComponent(target));
  };

  // Returns true when the student is signed in; otherwise sends them to login
  // (after the initial auth check finishes, if it is still in flight).
  NTE.requireAuth = function (next) {
    if (NTE.isLoggedIn()) return true;
    if (!NTE.state.authChecked) {
      NTE.afterAuthCheck(function () { if (!NTE.isLoggedIn()) NTE.redirectToLogin(next); });
      return false;
    }
    NTE.redirectToLogin(next);
    return false;
  };

  NTE.loadAuth = async function () {
    try {
      const resp = await fetch('/api/auth/me', {
        method: 'GET', credentials: 'same-origin', headers: { 'Accept': 'application/json' }
      });
      if (!resp.ok) { NTE.setUser(null); return null; }
      const data = await resp.json();
      NTE.setUser((data && data.user) || null);
      return NTE.state.user;
    } catch (e) {
      NTE.setUser(null);
      return null;
    } finally {
      NTE.markAuthChecked();
    }
  };

  /* ------------------------------------------------------------------ api */
  async function api(path, options) {
    const opts = Object.assign({ method: 'GET' }, options || {});
    const method = String(opts.method || 'GET').toUpperCase();
    const headers = Object.assign({ 'Accept': 'application/json' }, opts.headers || {});
    if (method !== 'GET' && method !== 'HEAD') {
      const token = NTE.csrfToken();
      if (token) headers['X-CSRF-Token'] = token;
    }
    const init = { method, headers, credentials: 'same-origin' };
    if (opts.formData) init.body = opts.formData;
    else if (opts.body !== undefined) {
      headers['Content-Type'] = 'application/json';
      init.body = JSON.stringify(opts.body);
    }
    let resp;
    try {
      resp = await fetch(path, init);
    } catch (e) {
      const err = new Error('Could not reach the study server. Is it still running?');
      err.status = 0; throw err;
    }
    let data = null;
    try { data = await resp.json(); } catch (e) { /* non-JSON error */ }
    if (!resp.ok) {
      const err = new Error((data && (data.error || data.message)) || `Request failed (${resp.status})`);
      err.status = resp.status; err.data = data;
      if (resp.status === 401 && !opts.noAuthRedirect) {
        // Session expired or the visitor is not signed in yet: send them to log in,
        // then bring them back to the page / studio tab they were using. Repeated 401s
        // from parallel requests are collapsed into one redirect by redirectToLogin().
        let back = window.location.pathname + window.location.search + window.location.hash;
        if ((window.location.pathname || '/') === '/' && !new URLSearchParams(window.location.search).get('tab')) {
          const tab = NTE.studentTabs.includes(NTE.state.tab) ? NTE.state.tab : 'ask';
          back = '/?tab=' + encodeURIComponent(tab);
        }
        NTE.redirectToLogin(back);
      }
      throw err;
    }
    return data;
  }
  NTE.api = api;

  /* ------------------------------------------------------------------ localStorage */
  function readJSON(key, fallback) {
    try {
      const raw = localStorage.getItem(key);
      return raw ? JSON.parse(raw) : fallback;
    } catch (e) { return fallback; }
  }
  function writeJSON(key, value) {
    try { localStorage.setItem(key, JSON.stringify(value)); return true; }
    catch (e) { return false; }
  }
  NTE.readJSON = readJSON; NTE.writeJSON = writeJSON;

  NTE.loadAttempts = function () {
    const list = readJSON(NTE.storageKeys.attempts, []);
    NTE.state.attempts = Array.isArray(list) ? list.filter(a => a && a.percent !== undefined && !a.is_sample) : [];
    return NTE.state.attempts;
  };
  NTE.saveAttempt = function (attempt) {
    if (!attempt || attempt.is_sample) return;
    const id = attempt.id || (attempt.quiz_id + ':' + (attempt.graded_at || Date.now()));
    const record = Object.assign({}, attempt, { id, saved_at: new Date().toISOString() });
    const list = NTE.state.attempts.filter(a => a.id !== id);
    list.unshift(record);
    NTE.state.attempts = list.slice(0, 30);
    writeJSON(NTE.storageKeys.attempts, NTE.state.attempts);
  };
  NTE.deleteAttempt = function (id) {
    NTE.state.attempts = NTE.state.attempts.filter(a => a.id !== id);
    writeJSON(NTE.storageKeys.attempts, NTE.state.attempts);
  };
  NTE.getAttempt = function (id) {
    return NTE.state.attempts.find(a => a.id === id) || null;
  };
  NTE.loadPrefs = function () {
    const saved = readJSON(NTE.storageKeys.prefs, null);
    if (saved && typeof saved === 'object') {
      const counts = Object.assign({ mcq: 5, truefalse: 3, short: 2 }, saved.counts || {});
      NTE.state.prefs = {
        mode: saved.mode === 'practice' ? 'practice' : 'mock',
        counts: { mcq: clampCount('mcq', counts.mcq), truefalse: clampCount('truefalse', counts.truefalse), short: clampCount('short', counts.short) },
        docIds: Array.isArray(saved.docIds) ? saved.docIds.filter(x => typeof x === 'string') : [],
        topics: Array.isArray(saved.topics) ? saved.topics.filter(x => typeof x === 'string') : [],
      };
    }
  };
  NTE.savePrefs = function () { writeJSON(NTE.storageKeys.prefs, NTE.state.prefs); };
  function clampCount(type, v) {
    const max = type === 'short' ? 4 : 10;
    const n = Math.round(Number(v));
    return Number.isFinite(n) ? Math.max(0, Math.min(max, n)) : (type === 'short' ? 2 : type === 'mcq' ? 5 : 3);
  }
  NTE.clampCount = clampCount;

  /* ------------------------------------------------------------------ toast / announce / confirm */
  function toast(message, type) {
    const host = $('#toasts'); if (!host) return;
    const el = document.createElement('div');
    el.className = 'toast' + (type === 'error' ? ' is-error' : type === 'info' ? ' is-info' : '');
    el.setAttribute('role', type === 'error' ? 'alert' : 'status');
    el.textContent = message;
    host.appendChild(el);
    const kill = () => { el.classList.add('is-leaving'); setTimeout(() => el.remove(), 320); };
    el.addEventListener('click', kill);
    setTimeout(kill, type === 'error' ? 6000 : 4200);
  }
  NTE.toast = toast;

  function announce(text) { const live = $('#live'); if (live) live.textContent = text; }
  NTE.announce = announce;

  function confirmDialog(opts) {
    const o = Object.assign({ title: 'Are you sure?', message: '', confirmLabel: 'Confirm', cancelLabel: 'Cancel', danger: false }, opts || {});
    return new Promise(resolve => {
      const back = document.createElement('div');
      back.className = 'modal-backdrop';
      back.innerHTML = `<div class="modal-card" role="dialog" aria-modal="true" aria-labelledby="modalTitle">
        <div class="modal-mark" ${o.danger ? '' : 'style="background:var(--cobalt-soft);color:var(--cobalt)"'}>${icon(o.danger ? 'alert' : 'bulb')}</div>
        <h3 id="modalTitle">${esc(o.title)}</h3>
        <p>${esc(o.message)}</p>
        <div class="modal-actions">
          <button type="button" class="btn btn-ghost btn-sm" data-modal="cancel">${esc(o.cancelLabel)}</button>
          <button type="button" class="btn ${o.danger ? 'btn-coral' : 'btn-cobalt'} btn-sm" data-modal="ok">${esc(o.confirmLabel)}</button>
        </div>
      </div>`;
      const prevFocus = document.activeElement;
      const close = (val) => {
        document.removeEventListener('keydown', onKey, true);
        back.remove();
        if (prevFocus && prevFocus.focus) { try { prevFocus.focus({ preventScroll: true }); } catch (e) {} }
        resolve(val);
      };
      const onKey = (e) => {
        if (e.key === 'Escape') { e.preventDefault(); close(false); }
        if (e.key === 'Tab') {
          const btns = $$('button', back); if (!btns.length) return;
          const first = btns[0], last = btns[btns.length - 1];
          if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
          else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
        }
      };
      back.addEventListener('click', (e) => { if (e.target === back) close(false); });
      $('[data-modal="cancel"]', back).addEventListener('click', () => close(false));
      $('[data-modal="ok"]', back).addEventListener('click', () => close(true));
      document.addEventListener('keydown', onKey, true);
      document.body.appendChild(back);
      $('[data-modal="ok"]', back).focus();
    });
  }
  NTE.confirmDialog = confirmDialog;

  /* ------------------------------------------------------------------ theme
     The Light/Dark controller lives in static/js/theme.js so every page (homepage,
     auth, auth/confirm, dashboard, admin) shares the same toggle + localStorage
     persistence. It dispatches the "nte:theme" event the hero canvas listens for. */

  /* ------------------------------------------------------------------ header + nav */
  function initHeader() {
    const header = $('#siteHeader');
    const nav = $('#primaryNav');
    const toggle = $('#navToggle');
    const onScroll = () => { if (header) header.classList.toggle('is-stuck', window.scrollY > 8); };
    onScroll();
    window.addEventListener('scroll', onScroll, { passive: true });

    const closeNav = () => {
      if (!nav || !toggle) return;
      nav.classList.remove('is-open'); toggle.setAttribute('aria-expanded', 'false'); toggle.setAttribute('aria-label', 'Open menu');
    };
    if (toggle && nav) {
      toggle.addEventListener('click', (e) => {
        e.stopPropagation();
        const open = !nav.classList.contains('is-open');
        nav.classList.toggle('is-open', open);
        toggle.setAttribute('aria-expanded', String(open));
        toggle.setAttribute('aria-label', open ? 'Close menu' : 'Open menu');
      });
      document.addEventListener('click', (e) => {
        if (nav.classList.contains('is-open') && !nav.contains(e.target) && !toggle.contains(e.target)) closeNav();
      });
      document.addEventListener('keydown', (e) => { if (e.key === 'Escape') closeNav(); });
    }

    document.addEventListener('click', (e) => {
      const trigger = e.target.closest('[data-goto-tab]');
      if (!trigger) return;
      e.preventDefault();
      closeNav();
      goTab(trigger.getAttribute('data-goto-tab'), { scroll: true });
    });
    if (nav) nav.addEventListener('click', (e) => { if (e.target.closest('a')) closeNav(); });
  }

  /* ------------------------------------------------------------------ tabs */
  function moveIndicator() {
    const bar = $('.tabbar'); const ind = $('#tabIndicator'); const active = $('.tab.is-active');
    if (!bar || !ind || !active) return;
    ind.style.width = active.offsetWidth + 'px';
    ind.style.transform = `translateX(${active.offsetLeft}px)`;
  }
  NTE.moveIndicator = moveIndicator;

  function goTab(tab, opts) {
    const o = opts || {};
    const valid = ['ask', 'practice', 'progress', 'library'];
    if (!valid.includes(tab)) tab = 'ask';
    // Studio tabs are student-only. Wait for the initial auth check, then either open
    // the tab or send the visitor to sign in (never spin on a missing private overview).
    if (!NTE.state.authChecked) {
      NTE.afterAuthCheck(function () { goTab(tab, opts); });
      return;
    }
    if (!NTE.isLoggedIn()) {
      NTE.redirectToLogin('/?tab=' + encodeURIComponent(tab));
      return;
    }
    NTE.state.tab = tab;
    $$('.tab').forEach(btn => {
      const on = btn.getAttribute('data-tab') === tab;
      btn.classList.toggle('is-active', on);
      btn.setAttribute('aria-selected', String(on));
      btn.setAttribute('tabindex', on ? '0' : '-1');
    });
    $$('.panel').forEach(p => {
      const on = p.getAttribute('data-panel') === tab;
      p.classList.toggle('is-active', on);
      if (on) p.removeAttribute('hidden'); else p.setAttribute('hidden', '');
    });
    $$('#primaryNav a[data-goto-tab]').forEach(a => a.classList.toggle('is-current', a.getAttribute('data-goto-tab') === tab));
    requestAnimationFrame(moveIndicator);
    const hook = NTE.hooks.tab[tab];
    if (typeof hook === 'function') { try { hook(); } catch (err) { console.error(err); } }
    if (o.scroll) {
      const studio = $('#studio');
      if (studio) studio.scrollIntoView({ behavior: prefersReduced() ? 'auto' : 'smooth', block: 'start' });
    }
    announce(`${tab.charAt(0).toUpperCase() + tab.slice(1)} tab opened`);
  }
  NTE.goTab = goTab;

  function initTabs() {
    const tabs = $$('.tab');
    tabs.forEach(btn => btn.addEventListener('click', () => goTab(btn.getAttribute('data-tab'))));
    const bar = $('.tabbar');
    if (bar) bar.addEventListener('keydown', (e) => {
      if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(e.key)) return;
      const idx = tabs.findIndex(t => t.classList.contains('is-active'));
      let next = idx;
      if (e.key === 'ArrowLeft') next = (idx - 1 + tabs.length) % tabs.length;
      if (e.key === 'ArrowRight') next = (idx + 1) % tabs.length;
      if (e.key === 'Home') next = 0;
      if (e.key === 'End') next = tabs.length - 1;
      e.preventDefault();
      tabs[next].focus(); goTab(tabs[next].getAttribute('data-tab'));
    });
    window.addEventListener('resize', () => requestAnimationFrame(moveIndicator));
    if (document.fonts && document.fonts.ready) document.fonts.ready.then(() => requestAnimationFrame(moveIndicator));
    requestAnimationFrame(moveIndicator);
  }

  /* ------------------------------------------------------------------ reveal on scroll */
  function initReveal() {
    const els = $$('.reveal');
    if (!('IntersectionObserver' in window) || prefersReduced()) { els.forEach(el => el.classList.add('is-in')); return; }
    const io = new IntersectionObserver((entries) => {
      entries.forEach(en => { if (en.isIntersecting) { en.target.classList.add('is-in'); io.unobserve(en.target); } });
    }, { threshold: 0.12, rootMargin: '0px 0px -6% 0px' });
    els.forEach(el => io.observe(el));
  }

  /* ------------------------------------------------------------------ hero constellation */
  function initConstellation() {
    const canvas = $('#heroCanvas'); if (!canvas) return;
    const ctx = canvas.getContext('2d'); if (!ctx) return;
    const hero = canvas.parentElement;
    let w = 0, h = 0, dpr = 1, raf = null, visible = true, nodes = [], colors = {}, t = 0;
    const mouse = { x: -9999, y: -9999 };

    function readColors() {
      const cs = getComputedStyle(document.documentElement);
      const pick = (name, fb) => (cs.getPropertyValue(name) || fb).trim();
      colors = {
        cobalt: pick('--cobalt-fill', '#2743F0'), coral: pick('--coral-fill', '#F25C33'),
        lime: pick('--lime-deep', '#A6CF1C'), ink: pick('--ink', '#15130F'), muted: pick('--muted', '#66604F'),
      };
    }
    function mulberry32(a) {
      return function () {
        a |= 0; a = a + 0x6D2B79F5 | 0;
        let tt = Math.imul(a ^ a >>> 15, 1 | a);
        tt = tt + Math.imul(tt ^ tt >>> 7, 61 | tt) ^ tt;
        return ((tt ^ tt >>> 14) >>> 0) / 4294967296;
      };
    }
    function seed() {
      const rnd = mulberry32(20260230);
      const ov = NTE.state.overview || {};
      const scope = new Set(typeof NTE.defaultDocIds === 'function' ? NTE.defaultDocIds(ov) : []);
      const topics = (ov.topics || []).filter(tp => !scope.size || scope.has(tp.doc_id)).map(tp => tp.name);
      const palette = [colors.cobalt, colors.cobalt, colors.coral, colors.lime, colors.ink];
      const count = 26;
      nodes = [];
      for (let i = 0; i < count; i++) {
        const biasRight = i < 17;
        const x = biasRight ? (0.42 + rnd() * 0.56) * w : rnd() * w * 0.44;
        const y = (0.06 + rnd() * 0.86) * h;
        const isLabeled = i < Math.min(6, topics.length);
        nodes.push({
          x, y, baseX: x, baseY: y,
          vx: (rnd() - 0.5) * 0.16, vy: (rnd() - 0.5) * 0.16,
          r: isLabeled ? 4.2 + rnd() * 1.6 : 1.6 + rnd() * 2.2,
          c: palette[Math.floor(rnd() * palette.length)],
          label: isLabeled ? topics[i].split(/[:(,]/)[0].trim().split(/\s+/).slice(0, 3).join(' ') : '',
          phase: rnd() * Math.PI * 2,
        });
      }
    }
    function resize() {
      const rect = hero.getBoundingClientRect();
      w = Math.max(320, rect.width); h = Math.max(360, rect.height);
      dpr = Math.min(2, window.devicePixelRatio || 1);
      canvas.width = Math.round(w * dpr); canvas.height = Math.round(h * dpr);
      canvas.style.width = w + 'px'; canvas.style.height = h + 'px';
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      seed(); draw(true);
    }
    NTE.reseedConstellation = function () {
      if (!w || !h) return;
      seed();
      if (!raf) draw(true);
    };
    function draw(staticFrame) {
      ctx.clearRect(0, 0, w, h);
      const linkDist = Math.min(190, Math.max(120, w * 0.11));
      for (let i = 0; i < nodes.length; i++) {
        const a = nodes[i];
        for (let j = i + 1; j < nodes.length; j++) {
          const b = nodes[j];
          const dx = a.x - b.x, dy = a.y - b.y;
          const dist = Math.sqrt(dx * dx + dy * dy);
          if (dist < linkDist) {
            const alpha = (1 - dist / linkDist) * 0.22;
            ctx.strokeStyle = a.c === b.c ? a.c : colors.muted;
            ctx.globalAlpha = alpha; ctx.lineWidth = 1;
            ctx.beginPath(); ctx.moveTo(a.x, a.y); ctx.lineTo(b.x, b.y); ctx.stroke();
          }
        }
        const mdx = a.x - mouse.x, mdy = a.y - mouse.y;
        const mdist = Math.sqrt(mdx * mdx + mdy * mdy);
        if (mdist < 160) {
          ctx.strokeStyle = colors.cobalt; ctx.globalAlpha = (1 - mdist / 160) * 0.35; ctx.lineWidth = 1.1;
          ctx.beginPath(); ctx.moveTo(a.x, a.y); ctx.lineTo(mouse.x, mouse.y); ctx.stroke();
        }
      }
      for (const n of nodes) {
        const pulse = staticFrame ? 1 : 1 + Math.sin(t * 0.9 + n.phase) * 0.16;
        ctx.globalAlpha = 0.82;
        ctx.fillStyle = n.c;
        ctx.beginPath(); ctx.arc(n.x, n.y, Math.max(1.2, n.r * pulse), 0, Math.PI * 2); ctx.fill();
        if (n.label && w > 720) {
          ctx.globalAlpha = 0.5;
          ctx.font = '500 9.5px "IBM Plex Mono", monospace';
          ctx.fillStyle = colors.muted;
          const yy = n.y < 26 ? n.y + 18 : n.y - 11;
          ctx.fillText(n.label.toUpperCase(), Math.min(n.x + 9, w - 150), yy);
        }
      }
      ctx.globalAlpha = 1;
    }
    function tick() {
      if (!visible) { raf = null; return; }
      t += 0.016;
      for (const n of nodes) {
        if (prefersReduced()) { n.x = n.baseX; n.y = n.baseY; continue; }
        n.x += n.vx; n.y += n.vy;
        if (n.x < 10 || n.x > w - 10) n.vx *= -1;
        if (n.y < 10 || n.y > h - 10) n.vy *= -1;
      }
      draw(false);
      raf = requestAnimationFrame(tick);
    }
    function start() { if (raf == null && visible) { if (prefersReduced()) draw(true); else raf = requestAnimationFrame(tick); } }
    function stop() { if (raf != null) { cancelAnimationFrame(raf); raf = null; } }

    readColors(); resize(); start();
    let rt = null;
    window.addEventListener('resize', () => { clearTimeout(rt); rt = setTimeout(() => { resize(); }, 160); });
    window.addEventListener('nte:theme', () => { readColors(); seed(); draw(true); });
    hero.addEventListener('pointermove', (e) => { const r = canvas.getBoundingClientRect(); mouse.x = e.clientX - r.left; mouse.y = e.clientY - r.top; });
    hero.addEventListener('pointerleave', () => { mouse.x = -9999; mouse.y = -9999; });
    if ('IntersectionObserver' in window) {
      const io = new IntersectionObserver((entries) => {
        visible = entries[0].isIntersecting;
        if (visible) start(); else stop();
      }, { threshold: 0.02 });
      io.observe(hero);
    }
    document.addEventListener('visibilitychange', () => { if (document.hidden) stop(); else start(); });
  }

  /* ------------------------------------------------------------------ hero data */
  function animateNumber(el, target) {
    const end = Number(target) || 0;
    if (prefersReduced()) { el.textContent = NTE.fmt.int(end); return; }
    const start = performance.now(), dur = 800;
    function step(now) {
      const p = Math.min(1, (now - start) / dur);
      const eased = 1 - Math.pow(1 - p, 3);
      el.textContent = NTE.fmt.int(Math.round(end * eased));
      if (p < 1) requestAnimationFrame(step);
    }
    requestAnimationFrame(step);
  }

  /* ------------------------------------------------------------------ scope helpers
     The default working set is the learner's own sources. The bundled demo pack is
     opt-in: it only becomes the default when it is the only material on the shelf. */
  NTE.userDocs = function (ov) { return ((ov || NTE.state.overview || {}).docs || []).filter(d => !d.is_demo); };
  NTE.demoDocs = function (ov) { return ((ov || NTE.state.overview || {}).docs || []).filter(d => d.is_demo); };
  NTE.defaultScopeKind = function (ov) {
    const o = ov || NTE.state.overview || {};
    if (o.default_scope) return o.default_scope;
    const docs = o.docs || [];
    if (!docs.length) return 'empty';
    return docs.some(d => !d.is_demo) ? 'user' : 'demo';
  };
  NTE.defaultDocIds = function (ov) {
    const o = ov || NTE.state.overview || {};
    if (Array.isArray(o.default_doc_ids)) return o.default_doc_ids.slice();
    const docs = o.docs || [];
    const user = docs.filter(d => !d.is_demo).map(d => d.id);
    return user.length ? user : docs.map(d => d.id);
  };
  NTE.scopeLabel = function (ov) {
    const kind = NTE.defaultScopeKind(ov);
    if (kind === 'demo') return 'Demo pack';
    return 'My sources';
  };
  NTE.statusReadyText = function () {
    const ov = NTE.state.overview;
    if (!ov || !ov.docs || !ov.docs.length) return 'No sources yet — add a PDF or notes';
    const ds = ov.default_stats || ov.stats || {};
    const n = ds.documents || 0;
    const total = (ov.docs || []).length;
    const docsText = total > n ? `${n} of ${total} sources` : NTE.fmt.plural(n, 'source');
    const tail = ov.default_scope === 'demo' ? ' · demo pack' : '';
    return `${docsText} · ${NTE.fmt.plural(ds.pages || 0, 'page')} indexed${tail}`;
  };

  function updateHero() {
    const ov = NTE.state.overview; if (!ov) return;
    const stats = ov.default_stats || ov.stats || {};
    const allStats = ov.stats || {};
    const map = { pages: stats.pages, topics: stats.topics, passages: stats.passages };
    $$('#heroStats [data-stat]').forEach(el => {
      const key = el.getAttribute('data-stat');
      if (map[key] !== undefined) animateNumber(el, map[key]);
    });
    const course = $('#heroCourse');
    if (course && ov.course) course.textContent = ov.course;
    const chip = $('#demoChip');
    if (chip) {
      const hasDemo = !!ov.has_demo;
      chip.style.display = hasDemo ? '' : 'none';
      if (hasDemo) {
        const demoOnly = ov.default_scope === 'demo';
        const text = $('#demoChipText');
        if (text) text.textContent = demoOnly ? 'Demo pack' : 'Demo pack · optional';
        chip.title = demoOnly
          ? 'Demo pack loaded — it is your only material on the shelf'
          : 'Demo pack is on your shelf; your own sources stay the default for Ask and Practice';
      }
    }
    const sf = $('#signalFoot');
    if (sf && stats.passages !== undefined) {
      const scopeNote = ov.default_scope === 'demo' ? 'demo pack' : 'your sources';
      sf.textContent = `${NTE.fmt.int(stats.passages)} passages · ${allStats.embedding_dim || 37}-dim vector store · ${scopeNote}`;
    }
    const pill = $('.sticker-pill .mono');
    if (pill) pill.innerHTML = `<b>${NTE.fmt.int(stats.topics || 0)}</b> topics · <b>${NTE.fmt.int(stats.pages || 0)}</b> pages · <b>${NTE.fmt.int(stats.passages || 0)}</b> passages`;
  }

  let heroSeq = 0;
  async function loadHeroPage() {
    const ov = NTE.state.overview; const host = $('#heroPageImg'); if (!ov || !host) return;
    const seq = ++heroSeq;
    const scope = new Set(NTE.defaultDocIds(ov));
    const pdfs = (ov.docs || []).filter(d => d.kind === 'pdf' && scope.has(d.id));
    const cap = $('.collage-cite'); const top = $('.collage-page-top .mono-tag');
    if (!pdfs.length) {
      host.innerHTML = `<div class="page-skeleton"><span></span><span></span><span class="w70"></span><span class="w88"></span><span class="w54"></span></div>`;
      if (top) top.textContent = 'YOUR SOURCE · PDF';
      if (cap) cap.innerHTML = '<span class="cite-pin"></span> Add a PDF and your own pages show up here.';
      return;
    }
    const doc = pdfs[0];
    const pageNo = Math.min(1, doc.page_count || 1);
    const shortTag = (doc.short_title || doc.title || '').split('·')[0].trim() || doc.id;
    if (top) top.textContent = `SOURCE · ${shortTag} · p.${pageNo}`;
    if (cap) cap.innerHTML = `<span class="cite-pin"></span> Your own page · ${esc(doc.title || doc.short_title || 'source')}, p.${pageNo}`;
    try {
      const view = await api(`/api/documents/${encodeURIComponent(doc.id)}/pages/${pageNo}`);
      if (seq !== heroSeq) return;
      const img = new Image();
      img.alt = `${doc.title}, page ${pageNo}`;
      img.onload = () => {
        if (seq !== heroSeq) return;
        host.innerHTML = '';
        host.appendChild(img);
      };
      img.onerror = () => {};
      img.src = view.image_url + '?v=1';
    } catch (e) { /* skeleton remains */ }
  }

  /* ------------------------------------------------------------------ overview */
  NTE.refreshOverview = async function () {
    let ov;
    try {
      ov = await api('/api/overview');
      NTE.state.overviewError = null;
    } catch (err) {
      NTE.state.overviewError = (err && err.message) || 'Could not load your library.';
      throw err;
    }
    NTE.state.overview = ov;
    if (ov.version && $('#footerVersion')) $('#footerVersion').textContent = 'v' + ov.version;
    /* prune filter selections that no longer exist */
    const ids = new Set((ov.docs || []).map(d => d.id));
    NTE.state.askFilter = NTE.state.askFilter.filter(id => ids.has(id));
    NTE.state.prefs.docIds = NTE.state.prefs.docIds.filter(id => ids.has(id));
    const topicSet = new Set((ov.topics || []).map(t => t.name));
    NTE.state.prefs.topics = NTE.state.prefs.topics.filter(tp => topicSet.has(tp));
    updateHero();
    try { if (typeof NTE.reseedConstellation === 'function') NTE.reseedConstellation(); } catch (err) { console.error(err); }
    NTE.hooks.overview.forEach(fn => { try { fn(ov); } catch (err) { console.error(err); } });
    setStudioStatus(NTE.statusReadyText(), 'ready');
    return ov;
  };

  function setStudioStatus(text, mode) {
    const wrap = $('#studioStatus'); const label = $('#studioStatusText');
    if (!wrap || !label) return;
    wrap.classList.toggle('is-busy', mode === 'busy');
    wrap.classList.toggle('is-error', mode === 'error');
    label.textContent = text;
  }
  NTE.setStudioStatus = setStudioStatus;

  /* ------------------------------------------------------------------ protected-tab fallback
     Used by student panels while the private overview is not loaded. Instead of showing
     a spinner forever it asks anonymous visitors to sign in, or offers a retry when a
     signed-in student's overview request failed. */
  NTE.overviewGate = function (tab, loadingText) {
    const safeTab = NTE.studentTabs.includes(tab) ? tab : 'ask';
    if (!NTE.isLoggedIn()) {
      const qs = 'next=' + encodeURIComponent('/?tab=' + safeTab);
      return `<div class="empty-state">
        <div class="empty-mark">${icon('lock')}</div>
        <h3>Sign in to <em>open the studio.</em></h3>
        <p>Asking, practising, progress and your source library are private to your account. Sign in and you will land straight back on this tab.</p>
        <div class="empty-actions">
          <a class="btn btn-cobalt" href="/auth?mode=login&${qs}">Sign in</a>
          <a class="btn btn-ghost" href="/auth?mode=register&${qs}">Create an account</a>
        </div>
      </div>`;
    }
    if (NTE.state.overviewError) {
      return `<div class="empty-state">
        <div class="empty-mark">${icon('alert')}</div>
        <h3>We couldn't load <em>your library.</em></h3>
        <p>${esc(NTE.state.overviewError)}</p>
        <div class="empty-actions"><button class="btn btn-cobalt" type="button" data-retry-overview>Try again</button></div>
      </div>`;
    }
    return `<div class="panel-card"><div class="exam-loading"><div class="spinner spinner-lg"></div><span>${esc(loadingText || 'Loading your library…')}</span></div></div>`;
  };

  function initOverviewRetry() {
    document.addEventListener('click', (e) => {
      const retry = e.target && e.target.closest ? e.target.closest('[data-retry-overview]') : null;
      if (!retry) return;
      const label = retry.textContent;
      retry.disabled = true;
      retry.textContent = 'Trying again…';
      NTE.refreshOverview().catch((err) => {
        toast((err && err.message) || 'Still could not load your library.', 'error');
        retry.disabled = false;
        retry.textContent = label;
      });
    });
  }

  NTE.selectedDocIds = function () {
    const ov = NTE.state.overview; if (!ov) return [];
    const valid = new Set((ov.docs || []).map(d => d.id));
    return NTE.state.askFilter.filter(id => valid.has(id));
  };

  /* ------------------------------------------------------------------ boot helpers */
  NTE.initCore = function () {
    initHeader();
    initTabs();
    initReveal();
    initConstellation();
    initOverviewRetry();
    NTE.loadAttempts();
    NTE.loadPrefs();
    const yr = $('#footerYear'); if (yr) yr.textContent = new Date().getFullYear();
    NTE.hooks.overview.push(() => { loadHeroPage(); });
  };
})();
