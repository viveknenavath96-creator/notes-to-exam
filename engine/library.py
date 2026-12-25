"""Persistent library: demo pack, uploads, pasted notes, index lifecycle, page rendering, quizzes."""
from __future__ import annotations

import json
import os
import re
import shutil
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import joblib
import pandas as pd

from .chunking import build_chunks, is_review_section
from .concepts import extract_concepts, extract_keyphrases
from .grading import grade_quiz
from .parsing import count_words, parse_notes, parse_pdf
from .qa import GroundedQA
from .quizgen import generate_quiz, public_question
from .retrieval import HybridIndex, query_focus_terms
from .textutil import make_short_title, normalize_key, normalize_ws, sha1, stem, truncate_words

ACCENTS = ["#2743F0", "#F25C33", "#0E8F6E", "#6B3FE0", "#C88700", "#D6336C", "#0B7FA8", "#7A4B2A"]

DEMO_MANIFEST = [
    {
        "doc_id": "demo_l01", "file": "lecture-01-regression-and-gradient-descent.pdf",
        "title": "Regression and Gradient Descent", "short_title": "L01 · Regression & gradient descent",
        "accent": "#2743F0", "kind": "pdf",
    },
    {
        "doc_id": "demo_l02", "file": "lecture-02-classification-and-logistic-regression.pdf",
        "title": "Classification and Logistic Regression", "short_title": "L02 · Classification & logistic regression",
        "accent": "#F25C33", "kind": "pdf",
    },
    {
        "doc_id": "demo_l03", "file": "lecture-03-neural-networks-and-backpropagation.pdf",
        "title": "Neural Networks and Backpropagation", "short_title": "L03 · Neural nets & backprop",
        "accent": "#0E8F6E", "kind": "pdf",
    },
    {
        "doc_id": "demo_l04", "file": "lecture-04-generalization-and-regularization.pdf",
        "title": "Generalization and Regularization", "short_title": "L04 · Generalization & regularization",
        "accent": "#6B3FE0", "kind": "pdf",
    },
    {
        "doc_id": "demo_s05", "file": "section-05-optimization-study-notes.md",
        "title": "Section 5 · Optimization & Regularization Study Notes", "short_title": "S05 · Optimization study notes",
        "accent": "#C88700", "kind": "notes",
    },
]

COURSE_NAME = "CS 230 · Machine Learning Foundations"

STATIC_SUGGESTIONS = [
    "What is the difference between L1 and L2 regularization?",
    "Why does gradient descent need a learning rate?",
    "How does backpropagation use the chain rule?",
    "When should you prefer recall over precision?",
]


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _slug(text: str, max_len: int = 28) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")
    return (s[:max_len].strip("-") or "doc")


class LibraryError(Exception):
    pass


