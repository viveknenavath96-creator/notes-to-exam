"""End-to-end engine tests: cited QA, quiz generation, grading, analytics, library lifecycle."""
from __future__ import annotations

import json
import re
import unittest

from engine.library import COURSE_NAME, DEMO_MANIFEST, Library, LibraryError
from engine.textutil import normalize_ws
from tests.helpers import DEMO_DIR, cleanup, temp_data_dir

DEMO_LEAK_TERMS = [
    "cross-entropy", "softmax", "backpropagation", "dropout", "gradient descent",
    "logistic regression", "cs 230", "momentum", "learning rate",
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


def _page_text(lib: Library, doc_id: str, page: int) -> str:
    pages = json.loads((lib.pages_dir / f"{doc_id}.json").read_text(encoding="utf-8"))
    return normalize_ws(pages[page - 1]["text"])


def _answers_with_weak_topic(raw: dict, weak_topic: str) -> dict:
    """Answer everything correctly except questions on ``weak_topic``."""
    answers: dict = {}
    for q in raw["questions"]:
        is_weak = q["topic"] == weak_topic
        if q["type"] == "mcq":
            answers[q["id"]] = (next(o["id"] for o in q["options"] if o["id"] != q["correct"])
                                if is_weak else q["correct"])
        elif q["type"] == "truefalse":
            answers[q["id"]] = (("false" if q["correct"] == "true" else "true")
                                if is_weak else q["correct"])
        elif not is_weak:
            answers[q["id"]] = q["reference_answer"]
    return answers


def _quote_on_page(lib: Library, cite: dict) -> bool:
    quote = normalize_ws(cite.get("quote") or "").strip().rstrip(".")
    page = _page_text(lib, cite["doc_id"], cite["page"])
    if not quote:
        return False
    if quote in page:
        return True
    # tolerate a chunk sentence that was closed with a period or split slightly differently
    probe = re.sub(r"\s+", " ", quote[:70]).strip()
    return probe[:48] in page


class EngineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data_dir = temp_data_dir("nte_engine_")
        cls.lib = Library(data_dir=cls.data_dir, demo_dir=DEMO_DIR)
        # The demo pack is opt-in: this demo-focused suite loads it explicitly.
        cls.lib.restore_demo()

    @classmethod
    def tearDownClass(cls):
        cleanup(cls.data_dir)

    # ------------------------------------------------------------------ overview
    def test_overview_matches_demo_pack(self):
        ov = self.lib.overview()
        self.assertEqual(len(ov["docs"]), 5)
        self.assertTrue(ov["has_demo"])
        self.assertEqual(ov["demo_total"], 5)
        self.assertEqual(ov["stats"]["pages"], 26)
        self.assertEqual(ov["stats"]["passages"], 75)
        self.assertGreaterEqual(ov["stats"]["topics"], 15)
        self.assertGreater(ov["stats"]["vocab"], 2500)
        self.assertGreaterEqual(ov["stats"]["embedding_dim"], 24)
        self.assertGreaterEqual(len(ov["suggestions"]), 4)
        kinds = sorted(d["kind"] for d in ov["docs"])
        self.assertEqual(kinds, ["notes", "pdf", "pdf", "pdf", "pdf"])
        for d in ov["docs"]:
            self.assertGreater(d["page_count"], 0)
            self.assertGreater(d["chunk_count"], 0)
            self.assertTrue(d["topics"])

    # ------------------------------------------------------------------ grounded QA
    def test_definition_answers_are_grounded_and_cited(self):
        a = self.lib.ask("What is cross-entropy?")
        self.assertTrue(a["found"])
        self.assertIn("negative log-likelihood", a["lead"]["text"].lower())
        self.assertTrue(a["citations"])
        lead_cites = a["lead"]["citations"]
        self.assertTrue(lead_cites)
        for c in a["citations"]:
            self.assertTrue(c["quote"])
            self.assertEqual(c["doc_id"], c["doc_id"].lower())
            self.assertGreaterEqual(c["page"], 1)
            self.assertTrue(_quote_on_page(self.lib, c), f"quote not found on cited page: {c['chunk_id']}")
        self.assertEqual(a["confidence"]["label"], "Strong")
        self.assertEqual(a["intent"], "definition")

    def test_multiple_topics_answer_with_exact_page_quotes(self):
        questions = [
            "What is dropout?",
            "What is batch normalization?",
            "What is L2 regularization?",
            "What is the bias-variance tradeoff?",
            "What is Adam?",
            "What is softmax?",
            "What is momentum?",
            "What is a residual connection?",
        ]
        for q in questions:
            with self.subTest(question=q):
                a = self.lib.ask(q)
                self.assertTrue(a["found"], f"not found: {q}")
                self.assertTrue(a["lead"]["text"].strip())
                self.assertTrue(a["citations"], f"no citations for {q}")
                for c in a["citations"]:
                    self.assertTrue(_quote_on_page(self.lib, c), f"{q}: quote not on p.{c['page']} of {c['doc_id']}")

    def test_compare_and_preference_questions(self):
        a = self.lib.ask("What is the difference between precision and recall?")
        self.assertTrue(a["found"])
        lead = a["lead"]["text"].lower()
        self.assertIn("precision", lead)
        self.assertIn("recall", lead)
        self.assertIn("while", lead)

        b = self.lib.ask("When should you prefer recall over precision?")
        self.assertTrue(b["found"])
        self.assertTrue(b["lead"]["text"].lower().startswith("recall first when a missed positive"), b["lead"]["text"])
        # the lead sentence must be backed by a citation whose quote is on the cited page
        lead_cite = next(c for c in b["citations"] if c["n"] in b["lead"]["citations"])
        self.assertTrue(_quote_on_page(self.lib, lead_cite))

        c = self.lib.ask("When should you prefer precision over recall?")
        self.assertTrue(c["found"])
        lead2 = c["lead"]["text"].lower()
        self.assertIn("precision first", lead2, c["lead"]["text"])
        self.assertIn("false alarm", lead2, c["lead"]["text"])

    def test_out_of_domain_questions_are_refused(self):
        for q in ["Who won the 1998 FIFA World Cup?", "How do I bake a chocolate cake?", "Explain Python linked lists.", "What is the capital of France?"]:
            with self.subTest(question=q):
                a = self.lib.ask(q)
                self.assertFalse(a["found"], f"should refuse: {q}")
                self.assertIsNone(a["lead"])
                self.assertEqual(a["points"], [])
                self.assertEqual(a["citations"], [])
                self.assertEqual(a["confidence"]["label"], "None")
                plain = a["plain_text"].lower()
                self.assertTrue("couldn't find" in plain or "isn't covered" in plain, plain)
                self.assertIn("won't guess", plain)
                self.assertTrue(a["suggestions"])

    def test_source_filter_restricts_citations(self):
        a = self.lib.ask("What is regularization?", doc_ids=["demo_l04"])
        self.assertTrue(a["found"])
        self.assertTrue(a["citations"])
        self.assertTrue(all(c["doc_id"] == "demo_l04" for c in a["citations"]))
        b = self.lib.ask("Who won the 1998 FIFA World Cup?", doc_ids=["demo_l04"])
        self.assertFalse(b["found"])

    def test_page_view_highlights_match_exact_page(self):
        a = self.lib.ask("What is cross-entropy?")
        cite = next(c for c in a["citations"] if c["n"] == a["lead"]["citations"][0])
        view = self.lib.page_view(cite["doc_id"], cite["page"], quotes=cite.get("quotes") or [cite["quote"]])
        self.assertEqual(view["kind"], "pdf")
        self.assertEqual(view["page"], cite["page"])
        self.assertTrue(view["image_url"].startswith("/api/documents/"))
        self.assertTrue(view["highlights"])
        top = view["highlights"][0]
        self.assertTrue(top["matched"], "lead quote should be located on the cited PDF page")
        self.assertTrue(top["rects"])
        for r in top["rects"]:
            for k in ("x", "y", "w", "h"):
                self.assertGreaterEqual(r[k], 0.0)
                self.assertLessEqual(r[k], 1.0001)
            self.assertGreater(r["w"], 0)
            self.assertGreater(r["h"], 0)

    def test_page_view_notes_returns_blocks(self):
        view = self.lib.page_view("demo_s05", 1)
        self.assertEqual(view["kind"], "notes")
        self.assertTrue(view["blocks"])
        self.assertTrue(all("type" in b and "text" in b for b in view["blocks"]))

    def test_page_view_errors(self):
        with self.assertRaises(LibraryError):
            self.lib.page_view("demo_l01", 999)
        with self.assertRaises(LibraryError):
            self.lib.page_view("does_not_exist", 1)

    # ------------------------------------------------------------------ quiz generation
    def test_mock_quiz_schema_and_hidden_answers(self):
        raw = self.lib.generate_quiz({"mode": "mock", "counts": {"mcq": 4, "truefalse": 2, "short": 2}, "seed": 11})
        quiz = self.lib.quiz_public(raw)
        self.assertEqual(quiz["mode"], "mock")
        self.assertEqual(len(quiz["questions"]), 8)
        types = [q["type"] for q in quiz["questions"]]
        self.assertEqual(types.count("mcq"), 4)
        self.assertEqual(types.count("truefalse"), 2)
        self.assertEqual(types.count("short"), 2)
        self.assertGreaterEqual(quiz["suggested_minutes"], 1)
        for q in quiz["questions"]:
            for key in ("id", "type", "type_label", "topic", "prompt", "options", "points", "source"):
                self.assertIn(key, q)
            # answers must never leak through the public payload
            for secret in ("correct", "correct_text", "reference_answer", "key_points", "explanation", "citation"):
                self.assertNotIn(secret, q)
            if q["type"] == "mcq":
                self.assertEqual(len(q["options"]), 4)
                self.assertEqual([o["id"] for o in q["options"]], ["A", "B", "C", "D"])
            elif q["type"] == "truefalse":
                self.assertEqual([o["id"] for o in q["options"]], ["true", "false"])
            else:
                self.assertEqual(q["options"], [])
                self.assertGreaterEqual(q["points"], 2)
                self.assertIn("source", q)

    def test_topic_filtered_quiz_only_uses_that_topic(self):
        ov = self.lib.overview()
        topic = next(t["name"] for t in ov["topics"] if t["passages"] >= 2)
        raw = self.lib.generate_quiz({"mode": "practice", "topics": [topic], "counts": {"mcq": 3, "truefalse": 1, "short": 1}, "seed": 3})
        self.assertGreaterEqual(len(raw["questions"]), 1)
        self.assertTrue(all(q["topic"] == topic for q in raw["questions"]), [q["topic"] for q in raw["questions"]])

    def test_quiz_requires_sources(self):
        empty_dir = temp_data_dir("nte_empty_")
        try:
            empty = Library(data_dir=empty_dir, demo_dir=empty_dir / "no_demo")
            ov = empty.overview()
            self.assertEqual(ov["docs"], [])
            self.assertFalse(ov["has_demo"])
            self.assertIsNone(empty.sample_attempt())
            with self.assertRaises(LibraryError):
                empty.generate_quiz({"mode": "mock"})
            self.assertFalse(empty.ask("What is dropout?")["found"])
        finally:
            cleanup(empty_dir)

    # ------------------------------------------------------------------ check + grade
    def test_check_answer_instant_feedback(self):
        raw = self.lib.generate_quiz({"mode": "practice", "counts": {"mcq": 3, "truefalse": 2, "short": 2}, "seed": 21})
        mcq = next(q for q in raw["questions"] if q["type"] == "mcq")
        wrong = next(o["id"] for o in mcq["options"] if o["id"] != mcq["correct"])
        ok = self.lib.check_answer(raw["id"], mcq["id"], mcq["correct"])
        self.assertEqual(ok["verdict"], "correct")
        self.assertTrue(ok["is_correct"])
        self.assertEqual(ok["earned"], 1.0)
        bad = self.lib.check_answer(raw["id"], mcq["id"], wrong)
        self.assertEqual(bad["verdict"], "incorrect")
        self.assertFalse(bad["is_correct"])
        self.assertEqual(bad["earned"], 0.0)
        self.assertEqual(bad["correct_answer"], mcq["correct"])

        tf = next(q for q in raw["questions"] if q["type"] == "truefalse")
        wrong_tf = "false" if tf["correct"] == "true" else "true"
        r = self.lib.check_answer(raw["id"], tf["id"], wrong_tf)
        self.assertEqual(r["verdict"], "incorrect")
        self.assertEqual(r["correct_answer"], tf["correct"])

        short = next(q for q in raw["questions"] if q["type"] == "short")
        blank = self.lib.check_answer(raw["id"], short["id"], "")
        self.assertEqual(blank["verdict"], "unanswered")
        self.assertEqual(blank["earned"], 0.0)
        good = self.lib.check_answer(raw["id"], short["id"], short["reference_answer"])
        self.assertEqual(good["verdict"], "correct")
        self.assertEqual(good["earned"], short["points"])
        self.assertTrue(good["key_points"])
        self.assertTrue(all(kp["covered"] for kp in good["key_points"]))
        nonsense = self.lib.check_answer(raw["id"], short["id"], "banana purple elephant")
        self.assertEqual(nonsense["verdict"], "incorrect")
        self.assertEqual(nonsense["earned"], 0.0)
        self.assertIsNone(self.lib.check_answer(raw["id"], "missing_qid", "A"))

    def test_short_answer_earned_in_quarter_points(self):
        raw = self.lib.generate_quiz({"mode": "practice", "counts": {"mcq": 0, "truefalse": 0, "short": 3}, "seed": 8})
        for q in raw["questions"]:
            words = q["reference_answer"].split()
            for frac in (0.2, 0.45, 0.6, 0.8):
                ans = " ".join(words[: max(3, int(len(words) * frac))])
                r = self.lib.check_answer(raw["id"], q["id"], ans)
                self.assertEqual(round(r["earned"] * 4), r["earned"] * 4, f"not quarter point: {r['earned']}")
                self.assertGreaterEqual(r["earned"], 0)
                self.assertLessEqual(r["earned"], q["points"])

    def _answers(self, raw, mode="all_correct", weak_topic=None):
        answers = {}
        for q in raw["questions"]:
            is_weak = weak_topic is not None and q["topic"] == weak_topic
            t = q["type"]
            if t == "mcq":
                if mode == "blank":
                    continue
                if mode == "all_correct":
                    answers[q["id"]] = q["correct"]
                elif is_weak:
                    answers[q["id"]] = next(o["id"] for o in q["options"] if o["id"] != q["correct"])
                else:
                    answers[q["id"]] = q["correct"]
            elif t == "truefalse":
                if mode == "blank":
                    continue
                if mode == "all_correct":
                    answers[q["id"]] = q["correct"]
                elif is_weak:
                    answers[q["id"]] = "false" if q["correct"] == "true" else "true"
                else:
                    answers[q["id"]] = q["correct"]
            else:
                if mode == "blank":
                    continue
                if mode == "all_correct":
                    answers[q["id"]] = q["reference_answer"]
                elif is_weak:
                    continue
                else:
                    answers[q["id"]] = q["reference_answer"]
        return answers

    def test_perfect_attempt_grades_a(self):
        raw = self.lib.generate_quiz({"mode": "mock", "counts": {"mcq": 4, "truefalse": 2, "short": 2}, "seed": 31})
        res = self.lib.grade_quiz(raw["id"], self._answers(raw, "all_correct"))
        self.assertEqual(res["percent"], 100.0)
        self.assertEqual(res["grade"], "A")
        self.assertEqual(res["correct_count"], 8)
        self.assertEqual(res["incorrect_count"], 0)
        self.assertEqual(res["unanswered_count"], 0)
        self.assertEqual(res["weak_topics"], [])
        self.assertTrue(res["recommendations"])
        self.assertEqual(res["recommendations"][0]["status"], "strong")
        self.assertTrue(all(t["status"] == "strong" for t in res["topics"]))

    def test_blank_attempt_grades_f(self):
        raw = self.lib.generate_quiz({"mode": "mock", "counts": {"mcq": 5, "truefalse": 3, "short": 2}, "seed": 31})
        res = self.lib.grade_quiz(raw["id"], {})
        self.assertEqual(res["percent"], 0.0)
        self.assertEqual(res["grade"], "F")
        self.assertEqual(res["unanswered_count"], 10)
        self.assertEqual(res["answered_count"], 0)
        self.assertTrue(all(it["verdict"] == "unanswered" for it in res["review"]))
        self.assertTrue(all(it["earned"] == 0 for it in res["review"]))
        self.assertTrue(res["weak_topics"])
        self.assertTrue(all(t["status"] == "weak" for t in res["topics"]))

    def test_weak_topic_analytics_and_focus_recommendation(self):
        raw = self.lib.generate_quiz({"mode": "mock", "counts": {"mcq": 5, "truefalse": 3, "short": 2}, "seed": 44})
        weak_topic = raw["questions"][0]["topic"]
        res = self.lib.grade_quiz(raw["id"], self._answers(raw, "weak", weak_topic=weak_topic))
        self.assertIn(weak_topic, res["weak_topics"])
        weak = next(t for t in res["topics"] if t["topic"] == weak_topic)
        self.assertEqual(weak["mastery"], 0.0)
        self.assertEqual(weak["status"], "weak")
        self.assertTrue(weak["sources"])
        self.assertEqual(res["focus_topics"][0], weak_topic)
        rec = next(r for r in res["recommendations"] if r["topic"] == weak_topic)
        self.assertEqual(rec["status"], "weak")
        self.assertIn(rec["sources"][0]["doc_short"], rec["message"])
        # thresholds must agree with the mastery values
        for t in res["topics"]:
            expected = "strong" if t["mastery"] >= 85 else ("developing" if t["mastery"] >= 70 else "weak")
            self.assertEqual(t["status"], expected, t)
            self.assertAlmostEqual(t["mastery"], round(100.0 * t["earned"] / t["possible"], 1), places=1)
        # by-type breakdown adds up to the total earned
        self.assertAlmostEqual(sum(b["earned"] for b in res["by_type"]), res["earned_points"], places=2)
        self.assertAlmostEqual(sum(t["earned"] for t in res["topics"]), res["earned_points"], places=2)
        self.assertEqual(len(res["review"]), 10)
        for it in res["review"]:
            self.assertIn("citation", it)
            self.assertTrue(it["citation"].get("doc_id"))
            self.assertIn(it["verdict"], {"correct", "partial", "incorrect", "unanswered"})

    def test_grade_unknown_quiz_and_check_missing(self):
        self.assertIsNone(self.lib.grade_quiz("nope", {}))
        self.assertIsNone(self.lib.check_answer("nope", "q", "A"))
        self.assertIsNone(self.lib.get_quiz("nope"))

    def test_sample_attempt_is_labelled_and_consistent(self):
        sample = self.lib.sample_attempt()
        self.assertIsNotNone(sample)
        self.assertTrue(sample["is_sample"])
        self.assertEqual(sample["question_count"], 10)
        self.assertGreater(sample["weak_topics"], [])
        self.assertTrue(0 <= sample["percent"] <= 100)
        self.assertEqual(sum(1 for it in sample["review"] if it["verdict"] == "unanswered"), sample["unanswered_count"])

    # ------------------------------------------------------------------ library lifecycle
    def test_library_add_paste_delete_restore(self):
        before = self.lib.overview()
        n_before = len(before["docs"])
        notes = (
            "# Week 6 · Ensembles\n\n"
            + ("An ensemble combines several models to get better generalisation than any single member. " * 2)
            + "\n\n## Bagging\n\n"
            + ("Bagging trains the same model on bootstrap resamples of the training data and averages predictions, which mainly reduces variance. " * 4)
            + "\n\n## Boosting\n\n"
            + ("Boosting fits models sequentially, each one focusing on the examples the previous ones got wrong, which mainly reduces bias. " * 4)
        )
        doc = self.lib.add_notes(notes, title="Week 6 · Ensembles")
        try:
            mid = self.lib.overview()
            self.assertEqual(len(mid["docs"]), n_before + 1)
            self.assertFalse(doc["is_demo"])
            new_doc = next(d for d in mid["docs"] if d["id"] == doc["id"])
            self.assertEqual(new_doc["kind"], "notes")
            # each ## section becomes its own virtual page, so citations stay precise
            self.assertEqual(new_doc["page_count"], 3)
            self.assertGreater(new_doc["chunk_count"], 0)

            ans = self.lib.ask("What does bagging mainly reduce?", doc_ids=[doc["id"]])
            self.assertTrue(ans["found"])
            self.assertIn("variance", ans["lead"]["text"].lower())
            self.assertTrue(all(c["doc_id"] == doc["id"] for c in ans["citations"]))
            bag_cite = next(c for c in ans["citations"] if "bagging" in c["quote"].lower())
            self.assertEqual(bag_cite["page"], 2)
            self.assertIn("Bagging", bag_cite["section"])
            view = self.lib.page_view(doc["id"], 2, quotes=[ans["lead"]["text"]])
            self.assertEqual(view["kind"], "notes")
            self.assertTrue(any(b["type"] == "h2" for b in view["blocks"]))
            joined = " ".join(b["text"] for b in view["blocks"])
            self.assertIn("bootstrap resamples", joined)

            self.assertTrue(self.lib.delete_document(doc["id"]))
            self.assertFalse(self.lib.delete_document(doc["id"]))
            after = self.lib.overview()
            self.assertEqual(len(after["docs"]), n_before)
            self.assertFalse(self.lib.ask("What does bagging mainly reduce?", doc_ids=[doc["id"]])["found"])
        finally:
            if any(d["id"] == doc["id"] for d in self.lib.overview()["docs"]):
                self.lib.delete_document(doc["id"])

        # delete a demo source, then restore the pack
        try:
            if any(d["id"] == "demo_s05" for d in self.lib.docs):
                self.assertTrue(self.lib.delete_document("demo_s05"))
                self.assertFalse(any(d["id"] == "demo_s05" for d in self.lib.overview()["docs"]))
                added = self.lib.restore_demo()
                self.assertTrue(any(d["id"] == "demo_s05" for d in added))
                self.assertTrue(any(d["id"] == "demo_s05" for d in self.lib.overview()["docs"]))
                self.assertEqual(self.lib.restore_demo(), [])
        finally:
            if not any(d["id"] == "demo_s05" for d in self.lib.overview()["docs"]):
                self.lib.restore_demo()

    def test_pasted_notes_validation(self):
        with self.assertRaises(LibraryError):
            self.lib.add_notes("   ", title="Empty")

    def test_upload_pdf_ingest(self):
        pdf = next(DEMO_DIR.glob("lecture-03-*.pdf"))
        before = len(self.lib.overview()["docs"])
        doc = self.lib.add_pdf(pdf, "my-uploaded-lecture.pdf", title="Uploaded Neural Nets")
        try:
            self.assertFalse(doc["is_demo"])
            self.assertEqual(doc["kind"], "pdf")
            self.assertEqual(doc["page_count"], 6)
            self.assertEqual(len(self.lib.overview()["docs"]), before + 1)
            ans = self.lib.ask("What is a residual connection?", doc_ids=[doc["id"]])
            self.assertTrue(ans["found"])
            self.assertTrue(all(c["doc_id"] == doc["id"] for c in ans["citations"]))
            view = self.lib.page_view(doc["id"], 1)
            self.assertEqual(view["kind"], "pdf")
        finally:
            self.lib.delete_document(doc["id"])
        self.assertEqual(len(self.lib.overview()["docs"]), before)


class DefaultScopeTests(unittest.TestCase):
    """The learner's own material is the only default source; the demo pack is opt-in."""

    def test_fresh_library_starts_empty_and_demo_is_opt_in(self):
        data_dir = temp_data_dir("nte_fresh_")
        try:
            lib = Library(data_dir=data_dir, demo_dir=DEMO_DIR)
            ov = lib.overview()
            self.assertEqual(ov["docs"], [])
            self.assertEqual(ov["default_scope"], "empty")
            self.assertEqual(ov["default_doc_ids"], [])
            self.assertFalse(ov["has_demo"])
            self.assertFalse(ov["has_user_docs"])
            self.assertEqual(ov["demo_available"], 5)
            self.assertEqual(ov["stats"]["pages"], 0)
            self.assertEqual(ov["stats"]["passages"], 0)
            self.assertEqual(ov["suggestions"], [])
            self.assertIsNone(lib.sample_attempt())
            with self.assertRaises(LibraryError):
                lib.generate_quiz({"mode": "mock"})
            nf = lib.ask("What is dropout?")
            self.assertFalse(nf["found"])
            self.assertIn("library is empty", nf["message"].lower())
            self.assertEqual(nf["citations"], [])

            # reopening the same data dir stays empty: no silent demo seeding
            again = Library(data_dir=data_dir, demo_dir=DEMO_DIR)
            self.assertEqual(again.overview()["docs"], [])
            self.assertEqual(again.index.n_chunks, 0)
            self.assertTrue(again.library_file.exists())

            # explicit opt-in loads the demo pack and becomes the scope while the shelf has nothing else
            added = again.restore_demo()
            self.assertEqual(sorted(d["id"] for d in added), sorted(i["doc_id"] for i in DEMO_MANIFEST))
            ov2 = again.overview()
            self.assertTrue(ov2["has_demo"])
            self.assertEqual(ov2["default_scope"], "demo")
            self.assertEqual(ov2["course"], COURSE_NAME)
            self.assertEqual(len(ov2["default_doc_ids"]), 5)
            self.assertEqual(ov2["default_stats"]["pages"], 26)
            self.assertEqual(ov2["default_stats"]["passages"], 75)
            ans = again.ask("What is cross-entropy?")
            self.assertTrue(ans["found"])
            self.assertEqual(ans["meta"]["searched"], 75)

            # the opt-in persists across restarts
            reopened = Library(data_dir=data_dir, demo_dir=DEMO_DIR)
            self.assertEqual(reopened.overview()["default_scope"], "demo")
            self.assertEqual(len(reopened.docs), 5)

            # removing the demo pack empties the shelf again and stays empty after restart
            removed = reopened.remove_demo()
            self.assertEqual(sorted(removed), sorted(i["doc_id"] for i in DEMO_MANIFEST))
            self.assertEqual(reopened.remove_demo(), [])
            after = reopened.overview()
            self.assertEqual(after["docs"], [])
            self.assertEqual(after["default_scope"], "empty")
            self.assertEqual(after["demo_available"], 5)
            self.assertEqual(after["stats"]["passages"], 0)
            self.assertEqual(Library(data_dir=data_dir, demo_dir=DEMO_DIR).overview()["docs"], [])
        finally:
            cleanup(data_dir)

    def test_legacy_autoseeded_demo_library_is_migrated_out(self):
        data_dir = temp_data_dir("nte_legacy_")
        try:
            lib = Library(data_dir=data_dir, demo_dir=DEMO_DIR)
            lib.restore_demo()
            payload = json.loads(lib.library_file.read_text(encoding="utf-8"))
            payload.pop("demo_opted_in", None)  # simulate a library.json written by the old auto-seed build
            lib.library_file.write_text(json.dumps(payload), encoding="utf-8")
            migrated = Library(data_dir=data_dir, demo_dir=DEMO_DIR)
            ov = migrated.overview()
            self.assertEqual(ov["docs"], [])
            self.assertFalse(ov["has_demo"])
            self.assertEqual(migrated.index.n_chunks, 0)
            self.assertFalse((migrated.chunks_dir / "demo_l01.json").exists())
            self.assertFalse((migrated.files_dir / "demo_l01.pdf").exists())
            # the demo can still be explicitly loaded again afterwards
            self.assertEqual(len(migrated.restore_demo()), 5)
            self.assertTrue(migrated.overview()["has_demo"])
        finally:
            cleanup(data_dir)

    def test_user_sources_only_drive_default_ask_and_quiz(self):
        data_dir = temp_data_dir("nte_userfirst_")
        try:
            lib = Library(data_dir=data_dir, demo_dir=DEMO_DIR)
            lib.restore_demo()  # optional demo pack sitting on the shelf
            notes = lib.add_notes(CELL_NOTES, title="Week 3 · Cell energy")
            ov = lib.overview()
            self.assertEqual(ov["default_scope"], "user")
            self.assertEqual(ov["default_doc_ids"], [notes["id"]])
            self.assertEqual(ov["course"], "Your sources")
            self.assertEqual(len(ov["docs"]), 6)
            self.assertTrue(ov["has_demo"])
            self.assertTrue(ov["has_user_docs"])
            self.assertEqual(ov["default_stats"]["documents"], 1)
            self.assertEqual(ov["default_stats"]["pages"], notes["page_count"])
            self.assertEqual(ov["default_stats"]["passages"], notes["chunk_count"])
            joined_sugg = " ".join(ov["suggestions"]).lower()
            self.assertTrue(ov["suggestions"])
            for term in DEMO_LEAK_TERMS:
                self.assertNotIn(term, joined_sugg, f"demo-flavoured suggestion: {ov['suggestions']}")

            # default ask answers only from the learner's notes, with exact page quotes
            a = lib.ask("What does glycolysis yield?")
            self.assertTrue(a["found"], a.get("message"))
            self.assertTrue(a["citations"])
            self.assertTrue(all(c["doc_id"] == notes["id"] for c in a["citations"]))
            for c in a["citations"]:
                self.assertTrue(_quote_on_page(lib, c), c["quote"])
            self.assertEqual(a["meta"]["searched"], notes["chunk_count"])
            gly_cite = next(c for c in a["citations"] if "glycolysis" in c["quote"].lower())
            self.assertEqual(gly_cite["page"], 1)
            view = lib.page_view(gly_cite["doc_id"], gly_cite["page"], quotes=[gly_cite["quote"]])
            self.assertEqual(view["kind"], "notes")
            self.assertTrue(view["blocks"])
            krebs = lib.ask("What does the Krebs cycle release?")
            self.assertTrue(krebs["found"])
            self.assertTrue(all(c["doc_id"] == notes["id"] for c in krebs["citations"]))
            self.assertTrue(any(c["page"] == 2 for c in krebs["citations"]))

            # demo-only concepts are refused by default even though the demo pack is on the shelf
            for q in ("What is cross-entropy?", "What is dropout?", "Why does gradient descent need a learning rate?"):
                r = lib.ask(q)
                self.assertFalse(r["found"], f"default scope leaked demo content for: {q}")
                self.assertEqual(r["citations"], [])
                self.assertEqual(r["points"], [])

            # a quiz without doc_ids uses only the notes: no demo citations, options, or title
            raw = lib.generate_quiz({"mode": "mock", "counts": {"mcq": 4, "truefalse": 2, "short": 2}, "seed": 12})
            self.assertEqual(raw["doc_ids"], [notes["id"]])
            self.assertGreaterEqual(len(raw["questions"]), 6)
            for q in raw["questions"]:
                self.assertEqual(q["citation"]["doc_id"], notes["id"], q["prompt"])
                self.assertIn(q["topic"], notes["topics"])
            blob = json.dumps(raw, ensure_ascii=False).lower()
            for term in DEMO_LEAK_TERMS:
                self.assertNotIn(term, blob, f"demo term leaked into default quiz: {term}")
            self.assertNotIn("CS 230", raw["title"])
            self.assertEqual(len(raw["source_docs"]), 1)
            self.assertIn("Cell energy", raw["source_docs"][0])

            # grading + weak-topic analytics + focus topics work on the learner's own material
            weak_topic = raw["questions"][0]["topic"]
            answers = _answers_with_weak_topic(raw, weak_topic)
            result = lib.grade_quiz(raw["id"], answers)
            self.assertIn(weak_topic, result["weak_topics"])
            self.assertEqual(result["doc_ids"], [notes["id"]])
            self.assertTrue(all(s["doc_id"] == notes["id"] for t in result["topics"] for s in t["sources"]))
            self.assertTrue(all(it["citation"]["doc_id"] == notes["id"] for it in result["review"]))
            self.assertEqual(result["focus_topics"][0], weak_topic)
            focus = lib.generate_quiz({
                "mode": "practice", "topics": result["focus_topics"][:1], "doc_ids": result["doc_ids"],
                "counts": {"mcq": 3, "truefalse": 1, "short": 1}, "seed": 4,
            })
            self.assertTrue(focus["questions"])
            self.assertTrue(all(q["citation"]["doc_id"] == notes["id"] for q in focus["questions"]))
            self.assertTrue(all(q["topic"] == result["focus_topics"][0] for q in focus["questions"]))

            # the sample attempt (no doc_ids) also stays inside the default scope
            sample = lib.sample_attempt()
            self.assertIsNotNone(sample)
            self.assertEqual(sample["doc_ids"], [notes["id"]])
            self.assertTrue(all(it["citation"]["doc_id"] == notes["id"] for it in sample["review"]))

            # explicit doc_ids can still opt into a demo source, or mix it with own notes
            d = lib.ask("What is regularization?", doc_ids=["demo_l04"])
            self.assertTrue(d["found"])
            self.assertTrue(all(c["doc_id"] == "demo_l04" for c in d["citations"]))
            mix = lib.ask("What does glycolysis yield?", doc_ids=[notes["id"], "demo_l04"])
            self.assertTrue(mix["found"])
            self.assertTrue(all(c["doc_id"] in {notes["id"], "demo_l04"} for c in mix["citations"]))
            demo_quiz = lib.generate_quiz({"mode": "practice", "doc_ids": ["demo_l04"], "counts": {"mcq": 2, "truefalse": 1, "short": 0}, "seed": 2})
            self.assertEqual(demo_quiz["doc_ids"], ["demo_l04"])
            self.assertTrue(demo_quiz["questions"])
            self.assertTrue(all(q["citation"]["doc_id"] == "demo_l04" for q in demo_quiz["questions"]))
            self.assertNotIn("CS 230", demo_quiz["title"])

            # deleting the learner's note flips the default scope back to the remaining (demo) shelf
            self.assertTrue(lib.delete_document(notes["id"]))
            self.assertEqual(lib.overview()["default_scope"], "demo")
        finally:
            cleanup(data_dir)


if __name__ == "__main__":
    unittest.main()
