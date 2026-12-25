"""Short-answer rubric grading, quiz scoring and weak-topic analytics."""
from __future__ import annotations

import difflib
import re
from typing import Any

from .retrieval import HybridIndex
from .textutil import (
    normalize_key, normalize_ws, stem, stem_tokens, tokenize,
)

# Small, transparent synonym groups (stems) so paraphrases earn credit.
SYNONYM_GROUPS = [
    {"shrink", "reduc", "penal", "decreas", "lower", "constrain"},
    {"spars", "zero", "exact", "elimin", "remov"},
    {"iterat", "repeat", "loop", "step", "cycl"},
    {"adapt", "individu", "parameter-specif", "per-paramet"},
    {"nois", "varianc", "fluctuat", "unstabl"},
    {"squar", "square"},
    {"probabl", "likelihood"},
    {"normal", "standard", "scal", "center"},
    {"gradient", "slope"},
    {"weight", "parameter", "coefficient"},
    {"converg", "settl", "stabil", "reach"},
    {"overfit", "generaliz", "memoriz"},
    {"outlier", "extreme"},
    {"spars", "select", "subset"},
    {"momentum", "veloc", "accelerat"},
    {"predict", "estim", "forecast", "infer"},
    {"linear", "straight", "line"},
    {"nonlinear", "non-linear", "curv"},
]
_SYN_MAP: dict[str, set[str]] = {}
for _group in SYNONYM_GROUPS:
    _stems = {stem(w) for w in _group}
    for _s in _stems:
        _SYN_MAP.setdefault(_s, set()).update(_stems)

GENERIC_ANSWER_WORDS = {
    stem(w) for w in {
        "the", "a", "an", "is", "are", "was", "were", "be", "it", "its", "this", "that",
        "of", "to", "in", "on", "for", "and", "or", "with", "as", "by", "from", "at",
        "which", "what", "when", "where", "why", "how", "model", "method", "used", "uses",
        "using", "can", "will", "would", "should", "may", "might", "also", "very", "more",
        "most", "such", "than", "then", "there", "their", "they", "we", "you", "your",
        "answer", "question", "example", "called", "known", "one", "two", "something",
    }
}


def _syn_expand(stems: set[str]) -> set[str]:
    out = set(stems)
    for s in stems:
        if s in _SYN_MAP:
            out |= _SYN_MAP[s]
    return out


def _stem_list(text: str) -> list[str]:
    toks = [stem(t) for t in tokenize(text)]
    return [t for t in toks if len(t) > 1 or t.isdigit()]


