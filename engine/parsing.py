"""Document parsing: PDFs via PyMuPDF, notes via a small Markdown-aware parser."""
from __future__ import annotations

import re
from collections import Counter
from pathlib import Path
from typing import Any

from .textutil import clean_text, normalize_ws, split_sentences, strip_markdown, truncate_words

PAGE_BREAK_RE = re.compile(
    r"^\s*(?:<!--\s*page\s*break\s*-->|-{3,}\s*page\s*\d*\s*-{3,}|\[page\s*\d*\]|page\s+break)\s*$",
    re.IGNORECASE,
)


def _is_footer(text: str, y0: float, page_h: float, size: float, body: float) -> bool:
    t = normalize_ws(text)
    if not t:
        return True
    if y0 > page_h * 0.9 and (size < body * 0.95 or re.fullmatch(r"(page\s*)?\d+(\s*(of|/)\s*\d+)?", t, re.IGNORECASE)):
        return True
    if y0 > page_h * 0.94 and len(t) < 90:
        return True
    if y0 < page_h * 0.065 and size < body * 0.86 and len(t) < 90:
        return True
    return False


def _join_lines(lines: list[str]) -> str:
    out = ""
    for raw in lines:
        piece = normalize_ws(raw)
        if not piece:
            continue
        if not out:
            out = piece
        elif out.endswith("-") and not out.endswith(" -") and piece[:1].islower():
            out = out[:-1] + piece
        elif out.endswith(("—", "–", "/")):
            out = out + " " + piece
        else:
            out = out + " " + piece
    return normalize_ws(out)


_ENUM_START_RE = re.compile(r"^\(?\d{1,2}[.)]\s*(?=[A-Z])")
_ENUM_AFTER_RE = re.compile(r"(?<=[.!?])\s+\(?\d{1,2}[.)]\s*(?=[A-Z])")


def _strip_enum_markers(text: str) -> str:
    """PDF text extraction glues ordered-list markers to the item ("2.Predict ..."). Drop them."""
    t = _ENUM_START_RE.sub("", text)
    return _ENUM_AFTER_RE.sub(" ", t)


def parse_pdf(path: str | Path, title: str | None = None) -> dict[str, Any]:
    """Extract structured blocks (headings + body) page by page from a PDF."""
    import fitz  # PyMuPDF

    path = Path(path)
    doc = fitz.open(path)
    raw_pages: list[dict[str, Any]] = []
    all_sizes: Counter[float] = Counter()

    for pno in range(doc.page_count):
        page = doc[pno]
        page_w, page_h = page.rect.width, page.rect.height
        data = page.get_text("dict", flags=fitz.TEXTFLAGS_DICT & ~fitz.TEXT_PRESERVE_IMAGES)
        lines: list[dict[str, Any]] = []
        for block in data.get("blocks", []):
            if block.get("type") != 0:
                continue
            for line in block.get("lines", []):
                spans = [s for s in line.get("spans", []) if s.get("text", "").strip()]
                if not spans:
                    continue
                text = normalize_ws("".join(s["text"] for s in spans))
                if not text:
                    continue
                char_total = sum(len(s["text"]) for s in spans) or 1
                size = sum(float(s.get("size", 10)) * len(s["text"]) for s in spans) / char_total
                flags = 0
                for s in spans:
                    flags |= int(s.get("flags", 0))
                font = " ".join(str(s.get("font", "")) for s in spans).lower()
                bold = bool(flags & 16) or any(k in font for k in ("bold", "black", "heavy", "semibold", "demi"))
                bbox = line.get("bbox", (0, 0, 0, 0))
                lines.append({
                    "text": text, "size": round(size, 2), "bold": bold,
                    "x0": float(bbox[0]), "y0": float(bbox[1]), "x1": float(bbox[2]), "y1": float(bbox[3]),
                })
        # Body size = character-weighted mode of rounded font sizes
        for ln in lines:
            all_sizes[round(ln["size"] * 2) / 2] += len(ln["text"])
        raw_pages.append({"page": pno + 1, "width": page_w, "height": page_h, "lines": lines})

    body_size = all_sizes.most_common(1)[0][0] if all_sizes else 10.0
    pages: list[dict[str, Any]] = []
    for rp in raw_pages:
        lines = [
            ln for ln in rp["lines"]
            if not _is_footer(ln["text"], ln["y0"], rp["height"], ln["size"], body_size)
        ]
        # Merge lines inside visual blocks using vertical proximity
        lines.sort(key=lambda l: (round(l["y0"], 1), l["x0"]))
        groups: list[dict[str, Any]] = []
        for ln in lines:
            is_heading = _line_is_heading(ln, body_size)
            if groups:
                g = groups[-1]
                gap = ln["y0"] - g["y1"]
                same_style = is_heading == g["heading"] and abs(ln["size"] - g["size"]) < 0.75
                if same_style and (gap < max(ln["size"], g["size"]) * 1.1 or g["heading"]):
                    g["lines"].append(ln["text"])
                    g["y1"] = ln["y1"]
                    g["size"] = max(g["size"], ln["size"])
                    continue
            groups.append({
                "heading": is_heading, "size": ln["size"], "y1": ln["y1"], "y0": ln["y0"],
                "x0": ln["x0"], "lines": [ln["text"]],
            })
        blocks: list[dict[str, Any]] = []
        for g in groups:
            text = _join_lines(g["lines"])
            if not text:
                continue
            if g["heading"]:
                kind = "h1" if g["size"] >= body_size * 1.65 else "h2"
            else:
                kind = "body"
                text = _strip_enum_markers(text)
            blocks.append({"type": kind, "text": text})
        # Drop tiny running headers left over (short first block, tiny font = already filtered)
        pages.append({
            "page": rp["page"], "width": rp["width"], "height": rp["height"],
            "blocks": blocks, "text": "\n\n".join(b["text"] for b in blocks),
        })

    meta_title = title or (doc.metadata or {}).get("title") or ""
    if not meta_title:
        for p in pages:
            for b in p["blocks"]:
                if b["type"] in ("h1", "h2") and len(b["text"]) > 3:
                    meta_title = b["text"]
                    break
            if meta_title:
                break
    doc.close()
    meta_title = _clean_title(meta_title, path.stem)
    return {
        "title": meta_title, "pages": pages, "page_count": len(pages),
        "body_font_size": body_size, "kind": "pdf",
    }


