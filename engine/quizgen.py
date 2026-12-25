"""Deterministic exam generation from indexed notes.

Produces grounded multiple-choice, true/false and short-answer questions. Every question keeps
its citation (document, page, section, source sentence), explanation and rubric for grading.
"""
from __future__ import annotations

import random
import re
import uuid
from collections import Counter, defaultdict
from datetime import datetime, timezone
from typing import Any

from .concepts import (
    extract_concepts, extract_fact_sentences, extract_keyphrases,
)
from .textutil import (
    STOPWORDS, is_meta_sentence, normalize_key, normalize_ws, split_sentences,
    stem_tokens, tokenize, truncate_words,
)

GENERIC_WORDS = {
    "model", "models", "method", "methods", "algorithm", "algorithms", "function", "functions",
    "value", "values", "problem", "problems", "system", "systems", "data", "result", "results",
    "process", "approach", "technique", "way", "idea", "goal", "objective", "example", "case",
    "step", "steps", "part", "type", "types", "form", "set", "number", "term", "note", "reason",
    "answer", "solution", "rule", "principle", "task", "tasks", "point", "points", "level", "levels",
    "input", "output", "layer", "layers", "network", "networks", "feature", "features", "class",
    "classes", "label", "labels", "section", "lecture", "chapter", "thing", "things", "word",
    "words", "time", "times", "practice", "overview", "summary", "introduction", "takeaways",
    "key", "error", "errors", "loss", "training", "test", "validation", "review", "quiz", "exam",
    "student", "students", "course", "used", "using", "use", "uses", "called", "known", "also",
    "often", "simply", "means", "refers", "defined", "describes", "denotes", "give", "gives",
    "make", "makes", "made", "take", "takes", "need", "needs", "want", "wants", "see", "seen",
    "show", "shows", "shown", "find", "finds", "found", "help", "helps", "work", "works",
    "allow", "allows", "require", "requires", "provide", "provides", "consider", "consists",
}

DEFINITION_STOP = {
    "is", "are", "was", "were", "be", "been", "being", "refers", "refer", "means", "denotes",
    "describes", "defined", "called", "known", "also", "often", "simply", "the", "a", "an",
}


# ---------------------------------------------------------------------------
# Bank building
# ---------------------------------------------------------------------------

def build_banks(chunks: list[dict[str, Any]], extra_chunks: list[dict[str, Any]] | None = None,
                seed: int | None = None) -> dict[str, Any]:
    rng = random.Random(seed)
    keyphrases = extract_keyphrases(chunks)
    concepts = extract_concepts(chunks, keyphrases)
    facts = extract_fact_sentences(chunks, concepts, keyphrases)
    # Global pool for plausible distractors (may include docs outside the current filter)
    gchunks = extra_chunks or chunks
    g_keyphrases = keyphrases if extra_chunks is None else extract_keyphrases(gchunks)
    g_concepts = concepts if extra_chunks is None else extract_concepts(gchunks, g_keyphrases)
    # Merge concepts (selected first, then extra)
    concept_by_key: dict[str, dict[str, Any]] = {}
    for c in g_concepts + concepts:
        concept_by_key.setdefault(c["term_key"], c)
    # Merge keyphrase displays
    kp_by_key: dict[str, dict[str, Any]] = {}
    for kp in g_keyphrases + keyphrases:
        if kp["key"] not in kp_by_key:
            kp_by_key[kp["key"]] = kp
    return {
        "rng": rng, "keyphrases": keyphrases, "concepts": concepts, "facts": facts,
        "all_keyphrases": list(kp_by_key.values()), "all_concepts": list(concept_by_key.values()),
        "chunks": chunks,
    }


# ---------------------------------------------------------------------------
# Term helpers
# ---------------------------------------------------------------------------

def _term_key(s: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9\-\s]", " ", (s or "").lower())).strip()


def _mentioned(term: str, text: str) -> bool:
    """Whole-phrase, case-insensitive mention check."""
    k = _term_key(term)
    if not k:
        return False
    return re.search(r"(?<![a-z0-9])" + re.escape(k) + r"(?![a-z0-9])", " " + _term_key(text) + " ", re.IGNORECASE) is not None


def _key_subsumes(a: str, b: str) -> bool:
    ka, kb = _term_key(a), _term_key(b)
    if not ka or not kb:
        return True
    if ka in kb or kb in ka:
        return True
    ta, tb = set(ka.split()), set(kb.split())
    if not ta or not tb:
        return True
    return len(ta & tb) / min(len(ta), len(tb)) >= 0.999 and len(ta) <= 2


def _friendly_case(display: str, sentence_initial: bool = False, was_lower: bool = False) -> str:
    d = display.strip()
    if not d:
        return d
    has_caps = any(c.isupper() for c in d[1:]) or any(c.isdigit() for c in d)
    if not sentence_initial and was_lower and not has_caps:
        d = d[0].lower() + d[1:]
    return d


def _replace_term(sentence: str, term: str, replacement: str) -> str | None:
    """Replace a whole-phrase term occurrence, preserving rough casing."""
    pat = re.compile(r"(?<![A-Za-z0-9])" + re.escape(term) + r"(?![A-Za-z0-9])", re.IGNORECASE)
    m = pat.search(sentence)
    if not m:
        return None
    orig = m.group(0)
    at_start = m.start() == 0 or (m.start() > 0 and sentence[m.start() - 1] in ".!?")
    was_lower = orig[:1].islower() and not orig.isupper()
    rep = _friendly_case(replacement, sentence_initial=at_start, was_lower=was_lower)
    # If original was plural and replacement ends without s, keep grammar simple by skipping mismatch
    if orig.lower().endswith("s") and not replacement.lower().endswith("s") and not any(c.isupper() for c in replacement) and len(orig.split()) == 1 and len(replacement.split()) == 1:
        rep_pl = rep + "s"
        if not at_start and was_lower:
            rep_pl = rep_pl[0].lower() + rep_pl[1:]
        rep = rep_pl
    return sentence[:m.start()] + rep + sentence[m.end():]


