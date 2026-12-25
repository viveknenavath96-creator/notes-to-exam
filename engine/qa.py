"""Grounded question answering with sentence-level extraction and exact citations."""
from __future__ import annotations

import re
import time
import uuid
from typing import Any

from .retrieval import (
    HybridIndex, compare_entities, detect_intent, query_focus_terms,
)
from .textutil import (
    is_meta_sentence, jaccard, normalize_key, normalize_ws, split_sentences,
    stem, stem_tokens, tokenize, truncate_words,
)


_STRONG_DEF_TAIL = re.compile(r"^(?:a|an|the)\s+", re.IGNORECASE)

# Technology terms that are only answerable when the uploaded sources actually mention them.
_TECH_RE = re.compile(
    r"(?:\b(?:python|javascript|typescript|java|kotlin|golang|html|css|sql|bash|powershell|regex|"
    r"linked\s+list|binary\s+tree|hash\s*map|hash\s*table|leetcode)\b|c\+\+)",
    re.IGNORECASE,
)


_DEF_PATTERN = re.compile(
    r"^(?P<gap>\s*(?:\([^)]{0,20}\))?\s*(?:,\s*(?:also\s+)?(?:called|known\s+as|or)\s+[^,.;]{1,40}[,;]?\s*)?)"
    r"(?P<verb>is\s+defined\s+as|are\s+defined\s+as|refers\s+to|refer\s+to|means|denotes|describes|adds|combines|generalises|generalizes|is|are)"
    r"\s+(?P<rest>.+)$",
    re.IGNORECASE,
)


# Sentences that open by referring back to the previous one ("It then ...", "If it is too small ...").
# Used to chain explanatory sentences directly behind the lead for "how / why" questions.
CONTINUATION_RE = re.compile(
    r"^(it|this|that|these|those|they|them|then|next|after|before|if|when|whenever|so|because|since|"
    r"as a result|such|therefore|thus|hence|each|in other words|similarly|for example|but|however|"
    r"instead|otherwise|once|while|[a-z]+ing)\b",
    re.IGNORECASE,
)


def _focus_spans(low: str, focus: list[str]) -> list[tuple[int, int]]:
    """Spans of focus terms in a lower-cased sentence.

    Hyphenated compounds only count when every part is a focus term, so a query for
    "batch normalization" does not treat "mini-batch" as a mention of "batch", while
    "cross-entropy" is recognised for the query terms "cross" and "entropy".
    """
    fset = {f.lower() for f in focus if f}
    if not fset:
        return []
    parts = "|".join(re.escape(f) for f in sorted(fset, key=len, reverse=True))
    pat = re.compile(r"(?<![A-Za-z0-9])(?:[A-Za-z]+(?:-[A-Za-z]+)+|" + parts + r")(?![A-Za-z0-9])", re.IGNORECASE)
    spans: list[tuple[int, int]] = []
    for m in pat.finditer(low):
        tok = m.group(0).lower()
        if "-" in tok:
            pieces = [p for p in tok.split("-") if p]
            if not pieces or not all(p in fset for p in pieces):
                continue
        spans.append((m.start(), m.end()))
    return spans


COLON_TAIL_RE = re.compile(r"^(?:\s+[a-z][a-z\-]+){0,3}(?:\s*\([^)]{0,24}\))?\s*:\s+\S")


def _definition_strength(sentence: str, focus: list[str]) -> float:
    """Return 0.24 for a real 'X is a/the ...' / 'X: ...' definition, else 0.0.

    Property statements such as "Cross-entropy is convex for logistic regression..." score 0,
    because the predicate does not name a category or give a glossary definition.
    """
    low = sentence.lower()
    spans = _focus_spans(low, focus[:5])
    if not spans:
        return 0.0
    for start, end in spans:
        after = sentence[end:]
        mm = _DEF_PATTERN.match(after)
        if not mm:
            continue
        # Only allow a short alias gap between the term and the verb ("(ridge) adds ...")
        if len(mm.group("gap").split()) > 4:
            continue
        verb = mm.group("verb").lower()
        rest_txt = mm.group("rest").strip()
        if verb in ("is", "are"):
            # "X is a/the ..." defines a category; "X is convex for ..." merely states a property
            if _STRONG_DEF_TAIL.match(rest_txt):
                return 0.24
        else:
            return 0.24
    # Glossary-style colon definitions: "Batch normalisation: standardises ..." or "Adam: adds ..."
    for start, end in spans:
        if re.search(r"(?:^|[.;]\s+)$", low[:start]) and COLON_TAIL_RE.match(low[end:]):
            return 0.24
    return 0.0


