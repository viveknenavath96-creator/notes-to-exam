/* ==========================================================================
   Notes-to-Exam · ask.js — grounded Q&A thread, citations, follow-ups
   ========================================================================== */
(function () {
  'use strict';
  const NTE = window.NTE;
  const { $, $$, esc, icon, api, fmt, toast, state } = NTE;

  const els = {};
  let seq = 0;
  const INTENT_LABEL = {
    definition: 'Definition', compare: 'Compare', process: 'How it works', summary: 'Summary',
    list: 'Key points', general: 'Explanation', formula: 'Formula',
  };

  function cache() {
    els.thread = $('#chatThread'); els.scroll = $('#chatScroll');
    els.form = $('#chatForm'); els.input = $('#chatInput'); els.send = $('#sendBtn');
    els.suggest = $('#askSuggestions'); els.tryList = $('#tryList');
    els.filter = $('#sourceFilter'); els.filterMenu = $('#sourceFilterMenu'); els.filterCount = $('#sourceFilterCount');
    els.scope = $('#chatScopeLabel'); els.clear = $('#clearChatBtn');
  }

  function defaultTopics() {
    const ov = state.overview; if (!ov) return [];
    const scope = new Set(NTE.defaultDocIds(ov));
    return (ov.topics || []).filter(t => scope.has(t.doc_id));
  }

  function suggestions() {
    const ov = state.overview;
    const s = ov && Array.isArray(ov.suggestions) ? ov.suggestions.filter(Boolean) : [];
    if (s.length) return s;
    /* No derived starters: fall back to topics from the default working set only. */
    return defaultTopics().slice(0, 4).map(t => `Summarize ${t.name}`);
  }

  /* ------------------------------------------------------------------ source filter */
  function defaultLabelFor(ov) {
    if (!ov || !(ov.docs || []).length) return 'No sources';
    if (ov.default_scope === 'demo') return 'Demo pack';
    if (ov.default_scope === 'user') return 'My sources';
    return 'All sources';
  }

  function renderSourceMenu() {
    const ov = state.overview;
    const docs = ((ov && ov.docs) || []).slice().sort((a, b) => Number(!!a.is_demo) - Number(!!b.is_demo));
    if (!els.filterMenu) return;
    if (!docs.length) {
      els.filterMenu.innerHTML = `<div class="topic-empty-note" style="padding:14px 10px">No sources yet. Upload a PDF or paste notes in the Library tab.</div>`;
      updateScope();
      return;
    }
    const all = state.askFilter.length === 0;
    const userCount = docs.filter(d => !d.is_demo).length;
    const demoCount = docs.length - userCount;
    let allSub;
    if (ov.default_scope === 'demo') allSub = `${fmt.plural(docs.length, 'demo document')}`;
    else if (userCount && demoCount) allSub = `${fmt.plural(userCount, 'document')} of yours · demo pack excluded`;
    else if (docs.length === 1 && userCount) allSub = 'Your only document';
    else if (userCount) allSub = `${fmt.plural(userCount, 'document')} of yours`;
    else allSub = `${fmt.plural(docs.length, 'document')} in your library`;
    els.filterMenu.innerHTML = `
      <label class="sf-option is-all">
        <input type="checkbox" data-sf-all ${all ? 'checked' : ''}>
        <span>${esc(defaultLabelFor(ov))} <small>${esc(allSub)}</small></span>
      </label>
      ${docs.map(d => `
        <label class="sf-option">
          <input type="checkbox" data-sf-doc value="${esc(d.id)}" ${state.askFilter.includes(d.id) ? 'checked' : ''}>
          <span>${esc(d.short_title || d.title)}<small>${esc(d.kind === 'pdf' ? 'PDF' : 'Notes')} · ${fmt.plural(d.page_count, 'page')}${d.is_demo ? ' · demo pack' : ' · yours'}</small></span>
        </label>`).join('')}`;
    updateScope();
  }

  function updateScope() {
    const ov = state.overview; const docs = (ov && ov.docs) || [];
    const picked = state.askFilter.filter(id => docs.some(d => d.id === id));
    let text = defaultLabelFor(ov);
    if (picked.length === 1) text = (docs.find(d => d.id === picked[0]) || {}).short_title || '1 source';
    else if (picked.length > 1) text = `${picked.length} of ${docs.length} sources`;
    if (els.scope) els.scope.textContent = text;
    if (els.filterCount) els.filterCount.textContent = picked.length ? String(picked.length) : 'All';
  }

  function onFilterChange(e) {
    const t = e.target;
    if (t.matches('[data-sf-all]')) {
      state.askFilter = [];
      renderSourceMenu();
    } else if (t.matches('[data-sf-doc]')) {
      const id = t.value;
      if (t.checked) { if (!state.askFilter.includes(id)) state.askFilter.push(id); }
      else state.askFilter = state.askFilter.filter(x => x !== id);
      renderSourceMenu();
    }
  }

  /* ------------------------------------------------------------------ suggestions / try list */
  function renderSuggestions() {
    const list = suggestions();
    if (els.suggest) {
      els.suggest.innerHTML = list.slice(0, 5).map(q => `<button class="suggest-pill" type="button" data-suggest="${esc(q)}">${esc(q)}</button>`).join('');
    }
    if (els.tryList) {
      els.tryList.innerHTML = list.slice(0, 4).map(q => `<li><button type="button" data-suggest="${esc(q)}">${esc(q)}</button></li>`).join('')
        || '<li><button type="button" data-goto-tab="library">Add sources first</button></li>';
    }
  }

  function renderEmpty() {
    const list = suggestions();
    const prompts = list.slice(0, 4);
    const ov = state.overview;
    const hasDocs = ov && ov.docs && ov.docs.length;
    els.thread.innerHTML = `<div class="chat-empty">
      <svg class="chat-empty-mark" viewBox="0 0 64 64" fill="none" aria-hidden="true">
        <circle cx="32" cy="32" r="28" stroke="currentColor" stroke-width="1.6" stroke-dasharray="3 5"/>
        <path d="M22 40V22l20 18V20" stroke="currentColor" stroke-width="3.4" stroke-linecap="round" stroke-linejoin="round"/>
        <circle cx="48" cy="17" r="5" fill="var(--coral-fill)"/>
      </svg>
      <h3>Ask your notes <em>anything.</em></h3>
      <p>${hasDocs ? (NTE.defaultScopeKind(ov) === 'demo' ? 'Every answer is pulled from the loaded demo pack — with numbered receipts you can open to the exact highlighted line. Load your own PDFs or notes to study your material instead.' : 'Every answer is assembled from sentences in your own pages — with numbered receipts you can open to the exact highlighted line.') : 'Your library is empty. Upload a PDF or paste some notes in the Library tab, then come back and ask away. Nothing is answered from sample content.'}</p>
      ${hasDocs && prompts.length ? `<div class="empty-prompts">${prompts.map(q => `<button class="empty-prompt" type="button" data-suggest="${esc(q)}">${esc(q)}</button>`).join('')}</div>` : `<div class="empty-actions"><button class="btn btn-cobalt" type="button" data-goto-tab="library">${hasDocs ? 'Open the Library' : 'Add your first source'}</button></div>`}
    </div>`;
  }

  /* ------------------------------------------------------------------ answer rendering */
  function citeChips(nums, msgId, citations) {
    if (!nums || !nums.length) return '';
    const valid = new Set((citations || []).map(c => c.n));
    return nums.filter(n => valid.has(n)).map(n =>
      `<button class="cite-chip" type="button" data-cite-open="${n}" data-msg="${esc(msgId)}" aria-label="Open source ${n}" title="Open source ${n} at the exact page">${n}</button>`
    ).join('');
  }

  function confClass(label) {
    const l = String(label || '').toLowerCase();
    if (l === 'strong') return 'conf-strong';
    if (l === 'moderate') return 'conf-moderate';
    return 'conf-weak';
  }

  function renderAnswerBody(item) {
    const a = item.answer; const msgId = item.id;
    if (item.typing) {
      return `<div class="typing-bubble" role="status"><span class="typing-dots"><i></i><i></i><i></i></span><span class="typing-text">Searching your pages and checking receipts…</span></div>`;
    }
    if (item.error) {
      return `<div class="notfound-card">
        <h4><span>Connection</span></h4>
        <p>${esc(item.error)}</p>
        <div class="followups"><button class="followup-chip" type="button" data-retry="${esc(item.retry || '')}">Try again</button></div>
      </div>`;
    }
    if (!a.found) {
      return `<div class="notfound-card">
        <h4><span>Not in your sources</span></h4>
        <h4 style="margin-top:6px;font-size:24px">I couldn't find this in your notes — so I won't guess.</h4>
        <p>${esc(a.message || 'Try rephrasing with terms that appear in your notes, or add the reading that covers it.')}</p>
        ${(a.suggestions && a.suggestions.length) ? `<div class="suggest-label">Try asking instead</div><div class="suggest-chips">${a.suggestions.slice(0, 4).map(s => `<button class="suggest-chip" type="button" data-suggest="${esc(s)}">${esc(s)}</button>`).join('')}</div>` : ''}
      </div>`;
    }
    const cites = a.citations || [];
    const lead = a.lead || { text: '', citations: [] };
    const leadCites = (lead.citations && lead.citations.length) ? lead.citations : (cites.length ? [cites[0].n] : []);
    const points = (a.points || []).filter(p => p && p.text);
    const conf = a.confidence || {};
    const follow = (a.follow_ups || []).slice(0, 3);
    const meta = a.meta || {};
    const intent = INTENT_LABEL[a.intent] || (a.intent ? a.intent.charAt(0).toUpperCase() + a.intent.slice(1) : 'Answer');
    const score = typeof conf.score === 'number' ? Math.round(conf.score * 100) + '%' : '';
    const copyPayload = esc(a.plain_text || '');
    return `<div class="answer-card">
      <div class="answer-top">
        <span class="conf-badge ${confClass(conf.label)}">${esc(conf.label || 'Grounded')}${score ? ' · ' + score : ''}</span>
        <span class="answer-intent">${esc(intent)} · ${cites.length} ${cites.length === 1 ? 'receipt' : 'receipts'}</span>
      </div>
      <p class="answer-lead">${esc(lead.text)}${citeChips(leadCites, msgId, cites)}</p>
      ${points.length ? `<div class="answer-points">${points.map(p => `<p class="point">${esc(p.text)}${citeChips(p.citations, msgId, cites)}</p>`).join('')}</div>` : ''}
      <div class="answer-foot">
        <div class="cite-row">${cites.map(c => `<button class="source-chip" type="button" data-cite-open="${c.n}" data-msg="${esc(msgId)}" title="Open ${esc(c.doc_title || 'source')}, page ${c.page}">
          <span class="cite-n">${c.n}</span><span>${esc(c.doc_short || c.doc_title || 'Source')}</span><span class="cite-page">p.${c.page}</span>
        </button>`).join('')}</div>
        <div class="answer-actions">
          <span class="mono" style="font-size:9.5px;color:var(--faint);letter-spacing:.05em" title="Retrieval + answer time">${meta.total_ms ? Math.round(meta.total_ms) + ' ms' : ''}</span>
          <button class="text-btn" type="button" data-copy="${copyPayload}" title="Copy answer as text">${icon('copy')} Copy</button>
        </div>
      </div>
    </div>
    ${follow.length ? `<div class="followups">${follow.map(f => `<button class="followup-chip ${f.action === 'quiz' ? 'is-quiz' : ''}" type="button" data-follow-action="${esc(f.action || 'ask')}" data-follow-text="${esc(f.text || '')}" data-follow-topic="${esc(f.topic || '')}" data-follow-msg="${esc(msgId)}">${esc(f.text || '')}</button>`).join('')}</div>` : ''}`;
  }

  function renderThread() {
    const msgs = state.chat;
    if (!msgs.length) { renderEmpty(); return; }
    els.thread.innerHTML = msgs.map(m => {
      if (m.role === 'user') {
        return `<div class="msg msg-user" data-msg-id="${esc(m.id)}"><div class="bubble">${esc(m.text)}</div></div>`;
      }
      return `<div class="msg msg-ai" data-msg-id="${esc(m.id)}">
        <span class="avatar-sm" aria-hidden="true"><svg viewBox="0 0 32 32" fill="none"><circle cx="16" cy="16" r="15" fill="currentColor"/><path d="M10.5 21V11l11 10V11" stroke="var(--sheet)" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"/></svg></span>
        <div class="msg-body">${renderAnswerBody(m)}</div>
      </div>`;
    }).join('');
    scrollBottom();
  }

  function scrollBottom(smooth) {
    if (!els.scroll) return;
    requestAnimationFrame(() => {
      els.scroll.scrollTo({ top: els.scroll.scrollHeight, behavior: (smooth && !NTE.prefersReduced()) ? 'smooth' : 'auto' });
    });
  }

  function findMsg(id) { return state.chat.find(m => m.id === id); }

  /* ------------------------------------------------------------------ asking */
  async function askQuestion(question) {
    const q = String(question || '').trim();
    if (!q) return;
    // Asking is a student-only activity: sign in first, then come back to the Ask tab.
    if (!NTE.requireAuth('/?tab=ask')) return;
    if (state.askBusy) { toast('One question at a time — still searching…', 'info'); return; }
    const ov = state.overview;
    if (ov && (!ov.docs || !ov.docs.length)) {
      toast('Your library is empty. Add a source in the Library tab first.', 'info');
      NTE.goTab('library', { scroll: true });
      return;
    }
    if (els.input) { els.input.value = ''; autoSize(); }
    state.askBusy = true; setBusy(true);
    state.chat.push({ id: 'u' + (++seq), role: 'user', text: q });
    state.chat.push({ id: 'a' + (++seq), role: 'ai', typing: true });
    renderThread();
    NTE.announce('Searching your notes');
    const docIds = NTE.selectedDocIds();
    try {
      const data = await api('/api/ask', { method: 'POST', body: { question: q, doc_ids: docIds.length ? docIds : undefined } });
      const idx = state.chat.findIndex(m => m.role === 'ai' && m.typing);
      if (idx >= 0) state.chat.splice(idx, 1, { id: 'a' + (++seq), role: 'ai', answer: data, question: q, scopeDocIds: docIds.slice() });
      renderThread();
      NTE.announce(data.found ? 'Answer ready with citations' : 'No grounded answer found');
    } catch (err) {
      const idx = state.chat.findIndex(m => m.role === 'ai' && m.typing);
      if (idx >= 0) state.chat.splice(idx, 1, { id: 'a' + (++seq), role: 'ai', error: err.message || 'Something went wrong.', retry: q });
      renderThread();
      toast(err.message || 'Could not get an answer.', 'error');
    } finally {
      state.askBusy = false; setBusy(false);
      if (els.input && window.innerWidth > 720) els.input.focus({ preventScroll: true });
    }
  }
  NTE.askQuestion = askQuestion;

  function setBusy(busy) {
    if (els.send) { els.send.disabled = busy; els.send.setAttribute('aria-busy', String(busy)); }
    if (els.input) els.input.disabled = busy;
    NTE.setStudioStatus(busy ? 'Searching passages & verifying receipts…' : statusReadyText(), busy ? 'busy' : 'ready');
  }
  function statusReadyText() {
    return NTE.statusReadyText();
  }

  function autoSize() {
    const el = els.input; if (!el) return;
    el.style.height = 'auto';
    el.style.height = Math.min(el.scrollHeight, 148) + 'px';
  }

  /* ------------------------------------------------------------------ events */
  function onClick(e) {
    const citeBtn = e.target.closest('[data-cite-open]');
    if (citeBtn) {
      const m = findMsg(citeBtn.getAttribute('data-msg'));
      const n = Number(citeBtn.getAttribute('data-cite-open'));
      const c = m && m.answer && (m.answer.citations || []).find(x => x.n === n);
      if (c) NTE.openLensFromCitation(Object.assign({ accent: '#F25C33' }, c));
      return;
    }
    const copyBtn = e.target.closest('[data-copy]');
    if (copyBtn) { copyText(copyBtn.getAttribute('data-copy')); return; }

    const follow = e.target.closest('[data-follow-action]');
    if (follow) {
      const action = follow.getAttribute('data-follow-action');
      const text = follow.getAttribute('data-follow-text');
      const topic = follow.getAttribute('data-follow-topic');
      if (action === 'quiz') {
        /* Keep the quiz in the same scope the answer came from (the user's own
           sources by default; a selected source when one was explicitly picked). */
        const srcMsg = findMsg(follow.getAttribute('data-follow-msg') || '');
        const scopeIds = (srcMsg && srcMsg.scopeDocIds && srcMsg.scopeDocIds.length) ? srcMsg.scopeDocIds : undefined;
        if (topic && NTE.Practice && NTE.Practice.startTopicQuiz) { NTE.Practice.startTopicQuiz(topic, scopeIds); }
        else { NTE.goTab('practice', { scroll: true }); }
      } else if (text) { askQuestion(text); }
      return;
    }
    const suggest = e.target.closest('[data-suggest]');
    if (suggest) { askQuestion(suggest.getAttribute('data-suggest')); return; }

    const retry = e.target.closest('[data-retry]');
    if (retry) {
      const q = retry.getAttribute('data-retry');
      /* remove the failed AI card before retrying */
      state.chat = state.chat.filter(m => !(m.role === 'ai' && m.error && m.retry === q));
      state.chat = state.chat.filter((m, i, arr) => !(m.role === 'user' && m.text === q && i === arr.length - 1));
      renderThread();
      askQuestion(q);
    }
  }

  async function copyText(text) {
    try {
      if (navigator.clipboard && window.isSecureContext) await navigator.clipboard.writeText(text);
      else {
        const ta = document.createElement('textarea'); ta.value = text; ta.style.position = 'fixed'; ta.style.opacity = '0';
        document.body.appendChild(ta); ta.select(); document.execCommand('copy'); ta.remove();
      }
      toast('Answer copied to clipboard.');
    } catch (e) { toast('Could not copy automatically.', 'error'); }
  }

  function clearChat() {
    if (state.askBusy) return;
    state.chat = [];
    renderThread();
    if (els.input) { els.input.value = ''; autoSize(); els.input.focus({ preventScroll: true }); }
    toast('Started a fresh conversation.', 'info');
  }

  function init() {
    cache();
    if (!els.thread) return;
    els.form.addEventListener('submit', (e) => { e.preventDefault(); askQuestion(els.input.value); });
    els.input.addEventListener('input', autoSize);
    els.input.addEventListener('keydown', (e) => {
      if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); askQuestion(els.input.value); }
    });
    els.thread.addEventListener('click', onClick);
    if (els.suggest) els.suggest.addEventListener('click', onClick);
    if (els.tryList) els.tryList.addEventListener('click', onClick);
    els.filterMenu.addEventListener('change', onFilterChange);
    els.filter.addEventListener('toggle', () => { if (els.filter.open) els.filterMenu.scrollTop = 0; });
    document.addEventListener('click', (e) => { if (els.filter && els.filter.open && !els.filter.contains(e.target)) els.filter.open = false; });
    if (els.clear) els.clear.addEventListener('click', clearChat);

    NTE.hooks.overview.push(() => { renderSourceMenu(); renderSuggestions(); if (!state.chat.length) renderEmpty(); updateScope(); });
    renderEmpty();
    renderSuggestions();
  }

  NTE.Ask = { init, askQuestion, renderEmpty };
})();
