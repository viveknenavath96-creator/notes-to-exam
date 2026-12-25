"""Structure-aware chunking. Chunks never cross a page boundary, so citations stay exact."""
from __future__ import annotations

import re
from typing import Any

from .textutil import (
    normalize_key, normalize_ws, split_sentences, strip_section_number,
)

REVIEW_SECTION_RE = re.compile(
    r"^(key takeaways?|takeaways?|summary|lecture overview|overview|practice( questions| problems)?|"
    r"exam practice|learning objectives|review|introduction|objectives)\b",
    re.IGNORECASE,
)
HEADING_TYPES = {"h1", "h2", "h3"}
TARGET_WORDS = 100
MAX_WORDS = 118
MIN_WORDS = 10


def is_review_section(section: str) -> bool:
    return bool(REVIEW_SECTION_RE.match(section or ""))


def build_chunks(doc: dict[str, Any], pages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    doc_id = doc["id"]
    doc_title = doc.get("title", "")
    doc_title_key = normalize_key(doc_title)
    kind = doc.get("kind", "pdf")
    accent = doc.get("accent", "#2743F0")

    chunks: list[dict[str, Any]] = []
    position = 0
    page_seq = 0
    current_section: str | None = None
    current_blocks: list[tuple[str, str]] = []

    # A short first page in a multi-page PDF is almost always a cover: don't index it.
    skip_first_page = False
    if kind == "pdf" and len(pages) > 1:
        first_words = len(normalize_ws(pages[0].get("text", "")).split())
        skip_first_page = first_words <= 135

    def emit_section(page_no: int) -> None:
        nonlocal position, page_seq, current_blocks
        if not current_blocks:
            return
        section = current_section or ("Overview" if kind == "notes" else doc_title or "Overview")
        section = normalize_ws(section) or "Overview"
        blocks = current_blocks
        current_blocks = []

        sentences: list[tuple[str, str]] = []
        for btype, btext in blocks:
            sents = split_sentences(btext)
            if not sents and normalize_ws(btext):
                sents = [normalize_ws(btext)]
            for s in sents:
                if len(s.split()) >= 2:
                    # Formula lines often have no terminal punctuation. Close them so that
                    # re-splitting a chunk later never glues a formula to the next sentence.
                    if not re.search(r"[.!?…:\"'”’)]$", s):
                        s = s + "."
                    sentences.append((s, btype))
        if not sentences:
            return

        idx = 0
        prev_tail: str | None = None
        while idx < len(sentences):
            cur: list[str] = []
            wc = 0
            if prev_tail and len(prev_tail.split()) + len(sentences[idx][0].split()) <= MAX_WORDS - 10:
                cur.append(prev_tail)
                wc += len(prev_tail.split())
            prev_tail = None
            while idx < len(sentences):
                s = sentences[idx][0]
                sw = len(s.split())
                if cur and wc + sw > TARGET_WORDS and wc >= 42:
                    break
                if cur and wc + sw > MAX_WORDS:
                    break
                cur.append(s)
                wc += sw
                idx += 1
                if wc >= TARGET_WORDS:
                    break
            if not cur:
                idx += 1
                continue
            text = normalize_ws(" ".join(cur))
            if not text:
                continue
            if wc < MIN_WORDS:
                # Fold a tiny remainder into the previous chunk on the same page/section.
                if chunks and chunks[-1]["page"] == page_no and chunks[-1]["section"] == section \
                        and chunks[-1]["word_count"] + wc <= MAX_WORDS + 22:
                    prev = chunks[-1]
                    prev["text"] = normalize_ws(prev["text"] + " " + text)
                    prev["word_count"] = len(prev["text"].split())
                    continue
                if wc < 6:
                    continue

            page_seq += 1
            chunk = {
                "id": f"{doc_id}:p{page_no}:c{page_seq}",
                "doc_id": doc_id,
                "doc_title": doc_title,
                "doc_short": doc.get("short_title", doc_title),
                "page": page_no,
                "section": section,
                "text": text,
                "word_count": len(text.split()),
                "position": position,
                "is_review": is_review_section(section),
                "accent": accent,
            }
            position += 1
            chunks.append(chunk)

            # Carry one sentence of overlap into the next chunk of this section (same page).
            if idx < len(sentences) and len(cur) >= 3:
                tail = cur[-1]
                if len(tail.split()) <= 24 and not tail.endswith(":"):
                    prev_tail = tail
        # end while

    for pi, page in enumerate(pages):
        page_num = int(page.get("page", pi + 1))
        page_seq = 0
        if pi == 0 and skip_first_page:
            continue
        page_blocks = page.get("blocks", [])
        if page_num > 1 and page_blocks and page_blocks[0].get("type") in HEADING_TYPES:
            if current_blocks:
                emit_section(page_num)
            current_section = None

        for bi, block in enumerate(page_blocks):
            btype = block.get("type", "body")
            btext = normalize_ws(block.get("text", ""))
            if not btext:
                continue
            if btype in HEADING_TYPES:
                key = normalize_key(btext)
                is_doc_title = key == doc_title_key or key in {
                    normalize_key("Lecture overview"), normalize_key("Overview"),
                }
                is_cover_heading = page_num == 1 and kind == "pdf" and bi <= 2
                if is_cover_heading:
                    if current_blocks:
                        emit_section(page_num)
                    current_section = "Overview"
                    continue
                if kind == "notes" and page_num == 1 and is_doc_title and not current_blocks and not chunks:
                    # The note's leading H1 is its title, not a section heading.
                    current_section = "Overview"
                    continue
                if current_blocks:
                    emit_section(page_num)
                current_section = strip_section_number(btext) or btext
                continue
            current_blocks.append((btype, btext))

        if current_blocks:
            emit_section(page_num)

    # Safety: ensure unique ids
    seen: set[str] = set()
    unique: list[dict[str, Any]] = []
    for c in chunks:
        cid = c["id"]
        if cid in seen:
            cid = f"{cid}-{len(seen)}"
            c["id"] = cid
        seen.add(cid)
        unique.append(c)
    return unique
