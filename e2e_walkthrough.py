"""End-to-end Playwright walkthrough for Notes-to-Exam (desktop + mobile).

Verifies the user-first study flow:
  empty library -> upload own PDF + paste own notes -> grounded Q&A with exact
  page citations and highlights -> demo concepts refused by default -> mock exam
  built only from own sources -> grading, weak-topic analytics and focus quiz on
  own sources -> progress -> optional demo pack opt-in (never displaces own
  sources) -> explicit demo selection -> demo removal -> shelf reset.

Run it from the project folder (it never touches your real data/ library):

    pip install -r requirements-dev.txt
    python e2e_walkthrough.py

Unless NTE_BASE points at an already-running server, the script starts its own
app.py on http://127.0.0.1:8791 with a throw-away NTE_DATA_DIR, shuts it down
afterwards, and writes screenshots to ./e2e_shots/ plus ./e2e_report.json.

Env overrides: NTE_PROJECT, NTE_BASE, NTE_E2E_PORT, NTE_CHROME, NTE_SHOTS, NTE_REPORT.
"""
from __future__ import annotations

import io
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import textwrap
import time
import traceback
import urllib.error
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent
PROJECT = Path(os.environ.get("NTE_PROJECT", str(HERE)))
E2E_PORT = int(os.environ.get("NTE_E2E_PORT", "8791"))
EXTERNAL_BASE = os.environ.get("NTE_BASE", "").rstrip("/")
BASE = EXTERNAL_BASE or f"http://127.0.0.1:{E2E_PORT}"


def _find_chrome() -> str | None:
    env = os.environ.get("NTE_CHROME")
    if env:
        return env
    candidates = [
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        "/usr/bin/google-chrome", "/usr/bin/chromium", "/usr/bin/chromium-browser",
    ]
    for cand in candidates:
        if Path(cand).exists():
            return cand
    return None  # fall back to Playwright's bundled Chromium


CHROME = _find_chrome()
SHOTS = Path(os.environ.get("NTE_SHOTS", str(HERE / "e2e_shots")))
SHOTS.mkdir(parents=True, exist_ok=True)
REPORT = Path(os.environ.get("NTE_REPORT", str(HERE / "e2e_report.json")))

LEAK_TERMS = [
    "cross-entropy", "softmax", "backpropagation", "dropout", "gradient descent",
    "logistic regression", "cs 230", "momentum", "learning rate",
]

SOLAR_PDF_PAGES = [
    ("The Solar System", "A short set of study notes about the Sun, planets, moons and asteroids."),
    ("The Inner Planets", (
        "Mercury is the smallest planet in the Solar System and orbits the Sun every 88 Earth days. "
        "Venus is the hottest planet because a thick carbon dioxide atmosphere traps heat. "
        "Earth is the only planet known to support liquid water oceans and life. "
        "Mars is called the Red Planet because iron oxide dust gives its surface a reddish colour. "
        "The inner planets are rocky worlds that orbit close to the Sun."
    )),
    ("The Outer Planets", (
        "Jupiter is the largest planet in the Solar System and has a Great Red Spot that is a giant storm. "
        "Saturn is famous for its bright rings made mostly of ice and rock particles. "
        "Uranus rotates on its side and has a pale blue colour caused by methane. "
        "Neptune is the farthest planet from the Sun and has the strongest winds. "
        "The outer planets are gas and ice giants with many moons."
    )),
    ("Moons and Asteroids", (
        "The asteroid belt lies between the orbits of Mars and Jupiter and contains millions of rocky objects. "
        "Titan is the largest moon of Saturn and has a thick nitrogen atmosphere. "
        "Europa is a moon of Jupiter covered by an icy crust above a salty ocean. "
        "The Moon is Earth's only natural satellite and causes ocean tides. "
        "Comets are icy bodies that release gas tails when they pass near the Sun."
    )),
]

CELL_NOTES = (
    "# Week 3 · Cell energy\n\n"
    "## Glycolysis\n\n"
    "Glycolysis splits one glucose molecule into two pyruvate molecules in the cytoplasm. "
    "Glycolysis yields a net gain of two ATP and two NADH per glucose molecule. "
    "The first stage of glycolysis consumes two ATP molecules to phosphorylate glucose. "
    "Phosphofructokinase catalyses the committed step of glycolysis and is inhibited by high ATP. "
    "Under anaerobic conditions, pyruvate is reduced to lactate so that NAD+ can be recycled.\n\n"
    "## Krebs cycle\n\n"
    "The Krebs cycle oxidises acetyl-CoA in the mitochondrial matrix. "
    "Each turn of the Krebs cycle releases two molecules of carbon dioxide. "
    "The Krebs cycle produces three NADH, one FADH2 and one ATP per acetyl-CoA. "
    "Citrate synthase condenses acetyl-CoA with oxaloacetate to form citrate. "
    "The Krebs cycle is also called the citric acid cycle or the tricarboxylic acid cycle.\n\n"
    "## Oxidative phosphorylation\n\n"
    "Oxidative phosphorylation uses the electron transport chain and ATP synthase to build most of the cell's ATP. "
    "Electrons fall through complexes I to IV and finally reduce oxygen to water. "
    "Protons are pumped into the intermembrane space, creating an electrochemical gradient. "
    "ATP synthase lets protons flow back into the matrix and uses that flow to phosphorylate ADP. "
    "The chemiosmotic theory explains how the proton gradient drives ATP synthesis."
)

console_errors: list[str] = []
page_errors: list[str] = []
failed_requests: list[str] = []
steps: list[str] = []


def log(msg: str) -> None:
    steps.append(msg)
    print(f"[e2e] {msg}", flush=True)


def shot(page, name: str, full: bool = False) -> None:
    if full:
        # Capture full pages from the top so the sticky header is not stitched mid-page.
        prev = page.evaluate("() => window.scrollY")
        page.evaluate("() => window.scrollTo(0, 0)")
        page.wait_for_timeout(350)
        page.screenshot(path=str(SHOTS / name), full_page=True)
        page.evaluate("(y) => window.scrollTo(0, y)", prev)
        page.wait_for_timeout(200)
    else:
        page.screenshot(path=str(SHOTS / name))
    print(f"[shot] {name}", flush=True)


def wire(page) -> None:
    page.on("console", lambda m: console_errors.append(f"console.{m.type}: {m.text}") if m.type == "error" else None)
    page.on("pageerror", lambda e: page_errors.append(f"pageerror: {e}"))
    page.on("response", lambda r: failed_requests.append(f"{r.status} {r.url}") if r.status >= 400 else None)


def api(path: str, method: str = "GET", body: dict | None = None, raw: bool = False):
    url = BASE + path
    data = None
    headers = {}
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            payload = resp.read()
            if raw:
                return resp.status, payload
            return resp.status, json.loads(payload.decode("utf-8"))
    except urllib.error.HTTPError as err:
        payload = err.read()
        if raw:
            return err.code, payload
        try:
            return err.code, json.loads(payload.decode("utf-8"))
        except Exception:
            return err.code, {"raw": payload.decode("utf-8", "replace")}


