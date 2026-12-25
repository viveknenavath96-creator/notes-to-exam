"""Concept, keyphrase and fact-sentence extraction from indexed chunks.

Used by grounded QA (better leads), quiz generation (definitions, cloze, true/false) and the
library overview (suggested questions, topic cards).
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from typing import Any

from .textutil import (
    STOPWORDS, is_meta_sentence, normalize_key, normalize_ws, split_sentences,
    stem_tokens, tokenize, truncate_words,
)

GENERIC_TERMS = {
    "model", "models", "method", "methods", "algorithm", "algorithms", "function", "functions",
    "value", "values", "problem", "problems", "system", "systems", "data", "result", "results",
    "process", "approach", "technique", "way", "idea", "goal", "objective", "example", "case",
    "step", "steps", "part", "type", "types", "form", "set", "number", "term", "note", "reason",
    "answer", "solution", "rule", "principle", "task", "tasks", "point", "points", "level", "levels",
    "input", "output", "layer", "layers", "network", "networks", "feature", "features", "class",
    "classes", "label", "labels", "case", "claim", "section", "lecture", "chapter", "thing",
    "things", "word", "words", "time", "times", "practice", "overview", "summary", "introduction",
    "takeaways", "key", "baseline", "error", "errors", "loss", "training", "test", "validation",
    "review", "quiz", "exam", "student", "students", "course", "this", "these", "those", "they",
    "it", "we", "you", "there", "here", "one", "two", "three", "first", "second", "third", "next",
    "then", "now", "later", "finally", "overall", "together", "instead", "unlike", "like",
    "consider", "suppose", "given", "notice", "however", "therefore", "thus", "hence", "also",
    "both", "each", "every", "some", "many", "most", "such", "another", "other", "others",
    "the", "a", "an", "in", "on", "at", "by", "for", "from", "with", "without", "within",
    "when", "if", "because", "as", "while", "where", "which", "what", "why", "how", "after",
    "before", "during", "once", "until", "although", "though", "whereas", "but", "and", "or",
    "so", "that", "this", "these", "those", "its", "their", "our", "your", "my", "his", "her",
}
GENERIC_FIRST = set(GENERIC_TERMS) | {
    "in", "the", "a", "an", "for", "when", "if", "because", "as", "by", "at", "on", "with",
    "from", "into", "however", "therefore", "together", "instead", "unlike", "like", "consider",
    "suppose", "given", "note", "notice", "here", "overall", "finally", "then", "now", "next",
    "later", "during", "after", "before", "once", "while", "where", "which", "what", "why", "how",
    "using", "used", "use", "if", "to", "of", "and", "or", "but", "so", "such", "many", "most",
    "some", "each", "every", "both", "all", "any", "no", "not", "only", "also", "there", "they",
    "this", "these", "those", "it", "we", "you", "one", "two", "three", "first", "second", "third",
    "another", "other", "others", "such", "what", "whether", "unlike", "compared", "relative",
    "four", "five", "six", "seven", "eight", "nine", "ten", "straight", "single", "practical",
    "optimal", "useful", "tempting", "trying", "moving", "taking", "looking", "working",
}

_WORD_TOKEN_RE = re.compile(r"[A-Za-z][A-Za-z0-9\-]*|\d+(?:\.\d+)?%?")
_ALIAS_PAREN = r"(?:\s*\([A-Za-z0-9][A-Za-z0-9\-\s]{0,14}\))?"
_DEF_PRED = (
    r"(?P<verb>is\s+defined\s+as|are\s+defined\s+as|refers\s+to|refer\s+to|means|denotes|"
    r"describes|adds|combines|is|are)"
)
_DEF_VERB_RE = re.compile(
    _ALIAS_PAREN +
    r"\s*(?:,\s*(?:also\s+)?(?:called|known\s+as|or)\s+[^,.;]{1,46}[,;]?\s*)?" + _DEF_PRED + r"\s+(.+)",
    re.IGNORECASE,
)
_DEF_START_RE = re.compile(
    r"^(?:The\s+|A\s+|An\s+)?([A-Za-z][A-Za-z0-9\-]*(?:\s+(?:of|for|and|in|to|the|with|on)?\s*[A-Za-z0-9][A-Za-z0-9\-]*){0,4})"
    + _ALIAS_PAREN +
    r"\s*(?:,\s*(?:also\s+)?(?:called|known\s+as|or)\s+[^,.;]{1,46}[,;]?\s*)?" + _DEF_PRED + r"\s+(.+)",
    re.IGNORECASE,
)

# Words that turn a sentence-initial "X is ..." into an incidental remark instead of a definition.
# Single-word terms ending in these heads are never treated as glossary concepts.
NON_TERM_HEADS = {
    "surface", "size", "choice", "choice", "minimum", "maximum", "pass", "rate", "line", "target",
    "score", "signal", "small", "comp", "performance", "prediction", "predictions", "input",
    "inputs", "activation", "activations", "neuron", "neurons", "gradient", "gradients",
    "positive", "negative", "convergence", "simplest", "shortcut", "recipe", "idea", "ideas",
    "step", "steps", "network", "networks", "function", "functions", "value", "values", "data",
    "example", "examples", "method", "methods", "result", "results", "problem", "problems",
    "feature", "features", "sample", "samples", "point", "points", "number", "numbers", "word",
    "words", "layer", "layers", "class", "classes", "label", "labels", "loss", "error", "errors",
    "parameter", "parameters", "weight", "weights", "bias", "descent", "learning", "training",
    "test", "validation", "model", "models", "rule", "thumbs", "shortcut", "surface", "bowl",
    "loop", "process", "approach", "technique", "way", "type", "types", "form", "set", "term",
    "reason", "answer", "solution", "principle", "task", "level", "claim", "thing", "time",
}

_DEF_LEAD_ARTICLE = re.compile(r"^(?:a|an|the)\s+", re.IGNORECASE)
_DEF_PRED_RE = re.compile(r"\b(?:is|are|was|were|refers\s+to|means|denotes|defined\s+as)\b", re.IGNORECASE)
_DEF_PREDICATE_VERB = re.compile(r"^(?:means|refers\s+to|refer\s+to|denotes|is\s+defined\s+as|are\s+defined\s+as|adds|combines)\b", re.IGNORECASE)


def _definition_like(verb: str, rest: str) -> bool:
    """True when the predicate reads like a definition rather than an incidental remark."""
    r = rest.strip()
    if len(r.split()) < 5:
        return False
    if re.match(r"^(?:not|never|rarely|seldom|often|usually|sometimes|also|another|simply|only|still|"
                r"why|what|how|when|where|which|who|whether|free|expensive|sensitive|convex|concave|"
                r"non-?convex|linear|nonlinear|differentiable|zero|one|tiny|small|large|slow|fast|exact|"
                r"roughly|about|around|equal|equivalent|identical|useful|important|possible|impossible)\b", r, re.IGNORECASE):
        return False
    if _DEF_PREDICATE_VERB.match(verb or ""):
        return True
    return bool(_DEF_LEAD_ARTICLE.match(r))

STOPWORD_KEYS = set(STOPWORDS) | {
    "is", "are", "was", "were", "be", "been", "being", "has", "have", "had", "does", "do",
    "did", "can", "could", "may", "might", "must", "shall", "will", "would", "should",
}


def _norm_phrase(s: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9\-\s]", " ", s.lower())).strip()


def extract_keyphrases(chunks: list[dict[str, Any]], top_n: int = 140) -> list[dict[str, Any]]:
    """Corpus-driven keyphrase mining (stopword-aware n-grams + heading terms)."""
    counts: Counter = Counter()
    displays: dict[str, Counter] = defaultdict(Counter)
    in_heading: set[str] = set()
    substantive = [c for c in chunks if not c.get("is_review")] or list(chunks)
    for c in substantive:
        sec = c.get("section", "")
        for m in re.finditer(r"[A-Za-z][A-Za-z0-9\-]*", sec):
            w = m.group(0)
            if w.lower() not in STOPWORD_KEYS and len(w) >= 3:
                in_heading.add(w.lower())
        text = c.get("text", "")
        # n-grams over raw tokens, allowing stopwords inside only for bigrams/trigrams? Keep content runs.
        raw = _WORD_TOKEN_RE.findall(text)
        runs: list[list[str]] = []
        cur: list[str] = []
        for tok in raw:
            low = tok.lower()
            if low in STOPWORD_KEYS or low in GENERIC_TERMS or len(low) < 2:
                if cur:
                    runs.append(cur)
                    cur = []
            else:
                cur.append(tok)
        if cur:
            runs.append(cur)
        for run in runs:
            for n in (1, 2, 3):
                for i in range(len(run) - n + 1):
                    gram = run[i:i + n]
                    if n == 1 and len(gram[0]) < 4:
                        continue
                    if any(g.lower() in GENERIC_TERMS for g in gram):
                        continue
                    # Avoid grams that are mostly numbers/percent
                    if all(re.fullmatch(r"\d+(?:\.\d+)?%?", g) for g in gram):
                        continue
                    key = _norm_phrase(" ".join(gram))
                    if not key or len(key) < 3:
                        continue
                    if key in STOPWORD_KEYS or key in GENERIC_TERMS:
                        continue
                    counts[key] += 1
                    displays[key][ " ".join(gram).strip()] += 1
    # score phrases: frequency, length, heading bonus, acronym/name bonus
    scored: list[tuple[float, str]] = []
    for key, n in counts.items():
        words = key.split()
        if len(words) == 1 and n < 2:
            continue
        if len(words) >= 2 and n < 2:
            continue
        # skip phrases where all words are extremely common? keep; frequency threshold handles
        if len(words) >= 3 and n < 2:
            continue
        # reduce weight of pure single common words
        base = n * (1.0 + 0.35 * (len(words) - 1))
        if any(w in in_heading for w in words):
            base *= 1.45
        if re.search(r"\d", key) or any(w.isupper() and len(w) >= 2 for w in words):
            base *= 1.15
        if len(words) == 1 and len(key) < 5:
            base *= 0.65
        scored.append((base, key))
    scored.sort(key=lambda x: (-x[0], x[1]))

    # Filter subsumed / redundant phrases: drop unigram if a much more frequent bigram contains it?
    # Keep both (single terms are useful as cloze distractors), but trim noisy long tails.
    selected: list[dict[str, Any]] = []
    seen: set[str] = set()
    for score, key in scored:
        if key in seen:
            continue
        seen.add(key)
        disp_counter = displays[key]
        disp = disp_counter.most_common(1)[0][0]
        disp = _polish_display(disp)
        selected.append({
            "key": key, "display": disp, "count": counts[key],
            "score": round(score, 2), "words": len(key.split()),
            "in_heading": any(w in in_heading for w in key.split()),
        })
        if len(selected) >= top_n:
            break
    return selected


def _polish_display(s: str) -> str:
    s = normalize_ws(s)
    s = re.sub(r"\s*-\s*", "-", s)
    # clean trailing possessive / stray punctuation
    s = s.strip(" .,;:-")
    # Capitalise a lower-case first letter; keep existing casing for acronyms (ReLU, L1, F1)
    if s and s[0].islower():
        s = s[0].upper() + s[1:]
    return s


def _clean_term(term: str) -> str:
    t = normalize_ws(term)
    t = re.sub(r"^(the|a|an)\s+", "", t, flags=re.IGNORECASE).strip(" ,.;:—-")
    # trim trailing connector words
    t = re.sub(r"\s+(of|for|and|in|to|the|with|on|that|which|is|are)$", "", t, flags=re.IGNORECASE)
    return t.strip()


NON_TERM_TAILS = {
    "line", "pass", "size", "choice", "surface", "rate", "score", "signal", "comp",
    "prediction", "predictions", "input", "inputs", "classes", "features", "examples",
    "models", "methods", "steps", "results", "problems", "target",
}

# Words that may legitimately precede a keyphrase match ("while recall is ...", "the gradient ...")
_PRECEDING_OK = {
    "a", "an", "the", "of", "for", "and", "or", "but", "with", "without", "in", "on", "at", "to",
    "from", "by", "as", "is", "are", "was", "were", "be", "this", "that", "these", "those", "its",
    "their", "our", "your", "while", "whereas", "when", "if", "than", "called", "known", "also",
    "using", "use", "uses", "into", "over", "under", "between", "both", "each", "every", "such",
    "via", "per", "about", "against", "toward", "towards", "including", "like", "unlike", "not",
    "only", "even", "still", "then", "thus", "hence", "so", "because", "although", "though",
}


def _term_ok(term: str) -> bool:
    t = _clean_term(term)
    if not t or len(t) < 3 or len(t) > 55:
        return False
    words = t.split()
    if len(words) > 5:
        return False
    low_words = [re.sub(r"[^a-z0-9\-]", "", w.lower()) for w in words]
    if low_words[0] in GENERIC_FIRST:
        return False
    if all(w in GENERIC_TERMS or w in STOPWORD_KEYS for w in low_words):
        return False
    if len(words) == 1 and (low_words[0] in GENERIC_TERMS or low_words[0] in NON_TERM_HEADS):
        return False
    if len(words) > 1 and low_words[-1] in NON_TERM_TAILS:
        return False
    # reject terms that look like clauses
    if any(w in {"that", "which", "whose", "where", "when", "because", "so", "than", "assumes", "returns",
                 "are", "is", "was", "were", "have", "has", "can", "will", "would", "should", "do", "does",
                 "w", "b", "k", "p", "x", "y"} and len(words) > 1 for w in low_words):
        return False
    if len(words) == 1 and low_words[0] in {"assumes", "returns", "gives", "gives", "makes", "takes"}:
        return False
    return True


def extract_concepts(chunks: list[dict[str, Any]], keyphrases: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    """Find glossary-style concepts: term + definition sentence + exact citation."""
    if keyphrases is None:
        keyphrases = extract_keyphrases(chunks)
    phrase_lookup = {kp["key"]: kp["display"] for kp in keyphrases}
    phrase_keys = sorted(phrase_lookup.keys(), key=lambda k: -len(k))

    best_by_term: dict[str, dict[str, Any]] = {}
    substantive = [c for c in chunks if not c.get("is_review")]
    ordered = substantive + [c for c in chunks if c.get("is_review")]
    # How often each candidate phrase occurs across the corpus (a term should recur or sit in a heading)
    phrase_count = {kp["key"]: int(kp.get("count", 0)) for kp in keyphrases}
    heading_words: set[str] = set()
    for c in substantive:
        for w in re.findall(r"[a-z][a-z0-9\-]{2,}", c.get("section", "").lower()):
            if w not in STOPWORD_KEYS:
                heading_words.add(w)
    corpus_counts: Counter = Counter()
    for c in chunks:
        for w in re.findall(r"[a-z][a-z0-9\-]{2,}", c.get("text", "").lower()):
            corpus_counts[w] += 1

    # Keyphrases that are safe to treat as glossary terms at all
    term_pks = [pk for pk in phrase_keys if len(pk.split()) >= 2 or phrase_count.get(pk, 0) >= 2]
    longer_pks = [pk for pk in phrase_keys if " " in pk]

    def _starts_longer_phrase(text_low: str, start: int, pk: str) -> bool:
        """True if the match at `start` is really the tail of a longer noun phrase ("softmax regression")."""
        before = text_low[:start]
        for lp in longer_pks:
            if len(lp) > len(pk) and lp.endswith(" " + pk) and before.endswith(lp[: -(len(pk) + 1)]):
                return True
        # Even if the longer phrase is not a keyphrase, skip "adjective <pk> is ..." inside a sentence:
        # the sentence-initial pattern will pick up the full phrase.
        words = re.findall(r"[a-z][a-z0-9\-]*", text_low[:start])
        if words:
            prev = words[-1]
            if prev not in _PRECEDING_OK and prev not in STOPWORD_KEYS and not _DEF_PRED_RE.search(" ".join(words[-3:-1])):
                return True
        return False

    def _clause_around(sent: str, pos: int) -> str:
        """Trim a sentence to the semicolon-delimited clause that contains `pos`."""
        left = max(sent.rfind(";", 0, pos), sent.rfind(":", 0, pos))
        # Only treat a colon as a boundary if it introduces this clause (e.g. "Exam trap — ...")
        start = left + 1 if left != -1 else 0
        right_candidates = [i for i in (sent.find(";", pos), sent.find(":", pos)) if i != -1]
        end = min(right_candidates) if right_candidates else len(sent)
        clause = sent[start:end].strip(" ,;:—-")
        return clause or sent

    for chunk in ordered:
        section = chunk.get("section", "")
        sentences = split_sentences(chunk.get("text", ""))
        for si, sent in enumerate(sentences):
            sent_norm = sent.strip()
            if len(sent_norm.split()) < 7 or is_meta_sentence(sent_norm):
                continue
            found: list[tuple[str, str, float]] = []  # (display term, definition, priority)

            # 1) Known keyphrases defined in this sentence
            low = sent_norm.lower()
            for pk in term_pks:
                if pk not in low:
                    continue
                disp = phrase_lookup[pk]
                if not _term_ok(disp):
                    continue
                # search definition pattern right after the phrase
                for m in re.finditer(r"(?<![a-z0-9])" + re.escape(pk) + r"(?![a-z0-9])", low):
                    if _starts_longer_phrase(low, m.start(), pk):
                        continue
                    rest = sent_norm[m.end():]
                    dm = _DEF_VERB_RE.match(rest)
                    if dm:
                        d = normalize_ws(dm.group(2))
                        if (_definition_like(dm.group("verb"), d)
                                and not re.match(r"^(shown|given|used in the figure|plotted|listed|below)", d, re.IGNORECASE)):
                            clause = _clause_around(sent_norm, m.start())
                            if clause[:1].islower():
                                clause = clause[0].upper() + clause[1:]
                            found.append((disp, clause, 2.0 + min(1.0, len(pk) / 25.0)))
                            break
            # 2) Sentence-initial pattern "Term is ..."
            if not found:
                m = _DEF_START_RE.match(sent_norm)
                if m:
                    cand = _clean_term(m.group(1))
                    d = normalize_ws(m.group(3))
                    cand_key = _norm_phrase(cand)
                    cand_words = cand_key.split()
                    known = (cand_key in phrase_lookup
                             or any(w in heading_words for w in cand_words if len(w) >= 4)
                             or (len(cand_words) >= 2 and phrase_count.get(cand_key, 0) >= 1)
                             or (len(cand_words) == 1 and corpus_counts.get(cand_words[0], 0) >= 2))
                    if (_term_ok(cand) and _definition_like(m.group("verb"), d) and known
                            and not re.match(r"^(it|this|that|these|those|there|here|we|you|they|he|she|one|the\s+same)\b", cand, re.IGNORECASE)):
                        disp = phrase_lookup.get(cand_key, _polish_display(cand))
                        if _term_ok(disp):
                            found.append((disp, sent_norm, 1.75))
            for disp, definition, prio in found:
                key = _norm_phrase(disp)
                if not key or key in GENERIC_TERMS or len(key) < 3:
                    continue
                score = prio + (0.4 if not chunk.get("is_review") else -0.6)
                if len(sentences) > 1 and si == 0:
                    score += 0.5
                if section and any(w in _norm_phrase(section) for w in key.split()):
                    score += 0.35
                if not (0 <= len(definition.split()) <= 48):
                    score -= 0.5
                prev = best_by_term.get(key)
                if prev is None or score > prev["_score"]:
                    best_by_term[key] = {
                        "term": disp, "term_key": key, "definition": definition,
                        "chunk_id": chunk["id"], "doc_id": chunk["doc_id"],
                        "doc_title": chunk["doc_title"], "doc_short": chunk["doc_short"],
                        "page": chunk["page"], "section": chunk["section"],
                        "accent": chunk.get("accent", "#2743F0"),
                        "is_review": bool(chunk.get("is_review")), "_score": round(score, 3),
                    }

    concepts = sorted(best_by_term.values(), key=lambda c: (-c["_score"], c["term_key"]))

    # Fallback: if very few explicit definitions, pair keyphrases with a strong sentence mentioning them.
    if len(concepts) < 4:
        have = {c["term_key"] for c in concepts}
        for kp in keyphrases:
            if len(concepts) >= 8:
                break
            if kp["key"] in have or kp["words"] < 2:
                continue
            for chunk in substantive:
                hit = None
                for sent in split_sentences(chunk.get("text", "")):
                    if kp["key"] in sent.lower() and 8 <= len(sent.split()) <= 42 and not sent.endswith("?"):
                        hit = sent
                        break
                if hit:
                    concepts.append({
                        "term": kp["display"], "term_key": kp["key"], "definition": hit,
                        "chunk_id": chunk["id"], "doc_id": chunk["doc_id"],
                        "doc_title": chunk["doc_title"], "doc_short": chunk["doc_short"],
                        "page": chunk["page"], "section": chunk["section"],
                        "accent": chunk.get("accent", "#2743F0"),
                        "is_review": bool(chunk.get("is_review")), "_score": 1.0,
                    })
                    have.add(kp["key"])
                    break
    return concepts


# Keywords that make a sentence a strong factual statement
_FACT_BOOST = (
    "because", "therefore", "requires", "depends", "increases", "decreases", "reduces",
    "prevents", "causes", "leads to", "results in", "ensures", "always", "never", "only",
    "most", "key", "must", "instead of", "whereas", "while", "unlike", "rather than",
    "proportional", "equal", "greater", "smaller", "faster", "slower", "dominates",
)
_HEDGES = ("can ", "may ", "might ", "often ", "usually ", "sometimes ", "could ")


def score_fact_sentence(sent: str, concept_keys: set[str], keyphrase_keys: set[str]) -> float:
    words = sent.split()
    n = len(words)
    if n < 8 or n > 38:
        return -99.0
    low = sent.lower()
    if is_meta_sentence(sent):
        return -99.0
    score = 1.0
    if 11 <= n <= 28:
        score += 0.8
    elif n <= 33:
        score += 0.3
    else:
        score -= 0.4
    stems = set(stem_tokens(sent))
    kp_hits = 0
    for pk in keyphrase_keys:
        if " " in pk and pk in low:
            kp_hits += 1
    if kp_hits:
        score += 1.2 + 0.35 * min(3, kp_hits)
    if any(ck and ck in low for ck in concept_keys):
        score += 0.9
    if re.search(r"\d", sent):
        score += 1.1
    if any(b in low for b in _FACT_BOOST):
        score += 1.1
    if any(h in low for h in _HEDGES):
        score -= 0.7
    if re.match(r"^(for example|for instance|consider|suppose|imagine|note that|notice that|this means|these|in practice|let's|to see|look at)\b", low):
        score -= 1.6
    if re.search(r"\b(you|your|we|our|us|i|my)\b", low):
        score -= 1.0
    if re.search(r"\b(lecture|slide|page|this section|this course|problem|exercise)\b", low):
        score -= 1.4
    if "(" in sent and ")" in sent and len(re.findall(r"\([^)]*\)", sent)) >= 2:
        score -= 0.5
    return round(score, 3)


def extract_fact_sentences(chunks: list[dict[str, Any]], concepts: list[dict[str, Any]],
                           keyphrases: list[dict[str, Any]]) -> list[dict[str, Any]]:
    concept_keys = {c["term_key"] for c in concepts}
    keyphrase_keys = {kp["key"] for kp in keyphrases}
    facts: list[dict[str, Any]] = []
    seen: set[str] = set()
    substantive = [c for c in chunks if not c.get("is_review")]
    for chunk in substantive:
        for si, sent in enumerate(split_sentences(chunk.get("text", ""))):
            sc = score_fact_sentence(sent, concept_keys, keyphrase_keys)
            if sc < 1.0:
                continue
            key = _norm_phrase(sent)
            if key in seen or len(key) < 25:
                continue
            seen.add(key)
            facts.append({
                "sentence": sent, "score": sc, "sentence_index": si,
                "chunk_id": chunk["id"], "doc_id": chunk["doc_id"],
                "doc_title": chunk["doc_title"], "doc_short": chunk["doc_short"],
                "page": chunk["page"], "section": chunk["section"],
                "accent": chunk.get("accent", "#2743F0"),
            })
    return facts


def concept_map(concepts: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {c["term_key"]: c for c in concepts}
