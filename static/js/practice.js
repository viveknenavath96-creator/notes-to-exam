/* ==========================================================================
   Notes-to-Exam · practice.js — quiz builder & quiz lifecycle
   (Exam runner and results live in exam.js; shared via NTE.Practice.)
   ========================================================================== */
(function () {
  'use strict';
  const NTE = window.NTE;
  const P = NTE.Practice = NTE.Practice || {};
  const { $, esc, icon, api, fmt, toast, state, clampCount } = NTE;

  let root = null;
  let busyGenerating = false;

  const TYPE_INFO = {
    mcq: { name: 'Multiple choice', desc: 'Cloze sentences and definition matching', icon: 'list', cls: 'cf-mcq', max: 10 },
    truefalse: { name: 'True / False', desc: 'Statement traps with one term swapped', icon: 'tf', cls: 'cf-tf', max: 10 },
    short: { name: 'Short answer', desc: 'Explain in your words, graded on key ideas', icon: 'text', cls: 'cf-short', max: 4 },
  };
  const TYPE_ORDER = ['mcq', 'truefalse', 'short'];
  const MODE_COPY = {
    mock: { label: 'Mock exam', sub: 'Timed · graded at the end', hint: 'Exam conditions: a countdown timer, no feedback until you submit, then a full graded review with weak-topic analytics.' },
    practice: { label: 'Practice set', sub: 'Instant check · no timer', hint: 'Low-stakes rehearsal: check each answer as you go, see rubrics and model answers immediately, then submit for the full report.' },
  };

  function scrollToStudio() {
    const studio = $('#studio');
    if (studio) studio.scrollIntoView({ behavior: NTE.prefersReduced() ? 'auto' : 'smooth', block: 'start' });
  }
  P.scrollToStudio = scrollToStudio;

  function prefs() { return state.prefs; }

  /* The working set: explicit picks when present, otherwise the default scope
     (the learner's own sources; the demo pack only when it is all there is). */
  function scopeDocIds() {
    const ov = state.overview;
    const picked = prefs().docIds;
    if (picked.length) return picked.slice();
    return ov ? NTE.defaultDocIds(ov) : [];
  }

  function allowedTopics() {
    const ov = state.overview; const topics = (ov && ov.topics) || [];
    const allow = new Set(scopeDocIds());
    return topics.filter(t => allow.has(t.doc_id));
  }

  function pruneTopics() {
    const valid = new Set(allowedTopics().map(t => t.name));
    prefs().topics = prefs().topics.filter(t => valid.has(t));
  }

  function builderTotals() {
    const c = prefs().counts;
    const total = (c.mcq || 0) + (c.truefalse || 0) + (c.short || 0);
    const points = (c.mcq || 0) + (c.truefalse || 0) + 2 * (c.short || 0);
    const minutes = Math.max(2, Math.round(total * (prefs().mode === 'mock' ? 1.2 : 0.9)));
    return { total, points, minutes };
  }

  /* ------------------------------------------------------------------ builder */
  P.renderBuilder = function () {
    if (!root) root = $('#practiceRoot'); if (!root) return;
    const ov = state.overview;
    if (!ov) {
      // Never spin forever: anonymous visitors are asked to sign in, and a failed
      // overview request offers a retry instead of an endless loader.
      root.innerHTML = NTE.overviewGate('practice', 'Loading your library…');
      return;
    }
    const docs = ov.docs || [];
    if (!docs.length) {
      root.innerHTML = `<div class="empty-state">
        <div class="empty-mark">${icon('note')}</div>
        <h3>Add a source to <em>start practising.</em></h3>
        <p>Mock exams and practice sets are generated from your indexed pages. Upload a PDF or paste your notes in the Library tab — or load the optional demo pack if you just want to look around first.</p>
        <div class="empty-actions">
          <button class="btn btn-cobalt" type="button" data-goto-tab="library">Open the Library</button>
        </div>
      </div>`;
      return;
    }
    pruneTopics();
    const p = prefs(); const totals = builderTotals(); const mode = MODE_COPY[p.mode];
    const topicsShown = allowedTopics();
    const docIdsValid = new Set(docs.map(d => d.id));
    const selectedDocs = p.docIds.filter(id => docIdsValid.has(id));
    const totalAll = totals.total;
    const defaultIds = new Set(NTE.defaultDocIds(ov));
    const defaultDocs = docs.filter(d => defaultIds.has(d.id));
    const userDocs = docs.filter(d => !d.is_demo);
    const hasDemo = docs.some(d => d.is_demo);
    const scopeKind = NTE.defaultScopeKind(ov);
    const defaultScopeLabel = scopeKind === 'demo' ? 'Demo pack' : (userDocs.length ? 'My sources' : 'All sources');
    const resetLabel = scopeKind === 'demo'
      ? `Use all ${defaultDocs.length} demo sources`
      : (userDocs.length ? 'Use only my sources' : `Use all ${docs.length} sources`);
    const defaultHint = scopeKind === 'user' && hasDemo
      ? `${defaultDocs.length} of yours included · demo pack excluded`
      : `all ${defaultDocs.length} sources included`;

    const countField = type => {
      const info = TYPE_INFO[type]; const val = p.counts[type] || 0;
      const canDec = val > 0 && !(val <= 1 && totalAll <= 1);
      const canInc = val < info.max;
      return `<div class="count-field ${info.cls} ${val === 0 ? 'is-off' : ''}">
        <div class="cf-head"><span class="cf-ico">${icon(info.icon)}</span><span class="cf-name">${info.name}</span></div>
        <p class="cf-desc">${info.desc}</p>
        <div class="stepper">
          <button class="step-btn" type="button" data-step="dec" data-type="${type}" aria-label="Fewer ${info.name} questions" ${canDec ? '' : 'disabled'}>−</button>
          <span class="step-val" aria-live="polite">${val}</span>
          <button class="step-btn" type="button" data-step="inc" data-type="${type}" aria-label="More ${info.name} questions" ${canInc ? '' : 'disabled'}>+</button>
        </div>
      </div>`;
    };

    const orderedDocs = docs.slice().sort((a, b) => Number(!!a.is_demo) - Number(!!b.is_demo));
    const docChips = orderedDocs.map(d => {
      const on = selectedDocs.includes(d.id);
      const short = (d.short_title || d.title || '').split('·')[0].trim() || d.title;
      const tag = d.is_demo ? 'demo pack · ' : (hasDemo ? 'yours · ' : '');
      return `<button class="pick-chip ${on ? 'is-selected' : ''} ${d.is_demo ? 'is-demo' : ''}" type="button" data-doc-toggle="${esc(d.id)}" aria-pressed="${on}">
        <span class="pick-box">${icon('check')}</span><span>${esc(d.title || d.short_title)}</span><span class="pick-meta">${esc(tag)}${esc(short)} · ${d.page_count}p</span>
      </button>`;
    }).join('');

    const topicPicks = topicsShown.map(t => {
      const on = p.topics.includes(t.name);
      return `<button class="topic-pick ${on ? 'is-selected' : ''}" type="button" data-topic-toggle="${esc(t.name)}" aria-pressed="${on}">
        <span class="pick-box">${icon('check')}</span><span>${esc(t.name)}</span>
      </button>`;
    }).join('');

    const blueprint = p.mode === 'mock'
      ? ['Exam conditions — feedback only after you submit', 'Countdown timer set from the suggested length', 'Full review with rubrics, model answers and citations', 'Weak-topic radar builds a focus queue automatically']
      : ['Instant check after every question', 'Rubric feedback on short answers as you go', 'No timer pressure — work at your own pace', 'Submit whenever you are ready for the full report'];

    const summaryBits = [];
    summaryBits.push(`<b>${totalAll}</b> ${totalAll === 1 ? 'question' : 'questions'}`);
    summaryBits.push(`<b>${totals.points}</b> points`);
    summaryBits.push(`about <b>${totals.minutes} min</b>`);
    summaryBits.push(selectedDocs.length ? `<b>${selectedDocs.length}</b> ${selectedDocs.length === 1 ? 'source' : 'sources'} selected` : `<b>${esc(defaultScopeLabel)}</b>${scopeKind === 'user' && hasDemo ? ' only' : ''}`);
    summaryBits.push(p.topics.length ? `<b>${p.topics.length}</b> focus ${p.topics.length === 1 ? 'topic' : 'topics'}` : '<b>All topics</b>');

    root.innerHTML = `<div class="practice-layout">
      <section class="panel-card builder-card">
        <div class="panel-kicker"><i></i> Exam builder · ${esc(ov.course || 'Your course')}</div>
        <h3 class="panel-title">Build a <em>${p.mode === 'mock' ? 'mock exam' : 'practice set'}</em> from your notes.</h3>
        <p class="panel-sub">Choose the format, the mix of question types and the topics you want to be tested on. Every question is generated from your indexed pages and keeps a source line for review.</p>

        <div class="mode-toggle" role="group" aria-label="Quiz mode">
          ${['mock', 'practice'].map(m => `<button class="mode-btn ${p.mode === m ? 'is-active' : ''}" type="button" data-mode="${m}" aria-pressed="${p.mode === m}">
            <b>${icon(m === 'mock' ? 'clock' : 'spark')} ${MODE_COPY[m].label}</b><small>${MODE_COPY[m].sub}</small>
          </button>`).join('')}
        </div>
        <p class="mode-hint">${mode.hint}</p>

        <div class="builder-section">
          <div class="builder-label"><h4>Question mix <span>· ${totals.total} total</span></h4><button class="label-action" type="button" data-counts-reset>Reset mix</button></div>
          <div class="count-grid">${TYPE_ORDER.map(countField).join('')}</div>
          <div class="count-foot"><span>Questions with 0 count are left out. Short answers are worth 2 points each.</span></div>
        </div>

        <div class="builder-section">
          <div class="builder-label"><h4>Sources <span>· which documents</span></h4>${selectedDocs.length ? `<button class="label-action" type="button" data-docs-all>${esc(resetLabel)}</button>` : `<span class="label-hint" data-scope-hint>${esc(defaultHint)}</span>`}</div>
          <div class="picker-chips">${docChips}</div>
        </div>

        <div class="builder-section">
          <div class="builder-label"><h4>Topics <span>· focus your studying</span></h4>${p.topics.length ? `<button class="label-action" type="button" data-topics-clear>Clear ${p.topics.length} selected</button>` : `<span class="label-hint">all ${topicsShown.length} topics included</span>`}</div>
          <div class="topic-picker">${topicPicks || `<div class="topic-empty-note">The selected sources have no topic index yet. Pick different sources or add notes.</div>`}</div>
        </div>

        <div class="builder-summary">${summaryBits.map((b, i) => (i ? '<i></i>' : '') + `<span>${b}</span>`).join('')}</div>
        <div class="builder-actions">
          <button class="btn btn-cobalt btn-lg" id="generateQuizBtn" type="button" ${totalAll < 1 ? 'disabled' : ''}>${icon(p.mode === 'mock' ? 'play' : 'spark')} Generate ${p.mode === 'mock' ? 'mock exam' : 'practice set'} ${icon('arrowRight')}</button>
          <button class="btn btn-ghost" id="randomizeBuilder" type="button" title="Randomise the blueprint and generate immediately">${icon('refresh')} Surprise me</button>
        </div>
      </section>

      <aside class="practice-side">
        <div class="blueprint-card">
          <div class="panel-kicker"><i></i> Blueprint</div>
          <h3 class="bp-title">${p.mode === 'mock' ? 'Ready for <em>exam conditions.</em>' : 'Ready for a <em>low-stakes drill.</em>'}</h3>
          <ul class="bp-list">${blueprint.map((b, i) => `<li><b>0${i + 1}</b><span>${b}</span></li>`).join('')}</ul>
          <div class="bp-foot">${totalAll} questions · ${totals.points} pts · ~${totals.minutes} min</div>
        </div>
        <div class="panel-card tips-card">
          <div class="panel-kicker"><i></i> Study notes</div>
          <ul class="tip-list">
            <li><b>1</b><span><strong>Mix the formats.</strong> Recall (multiple choice), recognition (true/false) and production (short answer) test different things.</span></li>
            <li><b>2</b><span><strong>Start where it hurts.</strong> Open <em>Progress</em> first and drill the topics below 70%.</span></li>
            <li><b>3</b><span><strong>Read every miss.</strong> Each review item links to the exact highlighted page — fix the story, not just the letter.</span></li>
          </ul>
        </div>
      </aside>
    </div>`;
  };

  function renderLoading(text) {
    if (!root) root = $('#practiceRoot'); if (!root) return;
    root.innerHTML = `<div class="panel-card"><div class="exam-loading"><div class="spinner spinner-lg"></div><span>${esc(text || 'Building your questions from the indexed pages…')}</span></div></div>`;
  }

  P.renderCurrent = function () {
    if (!root) root = $('#practiceRoot'); if (!root) return;
    if (state.quizView === 'taking' && state.quiz) { if (P.renderExam) P.renderExam({ preserveScroll: true, silent: true }); return; }
    if (state.quizView === 'results' && state.quizResult) { if (P.renderResults) P.renderResults(state.quizResult); return; }
    if (state.quizView === 'loading') { renderLoading(); return; }
    P.renderBuilder();
  };

  /* ------------------------------------------------------------------ generating */
  function builderPayload() {
    const p = prefs();
    const payload = { mode: p.mode, counts: Object.assign({}, p.counts) };
    if (p.docIds.length) payload.doc_ids = p.docIds.slice();
    if (p.topics.length) payload.topics = p.topics.slice();
    return payload;
  }

  async function generateAndStart(payload, opts) {
    const o = opts || {};
    if (busyGenerating) return;
    busyGenerating = true;
    if (o.loadingText) { state.quizView = 'loading'; renderLoading(o.loadingText); }
    if (!o.loadingText) {
      const btn = $('#generateQuizBtn');
      if (btn) { btn.disabled = true; btn.innerHTML = `<span class="spinner"></span> Building your ${payload.mode === 'mock' ? 'exam' : 'set'}…`; }
      const surprise = $('#randomizeBuilder'); if (surprise) surprise.disabled = true;
    }
    NTE.setStudioStatus('Generating questions from your indexed pages…', 'busy');
    try {
      const quiz = await api('/api/quizzes', { method: 'POST', body: payload });
      busyGenerating = false;
      P.startQuiz(quiz);
    } catch (err) {
      busyGenerating = false;
      state.quizView = 'builder';
      if (err && err.status === 401) return;  // session expired: api() is redirecting to login
      toast(err.message || 'Could not generate a quiz from that selection.', 'error');
      P.renderCurrent();
      NTE.refreshOverview().catch(() => {});
    }
  }

  P.startQuiz = function (quiz) {
    if (!quiz || !Array.isArray(quiz.questions) || !quiz.questions.length) { toast('That quiz came back empty. Try a different selection.', 'error'); return; }
    if (P.stopTimer) P.stopTimer();
    state.quiz = quiz;
    state.quizAnswers = {}; state.quizChecks = {}; state.quizResult = null;
    state.quizIndex = 0; state.quizView = 'taking'; state.quizSubmitting = false; state.quizTimeUp = false;
    state.quizStartedAt = Date.now();
    state.quizDeadline = state.quizStartedAt + Math.max(1, Number(quiz.suggested_minutes) || 10) * 60000;
    if (P.resetCheckState) P.resetCheckState();
    state.resultFilter = 'all';
    if (state.tab !== 'practice') NTE.goTab('practice', { scroll: true });
    P.renderCurrent();
    NTE.setStudioStatus(NTE.statusReadyText(), 'ready');
    if (P.startTimer) P.startTimer();
    if (P.scrollToExamTop) P.scrollToExamTop(); else scrollToStudio();
    const first = quiz.questions[0];
    toast(`${quiz.questions.length} questions ready · ${quiz.suggested_minutes || 10} min suggested`, 'info');
    NTE.announce(`Quiz started: ${quiz.title}`);
    if (first && first.type === 'short') { /* focus handled by user */ }
  };

  P.newQuiz = function () {
    if (P.stopTimer) P.stopTimer();
    state.quiz = null; state.quizView = 'builder'; state.quizResult = null; state.quizChecks = {}; state.quizAnswers = {};
    if (P.resetCheckState) P.resetCheckState();
    NTE.goTab('practice', { scroll: true });
  };

  P.startTopicQuiz = function (topic, docIds) {
    const p = prefs();
    const scope = Array.isArray(docIds) ? docIds.filter(Boolean) : [];
    p.mode = 'practice'; p.topics = topic ? [topic] : []; p.docIds = scope.slice();
    p.counts = { mcq: 4, truefalse: 2, short: 1 };
    NTE.savePrefs();
    NTE.goTab('practice', { scroll: true });
    const payload = { mode: 'practice', counts: Object.assign({}, p.counts), topics: topic ? [topic] : undefined };
    if (scope.length) payload.doc_ids = scope.slice();
    generateAndStart(payload, { loadingText: `Building a focused practice set on “${topic}”…` });
  };

  P.startFocusQuiz = function (topics, kind, docIds) {
    const list = (topics || []).filter(Boolean);
    if (!list.length) { P.newQuiz(); return; }
    const p = prefs();
    const scope = Array.isArray(docIds) ? docIds.filter(Boolean) : [];
    p.mode = 'practice'; p.topics = list.slice(); p.docIds = scope.slice();
    p.counts = { mcq: 4, truefalse: 2, short: 1 };
    NTE.savePrefs();
    NTE.goTab('practice', { scroll: true });
    const payload = { mode: 'practice', counts: Object.assign({}, p.counts), topics: list };
    if (scope.length) payload.doc_ids = scope.slice();
    generateAndStart(payload, { loadingText: `Building a ${kind === 'developing' ? 'development' : 'focus'} set on ${list.length === 1 ? '“' + list[0] + '”' : list.length + ' topics'}…` });
  };

  P.retakeResult = function (result) {
    if (!result) return;
    const live = state.quiz && result.quiz_id && state.quiz.id === result.quiz_id;
    if (live) {
      P.startQuiz(state.quiz);
      toast('Retake started — answers cleared and timer reset.', 'info');
      return;
    }
    NTE.goTab('practice', { scroll: true });
    state.quizView = 'loading'; renderLoading('Reopening that exam…');
    if (P.stopTimer) P.stopTimer();
    api(`/api/quizzes/${encodeURIComponent(result.quiz_id)}`)
      .then(quiz => { P.startQuiz(quiz); })
      .catch((err) => {
        if (err && err.status === 401) return;  // session expired: api() is redirecting to login
        const p = prefs();
        const payload = { mode: result.mode === 'practice' ? 'practice' : 'mock', counts: Object.assign({}, p.counts) };
        if (result.topics && result.topics.length) payload.topics = result.topics.slice();
        if (Array.isArray(result.doc_ids) && result.doc_ids.length) payload.doc_ids = result.doc_ids.slice();
        toast('That exam is no longer on the server — generated a fresh one with the same blueprint.', 'info');
        generateAndStart(payload, { loadingText: 'Generating a fresh exam…' });
      });
  };

  P.viewResult = function (result) {
    if (!result) return;
    if (P.stopTimer) P.stopTimer();
    state.quiz = null; state.quizResult = result; state.quizView = 'results'; state.resultFilter = 'all';
    NTE.goTab('practice', { scroll: true });
  };

  P.generateFromBuilder = function () {
    const totals = builderTotals();
    if (totals.total < 1) { toast('Pick at least one question type first.', 'info'); return; }
    const payload = builderPayload();
    if (payload.topics && !payload.topics.length) delete payload.topics;
    if (payload.doc_ids && !payload.doc_ids.length) delete payload.doc_ids;
    NTE.savePrefs();
    generateAndStart(payload);
  };

  function surprise() {
    const ov = state.overview; if (!ov || !ov.docs || !ov.docs.length) return;
    const p = prefs();
    p.mode = Math.random() < 0.55 ? 'mock' : 'practice';
    p.counts = {
      mcq: clampCount('mcq', 3 + Math.floor(Math.random() * 4)),
      truefalse: clampCount('truefalse', 1 + Math.floor(Math.random() * 3)),
      short: clampCount('short', 1 + Math.floor(Math.random() * 2)),
    };
    p.docIds = []; p.topics = [];
    /* Randomise inside the default working set only — never drag the demo pack
       into a learner's exam when they have their own sources. */
    const scopeIds = NTE.defaultDocIds(ov);
    if ((scopeIds.length > 2) && Math.random() < 0.45) {
      const shuffled = scopeIds.slice().sort(() => Math.random() - 0.5);
      p.docIds = shuffled.slice(0, Math.max(2, Math.ceil(shuffled.length * 0.6)));
    }
    const pool = allowedTopics();
    if (pool.length > 3 && Math.random() < 0.35) {
      const shuffled = pool.map(t => t.name).sort(() => Math.random() - 0.5);
      p.topics = shuffled.slice(0, 2);
    }
    NTE.savePrefs();
    P.renderBuilder();
    P.generateFromBuilder();
  }

  /* ------------------------------------------------------------------ builder events */
  function onRootClick(e) {
    const modeBtn = e.target.closest('[data-mode]');
    if (modeBtn) { prefs().mode = modeBtn.getAttribute('data-mode') === 'practice' ? 'practice' : 'mock'; NTE.savePrefs(); P.renderBuilder(); return; }

    const step = e.target.closest('[data-step]');
    if (step) {
      const type = step.getAttribute('data-type'); const dir = step.getAttribute('data-step');
      const totals = builderTotals(); const val = prefs().counts[type] || 0;
      let next = clampCount(type, val + (dir === 'inc' ? 1 : -1));
      if (dir === 'dec' && val <= 1 && totals.total <= 1) next = val;
      prefs().counts[type] = next; NTE.savePrefs(); P.renderBuilder();
      const again = root.querySelector(`[data-step="${dir}"][data-type="${type}"]`);
      if (again && !again.disabled) again.focus({ preventScroll: true });
      return;
    }
    const reset = e.target.closest('[data-counts-reset]');
    if (reset) { prefs().counts = { mcq: 5, truefalse: 3, short: 2 }; NTE.savePrefs(); P.renderBuilder(); return; }

    const docBtn = e.target.closest('[data-doc-toggle]');
    if (docBtn) {
      const id = docBtn.getAttribute('data-doc-toggle'); const p = prefs();
      if (p.docIds.includes(id)) p.docIds = p.docIds.filter(x => x !== id);
      else p.docIds.push(id);
      pruneTopics(); NTE.savePrefs(); P.renderBuilder(); return;
    }
    const docsAll = e.target.closest('[data-docs-all]');
    if (docsAll) { prefs().docIds = []; pruneTopics(); NTE.savePrefs(); P.renderBuilder(); return; }

    const topicBtn = e.target.closest('[data-topic-toggle]');
    if (topicBtn) {
      const name = topicBtn.getAttribute('data-topic-toggle'); const p = prefs();
      if (p.topics.includes(name)) p.topics = p.topics.filter(x => x !== name);
      else p.topics.push(name);
      NTE.savePrefs(); P.renderBuilder(); return;
    }
    const topicsClear = e.target.closest('[data-topics-clear]');
    if (topicsClear) { prefs().topics = []; NTE.savePrefs(); P.renderBuilder(); return; }

    if (e.target.closest('#generateQuizBtn')) { P.generateFromBuilder(); return; }
    if (e.target.closest('#randomizeBuilder')) { surprise(); return; }
  }

  P.init = function () {
    root = $('#practiceRoot'); if (!root) return;
    root.addEventListener('click', onRootClick);
    NTE.hooks.tab.practice = () => { P.renderCurrent(); };
    NTE.hooks.overview.push(() => {
      if (state.tab === 'practice' && state.quizView === 'builder') P.renderBuilder();
    });
    P.renderCurrent();
  };

  P.builderTotals = builderTotals;
})();