def _distractor_terms(correct: dict[str, Any], excluded_text: str, banks: dict[str, Any], rng: random.Random,
                      how_many: int = 3, concept_pool: list[dict[str, Any]] | None = None) -> list[str] | None:
    """Pick plausible term distractors related to the correct concept/term."""
    correct_key = _term_key(correct.get("term") or correct.get("key") or "")
    correct_def = correct.get("definition") or correct.get("text") or ""
    c_stems = set(stem_tokens(correct_def))
    c_tokens = set(correct_key.split())
    c_doc = correct.get("doc_id")
    c_section = correct.get("section", "")

    concept_pool = concept_pool if concept_pool is not None else banks["all_concepts"]
    candidates: list[tuple[float, str, str]] = []
    seen_keys: set[str] = set()

    for c in concept_pool:
        k = c["term_key"]
        if k == correct_key or k in seen_keys:
            continue
        if _key_subsumes(k, correct_key):
            continue
        if _mentioned(k, excluded_text) or _mentioned(correct_key, k) or _mentioned(k, correct_key):
            continue
        if len(k) < 3 or len(k) > 52:
            continue
        d_stems = set(stem_tokens(c.get("definition", "")))
        jac = len(c_stems & d_stems) / max(1, len(c_stems | d_stems))
        tok_overlap = (len(c_tokens & set(k.split())) / max(1, len(c_tokens | set(k.split())))) if c_tokens else 0.0
        sim = 0.55 * jac + 0.25 * tok_overlap
        if c_doc and c.get("doc_id") == c_doc:
            sim += 0.30
        if c.get("section") == c_section:
            sim += 0.10
        if len(c["term"].split()) > 1:
            sim += 0.05
        sim += rng.uniform(0.0, 0.18)
        candidates.append((sim, c["term"], k))
        seen_keys.add(k)

    # Also allow strong multi-word keyphrases / section terms if concept pool is small
    if len(candidates) < how_many:
        for kp in banks["all_keyphrases"]:
            k = kp["key"]
            if k == correct_key or k in seen_keys or kp.get("words", 1) < 2:
                continue
            if _key_subsumes(k, correct_key) or _mentioned(k, excluded_text):
                continue
            if len(k) > 46:
                continue
            jac = len(c_stems & set(stem_tokens(kp["display"]))) / max(1, len(c_stems | set(stem_tokens(kp["display"]))))
            sim = 0.25 + 0.5 * jac + (0.25 if kp.get("in_heading") else 0.0) + rng.uniform(0.0, 0.2)
            candidates.append((sim, kp["display"], k))
            seen_keys.add(k)
        # Last resort: section names
        secs = []
        for c in banks["chunks"]:
            sec = c.get("section", "")
            if sec and not c.get("is_review") and sec not in secs:
                secs.append(sec)
        for sec in secs:
            k = _term_key(sec)
            if len(sec.split()) > 5 or len(k) < 4 or k in seen_keys or _key_subsumes(k, correct_key):
                continue
            if _mentioned(k, excluded_text) or _mentioned(correct_key, k):
                continue
            candidates.append((0.15 + rng.uniform(0.0, 0.15), sec, k))
            seen_keys.add(k)

    if len(candidates) < how_many:
        return None
    candidates.sort(key=lambda x: -x[0])
    # Sample from the top 7 for variety while keeping plausibility
    top = candidates[: max(how_many, 7)]
    chosen: list[str] = []
    # Prefer the top-scoring candidate, then sample the rest
    first = top[0]
    chosen.append(first[1])
    used_keys = {first[2]}
    rest = top[1:]
    rng.shuffle(rest)
    # Walk from highest remaining to keep quality, with jitter already baked in
    rest.sort(key=lambda x: -x[0])
    # Choose among the next 6 randomly for variety
    pool = rest[:6]
    rng.shuffle(pool)
    pool.sort(key=lambda x: -x[0] + rng.uniform(0, 0.12))
    for _, disp, k in pool:
        if k in used_keys:
            continue
        if any(_key_subsumes(k, uk) for uk in used_keys):
            continue
        chosen.append(disp)
        used_keys.add(k)
        if len(chosen) >= how_many:
            break
    return chosen if len(chosen) >= how_many else None


# ---------------------------------------------------------------------------
# MCQ builders
# ---------------------------------------------------------------------------

def _definition_clue(term: str, definition: str) -> str | None:
    """Strip the term name from its definition sentence to form a 'which concept?' clue."""
    d = normalize_ws(definition)
    tk = _term_key(term)
    if not tk or len(d.split()) > 42:
        return None
    # Remove a leading mention of the term (optionally preceded by The/A/An)
    pat = re.compile(
        r"^(?:(?:The|A|An)\s+)?" + re.escape(term) +
        r"\b(?:\s*\([A-Za-z0-9][A-Za-z0-9\-\s]{0,14}\))?\s*"
        r"(?:,\s*(?:also\s+)?(?:called|known\s+as|or)\s+[^,.;]{1,46}[,;]?\s*)?"
        r"(?:is\s+defined\s+as|are\s+defined\s+as|refers\s+to|refer\s+to|means|denotes|describes|is|are)\s+",
        re.IGNORECASE,
    )
    m = pat.match(d)
    rest = ""
    if m:
        rest = d[m.end():].strip()
    else:
        # fallback: remove the first occurrence of the term only if it is in the first 6 words
        pos = d.lower().find(term.lower())
        if 0 <= pos <= 48:
            after = d[pos + len(term):]
            after = re.sub(r"^\s*(?:\([A-Za-z0-9][A-Za-z0-9\-\s]{0,14}\))?\s*(?:,\s*(?:also\s+)?(?:called|known\s+as|or)\s+[^,.;]{1,46}[,;]?)?\s*(?:is|are|refers to|means|describes|denotes)\s+", "", after, flags=re.IGNORECASE)
            if after != d[pos + len(term):]:
                rest = (d[:pos] + after).strip()
    if not rest:
        return None
    rest = rest.strip(" ,;:-")
    # Clue must not give away the answer
    if _mentioned(term, rest) or len(rest.split()) < 5:
        return None
    # Reject clues that are sentence fragments of a list
    if rest.startswith(("that ", "which ", "where ")):
        return None
    rest = rest[0].upper() + rest[1:]
    if not rest.endswith((".", "!", "?")):
        rest += "."
    if len(rest.split()) > 38:
        return None
    return rest


