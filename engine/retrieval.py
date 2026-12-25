"""Hybrid retrieval: pure-Python BM25 + TF-IDF + char n-grams + LSA embedding vector store.

The local vector store is a dense float32 matrix (LSA embeddings) plus metadata, persisted with
joblib alongside the fitted vectorizers. Search combines lexical scores (BM25, word/char TF-IDF)
with the dense vector similarity, query-term coverage and heading match, then reranks with MMR.
"""
from __future__ import annotations

import math
import re
from collections import Counter
from datetime import datetime, timezone
from typing import Any

import numpy as np
from sklearn.decomposition import TruncatedSVD
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.preprocessing import normalize

from .textutil import (
    content_terms, normalize_key, normalize_ws, stem, stem_tokens, tokenize,
)

QUESTION_WORDS = {
    "what", "which", "why", "how", "when", "where", "who", "whom", "whose", "does", "do",
    "did", "is", "are", "was", "were", "explain", "describe", "define", "definition",
    "meaning", "difference", "differences", "between", "compare", "comparison", "versus",
    "vs", "list", "give", "tell", "me", "about", "example", "examples", "work", "works",
    "working", "role", "important", "importance", "significance", "summarize", "summary",
    "main", "key", "idea", "ideas", "concept", "concepts", "please", "briefly", "state",
    "outline", "mention", "relation", "relationship", "relate", "used", "use", "using",
    "can", "could", "would", "should", "may", "might", "note", "notes", "say", "says",
    "according", "source", "sources", "course", "lecture", "section", "material",
    # light stop words (kept here so focus terms stay meaningful)
    "the", "and", "for", "with", "from", "into", "that", "this", "these", "those", "its",
    "their", "there", "here", "then", "than", "but", "not", "you", "your", "our", "we",
    "they", "them", "it", "of", "in", "on", "to", "as", "by", "at", "or", "an", "be",
    "a", "if", "so", "such", "via", "per",
}

DEFINITION_QUERY_RE = re.compile(
    r"^\s*(what\s+(is|are|does|do)|define|definition\s+of|meaning\s+of|explain\s+what|what's)\b",
    re.IGNORECASE,
)
COMPARE_QUERY_RE = re.compile(
    r"(difference(s)?\s+between|compare|comparison|versus|\bvs\.?\b|distinguish|contrast|which\s+is\s+better)",
    re.IGNORECASE,
)
LIST_QUERY_RE = re.compile(
    r"^\s*(list|name|enumerate|what\s+are\s+the\s+(types|kinds|steps|components|advantages|disadvantages|"
    r"benefits|drawbacks|limitations|examples|stages|phases|methods|ways|differences)|"
    r"give\s+(me\s+)?(an?\s+)?(example|list|overview)|outline|describe\s+the\s+(steps|types|components))",
    re.IGNORECASE,
)
PROCESS_QUERY_RE = re.compile(r"^\s*(how|why|explain\s+how|explain\s+why|walk\s+me\s+through)\b", re.IGNORECASE)


def query_focus_terms(query: str) -> list[str]:
    """Content words from a question, with interrogatives/instruction words removed."""
    raw = tokenize(query)
    focus = [t for t in raw if t not in QUESTION_WORDS and (len(t) > 1 or t.isdigit())]
    # keep numbers like l1/l2 as tokens; corpus tokenizer handles them via \w
    if not focus:
        focus = raw
    return focus


def detect_intent(query: str) -> str:
    q = normalize_ws(query)
    if COMPARE_QUERY_RE.search(q):
        return "compare"
    if LIST_QUERY_RE.search(q):
        return "list"
    if PROCESS_QUERY_RE.search(q):
        return "process"
    if DEFINITION_QUERY_RE.search(q):
        return "definition"
    return "general"


