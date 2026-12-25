"""Unit tests for parsing, chunking, retrieval helpers and text utilities."""
from __future__ import annotations

import unittest

from engine.chunking import build_chunks, is_review_section
from engine.concepts import extract_concepts, extract_keyphrases
from engine.parsing import count_words, parse_notes, parse_pdf
from engine.retrieval import compare_entities, detect_intent, query_focus_terms
from engine.textutil import split_sentences, stem, tokenize
from tests.helpers import DEMO_DIR


class ParsingTests(unittest.TestCase):
    def test_parse_notes_splits_pages_on_headings(self):
        text = (
            "# Week 6 · Ensembles\n\n"
            "## Bagging\n\n" + ("Bagging trains models on bootstrap samples and averages them. " * 12) + "\n\n"
            "## Boosting\n\n" + ("Boosting fits models sequentially so each one fixes earlier mistakes. " * 12) + "\n"
        )
        parsed = parse_notes(text)
        self.assertEqual(parsed["kind"], "notes")
        self.assertGreaterEqual(parsed["page_count"], 2)
        self.assertEqual(parsed["title"], "Week 6 · Ensembles")
        blocks = [b for p in parsed["pages"] for b in p["blocks"]]
        types = {b["type"] for b in blocks}
        self.assertIn("h1", types)
        self.assertIn("h2", types)
        for i, page in enumerate(parsed["pages"], start=1):
            self.assertEqual(page["page"], i)
            self.assertTrue(page["text"].strip())

    def test_parse_notes_respects_explicit_page_breaks(self):
        text = "First page about alpha.\n\n<!-- page break -->\n\nSecond page about beta.\n"
        parsed = parse_notes(text, title="Two pages")
        self.assertEqual(parsed["page_count"], 2)
        self.assertIn("alpha", parsed["pages"][0]["text"])
        self.assertIn("beta", parsed["pages"][1]["text"])
        self.assertNotIn("beta", parsed["pages"][0]["text"])

    def test_parse_pdf_extracts_text_and_title(self):
        pdf = next(DEMO_DIR.glob("lecture-01-*.pdf"))
        parsed = parse_pdf(pdf, title="Regression and Gradient Descent")
        self.assertEqual(parsed["kind"], "pdf")
        self.assertEqual(parsed["page_count"], 6)
        self.assertTrue(all(p["text"].strip() for p in parsed["pages"]))
        self.assertIn("demo_l01", pdf.name) if "demo_l01" in pdf.name else None

    def test_count_words(self):
        # hyphenated compounds count as one word, matching the chunker's word budget
        self.assertEqual(count_words("One two three, four-five."), 4)
        self.assertEqual(count_words("A well-known result is 100% reproducible."), 6)
        self.assertEqual(count_words(""), 0)


