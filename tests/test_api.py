"""HTTP API tests through Flask's test client."""
from __future__ import annotations

import io
import json
import unittest

from app import create_app
from engine.library import Library
from tests.helpers import DEMO_DIR, ROOT, FakeBackend, cleanup, login_as, temp_data_dir


class ApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data_dir = temp_data_dir("nte_api_")
        cls.lib = Library(data_dir=cls.data_dir, demo_dir=DEMO_DIR)
        cls.backend = FakeBackend()
        cls.app = create_app(library=cls.lib, testing=True, backend=cls.backend)
        cls.client = cls.app.test_client()
        cls.user_id = cls.backend.add_user("api-tester@example.com", "Password123!", "API Tester")
        login_as(cls.client, cls.backend, cls.user_id)
        cls.user_lib = cls.app.extensions["library_for"](cls.user_id)
        # demo pack is opt-in per student; this suite exercises it explicitly on the
        # signed-in student's private shelf.
        restore = cls.client.post("/api/demo/restore")
        assert restore.status_code == 200, restore.get_data(as_text=True)

    @classmethod
    def tearDownClass(cls):
        cleanup(cls.data_dir)

    # ------------------------------------------------------------------ pages + assets
    def test_index_page_links_every_asset(self):
        r = self.client.get("/")
        self.assertEqual(r.status_code, 200)
        html = r.get_data(as_text=True)
        self.assertIn("Notes-to-Exam", html)
        self.assertIn('id="heroCanvas"', html)
        self.assertIn('id="chatThread"', html)
        self.assertIn('id="lens"', html)
        for path in sorted((ROOT / "static" / "css").glob("*.css")):
            self.assertIn(f"css/{path.name}", html, f"missing stylesheet link: {path.name}")
            rr = self.client.get(f"/static/css/{path.name}")
            self.assertEqual(rr.status_code, 200, path.name)
            rr.close()
        for path in sorted((ROOT / "static" / "js").glob("*.js")):
            self.assertIn(f"js/{path.name}", html, f"missing script link: {path.name}")
            rr = self.client.get(f"/static/js/{path.name}")
            self.assertEqual(rr.status_code, 200, path.name)
            rr.close()
        for path in sorted((ROOT / "static" / "fonts").iterdir()):
            rr = self.client.get(f"/static/fonts/{path.name}")
            self.assertEqual(rr.status_code, 200, path.name)
            rr.close()
        fav = self.client.get("/static/favicon.svg")
        self.assertEqual(fav.status_code, 200)
        fav.close()

    def test_no_orphan_asset_references(self):
        # every local css/js asset on disk is referenced by the page, and no referenced file is missing;
        # fonts are referenced from the stylesheets via relative url("../fonts/…") instead of the HTML.
        import re
        html = self.client.get("/").get_data(as_text=True)
        refs = set(re.findall(r"/(static/[a-z]+/[A-Za-z0-9_.-]+\.(?:css|js))", html))
        refs |= set(re.findall(r"url_for\('static', filename='([^']+)'\)", html))
        file_refs = {r.replace("static/", "", 1) for r in refs if not r.startswith("favicon")}
        css_blob = "\n".join(p.read_text(encoding="utf-8") for p in sorted((ROOT / "static" / "css").glob("*.css")))
        font_refs = {f"fonts/{m}" for m in re.findall(r"fonts/([A-Za-z0-9_.-]+\.woff2)", css_blob)}
        on_disk = set()
        for sub in ("css", "js", "fonts"):
            for p in (ROOT / "static" / sub).iterdir():
                on_disk.add(f"{sub}/{p.name}")
        self.assertEqual(sorted(file_refs - on_disk), [], "page references files that do not exist")
        self.assertEqual(sorted(on_disk - (file_refs | font_refs)), [], "static files that are never loaded")
        self.assertEqual(sorted(font_refs - on_disk), [], "css references fonts that do not exist")

    # ------------------------------------------------------------------ meta
    def test_health_and_overview(self):
        r = self.client.get("/api/health")
        self.assertEqual(r.status_code, 200)
        j = r.get_json()
        self.assertTrue(j["ok"])
        self.assertEqual(j["docs"], 5)
        self.assertGreater(j["chunks"], 50)

        ov = self.client.get("/api/overview")
        self.assertEqual(ov.status_code, 200)
        data = ov.get_json()
        self.assertEqual(ov.headers["Cache-Control"], "no-store")
        self.assertEqual(data["version"], "1.0.0")
        for key in ("course", "has_demo", "demo_available", "demo_total", "docs", "topics", "stats", "suggestions", "engine"):
            self.assertIn(key, data)
        self.assertEqual(data["stats"]["pages"], 26)
        self.assertEqual(len(data["docs"]), 5)
        self.assertTrue(data["docs"][0]["title"])

    # ------------------------------------------------------------------ ask
    def test_ask_returns_grounded_answer(self):
        r = self.client.post("/api/ask", json={"question": "What is dropout?"})
        self.assertEqual(r.status_code, 200)
        a = r.get_json()
        self.assertTrue(a["found"])
        self.assertTrue(a["lead"]["text"])
        self.assertTrue(a["citations"])
        for key in ("id", "question", "found", "lead", "points", "citations", "confidence", "intent", "follow_ups", "meta", "plain_text"):
            self.assertIn(key, a)
        self.assertIn(a["confidence"]["label"], {"Strong", "Moderate", "Weak"})
        c = a["citations"][0]
        for key in ("n", "chunk_id", "doc_id", "doc_title", "doc_short", "page", "section", "quote", "quotes", "score", "accent"):
            self.assertIn(key, c)
        self.assertIn("retrieval_ms", a["meta"])

    def test_ask_validation_and_refusal(self):
        r = self.client.post("/api/ask", json={"question": " "})
        self.assertEqual(r.status_code, 400)
        self.assertIn("error", r.get_json())
        r = self.client.post("/api/ask", json={})
        self.assertEqual(r.status_code, 400)
        r = self.client.post("/api/ask", data="not json", content_type="text/plain")
        self.assertEqual(r.status_code, 400)
        r = self.client.post("/api/ask", json={"question": "Who won the 1998 World Cup?"})
        self.assertEqual(r.status_code, 200)
        self.assertFalse(r.get_json()["found"])

    # ------------------------------------------------------------------ source lens
    def test_page_view_and_image(self):
        a = self.client.post("/api/ask", json={"question": "What is cross-entropy?"}).get_json()
        cite = a["citations"][0]
        import json as _json
        from urllib.parse import quote as _q
        qs = _q(_json.dumps(cite.get("quotes") or [cite["quote"]]))
        r = self.client.get(f"/api/documents/{cite['doc_id']}/pages/{cite['page']}?quotes_json={qs}")
        self.assertEqual(r.status_code, 200)
        view = r.get_json()
        self.assertEqual(view["doc_id"], cite["doc_id"])
        self.assertEqual(view["page"], cite["page"])
        self.assertTrue(view["image_url"])
        self.assertTrue(view["highlights"])
        self.assertTrue(view["highlights"][0]["matched"])
        img = self.client.get(view["image_url"])
        self.assertEqual(img.status_code, 200)
        self.assertEqual(img.mimetype, "image/png")
        self.assertEqual(img.data[:8], b"\x89PNG\r\n\x1a\n")
        img.close()

        r = self.client.get(f"/api/documents/{cite['doc_id']}/file")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.mimetype, "application/pdf")
        r.close()

        notes = self.client.get("/api/documents/demo_s05/pages/1")
        self.assertEqual(notes.status_code, 200)
        self.assertEqual(notes.get_json()["kind"], "notes")
        self.assertTrue(notes.get_json()["blocks"])

        self.assertEqual(self.client.get("/api/documents/demo_l01/pages/999").status_code, 404)
        self.assertEqual(self.client.get("/api/documents/nope/pages/1").status_code, 404)

    # ------------------------------------------------------------------ quizzes
    def test_quiz_full_cycle(self):
        created = self.client.post("/api/quizzes", json={"mode": "mock", "counts": {"mcq": 3, "truefalse": 2, "short": 1}, "seed": 7})
        self.assertEqual(created.status_code, 201)
        quiz = created.get_json()
        self.assertEqual(quiz["mode"], "mock")
        self.assertEqual(len(quiz["questions"]), 6)
        qid = quiz["id"]
        for q in quiz["questions"]:
            self.assertNotIn("correct", q)
            self.assertNotIn("reference_answer", q)

        fetched = self.client.get(f"/api/quizzes/{qid}")
        self.assertEqual(fetched.status_code, 200)
        self.assertEqual(fetched.get_json()["id"], qid)

        mcq = next(q for q in quiz["questions"] if q["type"] == "mcq")
        wrong = next(o["id"] for o in mcq["options"] if o["id"] != mcq["correct"]) if "correct" in mcq else None
        # answers are hidden in the public payload, so just check that any option produces a well-formed verdict
        chk = self.client.post(f"/api/quizzes/{qid}/check", json={"question_id": mcq["id"], "answer": mcq["options"][0]["id"]})
        self.assertEqual(chk.status_code, 200)
        cj = chk.get_json()
        for key in ("question_id", "verdict", "earned", "max_points", "feedback", "correct_answer", "correct_answer_text", "citation"):
            self.assertIn(key, cj)
        self.assertIn(cj["verdict"], {"correct", "incorrect"})

        checks = self.client.post(f"/api/quizzes/{qid}/check", json={})
        self.assertEqual(checks.status_code, 400)
        self.assertEqual(self.client.post(f"/api/quizzes/{qid}/check", json={"question_id": "nope", "answer": "A"}).status_code, 404)
        self.assertEqual(self.client.post("/api/quizzes/nope/check", json={"question_id": mcq["id"], "answer": "A"}).status_code, 404)

        answers = {q["id"]: (q["options"][0]["id"] if q["options"] else "An answer written from memory.") for q in quiz["questions"]}
        graded = self.client.post(f"/api/quizzes/{qid}/grade", json={"answers": answers})
        self.assertEqual(graded.status_code, 200)
        res = graded.get_json()
        for key in ("quiz_id", "title", "mode", "earned_points", "max_points", "percent", "grade", "headline",
                    "correct_count", "partial_count", "incorrect_count", "unanswered_count", "question_count",
                    "answered_count", "topics", "weak_topics", "developing_topics", "strong_topics", "by_type",
                    "recommendations", "focus_topics", "review", "graded_at"):
            self.assertIn(key, res)
        self.assertEqual(res["question_count"], 6)
        self.assertEqual(res["answered_count"], 6)
        self.assertEqual(len(res["review"]), 6)
        self.assertGreaterEqual(res["percent"], 0)
        self.assertLessEqual(res["percent"], 100)

        self.assertEqual(self.client.post(f"/api/quizzes/{qid}/grade", json={"answers": "nope"}).status_code, 400)
        self.assertEqual(self.client.post("/api/quizzes/nope/grade", json={"answers": {}}).status_code, 404)
        self.assertEqual(self.client.get("/api/quizzes/nope").status_code, 404)

    def test_quiz_request_edge_cases(self):
        r = self.client.post("/api/quizzes", json={"mode": "unknown", "counts": {"mcq": 2, "truefalse": 0, "short": 0}})
        self.assertIn(r.status_code, (200, 201))
        self.assertEqual(r.get_json()["mode"], "mock")
        r = self.client.post("/api/quizzes", json={"mode": "practice", "counts": {"mcq": 0, "truefalse": 0, "short": 0}})
        # zero question request is rejected, not silently accepted
        self.assertEqual(r.status_code, 400)
        self.assertIn("error", r.get_json())

    def test_sample_attempt_endpoint(self):
        r = self.client.get("/api/sample-attempt")
        self.assertEqual(r.status_code, 200)
        s = r.get_json()
        self.assertTrue(s["is_sample"])
        self.assertEqual(s["question_count"], 10)
        self.assertTrue(s["weak_topics"])

    # ------------------------------------------------------------------ library writes
    def test_notes_upload_delete_roundtrip(self):
        before = len(self.client.get("/api/overview").get_json()["docs"])
        r = self.client.post("/api/notes", json={"text": "short", "title": ""})
        self.assertEqual(r.status_code, 400)

        text = (
            "# Week 7 · Attention\n\n## Self-attention\n\n"
            + ("Self-attention lets every token weigh every other token, producing context-aware representations in parallel. " * 5)
            + "\n\n## Multi-head attention\n\n"
            + ("Multi-head attention runs several attention heads in parallel so each can specialise in a different relationship. " * 5)
        )
        r = self.client.post("/api/notes", json={"text": text, "title": "Week 7 · Attention"})
        self.assertEqual(r.status_code, 201)
        body = r.get_json()
        self.assertEqual(len(body["added"]), 1)
        doc = body["added"][0]
        self.assertEqual(doc["title"], "Week 7 · Attention")
        self.assertEqual(len(body["overview"]["docs"]), before + 1)

        ask = self.client.post("/api/ask", json={"question": "What does multi-head attention do?", "doc_ids": [doc["id"]]}).get_json()
        self.assertTrue(ask["found"])
        self.assertTrue(all(c["doc_id"] == doc["id"] for c in ask["citations"]))

        d = self.client.delete(f"/api/documents/{doc['id']}")
        self.assertEqual(d.status_code, 200)
        self.assertEqual(d.get_json()["deleted"], doc["id"])
        self.assertEqual(len(d.get_json()["overview"]["docs"]), before)
        self.assertEqual(self.client.delete(f"/api/documents/{doc['id']}").status_code, 404)

    def test_upload_multipart(self):
        before = len(self.client.get("/api/overview").get_json()["docs"])
        md = ("# Lecture notes on PCA\n\n## Principal components\n\n"
              + ("Principal component analysis projects data onto the directions of greatest variance, which are the eigenvectors of the covariance matrix. " * 5)).encode("utf-8")
        try:
            data = {"files": [(io.BytesIO(md), "pca-notes.md")]}
            r = self.client.post("/api/upload", data=data, content_type="multipart/form-data")
            self.assertEqual(r.status_code, 201)
            body = r.get_json()
            self.assertEqual(len(body["added"]), 1)
            self.assertEqual(body["errors"], [])
            doc = body["added"][0]
            self.assertEqual(doc["filename"], "pca-notes.md")
            self.assertEqual(doc["kind"], "notes")
            self.assertEqual(len(body["overview"]["docs"]), before + 1)

            # the uploaded markdown is searchable immediately and cites its own virtual page
            ask = self.client.post("/api/ask", json={"question": "What is principal component analysis?", "doc_ids": [doc["id"]]}).get_json()
            self.assertTrue(ask["found"])
            self.assertTrue(all(c["doc_id"] == doc["id"] for c in ask["citations"]))

            # unsupported file type
            bad = {"files": [(io.BytesIO(b"MZ"), "virus.exe")]}
            rb = self.client.post("/api/upload", data=bad, content_type="multipart/form-data")
            self.assertEqual(rb.status_code, 400)
            self.assertIn("errors", rb.get_json())

            # mixed batch: one good, one bad -> 200 with errors listed
            mixed = {"files": [(io.BytesIO(md), "pca-notes-2.md"), (io.BytesIO(b"x"), "bad.exe")]}
            rm = self.client.post("/api/upload", data=mixed, content_type="multipart/form-data")
            self.assertEqual(rm.status_code, 200)
            self.assertEqual(len(rm.get_json()["added"]), 1)
            self.assertEqual(len(rm.get_json()["errors"]), 1)

            # empty request
            self.assertEqual(self.client.post("/api/upload", data={}, content_type="multipart/form-data").status_code, 400)
        finally:
            for d in self.client.get("/api/overview").get_json()["docs"]:
                if d["filename"] in ("pca-notes.md", "pca-notes-2.md"):
                    self.client.delete(f"/api/documents/{d['id']}")
        self.assertEqual(len(self.client.get("/api/overview").get_json()["docs"]), before)

    def test_demo_delete_and_restore_via_api(self):
        try:
            r = self.client.delete("/api/documents/demo_l01")
            self.assertEqual(r.status_code, 200)
            body = r.get_json()
            ids = [d["id"] for d in body["overview"]["docs"]]
            self.assertNotIn("demo_l01", ids)
            self.assertEqual(len(ids), 4)
            self.assertTrue(body["overview"]["has_demo"])  # other demo sources are still on the shelf
            self.assertEqual(body["overview"]["demo_available"], 5)
            self.assertEqual(body["overview"]["docs"][0]["is_demo"], True)
            # the removed lecture is no longer searchable
            ask = self.client.post("/api/ask", json={"question": "What does the chain rule have to do with backpropagation?", "doc_ids": ["demo_l01"]}).get_json()
            self.assertFalse(ask["found"])
            r = self.client.post("/api/demo/restore")
            self.assertEqual(r.status_code, 200)
            added = r.get_json()["added"]
            self.assertEqual([d["id"] for d in added], ["demo_l01"])
            self.assertTrue(r.get_json()["overview"]["has_demo"])
            self.assertEqual(len(r.get_json()["overview"]["docs"]), 5)
            # restoring again is a no-op
            again = self.client.post("/api/demo/restore")
            self.assertEqual(again.status_code, 200)
            self.assertEqual(again.get_json()["added"], [])
        finally:
            if "demo_l01" not in [d["id"] for d in self.user_lib.overview()["docs"]]:
                self.user_lib.restore_demo()

    def test_unknown_api_route_is_json_404(self):
        r = self.client.get("/api/does-not-exist")
        self.assertEqual(r.status_code, 404)
        self.assertIn("error", r.get_json())

    def test_no_state_changed_for_ui_assets(self):
        # GET / with a weird path still renders SPA shell for non-API 404s
        r = self.client.get("/some/deep/link")
        self.assertEqual(r.status_code, 404)
        self.assertIn("Notes-to-Exam", r.get_data(as_text=True))