class Library:
    def __init__(self, data_dir: str | Path | None = None, demo_dir: str | Path | None = None):
        root = Path(__file__).resolve().parent.parent
        self.root = root
        self.data_dir = Path(data_dir or os.environ.get("NTE_DATA_DIR") or (root / "data"))
        self.demo_dir = Path(demo_dir or (root / "demo_pack"))
        self.files_dir = self.data_dir / "files"
        self.pages_dir = self.data_dir / "pages"
        self.chunks_dir = self.data_dir / "chunks"
        self.cache_dir = self.data_dir / "cache"
        self.quizzes_dir = self.data_dir / "quizzes"
        for d in (self.data_dir, self.files_dir, self.pages_dir, self.chunks_dir, self.cache_dir, self.quizzes_dir):
            d.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.library_file = self.data_dir / "library.json"
        self.index_file = self.data_dir / "index.joblib"
        self.index_meta_file = self.data_dir / "index_meta.json"
        self.docs: list[dict[str, Any]] = []
        self.index: HybridIndex = HybridIndex()
        self._qa: GroundedQA | None = None
        self._suggestion_cache: dict[str, Any] = {}
        self._demo_opted_in: bool = False
        self._load_library()

    # ------------------------------------------------------------------ loading
    def _load_library(self) -> None:
        """Load the shelf from disk.

        A fresh library starts EMPTY: the learner's own uploads and pasted notes are the
        only default source for questions and exams. The bundled demo pack is strictly
        opt-in (``restore_demo`` / the Library tab button) and is never seated silently.
        """
        fresh = not self.library_file.exists()
        payload: dict[str, Any] = {}
        if not fresh:
            try:
                payload = json.loads(self.library_file.read_text(encoding="utf-8"))
                self.docs = [d for d in payload.get("docs", []) if self._doc_files_exist(d)]
            except Exception:
                self.docs = []
        self._demo_opted_in = bool(payload.get("demo_opted_in"))
        # Older builds auto-seeded the demo pack into every fresh library. Treat those
        # legacy auto-seeded demo documents as not opted in and drop them cleanly.
        if self.docs and not self._demo_opted_in and any(d.get("is_demo") for d in self.docs):
            for d in [x for x in self.docs if x.get("is_demo")]:
                self._remove_doc_files(d)
            self.docs = [d for d in self.docs if not d.get("is_demo")]
            self._save_library()
        elif fresh:
            self._save_library()
        self._load_or_rebuild_index()

    def _doc_files_exist(self, doc: dict[str, Any]) -> bool:
        return (self.pages_dir / f"{doc['id']}.json").exists() and (self.chunks_dir / f"{doc['id']}.json").exists() and (self.files_dir / f"{doc['id']}.{doc['ext']}").exists()

    def _remove_doc_files(self, doc: dict[str, Any]) -> None:
        doc_id = doc["id"]
        for f in (self.files_dir / f"{doc_id}.{doc.get('ext', 'pdf')}", self.pages_dir / f"{doc_id}.json", self.chunks_dir / f"{doc_id}.json"):
            try:
                f.unlink(missing_ok=True)
            except Exception:
                pass
        for old in self.cache_dir.glob(f"{doc_id}_p*.png"):
            try:
                old.unlink()
            except Exception:
                pass

    # ------------------------------------------------------------------ demo pack (opt-in)
    def restore_demo(self) -> list[dict[str, Any]]:
        """Explicit opt-in: load the bundled CS 230 demo pack onto the shelf."""
        with self.lock:
            before = {d["id"] for d in self.docs}
            added: list[dict[str, Any]] = []
            for item in DEMO_MANIFEST:
                if item["doc_id"] in before:
                    continue
                src = self.demo_dir / item["file"]
                if not src.exists():
                    continue
                try:
                    if item["kind"] == "pdf":
                        doc = self._ingest_pdf(src, item["file"], title=item["title"], is_demo=True,
                                               doc_id=item["doc_id"], short_title=item["short_title"],
                                               accent=item["accent"], rebuild=False)
                    else:
                        doc = self._ingest_notes(src.read_text(encoding="utf-8"), item["file"], title=item["title"],
                                                 is_demo=True, doc_id=item["doc_id"], short_title=item["short_title"],
                                                 accent=item["accent"], rebuild=False)
                    added.append(doc)
                except Exception as exc:
                    print(f"[library] restore failed for {item['file']}: {exc}")
            if added or any(d.get("is_demo") for d in self.docs):
                self._demo_opted_in = True
                self._save_library()
            if added:
                self._rebuild_index()
            return added

    def remove_demo(self) -> list[str]:
        """Remove every demo source from the shelf, keeping the learner's own documents."""
        with self.lock:
            demo_docs = [d for d in self.docs if d.get("is_demo")]
            if not demo_docs:
                return []
            removed = [d["id"] for d in demo_docs]
            for d in demo_docs:
                self._remove_doc_files(d)
            self.docs = [d for d in self.docs if not d.get("is_demo")]
            self._save_library()
            self._rebuild_index()
            return removed

    # ------------------------------------------------------------------ persistence
    def _save_library(self) -> None:
        payload = {"version": 1, "seeded": True, "demo_opted_in": bool(self._demo_opted_in), "docs": self.docs}
        tmp = self.library_file.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(self.library_file)

    def _signature(self) -> str:
        raw = "|".join(f"{d['id']}:{d.get('chunk_count', 0)}:{d.get('added_at', '')}" for d in self.docs)
        return sha1(raw)

    def _load_or_rebuild_index(self) -> None:
        sig = self._signature()
        try:
            if self.index_file.exists() and self.index_meta_file.exists():
                meta = json.loads(self.index_meta_file.read_text(encoding="utf-8"))
                if meta.get("signature") == sig:
                    self.index = joblib.load(self.index_file)
                    self._qa = None
                    return
        except Exception as exc:
            print(f"[library] could not load index, rebuilding: {exc}")
        self._rebuild_index()

    def _rebuild_index(self) -> None:
        chunks: list[dict[str, Any]] = []
        for doc in self.docs:
            cf = self.chunks_dir / f"{doc['id']}.json"
            if cf.exists():
                try:
                    for c in json.loads(cf.read_text(encoding="utf-8")):
                        c["accent"] = doc.get("accent", c.get("accent", "#2743F0"))
                        chunks.append(c)
                except Exception:
                    pass
        idx = HybridIndex().fit(chunks)
        self.index = idx
        self._qa = None
        self._suggestion_cache = {}
        try:
            joblib.dump(idx, self.index_file, compress=3)
            self.index_meta_file.write_text(json.dumps({
                "signature": self._signature(), "built_at": idx.built_at, "n_chunks": idx.n_chunks,
            }), encoding="utf-8")
        except Exception as exc:
            print(f"[library] could not persist index: {exc}")

    def qa(self) -> GroundedQA:
        if self._qa is None or self._qa.index is not self.index:
            self._qa = GroundedQA(self.index)
        return self._qa

    # ------------------------------------------------------------------ ingest
    def _unique_doc_id(self, base: str) -> str:
        existing = {d["id"] for d in self.docs}
        cand = base
        n = 2
        while cand in existing or (self.files_dir / f"{cand}.pdf").exists() or (self.files_dir / f"{cand}.txt").exists():
            cand = f"{base}_{n}"
            n += 1
        return cand

    def _ingest_pdf(self, path: Path, filename: str, title: str | None = None, is_demo: bool = False,
                    doc_id: str | None = None, short_title: str | None = None, accent: str | None = None,
                    rebuild: bool = True, max_pages: int = 300) -> dict[str, Any]:
        parsed = parse_pdf(path, title=title)
        pages = parsed["pages"]
        if not pages:
            raise LibraryError("This PDF has no pages.")
        if len(pages) > max_pages:
            raise LibraryError(f"This PDF has {len(pages)} pages; the limit is {max_pages}.")
        word_count = sum(count_words(p.get("text", "")) for p in pages)
        if word_count < 15:
            raise LibraryError("No readable text found in this PDF. Scanned/image-only PDFs need OCR first.")
        base_title = title or parsed["title"]
        clean_title = normalize_ws(base_title) or Path(filename).stem.replace("-", " ").title()
        if doc_id is None:
            doc_id = self._unique_doc_id("doc_" + _slug(clean_title) + "_" + uuid.uuid4().hex[:5])
        accent = accent or ACCENTS[len(self.docs) % len(ACCENTS)]
        doc: dict[str, Any] = {
            "id": doc_id, "title": clean_title,
            "short_title": short_title or make_short_title(clean_title, Path(filename).stem),
            "filename": filename, "kind": "pdf", "ext": "pdf",
            "page_count": len(pages), "word_count": word_count, "chunk_count": 0,
            "topics": [], "added_at": _now_iso(), "is_demo": is_demo, "accent": accent,
            "size_bytes": path.stat().st_size, "course": COURSE_NAME if is_demo else "Your sources",
        }
        dest = self.files_dir / f"{doc_id}.pdf"
        shutil.copyfile(path, dest)
        (self.pages_dir / f"{doc_id}.json").write_text(json.dumps(pages, ensure_ascii=False), encoding="utf-8")
        chunks = build_chunks(doc, pages)
        if not chunks:
            dest.unlink(missing_ok=True)
            (self.pages_dir / f"{doc_id}.json").unlink(missing_ok=True)
            raise LibraryError("This PDF did not produce any passages that could be indexed.")
        (self.chunks_dir / f"{doc_id}.json").write_text(json.dumps(chunks, ensure_ascii=False), encoding="utf-8")
        doc["chunk_count"] = len(chunks)
        doc["topics"] = _topics_from_chunks(chunks)
        self.docs.append(doc)
        if rebuild:
            with self.lock:
                self._save_library()
                self._rebuild_index()
        return doc

    def _ingest_notes(self, text: str, filename: str, title: str | None = None, is_demo: bool = False,
                      doc_id: str | None = None, short_title: str | None = None, accent: str | None = None,
                      rebuild: bool = True) -> dict[str, Any]:
        text = (text or "").strip()
        if len(text) < 20:
            raise LibraryError("Add a little more text — notes need at least a couple of sentences.")
        if len(text) > 300_000:
            raise LibraryError("These notes are too long (300,000 character limit). Split them into separate notes.")
        parsed = parse_notes(text, title=title)
        pages = parsed["pages"]
        word_count = sum(count_words(p.get("text", "")) for p in pages)
        if word_count < 8:
            raise LibraryError("No readable text found in those notes.")
        clean_title = normalize_ws(title or parsed["title"] or "Study notes")
        if doc_id is None:
            doc_id = self._unique_doc_id("note_" + _slug(clean_title) + "_" + uuid.uuid4().hex[:5])
        accent = accent or ACCENTS[len(self.docs) % len(ACCENTS)]
        doc: dict[str, Any] = {
            "id": doc_id, "title": clean_title,
            "short_title": short_title or make_short_title(clean_title, "Study notes"),
            "filename": filename, "kind": "notes", "ext": "txt",
            "page_count": len(pages), "word_count": word_count, "chunk_count": 0,
            "topics": [], "added_at": _now_iso(), "is_demo": is_demo, "accent": accent,
            "size_bytes": len(text.encode("utf-8")), "course": COURSE_NAME if is_demo else "Your sources",
        }
        (self.files_dir / f"{doc_id}.txt").write_text(text, encoding="utf-8")
        (self.pages_dir / f"{doc_id}.json").write_text(json.dumps(pages, ensure_ascii=False), encoding="utf-8")
        chunks = build_chunks(doc, pages)
        if not chunks:
            (self.files_dir / f"{doc_id}.txt").unlink(missing_ok=True)
            (self.pages_dir / f"{doc_id}.json").unlink(missing_ok=True)
            raise LibraryError("Those notes did not produce any passages that could be indexed.")
        (self.chunks_dir / f"{doc_id}.json").write_text(json.dumps(chunks, ensure_ascii=False), encoding="utf-8")
        doc["chunk_count"] = len(chunks)
        doc["topics"] = _topics_from_chunks(chunks)
        self.docs.append(doc)
        if rebuild:
            with self.lock:
                self._save_library()
                self._rebuild_index()
        return doc

    def add_pdf(self, path: str | Path, filename: str, title: str | None = None) -> dict[str, Any]:
        with self.lock:
            return self._ingest_pdf(Path(path), filename, title=title, is_demo=False)

    def add_notes(self, text: str, title: str | None = None) -> dict[str, Any]:
        with self.lock:
            return self._ingest_notes(text, filename="pasted-notes.md", title=title, is_demo=False)

    def delete_document(self, doc_id: str) -> bool:
        with self.lock:
            doc = next((d for d in self.docs if d["id"] == doc_id), None)
            if not doc:
                return False
            self.docs = [d for d in self.docs if d["id"] != doc_id]
            self._remove_doc_files(doc)
            self._save_library()
            self._rebuild_index()
            return True

    # ------------------------------------------------------------------ scope resolution
    def default_doc_ids(self) -> list[str]:
        """The default working set: the learner's own sources when there are any,
        otherwise whatever is on the shelf (an explicitly loaded demo pack)."""
        user = [d["id"] for d in self.docs if not d.get("is_demo")]
        if user:
            return user
        return [d["id"] for d in self.docs if d.get("is_demo")]

    def default_scope_kind(self) -> str:
        if not self.docs:
            return "empty"
        if any(not d.get("is_demo") for d in self.docs):
            return "user"
        return "demo"

    def _valid_doc_ids(self, doc_ids: list[str] | None) -> list[str]:
        """Explicit filter: keep only ids that still exist on the shelf."""
        if isinstance(doc_ids, str):
            doc_ids = [doc_ids]
        valid = {d["id"] for d in self.docs}
        return [d for d in (doc_ids or []) if isinstance(d, str) and d in valid]

    def _scope_ids(self, doc_ids: list[str] | None) -> list[str]:
        """Resolve the requested scope.

        * explicit non-empty list -> exactly those sources ([] if none still exist)
        * absent/empty -> the default working set (own sources; demo pack only when
          it is the only material on the shelf)
        """
        if doc_ids:
            return self._valid_doc_ids(doc_ids)
        return self.default_doc_ids()

    # ------------------------------------------------------------------ retrieval wrappers
    def ask(self, question: str, doc_ids: list[str] | None = None, topics: list[str] | None = None) -> dict[str, Any]:
        scope = self._scope_ids(doc_ids)
        topics = [t for t in (topics or []) if isinstance(t, str)]
        return self.qa().answer(question, doc_ids=scope, topics=topics or None)

    # ------------------------------------------------------------------ overview
    def overview(self) -> dict[str, Any]:
        docs_pub = []
        for d in self.docs:
            docs_pub.append({
                "id": d["id"], "title": d["title"], "short_title": d["short_title"],
                "filename": d["filename"], "kind": d["kind"], "page_count": d["page_count"],
                "word_count": d["word_count"], "chunk_count": d["chunk_count"],
                "topics": d.get("topics", []), "added_at": d["added_at"], "is_demo": d["is_demo"],
                "accent": d["accent"], "course": d.get("course", "Your sources"),
                "size_bytes": d.get("size_bytes", 0),
            })
        topics = self._topic_index()
        stats = {
            "documents": len(self.docs), "pages": sum(d["page_count"] for d in self.docs),
            "passages": sum(d["chunk_count"] for d in self.docs),
            "topics": len(topics), "words": sum(d["word_count"] for d in self.docs),
            **self.index.stats(),
        }
        default_ids = self.default_doc_ids()
        default_set = set(default_ids)
        scope_docs = [d for d in self.docs if d["id"] in default_set]
        scope_topics = [t for t in topics if t["doc_id"] in default_set]
        default_stats = {
            "documents": len(scope_docs),
            "pages": sum(d["page_count"] for d in scope_docs),
            "passages": sum(d["chunk_count"] for d in scope_docs),
            "topics": len(scope_topics),
            "words": sum(d["word_count"] for d in scope_docs),
        }
        scope_kind = self.default_scope_kind()
        return {
            "course": COURSE_NAME if scope_kind == "demo" else "Your sources",
            "default_scope": scope_kind,
            "default_doc_ids": default_ids,
            "default_stats": default_stats,
            "has_demo": any(d["is_demo"] for d in self.docs),
            "has_user_docs": any(not d["is_demo"] for d in self.docs),
            "demo_available": sum(1 for item in DEMO_MANIFEST if (self.demo_dir / item["file"]).exists()),
            "demo_total": len(DEMO_MANIFEST),
            "docs": docs_pub, "topics": topics, "stats": stats,
            "suggestions": self.suggestions(),
            "engine": "Hybrid retrieval · BM25 + TF-IDF + LSA embeddings",
        }

    def _topic_index(self) -> list[dict[str, Any]]:
        rows = []
        for d in self.docs:
            cf = self.chunks_dir / f"{d['id']}.json"
            if not cf.exists():
                continue
            try:
                chunks = json.loads(cf.read_text(encoding="utf-8"))
            except Exception:
                continue
            for c in chunks:
                if c.get("is_review"):
                    continue
                rows.append({
                    "topic": c["section"], "doc_id": d["id"], "doc_short": d["short_title"],
                    "page": c["page"], "accent": d["accent"], "chunk_id": c["id"],
                    "is_demo": bool(d.get("is_demo")),
                })
        if not rows:
            return []
        df = pd.DataFrame(rows)
        grouped = (
            df.sort_values("page")
            .groupby(["doc_id", "topic", "doc_short", "accent", "is_demo"], sort=False)
            .agg(first_page=("page", "min"), passages=("chunk_id", "count"))
            .reset_index()
        )
        out = []
        for _, r in grouped.iterrows():
            if is_review_section(str(r["topic"])):
                continue
            out.append({
                "name": str(r["topic"]), "doc_id": str(r["doc_id"]), "doc_short": str(r["doc_short"]),
                "page": int(r["first_page"]), "passages": int(r["passages"]), "accent": str(r["accent"]),
                "is_demo": bool(r["is_demo"]),
            })
        return out

    def suggestions(self) -> list[str]:
        """Starter questions derived only from the default working set."""
        scope_ids = self.default_doc_ids()
        scope_set = set(scope_ids)
        key = self._signature() + "|" + ",".join(sorted(scope_set))
        if self._suggestion_cache.get("sig") == key:
            return self._suggestion_cache["items"]
        chunks = [c for c in self.index.chunks if c.get("doc_id") in scope_set]
        vocab: set[str] = set()
        for c in chunks:
            words = re.findall(r"[a-z]{2,}", f"{c.get('section', '')} {c.get('text', '')}".lower())
            vocab.update(words)
            vocab.update(f"{a} {b}" for a, b in zip(words, words[1:]))
        out: list[str] = []
        if chunks:
            for s in STATIC_SUGGESTIONS:
                focus = query_focus_terms(s)
                stems = [stem(t) for t in focus]
                if stems and sum(1 for st in stems if st in vocab) / len(stems) >= 0.75:
                    out.append(s)
            if len(out) < 4:
                # Generate questions from the first distinct definitions in the working set
                try:
                    kps = extract_keyphrases(chunks)
                    concepts = extract_concepts(chunks, kps)
                except Exception:
                    concepts = []
                for c in concepts:
                    if c.get("is_review"):
                        continue
                    q = f"What is {c['term']}, and why does it matter?"
                    if q not in out:
                        out.append(q)
                    if len(out) >= 4:
                        break
            if not out:
                for t in [tp for tp in self._topic_index() if tp["doc_id"] in scope_set][:4]:
                    out.append(f"Summarize {t['name']}")
        self._suggestion_cache = {"sig": key, "items": out[:4]}
        return out[:4]

    # ------------------------------------------------------------------ page lens
    def _load_pages(self, doc_id: str) -> list[dict[str, Any]]:
        pf = self.pages_dir / f"{doc_id}.json"
        if not pf.exists():
            return []
        return json.loads(pf.read_text(encoding="utf-8"))

    def page_image(self, doc_id: str, page_no: int) -> Path:
        doc = next((d for d in self.docs if d["id"] == doc_id), None)
        if not doc or doc["kind"] != "pdf":
            raise LibraryError("Page image is only available for PDFs.")
        if page_no < 1 or page_no > doc["page_count"]:
            raise LibraryError("Page out of range.")
        cache = self.cache_dir / f"{doc_id}_p{page_no}.png"
        if cache.exists() and cache.stat().st_size > 1000:
            return cache
        import fitz
        src = self.files_dir / f"{doc_id}.pdf"
        pdf = fitz.open(src)
        try:
            page = pdf[page_no - 1]
            pix = page.get_pixmap(matrix=fitz.Matrix(2.0, 2.0), alpha=False)
            pix.save(str(cache))
        finally:
            pdf.close()
        return cache

    def page_view(self, doc_id: str, page_no: int, quotes: list[str] | None = None) -> dict[str, Any]:
        doc = next((d for d in self.docs if d["id"] == doc_id), None)
        if not doc:
            raise LibraryError("Document not found.")
        if page_no < 1 or page_no > doc["page_count"]:
            raise LibraryError("Page out of range.")
        quotes = [normalize_ws(q)[:600] for q in (quotes or []) if q and q.strip()][:6]
        out: dict[str, Any] = {
            "doc_id": doc_id, "doc_title": doc["title"], "doc_short": doc["short_title"],
            "short_title": doc["short_title"], "title": doc["title"], "kind": doc["kind"],
            "page": page_no, "page_count": doc["page_count"], "accent": doc["accent"],
            "original_url": f"/api/documents/{doc_id}/file",
            "image_url": f"/api/documents/{doc_id}/pages/{page_no}/image" if doc["kind"] == "pdf" else None,
            "highlights": [], "blocks": None,
        }
        if doc["kind"] == "pdf":
            img = self.page_image(doc_id, page_no)
            import fitz
            pdf = fitz.open(self.files_dir / f"{doc_id}.pdf")
            try:
                page = pdf[page_no - 1]
                w, h = page.rect.width, page.rect.height
                out["width"], out["height"] = w, h
                for q in quotes:
                    rects = _search_quote_rects(page, q)
                    out["highlights"].append({
                        "quote": q,
                        "rects": [
                            {"x": round(r.x0 / w, 5), "y": round(r.y0 / h, 5),
                             "w": round((r.x1 - r.x0) / w, 5), "h": round((r.y1 - r.y0) / h, 5)}
                            for r in rects
                        ],
                        "matched": bool(rects),
                    })
            finally:
                pdf.close()
        else:
            pages = self._load_pages(doc_id)
            if 1 <= page_no <= len(pages):
                out["blocks"] = pages[page_no - 1].get("blocks", [])
                out["width"], out["height"] = 612, 792
        return out

    # ------------------------------------------------------------------ quizzes
    def generate_quiz(self, payload: dict[str, Any]) -> dict[str, Any]:
        if not self.docs:
            raise LibraryError("Your library is empty. Upload a PDF or paste notes first, then build an exam from your own material.")
        raw_ids = payload.get("doc_ids")
        if isinstance(raw_ids, str):
            raw_ids = [raw_ids]
        elif not isinstance(raw_ids, list):
            raw_ids = []
        requested = [x.strip() for x in raw_ids if isinstance(x, str) and x.strip()]
        explicit_scope = bool(requested)
        if explicit_scope:
            doc_ids = self._valid_doc_ids(requested)
            if not doc_ids:
                raise LibraryError("Those sources are no longer in your library. Pick another source from the shelf.")
        else:
            doc_ids = self.default_doc_ids()
            if not doc_ids:
                raise LibraryError("Your library is empty. Upload a PDF or paste notes first, then build an exam from your own material.")
        topics = [t for t in (payload.get("topics") or []) if isinstance(t, str) and t.strip()]
        mode = payload.get("mode") if payload.get("mode") in ("mock", "practice") else "mock"
        counts = payload.get("counts") or {}
        # Everything — questions, answer options and topic tags — comes from the resolved
        # scope only. Nothing from documents outside the scope is ever used as filler.
        allowed = set(doc_ids)
        scope_chunks = [c for c in self.index.chunks if c["doc_id"] in allowed]
        chunks = scope_chunks
        if topics:
            allowed_topics = {t.lower() for t in topics}
            chunks = [c for c in scope_chunks if c.get("section", "").lower() in allowed_topics]
        # If topic filter matches nothing (bad input), fall back to all passages in scope
        if not chunks and topics:
            topics = []
            chunks = scope_chunks
        if not chunks:
            raise LibraryError("No indexed passages match that selection. Add a source or choose different topics.")
        # Source label for the title
        docs_by_id = {d["id"]: d for d in self.docs}
        scope_docs = [docs_by_id[i] for i in doc_ids if i in docs_by_id]
        source_label = None
        if not topics:
            if len(doc_ids) == 1:
                d = docs_by_id.get(doc_ids[0])
                if d:
                    source_label = d["short_title"] if len(d["short_title"]) <= 34 else d["title"]
            elif scope_docs and len(doc_ids) == len(self.docs) and all(d["is_demo"] for d in scope_docs):
                source_label = COURSE_NAME
            elif not explicit_scope and any(not d["is_demo"] for d in scope_docs):
                source_label = "Your sources"
        quiz = generate_quiz(
            chunks, counts=counts, mode=mode, topics=topics, source_label=source_label,
            extra_chunks=None, doc_ids=doc_ids, seed=payload.get("seed"),
        )
        if not quiz["questions"]:
            raise LibraryError("Not enough content to build questions from that selection. Try adding more sources or removing topic filters.")
        with self.lock:
            self._save_quiz(quiz)
        return quiz

    def _save_quiz(self, quiz: dict[str, Any]) -> None:
        path = self.quizzes_dir / f"{quiz['id']}.json"
        path.write_text(json.dumps(quiz, ensure_ascii=False), encoding="utf-8")

    def get_quiz(self, quiz_id: str) -> dict[str, Any] | None:
        if not re.fullmatch(r"[a-f0-9]{6,20}", quiz_id or ""):
            return None
        path = self.quizzes_dir / f"{quiz_id}.json"
        if not path.exists():
            return None
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return None

    def quiz_public(self, quiz: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": quiz["id"], "title": quiz["title"], "mode": quiz["mode"],
            "created_at": quiz["created_at"], "topics": quiz.get("topics", []),
            "counts_actual": quiz.get("counts_actual", {}),
            "counts_requested": quiz.get("counts_requested", {}),
            "suggested_minutes": quiz.get("suggested_minutes", 10),
            "source_docs": quiz.get("source_docs", []),
            "doc_ids": quiz.get("doc_ids", []),
            "questions": [public_question(q) for q in quiz["questions"]],
        }

    def check_answer(self, quiz_id: str, question_id: str, answer: Any) -> dict[str, Any] | None:
        quiz = self.get_quiz(quiz_id)
        if not quiz:
            return None
        q = next((x for x in quiz["questions"] if x["id"] == question_id), None)
        if not q:
            return None
        temp = {"id": quiz["id"] + "_check", "title": quiz["title"], "mode": "practice", "questions": [q]}
        graded = grade_quiz(temp, {question_id: answer}, self.index)
        item = graded["review"][0]
        out = {
            "question_id": question_id, "verdict": item["verdict"],
            "correct": item["verdict"] == "correct", "is_correct": item.get("is_correct", False),
            "earned": item["earned"], "max_points": q.get("points", 1),
            "feedback": item.get("feedback", ""), "explanation": q.get("explanation", ""),
            "citation": q.get("citation"),
            "correct_answer": item.get("correct_answer"), "correct_answer_text": item.get("correct_answer_text"),
            "user_answer_text": item.get("user_answer_text"),
        }
        if q["type"] == "short":
            out["reference_answer"] = q.get("reference_answer", "")
            out["key_points"] = item.get("key_points", [])
            out["rubric"] = item.get("rubric", {})
        return out

    def grade_quiz(self, quiz_id: str, answers: dict[str, Any]) -> dict[str, Any] | None:
        quiz = self.get_quiz(quiz_id)
        if not quiz:
            return None
        result = grade_quiz(quiz, answers or {}, self.index)
        result["graded_at"] = _now_iso()
        with self.lock:
            quiz["last_result"] = result
            self._save_quiz(quiz)
        return result

    def sample_attempt(self) -> dict[str, Any] | None:
        """Build a deterministic demo attempt for the Progress tab's empty state.

        The returned result is clearly tagged ``is_sample`` so the UI can label it and
        never mix it with the learner's real attempts (which live in the browser).
        """
        try:
            quiz = self.generate_quiz({
                "mode": "mock", "seed": 230,
                "counts": {"mcq": 5, "truefalse": 3, "short": 2},
            })
        except LibraryError:
            return None
        raw = self.get_quiz(quiz["id"])
        if not raw or not raw.get("questions"):
            return None
        questions = raw["questions"]
        topic_counts: dict[str, int] = {}
        for q in questions:
            topic_counts[q["topic"]] = topic_counts.get(q["topic"], 0) + 1
        # Weak topic = the most-represented topic, so losing it produces a visible weak spot.
        weak_topic = max(topic_counts, key=lambda t: topic_counts[t])
        answers: dict[str, Any] = {}
        partial_done = False
        for q in questions:
            wrong_topic = q["topic"] == weak_topic
            if q["type"] == "mcq":
                if wrong_topic:
                    answers[q["id"]] = next(o["id"] for o in q["options"] if o["id"] != q["correct"])
                else:
                    answers[q["id"]] = q["correct"]
            elif q["type"] == "truefalse":
                if wrong_topic:
                    answers[q["id"]] = "false" if q["correct"] == "true" else "true"
                else:
                    answers[q["id"]] = q["correct"]
            else:
                ref = q.get("reference_answer") or ""
                words = ref.split()
                if wrong_topic:
                    answers[q["id"]] = ""
                elif not partial_done and len(words) >= 10:
                    answers[q["id"]] = " ".join(words[: max(6, int(len(words) * 0.55))])
                    partial_done = True
                else:
                    answers[q["id"]] = ref
        result = grade_quiz(raw, answers, self.index)
        result["graded_at"] = _now_iso()
        result["is_sample"] = True
        return result