def _line_is_heading(ln: dict[str, Any], body_size: float) -> bool:
    text = ln["text"]
    size = ln["size"]
    words = text.split()
    if len(text) > 130 or len(words) > 16:
        return False
    if size >= body_size * 1.22:
        return True
    if ln["bold"] and size >= body_size * 0.98:
        if len(text) <= 72 and len(words) <= 10 and not re.search(r"[.;:,]$", text) and not re.match(r"^[•\-\u2022]\s", text):
            # Title Case / ALL CAPS / numbered headings read as headings; prose lead-ins do not.
            letters = [c for c in text if c.isalpha()]
            upper_ratio = sum(1 for c in letters if c.isupper()) / max(1, len(letters))
            titleish = sum(1 for w in words[1:] if w[:1].isupper()) / max(1, len(words) - 1)
            if upper_ratio > 0.7 or titleish >= 0.5 or re.match(r"^\d+(\.\d+)*\s", text):
                return True
    return False


def _clean_title(title: str, fallback: str, strip_prefix: bool = True) -> str:
    t = normalize_ws(title)
    if strip_prefix:
        # File names like "Lecture 03 — Neural Networks" make tidy short titles;
        # headings typed by a student ("Week 6 · Ensembles") are kept verbatim.
        t = re.sub(r"^(lecture|chapter|section|module|week)\s+\d+\s*[—\-–:.]*\s*", "", t, flags=re.IGNORECASE)
    t = t.strip(" —-–:.")
    if len(t) > 90:
        t = truncate_words(t, 12, "…")
    return t or fallback.replace("_", " ").replace("-", " ").title()


# ---------------------------------------------------------------------------
# Notes (pasted text / .txt / .md)
# ---------------------------------------------------------------------------

