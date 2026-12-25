/* ==========================================================================
   Notes-to-Exam · progress.js — attempt history, trend, weak-topic radar
   ========================================================================== */
(function () {
  'use strict';
  const NTE = window.NTE;
  const { $, esc, icon, fmt, toast, state } = NTE;
  let root = null;
  let samplePromise = null;

  function masteryStatus(pct) { return pct >= 85 ? 'strong' : pct >= 70 ? 'developing' : 'weak'; }

  function aggregateTopics(attempts) {
    const map = new Map();
    attempts.forEach(a => {
      (a.topics || []).forEach(t => {
        const cur = map.get(t.topic) || { topic: t.topic, earned: 0, possible: 0, masterySum: 0, n: 0, sources: [], lastStatus: 'weak' };
        cur.earned += Number(t.earned || 0); cur.possible += Number(t.possible || 0);
        cur.masterySum += Number(t.mastery || 0); cur.n += 1; cur.lastStatus = t.status || cur.lastStatus;
        (t.sources || []).forEach(s => { if (!cur.sources.some(x => x.doc_id === s.doc_id && x.page === s.page)) cur.sources.push(s); });
        map.set(t.topic, cur);
      });
    });
    const out = Array.from(map.values()).map(x => {
      const mastery = x.possible > 0 ? (x.earned / x.possible) * 100 : (x.n ? x.masterySum / x.n : 0);
      return { topic: x.topic, mastery: Math.round(mastery * 10) / 10, attempts: x.n, earned: x.earned, possible: x.possible, sources: x.sources, status: masteryStatus(mastery) };
    });
    out.sort((a, b) => a.mastery - b.mastery || a.topic.localeCompare(b.topic));
    return out;
  }

  function trendSvg(attempts) {
    const data = attempts.slice(0, 8).reverse();
    const W = 300, H = 92, padX = 14, padTop = 14, padBot = 16;
    const n = data.length;
    const xAt = i => n === 1 ? W / 2 : padX + (i * (W - padX * 2)) / (n - 1);
    const yAt = v => padTop + (1 - Math.max(0, Math.min(100, v)) / 100) * (H - padTop - padBot);
    const pts = data.map((a, i) => [xAt(i), yAt(Number(a.percent || 0)), a]);
    const line = pts.map(p => `${p[0].toFixed(1)},${p[1].toFixed(1)}`).join(' ');
    const area = `${padX},${H - padBot} ${line} ${n === 1 ? W / 2 : W - padX},${H - padBot}`;
    const grid = [70, 85].map(v => `<line x1="${padX}" x2="${W - padX}" y1="${yAt(v).toFixed(1)}" y2="${yAt(v).toFixed(1)}" stroke="currentColor" stroke-opacity=".14" stroke-dasharray="3 4" stroke-width="1"/><text x="${W - padX}" y="${(yAt(v) - 4).toFixed(1)}" text-anchor="end" font-family="IBM Plex Mono, monospace" font-size="8" fill="currentColor" fill-opacity=".45">${v}%</text>`).join('');
    const dots = pts.map((p, i) => {
      const a = p[2]; const strong = Number(a.percent) >= 85;
      const col = Number(a.percent) < 70 ? 'var(--bad)' : strong ? 'var(--good)' : '#D2960F';
      return `<circle cx="${p[0].toFixed(1)}" cy="${p[1].toFixed(1)}" r="${i === n - 1 ? 5 : 3.6}" fill="${col}" stroke="var(--sheet)" stroke-width="2"><title>${esc(a.title || 'Attempt')}: ${fmt.pct(a.percent)}</title></circle>`;
    }).join('');
    return `<svg class="trend-svg" viewBox="0 0 ${W} ${H}" role="img" aria-label="Score trend across recent attempts">
      <defs><linearGradient id="trendFill" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="var(--cobalt-fill)" stop-opacity=".28"/><stop offset="1" stop-color="var(--cobalt-fill)" stop-opacity="0"/></linearGradient></defs>
      ${grid}
      <path d="M${area.replace(/ /g, ' L')} Z" fill="url(#trendFill)"/>
      <polyline points="${line}" fill="none" stroke="var(--cobalt-fill)" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"/>
      ${dots}
    </svg>`;
  }

  function scoreClass(p) { return p >= 85 ? '' : p >= 70 ? 'is-dev' : 'is-weak'; }

  function focusTopicsFor(attempts) {
    const agg = aggregateTopics(attempts);
    const weak = agg.filter(t => t.status === 'weak').map(t => t.topic);
    if (weak.length) return { topics: weak, kind: 'weak', agg };
    const dev = agg.filter(t => t.status === 'developing').map(t => t.topic);
    return { topics: dev, kind: dev.length ? 'developing' : 'clear', agg };
  }

  function historyRow(a, idx) {
    const isSample = !!a.is_sample;
    const id = isSample ? 'sample' : a.id;
    const weakN = (a.focus_topics || []).length;
    const meta = isSample
      ? `<span class="sample-flag">Sample attempt</span><span>Illustrative preview</span><span>${fmt.plural(a.question_count, 'question')}</span>`
      : `<span>${fmt.date(a.graded_at)}</span><span>${a.correct_count}/${a.question_count} correct</span>${weakN ? `<span>${fmt.plural(weakN, 'weak topic')}</span>` : '<span>No weak topics</span>'}`;
    return `<div class="history-row">
      <span class="history-score ${scoreClass(a.percent)}">${Math.round(a.percent)}</span>
      <div class="history-info">
        <div class="history-title" title="${esc(a.title || 'Attempt')}">${esc(a.title || 'Practice attempt')}</div>
        <div class="history-meta">${meta}</div>
      </div>
      <div class="history-actions">
        <button class="history-open" type="button" data-open-attempt="${esc(id)}">${isSample ? 'Preview' : 'Review'}</button>
        ${isSample ? '' : `<button class="history-del" type="button" data-delete-attempt="${esc(id)}" aria-label="Delete attempt" title="Delete attempt">${icon('trash')}</button>`}
      </div>
    </div>`;
  }

  function hasScopeMaterial() {
    const ov = state.overview;
    return !!(ov && Array.isArray(ov.default_doc_ids) ? ov.default_doc_ids.length : (ov && ov.docs && ov.docs.length));
  }

  function scopeSig() {
    return (NTE.defaultDocIds(state.overview) || []).slice().sort().join(',');
  }

  /* Focus quizzes stay within the sources the shown attempts were built from. */
  function scopeForAttempts(shown) {
    const valid = new Set(((state.overview && state.overview.docs) || []).map(d => d.id));
    const ids = new Set();
    for (const a of shown) {
      const list = Array.isArray(a.doc_ids) ? a.doc_ids : [];
      if (!list.length) return [];
      list.forEach(id => { if (valid.has(id)) ids.add(id); });
    }
    return Array.from(ids);
  }

  function render() {
    root = $('#progressRoot'); if (!root) return;
    if (!state.overview) {
      root.innerHTML = NTE.overviewGate('progress', 'Loading your progress…');
      return;
    }
    const attempts = state.attempts;
    if (!attempts.length && !state.sample) {
      const ready = hasScopeMaterial();
      root.innerHTML = `<div class="empty-state">
        <div class="empty-mark">${icon('chart')}</div>
        <h3>${ready ? 'Your progress story starts with <em>one mock exam.</em>' : 'Add your notes to <em>see your progress.</em>'}</h3>
        <p>${ready
          ? 'Every exam you grade is saved in this browser. You\'ll see a score trend, topic-by-topic mastery and a focus queue of your weakest concepts — all built from the sources you choose.'
          : 'Progress, weak-topic analytics and focus quizzes are built from graded exams on your own material. Upload a PDF or paste your notes in the Library tab to begin.'}</p>
        <div class="empty-actions">
          ${ready
            ? `<button class="btn btn-cobalt" type="button" data-progress-start>Start a mock exam</button>
               <button class="btn btn-ghost" type="button" data-progress-preview>Preview a sample attempt</button>`
            : `<button class="btn btn-cobalt" type="button" data-goto-tab="library">Open the Library</button>`}
        </div>
      </div>`;
      return;
    }
    const preview = attempts.length === 0 && !!state.sample;
    const shown = preview ? [state.sample] : attempts;
    const agg = aggregateTopics(shown);
    const weak = agg.filter(t => t.status === 'weak');
    const dev = agg.filter(t => t.status === 'developing');
    const strong = agg.filter(t => t.status === 'strong');
    const avg = Math.round(shown.reduce((s, a) => s + Number(a.percent || 0), 0) / shown.length);
    const best = Math.max.apply(null, shown.map(a => Number(a.percent || 0)));
    const answeredTotal = shown.reduce((s, a) => s + Number(a.answered_count || 0), 0);
    const focus = focusTopicsFor(shown);
    const chronological = shown.slice().reverse();
    const latest = chronological[chronological.length - 1];
    const prev = chronological.length >= 2 ? chronological[chronological.length - 2] : null;
    let deltaHtml = '<span class="trend-delta is-flat">First attempt</span>';
    if (prev) {
      const d = Math.round(Number(latest.percent) - Number(prev.percent));
      deltaHtml = `<span class="trend-delta ${d > 0 ? '' : d < 0 ? 'is-down' : 'is-flat'}">${d > 0 ? '▲ +' + d : d < 0 ? '▼ ' + d : '± 0'} pts vs last</span>`;
    }

    const focusCard = focus.topics.length ? `
      <div class="focus-card">
        <div class="panel-kicker"><i></i> Focus queue</div>
        <h3 class="focus-title">${focus.kind === 'weak' ? `Drill your weakest ${focus.topics.length === 1 ? 'topic' : focus.topics.length + ' topics'}.` : 'Nudge these developing topics to strong.'}</h3>
        <p class="focus-copy">${focus.kind === 'weak' ? 'These are below 70%. A short focused set is the fastest way to move them.' : 'These sit between 70–84%. A focused set will lock them in.'}</p>
        <div class="focus-topics">${focus.topics.slice(0, 5).map(tp => `<span class="focus-topic">${esc(tp)}</span>`).join('')}${focus.topics.length > 5 ? `<span class="focus-topic">+${focus.topics.length - 5} more</span>` : ''}</div>
        <div class="focus-bar"><i style="width:${Math.max(4, Math.round(100 - avg))}%"></i></div>
        <button class="btn btn-ink btn-block" type="button" data-progress-focus>${icon('target')} Build a focus quiz</button>
      </div>` : `
      <div class="focus-card is-clear">
        <div class="panel-kicker"><i></i> Focus queue</div>
        <h3 class="focus-title">No weak topics right now.</h3>
        <p class="focus-copy">Everything you've been tested on is at 85% or above. Keep it warm with a fresh mixed set or retake your last exam.</p>
        <div class="focus-topics">${strong.slice(0, 4).map(tp => `<span class="focus-topic">${esc(tp.topic)}</span>`).join('')}</div>
        <button class="btn btn-paper btn-block" type="button" data-progress-start>${icon('spark')} Start a fresh mock exam</button>
      </div>`;

    const historyList = preview
      ? historyRow(state.sample, 0)
      : (attempts.length ? attempts.map(historyRow).join('') : '<div class="history-empty">No attempts yet.</div>');

    root.innerHTML = `<div class="progress-shell">
      ${preview ? `<div class="demo-banner"><span>You're previewing a <b>sample attempt</b> built from ${NTE.defaultScopeKind() === 'demo' ? 'the loaded demo pack' : 'your current sources'} so the radar isn't empty. Sit a real exam and your own results will take over this page.</span><button class="btn btn-ink btn-sm" type="button" data-progress-start>Start a real exam</button></div>` : ''}
      <section class="panel-card progress-hero">
        <div>
          <div class="panel-kicker"><i></i> Progress · saved in this browser${preview ? ' · sample preview' : ''}</div>
          <h3 class="panel-title">Your <em>weak-topic radar.</em></h3>
          <p class="panel-sub">${weak.length ? `<b>${fmt.plural(weak.length, 'topic')}</b> ${weak.length === 1 ? 'is' : 'are'} below 70% and ${dev.length ? `${dev.length} ${dev.length === 1 ? 'is' : 'are'} still developing` : 'nothing is in the developing band'}. Focus there first — then retake to watch the bars move.` : (dev.length ? `No weak topics — ${fmt.plural(dev.length, 'topic')} ${dev.length === 1 ? 'is' : 'are'} still developing. A short focus quiz should push them over 85%.` : 'Every topic you have been tested on is strong. Keep the streak alive with a fresh mixed exam.')}</p>
          <div class="progress-actions">
            <button class="btn btn-ink" type="button" data-progress-start>${icon('play')} New mock exam</button>
            ${focus.topics.length ? `<button class="btn btn-lime" type="button" data-progress-focus>${icon('target')} Drill ${focus.topics.length === 1 ? 'the weak topic' : focus.topics.length + ' focus topics'}</button>` : `<button class="btn btn-paper" type="button" data-progress-retake-last>${icon('refresh')} Retake last exam</button>`}
          </div>
        </div>
        <div class="trend-card">
          <div class="trend-head"><span class="mono-tag">Score trend</span>${deltaHtml}</div>
          ${trendSvg(chronological)}
          <div class="trend-foot"><span>Last ${fmt.plural(chronological.length, 'attempt')}</span><span>weak &lt; 70 · strong ≥ 85</span></div>
        </div>
      </section>

      <div class="stat-tiles">
        <div class="stat-tile"><strong>${preview ? '1' : attempts.length}</strong><span>${preview ? 'Sample attempt' : (attempts.length === 1 ? 'Attempt logged' : 'Attempts logged')}</span></div>
        <div class="stat-tile"><strong><em>${avg}%</em></strong><span>Average score</span></div>
        <div class="stat-tile"><strong>${Math.round(best)}%</strong><span>Best score</span></div>
        <div class="stat-tile"><strong>${answeredTotal}</strong><span>Questions answered</span></div>
      </div>

      <div class="progress-grid">
        <section class="panel-card">
          <div class="result-card-head">
            <div><h3 class="result-card-title">Topic mastery</h3><p class="result-card-sub">Aggregated across ${preview ? 'the sample attempt' : fmt.plural(shown.length, 'attempt')}, weakest first. ${weak.length} weak · ${dev.length} developing · ${strong.length} strong.</p></div>
            <div class="legend-row"><span><i class="lg-w"></i>Weak</span><span><i class="lg-d"></i>Developing</span><span><i class="lg-s"></i>Strong</span></div>
          </div>
          <div class="mastery-list mastery-rows">
            ${agg.length ? agg.map(t => `<div class="mastery-row tb-row-${t.status === 'weak' ? 'weak' : t.status === 'developing' ? 'dev' : 'strong'}">
              <div class="tb-head"><span class="tb-name">${esc(t.topic)} <span class="status-pill status-${t.status}">${esc(fmt.statusLabel(t.status))}</span></span><span class="tb-val">${fmt.pct(t.mastery)} · ${t.attempts}×</span></div>
              <div class="tb-track"><i class="status-${t.status}" style="--w:${Math.max(2, Math.min(100, t.mastery)).toFixed(1)}%"></i></div>
            </div>`).join('') : '<div class="history-empty">No topic data yet. Submit an exam to see mastery per topic.</div>'}
          </div>
        </section>

        <aside class="progress-side">
          ${focusCard}
          <section class="panel-card history-card">
            <div class="result-card-head" style="margin-bottom:10px">
              <div><h3 class="result-card-title" style="font-size:24px">Attempt history</h3><p class="result-card-sub">${preview ? 'Sample preview' : 'Stored locally in this browser'}</p></div>
              ${!preview ? `<button class="label-action" type="button" data-progress-preview title="Preview a sample attempt">Preview sample</button>` : ''}
            </div>
            <div class="history-list">${historyList}</div>
          </section>
        </aside>
      </div>
    </div>`;
  }

  function ensureSample(force) {
    if (!hasScopeMaterial()) {
      toast('Add a PDF or notes first — the sample attempt is built from your library.', 'info');
      return Promise.resolve(null);
    }
    if (state.sample && !force) return Promise.resolve(state.sample);
    if (samplePromise) return samplePromise;
    const sig = scopeSig();
    state.sampleLoading = true;
    samplePromise = NTE.api('/api/sample-attempt')
      .then(res => { state.sample = res; state.sampleScope = sig; state.sampleLoading = false; samplePromise = null; return res; })
      .catch(err => {
        state.sampleLoading = false; samplePromise = null;
        if (err && err.status === 401) return null;  // session expired: api() is redirecting to login
        toast(err.message || 'Could not build the sample attempt.', 'error');
        return null;
      });
    return samplePromise;
  }

  function onClick(e) {
    const start = e.target.closest('[data-progress-start]');
    if (start) { NTE.Practice.newQuiz(); return; }

    const previewBtn = e.target.closest('[data-progress-preview]');
    if (previewBtn) {
      if (state.sample) { NTE.Practice.viewResult(state.sample); return; }
      previewBtn.disabled = true; previewBtn.textContent = 'Building sample…';
      ensureSample().then(res => { if (res) NTE.Practice.viewResult(res); else render(); });
      return;
    }
    const openBtn = e.target.closest('[data-open-attempt]');
    if (openBtn) {
      const id = openBtn.getAttribute('data-open-attempt');
      if (id === 'sample') {
        ensureSample().then(res => { if (res) NTE.Practice.viewResult(res); });
      } else {
        const a = NTE.getAttempt(id);
        if (a) NTE.Practice.viewResult(a); else { toast('That attempt is no longer saved.', 'error'); render(); }
      }
      return;
    }
    const delBtn = e.target.closest('[data-delete-attempt]');
    if (delBtn) {
      const id = delBtn.getAttribute('data-delete-attempt');
      NTE.confirmDialog({ title: 'Delete this attempt?', message: 'It will be removed from your progress history and the mastery averages will be recalculated.', confirmLabel: 'Delete attempt', danger: true })
        .then(ok => { if (!ok) return; NTE.deleteAttempt(id); toast('Attempt deleted.', 'info'); render(); if (state.quizResult && state.quizResult.id === id) { state.quizResult = null; state.quizView = 'builder'; } });
      return;
    }
    const focusBtn = e.target.closest('[data-progress-focus]');
    if (focusBtn) {
      const shown = state.attempts.length ? state.attempts : (state.sample ? [state.sample] : []);
      const focus = focusTopicsFor(shown);
      if (focus.topics.length) NTE.Practice.startFocusQuiz(focus.topics, focus.kind, scopeForAttempts(shown));
      else NTE.Practice.newQuiz();
      return;
    }
    const retakeBtn = e.target.closest('[data-progress-retake-last]');
    if (retakeBtn) {
      const shown = state.attempts.length ? state.attempts : (state.sample ? [state.sample] : []);
      if (shown.length) NTE.Practice.retakeResult(shown[0]);
      else NTE.Practice.newQuiz();
    }
  }

  function init() {
    root = $('#progressRoot');
    if (!root) return;
    root.addEventListener('click', onClick);
    NTE.hooks.overview.push(() => {
      /* A sample preview is built from whatever the default scope was at the time;
         if the learner adds/removes sources, drop it so it can never go stale. */
      if (state.sample && state.sampleScope !== scopeSig()) { state.sample = null; state.sampleScope = null; }
      if (state.tab === 'progress') render();
    });
    NTE.hooks.tab.progress = () => {
      render();
      if (!state.attempts.length && !state.sample && hasScopeMaterial()) {
        ensureSample().then(res => { if (res && state.tab === 'progress' && !state.attempts.length) render(); });
      }
    };
  }

  NTE.Progress = { init, render, ensureSample, aggregateTopics };
})();
