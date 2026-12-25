/* ==========================================================================
   Notes-to-Exam · main.js — boot sequence, auth header, deep links, shortcuts
   ========================================================================== */
(function () {
  'use strict';
  const NTE = window.NTE;
  const { $, toast, state } = NTE;

  function updateAuthHeader(user) {
    const loggedIn = !!(user && user.id);
    const login = $('#authLoginBtn');
    const dashboard = $('#authDashboardBtn');
    const admin = $('#authAdminBtn');
    const logout = $('#authLogoutBtn');
    const chip = $('#authUserChip');
    const name = $('#authUserName');
    if (login) login.style.display = loggedIn ? 'none' : '';
    if (logout) logout.style.display = loggedIn ? '' : 'none';
    if (dashboard) dashboard.style.display = loggedIn ? '' : 'none';
    if (admin) admin.style.display = loggedIn && user.is_admin ? '' : 'none';
    if (chip) chip.style.display = loggedIn ? '' : 'none';
    if (name && loggedIn) name.textContent = user.full_name || user.email || 'Student';
  }

  function initAuthUi() {
    const logout = $('#authLogoutBtn');
    if (!logout) return;
    logout.addEventListener('click', async () => {
      logout.disabled = true;
      try {
        await NTE.api('/api/auth/logout', { method: 'POST', noAuthRedirect: true });
      } catch (e) { /* the local UI still resets below */ }
      NTE.setUser(null);
      updateAuthHeader(null);
      window.location.assign('/');
    });
  }

  function deepLinkTab() {
    const valid = ['ask', 'practice', 'progress', 'library'];
    try {
      const params = new URLSearchParams(location.search);
      const fromQuery = (params.get('tab') || '').toLowerCase();
      if (valid.includes(fromQuery)) return fromQuery;
      const hash = (location.hash || '').replace(/^#/, '').toLowerCase();
      if (hash.startsWith('tab=')) {
        const v = hash.slice(4);
        if (valid.includes(v)) return v;
      }
      if (valid.includes(hash)) return hash;
    } catch (e) { /* ignore */ }
    return null;
  }

  function initShortcuts() {
    document.addEventListener('keydown', (e) => {
      if (e.key !== '/' || e.ctrlKey || e.metaKey || e.altKey) return;
      const t = e.target || {};
      const tag = (t.tagName || '').toLowerCase();
      if (tag === 'input' || tag === 'textarea' || tag === 'select' || t.isContentEditable) return;
      if (state.tab !== 'ask') return;
      const input = $('#chatInput');
      if (input && !input.disabled) { e.preventDefault(); input.focus(); }
    });
  }

  async function boot() {
    try {
      NTE.initCore();
      initAuthUi();
      if (NTE.Lens) NTE.Lens.init();
      if (NTE.Ask) NTE.Ask.init();
      if (NTE.Practice) {
        NTE.Practice.init();
        if (NTE.Practice.initExam) NTE.Practice.initExam();
      }
      if (NTE.Progress) NTE.Progress.init();
      if (NTE.Library) NTE.Library.init();
      initShortcuts();

      // The homepage stays public. Only signed-in students load their private shelf;
      // visitors see the landing page with Log in / Create account buttons.
      const user = await NTE.loadAuth();
      updateAuthHeader(user);

      if (user) {
        try {
          await NTE.refreshOverview();
        } catch (err) {
          NTE.setStudioStatus('Could not load your library — refresh to retry', 'error');
          toast(err.message || 'Could not load your library.', 'error');
        }
      } else {
        NTE.setStudioStatus('Sign in to add sources, ask questions and practise', 'ready');
      }

      const startTab = deepLinkTab();
      if (startTab && !NTE.requireAuth('/?tab=' + encodeURIComponent(startTab))) {
        // Anonymous deep link (for example /#practice): the auth guard is redirecting.
        return;
      }
      if (startTab && startTab !== 'ask') NTE.goTab(startTab);
      else NTE.moveIndicator();

      window.addEventListener('hashchange', () => {
        const tab = deepLinkTab();
        if (tab && tab !== state.tab) NTE.goTab(tab);
      });
    } catch (err) {
      console.error('[Notes-to-Exam] boot failed', err);
    }
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
  else boot();

  window.addEventListener('error', (e) => {
    if (e && e.message && /ResizeObserver/.test(e.message)) return;
  });
})();