def _make_mcq_from_concept(c: dict[str, Any], banks: dict[str, Any], rng: random.Random,
                           selected_concepts: list[dict[str, Any]]) -> dict[str, Any] | None:
    clue = _definition_clue(c["term"], c["definition"])
    if not clue:
        return None
    defn = c["definition"]
    if any(w in defn.lower().split() for w in ("you", "your", "we", "our")):
        # definitions written in second person read oddly as clues
        if len(defn.split()) > 3 and re.search(r"\b(you|your|we|our)\b", defn, re.IGNORECASE):
            return None
    distractors = _distractor_terms(c, clue, banks, rng, 3, selected_concepts + banks["all_concepts"])
    if not distractors:
        return None
    options_text = [c["term"]] + distractors[:3]
    rng.shuffle(options_text)
    letters = ["A", "B", "C", "D"]
    options = [{"id": letters[i], "text": t} for i, t in enumerate(options_text)]
    correct_id = next(o["id"] for o in options if o["text"] == c["term"])
    prompt = "Which concept is best described by this statement?\n“" + clue + "”"
    words = len(clue.split())
    quality = 3.25 + 0.18 * float(c.get("_score", 0.0)) + (0.35 if 12 <= words <= 31 else 0.0) + (0.15 if clue.startswith(("A ", "An ", "The ")) else 0.0)
    return {
        "type": "mcq", "template": "reverse_definition", "prompt": prompt,
        "options": options, "correct": correct_id, "correct_text": c["term"],
        "explanation": f"The statement comes directly from your notes: “{defn}”",
        "citation": _cite(c), "topic": c["section"], "section": c["section"],
        "doc_id": c["doc_id"], "doc_title": c["doc_title"], "doc_short": c["doc_short"],
        "points": 1, "difficulty": "Understand", "quality": round(quality, 3),
        "_key": "mcq:" + c["term_key"], "_chunk": c["chunk_id"],
    }


def _make_cloze_mcq(fact: dict[str, Any], banks: dict[str, Any], rng: random.Random,
                    selected_concepts: list[dict[str, Any]], selected_kps: list[dict[str, Any]],
                    min_quality: float = 0.0) -> dict[str, Any] | None:
    sent = fact["sentence"]
    n_words = len(sent.split())
    if n_words < 8 or n_words > 36:
        return None
    low = sent.lower()
    if _mentioned("figure", sent) or _mentioned("table", sent) or _mentioned("page", sent):
        return None
    # candidate blank terms: concepts first, then multi-word keyphrases
    term_options: list[tuple[int, int, str, str, dict[str, Any] | None]] = []
    section_key = _term_key(fact.get("section", ""))
    for c in selected_concepts + banks["all_concepts"]:
        t = c["term"]
        if len(t) > 42 or _term_key(t) == section_key:
            continue
        if _mentioned(t, sent):
            term_options.append((len(t.split()) * 20 + len(t), 2, t, c["term_key"], c))
    for kp in selected_kps + banks["all_keyphrases"]:
        if kp.get("words", 1) < 2 or len(kp["key"]) > 40:
            continue
        if _mentioned(kp["display"], sent):
            term_options.append((kp["words"] * 10 + len(kp["key"]), 1, kp["display"], kp["key"], None))
    if not term_options:
        return None
    # Deduplicate by term key, keep highest priority
    uniq: dict[str, tuple[int, int, str, str, dict[str, Any] | None]] = {}
    for item in sorted(term_options, key=lambda x: (-x[0], -x[1])):
        uniq.setdefault(item[3], item)
    ordered = sorted(uniq.values(), key=lambda x: (-x[0], -x[1]))

    # Prefer terms whose removal leaves good context, appears once, and belongs to the concept bank
    chosen = None
    for prio, kind, term, key, concept in ordered[:8]:
        mentions = len(re.findall(r"(?<![A-Za-z0-9])" + re.escape(term) + r"(?![A-Za-z0-9])", sent, re.IGNORECASE))
        if mentions != 1:
            continue
        blanked = re.sub(r"(?<![A-Za-z0-9])" + re.escape(term) + r"(?![A-Za-z0-9])", "______", sent, count=1, flags=re.IGNORECASE)
        remaining = len(blanked.replace("______", " ").split())
        if remaining < 5:
            continue
        # Avoid blanks where the answer is inferable from a direct appositive already in the sentence
        after = sent.lower().split(term.lower(), 1)[-1][:60]
        if re.match(r"^\s*(?:—|-|,)\s*(?:also\s+)?(?:called|known as|i\.e\.)", after):
            continue
        chosen = (term, key, concept, blanked)
        break
    if not chosen:
        return None
    term, key, concept, blanked = chosen
    pseudo = concept or {
        "term": term, "term_key": key, "definition": sent, "doc_id": fact["doc_id"],
        "section": fact["section"],
    }
    excluded = blanked
    distractors = _distractor_terms(pseudo, excluded, banks, rng, 3, selected_concepts + banks["all_concepts"])
    if not distractors:
        return None
    # avoid distractors that are substrings/superstrings of the answer
    distractors = [d for d in distractors if not _key_subsumes(d, term)]
    if len(distractors) < 3:
        return None
    options_text = [term] + distractors[:3]
    rng.shuffle(options_text)
    letters = ["A", "B", "C", "D"]
    options = [{"id": letters[i], "text": t} for i, t in enumerate(options_text)]
    correct_id = next(o["id"] for o in options if o["text"] == term)
    prompt = "Which term correctly completes this statement from your notes?\n“" + blanked + "”"
    rem_words = len(blanked.replace("______", " ").split())
    quality = (
        2.65 + 0.26 * float(fact["score"]) + (0.38 if len(term.split()) >= 2 else 0.0)
        + (0.22 if 12 <= rem_words <= 27 else -0.1) + (0.12 if not blanked.startswith("______") else 0.0)
    )
    q = {
        "type": "mcq", "template": "cloze", "prompt": prompt, "options": options,
        "correct": correct_id, "correct_text": term,
        "explanation": f"The complete statement reads: “{sent}”",
        "citation": _cite(fact), "topic": fact["section"], "section": fact["section"],
        "doc_id": fact["doc_id"], "doc_title": fact["doc_title"], "doc_short": fact["doc_short"],
        "points": 1, "difficulty": "Recall", "quality": round(quality, 3),
        "_key": "mcq:" + key, "_chunk": fact["chunk_id"],
    }
    if q["quality"] < min_quality:
        return None
    return q


