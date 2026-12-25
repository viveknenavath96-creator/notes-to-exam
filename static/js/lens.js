/* ==========================================================================
   Notes-to-Exam · lens.js — Source Lens drawer (page image + highlights, notes)
   ========================================================================== */
(function () {
  'use strict';
  const NTE = window.NTE;
  const { $, esc, icon, api, fmt } = NTE;

  const lens = {
    open: false, docId: null, page: 1, pageCount: 1, quotes: [], quotePage: 1,
    docShort: '', title: '', accent: '', seq: 0, view: null, prevFocus: null, closeTimer: null,
  };

  const els = {};
  function cacheEls() {
    els.backdrop = $('#lensBackdrop'); els.lens = $('#lens'); els.panel = $('#lensPanel');
  }

  function normalize(text) {
    return String(text || '').toLowerCase().replace(/[\u2018\u2019]/g, "'").replace(/[\u201c\u201d]/g, '"')
      .replace(/\s+/g, ' ').replace(/[.;:]+$/g, '').trim();
  }

  function open(opts) {
    const o = opts || {};
    if (!els.lens) cacheEls();
    if (!o.docId) { NTE.toast('That source is no longer in your library.', 'error'); return; }
    clearTimeout(lens.closeTimer);
    lens.open = true; lens.seq += 1;
    lens.docId = o.docId; lens.page = Math.max(1, Number(o.page) || 1);
    lens.quotes = Array.isArray(o.quotes) ? o.quotes.filter(Boolean).slice(0, 4) : (o.quote ? [o.quote] : []);
    lens.quotePage = lens.page;
    lens.docShort = o.docShort || ''; lens.title = o.title || o.docShort || 'Source';
    lens.accent = o.accent || '';
    lens.view = null;
    if (!lens.prevFocus) lens.prevFocus = document.activeElement;
    document.body.classList.add('no-scroll');
    els.backdrop.hidden = false; els.lens.hidden = false;
    els.backdrop.style.display = ''; els.lens.style.display = '';
    els.panel.dataset.docId = lens.docId;
    renderSkeleton();
    requestAnimationFrame(() => {
      requestAnimationFrame(() => {
        els.backdrop.classList.add('is-open'); els.lens.classList.add('is-open');
        const closeBtn = $('#lensClose');
        if (closeBtn) closeBtn.focus({ preventScroll: true });
      });
    });
    load(lens.docId, lens.page, lens.quotes, ++lens.seq);
    NTE.announce('Source lens opened');
  }
  NTE.openLens = open;

  NTE.openLensFromCitation = function (cite) {
    if (!cite) return;
    const quotes = Array.isArray(cite.quotes) && cite.quotes.length ? cite.quotes.slice() : (cite.quote ? [cite.quote] : []);
    open({
      docId: cite.doc_id, page: cite.page, quotes,
      docShort: cite.doc_short || cite.doc_title || '', title: cite.doc_title || cite.doc_short || 'Source',
      accent: cite.accent || '',
    });
  };

  function close() {
    if (!lens.open) return;
    lens.open = false; lens.seq += 1;
    els.backdrop.classList.remove('is-open'); els.lens.classList.remove('is-open');
    document.body.classList.remove('no-scroll');
    lens.closeTimer = setTimeout(() => {
      if (lens.open) return;
      els.backdrop.hidden = true; els.lens.hidden = true; els.panel.innerHTML = '';
    }, 420);
    if (lens.prevFocus && lens.prevFocus.focus) { try { lens.prevFocus.focus({ preventScroll: true }); } catch (e) {} }
    lens.prevFocus = null;
    NTE.announce('Source lens closed');
  }

  function headMarkup() {
    const kind = lens.view ? (lens.view.kind === 'pdf' ? 'PDF' : 'Notes') : '';
    const title = lens.view ? lens.view.doc_title : (lens.title || 'Opening source…');
    const short = lens.view ? lens.view.doc_short : lens.docShort;
    const count = lens.view ? lens.view.page_count : (lens.pageCount || 0);
    const accent = (lens.view && lens.view.accent) || lens.accent || '';
    return `<div class="lens-head">
      <div class="lens-head-info">
        <div class="lens-eyebrow"><i style="background:${esc(accent || 'var(--coral-fill)')}"></i> Source Lens · page receipt</div>
        <h2 class="lens-doc" id="lensTitle">${esc(title)}</h2>
        <div class="lens-eyebrow" style="margin-top:7px;color:var(--faint)">${esc(short)}${kind ? ' · ' + kind : ''}${count ? ' · p.' + lens.page + ' of ' + count : ''}</div>
      </div>
      <div class="lens-head-actions">
        <button class="icon-btn" id="lensClose" type="button" aria-label="Close source lens" title="Close (Esc)">${icon('x')}</button>
      </div>
    </div>`;
  }

  function toolbarMarkup() {
    const v = lens.view;
    if (!v) return '';
    const atFirst = lens.page <= 1, atLast = lens.page >= v.page_count;
    return `<div class="lens-toolbar">
      <div class="lens-pager">
        <button class="icon-btn" type="button" data-lens-prev aria-label="Previous page" title="Previous page" ${atFirst ? 'disabled' : ''}>${icon('chevL')}</button>
        <span class="lens-page-count">PAGE ${lens.page} / ${v.page_count}</span>
        <button class="icon-btn" type="button" data-lens-next aria-label="Next page" title="Next page" ${atLast ? 'disabled' : ''}>${icon('chevR')}</button>
      </div>
      <div class="lens-links">
        <a class="lens-link" href="${esc(v.original_url)}" target="_blank" rel="noopener">${icon('external')} Open original</a>
        <a class="lens-link" href="${esc(v.original_url)}?download=1">${icon('download')} Download</a>
      </div>
    </div>`;
  }

  function renderSkeleton() {
    els.panel.innerHTML = `${headMarkup()}
      <div class="lens-body is-loading" id="lensBody">
        <div class="lens-skeleton"><div class="spinner spinner-lg"></div><span>Finding the receipt…</span></div>
      </div>`;
    bindShell();
  }

  function bindShell() {
    const closeBtn = $('#lensClose');
    if (closeBtn) closeBtn.addEventListener('click', close);
    const prev = $('[data-lens-prev]', els.panel), next = $('[data-lens-next]', els.panel);
    if (prev) prev.addEventListener('click', () => navigate(lens.page - 1));
    if (next) next.addEventListener('click', () => navigate(lens.page + 1));
  }

  async function load(docId, page, quotes, seq) {
    const qList = (quotes || []).slice(0, 4).map(q => String(q).slice(0, 420));
    let url = `/api/documents/${encodeURIComponent(docId)}/pages/${page}`;
    if (qList.length) url += `?quotes_json=${encodeURIComponent(JSON.stringify(qList))}`;
    try {
      const view = await api(url);
      if (seq !== lens.seq) return;
      lens.view = view; lens.pageCount = view.page_count;
      renderView(view);
    } catch (err) {
      if (seq !== lens.seq) return;
      renderError(err);
    }
  }

  function navigate(page) {
    const v = lens.view; if (!v) return;
    const target = Math.max(1, Math.min(v.page_count, page));
    if (target === lens.page) return;
    const seq = ++lens.seq;
    lens.page = target;
    lens.quotes = target === lens.quotePage ? lens.quotes : [];
    lens.view = null;
    renderSkeleton();
    load(lens.docId, target, target === lens.quotePage ? lens.quotes : [], seq);
  }

  function renderError(err) {
    els.panel.innerHTML = `${headMarkup()}
      <div class="lens-body"><div class="lens-empty">
        <div class="empty-mark" style="margin:0 auto 12px;width:48px;height:48px;color:var(--coral)">${icon('alert')}</div>
        <h4>Couldn't open that page</h4>
        <p>${esc(err.message || 'The source may have been removed from your library.')}</p>
        <div style="margin-top:16px"><button class="btn btn-paper btn-sm" id="lensRetry" type="button">Try again</button></div>
      </div></div>`;
    bindShell();
    const retry = $('#lensRetry');
    if (retry) retry.addEventListener('click', () => { lens.seq += 1; renderSkeleton(); load(lens.docId, lens.page, lens.quotes, ++lens.seq); });
  }

  function highlightCards(view) {
    const hs = Array.isArray(view.highlights) ? view.highlights : [];
    if (!hs.length) return '';
    return `<div class="lens-quotes">${hs.map(h => `
      <div class="lens-quote">
        <p>“${esc(h.quote)}”</p>
        <small>${h.matched ? '✶ Highlighted on this page' : '✶ Quoted from your notes · scroll the page to locate it'}</small>
      </div>`).join('')}</div>`;
  }

  function renderView(view) {
    const bodyId = 'lensBody';
    if (view.kind === 'pdf') {
      els.panel.innerHTML = `${headMarkup()}${toolbarMarkup()}
        <div class="lens-body" id="${bodyId}">
          <div class="lens-stage">
            <div class="lens-page" id="lensPage">
              <img id="lensPageImg" src="${esc(view.image_url)}" alt="${esc(view.doc_title || view.title)} — page ${view.page}" width="${Math.round(view.width || 612)}" height="${Math.round(view.height || 792)}">
              <div class="hl-layer" id="hlLayer"></div>
            </div>
          </div>
          ${highlightCards(view)}
          <p class="lens-hint"><kbd>←</kbd> <kbd>→</kbd> turn pages · <kbd>Esc</kbd> close · highlights are matched to the exact page text</p>
        </div>`;
      bindShell();
      const img = $('#lensPageImg'); const layer = $('#hlLayer'); const body = $('#lensBody');
      const viewQs = new URLSearchParams(location.search);
      const rects = [];
      (view.highlights || []).forEach(h => (h.rects || []).forEach(r => rects.push(r)));
      const paint = () => {
        if (!layer) return;
        layer.innerHTML = rects.map((r, i) => `<span class="hl-rect" style="left:${(r.x * 100).toFixed(3)}%;top:${(r.y * 100).toFixed(3)}%;width:${(r.w * 100).toFixed(3)}%;height:${(r.h * 100).toFixed(3)}%;animation-delay:${(0.15 + i * 0.12).toFixed(2)}s"></span>`).join('');
        if (rects.length && body) {
          const pageEl = $('#lensPage');
          const top = pageEl.offsetTop + rects[0].y * pageEl.clientHeight - 110;
          body.scrollTo({ top: Math.max(0, top), behavior: NTE.prefersReduced() ? 'auto' : 'smooth' });
        }
      };
      if (img) {
        if (img.complete && img.naturalWidth) paint();
        else { img.addEventListener('load', paint, { once: true }); img.addEventListener('error', () => { if (body) body.innerHTML = `<div class="lens-empty"><h4>Image unavailable</h4><p>Open the original PDF instead.</p></div>`; }, { once: true }); }
      }
      if (!NTE.prefersReduced()) paint();
      return;
    }
    /* notes / markdown */
    const blocks = Array.isArray(view.blocks) ? view.blocks : [];
    const qNorms = (lens.quotes || []).map(normalize).filter(q => q.length >= 16);
    let firstHl = -1;
    const htmlBlocks = blocks.map((b, i) => {
      const type = b.type || 'body';
      let cls = 'note-block';
      if (type === 'h1') cls += ' is-h1';
      else if (type === 'h2') cls += ' is-h2';
      else if (type === 'h3') cls += ' is-h3';
      else if (type === 'bullet' || type === 'numbered') cls += ' is-li';
      else if (type === 'callout') cls += ' is-callout';
      else if (type === 'code') cls += ' is-code';
      const n = normalize(b.text);
      const hit = qNorms.some(q => n.length >= 16 && (n.includes(q) || q.includes(n)));
      if (hit) { cls += ' is-hl'; if (firstHl < 0) firstHl = i; }
      return `<div class="${cls}">${esc(b.text)}</div>`;
    }).join('');
    els.panel.innerHTML = `${headMarkup()}${toolbarMarkup()}
      <div class="lens-body" id="${bodyId}">
        <div class="lens-notes">${htmlBlocks || '<div class="lens-empty"><h4>This page is empty</h4><p>Try another page.</p></div>'}</div>
        ${highlightCards(view)}
        <p class="lens-hint"><kbd>←</kbd> <kbd>→</kbd> turn pages · <kbd>Esc</kbd> close</p>
      </div>`;
    bindShell();
    if (firstHl >= 0) {
      const body = $('#lensBody'); const target = body ? body.querySelectorAll('.note-block')[firstHl] : null;
      if (body && target) {
        requestAnimationFrame(() => {
          const top = target.offsetTop - body.offsetTop - 140;
          body.scrollTo({ top: Math.max(0, top), behavior: NTE.prefersReduced() ? 'auto' : 'smooth' });
        });
      }
    }
  }

  function init() {
    cacheEls();
    if (!els.lens) return;
    els.backdrop.addEventListener('click', close);
    document.addEventListener('keydown', (e) => {
      if (!lens.open) return;
      if (e.key === 'Escape') { e.preventDefault(); close(); return; }
      const tag = (e.target && e.target.tagName || '').toLowerCase();
      if (tag === 'input' || tag === 'textarea' || (e.target && e.target.isContentEditable)) return;
      if (e.key === 'ArrowLeft') { e.preventDefault(); navigate(lens.page - 1); }
      if (e.key === 'ArrowRight') { e.preventDefault(); navigate(lens.page + 1); }
      if (e.key === 'Tab') {
        const focusables = Array.from(els.panel.querySelectorAll('button:not([disabled]), a[href]')).filter(el => el.offsetParent !== null);
        if (!focusables.length) return;
        const first = focusables[0], last = focusables[focusables.length - 1];
        if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
        else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
      }
    });
  }

  NTE.Lens = { init, open, close, navigate };
})();
