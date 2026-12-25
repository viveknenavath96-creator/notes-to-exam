/* ==========================================================================
   Notes-to-Exam · library.js — source shelf, uploads, paste notes, demo pack
   ========================================================================== */
(function () {
  'use strict';
  const NTE = window.NTE;
  const { $, esc, icon, api, fmt, toast, state } = NTE;

  let root = null;
  let busyUpload = false;
  let busyPaste = false;
  let busyRestore = false;
  let dragDepth = 0;
  const draft = { title: '', text: '' };

  const ALLOWED = ['.pdf', '.txt', '.md', '.markdown'];
  const MAX_FILE = 40 * 1024 * 1024;

  function render() {
    if (!root) root = $('#libraryRoot');
    if (!root) return;
    const ov = state.overview;
    if (!ov) {
      root.innerHTML = NTE.overviewGate('library', 'Opening your library…');
      return;
    }
    const docs = (ov.docs || []).slice().sort((a, b) => Number(!!a.is_demo) - Number(!!b.is_demo));
    const stats = ov.stats || {};
    const total = ov.demo_total || 5;
    const demoPresent = docs.filter(d => d.is_demo).length;
    const userPresent = docs.length - demoPresent;
    const hasDemoUi = (ov.demo_available || 0) > 0 || demoPresent > 0;

    /* ---------------------------------------------------------- demo pack (opt-in) */
    let banner = '';
    if (hasDemoUi && demoPresent === 0) {
      banner = `<div class="demo-banner is-optin" data-demo-banner="optin">
        <span><b>Optional demo pack — not loaded.</b> CS 230 · Machine Learning Foundations is 4 lecture PDFs and 1 study-notes pack. It is never used for your questions, quizzes or sample report unless you load it here, and even then your own uploads stay the default.</span>
        <button class="btn btn-ink btn-sm" type="button" data-restore-demo ${busyRestore ? 'disabled' : ''}>${icon('plus')} ${busyRestore ? 'Loading…' : 'Load demo pack'}</button>
      </div>`;
    } else if (hasDemoUi && demoPresent < total) {
      banner = `<div class="demo-banner is-optin" data-demo-banner="partial">
        <span><b>${demoPresent} of ${total} demo sources are on your shelf.</b> The pack is optional — restore it to bring all CS 230 lectures and study notes back.</span>
        <span class="demo-banner-actions">
          <button class="btn btn-ghost btn-sm" type="button" data-restore-demo ${busyRestore ? 'disabled' : ''}>${icon('refresh')} ${busyRestore ? 'Restoring…' : 'Restore demo pack'}</button>
          <button class="btn btn-ghost btn-sm" type="button" data-remove-demo>Remove demo pack</button>
        </span>
      </div>`;
    } else if (demoPresent >= total && total > 0) {
      banner = `<div class="demo-banner is-complete" data-demo-banner="loaded">
        <span><b>Demo pack on your shelf</b> — CS 230 · Machine Learning Foundations (${fmt.plural(demoPresent, 'demo source')}${userPresent ? '' : `, ${fmt.int(stats.pages)} pages`}). ${userPresent
          ? `Your ${fmt.plural(userPresent, 'own source')} ${userPresent === 1 ? 'is' : 'are'} the default for Ask and Practice; the demo pack is only used when you select it or have nothing of your own uploaded.`
          : 'It is only used while it is the only material on your shelf — add your own PDF or notes and they become the default.'}</span>
        <span class="demo-banner-actions">
          <span class="mono-tag">demo · optional</span>
          <button class="btn btn-ghost btn-sm" type="button" data-remove-demo>${icon('trash')} Remove demo pack</button>
        </span>
      </div>`;
    }

    /* ---------------------------------------------------------- doc cards */
    const docCards = docs.map(d => {
      const isPdf = d.kind === 'pdf';
      const topics = (d.topics || []).map(t => (typeof t === 'string' ? t : (t && t.name) || '')).filter(Boolean);
      const shownTopics = topics.slice(0, 6);
      const extraN = topics.length - shownTopics.length;
      const kindCls = !isPdf ? ' is-notes' : '';
      return `<article class="doc-card" data-doc-id="${esc(d.id)}">
        <span class="doc-spine" style="--doc-accent:${esc(d.accent || 'var(--cobalt-fill)')}"></span>
        <div class="doc-info">
          <div class="doc-title-row">
            <span class="doc-title">${esc(d.title || d.short_title || d.filename)}</span>
            <span class="doc-kind${kindCls}">${isPdf ? 'PDF' : 'Notes'}</span>
            ${d.is_demo ? '<span class="doc-kind is-demo">Demo</span>' : '<span class="doc-kind" style="background:var(--card-2);color:var(--muted)">Yours</span>'}
          </div>
          <div class="doc-meta">
            <span>${fmt.plural(d.page_count, 'page')}</span><i></i>
            <span>${fmt.int(d.word_count)} words</span><i></i>
            <span>${fmt.plural(d.chunk_count, 'passage')}</span><i></i>
            <span>${fmt.plural(topics.length, 'topic')}</span>
          </div>
          <div class="doc-filename" title="${esc(d.filename || '')}">${esc(d.filename || '')}</div>
          ${topics.length ? `<div class="doc-topics">${shownTopics.map(t => `<span class="topic-tag">${esc(t)}</span>`).join('')}${extraN > 0 ? `<span class="topic-tag is-more">+${extraN} more</span>` : ''}</div>` : ''}
        </div>
        <div class="doc-actions">
          <div class="doc-action-row">
            <button class="doc-icon-btn" type="button" data-practice-doc="${esc(d.id)}" title="Quiz me on this source" aria-label="Quiz me on ${esc(d.title)}">${icon('target')}</button>
            <button class="doc-icon-btn is-danger" type="button" data-delete-doc="${esc(d.id)}" title="Remove this source" aria-label="Remove ${esc(d.title)}">${icon('trash')}</button>
          </div>
          <button class="doc-read" type="button" data-preview-doc="${esc(d.id)}">${icon('eye')} Read</button>
        </div>
      </article>`;
    }).join('');

    const docsPanel = docs.length
      ? docCards
      : `<div class="empty-state" style="margin:10px auto 0;padding:34px 22px">
          <div class="empty-mark" style="width:52px;height:52px">${icon('book')}</div>
          <h3>Your shelf is <em>empty.</em></h3>
          <p>Upload a lecture PDF or paste your notes on the right. Pages are parsed, chunked and indexed in a couple of seconds — then Ask, Practice and Progress all come alive.</p>
        </div>`;

    /* ---------------------------------------------------------- stats card */
    const statRows = [
      ['Documents', fmt.int(stats.documents || 0)],
      ['Pages', fmt.int(stats.pages || 0)],
      ['Passages (chunks)', fmt.int(stats.passages || stats.n_chunks || 0)],
      ['Topics mapped', fmt.int(stats.topics || 0)],
      ['Words indexed', fmt.int(stats.words || 0)],
      ['Vocabulary', fmt.int(stats.vocab || 0)],
      ['Vector store', `${stats.embedding_dim || '—'}-dim × ${fmt.int(stats.vector_store_rows || stats.passages || 0)} rows`],
      ['Retrieval', 'BM25 · TF-IDF · LSA'],
    ];

    const totalPages = stats.pages || 0;
    const totalTopics = stats.topics || 0;
    const totalPassages = stats.passages || 0;

    root.innerHTML = `<div class="library-shell">
      <div class="library-head">
        <div class="library-head-copy">
          <div class="panel-kicker"><i></i> Source library · your shelf</div>
          <h3 class="panel-title" style="margin-top:8px">Every page you add becomes <em>searchable, citable, examinable.</em></h3>
          <p class="panel-sub">${docs.length
            ? `Your notes are parsed page by page, chunked into passages that never cross a page break, and embedded into a local vector store. Ask questions, open receipts, or build an exam straight from this shelf.`
            : `Add a PDF, a markdown file or a few paragraphs of notes. They never leave this machine — parsing, indexing and retrieval all run locally.`}</p>
        </div>
        <div class="library-stats-inline" aria-label="Library totals">
          <span class="lib-stat-pill"><b>${fmt.int(docs.length)}</b> sources</span>
          <span class="lib-stat-pill"><b>${fmt.int(totalPages)}</b> pages</span>
          <span class="lib-stat-pill"><b>${fmt.int(totalTopics)}</b> topics</span>
          <span class="lib-stat-pill"><b>${fmt.int(totalPassages)}</b> passages</span>
        </div>
      </div>

      ${banner}

      <div class="library-grid">
        <section class="panel-card docs-panel" aria-label="Indexed sources">
          <div class="doc-panel-head">
            <div>
              <div class="panel-kicker"><i></i> Indexed documents</div>
              <h3 class="panel-title" style="font-size:30px;margin-top:7px">Your <em>working set.</em></h3>
              <p class="panel-sub" style="margin-top:7px;font-size:13px">${demoPresent && userPresent
            ? `Ask and Practice use your ${fmt.plural(userPresent, 'own source')} by default. Demo sources are used only when you tick them explicitly.`
            : demoPresent
              ? 'The demo pack is optional and currently your only material. Add your own PDF or notes and they take over as the default.'
              : docs.length
                ? 'Ask answers only from these pages; Practice builds exams only from them.'
                : 'Nothing indexed yet. Add a PDF or paste your notes — they show up here as searchable, citable sources.'}</p>
            </div>
            <span class="doc-count">${fmt.plural(docs.length, 'source')} · ${fmt.plural(totalPages, 'page')}</span>
          </div>
          <div class="doc-list">${docsPanel}</div>
        </section>

        <aside class="lib-side">
          <div class="panel-card upload-card" style="padding:14px">
            <div class="dropzone ${busyUpload ? 'is-busy' : ''}" id="dropzone" role="button" tabindex="0" aria-label="Upload PDFs or notes files">
              <div class="dz-icon" aria-hidden="true"><svg viewBox="0 0 48 48" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M24 31V10M15 18l9-9 9 9"/><path d="M9 29v7a3 3 0 0 0 3 3h24a3 3 0 0 0 3-3v-7"/></svg></div>
              <h4>${busyUpload ? 'Parsing your pages…' : 'Drop PDFs or notes here'}</h4>
              <p>or click to browse — lecture PDFs, Markdown, plain text · up to 8 files, 40 MB each.</p>
              ${busyUpload
                ? `<div class="dz-busy"><span class="spinner"></span><span>Extracting text, chunking passages and rebuilding the index…</span></div>`
                : `<button class="btn btn-cobalt btn-sm" type="button" tabindex="-1">${icon('upload')} Choose files</button>
                   <div class="dz-hint">Stays on this machine · parsed page by page</div>`}
            </div>
          </div>

          <div class="panel-card paste-card">
            <div class="panel-kicker"><i></i> No PDF? No problem</div>
            <h3 class="paste-title">Paste notes <em style="color:var(--cobalt);font-family:var(--font-serif)">directly.</em></h3>
            <label class="sr-only" for="pasteTitle">Notes title (optional)</label>
            <input class="field" id="pasteTitle" type="text" maxlength="120" placeholder="Title (optional) — e.g. Week 5 · Attention &amp; transformers" value="${esc(draft.title)}" autocomplete="off">
            <label class="sr-only" for="pasteText">Notes text</label>
            <textarea class="field paste-text" id="pasteText" placeholder="Paste your notes here. Use # headings to split them into topics and pages, or just paste raw paragraphs — blank lines separate paragraphs." spellcheck="true">${esc(draft.text)}</textarea>
            <div class="paste-foot">
              <span class="paste-count" id="pasteCount">${fmt.int((draft.text || '').trim().length)} characters${draft.text && draft.text.trim().length < 20 ? ' · need at least 20' : ''}</span>
              <button class="btn btn-ink btn-sm" id="pasteSubmit" type="button" ${busyPaste || (draft.text || '').trim().length < 20 ? 'disabled' : ''}>${icon('plus')} ${busyPaste ? 'Indexing…' : 'Index these notes'}</button>
            </div>
          </div>

          <div class="panel-card lib-stats-card">
            <div class="panel-kicker"><i></i> Shelf totals · local engine</div>
            <ul class="lib-stat-list">
              ${statRows.map(r => `<li><span>${esc(r[0])}</span><b>${esc(r[1])}</b></li>`).join('')}
            </ul>
          </div>
        </aside>
      </div>
    </div>`;
  }

  /* ------------------------------------------------------------------ actions */
  function findDoc(id) {
    const ov = state.overview;
    return ((ov && ov.docs) || []).find(d => d.id === id) || null;
  }

  async function refresh() {
    try { await NTE.refreshOverview(); }
    catch (err) { toast(err.message || 'Could not refresh the library.', 'error'); }
  }

  async function restoreDemo(btn) {
    if (busyRestore) return;
    busyRestore = true;
    if (btn) { btn.disabled = true; btn.innerHTML = '<span class="spinner"></span> Loading demo pack…'; }
    try {
      const res = await api('/api/demo/restore', { method: 'POST' });
      const n = (res.added || []).length;
      const userN = ((res.overview && res.overview.docs) || []).filter(d => !d.is_demo).length;
      toast(n
        ? `Demo pack loaded — ${fmt.plural(n, 'source')} indexed.${userN ? ' Your own sources remain the default.' : ''}`
        : 'The demo pack is already on your shelf.', 'info');
      await refresh();
    } catch (err) {
      toast(err.message || 'Could not load the demo pack.', 'error');
    } finally {
      busyRestore = false;
      render();
    }
  }

  async function removeDemo(btn) {
    const ov = state.overview || {};
    const demoN = (ov.docs || []).filter(d => d.is_demo).length;
    const userN = (ov.docs || []).length - demoN;
    const ok = await NTE.confirmDialog({
      title: 'Remove the demo pack?',
      message: `This removes ${fmt.plural(demoN, 'demo source')} from your shelf and index.${userN ? ` Your ${fmt.plural(userN, 'own source')} ${userN === 1 ? 'stays' : 'stay'} untouched.` : ''} You can load the pack again any time.`,
      confirmLabel: 'Remove demo pack', cancelLabel: 'Keep it', danger: true,
    });
    if (!ok) return;
    if (btn) btn.disabled = true;
    try {
      const res = await api('/api/demo', { method: 'DELETE' });
      const n = (res.removed || []).length;
      toast(n ? `Demo pack removed — ${fmt.plural(n, 'source')} taken off your shelf.` : 'No demo sources were on your shelf.', 'info');
      await refresh();
    } catch (err) {
      toast(err.message || 'Could not remove the demo pack.', 'error');
    }
    render();
  }

  async function deleteDoc(id, btn) {
    const d = findDoc(id); if (!d) return;
    const ok = await NTE.confirmDialog({
      title: `Remove “${d.title}”?`,
      message: d.is_demo
        ? `Its ${fmt.plural(d.page_count, 'page')} and ${fmt.plural(d.chunk_count, 'passage')} will be removed from search, exams and the hero preview. You can bring the pack back any time with “Restore demo pack”.`
        : `Its ${fmt.plural(d.page_count, 'page')} and ${fmt.plural(d.chunk_count, 'passage')} will be deleted from your library and index. Uploaded files are not kept anywhere else, so this cannot be undone.`,
      confirmLabel: 'Remove source', cancelLabel: 'Keep it', danger: true,
    });
    if (!ok) return;
    if (btn) { btn.disabled = true; }
    try {
      await api(`/api/documents/${encodeURIComponent(id)}`, { method: 'DELETE' });
      toast(`Removed “${d.title}”.`, 'info');
      await refresh();
    } catch (err) {
      toast(err.message || 'Could not remove that source.', 'error');
      if (btn) btn.disabled = false;
    }
  }

  function quizDoc(id) {
    const d = findDoc(id); if (!d) return;
    const p = state.prefs;
    p.mode = 'practice';
    p.docIds = [id];
    p.topics = [];
    p.counts = { mcq: 4, truefalse: 2, short: 1 };
    NTE.savePrefs();
    NTE.goTab('practice', { scroll: true });
    if (NTE.Practice && NTE.Practice.generateFromBuilder) NTE.Practice.generateFromBuilder();
  }

  function setBusyUpload(on) {
    busyUpload = on;
    render();
    if (on) {
      const dz = $('#dropzone');
      if (dz) { dz.classList.add('is-busy'); }
    }
  }

  async function uploadFiles(fileList) {
    if (busyUpload) return;
    const files = Array.from(fileList || []);
    if (!files.length) return;
    if (files.length > 8) { toast('Upload up to 8 files at a time.', 'error'); return; }
    const fd = new FormData();
    const rejected = [];
    files.forEach(f => {
      const name = (f.name || '').toLowerCase();
      const okExt = ALLOWED.some(ext => name.endsWith(ext));
      if (!okExt) { rejected.push(`${f.name}: unsupported type (use PDF, .txt or .md)`); return; }
      if (f.size === 0) { rejected.push(`${f.name}: file is empty`); return; }
      if (f.size > MAX_FILE) { rejected.push(`${f.name}: larger than 40 MB`); return; }
      fd.append('files', f, f.name);
    });
    rejected.forEach(msg => toast(msg, 'error'));
    if (!Array.from(fd.keys()).length) return;

    setBusyUpload(true);
    NTE.setStudioStatus(`Parsing ${fmt.plural(files.length, 'file')} and rebuilding the index…`, 'busy');
    try {
      const res = await api('/api/upload', { method: 'POST', formData: fd });
      const added = res.added || [];
      const errors = res.errors || [];
      const pages = added.reduce((s, d) => s + Number(d.page_count || 0), 0);
      if (added.length) {
        toast(`Added ${fmt.plural(added.length, 'source')} · ${fmt.plural(pages, 'page')} indexed and ready.`);
      }
      errors.forEach(er => toast(`${er.file}: ${er.error}`, 'error'));
      NTE.announce(added.length ? 'Upload indexed' : 'Upload failed');
      if (added.length && added.length === 1) {
        const d = added[0];
        if (d && d.id) {
          /* leave the learner on the shelf so they see the new card; hero preview refreshes too */
        }
      }
    } catch (err) {
      const errs = err.data && Array.isArray(err.data.errors) ? err.data.errors : null;
      if (errs && errs.length) errs.forEach(er => toast(`${er.file}: ${er.error}`, 'error'));
      else toast(err.message || 'Upload failed. Try again.', 'error');
      NTE.setStudioStatus('Upload failed — check the file and try again', 'error');
    } finally {
      busyUpload = false;
      render();
      await refresh();
    }
  }

  async function submitPaste() {
    if (busyPaste) return;
    const textEl = $('#pasteText'), titleEl = $('#pasteTitle');
    const text = (textEl ? textEl.value : draft.text || '').trim();
    const title = (titleEl ? titleEl.value : draft.title || '').trim();
    if (text.length < 20) { toast('Add a little more text — notes need at least a couple of sentences.', 'info'); return; }
    busyPaste = true;
    render();
    const btn = $('#pasteSubmit'); /* re-rendered below in busy state */
    if (textEl) textEl.blur();
    NTE.setStudioStatus('Chunking and embedding your notes…', 'busy');
    try {
      const res = await api('/api/notes', { method: 'POST', body: { text, title: title || undefined } });
      const d = (res.added || [])[0];
      toast(d ? `Indexed “${d.title}” · ${fmt.plural(d.page_count, 'page')} · ${fmt.plural(d.chunk_count, 'passage')}.` : 'Notes indexed.');
      draft.title = ''; draft.text = '';
      busyPaste = false;
      render();
      await refresh();
    } catch (err) {
      busyPaste = false;
      draft.text = text; draft.title = title;
      render();
      toast(err.message || 'Could not index those notes.', 'error');
    }
  }

  /* ------------------------------------------------------------------ events */
  function onClick(e) {
    const restore = e.target.closest('[data-restore-demo]');
    if (restore) { restoreDemo(restore); return; }
    const removeDemoBtn = e.target.closest('[data-remove-demo]');
    if (removeDemoBtn) { removeDemo(removeDemoBtn); return; }

    const preview = e.target.closest('[data-preview-doc]');
    if (preview) {
      const d = findDoc(preview.getAttribute('data-preview-doc'));
      if (d) NTE.openLens({ docId: d.id, page: 1, quotes: [], docShort: d.short_title, title: d.title, accent: d.accent });
      return;
    }
    const practice = e.target.closest('[data-practice-doc]');
    if (practice) { quizDoc(practice.getAttribute('data-practice-doc')); return; }

    const del = e.target.closest('[data-delete-doc]');
    if (del) { deleteDoc(del.getAttribute('data-delete-doc'), del); return; }

    if (e.target.closest('#dropzone')) {
      if (busyUpload) return;
      const input = $('#fileInput');
      if (input) { input.value = ''; input.click(); }
      return;
    }
    if (e.target.closest('#pasteSubmit')) { submitPaste(); return; }
  }

  function bindRoot() {
    root.addEventListener('click', onClick);
    root.addEventListener('input', (e) => {
      const t = e.target;
      if (t.id === 'pasteText') {
        draft.text = t.value;
        const count = $('#pasteCount');
        const len = (t.value || '').trim().length;
        if (count) count.textContent = `${fmt.int(len)} characters${len < 20 ? ' · need at least 20' : ''}`;
        const btn = $('#pasteSubmit');
        if (btn) btn.disabled = busyPaste || len < 20;
      } else if (t.id === 'pasteTitle') {
        draft.title = t.value;
      }
    });
    root.addEventListener('keydown', (e) => {
      const t = e.target;
      if (t && t.id === 'pasteText' && e.key === 'Enter' && (e.ctrlKey || e.metaKey)) {
        e.preventDefault(); submitPaste();
      }
      if (t && t.closest && t.closest('#dropzone') && (e.key === 'Enter' || e.key === ' ')) {
        e.preventDefault();
        if (!busyUpload) { const input = $('#fileInput'); if (input) { input.value = ''; input.click(); } }
      }
    });

    /* drag & drop (delegated on root, counter avoids flicker over children) */
    root.addEventListener('dragenter', (e) => {
      if (!e.target.closest || !e.target.closest('#dropzone')) return;
      e.preventDefault(); dragDepth += 1;
      const dz = $('#dropzone'); if (dz && !busyUpload) dz.classList.add('is-dragover');
    });
    root.addEventListener('dragover', (e) => {
      if (!e.target.closest || !e.target.closest('#dropzone')) return;
      e.preventDefault();
      if (e.dataTransfer) e.dataTransfer.dropEffect = 'copy';
    });
    root.addEventListener('dragleave', (e) => {
      if (!e.target.closest || !e.target.closest('#dropzone')) return;
      dragDepth = Math.max(0, dragDepth - 1);
      if (dragDepth === 0) { const dz = $('#dropzone'); if (dz) dz.classList.remove('is-dragover'); }
    });
    root.addEventListener('drop', (e) => {
      if (!e.target.closest || !e.target.closest('#dropzone')) return;
      e.preventDefault(); dragDepth = 0;
      const dz = $('#dropzone'); if (dz) dz.classList.remove('is-dragover');
      if (busyUpload) return;
      const files = e.dataTransfer && e.dataTransfer.files;
      if (files && files.length) uploadFiles(files);
    });

    const fileInput = $('#fileInput');
    if (fileInput) {
      fileInput.addEventListener('change', () => {
        if (fileInput.files && fileInput.files.length) {
          const picked = Array.from(fileInput.files);
          uploadFiles(picked);
        }
        fileInput.value = '';
      });
    }
    /* stop the browser from opening files dropped outside the dropzone */
    window.addEventListener('dragover', (e) => {
      if (e.dataTransfer && Array.from(e.dataTransfer.types || []).includes('Files')) e.preventDefault();
    });
    window.addEventListener('drop', (e) => {
      if (e.dataTransfer && Array.from(e.dataTransfer.types || []).includes('Files') && !(e.target.closest && e.target.closest('#dropzone'))) e.preventDefault();
    });
  }

  function init() {
    root = $('#libraryRoot'); if (!root) return;
    bindRoot();
    NTE.hooks.overview.push(() => { render(); });
    NTE.hooks.tab.library = () => { render(); };
    render();
  }

  NTE.Library = { init, render, uploadFiles };
})();