def compare_entities(query: str) -> list[str]:
    patterns = [
        r"difference(?:s)?\s+between\s+(.+?)\s+and\s+(.+?)(?:\?|$|\.|,| in | for )",
        r"compare\s+(.+?)\s+(?:and|with|to|vs\.?|versus)\s+(.+?)(?:\?|$|\.|,)",
        r"(.+?)\s+(?:vs\.?|versus)\s+(.+?)(?:\?|$|\.|,)",
        r"distinguish\s+between\s+(.+?)\s+and\s+(.+?)(?:\?|$|\.)",
        r"contrast\s+(.+?)\s+(?:and|with)\s+(.+?)(?:\?|$|\.)",
        r"why\s+(?:is|are)\s+(.+?)\s+(?:better|preferred|used)\s+(?:than|over)\s+(.+?)(?:\?|$|\.)",
    ]
    for pat in patterns:
        m = re.search(pat, query, re.IGNORECASE)
        if m:
            a, b = normalize_ws(m.group(1)), normalize_ws(m.group(2))
            a = re.sub(r"^(the|a|an)\s+", "", a, flags=re.IGNORECASE).strip(" ?.,")
            b = re.sub(r"^(the|a|an)\s+", "", b, flags=re.IGNORECASE).strip(" ?.,")
            if a and b and len(a) < 80 and len(b) < 80:
                return [a, b]
    return []


def _bm25_tokens(text: str) -> list[str]:
    raw = tokenize(text)
    out: list[str] = []
    prev = None
    for w in raw:
        out.append(w)
        st = stem(w)
        if st != w:
            out.append("~" + st)
        if prev is not None and prev != w:
            out.append(prev + " " + w)
        prev = w
    return out


