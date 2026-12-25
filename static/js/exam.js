/* ==========================================================================
   Notes-to-Exam · exam.js — quiz runner (mock + practice) and results report
   ========================================================================== */
(function () {
  'use strict';
  const NTE = window.NTE;
  const P = NTE.Practice = NTE.Practice || {};
  const { $, $$, esc, icon, api, fmt, toast, state, formatPrompt, prefersReduced } = NTE;

  let root = null;
  let timerId = null;
  const LETTERS = ['A', 'B', 'C', 'D', 'E', 'F'];
  const VERDICT = {
    correct: { cls: 'correct', icoCls: 'is-correct', label: 'Correct', ico: '✓' },
    partial: { cls: 'partial', icoCls: 'is-partial', label: 'Partly correct', ico: '½' },
    incorrect: { cls: 'wrong', icoCls: 'is-wrong', label: 'Not quite', ico: '✕' },
    unanswered: { cls: 'wrong', icoCls: 'is-wrong', label: 'Not answered', ico: '–' },
  };

  /* ------------------------------------------------------------------ helpers */
  function quizPoints(quiz) {
    return quiz.questions.reduce((s, q) => s + Number(q.points || 1), 0);
  }
  function hasAnswer(q) {
    const a = state.quizAnswers[q.id];
    if (a === undefined || a === null) return false;
    return String(a).trim() !== '';
  }
  function answeredCount(quiz) {
    return quiz.questions.filter(hasAnswer).length;
  }
  function wordCount(text) {
    const t = String(text || '').trim();
    return t ? t.split(/\s+/).length : 0;
  }
  /* Human-readable correct answer for MCQ / true-false objects (review items & check payloads). */
  function displayCorrect(type, obj) {
    if (!obj) return '';
    const text = obj.correct_answer_text || '';
    if (type === 'mcq') {
      const letter = obj.correct_answer ? String(obj.correct_answer) : '';
      if (letter && text) return `${letter} · ${text}`;
      return text || letter;
    }
    if (type === 'truefalse') {
      if (text) return text;
      return obj.correct_answer === 'true' ? 'True' : obj.correct_answer === 'false' ? 'False' : '';
    }
    return text || obj.correct_answer || '';
  }
  function scrollToStudio() {
    const el = $('#studio');
    if (el) el.scrollIntoView({ behavior: prefersReduced() ? 'auto' : 'smooth', block: 'start' });
  }
  function scrollToExamTop() {
    const el = $('#examTop');
    if (!el) return;
    const box = el.getBoundingClientRect();
    if (box.top < 64 || box.top > window.innerHeight * 0.42) {
      el.scrollIntoView({ behavior: prefersReduced() ? 'auto' : 'smooth', block: 'start' });
    }
  }
  function sourceBtn(src, quotes) {
    if (!src || !src.doc_id) return '';
    const payload = {
      docId: src.doc_id,
      page: Number(src.page) || 1,
      docShort: src.doc_short || src.doc_title || '',
      title: src.doc_title || src.doc_short || 'Source',
      accent: src.accent || '',
      quotes: quotes || (src.quote ? [src.quote] : []),
    };
    const enc = encodeURIComponent(JSON.stringify(payload));
    const page = payload.page;
    const label = src.doc_short || src.doc_title || 'Source';
    return `<button class="source-chip" type="button" data-open-source="${enc}" title="Open ${esc(label)}, page ${page} in Source Lens">
      <span class="cite-n">${page}</span><span>${esc(label)}</span><span class="cite-page">Open ↗</span>
    </button>`;
  }

  /* ------------------------------------------------------------------ timer */
  P.stopTimer = function () {
    if (timerId) { clearInterval(timerId); timerId = null; }
  };
  function tickTimer() {
    const quiz = state.quiz;
    if (!quiz || quiz.mode !== 'mock' || state.quizView !== 'taking') return;
    const remaining = Math.max(0, Math.round((state.quizDeadline - Date.now()) / 1000));
    const el = $('#examTimer'), txt = $('#examTimerText');
    if (el) el.classList.toggle('is-low', remaining <= 60);
    if (txt) txt.textContent = fmt.mmss(remaining);
    if (remaining <= 0 && !state.quizSubmitting && !state.quizTimeUp) {
      state.quizTimeUp = true;
      toast("Time's up — submitting your exam.", 'info');
      P.submitQuiz(true);
    }
  }
  P.startTimer = function () {
    P.stopTimer();
    const quiz = state.quiz;
    if (!quiz || quiz.mode !== 'mock' || state.quizView !== 'taking') { tickTimer(); return; }
    tickTimer();
    timerId = setInterval(tickTimer, 500);
  };

  /* ------------------------------------------------------------------ exam view */
  function optionsMarkup(q) {
    const ans = state.quizAnswers[q.id];
    const chk = state.quizChecks[q.id];
    const checked = !!chk;
    const isTF = q.type === 'truefalse';
    const opts = q.options || [];
    return `<div class="q-options ${isTF ? 'is-tf' : ''}" role="radiogroup" aria-label="${isTF ? 'True or false' : 'Answer options'}">
      ${opts.map((o, oi) => {
        const sel = ans === o.id;
        let cls = 'q-option';
        if (sel) cls += ' is-selected';
        if (checked) {
          cls += ' is-locked';
          if (o.id === chk.correct_answer) cls += ' is-correct';
          else if (sel) cls += ' is-wrong';
          else cls += ' is-dim';
        }
        const mark = isTF ? (String(o.id).toLowerCase() === 'true' ? 'T' : 'F') : LETTERS[oi];
        return `<label class="${cls}" data-opt="${esc(o.id)}">
          <input type="radio" name="q-${esc(q.id)}" value="${esc(o.id)}" ${sel ? 'checked' : ''} ${checked ? 'disabled' : ''}>
          <span class="opt-mark"><span class="opt-letter">${mark}</span>${icon('check')}</span>
          <span class="opt-text">${esc(o.text)}</span>
        </label>`;
      }).join('')}
    </div>`;
  }

  function shortMarkup(q) {
    const val = state.quizAnswers[q.id] || '';
    const chk = state.quizChecks[q.id];
    return `<div class="q-short">
      <textarea id="shortAnswer" placeholder="Write your answer in your own words — aim for the key idea and why it matters…" aria-label="Your answer" spellcheck="true" ${chk ? 'readonly' : ''}>${esc(val)}</textarea>
      <div class="short-meta"><span>Graded on key ideas + similarity to the source · up to ${fmt.num(q.points)} ${Number(q.points) === 1 ? 'pt' : 'pts'}</span><span class="mono" id="shortCount">${wordCount(val)} ${wordCount(val) === 1 ? 'word' : 'words'}</span></div>
    </div>`;
  }

  function feedbackMarkup(q, chk) {
    const v = VERDICT[chk.verdict] || VERDICT.incorrect;
    const parts = [];
    parts.push(`<div class="qf-head">
      <span class="qf-title"><span class="verdict-ico ${v.icoCls}">${v.ico}</span>${esc(v.label)}</span>
      <span class="qf-earned">${fmt.num(chk.earned)} / ${fmt.num(chk.max_points)} pts</span>
    </div>`);
    if (chk.feedback) parts.push(`<p class="qf-text">${esc(chk.feedback)}</p>`);
    if (q.type === 'short') {
      if (chk.correct_answer) parts.push(`<div class="qf-answer"><b>Model answer</b><p class="model-answer">${esc(chk.correct_answer)}</p></div>`);
    } else if (chk.verdict !== 'correct') {
      const shown = displayCorrect(q.type, chk);
      if (shown) parts.push(`<div class="qf-answer"><b>Correct answer</b><p>${esc(shown)}</p></div>`);
    }
    if (q.type === 'short' && Array.isArray(chk.key_points) && chk.key_points.length) {
      parts.push(`<div class="rubric-list">${chk.key_points.map(kp => `<span class="rubric-chip ${kp.covered ? 'is-hit' : ''}"><i></i>${esc(kp.text)}</span>`).join('')}</div>`);
    }
    if (q.type !== 'short' && chk.explanation) {
      parts.push(`<p class="qf-text" style="margin-top:8px">${esc(chk.explanation)}</p>`);
    }
    if (chk.citation) parts.push(`<div class="qf-cite">${sourceBtn(chk.citation)}</div>`);
    return `<div class="q-feedback is-${v.cls}" role="status">${parts.join('')}</div>`;
  }

  function actionsMarkup(q, idx, quiz) {
    const isLast = idx === quiz.questions.length - 1;
    if (quiz.mode === 'practice') {
      const chk = state.quizChecks[q.id];
      if (!chk) {
        const ready = hasAnswer(q);
        return `<div class="q-actions">
          <button class="btn btn-cobalt" id="checkAnswerBtn" type="button" data-check-answer ${ready ? '' : 'disabled'}>${icon('check')} Check answer</button>
          <span class="spacer"></span>
          <span class="mono" style="font-size:10px;letter-spacing:.06em;color:var(--faint);text-transform:uppercase">Instant feedback · locks this answer</span>
        </div>`;
      }
      return `<div class="q-actions">
        <span class="spacer"></span>
        ${isLast
          ? `<button class="btn btn-cobalt" type="button" data-submit-quiz>${icon('flag')} Submit for full report</button>`
          : `<button class="btn btn-ink" type="button" data-q-next>Next question ${icon('arrowRight')}</button>`}
      </div>`;
    }
    if (isLast) {
      return `<div class="q-actions"><span class="spacer"></span><button class="btn btn-cobalt btn-sm" type="button" data-submit-quiz>${icon('flag')} Finish &amp; submit exam</button></div>`;
    }
    return '';
  }

  function footerMarkup(quiz, idx) {
    const isPractice = quiz.mode === 'practice';
    const dots = quiz.questions.map((qq, i) => {
      const chk = state.quizChecks[qq.id];
      let cls = 'q-dot-btn';
      if (chk) cls += chk.verdict === 'correct' ? ' is-correct' : chk.verdict === 'partial' ? ' is-partial' : ' is-wrong';
      else if (hasAnswer(qq)) cls += ' is-answered';
      if (i === idx) cls += ' is-current';
      return `<button class="${cls}" type="button" data-q-jump="${i}" aria-label="Go to question ${i + 1}${hasAnswer(qq) ? ', answered' : ''}" ${i === idx ? 'aria-current="true"' : ''}>${i + 1}</button>`;
    }).join('');
    const legend = isPractice
      ? `<span><i class="lg-answered"></i>Answered</span><span><i style="background:var(--good)"></i>Correct</span><span><i style="background:#D2960F"></i>Partial</span><span><i style="background:var(--bad)"></i>Missed</span><span><i class="lg-current"></i>Current</span>`
      : `<span><i class="lg-answered"></i>Answered</span><span><i class="lg-current"></i>Current</span>`;
    const note = isPractice
      ? `Check each answer as you go — your full report, topic mastery and focus queue are generated when you submit.`
      : `Exam conditions: answers are graded together when you submit. You can jump between questions any time.`;
    return `<div class="exam-footer">
      <div class="palette-wrap">
        <span class="palette-label">Jump to</span>
        <div class="q-palette" role="navigation" aria-label="Question palette">${dots}</div>
      </div>
      <div class="palette-legend">${legend}</div>
      <div class="exam-footer-actions">
        <button class="btn btn-ghost btn-sm" type="button" data-q-prev ${idx === 0 ? 'disabled' : ''}>${icon('arrowLeft')} Previous</button>
        <button class="btn btn-ink btn-sm" type="button" data-q-next ${idx === quiz.questions.length - 1 ? 'disabled' : ''}>Next ${icon('arrowRight')}</button>
        <button class="btn btn-cobalt btn-sm" id="submitQuizBtn" type="button" data-submit-quiz>${icon('flag')} ${isPractice ? 'Submit set' : 'Submit exam'}</button>
      </div>
      <p class="exam-foot-note">${icon(isPractice ? 'bulb' : 'lock')}${note}</p>
    </div>`;
  }

  function questionMarkup(q, idx, quiz) {
    const typeCls = q.type === 'truefalse' ? 'badge-tf' : q.type === 'short' ? 'badge-short' : 'badge-type';
    const typeLabel = q.type_label || (q.type === 'truefalse' ? 'True / False' : q.type === 'short' ? 'Short answer' : 'Multiple choice');
    const chk = state.quizChecks[q.id];
    const diff = q.difficulty ? `<span class="q-diff">${esc(q.difficulty)}</span>` : '';
    const body = q.type === 'short' ? shortMarkup(q) : optionsMarkup(q);
    return `<article class="q-card" id="qCard" aria-label="Question ${idx + 1}">
      <div class="q-head">
        <div class="q-tags">
          <span class="q-num">Q${idx + 1} / ${quiz.questions.length}</span>
          <span class="badge ${typeCls}">${esc(typeLabel)}</span>
          ${q.topic ? `<span class="badge badge-topic">${esc(q.topic)}</span>` : ''}
          <span class="badge badge-points">${fmt.num(q.points)} ${Number(q.points) === 1 ? 'pt' : 'pts'}</span>
        </div>
        ${diff}
      </div>
      <div class="q-prompt">${formatPrompt(q.prompt)}</div>
      ${body}
      ${chk ? feedbackMarkup(q, chk) : ''}
      ${actionsMarkup(q, idx, quiz)}
    </article>`;
  }

  P.renderExam = function (opts) {
    const o = opts || {};
    if (!root) root = $('#practiceRoot');
    if (!root) return;
    const quiz = state.quiz;
    if (!quiz) { P.renderBuilder(); return; }
    const total = quiz.questions.length;
    const idx = Math.max(0, Math.min(total - 1, state.quizIndex));
    state.quizIndex = idx;
    const q = quiz.questions[idx];
    const isPractice = quiz.mode === 'practice';
    const answered = answeredCount(quiz);
    const pct = total ? Math.round((answered / total) * 100) : 0;
    const pts = quizPoints(quiz);
    const sourcesN = new Set(quiz.questions.map(x => (x.source || {}).doc_id).filter(Boolean)).size;
    const remaining = quiz.mode === 'mock' ? Math.max(0, Math.round((state.quizDeadline - Date.now()) / 1000)) : 0;
    const timer = isPractice
      ? `<span class="exam-timer" title="Practice mode has no countdown"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 3l1.9 5.2 5.3 1.9-5.3 1.9L12 17.2l-1.9-5.2L4.8 10.1l5.3-1.9L12 3Z"/></svg> Instant check</span>`
      : `<span class="exam-timer ${remaining <= 60 ? 'is-low' : ''}" id="examTimer" title="Time remaining"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="8.5"/><path d="M12 7.5V12l3 2"/></svg><span id="examTimerText">${fmt.mmss(remaining)}</span></span>`;

    root.innerHTML = `<div class="exam-shell">
      <header class="exam-top" id="examTop">
        <div class="exam-top-row">
          <div class="exam-title-wrap">
            <h3 class="exam-title">${esc(quiz.title || 'Mock exam')}</h3>
            <div class="exam-meta">
              <span>${isPractice ? 'Practice set' : 'Mock exam'}</span><i></i>
              <span>${fmt.plural(total, 'question')}</span><i></i>
              <span>${fmt.num(pts)} points</span><i></i>
              <span>${sourcesN ? fmt.plural(sourcesN, 'source') : 'Your library'}</span><i></i>
              <span id="examAnswered">${answered} of ${total} answered</span>
            </div>
          </div>
          <div class="exam-controls">
            ${timer}
            <button class="btn btn-ghost btn-sm" type="button" data-exit-quiz title="Leave this attempt">${icon('x')} Exit</button>
          </div>
        </div>
        <div class="exam-progress-wrap">
          <div class="exam-progress-label"><span>Question ${idx + 1} of ${total}</span><span id="examProgressPct">${pct}% covered</span></div>
          <div class="progress-track"><i id="examProgressFill" style="width:${pct}%"></i></div>
        </div>
      </header>
      ${questionMarkup(q, idx, quiz)}
      ${footerMarkup(quiz, idx)}
    </div>`;

    const card = $('#qCard');
    if (card && o.animate === false) card.style.animation = 'none';
    if (o.keepScroll !== false && !o.silent) scrollToExamTop();
  };

  /* ------------------------------------------------------------------ answer handling */
  function syncLiveProgress() {
    const quiz = state.quiz; if (!quiz) return;
    const total = quiz.questions.length;
    const answered = answeredCount(quiz);
    const pct = total ? Math.round((answered / total) * 100) : 0;
    const fill = $('#examProgressFill'); if (fill) fill.style.width = pct + '%';
    const pctEl = $('#examProgressPct'); if (pctEl) pctEl.textContent = pct + '% covered';
    const ansEl = $('#examAnswered'); if (ansEl) ansEl.textContent = `${answered} of ${total} answered`;
    const dot = root.querySelector(`[data-q-jump="${state.quizIndex}"]`);
    if (dot) dot.classList.toggle('is-answered', hasAnswer(quiz.questions[state.quizIndex]));
  }

  async function checkQuestion(q, quiet) {
    const quiz = state.quiz;
    if (!quiz || quiz.mode !== 'practice') return;
    if (state.quizChecks[q.id] || state.loading['check:' + q.id]) return;
    if (!hasAnswer(q)) { toast('Pick or write an answer first.', 'info'); return; }
    state.loading['check:' + q.id] = true;
    const btn = $('#checkAnswerBtn');
    if (btn) { btn.disabled = true; btn.innerHTML = '<span class="spinner"></span> Checking…'; }
    try {
      const res = await api(`/api/quizzes/${encodeURIComponent(quiz.id)}/check`, {
        method: 'POST', body: { question_id: q.id, answer: state.quizAnswers[q.id] },
      });
      state.loading['check:' + q.id] = false;
      if (!state.quiz || state.quiz.id !== quiz.id || state.quizView !== 'taking') return;
      state.quizChecks[q.id] = res;
      P.renderExam({ animate: false, keepScroll: false });
      const fb = $('#qCard .q-feedback');
      if (fb) {
        const box = fb.getBoundingClientRect();
        if (box.bottom > window.innerHeight - 12) fb.scrollIntoView({ behavior: prefersReduced() ? 'auto' : 'smooth', block: 'nearest' });
      }
      NTE.announce(`Answer checked: ${VERDICT[res.verdict] ? VERDICT[res.verdict].label : res.verdict}`);
      if (!quiet) { /* quiet = auto-check from selecting an option */ }
    } catch (err) {
      state.loading['check:' + q.id] = false;
      if (err && err.status === 401) return;  // session expired: api() is redirecting to login
      toast(err.message || 'Could not check that answer.', 'error');
      P.renderExam({ animate: false, keepScroll: false });
    }
  }

  function selectOption(qid, optId) {
    const quiz = state.quiz; if (!quiz || state.quizView !== 'taking') return;
    const q = quiz.questions.find(x => x.id === qid); if (!q) return;
    if (state.quizChecks[qid]) return;
    state.quizAnswers[qid] = optId;
    if (quiz.mode === 'practice') { checkQuestion(q, true); return; }
    /* Mock exam: update the selected option in place so focus and scroll position survive. */
    const card = $('#qCard');
    if (card) {
      $$('.q-option', card).forEach(label => {
        const on = label.getAttribute('data-opt') === optId;
        label.classList.toggle('is-selected', on);
        const input = label.querySelector('input[type="radio"]');
        if (input) input.checked = on;
      });
    }
    syncLiveProgress();
  }

  function goTo(idx) {
    const quiz = state.quiz; if (!quiz) return;
    const total = quiz.questions.length;
    const next = Math.max(0, Math.min(total - 1, Number(idx)));
    const changed = next !== state.quizIndex;
    state.quizIndex = next;
    P.renderExam({ keepScroll: true });
    if (changed) {
      scrollToExamTop();
      const head = $('#qCard .q-num');
      if (head) { /* keep it simple; card is announced via live region */ }
      NTE.announce(`Question ${next + 1} of ${total}`);
    }
  }

  /* ------------------------------------------------------------------ submit */
  P.submitQuiz = async function (auto) {
    const quiz = state.quiz;
    if (!quiz || state.quizSubmitting) return;
    const blank = quiz.questions.filter(q => !hasAnswer(q)).length;
    if (!auto && quiz.mode === 'mock' && blank > 0) {
      const ok = await NTE.confirmDialog({
        title: `Submit with ${blank} blank ${blank === 1 ? 'question' : 'questions'}?`,
        message: 'Blank answers score zero and will appear in your review as missed. You can go back and answer them first.',
        confirmLabel: 'Submit exam', cancelLabel: 'Keep working', danger: false,
      });
      if (!ok) return;
    }
    state.quizSubmitting = true;
    P.stopTimer();
    const btns = $$('[data-submit-quiz]', root);
    btns.forEach(b => {
      b.disabled = true;
      if (b.id === 'submitQuizBtn' || !b.classList.contains('btn-sm')) b.innerHTML = '<span class="spinner"></span> Grading…';
    });
    const answers = {};
    quiz.questions.forEach(q => {
      const a = state.quizAnswers[q.id];
      if (a !== undefined && a !== null && String(a).trim() !== '') answers[q.id] = a;
    });
    try {
      const result = await api(`/api/quizzes/${encodeURIComponent(quiz.id)}/grade`, { method: 'POST', body: { answers } });
      state.quizSubmitting = false;
      result.id = result.quiz_id + ':' + (result.graded_at || Date.now());
      state.quizResult = result;
      state.quizView = 'results';
      state.resultFilter = 'all';
      NTE.saveAttempt(result);
      P.renderResults(result);
      NTE.setStudioStatus(NTE.statusReadyText(), 'ready');
      scrollToStudio();
      NTE.announce(`Exam graded. ${Math.round(result.percent)} percent, grade ${result.grade}.`);
    } catch (err) {
      state.quizSubmitting = false;
      if (err && err.status === 401) return;  // session expired: api() is redirecting to login
      toast(err.message || 'Could not grade that exam. Your answers are still here — try again.', 'error');
      P.renderExam({ animate: false, keepScroll: false });
      if (!state.quizTimeUp) P.startTimer();
    }
  };

  function exitQuiz() {
    const quiz = state.quiz; if (!quiz) { P.newQuiz(); return; }
    const any = quiz.questions.some(hasAnswer) || Object.keys(state.quizChecks || {}).length > 0;
    if (!any) { P.newQuiz(); return; }
    NTE.confirmDialog({
      title: 'Leave this attempt?',
      message: 'Your answers will be discarded and nothing will be saved to your progress.',
      confirmLabel: 'Leave exam', cancelLabel: 'Stay', danger: true,
    }).then(ok => { if (ok) { P.newQuiz(); toast('Attempt discarded.', 'info'); } });
  }

  /* ------------------------------------------------------------------ results view */
  function reviewCounts(r) {
    const c = { all: r.review.length, correct: 0, partial: 0, missed: 0 };
    r.review.forEach(it => {
      if (it.verdict === 'correct') c.correct += 1;
      else if (it.verdict === 'partial') c.partial += 1;
      else c.missed += 1;
    });
    return c;
  }
  function passesFilter(it, filter) {
    if (filter === 'correct') return it.verdict === 'correct';
    if (filter === 'partial') return it.verdict === 'partial';
    if (filter === 'missed') return it.verdict === 'incorrect' || it.verdict === 'unanswered';
    return true;
  }
  function reviewItemMarkup(it, idx) {
    const v = it.verdict || 'incorrect';
    const badgeCls = v === 'correct' ? 'vb-correct' : v === 'partial' ? 'vb-partial' : v === 'unanswered' ? 'vb-unanswered' : 'vb-incorrect';
    const badgeLabel = v === 'correct' ? 'Correct' : v === 'partial' ? 'Partial' : v === 'unanswered' ? 'Blank' : 'Missed';
    const typeCls = it.type === 'truefalse' ? 'badge-tf' : it.type === 'short' ? 'badge-short' : 'badge-type';
    const typeLabel = it.type_label || (it.type === 'truefalse' ? 'True / False' : it.type === 'short' ? 'Short answer' : 'Multiple choice');
    const isShort = it.type === 'short';
    const yours = it.user_answer_text || '';
    const model = isShort ? (it.correct_answer_text || it.correct_answer || '') : displayCorrect(it.type, it);
    const hasRubric = Array.isArray(it.key_points) && it.key_points.length > 0;
    const extra = [];
    if (hasRubric) {
      extra.push(`<div class="rubric-list">${it.key_points.map(kp => `<span class="rubric-chip ${kp.covered ? 'is-hit' : ''}"><i></i>${esc(kp.text)}</span>`).join('')}</div>`);
    }
    if (it.explanation && !(isShort && hasRubric)) {
      extra.push(`<p class="ri-feedback" style="margin-top:9px">${esc(it.explanation)}</p>`);
    }
    const yoursBox = `<div class="ans-box is-yours ${yours ? '' : 'is-empty'}"><small>Your answer</small>${yours ? esc(yours) : 'Left blank'}</div>`;
    const modelBox = isShort
      ? `<div class="ans-box is-model"><small>Model answer</small><span style="font-family:var(--font-serif);font-size:17.5px;line-height:1.45;color:var(--ink)">${esc(model)}</span></div>`
      : `<div class="ans-box is-model"><small>Correct answer</small>${esc(model || '—')}</div>`;
    let feedbackLine = it.feedback ? `<b>${esc(it.feedback)}</b>` : '';
    if (isShort && it.rubric && typeof it.rubric.coverage === 'number') {
      feedbackLine += `${feedbackLine ? ' ' : ''}<span style="color:var(--muted)">Key ideas covered: ${Math.round(it.rubric.coverage * 100)}%.</span>`;
    }
    return `<article class="review-item" data-verdict="${esc(v)}">
      <div class="ri-head">
        <div class="ri-tags">
          <span class="verdict-badge ${badgeCls}">${badgeLabel}</span>
          <span class="badge ${typeCls}">${esc(typeLabel)}</span>
          ${it.topic ? `<span class="badge badge-topic">${esc(it.topic)}</span>` : ''}
        </div>
        <span class="ri-earned">${fmt.num(it.earned)} / ${fmt.num(it.points)} pts</span>
      </div>
      <div class="ri-prompt">${idx + 1}. ${formatPrompt(it.prompt)}</div>
      <div class="ri-answers">${yoursBox}${modelBox}</div>
      ${feedbackLine ? `<div class="ri-feedback">${feedbackLine}</div>` : ''}
      ${extra.length ? `<div class="ri-extra">${extra.join('')}</div>` : ''}
      ${it.citation ? `<div class="ri-cite">${sourceBtn(it.citation)}</div>` : ''}
    </article>`;
  }
  function reviewListMarkup(r, filter) {
    const items = r.review.map((it, i) => ({ it, i })).filter(x => passesFilter(x.it, filter));
    if (!items.length) return `<div class="review-empty">Nothing in this bucket — every question here landed elsewhere. Try another filter.</div>`;
    return items.map(x => reviewItemMarkup(x.it, x.i)).join('');
  }

  function applyReviewFilter(filter) {
    state.resultFilter = filter;
    $$('[data-review-filter]', root).forEach(b => {
      const on = b.getAttribute('data-review-filter') === filter;
      b.classList.toggle('is-active', on);
      b.setAttribute('aria-pressed', String(on));
    });
    const list = $('#reviewList');
    if (list && state.quizResult) list.innerHTML = reviewListMarkup(state.quizResult, filter);
  }

  P.renderResults = function (result) {
    if (!root) root = $('#practiceRoot');
    if (!root) return;
    const r = result;
    if (!r) { P.renderBuilder(); return; }
    const pct = Math.max(0, Math.min(100, Number(r.percent) || 0));
    const ringCls = pct < 70 ? 'is-weak' : pct < 85 ? 'is-dev' : '';
    const isSample = !!r.is_sample;
    const weak = r.weak_topics || [], dev = r.developing_topics || [];
    const counts = reviewCounts(r);
    const dateLabel = r.graded_at ? fmt.date(r.graded_at) : '';
    const modeLabel = r.mode === 'practice' ? 'Practice set' : 'Mock exam';
    const unanswered = Number(r.unanswered_count || 0);
    const focusTopics = weak.length ? weak : dev;
    const focusKind = weak.length ? 'weak' : 'developing';
    const filterDefs = [
      { key: 'all', label: `All ${counts.all}` },
      { key: 'correct', label: `Correct ${counts.correct}` },
      { key: 'partial', label: `Partial ${counts.partial}` },
      { key: 'missed', label: `Missed ${counts.missed}` },
    ];

    const stats = `<div class="result-stats">
      <div class="result-tile ${pct >= 85 ? 'is-good' : pct < 70 ? 'is-bad' : 'is-warn'}"><strong>${fmt.pct(r.percent)}</strong><span>Score · ${fmt.num(r.earned_points)} / ${fmt.num(r.max_points)} pts</span></div>
      <div class="result-tile is-good"><strong>${r.correct_count}</strong><span>Correct of ${r.question_count}</span></div>
      <div class="result-tile ${r.partial_count ? 'is-warn' : ''}"><strong>${r.partial_count}</strong><span>Partly correct</span></div>
      <div class="result-tile ${unanswered ? 'is-bad' : ''}"><strong>${unanswered}</strong><span>Left blank</span></div>
    </div>`;

    const topicRows = (r.topics || []).map(t => {
      const m = Math.max(2, Math.min(100, Number(t.mastery) || 0));
      return `<div class="topic-bar-row tb-row-${t.status === 'weak' ? 'weak' : t.status === 'developing' ? 'dev' : 'strong'}">
        <div class="tb-head">
          <span class="tb-name">${esc(t.topic)} <span class="status-pill status-${t.status}">${esc(fmt.statusLabel(t.status))}</span></span>
          <span class="tb-val">${fmt.num(t.earned)}/${fmt.num(t.possible)} pts · ${fmt.pct(t.mastery)}</span>
        </div>
        <div class="tb-track"><i style="--w:${m.toFixed(1)}%"></i></div>
        ${t.sources && t.sources.length ? `<div class="tb-src">${t.sources.slice(0, 3).map(s => sourceBtn(s)).join('')}</div>` : ''}
      </div>`;
    }).join('');

    const recs = (r.recommendations || []).map(rec => `<div class="rec-item is-${rec.status === 'developing' ? 'developing' : rec.status === 'strong' ? 'strong' : 'weak'}">
      <div class="rec-topic">${esc(rec.topic)} <span class="status-pill status-${rec.status}">${esc(fmt.statusLabel(rec.status))} · ${fmt.pct(rec.mastery)}</span></div>
      <p class="rec-msg">${esc(rec.message)}</p>
      ${rec.sources && rec.sources.length ? `<div class="rec-srcs">${rec.sources.slice(0, 3).map(s => sourceBtn(s)).join('')}</div>` : ''}
    </div>`).join('');

    const types = (r.by_type || []).map(t => `<div class="type-row">
      <span>${esc(t.label)} <span class="type-val" style="margin-left:5px">${t.correct}/${t.total} correct${t.partial ? ` · ${t.partial} partial` : ''}</span></span>
      <span class="type-val">${fmt.pct(t.percent)}</span>
      <div class="tb-track"><i style="--w:${Math.max(2, Math.min(100, Number(t.percent) || 0)).toFixed(1)}%"></i></div>
    </div>`).join('');

    const focusBanner = focusTopics.length ? `<section class="focus-banner" aria-label="Focus recommendation">
      <div>
        <h4>${focusKind === 'weak' ? `Focus next: drill ${focusTopics.length === 1 ? 'your weakest topic' : `your ${focusTopics.length} weak topics`}.` : `Nudge ${focusTopics.length === 1 ? 'this developing topic' : `these ${focusTopics.length} developing topics`} to strong.`}</h4>
        <p>${focusKind === 'weak' ? 'A short practice set built only from these sections — with instant checks and model answers — is the fastest way to move them.' : 'You are close. A quick focused set should lock these in above 85%.'}</p>
        <div class="focus-chips">${focusTopics.slice(0, 6).map(t => `<span class="focus-chip">${esc(t)}</span>`).join('')}${focusTopics.length > 6 ? `<span class="focus-chip">+${focusTopics.length - 6} more</span>` : ''}</div>
      </div>
      <button class="btn btn-ink" type="button" data-focus-quiz="${encodeURIComponent(JSON.stringify(focusTopics))}" data-focus-kind="${focusKind}">${icon('target')} Build a focus quiz</button>
    </section>` : `<section class="focus-banner is-clear" aria-label="Focus recommendation">
      <div>
        <h4>No weak spots in this run — everything is strong.</h4>
        <p>Keep these topics warm: retake this exam in a few days, or start a fresh mixed mock to check they stick.</p>
        <div class="focus-chips">${(r.strong_topics || []).slice(0, 6).map(t => `<span class="focus-chip" style="background:var(--card-2)">${esc(t)}</span>`).join('')}</div>
      </div>
      <button class="btn btn-cobalt" type="button" data-new-quiz>${icon('spark')} Start a fresh mock</button>
    </section>`;

    root.innerHTML = `<div class="result-shell">
      <section class="result-hero" aria-label="Exam result summary">
        <div class="score-ring-lg ${ringCls}" style="--pct:${pct.toFixed(1)}" role="img" aria-label="Score ${fmt.pct(r.percent)} percent">
          <svg viewBox="0 0 120 120" aria-hidden="true"><circle class="ring-bg" cx="60" cy="60" r="55"/><circle class="ring-fg" cx="60" cy="60" r="55"/></svg>
          <div class="ring-inner"><strong>${Math.round(pct)}</strong><small>percent</small></div>
        </div>
        <div class="result-copy">
          <div class="result-topline">
            ${isSample ? '<span class="sample-tag">Sample attempt</span>' : ''}
            <span>${esc(modeLabel)}${dateLabel ? ' · ' + esc(dateLabel) : ''} · ${fmt.plural(r.question_count, 'question')}</span>
          </div>
          <div class="grade-row">
            <span class="grade-letter">${esc(r.grade || '–')}</span>
            <div class="grade-text">
              <div class="grade-headline">${esc(r.headline || 'Graded')}</div>
              <div class="grade-sub">You earned ${fmt.num(r.earned_points)} of ${fmt.num(r.max_points)} points · ${r.correct_count} correct${r.partial_count ? ` · ${r.partial_count} partial` : ''}${r.incorrect_count ? ` · ${r.incorrect_count} incorrect` : ''}${unanswered ? ` · ${unanswered} blank` : ''}.${isSample ? ' This is an illustrative sample — sit a real exam to build your own radar.' : ''}</div>
            </div>
          </div>
          <div class="result-actions">
            <button class="btn btn-lime" type="button" data-retake-result>${icon('refresh')} Retake this exam</button>
            ${focusTopics.length ? `<button class="btn btn-dark-ghost" type="button" data-focus-quiz="${encodeURIComponent(JSON.stringify(focusTopics))}" data-focus-kind="${focusKind}">${icon('target')} Drill ${focusTopics.length === 1 ? (focusKind === 'weak' ? 'weak topic' : 'focus topic') : focusTopics.length + ' focus topics'}</button>` : ''}
            <button class="btn btn-dark-ghost" type="button" data-new-quiz>${icon('spark')} New exam</button>
          </div>
        </div>
      </section>

      ${stats}

      <div class="result-grid">
        <section class="result-card">
          <div class="result-card-head">
            <div><h3 class="result-card-title">Topic mastery</h3><p class="result-card-sub">Weakest first · ${weak.length} weak · ${dev.length} developing · ${(r.strong_topics || []).length} strong. Mastery below 70% is weak, 70–84% developing, 85%+ strong.</p></div>
            <div class="legend-row"><span><i class="lg-w"></i>Weak</span><span><i class="lg-d"></i>Developing</span><span><i class="lg-s"></i>Strong</span></div>
          </div>
          <div class="topic-bars">${topicRows || '<div class="review-empty">No topic data for this attempt.</div>'}</div>
        </section>

        <section class="result-card">
          <div class="result-card-head">
            <div><h3 class="result-card-title">What to do next</h3><p class="result-card-sub">Recommendations generated from where you lost points.</p></div>
          </div>
          <div class="rec-list">${recs || '<div class="review-empty">No recommendations — nice work.</div>'}</div>
          ${types ? `<div class="type-list"><div class="panel-kicker" style="margin-bottom:2px"><i></i> By question type</div>${types}</div>` : ''}
        </section>
      </div>

      ${focusBanner}

      <section class="review-section" aria-label="Question review">
        <div class="review-top">
          <h3 class="section-title">Question <em>review.</em></h3>
          <div class="review-filters" role="group" aria-label="Filter review by verdict">
            ${filterDefs.map(f => `<button class="filter-chip ${f.key === 'all' ? 'is-active' : ''}" type="button" data-review-filter="${f.key}" aria-pressed="${f.key === 'all'}">${esc(f.label)}</button>`).join('')}
          </div>
        </div>
        <div class="review-list" id="reviewList">${reviewListMarkup(r, 'all')}</div>
      </section>

      <div class="result-foot">
        <button class="btn btn-paper" type="button" data-new-quiz>${icon('plus')} Build another exam</button>
        <button class="btn btn-ghost" type="button" data-goto-progress>${icon('chart')} Open Progress radar</button>
      </div>
    </div>`;
  };

  /* ------------------------------------------------------------------ events */
  function onRootChange(e) {
    const t = e.target;
    if (t && t.matches && t.matches('.q-option input[type="radio"]')) {
      const label = t.closest('.q-option');
      const q = state.quiz && state.quiz.questions[state.quizIndex];
      if (label && q) selectOption(q.id, t.value);
    }
  }

  function onRootInput(e) {
    const t = e.target;
    if (!t || t.id !== 'shortAnswer') return;
    const q = state.quiz && state.quiz.questions[state.quizIndex];
    if (!q || state.quizChecks[q.id]) return;
    state.quizAnswers[q.id] = t.value;
    const counter = $('#shortCount');
    if (counter) { const n = wordCount(t.value); counter.textContent = `${n} ${n === 1 ? 'word' : 'words'}`; }
    const btn = $('#checkAnswerBtn');
    if (btn) btn.disabled = String(t.value || '').trim() === '';
    syncLiveProgress();
  }

  function onRootKeydown(e) {
    if (state.quizView !== 'taking' || !state.quiz) return;
    const t = e.target || {};
    const tag = (t.tagName || '').toLowerCase();
    if (tag === 'input' || tag === 'textarea' || tag === 'select' || t.isContentEditable) return;
    if (e.ctrlKey || e.metaKey || e.altKey) return;
    const q = state.quiz.questions[state.quizIndex];
    if (!q || q.type === 'short' || state.quizChecks[q.id]) return;
    const opts = q.options || [];
    let idx = -1;
    const key = e.key.toLowerCase();
    if (/^[a-f]$/.test(key)) idx = key.charCodeAt(0) - 97;
    else if (/^[1-6]$/.test(key)) idx = Number(key) - 1;
    if (idx >= 0 && idx < opts.length) {
      e.preventDefault();
      selectOption(q.id, opts[idx].id);
    }
  }

  function onExamClick(e) {
    /* open a source in the lens (result cards, review, feedback) */
    const srcBtn = e.target.closest('[data-open-source]');
    if (srcBtn) {
      try {
        const p = JSON.parse(decodeURIComponent(srcBtn.getAttribute('data-open-source')));
        NTE.openLens({ docId: p.docId, page: p.page, quotes: p.quotes || [], docShort: p.docShort, title: p.title, accent: p.accent });
      } catch (err) { /* ignore malformed */ }
      return;
    }

    if (state.quizView === 'taking' && state.quiz) {
      const quiz = state.quiz;
      const q = quiz.questions[state.quizIndex];
      if (e.target.closest('[data-exit-quiz]')) { exitQuiz(); return; }
      if (e.target.closest('[data-q-prev]')) { goTo(state.quizIndex - 1); return; }
      const nextBtn = e.target.closest('[data-q-next]');
      if (nextBtn && !nextBtn.disabled) { goTo(state.quizIndex + 1); return; }
      const jump = e.target.closest('[data-q-jump]');
      if (jump) { goTo(Number(jump.getAttribute('data-q-jump'))); return; }
      const checkBtn = e.target.closest('[data-check-answer]');
      if (checkBtn && !checkBtn.disabled) { checkQuestion(q, false); return; }
      const submitBtn = e.target.closest('[data-submit-quiz]');
      if (submitBtn && !submitBtn.disabled) {
        if (quiz.mode === 'practice' && q && !state.quizChecks[q.id] && hasAnswer(q)) {
          /* checking first is optional; go straight to the report */
        }
        P.submitQuiz(false);
        return;
      }
      return;
    }

    if (state.quizView === 'results') {
      if (e.target.closest('[data-retake-result]')) { P.retakeResult(state.quizResult); return; }
      if (e.target.closest('[data-new-quiz]')) { P.newQuiz(); return; }
      const focusBtn = e.target.closest('[data-focus-quiz]');
      if (focusBtn) {
        let topics = [];
        try { topics = JSON.parse(decodeURIComponent(focusBtn.getAttribute('data-focus-quiz') || '[]')); } catch (err) { topics = []; }
        const kind = focusBtn.getAttribute('data-focus-kind') || 'weak';
        /* Stay inside the sources this attempt was built from. */
        const scope = (state.quizResult && Array.isArray(state.quizResult.doc_ids)) ? state.quizResult.doc_ids : [];
        P.startFocusQuiz(topics.length ? topics : ((state.quizResult && state.quizResult.focus_topics) || []), kind, scope);
        return;
      }
      const filterBtn = e.target.closest('[data-review-filter]');
      if (filterBtn) { applyReviewFilter(filterBtn.getAttribute('data-review-filter')); return; }
      if (e.target.closest('[data-goto-progress]')) { NTE.goTab('progress', { scroll: true }); return; }
    }
  }

  P.initExam = function () {
    root = $('#practiceRoot'); if (!root) return;
    root.addEventListener('click', onExamClick);
    root.addEventListener('change', onRootChange);
    root.addEventListener('input', onRootInput);
    root.addEventListener('keydown', onRootKeydown);
    P.resetCheckState = function () { state.loading = {}; };
  };

  P.sourceBtn = sourceBtn;
  P.scrollToExamTop = scrollToExamTop;
})();