def _entity_match(sentence: str, entity_stems: set[str]) -> bool:
    if not entity_stems:
        return False
    ss = set(stem_tokens(sentence))
    if not ss:
        return False
    hit = len(entity_stems & ss)
    return hit >= max(1, len(entity_stems) - 1)


class GroundedQA:
    def __init__(self, index: HybridIndex):
        self.index = index

    def answer(self, question: str, doc_ids: list[str] | None = None,
               topics: list[str] | None = None, top_k: int = 8) -> dict[str, Any]:
        t0 = time.perf_counter()
        q = normalize_ws(question)[:600]
        if len(q) < 2:
            return self._not_found(q, "Ask a question about your notes and I'll point you to the exact page.", [], t0)
        if doc_ids is not None and len(doc_ids) == 0:
            if self.index.n_chunks == 0:
                return self._not_found(
                    q, "Your library is empty, so there is nothing to quote yet. Upload a PDF or paste notes first.",
                    [], t0,
                )
            # A source filter was given, but every named source has been removed from the shelf.
            return self._not_found(
                q, "Those sources are no longer in your library, so there is nothing to quote. Pick another source or upload it again.",
                self._suggestion_questions(None), t0,
            )
        intent = detect_intent(q)
        entities = compare_entities(q) if intent == "compare" else []
        t_ret = time.perf_counter()
        ranked = self.index.search(q, top_k=top_k, doc_ids=doc_ids, topics=topics)
        retrieval_ms = (time.perf_counter() - t_ret) * 1000

        # For comparison questions, make sure both sides are represented in the candidate pool
        merged: dict[str, dict[str, Any]] = {c["chunk_id"]: c for c in ranked}
        if intent == "compare" and entities:
            for ent in entities[:2]:
                extra = self.index.search(ent, top_k=4, doc_ids=doc_ids, topics=topics, diversify=False)
                for c in extra:
                    if c["chunk_id"] not in merged:
                        c = dict(c)
                        c["score"] = round(c["score"] * 0.92, 4)
                        merged[c["chunk_id"]] = c
        chunks = sorted(merged.values(), key=lambda c: -c["score"])
        if not chunks:
            return self._not_found(
                q, "I couldn't find anything about that in your sources.", self._suggestion_questions(doc_ids), t0,
            )

        top_chunk_score = float(chunks[0]["score"]) or 1.0
        focus = query_focus_terms(q)
        focus_stems = {s for s in (stem_tokens(" ".join(focus)) or stem_tokens(q)) if s}
        focus_list = list(dict.fromkeys(focus))
        entity_stems = [set(stem_tokens(e)) for e in entities[:2]] if intent == "compare" else []

        # ---- Out-of-domain guard: most content words should exist in the in-scope sources ----
        vocab_stems = (self.index.vocab_stems_for(doc_ids) if doc_ids is not None
                       else (getattr(self.index, "vocab_stems", None) or set()))
        if focus_stems and vocab_stems:
            known = focus_stems & vocab_stems
            familiarity = len(known) / len(focus_stems)
            if familiarity < 0.6 or not known:
                return self._not_found(
                    q, "I couldn't find this in your sources, so I won't guess. Try asking with terms that appear in your notes, "
                       "or upload the reading that covers it.", self._suggestion_questions(doc_ids), t0,
                )
        # Programming / tooling requests are out of scope unless the in-scope sources cover that term
        if self._unsupported_tech(q, vocab_stems):
            return self._not_found(
                q, "That looks like a coding request, and it isn't covered in your sources — so I won't guess. "
                   "Ask about a concept from your notes instead, or upload material that covers it.",
                self._suggestion_questions(doc_ids), t0,
            )

        # ---- Build sentence candidates ------------------------------------------------
        cands: list[dict[str, Any]] = []
        seen_sent: set[str] = set()
        for rank_i, ch in enumerate(chunks):
            chunk_prior = float(ch["score"]) / top_chunk_score
            sents = split_sentences(ch.get("text", ""))
            for si, s in enumerate(sents):
                nwords = len(s.split())
                if nwords < 5:
                    continue
                if s.rstrip().endswith("?") and nwords < 40:
                    continue
                if is_meta_sentence(s):
                    continue
                skey = normalize_key(s)
                if not skey or skey in seen_sent:
                    continue
                seen_sent.add(skey)
                cands.append({
                    "text": s, "chunk": ch, "chunk_rank": rank_i, "sent_index": si,
                    "chunk_prior": chunk_prior, "stems": set(stem_tokens(s)),
                })
        if not cands:
            return self._not_found(
                q, "I found related pages, but no complete statement I can quote confidently. Try rephrasing the question.",
                self._suggestion_questions(doc_ids), t0,
            )

        sims = self.index.sentence_similarity(q, [c["text"] for c in cands])
        sims = [float(x) for x in sims]
        max_sim = max(sims) if sims else 1.0
        max_sim = max(max_sim, 1e-6)

        for c, sim in zip(cands, sims):
            text = c["text"]
            low = text.lower()
            ch = c["chunk"]
            cov = (len(focus_stems & c["stems"]) / len(focus_stems)) if focus_stems else 0.0
            sim_n = sim / max_sim
            lead_bonus = 0.055 if c["sent_index"] == 0 else 0.0
            def_bonus = 0.0
            if intent in ("definition", "general", "compare"):
                def_bonus = _definition_strength(text, focus_list)
            elif intent == "process":
                # "How does dropout work?" is answered well by "Dropout is a technique that randomly zeroes ...";
                # for "why" questions a plain definition helps less, so give it half weight.
                def_bonus = _definition_strength(text, focus_list) * (0.5 if re.match(r"^\s*why\b", q, re.IGNORECASE) else 1.0)
            proc_bonus = 0.0
            if intent == "process":
                if re.search(r"\b(by|through|using|first|then|next|updates?|computes?|applies?|because|since|so that|allows?|depends?|requires?|results? in)\b", low):
                    proc_bonus = 0.055
            # Formula lines make poor prose leads unless the student asked for a formula
            formula_pen = 0.0
            if re.search(r"[=←∇Σ∂λ]|\b(TP|FP|FN|TN)\b", text) and len(re.findall(r"[=←∇Σ∂/+−²]", text)) >= 2:
                if not re.search(r"\b(formula|equation|derive|derivation|write|expression)\b", q, re.IGNORECASE):
                    # Formula-led lines make poor prose answers; textual notes count less
                    if re.match(r"^[^A-Za-z]{0,3}[A-Za-z][A-Za-z0-9()\s/·]{0,16}(?:=|←)", text.strip()):
                        formula_pen = -0.38
                    else:
                        formula_pen = -0.14
            review_pen = -0.085 if ch.get("is_review") else 0.0
            # "When ..." questions want a condition/circumstance, not just a restatement
            when_bonus = 0.0
            if re.match(r"^\s*when\b", q, re.IGNORECASE) and re.search(
                    r"\b(when|first when|if\b|whenever|in cases?|expensive|costly|scarce|imbalanced|prefer)\b", low):
                when_bonus = 0.06
            # "When should you prefer recall over precision?" -> "Recall first when ..."
            if re.search(r"\bprefer\b", q, re.IGNORECASE):
                m_pref = re.search(
                    r"\bprefer\s+([A-Za-z][A-Za-z0-9\-]*)\s+over\s+([A-Za-z][A-Za-z0-9\-]*)",
                    q, re.IGNORECASE,
                )
                pref_terms = [m_pref.group(1).lower()] if m_pref else [f.lower() for f in focus_list[:3]]
                for f in pref_terms:
                    if re.search(r"\b" + re.escape(f) + r"\s+first\b", low):
                        when_bonus = max(when_bonus, 0.55)
            ent_bonus = 0.0
            if entity_stems:
                for ei, es in enumerate(entity_stems):
                    if _entity_match(text, es):
                        ent_bonus += 0.10
            # A sentence with zero query-term overlap is rarely a good answer sentence unless very similar
            raw_score = (
                0.52 * sim_n
                + 0.20 * cov
                + 0.20 * c["chunk_prior"]
                + lead_bonus + def_bonus + proc_bonus + ent_bonus + formula_pen + review_pen + when_bonus
            )
            # "What is X Y?" is about the whole term, not about any sentence that happens to share one word
            # with it (a "batch normalization" question should not pull in a note about batch gradient descent).
            if intent == "definition" and len(focus_stems) >= 2 and cov < 0.6:
                raw_score *= 0.75
            c["sim_raw"] = sim
            c["sim_n"] = sim_n
            c["coverage"] = cov
            c["score"] = round(raw_score, 4)

        cands.sort(key=lambda c: -c["score"])
        top_sent = cands[0]

        # "How does X work?" / "Why ...?" answers usually continue in the next sentence or two of the
        # same passage ("Backpropagation starts at the output. It then works backwards ..."). Promote
        # those continuation sentences, in reading order, right behind the lead so the explanation
        # reads as a coherent chain instead of unrelated high-similarity sentences.
        if intent == "process" or re.match(r"^\s*why\b", q, re.IGNORECASE):
            lead_cid = top_sent["chunk"]["chunk_id"]
            lead_si = top_sent["sent_index"]
            n_cont = 0
            for c in cands[1:]:
                if n_cont >= 2:
                    break
                if c["chunk"]["chunk_id"] != lead_cid:
                    continue
                gap = c["sent_index"] - lead_si
                if gap in (1, 2) and CONTINUATION_RE.match(c["text"].strip()):
                    c["cont_bonus"] = True
                    c["score"] = round(max(c["score"], top_sent["score"] - 0.03 - 0.035 * gap), 4)
                    n_cont += 1
            if n_cont:
                cands = [top_sent] + sorted(cands[1:], key=lambda c: -c["score"])

        # Weak-evidence guard: refuse rather than hallucinate when nothing really matches
        top_chunk = chunks[0]
        top_cov = len(focus_stems & set(stem_tokens(top_chunk["text"] + " " + top_chunk["section"]))) / max(1, len(focus_stems))
        if (
            top_chunk["components"]["coverage"] < 0.15
            and top_chunk["raw_bm25"] < 0.05
            and top_chunk["lexical"] < 0.12
            and top_sent["coverage"] < 0.15
            and top_sent["sim_raw"] < 0.12
        ):
            return self._not_found(
                q, "I couldn't find this in your sources, so I won't guess. Try asking with terms that appear in your notes, "
                   "or upload the reading that covers it.", self._suggestion_questions(doc_ids), t0,
            )

        # ---- Select lead + supporting points with diversity rules ----------------------
        max_points = 4 if intent in ("list", "compare") else 3
        selected: list[dict[str, Any]] = []

        def can_add(c: dict[str, Any], strict: bool) -> bool:
            if any(jaccard(c["stems"], s["stems"]) > 0.55 for s in selected):
                return False
            if c.get("cont_bonus"):
                # at most two continuation sentences, and never a word-for-word rerun of the lead
                return True
            if not strict:
                return True
            same_chunk = sum(1 for s in selected if s["chunk"]["chunk_id"] == c["chunk"]["chunk_id"])
            if c["chunk"]["chunk_id"] == top_sent["chunk"]["chunk_id"]:
                if same_chunk >= 2:
                    return False
            elif same_chunk >= 1:
                return False
            same_sec = sum(1 for s in selected if s["chunk"]["section"] == c["chunk"]["section"])
            if same_sec >= 3:
                return False
            return True

        if intent == "compare" and len(entity_stems) == 2:
            # Prefer a single sentence that contrasts both sides ("X is ..., while Y is ...")
            contrast_pool = [
                c for c in cands
                if all(_entity_match(c["text"], es) for es in entity_stems)
                and c["score"] >= top_sent["score"] * 0.70
                and re.search(r"\b(while|whereas|but|however|unlike|rather than|in contrast|versus)\b|;", c["text"], re.IGNORECASE)
            ]
            if contrast_pool:
                contrast_pool.sort(key=lambda c: (
                    -1 if _definition_strength(c["text"], focus_list) > 0 else 0,
                    -c["score"],
                ))
                selected = [contrast_pool[0]]
            else:
                # Pick the best statement for each side of the comparison
                side_best: list[dict[str, Any] | None] = []
                for es in entity_stems:
                    pool = [c for c in cands if _entity_match(c["text"], es) and c["score"] >= top_sent["score"] * 0.42]
                    side_best.append(pool[0] if pool else None)
                if side_best[0] and side_best[1] and side_best[0] is not side_best[1]:
                    selected = [side_best[0], side_best[1]]
                else:
                    selected = [top_sent]
        else:
            selected = [top_sent]

        threshold = top_sent["score"] * (0.56 if intent in ("definition", "general") else 0.50)
        threshold = max(threshold, 0.30)
        for strict in (True, False):
            for c in cands:
                if len(selected) >= 1 + max_points:
                    break
                if any(c is s for s in selected):
                    continue
                eff = c["score"] - 0.03 * sum(1 for s in selected if s["chunk"]["section"] == c["chunk"]["section"])
                if eff < threshold:
                    continue
                if not can_add(c, strict):
                    continue
                selected.append(c)
            if len(selected) >= 3:
                break
        # Ensure both sides of a compare question are covered even if slightly below threshold
        if intent == "compare" and entity_stems:
            for es in entity_stems:
                if not any(_entity_match(s["text"], es) for s in selected):
                    pool = [c for c in cands if _entity_match(c["text"], es) and not any(c is s for s in selected)]
                    if pool:
                        selected.append(pool[0])
        # Order points: for compare keep side coverage first; otherwise preserve relevance order
        lead = selected[0]
        points = selected[1:1 + max_points]

        # ---- Package answer units + citations ------------------------------------------
        citations: list[dict[str, Any]] = []
        cite_by_chunk: dict[str, dict[str, Any]] = {}

        def cite(c: dict[str, Any]) -> int:
            ch = c["chunk"]
            cid = ch["chunk_id"]
            existing = cite_by_chunk.get(cid)
            if existing is not None:
                if c["text"] not in existing["quotes"]:
                    existing["quotes"].append(c["text"])
                return existing["n"]
            n = len(citations) + 1
            entry = {
                "n": n, "chunk_id": cid, "doc_id": ch["doc_id"], "doc_title": ch["doc_title"],
                "doc_short": ch["doc_short"], "page": ch["page"], "section": ch["section"],
                "quote": c["text"], "quotes": [c["text"]],
                "score": round(float(ch["score"]), 4),
                "accent": ch.get("accent", "#2743F0"),
            }
            citations.append(entry)
            cite_by_chunk[cid] = entry
            return n

        lead_unit = {"text": lead["text"], "citations": [cite(lead)]}
        point_units: list[dict[str, Any]] = []
        for c in points:
            point_units.append({"text": c["text"], "citations": [cite(c)]})

        # Confidence score (calibrated blend of lexical evidence, coverage, sentence similarity)
        raw_lex = float(top_chunk.get("lexical", 0.0))
        best_sent = lead
        evidence = (
            0.30 * min(1.0, raw_lex / 0.42)
            + 0.25 * min(1.0, top_cov / 0.75)
            + 0.25 * min(1.0, best_sent["sim_raw"] / 0.48)
            + 0.20 * min(1.0, float(top_chunk["score"]) / 0.72)
        )
        evidence = max(0.0, min(1.0, evidence))
        if evidence >= 0.62:
            label = "Strong"
        elif evidence >= 0.40:
            label = "Moderate"
        else:
            label = "Weak"

        sections_seen: list[str] = []
        for c in selected:
            sec = c["chunk"]["section"]
            if sec not in sections_seen:
                sections_seen.append(sec)
        follow_ups = self._follow_ups(sections_seen, doc_ids, points)

        total_ms = (time.perf_counter() - t0) * 1000
        docs_used = sorted({c["doc_short"] for c in citations})
        searched = (sum(1 for c in self.index.chunks if c.get("doc_id") in set(doc_ids))
                    if doc_ids else self.index.n_chunks)
        answer = {
            "id": uuid.uuid4().hex[:12], "question": q, "found": True,
            "lead": lead_unit, "points": point_units,
            "citations": citations,
            "confidence": {
                "label": label, "score": round(evidence, 3),
                "coverage": round(top_cov, 3),
            },
            "intent": intent,
            "entities": entities,
            "sections": sections_seen,
            "follow_ups": follow_ups,
            "meta": {
                "retrieval_ms": round(retrieval_ms, 1),
                "total_ms": round(total_ms, 1),
                "searched": searched,
                "passages_considered": len(chunks),
                "citations": len(citations),
                "docs_used": docs_used,
                "engine": "BM25 + TF-IDF + LSA embeddings",
            },
        }
        answer["plain_text"] = self._plain_text(answer)
        return answer

    # ------------------------------------------------------------------ helpers
    def _unsupported_tech(self, q: str, vocab: set[str] | None = None) -> str | None:
        """Return a technology term in the question that no in-scope passage covers, if any."""
        m = _TECH_RE.search(q)
        if not m:
            return None
        if vocab is None:
            vocab = getattr(self.index, "vocab_stems", None) or set()
        for mm in _TECH_RE.finditer(q):
            term = normalize_ws(mm.group(0).lower())
            stems = [s for s in (stem(t) for t in tokenize(term)) if s]
            if not stems:
                continue
            if len(stems) == 1:
                if stems[0] not in vocab:
                    return term
            elif not any(all(s in ss for s in stems) for ss in self.index.stem_sets):
                return term
        return None

    def _plain_text(self, ans: dict[str, Any]) -> str:
        def marks(nums: list[int]) -> str:
            return " " + "".join(f"[{n}]" for n in nums) if nums else ""
        parts = [ans["lead"]["text"] + marks(ans["lead"]["citations"])]
        for p in ans["points"]:
            parts.append("• " + p["text"] + marks(p["citations"]))
        parts.append("")
        parts.append("Sources")
        for c in ans["citations"]:
            parts.append(f"[{c['n']}] {c['doc_title']} — p. {c['page']} · {c['section']} — “{truncate_words(c['quote'], 22)}”")
        return "\n".join(parts)

    def _follow_ups(self, sections: list[str], doc_ids: list[str] | None,
                    selected: list[dict[str, Any]]) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        if sections:
            s = sections[0]
            out.append({"text": f"Quiz me on {s}", "action": "quiz", "topic": s})
            if len(sections) > 1:
                out.append({"text": f"How does {sections[1]} connect to {s}?", "action": "ask"})
            out.append({"text": f"Give a worked example of {s}", "action": "ask"})
        return out[:3]

    def _suggestion_questions(self, doc_ids: list[str] | None) -> list[str]:
        # None = no scope known (use the whole shelf); [] = nothing in scope, so suggest nothing.
        allowed = None if doc_ids is None else set(doc_ids)
        seen: list[str] = []
        for c in self.index.chunks:
            if allowed is not None and c["doc_id"] not in allowed:
                continue
            if c.get("is_review"):
                continue
            sec = c.get("section", "")
            if sec and sec not in seen:
                seen.append(sec)
            if len(seen) >= 4:
                break
        return [f"Summarize {s}" for s in seen] or ["Upload a PDF or paste your notes to get started."]

    def _not_found(self, question: str, message: str, suggestions: list[str], t0: float) -> dict[str, Any]:
        return {
            "id": uuid.uuid4().hex[:12], "question": question, "found": False,
            "message": message, "lead": None, "points": [], "citations": [],
            "confidence": {"label": "None", "score": 0.0, "coverage": 0.0},
            "follow_ups": [], "suggestions": suggestions,
            "meta": {
                "retrieval_ms": round((time.perf_counter() - t0) * 1000, 1),
                "total_ms": round((time.perf_counter() - t0) * 1000, 1),
                "searched": self.index.n_chunks, "passages_considered": 0,
                "citations": 0, "docs_used": [], "engine": "BM25 + TF-IDF + LSA embeddings",
            },
            "plain_text": message,
        }