def _point_matches(point: str, response_norm: str, response_tokens: list[str], response_stems: set[str],
                   expanded_stems: set[str]) -> bool:
    p_norm = normalize_key(point)
    if not p_norm:
        return True
    if p_norm in response_norm:
        return True
    p_toks = _stem_list(point)
    p_toks = [t for t in p_toks if t not in GENERIC_ANSWER_WORDS] or p_toks
    if not p_toks:
        return False
    r_toks = [t for t in response_tokens if t not in GENERIC_ANSWER_WORDS] or response_tokens
    if len(p_toks) == 1:
        pt = p_toks[0]
        if pt in expanded_stems:
            return True
        # fuzzy match single tokens against response tokens
        for rt in r_toks:
            if abs(len(rt) - len(pt)) <= 2 and difflib.SequenceMatcher(None, pt, rt).ratio() >= 0.84:
                return True
        return False
    # multi-token point: fuzzy n-gram window + stem coverage
    n = len(p_toks)
    if r_toks:
        best = 0.0
        for i in range(0, max(1, len(r_toks) - n + 1)):
            window = " ".join(r_toks[i:i + n])
            ratio = difflib.SequenceMatcher(None, " ".join(p_toks), window).ratio()
            if ratio > best:
                best = ratio
        if best >= 0.86:
            return True
    hit = 0
    for pt in p_toks:
        if pt in expanded_stems:
            hit += 1
        else:
            for rt in r_toks:
                if abs(len(rt) - len(pt)) <= 2 and difflib.SequenceMatcher(None, pt, rt).ratio() >= 0.86:
                    hit += 1
                    break
    # Require at least 2/3 of the meaningful words (for 2-word phrases both words)
    need = max(1, (2 * n + 2) // 3) if n >= 3 else n
    return hit >= need


def grade_short_answer(index: HybridIndex, response: str, reference: str,
                       key_points: list[str], max_points: float = 2.0) -> dict[str, Any]:
    """Rubric-based grading: key-point coverage + semantic-ish similarity + effort."""
    resp = normalize_ws(response or "")
    resp_words = resp.split()
    points_detail = [{"text": kp, "covered": False} for kp in key_points if kp.strip()]
    if len(resp_words) == 0 or resp.lower() in {"i don't know", "idk", "no idea", "skip", "n/a", "none"}:
        return {
            "fraction": 0.0, "earned": 0.0, "max_points": max_points, "verdict": "unanswered" if not resp else "incorrect",
            "similarity": 0.0, "coverage": 0.0,
            "key_points": points_detail, "covered": [], "missing": [p["text"] for p in points_detail],
            "feedback": "No answer given. The model answer and cited page are below.",
        }

    sims = index.text_similarity(resp, reference)
    hybrid = float(sims["hybrid"])
    resp_norm = normalize_key(resp)
    resp_stems = set(_stem_list(resp))
    expanded = _syn_expand(resp_stems)
    response_tokens = _stem_list(resp)
    covered: list[str] = []
    missing: list[str] = []
    for p in points_detail:
        ok = _point_matches(p["text"], resp_norm, response_tokens, resp_stems, expanded)
        p["covered"] = ok
        (covered if ok else missing).append(p["text"])
    n_pts = len(points_detail)
    coverage = (len(covered) / n_pts) if n_pts else min(1.0, hybrid / 0.5)
    sim_scaled = min(1.0, hybrid / 0.50)
    length_factor = min(1.0, len(resp_words) / 9.0)
    # Very short answers are capped: one keyword is not an explanation.
    raw_fraction = 0.50 * coverage + 0.42 * sim_scaled + 0.08 * length_factor
    if len(resp_words) < 4:
        raw_fraction = min(raw_fraction, 0.25)
    # Guard against credit for pure keyword soup with zero semantic similarity
    if hybrid < 0.04 and len(resp_words) <= 8:
        raw_fraction = min(raw_fraction, 0.25)
    fraction = max(0.0, min(1.0, raw_fraction))

    if fraction >= 0.80:
        verdict = "correct"
    elif fraction >= 0.30:
        verdict = "partial"
    else:
        verdict = "incorrect"

    # Round earned points to the nearest quarter point for a clean rubric score
    earned = round(fraction * max_points * 4.0) / 4.0
    if verdict == "correct":
        earned = max(earned, max_points * 0.75)
    earned = min(max_points, earned)
    # Keep fraction consistent with earned points for analytics
    final_fraction = earned / max_points if max_points else 0.0

    if verdict == "correct":
        feedback = "Strong answer — you covered the core ideas in the source."
    elif verdict == "partial":
        if covered and missing:
            feedback = f"Partial credit — you captured {len(covered)} of {n_pts} key ideas, but the answer misses: {', '.join(missing[:3])}."
        else:
            feedback = "Partial credit — the idea is close, but key details from the source are missing or imprecise."
    else:
        feedback = "Not quite — compare your answer with the model answer and the key ideas below."

    return {
        "fraction": round(final_fraction, 4), "raw_fraction": round(fraction, 4),
        "earned": earned, "max_points": max_points, "verdict": verdict,
        "similarity": round(hybrid, 4), "coverage": round(coverage, 3),
        "key_points": points_detail, "covered": covered, "missing": missing,
        "feedback": feedback,
    }


# ---------------------------------------------------------------------------
# Full quiz grading + weak-topic analytics
# ---------------------------------------------------------------------------

def _letter_grade(percent: float) -> tuple[str, str]:
    if percent >= 90:
        return "A", "Exam-ready"
    if percent >= 80:
        return "B", "Solid grip"
    if percent >= 70:
        return "C", "Getting there"
    if percent >= 60:
        return "D", "Needs a revision pass"
    return "F", "Start with the weak topics"


TYPE_LABELS = {"mcq": "Multiple choice", "truefalse": "True / False", "short": "Short answer"}


def _norm_bool(val: Any) -> str:
    if isinstance(val, bool):
        return "true" if val else "false"
    s = str(val).strip().lower()
    if s in {"true", "t", "1", "yes"}:
        return "true"
    if s in {"false", "f", "0", "no"}:
        return "false"
    return s


def grade_quiz(quiz: dict[str, Any], answers: dict[str, Any], index: HybridIndex) -> dict[str, Any]:
    answers = answers or {}
    questions = quiz["questions"]
    review: list[dict[str, Any]] = []
    earned_total = 0.0
    possible_total = 0.0
    correct_count = partial_count = incorrect_count = unanswered_count = 0
    topic_stats: dict[str, dict[str, Any]] = {}
    type_stats: dict[str, dict[str, Any]] = {}

    for q in questions:
        qid = q["id"]
        raw = answers.get(qid)
        if isinstance(raw, dict):
            raw = raw.get("answer")
        q_type = q["type"]
        points = float(q.get("points", 1))
        possible_total += points
        topic = q.get("topic") or q.get("section") or "General"
        ts = topic_stats.setdefault(topic, {
            "topic": topic, "total": 0, "attempted": 0, "correct": 0, "partial": 0,
            "incorrect": 0, "earned": 0.0, "possible": 0.0,
            "sources": [], "_seen_sources": set(),
        })
        ty = type_stats.setdefault(q_type, {
            "type": q_type, "label": TYPE_LABELS.get(q_type, q_type), "total": 0,
            "attempted": 0, "correct": 0, "partial": 0, "incorrect": 0,
            "earned": 0.0, "possible": 0.0,
        })
        ts["total"] += 1
        ts["possible"] += points
        ty["total"] += 1
        ty["possible"] += points
        cite = q.get("citation") or {}
        src = {
            "doc_id": cite.get("doc_id"), "doc_short": cite.get("doc_short", ""),
            "doc_title": cite.get("doc_title", ""), "page": cite.get("page"),
            "section": cite.get("section", topic),
        }
        skey = (src["doc_id"], src["page"], src["section"])
        if skey not in ts["_seen_sources"]:
            ts["_seen_sources"].add(skey)
            ts["sources"].append(src)

        item: dict[str, Any] = {
            "id": qid, "type": q_type, "type_label": TYPE_LABELS.get(q_type, q_type),
            "topic": topic, "prompt": q["prompt"], "points": points,
            "user_answer": raw, "citation": cite, "doc_short": q.get("doc_short"),
        }
        answered = raw is not None and str(raw).strip() != ""
        earned = 0.0
        verdict = "unanswered"

        if not answered or (isinstance(raw, str) and raw.strip().lower() in {"", "skip"}):
            verdict = "unanswered"
            unanswered_count += 1
            item.update({
                "earned": 0.0, "verdict": "unanswered",
                "feedback": "You left this blank.",
            })
            if q_type in ("mcq", "truefalse"):
                item["correct_answer"] = q.get("correct")
                item["correct_answer_text"] = q.get("correct_text") or _option_text(q, q.get("correct"))
            else:
                item["correct_answer"] = q.get("reference_answer")
                item["key_points"] = [{"text": kp, "covered": False} for kp in q.get("key_points", [])]
            item["explanation"] = q.get("explanation", "")
        elif q_type == "mcq":
            given = str(raw).strip().upper()
            correct = str(q.get("correct", "")).strip().upper()
            is_ok = given == correct
            earned = points if is_ok else 0.0
            verdict = "correct" if is_ok else "incorrect"
            item.update({
                "earned": earned, "verdict": verdict, "is_correct": is_ok,
                "user_answer_text": _option_text(q, given), "given": given,
                "correct_answer": correct, "correct_answer_text": _option_text(q, correct),
                "explanation": q.get("explanation", ""),
                "feedback": "Correct." if is_ok else f"Not quite — the correct answer is {correct}: {_option_text(q, correct)}",
            })
        elif q_type == "truefalse":
            given = _norm_bool(raw)
            correct = _norm_bool(q.get("correct"))
            is_ok = given == correct
            earned = points if is_ok else 0.0
            verdict = "correct" if is_ok else "incorrect"
            given_disp = "True" if given == "true" else ("False" if given == "false" else str(raw))
            correct_disp = "True" if correct == "true" else "False"
            item.update({
                "earned": earned, "verdict": verdict, "is_correct": is_ok,
                "user_answer_text": given_disp, "given": given,
                "correct_answer": correct, "correct_answer_text": correct_disp,
                "explanation": q.get("explanation", ""),
                "feedback": "Correct." if is_ok else f"Not quite — the statement is {correct_disp.lower()}.",
            })
        else:  # short answer
            graded = grade_short_answer(index, str(raw), q.get("reference_answer", ""), q.get("key_points", []), points)
            earned = graded["earned"]
            verdict = graded["verdict"]
            item.update({
                "earned": earned, "verdict": verdict, "is_correct": verdict == "correct",
                "user_answer_text": str(raw).strip(), "given": str(raw).strip(),
                "correct_answer": q.get("reference_answer", ""),
                "correct_answer_text": q.get("reference_answer", ""),
                "key_points": graded["key_points"], "feedback": graded["feedback"],
                "rubric": {
                    "similarity": graded["similarity"], "coverage": graded["coverage"],
                    "covered": graded["covered"], "missing": graded["missing"],
                },
                "explanation": q.get("explanation", ""),
            })

        if verdict == "correct":
            correct_count += 1
        elif verdict == "partial":
            partial_count += 1
            ts["partial"] += 1
            ty["partial"] += 1
        elif verdict == "incorrect":
            incorrect_count += 1
            ts["incorrect"] += 1
            ty["incorrect"] += 1
        if answered:
            ts["attempted"] += 1
            ty["attempted"] += 1
        if verdict == "correct":
            ts["correct"] += 1
            ty["correct"] += 1
        ts["earned"] += earned
        ty["earned"] += earned
        earned_total += earned
        item["earned"] = earned
        review.append(item)

    percent = round(100.0 * earned_total / possible_total, 1) if possible_total else 0.0
    letter, headline = _letter_grade(percent)
    question_count = len(questions)

    topics_out: list[dict[str, Any]] = []
    for ts in topic_stats.values():
        ts.pop("_seen_sources", None)
        mastery = round(100.0 * ts["earned"] / ts["possible"], 1) if ts["possible"] else 0.0
        ts["mastery"] = mastery
        ts["status"] = "strong" if mastery >= 85 else ("developing" if mastery >= 70 else "weak")
        ts["earned"] = round(ts["earned"], 2)
        topics_out.append(ts)
    topics_out.sort(key=lambda t: (t["mastery"], t["topic"]))
    weak = [t for t in topics_out if t["status"] == "weak"]
    developing = [t for t in topics_out if t["status"] == "developing"]
    strong = [t for t in topics_out if t["status"] == "strong"]

    for ty in type_stats.values():
        ty["percent"] = round(100.0 * ty["earned"] / ty["possible"], 1) if ty["possible"] else 0.0
        ty["earned"] = round(ty["earned"], 2)
    type_out = [type_stats[k] for k in ("mcq", "truefalse", "short") if k in type_stats]

    recommendations: list[dict[str, Any]] = []
    for t in weak + developing:
        src = t["sources"][0] if t["sources"] else None
        if t["mastery"] <= 0:
            msg = f"You lost every point here. Re-read {src['doc_short'] + ' p. ' + str(src['page']) if src else 'this section'}, then retry a focused quiz."
        elif t["status"] == "weak":
            msg = f"You have part of the idea. Review {src['doc_short'] + ' p. ' + str(src['page']) if src else 'this section'} and practise explaining it in your own words."
        else:
            msg = f"Almost there — one more pass over {src['doc_short'] + ' p. ' + str(src['page']) if src else 'this section'} should lock this in."
        recommendations.append({
            "topic": t["topic"], "mastery": t["mastery"], "status": t["status"],
            "message": msg, "sources": t["sources"][:3],
        })
    if not weak and not developing:
        recommendations = [{
            "topic": t["topic"], "mastery": t["mastery"], "status": "strong",
            "message": "No weak spots in this run. Keep these warm with a mixed quiz in a few days.",
            "sources": t["sources"][:2],
        } for t in topics_out[:1]]

    return {
        "quiz_id": quiz["id"], "title": quiz.get("title", "Mock quiz"), "mode": quiz.get("mode", "mock"),
        "doc_ids": list(quiz.get("doc_ids") or []),
        "earned_points": round(earned_total, 2), "max_points": round(possible_total, 2),
        "percent": percent, "grade": letter, "headline": headline,
        "correct_count": correct_count, "partial_count": partial_count,
        "incorrect_count": incorrect_count, "unanswered_count": unanswered_count,
        "question_count": question_count,
        "answered_count": question_count - unanswered_count,
        "topics": topics_out,
        "weak_topics": [t["topic"] for t in weak],
        "developing_topics": [t["topic"] for t in developing],
        "strong_topics": [t["topic"] for t in strong],
        "by_type": type_out,
        "recommendations": recommendations,
        "focus_topics": ([t["topic"] for t in weak] + [t["topic"] for t in developing]) or [t["topic"] for t in topics_out[:2]],
        "review": review,
    }


def _option_text(q: dict[str, Any], option_id: Any) -> str:
    if option_id is None:
        return ""
    oid = str(option_id).upper()
    for opt in q.get("options") or []:
        if str(opt.get("id", "")).upper() == oid:
            return opt.get("text", "")
    return str(option_id)