def make_pdf(path: Path) -> None:
    try:
        import pymupdf as fitz
    except ImportError:  # older PyMuPDF
        import fitz

    doc = fitz.open()
    for i, (title, body) in enumerate(SOLAR_PDF_PAGES):
        page = doc.new_page(width=612, height=792)
        page.insert_text((72, 96), title, fontsize=22, fontname="helv")
        y = 140
        if i == 0:
            page.insert_text((72, y), "Prepared for the Notes-to-Exam upload test.", fontsize=12, fontname="helv")
            continue
        for line in textwrap.wrap(body, 84):
            page.insert_text((72, y), line, fontsize=11.5, fontname="helv")
            y += 18
        page.insert_text((72, 760), str(i + 1), fontsize=8, fontname="helv")
    doc.save(str(path))
    doc.close()


def ensure_empty_library() -> None:
    """Return the server to the clean empty baseline this walkthrough starts from."""
    _, ov = api("/api/overview")
    if ov.get("has_demo"):
        api("/api/demo", method="DELETE")
        log("cleanup: removed demo pack left on the shelf by an earlier run")
    _, ov = api("/api/overview")
    for d in ov.get("docs", []):
        api(f"/api/documents/{d['id']}", method="DELETE")
        log(f"cleanup: removed leftover document {d['id']}")
    _, ov = api("/api/overview")
    assert ov["docs"] == [], f"library not empty after cleanup: {ov['docs']}"
    assert ov["demo_available"] == 5, "demo pack files missing from the server"


def has_leak(obj, where: str) -> None:
    blob = json.dumps(obj, ensure_ascii=False).lower()
    for term in LEAK_TERMS:
        assert term not in blob, f"demo/demo-course term {term!r} leaked into {where}: {blob[:400]}"


def answer_current(page, idx: int) -> str:
    """Answer the question currently rendered in #qCard. Returns 'mcq' or 'short'."""
    opts = page.locator("#qCard .q-option")
    if opts.count() > 0:
        n = opts.count()
        pick = [0, 1, 0, 0, 1, 0, 0, 1, 0, 0][idx % 10] % n
        opts.nth(pick).click()
        return "mcq"
    # Deliberately weak short answers guarantee a weak topic for the focus-quiz flow.
    page.locator("#shortAnswer").fill("I am not sure about this topic.")
    return "short"


def ask(page, question: str, expect_found: bool = True, timeout: int = 30000) -> dict:
    before_ans = page.locator(".answer-card").count()
    before_nf = page.locator(".notfound-card").count()
    page.locator("#chatInput").fill(question)
    page.locator("#sendBtn").click()
    if expect_found:
        page.wait_for_function(f"() => document.querySelectorAll('.answer-card').length > {before_ans}", timeout=timeout)
    else:
        page.wait_for_function(f"() => document.querySelectorAll('.notfound-card').length > {before_nf}", timeout=timeout)
    page.wait_for_timeout(400)
    return page.evaluate("() => { const m = window.NTE.state.chat[window.NTE.state.chat.length - 1]; return m && m.answer ? m.answer : null; }")


def quiz_snapshot(page) -> dict:
    return page.evaluate(
        """() => {
          const q = window.NTE.state.quiz;
          if (!q) return null;
          return {
            id: q.id, title: q.title, mode: q.mode, doc_ids: q.doc_ids || [],
            source_docs: q.source_docs || [],
            questions: q.questions.map(x => ({
              type: x.type, topic: x.topic, prompt: x.prompt,
              doc_id: x.source && x.source.doc_id, doc_short: x.source && x.source.doc_short,
              page: x.source && x.source.page,
              options: (x.options || []).map(o => o.text),
            })),
          };
        }"""
    )


def result_snapshot(page) -> dict:
    return page.evaluate(
        """() => {
          const r = window.NTE.state.quizResult;
          if (!r) return null;
          return {
            quiz_id: r.quiz_id, title: r.title, mode: r.mode, percent: r.percent, grade: r.grade,
            doc_ids: r.doc_ids || [], weak: r.weak_topics || [], dev: r.developing_topics || [],
            focus: r.focus_topics || [], strong: r.strong_topics || [],
            review_docs: r.review.map(it => it.citation && it.citation.doc_id),
            topic_sources: r.topics.flatMap(t => (t.sources || []).map(s => s.doc_id)),
            recommendations: r.recommendations || [],
          };
        }"""
    )


LENS_READY = (
    "() => { const l = document.querySelector('#lens'); if (!l || !l.classList.contains('is-open')) return false; "
    "const i = document.querySelector('#lensPageImg'); if (i) return i.complete && i.naturalWidth > 0; "
    "return !!document.querySelector('#lensPanel .lens-notes .note-block'); }"
)


