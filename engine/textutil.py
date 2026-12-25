"""Shared text helpers: sentence splitting, tokenisation, light stemming, keyphrases."""
from __future__ import annotations

import hashlib
import re
import unicodedata
from typing import Iterable

try:  # scikit-learn is a hard dependency of the retrieval engine
    from sklearn.feature_extraction.text import ENGLISH_STOP_WORDS
except Exception:  # pragma: no cover
    ENGLISH_STOP_WORDS = set()

EXTRA_STOPWORDS = {
    "also", "would", "could", "should", "may", "might", "must", "shall", "will",
    "one", "ones", "two", "three", "first", "second", "third", "using", "used",
    "use", "uses", "via", "per", "within", "without", "among", "across", "toward",
    "towards", "onto", "upon", "whether", "however", "therefore", "thus", "hence",
    "e", "g", "i", "ie", "eg", "etc", "vs", "let", "lets", "well", "often",
    "many", "much", "every", "each", "either", "neither", "another", "same",
    "different", "given", "example", "examples", "figure", "table", "section",
    "lecture", "page", "pages", "notes", "note", "course", "chapter",
}

STOPWORDS = set(ENGLISH_STOP_WORDS) | EXTRA_STOPWORDS

_ABBREV = [
    "e.g.", "i.e.", "etc.", "vs.", "v.s.", "Dr.", "Mr.", "Mrs.", "Ms.", "Prof.",
    "Fig.", "Figs.", "Eq.", "Eqs.", "No.", "Vol.", "Ch.", "Sec.", "approx.",
    "cf.", "al.", "pp.", "p.", "St.", "Mt.", "Inc.", "Ltd.", "U.S.", "U.K.",
]

IRREGULAR_STEMS = {
    "are": "be", "is": "be", "was": "be", "were": "be", "been": "be", "being": "be",
    "has": "have", "had": "have", "having": "have", "does": "do", "did": "do",
    "done": "do", "doing": "do", "better": "good", "best": "good", "worse": "bad",
    "worst": "bad", "less": "less", "least": "less", "more": "more", "most": "more",
    "children": "child", "data": "data", "indices": "index", "matrices": "matrix",
    "weights": "weight",
}

# Hyphens split compounds ("bias-variance" -> "bias", "variance"; "mini-batch" -> "mini", "batch")
# so that hyphenated query terms match the en-dash / spaced forms used in documents.
_WORD_RE = re.compile(r"[A-Za-z][A-Za-z0-9']*")