def _parse_markdown_blocks(text: str) -> list[dict[str, Any]]:
    text = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    lines = text.split("\n")
    blocks: list[dict[str, Any]] = []
    buf: list[str] = []
    in_code = False

    def flush():
        nonlocal buf
        if not buf:
            return
        para = normalize_ws(" ".join(buf))
        buf = []
        if not para:
            return
        # Split long paragraphs that actually contain bullets on one line
        if re.match(r"^[-*•]\s+", para) and " • " in para:
            for part in re.split(r"\s*[•]\s+|\s+[-*]\s+(?=[A-Z])", para):
                part = part.strip(" -•")
                if part:
                    blocks.append({"type": "bullet", "text": strip_markdown(part)})
            return
        blocks.append({"type": "body", "text": strip_markdown(para)})

    for raw in lines:
        line = raw.rstrip()
        if line.strip().startswith("```"):
            flush()
            in_code = not in_code
            continue
        if in_code:
            if line.strip():
                blocks.append({"type": "code", "text": line.strip()})
            continue
        if not line.strip():
            flush()
            continue
        m = re.match(r"^\s{0,3}(#{1,6})\s+(.*)$", line)
        if m:
            flush()
            level = len(m.group(1))
            heading = strip_markdown(m.group(2)).strip().strip("#").strip()
            if heading:
                blocks.append({"type": "h1" if level == 1 else ("h2" if level == 2 else "h3"), "text": heading})
            continue
        m = re.match(r"^\s{0,3}[-*•]\s+(.*)$", line)
        if m:
            flush()
            item = strip_markdown(m.group(1)).strip()
            if item:
                blocks.append({"type": "bullet", "text": item})
            continue
        m = re.match(r"^\s{0,3}\d+[.)]\s+(.*)$", line)
        if m:
            flush()
            item = strip_markdown(m.group(1)).strip()
            if item:
                blocks.append({"type": "numbered", "text": item})
            continue
        if re.match(r"^\s{0,3}>\s?", line):
            flush()
            quote = strip_markdown(re.sub(r"^\s{0,3}>\s?", "", line)).strip()
            if quote:
                blocks.append({"type": "callout", "text": quote})
            continue
        buf.append(line.strip())
    flush()
    return blocks


def parse_notes(text: str, title: str | None = None, split_pages: bool = True) -> dict[str, Any]:
    """Parse pasted notes / text files into virtual pages with structured blocks."""
    text = (text or "").replace("\r\n", "\n").replace("\r", "\n").replace("\f", "\n<!-- page break -->\n")
    # Explicit page breaks
    chunks: list[str] = []
    cur: list[str] = []
    for line in text.split("\n"):
        if PAGE_BREAK_RE.match(line):
            chunks.append("\n".join(cur))
            cur = []
        else:
            cur.append(line)
    chunks.append("\n".join(cur))
    explicit = len([c for c in chunks if c.strip()]) > 1

    all_blocks = _parse_markdown_blocks(text)
    inferred_title = title
    if not inferred_title:
        for b in all_blocks:
            if b["type"] == "h1":
                inferred_title = b["text"]
                break
    inferred_title = _clean_title(inferred_title or "Study notes", "Study notes", strip_prefix=False)

    pages_blocks: list[list[dict[str, Any]]] = []
    if explicit:
        for c in chunks:
            bs = _parse_markdown_blocks(c)
            if bs:
                pages_blocks.append(bs)
    else:
        # Auto-paginate: every top-level heading (# / ##) starts a new virtual page once the
        # current page has some substance, and any page that grows past ~340 words is split.
        # That keeps citations fine-grained ("Week 6 · Bagging, page 2") for pasted notes.
        page: list[dict[str, Any]] = []
        words = 0
        has_substance = False
        for b in all_blocks:
            bwords = len(b["text"].split())
            is_heading = b["type"] in ("h1", "h2", "h3")
            if page and split_pages and b["type"] in ("h1", "h2") and has_substance:
                pages_blocks.append(page)
                page, words, has_substance = [], 0, False
            if page and split_pages and words + bwords > 340 and not is_heading:
                pages_blocks.append(page)
                page, words, has_substance = [], 0, False
            page.append(b)
            words += bwords
            if b["type"] not in ("h1", "h2", "h3"):
                has_substance = True
        if page:
            pages_blocks.append(page)
    if not pages_blocks:
        pages_blocks = [[{"type": "body", "text": "No readable text was found in this note."}]]

    pages: list[dict[str, Any]] = []
    for i, blocks in enumerate(pages_blocks, start=1):
        pages.append({
            "page": i, "width": 612, "height": 792, "blocks": blocks,
            "text": "\n\n".join(b["text"] for b in blocks),
        })

    # Ensure title reflects an H1 but don't duplicate it in body chunks (keep it readable)
    return {"title": inferred_title, "pages": pages, "page_count": len(pages), "kind": "notes"}


def count_words(text: str) -> int:
    return len(re.findall(r"\b[\w'-]+\b", text or ""))