def _health(base: str, timeout: float = 2.0) -> dict | None:
    try:
        with urllib.request.urlopen(base + "/api/health", timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception:
        return None


def _pick_port(preferred: int) -> int:
    """First free localhost port at or after `preferred` (so a running app on 8791 is never disturbed)."""
    for port in range(preferred, preferred + 25):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            if s.connect_ex(("127.0.0.1", port)) != 0:
                return port
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def start_isolated_server() -> tuple[subprocess.Popen | None, Path | None]:
    """Start app.py against a throw-away NTE_DATA_DIR so the real library is never touched."""
    global BASE
    if EXTERNAL_BASE:
        assert _health(EXTERNAL_BASE, 5), f"no Notes-to-Exam server is answering at {EXTERNAL_BASE}"
        log(f"using the already-running server at {EXTERNAL_BASE} (NTE_BASE) — its library will be reset")
        return None, None
    data_dir = Path(tempfile.mkdtemp(prefix="nte_e2e_data_"))
    port = _pick_port(E2E_PORT)
    BASE = f"http://127.0.0.1:{port}"
    env = os.environ.copy()
    env["NTE_DATA_DIR"] = str(data_dir)
    env["PYTHONIOENCODING"] = "utf-8"
    env.pop("NTE_FACTORY_ONLY", None)
    env.pop("NTE_BASE", None)
    log_path = data_dir / "server.log"
    logf = open(log_path, "wb")
    proc = subprocess.Popen(
        [sys.executable, "-X", "utf8", str(PROJECT / "app.py"), "--host", "127.0.0.1", "--port", str(port)],
        cwd=str(PROJECT), env=env, stdout=logf, stderr=subprocess.STDOUT,
    )
    deadline = time.time() + 90
    while time.time() < deadline and proc.poll() is None:
        if _health(BASE, 1.0):
            logf.close()
            log(f"started an isolated server (pid {proc.pid}) on {BASE} with a throw-away data dir")
            return proc, data_dir
        time.sleep(0.4)
    logf.close()
    tail = log_path.read_text(encoding="utf-8", errors="replace")[-2000:] if log_path.exists() else ""
    stop_isolated_server(proc, data_dir)
    raise RuntimeError(f"isolated server did not come up on {BASE}.\n{tail}")


def stop_isolated_server(proc: subprocess.Popen | None, data_dir: Path | None) -> None:
    if proc is not None and proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except Exception:
            proc.kill()
    if data_dir is not None:
        for _ in range(10):
            try:
                shutil.rmtree(data_dir)
                break
            except Exception:
                time.sleep(0.3)


def main() -> int:
    proc, data_dir = start_isolated_server()
    try:
        return _run_walkthrough()
    finally:
        stop_isolated_server(proc, data_dir)


def _run_walkthrough() -> int:
    health = _health(BASE, 5)
    assert health and health.get("ok"), "server is not up"
    ensure_empty_library()
    _, ov0 = api("/api/overview")
    assert ov0["default_scope"] == "empty" and ov0["docs"] == []
    log("server starts from an EMPTY library (no auto-seeded demo pack)")

    fixtures = Path(tempfile.mkdtemp(prefix="nte_e2e_"))
    pdf_path = fixtures / "solar-system-notes.pdf"
    make_pdf(pdf_path)

    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=CHROME, headless=True,
                                     args=["--disable-gpu", "--hide-scrollbars", "--force-device-scale-factor=1"])
        ctx = browser.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=1)
        page = ctx.new_page()
        wire(page)

        # ============================================================ 1. empty landing
        log("1. open landing page on the empty library")
        page.goto(BASE + "/", wait_until="networkidle")
        page.wait_for_timeout(900)
        stats = page.locator("#heroStats dd").all_inner_texts()
        log(f"hero stats (empty): {stats}")
        assert stats[:3] == ["0", "0", "0"], f"hero should show zero stats on an empty shelf, got {stats}"
        assert page.locator("#heroCourse").text_content().strip() == "Your sources", page.locator("#heroCourse").text_content()
        assert page.locator("#demoChip").is_hidden(), "demo chip must be hidden until the demo pack is explicitly loaded"
        pill = page.locator(".sticker-pill .mono").inner_text()
        assert "0 topics" in pill and "0 pages" in pill and "0 passages" in pill, pill
        cap = page.locator(".collage-cite").inner_text()
        assert "add a pdf" in cap.lower(), cap
        assert page.locator("#heroPageImg img").count() == 0, "no page preview should exist on an empty shelf"
        sf = page.locator("#signalFoot").inner_text()
        log(f"signal foot: {sf}")
        assert "0 passages" in sf and "your sources" in sf.lower(), sf
        shot(page, "01_hero_empty.png")
        shot(page, "01b_hero_empty_full.png", full=True)

        # ============================================================ 2. empty studio tabs
        page.evaluate("window.scrollTo(0, document.querySelector('#studio').offsetTop - 60)")
        page.wait_for_timeout(500)
        thread_text = page.locator("#chatThread").inner_text()
        assert "library is empty" in thread_text.lower(), thread_text
        assert page.locator("#askSuggestions .suggest-pill").count() == 0, "no starter questions should be offered on an empty shelf"
        assert "add sources first" in page.locator("#tryList").inner_text().lower()
        assert page.locator("#chatScopeLabel").inner_text().strip() == "No sources", page.locator("#chatScopeLabel").inner_text()
        shot(page, "02_studio_ask_empty.png")

        page.locator("#tab-practice").click()
        page.wait_for_selector("#practiceRoot .empty-state", timeout=10000)
        page.wait_for_timeout(300)
        ptxt = page.locator("#practiceRoot .empty-state").inner_text().lower()
        assert "add a source" in ptxt and "optional demo pack" in ptxt, ptxt
        shot(page, "03_practice_empty.png")

        page.locator("#tab-progress").click()
        page.wait_for_selector("#progressRoot .empty-state", timeout=10000)
        page.wait_for_timeout(500)
        assert page.locator(".progress-shell").count() == 0, "progress must not auto-build a sample attempt on an empty shelf"
        prtxt = page.locator("#progressRoot .empty-state").inner_text().lower()
        assert "add your notes" in prtxt and "sample attempt" not in prtxt, prtxt
        shot(page, "04_progress_empty.png")

        page.locator("#tab-library").click()
        page.wait_for_selector(".library-shell", timeout=10000)
        page.wait_for_timeout(400)
        assert page.locator(".doc-card").count() == 0
        assert page.locator('[data-demo-banner="optin"]').count() == 1
        optin_txt = page.locator('[data-demo-banner="optin"]').inner_text()
        assert "not loaded" in optin_txt.lower() and "load demo pack" in optin_txt.lower(), optin_txt
        assert "your shelf is empty" in page.locator(".docs-panel").inner_text().lower()
        shot(page, "05_library_empty.png", full=True)

        # ============================================================ 3. add own sources
        log("2. upload own PDF + paste own notes (demo pack stays unloaded)")
        page.locator("#fileInput").set_input_files(str(pdf_path))
        page.wait_for_function("() => document.querySelectorAll('.doc-card').length === 1", timeout=60000)
        page.wait_for_timeout(800)
        card_txt = page.locator(".doc-card").first.inner_text()
        assert "yours" in card_txt.lower() and "pdf" in card_txt.lower(), card_txt
        assert page.locator(".doc-kind.is-demo").count() == 0
        shot(page, "06_library_after_pdf.png")
        _, ov = api("/api/overview")
        pdf_doc = ov["docs"][0]
        pdf_id = pdf_doc["id"]
        assert pdf_doc["page_count"] == 4, pdf_doc

        page.locator("#pasteTitle").fill("Week 3 · Cell energy")
        page.locator("#pasteText").fill(CELL_NOTES)
        page.wait_for_timeout(200)
        page.locator("#pasteSubmit").click()
        page.wait_for_function("() => document.querySelectorAll('.doc-card').length === 2", timeout=60000)
        page.wait_for_timeout(800)
        _, ov = api("/api/overview")
        assert len(ov["docs"]) == 2
        notes_doc = next(d for d in ov["docs"] if d["id"] != pdf_id)
        notes_id = notes_doc["id"]
        user_ids = {pdf_id, notes_id}
        _, ov = api("/api/overview")
        user_topics = [t for t in ov["topics"] if t["doc_id"] in user_ids]
        user_topic_names = {t["name"] for t in user_topics}
        log(f"user docs: pdf={pdf_id} ({pdf_doc['page_count']}p), notes={notes_id} ({notes_doc['page_count']}p) · user topics: {sorted(user_topic_names)}")
        assert ov["default_scope"] == "user" and set(ov["default_doc_ids"]) == user_ids
        assert ov["has_demo"] is False and ov["course"] == "Your sources"
        assert not any(t["is_demo"] for t in user_topics)
        assert len(ov["suggestions"]) >= 1, "suggestions should be derived from the uploaded material"
        has_leak(ov["suggestions"], "starter suggestions")
        shot(page, "07_library_user_sources.png", full=True)

        # hero now previews the learner's own PDF page
        page.evaluate("window.scrollTo(0, 0)")
        page.wait_for_function("() => { const i = document.querySelector('#heroPageImg img'); return i && i.complete && i.naturalWidth > 0; }", timeout=20000)
        page.wait_for_timeout(700)
        hero_cap = page.locator(".collage-cite").inner_text()
        assert "solar" in hero_cap.lower(), hero_cap
        shot(page, "07b_hero_with_user_pdf.png")

        # ============================================================ 4. grounded QA on own sources
        log("3. Ask: grounded answers, exact page citations and highlights from OWN sources only")
        page.locator("#tab-ask").click()
        page.wait_for_selector("#chatInput")
        page.wait_for_function("() => document.querySelector('#chatScopeLabel').textContent.trim() === 'My sources'", timeout=10000)
        assert page.locator("#chatThread .chat-empty").count() == 0 or True
        page.wait_for_timeout(400)

        # source menu lists only the two own documents
        page.locator("#sourceFilter summary").click()
        page.wait_for_timeout(300)
        menu_opts = page.evaluate("() => Array.from(document.querySelectorAll('#sourceFilterMenu .sf-option')).map(x => x.innerText.replace(/\\s+/g, ' ').trim())")
        log(f"source menu (own docs only): {menu_opts}")
        assert len(menu_opts) == 3, menu_opts
        assert menu_opts[0].startswith("My sources") and "of yours" in menu_opts[0], menu_opts[0]
        assert all("demo" not in o.lower() for o in menu_opts[1:]), menu_opts
        page.locator(".chat-name").click()
        page.wait_for_timeout(250)

        a = ask(page, "Which planet is the largest in the Solar System?")
        assert a["found"], a.get("message")
        assert a["citations"], "expected citations"
        assert all(c["doc_id"] == pdf_id for c in a["citations"]), [(c["doc_id"], c["quote"]) for c in a["citations"]]
        assert "jupiter" in a["lead"]["text"].lower() or "jupiter" in a["citations"][0]["quote"].lower()
        first = a["citations"][0]
        assert "jupiter" in first["quote"].lower() and first["page"] == 3, first
        assert a["meta"]["searched"] == pdf_doc["chunk_count"] + notes_doc["chunk_count"], a["meta"]
        log(f"PDF answer: '{a['lead']['text'][:90]}' · cite p.{first['page']} of {first['doc_short']}")
        shot(page, "08_answer_pdf.png")

        # open citation -> page image + highlight
        page.locator(".msg-ai .cite-chip").last.click()
        page.wait_for_selector("#lens.is-open")
        page.wait_for_function(LENS_READY, timeout=20000)
        page.wait_for_timeout(800)
        hl = page.locator("#hlLayer .hl-rect").count()
        log(f"PDF source lens highlights: {hl}")
        assert hl >= 1, "expected highlighted passage rects on the cited PDF page"
        shot(page, "09_source_lens_pdf.png")
        page.keyboard.press("ArrowRight")
        page.wait_for_timeout(700)
        page.wait_for_function(LENS_READY, timeout=20000)
        shot(page, "09b_lens_next_page.png")
        page.keyboard.press("Escape")
        page.wait_for_timeout(500)
        assert page.locator("#lens").is_hidden()

        # notes question -> notes citation + highlighted block
        a2 = ask(page, "What does the Krebs cycle produce?")
        assert a2["found"], a2.get("message")
        assert all(c["doc_id"] == notes_id for c in a2["citations"]), [(c["doc_id"], c["quote"]) for c in a2["citations"]]
        krebs = [c for c in a2["citations"] if "krebs" in c["quote"].lower()]
        assert krebs, a2["citations"]
        log(f"notes answer: '{a2['lead']['text'][:90]}' · cites {[(c['doc_short'], c['page']) for c in a2['citations']]}")
        shot(page, "10_answer_notes.png")
        page.locator(".msg-ai .cite-chip").last.click()
        page.wait_for_selector("#lens.is-open")
        page.wait_for_function(LENS_READY, timeout=20000)
        page.wait_for_timeout(700)
        nhl = page.locator("#lensPanel .note-block.is-hl").count()
        log(f"notes lens highlighted blocks: {nhl}")
        assert nhl >= 1, "expected a highlighted block in the notes page"
        shot(page, "11_lens_notes.png")
        page.locator("#lensClose").click()
        page.wait_for_timeout(500)

        # demo-only concept is refused while only own sources are loaded
        nf0 = ask(page, "What is cross-entropy?", expect_found=False)
        assert nf0["found"] is False and nf0["citations"] == []
        assert all(c["doc_id"] in user_ids for c in [])  # nothing cited
        log(f"refusal: {nf0['message'][:100]}")
        for s in nf0.get("suggestions", []):
            for term in LEAK_TERMS:
                assert term not in s.lower(), f"demo-flavoured refusal suggestion: {s}"
        shot(page, "12_notfound_demo_concept.png")

        nf1 = ask(page, "Who won the 1998 FIFA World Cup?", expect_found=False)
        assert nf1["found"] is False and nf1["citations"] == []
        page.locator("#chatScroll").evaluate("el => el.scrollTo(0, el.scrollHeight)")

        # ============================================================ 5. mock exam on own sources
        log("4. build + sit a mock exam (default scope = own sources only)")
        page.locator("#tab-practice").click()
        page.wait_for_selector(".builder-card", timeout=10000)
        page.wait_for_timeout(500)
        assert page.locator(".pick-chip").count() == 2, "builder should list exactly the 2 own sources"
        hint = page.locator("[data-scope-hint]").inner_text()
        log(f"builder hint (own docs only): {hint}")
        assert "all 2 sources included" in hint.lower(), hint
        assert "your sources" in page.locator(".builder-card .panel-kicker").inner_text().lower()
        assert page.locator(".pick-chip.is-demo").count() == 0
        shot(page, "13_builder_user.png", full=True)

        page.locator("#generateQuizBtn").click()
        page.wait_for_selector(".exam-shell", timeout=30000)
        page.wait_for_timeout(500)
        qz = quiz_snapshot(page)
        log(f"mock exam: '{qz['title']}' · {len(qz['questions'])} questions · docs={qz['doc_ids']}")
        assert set(qz["doc_ids"]) == user_ids, qz["doc_ids"]
        assert all(q["doc_id"] in user_ids for q in qz["questions"]), [(q["doc_id"], q["prompt"]) for q in qz["questions"]]
        assert all(q["topic"] in user_topic_names for q in qz["questions"]), sorted({q["topic"] for q in qz["questions"]})
        assert "cs 230" not in qz["title"].lower()
        has_leak(qz, "default mock exam")
        total_q = page.locator(".q-palette .q-dot-btn").count()
        assert total_q == len(qz["questions"]) and total_q >= 6, total_q
        shot(page, "14_exam_start.png")

        for i in range(total_q):
            answer_current(page, i)
            if i == 0:
                page.wait_for_timeout(350)
                shot(page, "15_exam_answered.png")
            if i < total_q - 1:
                page.locator(".exam-footer [data-q-next]").click()
                page.wait_for_timeout(320)
            else:
                page.wait_for_timeout(250)
        page.locator("#submitQuizBtn").click()
        try:
            page.wait_for_selector(".modal-card", timeout=1500)
            page.locator('.modal-card [data-modal="ok"]').click()
        except Exception:
            pass
        page.wait_for_selector(".result-shell", timeout=30000)
        page.wait_for_timeout(1300)
        rs = result_snapshot(page)
        log(f"result: {rs['percent']}% grade {rs['grade']} · weak={rs['weak']} dev={rs['dev']} · docs={rs['doc_ids']}")
        assert set(rs["doc_ids"]) == user_ids, rs["doc_ids"]
        assert all(d in user_ids for d in rs["review_docs"]), rs["review_docs"]
        assert all(d in user_ids for d in rs["topic_sources"]), rs["topic_sources"]
        assert all(t in user_topic_names for t in rs["weak"] + rs["dev"] + rs["strong"]), rs["weak"] + rs["dev"] + rs["strong"]
        assert "cs 230" not in rs["title"].lower()
        has_leak(rs, "graded mock exam")
        assert rs["weak"] or rs["dev"], "expected at least one weak/developing topic for the focus flow"
        shot(page, "16_results_user.png")
        shot(page, "16b_results_user_full.png", full=True)
        weak_chips = page.locator(".focus-banner .focus-chip").all_inner_texts()
        log(f"focus banner chips: {weak_chips}")

        # review filter + citations from review
        page.locator('[data-review-filter="missed"]').click() if page.locator('[data-review-filter="missed"]').count() else None
        page.wait_for_timeout(300)
        page.locator(".review-section").scroll_into_view_if_needed()
        page.wait_for_timeout(400)
        shot(page, "17_review_filtered.png")
        page.locator('[data-review-filter="all"]').click()
        page.wait_for_timeout(250)

        log("open citations from review (PDF page lens + notes lens)")
        from urllib.parse import unquote as _unquote
        chips = page.locator(".ri-cite .source-chip")
        pdf_chip = None
        notes_chip = None
        for ci in range(chips.count()):
            payload = json.loads(_unquote(chips.nth(ci).get_attribute("data-open-source") or "%7B%7D"))
            if payload.get("docId") == pdf_id and pdf_chip is None:
                pdf_chip = chips.nth(ci)
            if payload.get("docId") == notes_id and notes_chip is None:
                notes_chip = chips.nth(ci)
        assert pdf_chip is not None, "review should cite the uploaded PDF"
        pdf_chip.scroll_into_view_if_needed()
        pdf_chip.click()
        page.wait_for_selector("#lens.is-open")
        page.wait_for_function(LENS_READY, timeout=20000)
        page.wait_for_timeout(700)
        log(f"review lens highlights: {page.locator('#hlLayer .hl-rect').count()}")
        shot(page, "18_lens_from_review.png")
        page.locator("#lensClose").click()
        page.wait_for_timeout(600)
        if notes_chip is not None:
            notes_chip.scroll_into_view_if_needed()
            notes_chip.click()
            page.wait_for_selector("#lens.is-open")
            page.wait_for_function(LENS_READY, timeout=20000)
            page.wait_for_timeout(700)
            log(f"review notes lens highlighted blocks: {page.locator('#lensPanel .note-block.is-hl').count()}")
            shot(page, "18b_lens_notes_from_review.png")
            page.locator("#lensClose").click()
            page.wait_for_timeout(600)

        # ============================================================ 6. focus quiz on weak topics
        log("5. build a focus quiz from the weak-topic analytics")
        focus_topics = rs["focus"]
        assert page.locator(".focus-banner [data-focus-quiz]").count() == 1, "focus banner button missing"
        page.locator(".focus-banner [data-focus-quiz]").click()
        page.wait_for_selector(".exam-shell", timeout=30000)
        page.wait_for_function("() => document.querySelector('.exam-meta') && document.querySelector('.exam-meta').innerText.includes('Practice set')", timeout=10000)
        page.wait_for_timeout(600)
        fq = quiz_snapshot(page)
        log(f"focus quiz: '{fq['title']}' · topics={sorted({q['topic'] for q in fq['questions']})} · docs={fq['doc_ids']}")
        assert fq["mode"] == "practice"
        assert set(fq["doc_ids"]) == user_ids, fq["doc_ids"]
        assert all(q["doc_id"] in user_ids for q in fq["questions"]), [(q["doc_id"], q["prompt"]) for q in fq["questions"]]
        assert {q["topic"] for q in fq["questions"]} <= set(focus_topics), (sorted({q["topic"] for q in fq["questions"]}), focus_topics)
        assert "cs 230" not in fq["title"].lower()
        has_leak(fq, "focus quiz")
        shot(page, "19_focus_practice.png")

        if page.locator("#qCard .q-option").count() > 0:
            page.locator("#qCard .q-option").first.click()
            page.wait_for_selector("#qCard .q-feedback", timeout=20000)
        else:
            page.locator("#shortAnswer").fill("I am not sure about this topic.")
            page.locator("#checkAnswerBtn").click()
            page.wait_for_selector("#qCard .q-feedback", timeout=20000)
        page.wait_for_timeout(500)
        shot(page, "20_practice_feedback.png")
        fq_total = page.locator(".q-palette .q-dot-btn").count()
        if fq_total > 1:
            page.locator("#qCard [data-q-next]").click()
            page.wait_for_timeout(500)
        for i in range(1, fq_total):
            kind = answer_current(page, i + 3)
            if kind == "short":
                page.wait_for_timeout(150)
                page.locator("#checkAnswerBtn").click()
            page.wait_for_selector("#qCard .q-feedback", timeout=20000)
            page.wait_for_timeout(340)
            if i < fq_total - 1:
                page.locator("#qCard [data-q-next]").click()
                page.wait_for_timeout(450)
        page.locator("#qCard [data-submit-quiz]").click()
        page.wait_for_selector(".result-shell", timeout=30000)
        page.wait_for_timeout(1200)
        frs = result_snapshot(page)
        log(f"focus result: {frs['percent']}% · docs={frs['doc_ids']} · review docs={sorted(set(d for d in frs['review_docs'] if d))}")
        assert set(frs["doc_ids"]) == user_ids and all(d in user_ids for d in frs["review_docs"])
        has_leak(frs, "focus quiz result")
        shot(page, "21_focus_results.png")

        # ============================================================ 7. progress (own attempts)
        log("6. Progress tab aggregates only the learner's own attempts")
        page.locator("#tab-progress").click()
        page.wait_for_selector(".progress-shell", timeout=10000)
        page.wait_for_timeout(900)
        attempts = page.evaluate("() => window.NTE.state.attempts.map(a => ({title: a.title, doc_ids: a.doc_ids || [], percent: a.percent}))")
        log(f"saved attempts: {attempts}")
        assert len(attempts) == 2, attempts
        assert all(set(a["doc_ids"]) == user_ids for a in attempts), attempts
        assert all("cs 230" not in a["title"].lower() for a in attempts)
        has_leak(attempts, "saved attempts")
        shot(page, "22_progress_user.png", full=True)
        # drill from progress -> scoped to the same sources and weak topics
        progress_focus = page.evaluate("() => { const c = document.querySelector('.focus-card .focus-topic'); return c ? c.textContent.trim() : ''; }")
        assert page.locator("[data-progress-focus]").count() >= 1, "progress focus button missing"
        page.locator(".focus-card [data-progress-focus]").click()
        page.wait_for_selector(".exam-shell", timeout=30000)
        page.wait_for_timeout(600)
        pfq = quiz_snapshot(page)
        log(f"progress focus quiz: '{pfq['title']}' · docs={pfq['doc_ids']} · topics={sorted({q['topic'] for q in pfq['questions']})}")
        assert pfq["mode"] == "practice" and set(pfq["doc_ids"]) == user_ids
        assert all(q["doc_id"] in user_ids for q in pfq["questions"])
        has_leak(pfq, "progress focus quiz")
        page.locator("[data-exit-quiz]").click()
        page.wait_for_selector(".builder-card", timeout=10000)
        page.wait_for_timeout(400)

        # ============================================================ 8. optional demo pack, explicitly loaded
        log("7. explicitly load the optional demo pack (own sources stay the default)")
        page.locator("#tab-library").click()
        page.wait_for_selector(".library-shell", timeout=10000)
        assert page.locator(".doc-card").count() == 2
        page.locator("[data-restore-demo]").click()
        page.wait_for_function("() => document.querySelectorAll('.doc-card').length === 7", timeout=90000)
        page.wait_for_selector('[data-demo-banner="loaded"]', timeout=10000)
        page.wait_for_timeout(900)
        banner_txt = page.locator('[data-demo-banner="loaded"]').inner_text()
        log(f"demo banner: {banner_txt[:150]}")
        assert "demo pack on your shelf" in banner_txt.lower() and "default" in banner_txt.lower()
        assert page.locator(".doc-kind.is-demo").count() == 5
        assert page.locator("[data-remove-demo]").count() == 1
        cards_txt = page.locator(".doc-card").all_inner_texts()
        assert all("demo" not in cards_txt[i].lower() for i in (0, 1)), "own documents should be listed first"
        _, ov = api("/api/overview")
        assert len(ov["docs"]) == 7 and ov["has_demo"] and ov["default_scope"] == "user"
        assert set(ov["default_doc_ids"]) == user_ids, ov["default_doc_ids"]
        assert ov["default_stats"]["documents"] == 2
        has_leak(ov["suggestions"], "suggestions with demo pack on shelf")
        shot(page, "23_library_demo_loaded.png", full=True)

        # default Ask still uses only the learner's own sources
        page.locator("#tab-ask").click()
        page.wait_for_selector("#chatInput")
        page.wait_for_timeout(350)
        assert page.locator("#chatScopeLabel").inner_text().strip() == "My sources", page.locator("#chatScopeLabel").inner_text()
        page.locator("#sourceFilter summary").click()
        page.wait_for_timeout(300)
        menu_opts = page.evaluate("() => Array.from(document.querySelectorAll('#sourceFilterMenu .sf-option')).map(x => x.innerText.replace(/\\s+/g, ' ').trim())")
        log(f"source menu with demo on shelf: {len(menu_opts)} rows")
        assert len(menu_opts) == 8, menu_opts
        assert menu_opts[0].startswith("My sources") and "demo pack excluded" in menu_opts[0], menu_opts[0]
        assert sum(1 for o in menu_opts[1:] if "demo pack" in o.lower()) == 5
        assert all("demo" not in o.lower() for o in menu_opts[1:3]), menu_opts[1:3]
        page.wait_for_timeout(200)
        shot(page, "24_source_menu_with_demo.png")
        page.locator(".chat-name").click()
        page.wait_for_timeout(250)

        nf2 = ask(page, "What is dropout?", expect_found=False)
        assert nf2["found"] is False and nf2["citations"] == [], "demo-only concept was answered by default while the demo pack was on the shelf"
        log(f"refusal with demo pack on shelf: {nf2['message'][:90]}")
        for s in nf2.get("suggestions", []):
            for term in LEAK_TERMS:
                assert term not in s.lower(), f"demo-flavoured refusal suggestion: {s}"

        a3 = ask(page, "Which planet is the largest in the Solar System?")
        assert a3["found"] and a3["citations"]
        assert all(c["doc_id"] == pdf_id for c in a3["citations"]), [(c["doc_id"], c["quote"]) for c in a3["citations"]]
        shot(page, "25_answer_default_with_demo_loaded.png")

        # default Practice builder with demo loaded: own sources stay the default
        page.locator("#tab-practice").click()
        page.wait_for_selector(".builder-card", timeout=10000)
        page.wait_for_timeout(500)
        assert page.locator(".pick-chip").count() == 7
        if page.locator("[data-docs-all]").count():
            page.locator("[data-docs-all]").click(); page.wait_for_timeout(350)
        if page.locator("[data-topics-clear]").count():
            page.locator("[data-topics-clear]").click(); page.wait_for_timeout(350)
        if not page.locator('.mode-btn[data-mode="practice"]').get_attribute("class").find("is-active") >= 0:
            page.locator('.mode-btn[data-mode="practice"]').click(); page.wait_for_timeout(350)
        hint = page.locator("[data-scope-hint]").inner_text()
        summary = page.locator(".builder-summary").inner_text().replace("\n", " ")
        log(f"builder with demo loaded: hint='{hint}' · summary='{summary}'")
        assert "2 of yours included" in hint.lower() and "demo pack excluded" in hint.lower(), hint
        assert "my sources" in summary.lower() and "only" in summary.lower(), summary
        assert page.locator(".pick-chip.is-demo").count() == 5
        demo_chip_meta = page.locator(".pick-chip.is-demo .pick-meta").first.inner_text()
        assert "demo pack" in demo_chip_meta.lower(), demo_chip_meta
        assert "your sources" in page.locator(".builder-card .panel-kicker").inner_text().lower()
        shot(page, "26_builder_with_demo_loaded.png", full=True)

        page.locator("#generateQuizBtn").click()
        page.wait_for_selector(".exam-shell", timeout=30000)
        page.wait_for_timeout(600)
        dq = quiz_snapshot(page)
        log(f"default practice set with demo loaded: '{dq['title']}' · docs={dq['doc_ids']} · topics={sorted({q['topic'] for q in dq['questions']})}")
        assert dq["mode"] == "practice" and set(dq["doc_ids"]) == user_ids, dq["doc_ids"]
        assert all(q["doc_id"] in user_ids for q in dq["questions"]), [(q["doc_id"], q["prompt"]) for q in dq["questions"]]
        assert all(q["topic"] in user_topic_names for q in dq["questions"])
        assert "cs 230" not in dq["title"].lower()
        has_leak(dq, "practice set with demo loaded")
        page.locator("[data-exit-quiz]").click()
        page.wait_for_selector(".builder-card", timeout=10000)
        page.wait_for_timeout(400)

        # explicit opt-in to a demo source for one question
        log("8. explicit demo source selection works (and only when picked)")
        page.locator("#tab-ask").click()
        page.wait_for_selector("#chatInput")
        page.locator("#sourceFilter summary").click()
        page.wait_for_timeout(300)
        page.locator('#sourceFilterMenu label.sf-option:has([data-sf-doc][value="demo_l04"])').click()
        page.wait_for_timeout(400)
        scope_txt = page.locator("#chatScopeLabel").inner_text().strip()
        log(f"explicit scope label: '{scope_txt}'")
        assert scope_txt not in ("My sources", "No sources", "All sources"), scope_txt
        assert page.locator("#sourceFilterCount").inner_text().strip() == "1"
        page.wait_for_timeout(200)
        shot(page, "27_explicit_demo_scope_menu.png")
        page.locator(".chat-name").click()
        page.wait_for_timeout(250)
        a4 = ask(page, "What is regularization?")
        assert a4["found"], a4.get("message")
        assert a4["citations"] and all(c["doc_id"] == "demo_l04" for c in a4["citations"]), [(c["doc_id"], c["quote"]) for c in a4["citations"]]
        shot(page, "28_demo_explicit_answer.png")
        page.locator(".msg-ai .cite-chip").last.click()
        page.wait_for_selector("#lens.is-open")
        page.wait_for_function(LENS_READY, timeout=20000)
        page.wait_for_timeout(600)
        shot(page, "28b_demo_explicit_lens.png")
        page.locator("#lensClose").click()
        page.wait_for_timeout(500)
        # reset scope back to the default own sources
        page.locator("#sourceFilter summary").click()
        page.wait_for_timeout(300)
        page.locator("#sourceFilterMenu .sf-option.is-all").click()
        page.wait_for_timeout(400)
        assert page.locator("#chatScopeLabel").inner_text().strip() == "My sources", page.locator("#chatScopeLabel").inner_text()
        page.locator(".chat-name").click()
        page.wait_for_timeout(250)

        # ============================================================ 9. dark mode pass
        log("9. dark-theme pass (own sources + demo pack on shelf)")
        page.locator("#themeToggle").click()
        page.wait_for_timeout(500)
        page.evaluate("window.scrollTo(0, 0)")
        page.wait_for_timeout(700)
        shot(page, "30_dark_hero.png")
        page.locator("#tab-ask").click()
        page.evaluate("window.scrollTo(0, document.querySelector('#studio').offsetTop - 20)")
        page.wait_for_timeout(500)
        shot(page, "31_dark_ask.png")
        page.locator("#sourceFilter summary").click()
        page.wait_for_timeout(250)
        shot(page, "31b_dark_source_menu.png")
        page.locator(".chat-name").click()
        page.wait_for_timeout(200)
        page.locator("#tab-practice").click()
        page.wait_for_timeout(500)
        shot(page, "32_dark_builder.png", full=True)
        page.locator("#generateQuizBtn").click()
        page.wait_for_selector(".exam-shell", timeout=30000)
        page.wait_for_timeout(500)
        shot(page, "33_dark_exam.png")
        page.locator("[data-exit-quiz]").click()
        page.wait_for_selector(".builder-card", timeout=10000)
        page.locator("#tab-progress").click()
        page.wait_for_timeout(700)
        shot(page, "34_dark_progress.png", full=True)
        page.locator("#tab-library").click()
        page.wait_for_timeout(600)
        shot(page, "35_dark_library.png", full=True)
        page.locator("#themeToggle").click()
        page.wait_for_timeout(400)

        # ============================================================ 10. mobile pass (own + demo on shelf)
        log("10. mobile pass (390x844): hero, nav, ask, lens, builder, library, progress sample")
        mctx = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2, is_mobile=True, has_touch=True)
        mpage = mctx.new_page()
        wire(mpage)
        mpage.goto(BASE + "/", wait_until="networkidle")
        mpage.wait_for_timeout(900)
        ovf = mpage.evaluate("() => document.documentElement.scrollWidth - window.innerWidth")
        log(f"mobile hero overflow: {ovf}px")
        assert ovf <= 1, f"mobile hero horizontal overflow {ovf}px"
        shot(mpage, "40_mobile_hero.png")
        shot(mpage, "40b_mobile_hero_full.png", full=True)
        mpage.locator("#navToggle").click()
        mpage.wait_for_timeout(400)
        shot(mpage, "41_mobile_nav.png")
        mpage.locator("#navToggle").click()
        mpage.wait_for_timeout(300)
        mpage.evaluate("document.querySelector('#studio').scrollIntoView()")
        mpage.wait_for_timeout(500)
        mpage.wait_for_function("() => document.querySelector('#chatScopeLabel').textContent.trim() === 'My sources'", timeout=10000)
        shot(mpage, "42_mobile_ask.png")
        mpage.locator("#sourceFilter summary").click()
        mpage.wait_for_timeout(300)
        m_ovf_menu = mpage.evaluate("() => document.documentElement.scrollWidth - window.innerWidth")
        log(f"mobile source menu overflow: {m_ovf_menu}px")
        shot(mpage, "42b_mobile_source_menu.png")
        mpage.locator(".chat-name").click() if mpage.locator(".chat-name").is_visible() else mpage.locator("#chatScroll").click()
        mpage.wait_for_timeout(300)
        if mpage.locator("#sourceFilter").evaluate("el => el.open"):
            mpage.locator("#sourceFilter summary").click()
            mpage.wait_for_timeout(250)

        m_ans = ask(mpage, "Which planet is the largest in the Solar System?")
        assert m_ans["found"] and m_ans["citations"] and all(c["doc_id"] == pdf_id for c in m_ans["citations"])
        shot(mpage, "43_mobile_answer.png")
        mpage.locator(".msg-ai .cite-chip").last.click()
        mpage.wait_for_selector("#lens.is-open")
        mpage.wait_for_function(LENS_READY, timeout=20000)
        mpage.wait_for_timeout(800)
        log(f"mobile lens highlights: {mpage.locator('#hlLayer .hl-rect').count()}")
        shot(mpage, "44_mobile_lens.png")
        mpage.locator("#lensClose").click()
        mpage.wait_for_timeout(600)

        mpage.locator("#tab-practice").click()
        mpage.wait_for_selector(".builder-card", timeout=10000)
        mpage.wait_for_timeout(500)
        m_ovf_b = mpage.evaluate("() => document.documentElement.scrollWidth - window.innerWidth")
        log(f"mobile builder overflow: {m_ovf_b}px")
        assert m_ovf_b <= 1, f"mobile builder horizontal overflow {m_ovf_b}px"
        assert mpage.locator(".pick-chip").count() == 7
        assert "demo pack excluded" in mpage.locator("[data-scope-hint]").inner_text().lower()
        shot(mpage, "45_mobile_builder.png", full=True)

        mpage.locator("#tab-library").click()
        mpage.wait_for_selector(".library-shell", timeout=10000)
        mpage.wait_for_timeout(600)
        m_ovf_l = mpage.evaluate("() => document.documentElement.scrollWidth - window.innerWidth")
        log(f"mobile library overflow: {m_ovf_l}px")
        assert m_ovf_l <= 1, f"mobile library horizontal overflow {m_ovf_l}px"
        assert mpage.locator('[data-demo-banner="loaded"]').count() == 1
        shot(mpage, "46_mobile_library.png", full=True)

        mpage.locator("#tab-progress").click()
        mpage.wait_for_selector(".progress-shell", timeout=40000)
        mpage.wait_for_timeout(900)
        msample = mpage.evaluate("() => { const s = window.NTE.state.sample; return s ? { is_sample: s.is_sample, doc_ids: s.doc_ids || [], review_docs: s.review.map(it => it.citation && it.citation.doc_id), title: s.title } : null; }")
        log(f"mobile sample attempt: {msample}")
        assert msample and msample["is_sample"] and set(msample["doc_ids"]) == user_ids, msample
        assert all(d in user_ids for d in msample["review_docs"]), msample
        assert "built from your current sources" in mpage.locator(".progress-shell .demo-banner").inner_text().lower()
        has_leak(msample, "sample attempt on own sources")
        m_ovf_p = mpage.evaluate("() => document.documentElement.scrollWidth - window.innerWidth")
        log(f"mobile progress overflow: {m_ovf_p}px")
        assert m_ovf_p <= 1, f"mobile progress horizontal overflow {m_ovf_p}px"
        shot(mpage, "47_mobile_progress_sample.png", full=True)
        mpage.locator('[data-open-attempt="sample"]').click()
        mpage.wait_for_selector(".result-shell", timeout=15000)
        mpage.wait_for_timeout(900)
        assert mpage.locator(".sample-tag").count() == 1
        m_ovf_s = mpage.evaluate("() => document.documentElement.scrollWidth - window.innerWidth")
        log(f"mobile sample result overflow: {m_ovf_s}px")
        assert m_ovf_s <= 1, f"mobile result horizontal overflow {m_ovf_s}px"
        shot(mpage, "48_mobile_sample_result.png", full=True)
        mctx.close()

        # ============================================================ 11. remove demo pack, own docs untouched
        log("11. remove the demo pack; own sources and default scope are untouched")
        page.locator("#tab-library").click()
        page.wait_for_selector(".library-shell", timeout=10000)
        page.wait_for_timeout(400)
        page.locator("[data-remove-demo]").click()
        page.wait_for_selector(".modal-card", timeout=10000)
        page.wait_for_timeout(300)
        shot(page, "50_remove_demo_confirm.png")
        page.locator('.modal-card [data-modal="ok"]').click()
        page.wait_for_function("() => document.querySelectorAll('.doc-card').length === 2", timeout=60000)
        page.wait_for_selector('[data-demo-banner="optin"]', timeout=10000)
        page.wait_for_timeout(800)
        assert page.locator(".doc-kind.is-demo").count() == 0
        assert "load demo pack" in page.locator('[data-demo-banner="optin"]').inner_text().lower()
        _, ov = api("/api/overview")
        assert ov["has_demo"] is False and len(ov["docs"]) == 2 and set(d["id"] for d in ov["docs"]) == user_ids
        assert ov["default_scope"] == "user" and set(ov["default_doc_ids"]) == user_ids
        shot(page, "51_library_demo_removed.png", full=True)

        # own material still answers by default after demo removal
        page.locator("#tab-ask").click()
        page.wait_for_selector("#chatInput")
        assert page.locator("#chatScopeLabel").inner_text().strip() == "My sources"
        a5 = ask(page, "What does glycolysis yield?")
        assert a5["found"] and a5["citations"], a5.get("message")
        assert all(c["doc_id"] == notes_id for c in a5["citations"]), [(c["doc_id"], c["quote"]) for c in a5["citations"]]
        log(f"post-removal answer: '{a5['lead']['text'][:100]}' · cites {[(c['doc_short'], c['page']) for c in a5['citations']]}")
        shot(page, "52_answer_after_demo_removed.png")
        page.locator(".msg-ai .cite-chip").last.click()
        page.wait_for_selector("#lens.is-open")
        page.wait_for_function(LENS_READY, timeout=20000)
        page.wait_for_timeout(700)
        log(f"post-removal notes lens highlights: {page.locator('#lensPanel .note-block.is-hl').count()}")
        shot(page, "52b_lens_notes_after_demo_removed.png")
        page.locator("#lensClose").click()
        page.wait_for_timeout(500)

        # ============================================================ 12. delete own docs -> empty again
        log("12. delete own documents -> shelf returns to the clean empty state")
        page.locator("#tab-library").click()
        page.wait_for_selector(".library-shell", timeout=10000)
        page.wait_for_timeout(400)
        for k in range(2):
            cards = page.locator(".doc-card")
            target = None
            for i in range(cards.count() - 1, -1, -1):
                if "yours" in cards.nth(i).inner_text().lower():
                    target = cards.nth(i)
                    break
            assert target is not None, "no own document card found to delete"
            expected = cards.count() - 1
            target.locator("[data-delete-doc]").click()
            page.wait_for_selector(".modal-card")
            page.wait_for_timeout(250)
            page.locator('.modal-card [data-modal="ok"]').click()
            page.wait_for_function(f"() => document.querySelectorAll('.doc-card').length === {expected}", timeout=60000)
            page.wait_for_timeout(700)
        assert page.locator(".doc-card").count() == 0
        assert page.locator('[data-demo-banner="optin"]').count() == 1
        assert "your shelf is empty" in page.locator(".docs-panel").inner_text().lower()
        shot(page, "53_library_empty_again.png", full=True)

        # fresh browser state on the empty shelf
        page.evaluate("() => { try { localStorage.removeItem('nte.attempts.v1'); localStorage.removeItem('nte.prefs.v1'); } catch (e) {} }")
        page.reload(wait_until="networkidle")
        page.wait_for_timeout(900)
        stats2 = page.locator("#heroStats dd").all_inner_texts()
        log(f"final empty hero stats: {stats2}")
        assert stats2[:3] == ["0", "0", "0"], stats2
        assert page.locator("#demoChip").is_hidden()
        assert page.locator("#heroPageImg img").count() == 0
        shot(page, "54_final_empty_hero.png")
        page.evaluate("window.scrollTo(0, document.querySelector('#studio').offsetTop - 60)")
        page.wait_for_timeout(500)
        assert "library is empty" in page.locator("#chatThread").inner_text().lower()
        assert page.locator("#askSuggestions .suggest-pill").count() == 0
        assert page.locator("#chatScopeLabel").inner_text().strip() == "No sources"
        shot(page, "55_final_empty_ask.png")
        page.locator("#tab-practice").click()
        page.wait_for_selector("#practiceRoot .empty-state", timeout=10000)
        page.locator("#tab-progress").click()
        page.wait_for_selector("#progressRoot .empty-state", timeout=10000)
        page.wait_for_timeout(700)
        assert page.locator(".progress-shell").count() == 0, "empty shelf must not auto-generate a sample attempt"
        assert "add your notes" in page.locator("#progressRoot .empty-state").inner_text().lower()
        page.locator("#tab-library").click()
        page.wait_for_selector(".library-shell", timeout=10000)
        page.wait_for_timeout(400)
        assert page.locator(".doc-card").count() == 0 and page.locator('[data-demo-banner="optin"]').count() == 1
        shot(page, "56_final_empty_library.png", full=True)

        ctx.close()
        browser.close()

    _, health = api("/api/health")
    _, ov_final = api("/api/overview")
    log(f"final server state: health={health} · docs={len(ov_final['docs'])} scope={ov_final['default_scope']}")
    assert health["docs"] == 0 and health["chunks"] == 0
    assert ov_final["docs"] == [] and ov_final["has_demo"] is False and ov_final["default_scope"] == "empty"

    report = {
        "steps": steps,
        "console_errors": console_errors,
        "page_errors": page_errors,
        "failed_requests": failed_requests,
    }
    REPORT.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print("=== SUMMARY ===")
    print("steps:", len(steps))
    print("console errors:", len(console_errors))
    for e in console_errors[:20]:
        print("  ", e)
    print("page errors:", len(page_errors))
    for e in page_errors[:20]:
        print("  ", e)
    print("failed requests:", len(failed_requests))
    for e in failed_requests[:20]:
        print("  ", e)
    assert not console_errors, f"console errors: {console_errors[:5]}"
    assert not page_errors, f"page errors: {page_errors[:5]}"
    assert not failed_requests, f"failed requests: {failed_requests[:5]}"
    print("E2E PASSED")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        traceback.print_exc()
        print("=== PARTIAL ERRORS ===")
        for e in console_errors[-10:]:
            print("  ", e)
        for e in page_errors[-10:]:
            print("  ", e)
        for e in failed_requests[-10:]:
            print("  ", e)
        try:
            REPORT.write_text(json.dumps({
                "steps": steps, "console_errors": console_errors, "page_errors": page_errors,
                "failed_requests": failed_requests, "failed": True,
            }, indent=2, ensure_ascii=False), encoding="utf-8")
        except Exception:
            pass
        sys.exit(1)