# ---------------------------------------------------------------------------
# True / False
# ---------------------------------------------------------------------------

_ANTONYM_PAIRS = [
    ("increases", "decreases"), ("increase", "decrease"), ("increasing", "decreasing"),
    ("maximizes", "minimizes"), ("maximize", "minimize"), ("larger", "smaller"),
    ("largest", "smallest"), ("higher", "lower"), ("highest", "lowest"),
    ("positive", "negative"), ("always", "never"), ("before", "after"),
    ("faster", "slower"), ("stronger", "weaker"), ("more", "less"),
    ("greater", "smaller"), ("wider", "narrower"), ("earlier", "later"),
]


def _mutate_number(sentence: str, rng: random.Random) -> str | None:
    # Percentages first
    for m in re.finditer(r"\b(\d+(?:\.\d+)?)\s*%", sentence):
        n = float(m.group(1))
        alts = []
        for cand in (n - 15, n + 15, n * 0.5, n * 1.5, 100 - n):
            if 5 <= cand <= 95 and abs(cand - n) >= 5:
                alts.append(round(cand, 1))
        if alts:
            alt = rng.choice(alts)
            alt_s = str(int(alt)) if alt == int(alt) else str(alt)
            new = sentence[:m.start(1)] + alt_s + sentence[m.end(1):]
            if new != sentence:
                return new
    # Decimals such as 0.9, 0.999, 0.5, 0.01
    dec_alt = {
        0.999: [0.9, 0.99], 0.99: [0.9, 0.5], 0.9: [0.5, 0.7], 0.5: [0.1, 0.25],
        0.25: [0.5, 0.75], 0.1: [0.5, 0.2], 0.01: [0.1, 0.001], 0.001: [0.01, 0.1],
        0.75: [0.25, 0.5], 0.8: [0.2, 0.5], 0.2: [0.8, 0.5], 0.05: [0.5, 0.1],
    }
    for m in re.finditer(r"(?<![\d.])(0\.\d+)(?![\d])", sentence):
        n = float(m.group(1))
        alts = dec_alt.get(n)
        if not alts:
            alt = 0.5 if abs(n - 0.5) > 0.1 else 0.1
            alts = [alt]
        alt = rng.choice(alts)
        new = sentence[:m.start(1)] + str(alt) + sentence[m.end(1):]
        if new != sentence:
            return new
    # Integers (skip years and likely course codes / ranges like 1 and 0)
    for m in re.finditer(r"(?<![\w.])(\d{1,3})(?![\w.])", sentence):
        if m.start() > 0 and sentence[m.start() - 1] in "-–—/":
            continue
        n = int(m.group(1))
        if n in (0, 1, 2024, 2025, 2026) or 1900 <= n <= 2099:
            continue
        alts = []
        for cand in (n * 2, n // 2, n + 3, n * 3, max(2, n - 4)):
            if 2 <= cand <= 999 and cand != n and cand not in alts:
                alts.append(cand)
        if not alts:
            continue
        alt = rng.choice(alts)
        new = sentence[:m.start(1)] + str(alt) + sentence[m.end(1):]
        if new != sentence:
            return new
    return None


def _make_false_statement(sentence: str, fact: dict[str, Any], banks: dict[str, Any],
                          selected_concepts: list[dict[str, Any]], rng: random.Random) -> dict[str, Any] | None:
    low = sentence.lower()
    # 1) Swap a concept / multi-word term for a plausible related term
    concepts_in_sent: list[tuple[int, dict[str, Any]]] = []
    for c in selected_concepts + banks["all_concepts"]:
        t = c["term"]
        if len(t) < 3 or len(t) > 44:
            continue
        if _mentioned(t, sentence) and not _mentioned("figure", t) and not _mentioned("table", t):
            # prefer multi-word terms and real concepts
            prio = len(t.split()) * 10 + len(t) - (5 if t.lower() in GENERIC_WORDS else 0)
            concepts_in_sent.append((prio, c))
    # Prefer unique terms, longest first
    seen_terms: set[str] = set()
    concepts_in_sent.sort(key=lambda x: (-x[0], x[1]["term"]))
    for _, c in concepts_in_sent:
        t = c["term"]
        if t.lower() in seen_terms:
            continue
        seen_terms.add(t.lower())
        # Swapping a term that is followed by an alias like "(ridge)" or "— lasso" produces a
        # contradictory statement that is confusing rather than instructive.
        if re.search(r"(?<![A-Za-z0-9])" + re.escape(t) + r"(?![A-Za-z0-9])\s*(?:\(|—|–)", sentence, re.IGNORECASE):
            continue
        others = [d for d in _distractor_terms(c, sentence, banks, rng, 3, selected_concepts + banks["all_concepts"]) or [] if not _key_subsumes(d, t)]
        if not others:
            continue
        # Prefer a distractor with a similar shape (word count) so the mutation reads naturally
        t_words = len(t.split())
        same_shape = [d for d in others if len(d.split()) == t_words]
        rep_term = rng.choice(same_shape[:2] if same_shape else others[:2])
        mutated = _replace_term(sentence, t, rep_term)
        if not mutated or mutated == sentence:
            continue
        if len(mutated.split()) < 6:
            continue
        # Guard against accidentally stating another true relationship? Keep; explanation cites source.
        return {"text": mutated, "kind": "term_swap", "detail": {"from": t, "to": rep_term}, "bonus": 0.55}

    # 2) Mutate a number
    num = _mutate_number(sentence, rng)
    if num and num != sentence:
        return {"text": num, "kind": "number_swap", "detail": {}, "bonus": 0.4}

    # 3) Antonym swap
    for a, b in _ANTONYM_PAIRS:
        for src, dst in ((a, b), (b, a)):
            if re.search(r"\b" + src + r"\b", low) and not re.search(r"\b" + dst + r"\b", low):
                new_sent = re.sub(r"\b" + src + r"\b", dst, sentence, count=1, flags=re.IGNORECASE)
                if new_sent != sentence and not new_sent.lower().startswith(("the " + dst,)):
                    return {"text": new_sent, "kind": "antonym", "detail": {"from": src, "to": dst}, "bonus": 0.25}

    # 4) Insert 'not' after a suitable auxiliary
    if not re.search(r"\bnot\b|\bnever\b|\bno\b", low):
        m = re.search(r"\b(is|are|was|were|can|could|will|would|must|should|does|do)\s+(?!called\b|known\b|named\b|also\b)(?=[a-z])", sentence)
        if m:
            new_sent = sentence[:m.end()] + "not " + sentence[m.end():]
            if 8 <= len(new_sent.split()) <= 36:
                return {"text": new_sent, "kind": "negation", "detail": {}, "bonus": 0.2}
    return None


def _make_tf_candidate(fact: dict[str, Any], banks: dict[str, Any], selected_concepts: list[dict[str, Any]],
                       rng: random.Random, want_false: bool, min_score: float = 0.0) -> dict[str, Any] | None:
    sent = fact["sentence"]
    n = len(sent.split())
    if n < 8 or n > 36:
        return None
    if fact["score"] < min_score:
        return None
    low = sent.lower()
    if any(x in low for x in (" for example", "for instance", "in this lecture", "this section", "you ", "your ", "we ", "our ")):
        return None
    if _mentioned("figure", sent) or _mentioned("table", sent):
        return None
    base_q = 2.25 + 0.24 * float(fact["score"]) + (0.2 if 11 <= n <= 28 else 0.0)
    if not want_false:
        return {
            "type": "truefalse", "template": "true_statement",
            "prompt": "True or false?\n“" + sent + "”",
            "options": [{"id": "true", "text": "True"}, {"id": "false", "text": "False"}],
            "correct": "true", "correct_text": "True",
            "explanation": f"True. Your notes state: “{sent}”",
            "citation": _cite(fact), "topic": fact["section"], "section": fact["section"],
            "doc_id": fact["doc_id"], "doc_title": fact["doc_title"], "doc_short": fact["doc_short"],
            "points": 1, "difficulty": "Recall", "quality": round(base_q, 3),
            "_key": "tf:true:" + fact["chunk_id"] + ":" + str(fact.get("sentence_index", 0)),
            "_chunk": fact["chunk_id"],
        }
    mut = _make_false_statement(sent, fact, banks, selected_concepts, rng)
    if not mut:
        return None
    quality = base_q + mut["bonus"] - 0.15
    return {
        "type": "truefalse", "template": "false_statement",
        "prompt": "True or false?\n“" + mut["text"] + "”",
        "options": [{"id": "true", "text": "True"}, {"id": "false", "text": "False"}],
        "correct": "false", "correct_text": "False",
        "explanation": f"False. Your notes actually say: “{sent}”",
        "citation": _cite(fact), "topic": fact["section"], "section": fact["section"],
        "doc_id": fact["doc_id"], "doc_title": fact["doc_title"], "doc_short": fact["doc_short"],
        "points": 1, "difficulty": "Understand", "quality": round(quality, 3),
        "mutation": mut["kind"], "original_statement": sent,
        "_key": "tf:false:" + fact["chunk_id"] + ":" + str(fact.get("sentence_index", 0)),
        "_chunk": fact["chunk_id"],
    }


# ---------------------------------------------------------------------------
# Short answer
# ---------------------------------------------------------------------------

def _key_points(term: str, reference: str, banks: dict[str, Any], selected_kps: list[dict[str, Any]]) -> list[str]:
    tk = _term_key(term)
    term_words = set(tk.split())
    rlow = reference.lower()
    points: list[str] = []

    def add(p: str):
        p = normalize_ws(p).strip(" .,;:-")
        if not p or len(p) < 3:
            return
        pk = _term_key(p)
        if pk == tk or pk in term_words:
            return
        for ex in points:
            ek = _term_key(ex)
            if pk == ek or pk in ek or ek in pk:
                return
        points.append(p)

    # 1) Domain keyphrases present in the reference (not the target itself)
    for kp in selected_kps + banks["all_keyphrases"]:
        if kp.get("words", 1) < 2:
            continue
        if kp["key"] == tk or _key_subsumes(kp["key"], tk) or _key_subsumes(tk, kp["key"]):
            continue
        if _mentioned(kp["display"], reference):
            # skip phrases that are just the target term repeated with a prefix
            words = kp["key"].split()
            if sum(1 for w in words if w in term_words) >= len(words) - 1:
                continue
            add(kp["display"])
        if len(points) >= 3:
            break
    # 2) Other concept terms from the reference
    for c in banks["all_concepts"]:
        if len(points) >= 3:
            break
        t = c["term"]
        if _key_subsumes(c["term_key"], tk) or _key_subsumes(tk, c["term_key"]):
            continue
        if _mentioned(t, reference) and len(t.split()) >= 1 and t.lower() not in GENERIC_WORDS and len(t) > 3:
            add(t)
    # 3) Significant content unigrams from the reference, in order of appearance
    seen: set[str] = set()
    weak_words = {
        "applied", "applies", "used", "uses", "using", "given", "gives", "made", "makes", "based",
        "taken", "known", "called", "shown", "seen", "said", "done", "having", "being", "becomes",
        "allows", "helps", "works", "needs", "wants", "comes", "goes", "lets", "keeps", "found",
        "added", "adds", "means", "refers", "describes", "defined", "denotes", "simply", "often",
        "usually", "always", "never", "still", "also", "just", "even", "much", "very", "more",
        "most", "less", "least", "such", "same", "other", "another", "each", "every", "some",
        "many", "both", "either", "neither", "first", "second", "third", "next", "last", "new",
        "good", "bad", "best", "worse", "large", "larger", "small", "smaller", "high", "higher",
        "low", "lower", "positive", "negative", "true", "false", "correct", "single", "multiple",
        "different", "certain", "particular", "general", "common", "simple", "complex", "easy",
        "hard", "important", "useful", "possible", "likely", "unlike", "instead", "rather",
        "parameterised", "parameterized", "straight", "strong", "weak", "surface", "reduces",
        "reduce", "improves", "improve", "increases", "increase", "prevents", "prevent",
        "forces", "force", "ensures", "ensure", "represents", "represent",
    }
    for w in re.findall(r"[A-Za-z][A-Za-z0-9\-]+", reference):
        lw = w.lower()
        st = stem_tokens(w)
        st = st[0] if st else lw
        if len(lw) < 4 or lw in STOPWORDS or lw in GENERIC_WORDS or lw in DEFINITION_STOP or lw in weak_words:
            continue
        if lw in term_words or st in seen or any(st == stem_tokens(x)[0] for x in points if x and len(x.split()) == 1):
            continue
        if re.match(r"^\d", lw):
            continue
        seen.add(st)
        add(lw.capitalize() if len(points) == 0 else lw)
        if len(points) >= 4:
            break
    # 4) Numeric values in reference can be key facts
    for num in re.findall(r"\b(?:0\.\d+|\d+(?:\.\d+)?%)\b", reference):
        if len(points) >= 4:
            break
        add(num)
    return points[:4]


def _second_reference_sentence(concept: dict[str, Any], chunks_by_id: dict[str, dict[str, Any]]) -> str | None:
    chunk = chunks_by_id.get(concept["chunk_id"])
    if not chunk:
        return None
    sents = split_sentences(chunk.get("text", ""))
    defn = normalize_ws(concept["definition"])
    for i, s in enumerate(sents):
        if normalize_ws(s) == defn and i + 1 < len(sents):
            nxt = sents[i + 1]
            if (not nxt.rstrip().endswith("?") and not is_meta_sentence(nxt) and len(nxt.split()) >= 6
                    and not re.match(r"^(we|our|this|these|they|it|that|those|in practice|for example|for instance)\b", nxt.strip(), re.IGNORECASE)):
                return nxt
    return None


def _make_short_answer(c: dict[str, Any], banks: dict[str, Any], rng: random.Random,
                       selected_kps: list[dict[str, Any]], chunks_by_id: dict[str, dict[str, Any]],
                       index_counter: int = 0, fallback_section: dict[str, Any] | None = None) -> dict[str, Any] | None:
    if fallback_section is not None:
        term = fallback_section["section"]
        sents = fallback_section["sentences"]
        reference = " ".join(sents[:2])
        kps = _key_points(term, reference, banks, selected_kps)
        if len(kps) < 2:
            kps = kps + ["core idea", "source detail"][: max(0, 2 - len(kps))]
        prompt = f"Summarize the key idea of “{term}” in two or three sentences."
        cite = _cite(fallback_section["chunk"])
        cite["quote"] = reference
        return {
            "type": "short", "template": "section_summary", "prompt": prompt, "options": None,
            "correct": None, "correct_text": None,
            "reference_answer": reference, "key_points": kps,
            "explanation": f"A strong answer should mention: {', '.join(kps)}. Model answer drawn from {fallback_section['chunk']['doc_short']}, p. {fallback_section['chunk']['page']}.",
            "citation": cite, "topic": fallback_section["chunk"]["section"], "section": fallback_section["chunk"]["section"],
            "doc_id": fallback_section["chunk"]["doc_id"], "doc_title": fallback_section["chunk"]["doc_title"],
            "doc_short": fallback_section["chunk"]["doc_short"], "points": 2, "difficulty": "Apply",
            "quality": 1.4, "_key": "short:section:" + fallback_section["chunk"]["section"], "_chunk": fallback_section["chunk"]["id"],
        }
    term = c["term"]
    defn = normalize_ws(c["definition"])
    second = _second_reference_sentence(c, chunks_by_id)
    reference = defn
    if second and len((defn + " " + second).split()) <= 68:
        reference = defn + " " + second
    kps = _key_points(term, reference, banks, selected_kps)
    # Ensure at least 2 key points for a meaningful rubric
    if len(kps) < 2:
        extra = _key_points(term, defn, banks, selected_kps)
        for e in extra:
            if e not in kps:
                kps.append(e)
    if len(kps) < 2:
        return None
    templates = [
        f"Explain {term} in your own words.",
        f"What is {term}? Describe what it does and why it matters in this topic.",
        f"Define {term} and state its role in “{c['section']}”.",
        f"A classmate missed the lecture on “{c['section']}”. How would you explain {term} to them?",
    ]
    prompt = templates[(index_counter + rng.randrange(0, 2)) % len(templates)]
    quality = 3.0 + 0.18 * float(c.get("_score", 0.0)) + (0.3 if len(defn.split()) >= 12 else 0.0) - (0.4 if len(defn.split()) > 40 else 0.0)
    return {
        "type": "short", "template": "concept_explain", "prompt": prompt, "options": None,
        "correct": None, "correct_text": None,
        "reference_answer": reference, "key_points": kps,
        "explanation": f"A strong answer should mention: {', '.join(kps)}. Model answer drawn from {c['doc_short']}, p. {c['page']}.",
        "citation": _cite(c), "topic": c["section"], "section": c["section"],
        "doc_id": c["doc_id"], "doc_title": c["doc_title"], "doc_short": c["doc_short"],
        "points": 2, "difficulty": "Apply", "quality": round(quality, 3),
        "_key": "short:concept:" + c["term_key"], "_chunk": c["chunk_id"],
    }


def _cite(obj: dict[str, Any]) -> dict[str, Any]:
    return {
        "doc_id": obj["doc_id"], "doc_title": obj.get("doc_title", ""),
        "doc_short": obj.get("doc_short", ""), "page": obj.get("page", 1),
        "section": obj.get("section", ""), "quote": obj.get("definition") or obj.get("sentence", ""),
        "accent": obj.get("accent", "#2743F0"),
    }


# ---------------------------------------------------------------------------
# Diversity-aware selection
# ---------------------------------------------------------------------------

def _pick_diverse(cands: list[dict[str, Any]], count: int, used_chunks: set[str], used_sections: Counter,
                  used_keys: set[str], max_per_section: int = 2) -> list[dict[str, Any]]:
    if count <= 0 or not cands:
        return []
    chosen: list[dict[str, Any]] = []
    local_sections = Counter()
    local_chunks = Counter()
    local_keys: set[str] = set()

    def try_add(c: dict[str, Any], mode: int) -> bool:
        key = c.get("_key", "")
        chunk = c.get("_chunk", "")
        sec = c.get("section", "")
        if key and (key in used_keys or key in local_keys):
            return False
        if mode == 0:
            if chunk in used_chunks or local_chunks[chunk] > 0:
                return False
            if used_sections[sec] + local_sections[sec] >= max_per_section:
                return False
        elif mode == 1:
            if chunk in used_chunks or local_chunks[chunk] > 0:
                return False
            if used_sections[sec] + local_sections[sec] >= max_per_section + 1:
                return False
        elif mode == 2:
            if local_chunks[chunk] >= 1:
                return False
            if used_sections[sec] + local_sections[sec] >= max_per_section + 2:
                return False
        else:
            if local_chunks[chunk] >= 2:
                return False
        local_keys.add(key)
        local_chunks[chunk] += 1
        local_sections[sec] += 1
        chosen.append(c)
        return True

    for mode in (0, 1, 2, 3):
        for c in cands:
            if len(chosen) >= count:
                break
            if any(c is x for x in chosen):
                continue
            try_add(c, mode)
        if len(chosen) >= count:
            break
    for c in chosen:
        used_chunks.add(c.get("_chunk", ""))
        used_sections[c.get("section", "")] += 1
        if c.get("_key"):
            used_keys.add(c["_key"])
    return chosen


# ---------------------------------------------------------------------------
# Public quiz / main generate
# ---------------------------------------------------------------------------

def public_question(q: dict[str, Any]) -> dict[str, Any]:
    cite = q.get("citation") or {}
    return {
        "id": q["id"], "type": q["type"], "type_label": TYPE_LABELS.get(q["type"], q["type"]),
        "topic": q["topic"], "section": q["section"], "prompt": q["prompt"],
        "options": q.get("options") or [], "points": q.get("points", 1),
        "difficulty": q.get("difficulty", "Recall"),
        "source": {
            "doc_id": cite.get("doc_id"), "doc_short": cite.get("doc_short", ""),
            "page": cite.get("page"), "section": cite.get("section", ""),
        },
    }


TYPE_LABELS = {"mcq": "Multiple choice", "truefalse": "True / False", "short": "Short answer"}


def _title_for(mode: str, topics: list[str] | None, source_label: str | None) -> str:
    prefix = "Mock exam" if mode == "mock" else "Practice set"
    if topics:
        if len(topics) == 1:
            t = topics[0]
            if len(t) > 40:
                t = truncate_words(t, 5, "…")
            return f"{prefix} · {t}"
        return f"{prefix} · {len(topics)} focused topics"
    if source_label:
        return f"{prefix} · {source_label}"
    return prefix


def generate_quiz(chunks: list[dict[str, Any]], counts: dict[str, int] | None = None,
                  mode: str = "mock", topics: list[str] | None = None,
                  source_label: str | None = None, extra_chunks: list[dict[str, Any]] | None = None,
                  doc_ids: list[str] | None = None, seed: int | None = None) -> dict[str, Any]:
    counts = counts or {}
    want = {
        "mcq": max(0, int(counts.get("mcq", 5))),
        "truefalse": max(0, int(counts.get("truefalse", 3))),
        "short": max(0, int(counts.get("short", 2))),
    }
    want["mcq"] = min(want["mcq"], 20)
    want["truefalse"] = min(want["truefalse"], 12)
    want["short"] = min(want["short"], 8)
    seed = int(seed) if seed is not None else random.SystemRandom().randrange(1, 10**9)
    rng = random.Random(seed)
    banks = build_banks(chunks, extra_chunks=extra_chunks, seed=seed)
    concepts = banks["concepts"]
    facts = banks["facts"]
    chunks_by_id = {c["id"]: c for c in chunks}

    # Mutable copies with noisy quality so each generation feels fresh
    mcq_rev: list[dict[str, Any]] = []
    for c in concepts:
        q = _make_mcq_from_concept(c, banks, rng, concepts)
        if q:
            q["quality"] += rng.uniform(0.0, 0.55)
            mcq_rev.append(q)
    mcq_rev.sort(key=lambda q: -q["quality"])

    mcq_cloze: list[dict[str, Any]] = []
    for f in facts:
        q = _make_cloze_mcq(f, banks, rng, concepts, banks["keyphrases"])
        if q:
            q["quality"] += rng.uniform(0.0, 0.55)
            mcq_cloze.append(q)
    mcq_cloze.sort(key=lambda q: -q["quality"])
    # Relaxed fallback if not enough cloze questions
    if len(mcq_cloze) < want["mcq"] + 4:
        for f in facts:
            q = _make_cloze_mcq(f, banks, rng, concepts, banks["keyphrases"], min_quality=0.0)
            if q and not any(x["_key"] == q["_key"] for x in mcq_cloze):
                q["quality"] += rng.uniform(0.0, 0.4)
                mcq_cloze.append(q)
        mcq_cloze.sort(key=lambda q: -q["quality"])

    used_chunks: set[str] = set()
    used_sections: Counter = Counter()
    used_keys: set[str] = set()

    # Pick MCQs from an interleaved, quality-ordered list so both templates contribute evenly.
    # The shared "mcq:<term>" key guarantees no answer term is repeated within the MCQ section.
    mcq_ordered: list[dict[str, Any]] = []
    ri = ci = 0
    while ri < len(mcq_rev) or ci < len(mcq_cloze):
        if ri < len(mcq_rev):
            mcq_ordered.append(mcq_rev[ri]); ri += 1
        if ci < len(mcq_cloze):
            mcq_ordered.append(mcq_cloze[ci]); ci += 1
    selected_mcq = _pick_diverse(mcq_ordered, want["mcq"], used_chunks, used_sections, used_keys, max_per_section=2)

    def recompute_used(*groups: list[dict[str, Any]]):
        used_chunks.clear(); used_sections.clear(); used_keys.clear()
        for g in groups:
            for q in g:
                used_chunks.add(q.get("_chunk", ""))
                used_sections[q.get("section", "")] += 1
                if q.get("_key"):
                    used_keys.add(q["_key"])

    recompute_used(selected_mcq)

    # True / false: build balanced pools
    tf_true_pool: list[dict[str, Any]] = []
    tf_false_pool: list[dict[str, Any]] = []
    for f in facts:
        q = _make_tf_candidate(f, banks, concepts, rng, want_false=False)
        if q:
            q["quality"] += rng.uniform(0.0, 0.5)
            tf_true_pool.append(q)
    for f in facts:
        q = _make_tf_candidate(f, banks, concepts, rng, want_false=True)
        if q:
            q["quality"] += rng.uniform(0.0, 0.5)
            tf_false_pool.append(q)
    tf_true_pool.sort(key=lambda q: -q["quality"])
    tf_false_pool.sort(key=lambda q: -q["quality"])
    selected_tf: list[dict[str, Any]] = []
    want_tf = want["truefalse"]
    want_true = (want_tf + 1) // 2
    want_false = want_tf // 2
    # Try alternating starting with true; if pools run dry, fill with the other.
    for pool, target in ((tf_true_pool, want_true), (tf_false_pool, want_false)):
        need = target
        while need > 0:
            trial = _pick_diverse(pool, 1, used_chunks, used_sections, used_keys, max_per_section=2)
            if not trial:
                trial = _pick_diverse(pool, 1, used_chunks, used_sections, used_keys, max_per_section=3)
            if not trial:
                break
            selected_tf.append(trial[0])
            need -= 1
    if len(selected_tf) < want_tf:
        for pool in (tf_true_pool, tf_false_pool):
            while len(selected_tf) < want_tf:
                trial = _pick_diverse(pool, 1, used_chunks, used_sections, used_keys, max_per_section=4)
                if not trial:
                    break
                selected_tf.append(trial[0])
    recompute_used(selected_mcq, selected_tf)

    # Short answers
    short_pool: list[dict[str, Any]] = []
    for i, c in enumerate(concepts):
        q = _make_short_answer(c, banks, rng, banks["keyphrases"], chunks_by_id, index_counter=i)
        if q:
            q["quality"] += rng.uniform(0.0, 0.45)
            short_pool.append(q)
    # Fallback section summaries
    by_section: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for f in facts:
        by_section[f["section"]].append(f)
    short_fallback: list[dict[str, Any]] = []
    seen_secs = {q["section"] for q in short_pool}
    for sec, flist in by_section.items():
        if sec in seen_secs:
            continue
        sents = [f["sentence"] for f in sorted(flist, key=lambda x: -x["score"])[:2]]
        if not sents:
            continue
        ch = chunks_by_id.get(flist[0]["chunk_id"])
        if not ch:
            continue
        q = _make_short_answer({}, banks, rng, banks["keyphrases"], chunks_by_id,
                               fallback_section={"section": sec, "sentences": sents, "chunk": ch})
        if q:
            q["quality"] += rng.uniform(0.0, 0.3)
            short_fallback.append(q)
    short_pool.sort(key=lambda q: -q["quality"])
    short_fallback.sort(key=lambda q: -q["quality"])
    selected_short: list[dict[str, Any]] = []
    while len(selected_short) < want["short"]:
        trial = _pick_diverse(short_pool, 1, used_chunks, used_sections, used_keys, max_per_section=1)
        if not trial:
            trial = _pick_diverse(short_pool, 1, used_chunks, used_sections, used_keys, max_per_section=3)
        if not trial:
            break
        selected_short.append(trial[0])
    if len(selected_short) < want["short"]:
        while len(selected_short) < want["short"]:
            trial = _pick_diverse(short_pool + short_fallback, 1, used_chunks, used_sections, used_keys, max_per_section=5)
            if not trial:
                break
            selected_short.append(trial[0])

    all_q = selected_mcq + selected_tf + selected_short
    # Shuffle order, but keep the first question an MCQ when available
    rng.shuffle(all_q)
    if all_q and all_q[0]["type"] != "mcq":
        for i, q in enumerate(all_q):
            if q["type"] == "mcq":
                all_q[0], all_q[i] = all_q[i], all_q[0]
                break

    quiz_id = uuid.uuid4().hex[:12]
    for i, q in enumerate(all_q, start=1):
        q["id"] = f"{quiz_id}_q{i}"
        q["number"] = i

    counts_actual = {
        "mcq": sum(1 for q in all_q if q["type"] == "mcq"),
        "truefalse": sum(1 for q in all_q if q["type"] == "truefalse"),
        "short": sum(1 for q in all_q if q["type"] == "short"),
    }
    suggested_minutes = max(3, round(counts_actual["mcq"] * 1.0 + counts_actual["truefalse"] * 0.8 + counts_actual["short"] * 2.5))
    doc_ids_final = sorted({q["doc_id"] for q in all_q})
    created = datetime.now(timezone.utc).isoformat(timespec="seconds")
    quiz = {
        "id": quiz_id, "title": _title_for(mode, topics, source_label), "mode": mode,
        "created_at": created, "seed": seed, "doc_ids": doc_ids or doc_ids_final,
        "topics": topics or [], "counts_requested": want, "counts_actual": counts_actual,
        "suggested_minutes": suggested_minutes,
        "source_docs": sorted({q["doc_short"] for q in all_q}),
        "questions": all_q,
    }
    return quiz