# ---------------------------------------------------------------------------
# User-first behaviour: the learner's own uploads are the only default source
# ---------------------------------------------------------------------------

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

CELL_NOTES_API = (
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


def _make_solar_pdf(path) -> None:
    """Typeset a real multi-page PDF (cover + 3 content pages) with PyMuPDF."""
    import textwrap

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
        page.insert_text((72, 760), "4", fontsize=8, fontname="helv")
    doc.save(str(path))
    doc.close()


class DefaultScopeApiTests(unittest.TestCase):
    def setUp(self):
        self.data_dir = temp_data_dir("nte_api_user_")
        self.lib = Library(data_dir=self.data_dir, demo_dir=DEMO_DIR)
        self.backend = FakeBackend()
        self.app = create_app(library=self.lib, testing=True, backend=self.backend)
        self.client = self.app.test_client()
        self.user_id = self.backend.add_user("scope-tester@example.com", "Password123!", "Scope Tester")
        login_as(self.client, self.backend, self.user_id)
        self.user_lib = self.app.extensions["library_for"](self.user_id)

    def tearDown(self):
        cleanup(self.data_dir)

    def _upload_user_material(self, load_demo_first: bool = True):
        if load_demo_first:
            r = self.client.post("/api/demo/restore")
            self.assertEqual(r.status_code, 200)
            self.assertEqual(len(r.get_json()["added"]), 5)
        pdf_path = self.data_dir / "solar-system-notes.pdf"
        _make_solar_pdf(pdf_path)
        r = self.client.post(
            "/api/upload",
            data={"files": [(io.BytesIO(pdf_path.read_bytes()), "solar-system-notes.pdf")]},
            content_type="multipart/form-data",
        )
        self.assertEqual(r.status_code, 201, r.get_data(as_text=True))
        pdf_doc = r.get_json()["added"][0]
        r = self.client.post("/api/notes", json={"text": CELL_NOTES_API, "title": "Week 3 · Cell energy"})
        self.assertEqual(r.status_code, 201, r.get_data(as_text=True))
        notes_doc = r.get_json()["added"][0]
        return pdf_doc, notes_doc

    # ------------------------------------------------------------------ empty shelf
    def test_empty_library_api_reports_no_sources(self):
        h = self.client.get("/api/health").get_json()
        self.assertEqual(h["docs"], 0)
        self.assertEqual(h["chunks"], 0)
        ov = self.client.get("/api/overview").get_json()
        self.assertEqual(ov["docs"], [])
        self.assertFalse(ov["has_demo"])
        self.assertFalse(ov["has_user_docs"])
        self.assertEqual(ov["default_scope"], "empty")
        self.assertEqual(ov["default_doc_ids"], [])
        self.assertEqual(ov["demo_available"], 5)
        self.assertEqual(ov["suggestions"], [])
        self.assertEqual(ov["default_stats"]["pages"], 0)

        a = self.client.post("/api/ask", json={"question": "What is cross-entropy?"}).get_json()
        self.assertFalse(a["found"])
        self.assertEqual(a["citations"], [])
        self.assertIn("library is empty", a["message"].lower())

        q = self.client.post("/api/quizzes", json={"mode": "mock"})
        self.assertEqual(q.status_code, 400)
        self.assertIn("empty", q.get_json()["error"].lower())
        self.assertEqual(self.client.get("/api/sample-attempt").status_code, 404)
        self.assertEqual(self.client.delete("/api/demo").get_json()["removed"], [])

    # ------------------------------------------------------------------ full user-first lifecycle
    def test_user_uploads_only_scope_for_ask_quiz_grade_and_progress(self):
        pdf_doc, notes_doc = self._upload_user_material(load_demo_first=True)
        user_ids = {pdf_doc["id"], notes_doc["id"]}

        # overview: default working set = the 2 user docs, even with the 5 demo docs on the shelf
        ov = self.client.get("/api/overview").get_json()
        self.assertEqual(len(ov["docs"]), 7)
        self.assertEqual(ov["default_scope"], "user")
        self.assertEqual(set(ov["default_doc_ids"]), user_ids)
        self.assertEqual(ov["course"], "Your sources")
        self.assertTrue(ov["has_demo"])
        self.assertTrue(ov["has_user_docs"])
        self.assertEqual(ov["default_stats"]["documents"], 2)
        self.assertEqual(ov["default_stats"]["pages"], pdf_doc["page_count"] + notes_doc["page_count"])
        self.assertEqual(ov["default_stats"]["passages"], pdf_doc["chunk_count"] + notes_doc["chunk_count"])
        for s in ov["suggestions"]:
            for term in LEAK_TERMS:
                self.assertNotIn(term, s.lower(), f"demo-flavoured suggestion leaked: {s}")

        # ---- grounded QA with exact PDF page citations, highlights and page image
        a = self.client.post("/api/ask", json={"question": "Which planet is the largest in the Solar System?"}).get_json()
        self.assertTrue(a["found"], a.get("message"))
        self.assertTrue(a["citations"])
        self.assertTrue(all(c["doc_id"] == pdf_doc["id"] for c in a["citations"]))
        # the lead citation is the Jupiter sentence on page 3 of the uploaded PDF
        self.assertIn("jupiter", a["citations"][0]["quote"].lower())
        self.assertEqual(a["citations"][0]["page"], 3)
        self.assertEqual(a["meta"]["searched"], pdf_doc["chunk_count"] + notes_doc["chunk_count"])
        cite = next(c for c in a["citations"] if "jupiter" in c["quote"].lower())
        import json as _json
        from urllib.parse import quote as _q
        qs = _q(_json.dumps(cite.get("quotes") or [cite["quote"]]))
        view = self.client.get(f"/api/documents/{cite['doc_id']}/pages/{cite['page']}?quotes_json={qs}").get_json()
        self.assertEqual(view["kind"], "pdf")
        self.assertEqual(view["page"], 3)
        self.assertTrue(view["highlights"])
        self.assertTrue(view["highlights"][0]["matched"])
        self.assertTrue(view["highlights"][0]["rects"])
        img = self.client.get(view["image_url"])
        self.assertEqual(img.status_code, 200)
        self.assertEqual(img.data[:8], b"\x89PNG\r\n\x1a\n")
        img.close()

        # ---- pasted notes cite their own virtual page and section
        n = self.client.post("/api/ask", json={"question": "What does the Krebs cycle produce?"}).get_json()
        self.assertTrue(n["found"], n.get("message"))
        self.assertTrue(all(c["doc_id"] == notes_doc["id"] for c in n["citations"]))
        krebs = [c for c in n["citations"] if "krebs" in c["quote"].lower()]
        self.assertTrue(krebs)
        self.assertTrue(all(c["page"] == 2 for c in krebs), [(c["page"], c["quote"]) for c in krebs])
        nv = self.client.get(f"/api/documents/{notes_doc['id']}/pages/2").get_json()
        self.assertEqual(nv["kind"], "notes")
        self.assertTrue(any(b["type"] == "h2" for b in nv["blocks"]))

        # ---- demo-only questions are refused by default, even with the demo pack on the shelf
        for q in ("What is cross-entropy?", "What is dropout?", "Why does gradient descent need a learning rate?"):
            r = self.client.post("/api/ask", json={"question": q}).get_json()
            self.assertFalse(r["found"], f"demo content answered by default: {q}")
            self.assertEqual(r["citations"], [])

        # ---- explicit filter naming a source that no longer exists
        gone = self.client.post("/api/ask", json={"question": "Which planet is the largest?", "doc_ids": ["deleted_doc"]}).get_json()
        self.assertFalse(gone["found"])
        self.assertIn("no longer", gone["message"].lower())

        # ---- quiz generation defaults to user docs only (questions, options, title, sources)
        created = self.client.post("/api/quizzes", json={"mode": "mock", "counts": {"mcq": 5, "truefalse": 3, "short": 2}, "seed": 19})
        self.assertEqual(created.status_code, 201, created.get_data(as_text=True))
        quiz = created.get_json()
        self.assertGreaterEqual(len(quiz["questions"]), 6)
        self.assertEqual(set(quiz["doc_ids"]), user_ids)
        for q in quiz["questions"]:
            self.assertIn(q["source"]["doc_id"], user_ids, q["prompt"])
            self.assertNotIn("correct", q)
            self.assertNotIn("reference_answer", q)
        self.assertTrue(any("Jupiter" in q["prompt"] or "Jupiter" in str(q.get("options")) or "Solar System" in q["topic"] or "Planets" in q["topic"] or "Cell energy" in q["topic"] or "Glycolysis" in q["topic"] or "Krebs" in q["topic"] or "Oxidative" in q["topic"] for q in quiz["questions"]))
        blob = json.dumps(quiz, ensure_ascii=False).lower()
        for term in LEAK_TERMS:
            self.assertNotIn(term, blob, f"demo term leaked into default quiz: {term}")
        raw = self.user_lib.get_quiz(quiz["id"])
        self.assertTrue(all(q["citation"]["doc_id"] in user_ids for q in raw["questions"]))

        # ---- instant check, grading, weak-topic analytics and focus topics on user material
        mcq = next(q for q in raw["questions"] if q["type"] == "mcq")
        wrong = next(o["id"] for o in mcq["options"] if o["id"] != mcq["correct"])
        chk = self.client.post(f"/api/quizzes/{quiz['id']}/check", json={"question_id": mcq["id"], "answer": wrong}).get_json()
        self.assertEqual(chk["verdict"], "incorrect")
        self.assertEqual(chk["correct_answer"], mcq["correct"])
        self.assertIn(chk["citation"]["doc_id"], user_ids)

        weak_topic = raw["questions"][0]["topic"]
        answers = {}
        for q in raw["questions"]:
            is_weak = q["topic"] == weak_topic
            if q["type"] == "mcq":
                answers[q["id"]] = next(o["id"] for o in q["options"] if o["id"] != q["correct"]) if is_weak else q["correct"]
            elif q["type"] == "truefalse":
                answers[q["id"]] = ("false" if q["correct"] == "true" else "true") if is_weak else q["correct"]
            elif not is_weak:
                answers[q["id"]] = q["reference_answer"]
        graded = self.client.post(f"/api/quizzes/{quiz['id']}/grade", json={"answers": answers})
        self.assertEqual(graded.status_code, 200)
        res = graded.get_json()
        self.assertEqual(set(res["doc_ids"]), user_ids)
        self.assertIn(weak_topic, res["weak_topics"])
        self.assertEqual(res["focus_topics"][0], weak_topic)
        self.assertTrue(res["recommendations"])
        for t in res["topics"]:
            for src in t["sources"]:
                self.assertIn(src["doc_id"], user_ids)
        for it in res["review"]:
            self.assertIn(it["citation"]["doc_id"], user_ids)

        focus_topic = res["focus_topics"][0]
        fq = self.client.post("/api/quizzes", json={
            "mode": "practice", "topics": [focus_topic], "doc_ids": res["doc_ids"],
            "counts": {"mcq": 4, "truefalse": 2, "short": 1}, "seed": 5,
        })
        self.assertEqual(fq.status_code, 201, fq.get_data(as_text=True))
        fqj = fq.get_json()
        self.assertTrue(fqj["questions"])
        self.assertTrue(all(q["topic"] == focus_topic and q["source"]["doc_id"] in user_ids for q in fqj["questions"]))
        self.assertTrue(all(q["citation"]["doc_id"] in user_ids for q in self.user_lib.get_quiz(fqj["id"])["questions"]))

        # ---- sample attempt follows the default (user) scope too
        sample_resp = self.client.get("/api/sample-attempt")
        self.assertEqual(sample_resp.status_code, 200)
        sample = sample_resp.get_json()
        self.assertTrue(sample["is_sample"])
        self.assertEqual(set(sample["doc_ids"]), user_ids)
        self.assertTrue(all(it["citation"]["doc_id"] in user_ids for it in sample["review"]))

        # ---- explicit opt-in to a demo source still works
        d = self.client.post("/api/ask", json={"question": "What is regularization?", "doc_ids": ["demo_l04"]}).get_json()
        self.assertTrue(d["found"])
        self.assertTrue(all(c["doc_id"] == "demo_l04" for c in d["citations"]))
        dq = self.client.post("/api/quizzes", json={
            "mode": "practice", "doc_ids": ["demo_l04"], "counts": {"mcq": 3, "truefalse": 1, "short": 0}, "seed": 6,
        }).get_json()
        self.assertEqual(dq["doc_ids"], ["demo_l04"])
        self.assertTrue(dq["questions"])
        self.assertTrue(all(q["source"]["doc_id"] == "demo_l04" for q in dq["questions"]))
        self.assertNotIn("CS 230", dq["title"])
        stale_q = self.client.post("/api/quizzes", json={"mode": "practice", "doc_ids": ["gone_doc"]})
        self.assertEqual(stale_q.status_code, 400)
        self.assertIn("no longer", stale_q.get_json()["error"].lower())

        # ---- removing the demo pack leaves the learner's own material untouched
        rm = self.client.delete("/api/demo").get_json()
        self.assertEqual(len(rm["removed"]), 5)
        self.assertEqual({d["id"] for d in rm["overview"]["docs"]}, user_ids)
        self.assertFalse(rm["overview"]["has_demo"])
        self.assertEqual(rm["overview"]["default_scope"], "user")
        self.assertEqual(set(rm["overview"]["default_doc_ids"]), user_ids)
        self.assertEqual(self.client.delete("/api/demo").get_json()["removed"], [])
        still = self.client.post("/api/ask", json={"question": "Which planet is the largest in the Solar System?"}).get_json()
        self.assertTrue(still["found"])
        self.assertTrue(all(c["doc_id"] == pdf_doc["id"] for c in still["citations"]))

        # asking again for demo content after removal stays refused (nothing to quote)
        after_rm = self.client.post("/api/ask", json={"question": "What is dropout?"}).get_json()
        self.assertFalse(after_rm["found"])
        # and loading the demo pack back never displaces the user's default scope
        back = self.client.post("/api/demo/restore")
        self.assertEqual(len(back.get_json()["added"]), 5)
        self.assertEqual(set(back.get_json()["overview"]["default_doc_ids"]), user_ids)
        self.assertEqual(back.get_json()["overview"]["default_scope"], "user")


if __name__ == "__main__":
    unittest.main()