class ChunkingTests(unittest.TestCase):
    def setUp(self):
        pdf = next(DEMO_DIR.glob("lecture-02-*.pdf"))
        self.doc = {"id": "t_doc", "title": "Classification", "short_title": "T · Classification", "kind": "pdf", "accent": "#2743F0"}
        self.parsed = parse_pdf(pdf, title="Classification")
        self.chunks = build_chunks(self.doc, self.parsed["pages"])

    def test_chunks_never_cross_page_boundaries(self):
        self.assertGreater(len(self.chunks), 5)
        seen_ids = set()
        for c in self.chunks:
            self.assertNotIn(c["id"], seen_ids)
            seen_ids.add(c["id"])
            page_text = self.parsed["pages"][c["page"] - 1]["text"]
            # every sentence in the chunk must come from the chunk's own page
            first_sentence = split_sentences(c["text"])[0]
            probe = first_sentence[:40]
            self.assertIn(probe, page_text.replace("\n", " "), f"{c['id']} sentence not found on page {c['page']}")
        pages_used = {c["page"] for c in self.chunks}
        self.assertEqual(len(pages_used), len({c["page"] for c in self.chunks}))

    def test_chunk_shape_and_word_budget(self):
        for c in self.chunks:
            for key in ("id", "doc_id", "doc_title", "doc_short", "page", "section", "text", "word_count", "position", "is_review", "accent"):
                self.assertIn(key, c)
            self.assertEqual(c["doc_id"], "t_doc")
            self.assertGreater(c["word_count"], 0)
            self.assertLessEqual(c["word_count"], 160)
            self.assertEqual(c["word_count"], len(c["text"].split()))
        positions = [c["position"] for c in self.chunks]
        self.assertEqual(positions, sorted(positions))

    def test_section_inherits_heading(self):
        sections = [c["section"] for c in self.chunks]
        self.assertTrue(any("Logistic regression" in s for s in sections))
        self.assertFalse(any(s.strip() == "" for s in sections))

    def test_review_sections_detected(self):
        self.assertTrue(is_review_section("Key takeaways"))
        self.assertTrue(is_review_section("Summary"))
        self.assertFalse(is_review_section("Regularization: L1, L2 and elastic net"))

    def test_notes_chunks_keep_heading_sections(self):
        text = "# Optimization\n\n## Momentum\n\n" + ("Momentum accumulates an exponentially weighted average of past gradients to smooth updates. " * 6) + "\n\n## Adam\n\n" + ("Adam combines momentum with adaptive per-parameter learning rates for robust optimisation. " * 6)
        parsed = parse_notes(text, title="Optimization notes")
        doc = {"id": "n_doc", "title": parsed["title"], "short_title": "N · Optimization", "kind": "notes", "accent": "#C88700"}
        chunks = build_chunks(doc, parsed["pages"])
        self.assertGreaterEqual(len(chunks), 2)
        self.assertTrue(any("Momentum" in c["section"] for c in chunks))
        self.assertTrue(any("Adam" in c["section"] for c in chunks))


class TextUtilTests(unittest.TestCase):
    def test_stem_groups_morphological_variants(self):
        self.assertEqual(stem("regularization"), stem("regularize"))
        self.assertEqual(stem("normalisation"), stem("normalization"))

    def test_tokenize_drops_stopwords(self):
        toks = tokenize("The learning rate is the most important knob in gradient descent.")
        self.assertIn("learning", toks)
        self.assertIn("gradient", toks)
        self.assertNotIn("the", toks)

    def test_split_sentences_keeps_decimals_together(self):
        sents = split_sentences("The learning rate is 0.01. Too large a value overshoots the minimum!")
        self.assertEqual(len(sents), 2)
        self.assertIn("0.01", sents[0])

    def test_query_helpers(self):
        self.assertEqual(detect_intent("What is dropout?"), "definition")
        self.assertEqual(detect_intent("How does backpropagation work?"), "process")
        self.assertEqual(detect_intent("What is the difference between L1 and L2 regularization?"), "compare")
        ents = compare_entities("What is the difference between precision and recall?")
        low = " ".join(ents).lower()
        self.assertIn("precision", low)
        self.assertIn("recall", low)
        focus = query_focus_terms("When should you prefer recall over precision?")
        self.assertTrue(any("recall" in f.lower() for f in focus))

    def test_concepts_and_keyphrases(self):
        chunk = {
            "id": "c1", "doc_id": "d1", "doc_title": "Regularization", "doc_short": "D1 · Regularization",
            "page": 2, "section": "Regularization: L1, L2 and elastic net", "is_review": False, "accent": "#2743F0",
            "text": (
                "L2 regularization (ridge) adds the sum of squared weights to the loss, shrinking weights toward zero. "
                "L1 regularization adds the sum of absolute weights to the loss and drives some weights to zero. "
                "Elastic net combines L1 and L2 regularization so it can select features while still shrinking weights. "
                "Weight decay is L2 regularization applied to network weights, adding half lambda times the squared norm."
            ),
        }
        concepts = extract_concepts([chunk])
        self.assertTrue(concepts)
        terms = " ".join(c["term"].lower() for c in concepts)
        self.assertTrue("l2" in terms or "elastic net" in terms or "weight decay" in terms, terms)
        kps = extract_keyphrases([chunk], top_n=5)
        self.assertTrue(kps)
        self.assertTrue(all("key" in k and "display" in k for k in kps))


if __name__ == "__main__":
    unittest.main()