def normalize_ws(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").replace("\u00ad", "")).strip()


def normalize_key(text: str) -> str:
    text = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


def sha1(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8", "ignore")).hexdigest()


def clean_text(text: str) -> str:
    """Normalise unicode punctuation from PDF extraction and repair common artefacts."""
    text = (text or "").replace("\u00ad", "")
    text = text.replace("\ufb01", "fi").replace("\ufb02", "fl").replace("\ufb00", "ff")
    text = text.replace("\ufb03", "ffi").replace("\ufb04", "ffl")
    text = text.replace("\u2019", "'").replace("\u2018", "'")
    text = text.replace("\u201c", '"').replace("\u201d", '"')
    text = text.replace("\u2014", " — ").replace("\u2013", "–")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r" *\n *", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def split_sentences(text: str) -> list[str]:
    """Split a paragraph or block into sentences without breaking decimals/abbreviations."""
    text = normalize_ws(text)
    if not text:
        return []
    protected = text
    # Decimal numbers like 0.01, 3.14
    protected = re.sub(r"(?<=\d)\.(?=\d)", "§DOT§", protected)
    for ab in _ABBREV:
        # Only protect standalone abbreviations: "Ch." must not rewrite "search." and "al." must
        # not rewrite "formal.". Matching is case-sensitive so ordinary words are left alone.
        protected = re.sub(r"(?<![A-Za-z])" + re.escape(ab), ab.replace(".", "§DOT§"), protected)
    # Protect common single-letter initials/equation vars like "Eq. (3)" handled above
    pieces = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9\"'“”(\[])", protected)
    out: list[str] = []
    for piece in pieces:
        piece = piece.replace("§DOT§", ".").strip()
        if piece:
            out.append(normalize_ws(piece))
    return out


def strip_markdown(text: str) -> str:
    text = re.sub(r"!\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"`{1,3}([^`]+)`{1,3}", r"\1", text)
    text = re.sub(r"(\*\*|__)(.+?)\1", r"\2", text)
    text = re.sub(r"(?<![\w*])(\*|_)([^*_\n]+)\1(?![\w*])", r"\2", text)
    text = re.sub(r"^\s{0,3}#{1,6}\s*", "", text)
    text = re.sub(r"^\s{0,3}>\s?", "", text)
    return text.strip()


def tokenize(text: str, keep_stop: bool = False) -> list[str]:
    words = [w.lower().strip("'-") for w in _WORD_RE.findall(text or "")]
    words = [w for w in words if len(w) > 1 or w.isdigit()]
    if keep_stop:
        return words
    return [w for w in words if w not in STOPWORDS]


def stem(word: str) -> str:
    w = word.lower().strip("'-")
    if not w:
        return w
    if w in IRREGULAR_STEMS:
        return IRREGULAR_STEMS[w]
    if len(w) <= 3:
        return w
    # Plurals / verb endings
    if w.endswith("ies") and len(w) > 4:
        w = w[:-3] + "y"
    elif w.endswith("sses"):
        w = w[:-2]
    elif w.endswith("shes") or w.endswith("ches") or w.endswith("xes") or w.endswith("zes"):
        w = w[:-2]
    elif w.endswith("s") and not w.endswith("ss") and not w.endswith("us") and not w.endswith("is"):
        w = w[:-1]
    # Derivational suffixes
    for suf, rep in (
        ("ational", "ate"), ("ization", "ize"), ("isation", "ize"), ("fulness", "ful"),
        ("ousness", "ous"), ("iveness", "ive"), ("tional", "tion"), ("biliti", "ble"),
        ("ation", "ate"), ("ition", "ite"), ("ities", "ity"), ("ments", "ment"),
        ("ingly", "ing"), ("edly", "ed"), ("ness", ""), ("ment", ""), ("ity", ""),
        ("ally", "al"), ("ical", "ic"), ("ence", ""), ("ance", ""), ("able", ""),
        ("ible", ""), ("ance", ""), ("ship", ""), ("ward", ""),
    ):
        if w.endswith(suf) and len(w) - len(suf) >= 3:
            w = w[: -len(suf)] + rep
            break
    if w.endswith("ing") and len(w) > 5:
        w = w[:-3]
        if len(w) >= 2 and w[-1] == w[-2] and w[-1] not in "lsz":
            w = w[:-1]
    elif w.endswith("ed") and len(w) > 4:
        w = w[:-2]
        if len(w) >= 2 and w[-1] == w[-2] and w[-1] not in "lsz":
            w = w[:-1]
    elif w.endswith("ly") and len(w) > 4:
        w = w[:-2]
    elif w.endswith("er") and len(w) > 5:
        w = w[:-2]
    elif w.endswith("est") and len(w) > 5:
        w = w[:-3]
    if len(w) > 1 and w.endswith("e"):
        w = w[:-1]
    return w


def stem_tokens(text: str) -> list[str]:
    return [stem(w) for w in tokenize(text)]


def content_terms(text: str, keep_numbers: bool = True) -> list[str]:
    """Unigram + bigram content terms used for lightweight keyword scoring."""
    toks = tokenize(text)
    if not keep_numbers:
        toks = [t for t in toks if not t.isdigit()]
    bigrams = [f"{a} {b}" for a, b in zip(toks, toks[1:]) if a != b]
    return toks + bigrams


def jaccard(a: Iterable[str], b: Iterable[str]) -> float:
    sa, sb = set(a), set(b)
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / len(sa | sb)


def truncate_words(text: str, max_words: int, ellipsis: str = "…") -> str:
    words = (text or "").split()
    if len(words) <= max_words:
        return text
    return " ".join(words[:max_words]).rstrip(",;:.") + ellipsis


def ensure_period(text: str) -> str:
    t = (text or "").strip()
    if not t:
        return t
    if t[-1] not in ".!?…”\"":
        t += "."
    return t


# Generic / meta sentence markers that make poor quiz questions or poor answer leads
META_STARTS = (
    "in this lecture", "in this section", "in the next", "we will", "we'll", "let's",
    "let us", "this lecture", "this section", "this page", "these notes", "you will",
    "you can", "you should", "by the end", "learning outcomes", "in this course",
    "as we saw", "as noted", "in practice, this means", "for example, consider",
    "next up", "up next", "coming up", "next time", "in the following lecture",
    "before we move on", "recap:", "quick recap",
)


# Imperative revision prompts ("Sketch the loss curve ...", "Derive the MSE gradient ...")
TASK_PROMPT_RE = re.compile(
    r"^(?:sketch|derive|compute|calculate|work out|prove|show that|implement|draw|"
    r"list\s+(?:three|two|four|five|the|all|every)|compare|contrast|"
    r"explain\s+(?:why|how|what)|describe\s+how|"
    r"give\s+(?:an?|three|two|four)\s+(?:example|reason|fix|way|situation)|"
    r"name\s+(?:three|two|four|the)|"
    r"try\s+(?:a|an|to|training|increasing|lowering|smaller|larger|another)|"
    r"predict\s+(?:what|the|how)|estimate\s+(?:the|how)|justify|"
    r"identify\s+(?:which|the|two|three)|state\s+(?:three|two|the)|"
    r"use\s+.{1,50}\s+to\s+(?:find|compute|derive|explain|show))\b",
    re.IGNORECASE,
)


def is_meta_sentence(sentence: str) -> bool:
    s = sentence.strip().lower()
    if len(s) < 25:
        return True
    for start in META_STARTS:
        if s.startswith(start):
            return True
    if re.match(r"^(practice|problem|question|exercise|try it|check yourself|exam tip|checkpoint|peer instruction)\b", s):
        return True
    # Numbered practice prompts: "(2) Sketch the loss curve ..." or "3) Compute ..."
    if re.match(r"^\(?\d+[.)]\s+", s):
        return True
    if TASK_PROMPT_RE.match(s):
        return True
    if s.endswith("?"):
        return True
    return False


def strip_section_number(section: str) -> str:
    s = normalize_ws(section or "")
    s = re.sub(r"^(section|chapter|lecture|part|module)\s+[\dIVXivx]+\s*[—\-–:.]?\s*", "", s, flags=re.IGNORECASE)
    s = re.sub(r"^\d+(?:\.\d+)*\s*[.):\-–—]?\s+", "", s)
    return s.strip(" —-–:.") or normalize_ws(section or "")


def make_short_title(title: str, fallback: str = "Untitled") -> str:
    t = normalize_ws(title or fallback)
    t = re.sub(r"^(lecture|chapter|section|module|week)\s+\d+\s*[—\-–:.·•|]*\s*", "", t, flags=re.IGNORECASE)
    t = re.sub(r"\.(pdf|txt|md|markdown)$", "", t, flags=re.IGNORECASE)
    # "Week 3 · Cell energy" → "Week 3" was stripped, so drop the dangling separator too.
    t = t.lstrip(" —-–:.·•|")
    if len(t) > 44:
        t = truncate_words(t, 6, "")
        t = t.rstrip(" —-–:.,") + "…"
    return t or fallback