class HybridIndex:
    def __init__(self) -> None:
        self.chunks: list[dict[str, Any]] = []
        self.n_chunks: int = 0
        self.word_vec: TfidfVectorizer | None = None
        self.char_vec: TfidfVectorizer | None = None
        self.x_word = None
        self.x_char = None
        self.svd: TruncatedSVD | None = None
        self.embeddings: np.ndarray | None = None
        self.bm25_tf: list[Counter] = []
        self.bm25_len: list[int] = []
        self.bm25_df: Counter = Counter()
        self.bm25_idf: dict[str, float] = {}
        self.bm25_avgdl: float = 1.0
        self.stem_sets: list[set[str]] = []
        self.section_stem_sets: list[set[str]] = []
        self.vocab_stems: set[str] = set()
        self.built_at: str = ""
        self.embedding_dim: int = 0

    # ------------------------------------------------------------------ fit
    def fit(self, chunks: list[dict[str, Any]]) -> "HybridIndex":
        self.chunks = list(chunks)
        self.n_chunks = len(self.chunks)
        self.built_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        if not self.chunks:
            return self

        index_texts = [
            f"{c.get('section', '')} {c.get('section', '')} {c.get('text', '')}" for c in self.chunks
        ]
        self.word_vec = TfidfVectorizer(
            ngram_range=(1, 2), sublinear_tf=True, stop_words="english", min_df=1,
            max_features=40000, token_pattern=r"(?u)\b\w\w+\b", lowercase=True,
        )
        self.x_word = normalize(self.word_vec.fit_transform(index_texts)).astype(np.float32)

        self.char_vec = TfidfVectorizer(
            analyzer="char_wb", ngram_range=(3, 5), sublinear_tf=True, min_df=1,
            max_features=40000, lowercase=True,
        )
        try:
            self.x_char = normalize(self.char_vec.fit_transform(index_texts)).astype(np.float32)
        except ValueError:
            self.char_vec = None
            self.x_char = None

        # Dense local embeddings via LSA (latent semantic analysis) over the TF-IDF space
        self.svd = None
        self.embeddings = None
        n_features = self.x_word.shape[1]
        if self.n_chunks >= 3 and n_features >= 3:
            k = min(64, self.n_chunks - 1, n_features - 1, max(2, self.n_chunks // 2))
            if k >= 2:
                self.svd = TruncatedSVD(n_components=k, random_state=42, n_iter=10)
                emb = self.svd.fit_transform(self.x_word)
                emb = normalize(emb).astype(np.float32)
                self.embeddings = np.ascontiguousarray(emb)
                self.embedding_dim = int(k)

        # BM25 structures
        self.bm25_tf = []
        self.bm25_len = []
        self.bm25_df = Counter()
        for c in self.chunks:
            toks = _bm25_tokens(f"{c.get('section', '')} {c.get('section', '')} {c.get('text', '')}")
            tf = Counter(toks)
            self.bm25_tf.append(tf)
            self.bm25_len.append(len(toks))
            for term in tf:
                self.bm25_df[term] += 1
        total_len = sum(self.bm25_len) or 1
        self.bm25_avgdl = total_len / max(1, self.n_chunks)
        self._refresh_idf()

        self.stem_sets = [set(stem_tokens(c.get("text", "") + " " + c.get("section", ""))) for c in self.chunks]
        self.section_stem_sets = [set(stem_tokens(c.get("section", ""))) for c in self.chunks]
        vocab_stems: set[str] = set()
        for s in self.stem_sets:
            vocab_stems |= s
        self.vocab_stems = vocab_stems
        return self

    def vocab_stems_for(self, doc_ids: list[str] | None = None) -> set[str]:
        """Vocabulary stems restricted to the given documents (all documents when empty)."""
        if not doc_ids:
            return self.vocab_stems
        allowed = set(doc_ids)
        out: set[str] = set()
        for i, c in enumerate(self.chunks):
            if c.get("doc_id") in allowed:
                out |= self.stem_sets[i]
        return out

    def _refresh_idf(self) -> None:
        n = self.n_chunks
        self.bm25_idf = {
            term: math.log(1.0 + (n - df + 0.5) / (df + 0.5))
            for term, df in self.bm25_df.items()
        }

    # --------------------------------------------------------------- scoring
    def _bm25(self, query_tokens: list[str]) -> np.ndarray:
        scores = np.zeros(self.n_chunks, dtype=np.float32)
        if not query_tokens or not self.n_chunks:
            return scores
        k1, b = 1.5, 0.75
        q_counts = Counter(query_tokens)
        avgdl = self.bm25_avgdl or 1.0
        for term, qtf in q_counts.items():
            idf = self.bm25_idf.get(term)
            if idf is None:
                continue
            # bigrams are high-precision: give them a small extra lift
            extra = 1.25 if " " in term else 1.0
            w = idf * extra * min(1.0 + math.log(qtf), 2.0)
            for i, tf in enumerate(self.bm25_tf):
                f = tf.get(term, 0)
                if f:
                    dl = self.bm25_len[i]
                    denom = f + k1 * (1.0 - b + b * dl / avgdl)
                    scores[i] += w * (f * (k1 + 1.0) / denom)
        # Normalise by sqrt(length of query) so scores are comparable across queries
        return scores / math.sqrt(max(1, len(q_counts)))

    def _embed_query(self, query: str, q_word, q_char) -> np.ndarray | None:
        if self.svd is None or self.embeddings is None:
            return None
        vec = self.svd.transform(q_word)
        vec = normalize(vec).astype(np.float32)
        return vec[0]

    def rank(
        self, query: str, top_k: int = 6, doc_ids: list[str] | None = None,
        topics: list[str] | None = None, diversify: bool = True,
    ) -> list[dict[str, Any]]:
        query = normalize_ws(query)
        if not query or not self.chunks:
            return []
        n = self.n_chunks
        focus = query_focus_terms(query)
        focus_stems = {stem(t) for t in focus}
        intent = detect_intent(query)
        q_bm25 = _bm25_tokens(query)
        q_word = normalize(self.word_vec.transform([query])).astype(np.float32)
        q_char = normalize(self.char_vec.transform([query])).astype(np.float32) if self.char_vec is not None else None

        mask = np.ones(n, dtype=bool)
        if doc_ids:
            allowed = set(doc_ids)
            mask &= np.array([c["doc_id"] in allowed for c in self.chunks])
        if topics:
            allowed_topics = {t.lower() for t in topics}
            mask &= np.array([c.get("section", "").lower() in allowed_topics for c in self.chunks])
        if not mask.any():
            return []

        bm25 = self._bm25(q_bm25)
        word_sim = np.asarray((self.x_word @ q_word.T).todense()).ravel().astype(np.float32)
        char_sim = (np.asarray((self.x_char @ q_char.T).todense()).ravel().astype(np.float32)
                    if (self.x_char is not None and q_char is not None) else np.zeros(n, dtype=np.float32))
        lsa_sim = np.zeros(n, dtype=np.float32)
        q_emb = self._embed_query(query, q_word, q_char)
        if q_emb is not None and self.embeddings is not None:
            lsa_sim = (self.embeddings @ q_emb).ravel().astype(np.float32)

        cover = np.zeros(n, dtype=np.float32)
        head_cover = np.zeros(n, dtype=np.float32)
        def_bonus = np.zeros(n, dtype=np.float32)
        section_norm = [normalize_key(c.get("section", "")).split() for c in self.chunks]
        focus_raw = set(focus)
        entity_terms: list[set[str]] = []
        if intent == "compare":
            for ent in compare_entities(query):
                toks = set(stem_tokens(ent))
                if toks:
                    entity_terms.append(toks)
        for i, c in enumerate(self.chunks):
            ss = self.stem_sets[i]
            if focus_stems:
                cover[i] = len(focus_stems & ss) / len(focus_stems)
            h2 = set(stem_tokens(c.get("section", "")))
            if focus_stems and h2:
                head_cover[i] = len(focus_stems & h2) / len(focus_stems)
            low = c.get("text", "").lower()
            if intent in ("definition", "general", "compare") and focus:
                # Does the chunk define the queried concept? e.g. "gradient descent is ..." or "Adam: adds ..."
                for f in focus[:4]:
                    ff = re.escape(f.lower())
                    if re.search(r"\b" + ff + r"\b\s*(?:,?\s*(?:also|often|simply)?\s*(?:is|are|refers to|means|denotes|describes)\b)", low):
                        def_bonus[i] = max(def_bonus[i], 1.0)
                    elif re.search(r"(?:^|[.;]\s+)" + ff + r"(?:\s+[a-z][a-z\-]+){0,3}(?:\s*\([^)]{0,24}\))?\s*:\s+\S", low):
                        def_bonus[i] = max(def_bonus[i], 1.0)
            if entity_terms:
                matched = sum(1 for et in entity_terms if et & ss)
                if matched:
                    def_bonus[i] += 0.12 * matched
            if c.get("is_review"):
                def_bonus[i] -= 0.045

        def norm_max(arr: np.ndarray) -> np.ndarray:
            a = np.where(mask, arr, 0.0)
            m = float(a.max()) if a.size else 0.0
            return (a / m).astype(np.float32) if m > 1e-9 else np.zeros_like(a)

        score = (
            0.36 * norm_max(bm25)
            + 0.24 * norm_max(word_sim)
            + 0.12 * norm_max(char_sim)
            + 0.14 * norm_max(lsa_sim)
            + 0.08 * cover
            + 0.06 * head_cover
            + 0.05 * def_bonus
        )
        score = np.where(mask, score, -1e9).astype(np.float32)

        valid_idx = np.where(mask & (score > 0.025))[0]
        if valid_idx.size == 0:
            return []
        order = valid_idx[np.argsort(-score[valid_idx])]
        pool_size = min(len(order), max(top_k * 4, 20))
        pool = list(order[:pool_size])

        # MMR reranking for answer diversity
        if diversify and len(pool) > 1:
            top = float(score[pool[0]]) or 1.0
            rel = {i: float(score[i]) / top for i in pool}
            selected: list[int] = [pool[0]]
            remaining = set(pool[1:])
            lam = 0.78
            while remaining and len(selected) < top_k:
                best_i, best_v = None, -1e9
                for i in remaining:
                    sim = 0.0
                    if self.x_word is not None:
                        prod = self.x_word[i] @ self.x_word[selected[-1]].T
                        if hasattr(prod, "toarray"):
                            prod = prod.toarray()
                        sim = max(sim, float(np.asarray(prod).ravel()[0]))
                    v = lam * rel[i] - (1.0 - lam) * max(0.0, sim)
                    # Slight penalty for picking multiple chunks from the same section
                    if any(self.chunks[i]["section"] == self.chunks[s]["section"] for s in selected):
                        v -= 0.045
                    if v > best_v:
                        best_i, best_v = i, v
                if best_i is None:
                    break
                selected.append(best_i)
                remaining.remove(best_i)
            chosen = selected
        else:
            chosen = pool[:top_k]

        raw_lexical = float(0.5 * word_sim[chosen[0]] + 0.3 * char_sim[chosen[0]] + 0.2 * cover[chosen[0]]) if chosen else 0.0
        results: list[dict[str, Any]] = []
        for rank_i, i in enumerate(chosen):
            c = self.chunks[i]
            results.append({
                "rank": rank_i + 1,
                "chunk_id": c["id"],
                "doc_id": c["doc_id"],
                "doc_title": c["doc_title"],
                "doc_short": c["doc_short"],
                "page": c["page"],
                "section": c["section"],
                "text": c["text"],
                "is_review": c.get("is_review", False),
                "score": round(float(score[i]), 4),
                "raw_bm25": round(float(bm25[i]), 3),
                "lexical": round(raw_lexical, 3),
                "components": {
                    "bm25": round(float(norm_max(bm25)[i]), 3),
                    "tfidf": round(float(norm_max(word_sim)[i]), 3),
                    "char_tfidf": round(float(norm_max(char_sim)[i]), 3),
                    "embedding": round(float(norm_max(lsa_sim)[i]), 3),
                    "coverage": round(float(cover[i]), 3),
                    "heading": round(float(head_cover[i]), 3),
                },
                "matched_terms": sorted(focus_stems & self.stem_sets[i]),
                "intent": intent,
            })
        return results

    def search(self, query: str, top_k: int = 6, doc_ids: list[str] | None = None,
               topics: list[str] | None = None, diversify: bool = True) -> list[dict[str, Any]]:
        return self.rank(query, top_k=top_k, doc_ids=doc_ids, topics=topics, diversify=diversify)

    # ------------------------------------------------------- sentence helpers
    def sentence_similarity(self, query: str, sentences: list[str]) -> np.ndarray:
        if not sentences:
            return np.zeros(0, dtype=np.float32)
        qw = self.word_vec.transform([query])
        sw = self.word_vec.transform(sentences)
        w = (sw @ qw.T).toarray().ravel() if hasattr(sw, "toarray") else sw @ qw.T
        w = np.asarray(w, dtype=np.float32).ravel()
        if self.char_vec is not None:
            qc = self.char_vec.transform([query])
            sc = self.char_vec.transform(sentences)
            c = (sc @ qc.T).toarray().ravel() if hasattr(sc, "toarray") else sc @ qc.T
            c = np.asarray(c, dtype=np.float32).ravel()
        else:
            c = np.zeros(len(sentences), dtype=np.float32)
        return 0.62 * w + 0.38 * c

    def text_similarity(self, a: str, b: str) -> dict[str, float]:
        """Similarity between two short texts using the fitted vectorizers (for answer grading)."""
        if not a.strip() or not b.strip():
            return {"word": 0.0, "char": 0.0, "hybrid": 0.0}
        aw = normalize(self.word_vec.transform([a]))
        bw = normalize(self.word_vec.transform([b]))
        word = float((aw @ bw.T).toarray().ravel()[0]) if hasattr(aw @ bw.T, "toarray") else float((aw @ bw.T).ravel()[0])
        if self.char_vec is not None:
            ac = normalize(self.char_vec.transform([a]))
            bc = normalize(self.char_vec.transform([b]))
            char = float((ac @ bc.T).toarray().ravel()[0]) if hasattr(ac @ bc.T, "toarray") else float((ac @ bc.T).ravel()[0])
        else:
            char = 0.0
        return {"word": word, "char": char, "hybrid": 0.55 * word + 0.45 * char}

    def stats(self) -> dict[str, Any]:
        return {
            "n_chunks": self.n_chunks,
            "vocab": int(len(self.word_vec.vocabulary_)) if self.word_vec is not None else 0,
            "embedding_dim": self.embedding_dim,
            "vector_store_rows": int(self.embeddings.shape[0]) if self.embeddings is not None else 0,
            "built_at": self.built_at,
        }