def _search_quote_rects(page: Any, quote: str) -> list[Any]:
    """Locate a quoted sentence on a PDF page, tolerating line breaks/hyphenation."""
    import fitz  # noqa: F401
    q = normalize_ws(quote)
    if not q:
        return []
    variants = [q]
    if q.endswith("."):
        variants.append(q[:-1])
    # try exact then progressively shorter prefixes
    for v in variants:
        try:
            rects = page.search_for(v)
        except Exception:
            rects = []
        if rects:
            return rects
    words = q.split()
    for n in (14, 11, 9, 7, 6):
        if len(words) > n:
            prefix = " ".join(words[:n])
            try:
                rects = page.search_for(prefix)
            except Exception:
                rects = []
            if rects:
                return rects
    # sliding windows of 5 words, prefer windows containing rarer/longer words
    best = None
    if len(words) >= 5:
        windows = [" ".join(words[i:i + 5]) for i in range(0, min(len(words) - 4, 18), 2)]
        windows.sort(key=lambda w: -sum(len(x) for x in w.split()))
        for w in windows:
            try:
                rects = page.search_for(w)
            except Exception:
                rects = []
            if rects:
                best = rects
                break
    return best or []


def _topics_from_chunks(chunks: list[dict[str, Any]]) -> list[str]:
    out: list[str] = []
    for c in chunks:
        if c.get("is_review"):
            continue
        sec = c.get("section")
        if sec and sec not in out:
            out.append(sec)
    return out
