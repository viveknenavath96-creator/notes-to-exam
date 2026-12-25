"""Build the CS 230 demo lecture pack: beautifully typeset PDFs + study notes.

Run from the project root:  python scripts/build_demo_pack.py
Outputs: demo_pack/lecture-01..04-*.pdf and demo_pack/section-05-optimization-study-notes.md
Requires: Playwright (Python) and system Google Chrome.
"""
from __future__ import annotations

import base64
import json
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from demo_content import LECTURES, NOTES_MD  # noqa: E402

FONTS = ROOT / "static" / "fonts"
OUT = ROOT / "demo_pack"
BUILD = ROOT / "build" / "demo"
OUT.mkdir(exist_ok=True)
BUILD.mkdir(parents=True, exist_ok=True)
CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
PAPER = "#F7F2E7"
INK = "#171612"


def font_face(family: str, filename: str, weight: str, style: str = "normal") -> str:
    data = base64.b64encode((FONTS / filename).read_bytes()).decode("ascii")
    return (f"@font-face{{font-family:'{family}';font-style:{style};font-weight:{weight};"
            f"src:url(data:font/woff2;base64,{data}) format('woff2');}}")


def build_css() -> str:
    faces = "\n".join([
        font_face("Instrument Serif", "instrument-serif-latin.woff2", "400", "normal"),
        font_face("Instrument Serif", "instrument-serif-italic-latin.woff2", "400", "italic"),
        font_face("Manrope", "manrope-latin.woff2", "400 800", "normal"),
        font_face("IBM Plex Mono", "ibm-plex-mono-400-latin.woff2", "400", "normal"),
        font_face("IBM Plex Mono", "ibm-plex-mono-500-latin.woff2", "500", "normal"),
    ])
    return faces + r"""
@page { size: 8.5in 11in; margin: 0; }
* { box-sizing: border-box; -webkit-print-color-adjust: exact; print-color-adjust: exact; }
html, body { margin: 0; padding: 0; background: #E8E1D2; }
body { font-family: 'Manrope', sans-serif; color: #171612; font-kerning: normal; }

.page {
  width: 8.5in; height: 11in; position: relative; overflow: hidden;
  background: #F7F2E7; break-after: page; page-break-after: always;
  --paper: #F7F2E7;
}
.page:last-child { break-after: auto; page-break-after: auto; }
.page::before {
  content: ""; position: absolute; inset: 0; pointer-events: none; opacity: .5;
  background-image: radial-gradient(rgba(23,22,18,.055) .7px, transparent .8px);
  background-size: 7px 7px;
}
.page-pad { position: absolute; top: 0; left: 0; right: 0; bottom: 0.60in; padding: 0.55in 0.74in 0 0.78in; }
.spine { position: absolute; left: 0; top: 0; bottom: 0; width: 9px; background: var(--accent); }
.spine::after { content: ""; position: absolute; left: 0; bottom: 0; width: 9px; height: 28%; background: var(--lime); }
.foot {
  position: absolute; left: 0.78in; right: 0.74in; bottom: 0.27in;
  display: flex; justify-content: space-between; align-items: center;
  font: 400 7.2px/1 'IBM Plex Mono', monospace; letter-spacing: .08em; text-transform: uppercase;
  color: #8A8274;
}
.foot .dot { width: 5px; height: 5px; border-radius: 50%; background: var(--accent); display: inline-block; margin-right: 6px; }

.topbar { display: flex; justify-content: space-between; align-items: center; height: 12px;
  font: 500 7.6px/1 'IBM Plex Mono', monospace; letter-spacing: .13em; text-transform: uppercase; color: #857D6E; }
.topbar b { color: var(--accent-ink); font-weight: 500; }

h2.title {
  font-family: 'Instrument Serif', serif; font-weight: 400; font-size: 29.5px; line-height: 1.04;
  letter-spacing: -0.012em; margin: 13px 0 6px; color: #15140F; max-width: 6.6in;
}
.deck { font-size: 13.6px; line-height: 1.45; color: #5D574C; margin: 0 0 10px; max-width: 6.45in; font-weight: 500; }
.rule { width: 46px; height: 2.5px; background: var(--accent); margin: 0 0 11px; border-radius: 2px; }

.content { position: relative; }
.content p { font-size: 13.4px; line-height: 1.56; margin: 0 0 8px; color: #22201A; }
.content p strong, .content li strong { font-weight: 700; color: #13120E; }
.content p em, .content li em { font-style: italic; }
.content code { font-family: 'IBM Plex Mono', monospace; font-size: 11.4px; background: #EBE3D2; padding: 1px 4px; border-radius: 4px; }

.definition {
  background: #EFE7D5; border-left: 4px solid var(--accent); border-radius: 3px 12px 12px 3px;
  padding: 10px 15px 11px; margin: 9px 0 11px;
}
.definition .label, .callout .label, .formula .label {
  font: 700 7.8px/1 'Manrope', sans-serif; letter-spacing: 0; text-transform: uppercase;
  color: var(--accent-ink); margin-bottom: 5px;
}
.definition p { margin: 0; font-size: 13.4px; line-height: 1.52; }

.callout {
  background: var(--soft); border: 1px solid color-mix(in srgb, var(--accent) 24%, #E4DBC8);
  border-radius: 12px; padding: 10px 15px 11px; margin: 10px 0 10px;
}
.callout p { margin: 0; font-size: 12.9px; line-height: 1.5; color: #26241E; }

.formula {
  display: block; background: #171612; color: #F8F3E6;
  border-radius: 12px; padding: 10px 16px 11px; margin: 9px 0 11px;
}
.formula .label { color: var(--lime); margin: 0 0 5px; letter-spacing: 0; }
.formula .expr { font-family: 'Instrument Serif', 'Cambria Math', 'Segoe UI Symbol', serif; font-style: italic; font-size: 15.6px; line-height: 1.3; color: #FBF7EC; }
.formula .note { font-size: 10.4px; line-height: 1.45; color: #C9C1B0; margin-top: 4px; }
.formula .expr sub, .formula .expr sup { font-size: 62%; line-height: 0; font-style: normal; }
.content sub, .content sup { font-size: 70%; line-height: 0; }

ul.bullets, ol.numbered { margin: 3px 0 9px; padding-left: 19px; }
ul.bullets li, ol.numbered li { font-size: 13.4px; line-height: 1.52; margin: 0 0 4px; padding-left: 3px; color: #22201A; }
ul.bullets li::marker { color: var(--accent); }
ol.numbered li::marker { color: var(--accent-ink); font: 600 11.5px 'IBM Plex Mono', monospace; }

.figure {
  margin: 9px 0 10px; background: #EFE7D6; border: 1px solid #E2D8C4; border-radius: 13px;
  height: 0.98in; display: flex; align-items: center; justify-content: center; overflow: hidden; padding: 6px 14px;
}
.figure svg { width: 100%; height: 100%; display: block; }

.chips { display: flex; gap: 7px; flex-wrap: wrap; margin: 4px 0 10px; }
.chip { font: 600 9.4px/1 'Manrope', sans-serif; padding: 5px 9px; border-radius: 999px; background: #EDE5D4; color: #4B463D; }
.chip.accent { background: var(--accent); color: #fff; }

/* ---------- Cover ---------- */
.cover { background: #14140F; color: #F8F3E7; --paper: #14140F; }
.cover::before { opacity: .22; background-image: radial-gradient(rgba(255,255,255,.14) .7px, transparent .8px); }
.cover .page-pad { padding: 0.62in 0.74in 0.58in 0.80in; display: flex; flex-direction: column; }
.cover .art { position: absolute; right: -0.9in; top: 1.5in; width: 6.2in; height: 6.2in; opacity: .95; }
.cover .art2 { position: absolute; left: -1.1in; bottom: -1.5in; width: 4.4in; height: 4.4in; opacity: .9; }
.cover-top { display: flex; justify-content: space-between; align-items: center; position: relative; z-index: 2; }
.cover-brand { font: 500 9px/1 'IBM Plex Mono', monospace; letter-spacing: .18em; text-transform: uppercase; color: #C9F26B; }
.cover-chip { font: 600 8.6px/1 'IBM Plex Mono', monospace; letter-spacing: .12em; text-transform: uppercase;
  border: 1px solid rgba(255,255,255,.22); border-radius: 999px; padding: 7px 11px; color: #E9E2D2; }
.cover-main { margin-top: 1.72in; position: relative; z-index: 2; max-width: 5.7in; }
.cover-kicker { display: flex; align-items: center; gap: 10px; font: 600 9.5px/1 'IBM Plex Mono', monospace;
  letter-spacing: .17em; text-transform: uppercase; color: var(--lime); margin-bottom: 15px; }
.cover-kicker .bar { width: 34px; height: 2px; background: var(--lime); }
.cover h1 { font-family: 'Instrument Serif', serif; font-weight: 400; font-size: 63px; line-height: .98; letter-spacing: -0.022em;
  color: #FBF7EC; margin: 0 0 15px; }
.cover h1 em { font-style: italic; color: var(--lime); }
.cover .cover-sub { font-family: 'Instrument Serif', serif; font-style: italic; font-size: 22px; line-height: 1.22; color: var(--accent-lite); margin: 0 0 12px; max-width: 5.3in; }
.cover .cover-deck { font-size: 12.8px; line-height: 1.6; color: #BDB5A4; margin: 0 0 20px; max-width: 4.85in; }
.cover .cover-list { list-style: none; margin: 0; padding: 0; display: grid; gap: 7px; max-width: 4.6in; }
.cover .cover-list li { font-size: 11.4px; line-height: 1.35; color: #E6DFD0; display: flex; gap: 10px; align-items: baseline; }
.cover .cover-list li span.n { font: 500 8.6px/1 'IBM Plex Mono', monospace; color: var(--lime); letter-spacing: .06em; }
.cover-bottom { margin-top: auto; position: relative; z-index: 2; display: flex; justify-content: space-between; align-items: flex-end;
  border-top: 1px solid rgba(255,255,255,.16); padding-top: 13px; }
.cover-meta { display: flex; gap: 22px; font: 400 8.2px/1.5 'IBM Plex Mono', monospace; letter-spacing: .08em; text-transform: uppercase; color: #8E8779; }
.cover-meta b { display: block; color: #EDE6D7; font-weight: 500; }
.cover-cta { font: 600 8.6px/1 'IBM Plex Mono', monospace; letter-spacing: .12em; text-transform: uppercase; color: #14140F;
  background: var(--lime); border-radius: 999px; padding: 9px 13px; }
.cover .spine { background: var(--accent); }
.cover .foot { color: #777163; }
.cover .foot .dot { background: var(--lime); }

.tag-row { display: flex; gap: 6px; margin-top: 9px; }
.tag { font: 600 7.6px/1 'Manrope', sans-serif; letter-spacing: .1em; text-transform: uppercase; padding: 5px 8px; border-radius: 999px; background: var(--soft); color: var(--accent-ink); }
.closing { font-family: 'Instrument Serif', serif; font-style: italic; font-size: 14px; color: #5C5548; margin-top: 9px; }
"""


# ---------------------------------------------------------------------------
# Pure-vector diagrams (no <text> elements, so PDF text extraction stays clean)
# ---------------------------------------------------------------------------

def svg_wrap(body: str, view_w: int = 640, view_h: int = 96) -> str:
    return (f'<svg viewBox="0 0 {view_w} {view_h}" xmlns="http://www.w3.org/2000/svg" '
            f'preserveAspectRatio="xMidYMid meet">{body}</svg>')


def svg_contour() -> str:
    ellipses = "".join(
        f'<ellipse cx="182" cy="50" rx="{r * 1.55:.1f}" ry="{r * 0.86:.1f}" fill="none" stroke="var(--accent)" '
        f'stroke-width="1.4" opacity="{0.75 - i * 0.08:.2f}" transform="rotate(-12 182 50)"/>'
        for i, r in enumerate((66, 53, 41, 30, 20))
    )
    path = ('<path d="M 60 18 C 98 22, 120 38, 138 48 S 160 56, 176 52" fill="none" stroke="var(--accent-ink)" '
            'stroke-width="2.6" stroke-linecap="round"/>'
            '<path d="M 60 18 C 98 22, 120 38, 138 48 S 160 56, 176 52" fill="none" stroke="var(--lime)" '
            'stroke-width="2.6" stroke-dasharray="2 9" stroke-linecap="round"/>')
    pts = "".join(f'<circle cx="{x}" cy="{y}" r="{r}" fill="var(--accent-ink)" stroke="#F7F2E7" stroke-width="2"/>'
                  for x, y, r in ((60, 18, 5.5), (98, 27, 5), (128, 41, 4.5), (153, 51, 4), (178, 52, 6)))
    extra = "".join(f'<line x1="{x}" y1="14" x2="{x + 22}" y2="14" stroke="#B9AE98" stroke-width="1" opacity=".6"/>'
                    for x in (420, 462, 504))
    return svg_wrap(
        f'{ellipses}{path}{pts}'
        '<circle cx="178" cy="52" r="11" fill="none" stroke="var(--lime)" stroke-width="1.6"/>'
        '<path d="M 300 22 H 380" stroke="#C9BEA8" stroke-width="1" stroke-dasharray="2 5"/>'
        '<rect x="416" y="34" width="150" height="28" rx="14" fill="var(--soft)" stroke="var(--accent)" stroke-width="1.2" opacity=".85"/>'
        '<path d="M 432 48 H 550" stroke="var(--accent)" stroke-width="2.4" stroke-linecap="round" stroke-dasharray="1 8"/>'
        '<circle cx="437" cy="48" r="5" fill="var(--accent-ink)"/><circle cx="471" cy="48" r="5" fill="var(--accent-ink)"/>'
        '<circle cx="505" cy="48" r="5" fill="var(--accent-ink)"/><circle cx="539" cy="48" r="7" fill="var(--lime)" stroke="var(--accent-ink)" stroke-width="1.6"/>'
        f'{extra}'
    )


def svg_loss_curve() -> str:
    return svg_wrap(
        '<path d="M 46 12 V 84 H 610" fill="none" stroke="#A89E8A" stroke-width="1.4" stroke-linecap="round"/>'
        '<path d="M 58 20 C 120 22, 150 58, 230 68 S 420 76, 590 78" fill="none" stroke="var(--accent)" stroke-width="2.6" stroke-linecap="round"/>'
        '<path d="M 58 22 C 110 12, 130 8, 170 6" fill="none" stroke="var(--accent-ink)" stroke-width="2" stroke-dasharray="4 5" stroke-linecap="round"/>'
        '<path d="M 58 76 C 150 76, 250 77, 590 78" fill="none" stroke="#B9AE98" stroke-width="1.4" stroke-dasharray="2 5"/>'
        + "".join(f'<circle cx="{x}" cy="{y}" r="5" fill="var(--lime)" stroke="var(--accent-ink)" stroke-width="1.8"/>'
                  for x, y in ((105, 27), (160, 50), (225, 67), (330, 75)))
        + '<rect x="454" y="22" width="142" height="30" rx="15" fill="#171612"/>'
          '<path d="M 470 37 H 580" stroke="var(--lime)" stroke-width="2" stroke-dasharray="1 7" stroke-linecap="round"/>'
          '<circle cx="482" cy="37" r="4.5" fill="#F7F2E7"/><circle cx="566" cy="37" r="4.5" fill="var(--lime)"/>'
    )


def svg_sigmoid() -> str:
    return svg_wrap(
        '<rect x="46" y="10" width="220" height="76" rx="8" fill="var(--soft)" opacity=".7"/>'
        '<rect x="486" y="10" width="124" height="76" rx="8" fill="var(--accent)" opacity=".12"/>'
        '<path d="M 46 12 V 86 H 610" fill="none" stroke="#A89E8A" stroke-width="1.5" stroke-linecap="round"/>'
        '<path d="M 330 10 V 86" stroke="#A89E8A" stroke-width="1.3" stroke-dasharray="4 5"/>'
        '<path d="M 46 86 H 610" stroke="#A89E8A" stroke-width="1" opacity=".0"/>'
        '<path d="M 50 82 C 190 82, 240 76, 288 52 S 392 16, 606 16" fill="none" stroke="var(--accent)" stroke-width="3" stroke-linecap="round"/>'
        '<circle cx="288" cy="52" r="7.5" fill="var(--lime)" stroke="var(--accent-ink)" stroke-width="2"/>'
        '<circle cx="228" cy="71" r="4.5" fill="var(--accent-ink)"/><circle cx="374" cy="27" r="4.5" fill="var(--accent-ink)"/>'
        '<path d="M 46 16 H 120" stroke="var(--accent-ink)" stroke-width="1.6" stroke-dasharray="2 5"/>'
        '<rect x="480" y="34" width="136" height="30" rx="15" fill="var(--accent)"/>'
        '<circle cx="500" cy="49" r="6" fill="var(--lime)"/><path d="M 514 49 H 598" stroke="#fff" stroke-width="2" stroke-dasharray="1 8" opacity=".75"/>'
    )


def svg_network() -> str:
    layers = [(96, [26, 48, 70]), (250, [16, 40, 64, 84]), (410, [28, 52, 74]), (552, [48])]
    parts = []
    for (x1, ys1), (x2, ys2) in zip(layers, layers[1:]):
        for y1 in ys1:
            for y2 in ys2:
                parts.append(f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="#B9AE98" stroke-width="1" opacity=".55"/>')
    parts.append('<path d="M 96 48 L 250 40 L 410 52 L 552 48" fill="none" stroke="var(--accent)" stroke-width="3.2" stroke-linecap="round" stroke-linejoin="round"/>')
    parts.append('<path d="M 552 48 L 410 52 L 250 40 L 96 48" fill="none" stroke="var(--lime)" stroke-width="2.2" stroke-dasharray="3 6" stroke-linecap="round"/>')
    for x, ys in layers:
        for y in ys:
            fill = "var(--accent)" if x in (96, 250) else ("var(--lime)" if x == 552 else "var(--soft)")
            stroke = "var(--accent-ink)" if fill != "var(--accent)" else "var(--accent-ink)"
            parts.append(f'<circle cx="{x}" cy="{y}" r="{9 if x == 552 else 7}" fill="{fill}" stroke="{stroke}" stroke-width="2"/>')
    parts.append('<rect x="164" y="42" width="74" height="5" rx="2.5" fill="var(--accent-ink)"/>')
    parts.append('<rect x="324" y="44" width="74" height="5" rx="2.5" fill="var(--accent-ink)" opacity=".6"/>')
    parts.append('<rect x="466" y="45" width="70" height="5" rx="2.5" fill="var(--accent)" opacity=".25"/>')
    return svg_wrap("".join(parts), 640, 96)


def svg_boundary() -> str:
    parts = ['<path d="M 40 78 C 160 72, 300 58, 600 14" fill="none" stroke="var(--accent)" stroke-width="2.8" stroke-linecap="round"/>',
             '<path d="M 40 78 C 160 72, 300 58, 600 14 L 600 92 H 40 Z" fill="var(--accent)" opacity=".07"/>']
    import random
    rng = random.Random(7)
    for _ in range(24):
        x = rng.randint(60, 590)
        yb = 78 - (x - 40) * 0.107 + rng.randint(-16, 16) + 10
        y = max(8, min(88, yb - rng.randint(10, 24)))
        parts.append(f'<circle cx="{x}" cy="{y}" r="4.2" fill="var(--accent)" opacity=".85"/>')
    for _ in range(24):
        x = rng.randint(60, 590)
        yb = 78 - (x - 40) * 0.107 + rng.randint(-12, 12) + 10
        y = max(10, min(88, yb + rng.randint(9, 22)))
        parts.append(f'<circle cx="{x}" cy="{y}" r="4.2" fill="var(--lime)" stroke="var(--accent-ink)" stroke-width="1.2"/>')
    return svg_wrap("".join(parts))


def svg_bias_variance() -> str:
    return svg_wrap(
        '<path d="M 46 12 V 86 H 612" fill="none" stroke="#A89E8A" stroke-width="1.4" stroke-linecap="round"/>'
        '<path d="M 58 20 C 130 66, 250 80, 590 80" fill="none" stroke="var(--accent)" stroke-width="2.4" stroke-linecap="round"/>'
        '<path d="M 58 82 C 240 80, 420 46, 592 12" fill="none" stroke="var(--accent-ink)" stroke-width="2.4" stroke-linecap="round"/>'
        '<path d="M 58 80 C 180 80, 240 78, 296 74 S 400 68, 440 66 S 530 68, 592 74" fill="none" stroke="var(--lime)" stroke-width="3" stroke-linecap="round"/>'
        '<line x1="305" y1="10" x2="305" y2="86" stroke="#A89E8A" stroke-width="1.2" stroke-dasharray="3 5"/>'
        '<circle cx="305" cy="74" r="8" fill="var(--lime)" stroke="var(--accent-ink)" stroke-width="2.2"/>'
        '<rect x="452" y="26" width="140" height="28" rx="14" fill="var(--soft)" stroke="var(--accent)" stroke-width="1.2"/>'
        '<path d="M 468 40 H 576" stroke="var(--accent-ink)" stroke-width="2" stroke-dasharray="1 7" stroke-linecap="round"/>'
    )


def svg_regularization() -> str:
    ell = "".join(
        f'<ellipse cx="312" cy="52" rx="{r * 2.1:.1f}" ry="{r * 0.82:.1f}" fill="none" stroke="var(--accent)" '
        f'stroke-width="1.5" opacity="{0.8 - i * 0.11:.2f}" transform="rotate(-16 312 52)"/>'
        for i, r in enumerate((56, 43, 31, 20))
    )
    return svg_wrap(
        '<path d="M 76 22 V 84 H 240" fill="none" stroke="#A89E8A" stroke-width="1.4"/>'
        '<path d="M 158 10 L 226 52 L 158 92 L 90 52 Z" fill="var(--soft)" stroke="var(--accent)" stroke-width="2.4"/>'
        '<circle cx="122" cy="52" r="33" fill="var(--lime)" opacity=".32" stroke="var(--lime)" stroke-width="2.2"/>'
        '<circle cx="122" cy="52" r="5" fill="var(--accent-ink)"/>'
        f'{ell}'
        '<circle cx="373" cy="34" r="6.5" fill="var(--lime)" stroke="var(--accent-ink)" stroke-width="2"/>'
        '<path d="M 373 34 L 420 22" stroke="var(--accent-ink)" stroke-width="1.6" stroke-dasharray="3 4"/>'
        '<rect x="450" y="36" width="142" height="30" rx="15" fill="#171612"/>'
        '<circle cx="470" cy="51" r="5" fill="var(--lime)"/><path d="M 484 51 H 576" stroke="#F7F2E7" stroke-width="2" stroke-dasharray="1 8" opacity=".8"/>'
    )


def svg_overfit() -> str:
    return svg_wrap(
        '<path d="M 46 12 V 86 H 612" fill="none" stroke="#A89E8A" stroke-width="1.4" stroke-linecap="round"/>'
        '<path d="M 58 34 C 150 50, 220 68, 590 82" fill="none" stroke="var(--accent-ink)" stroke-width="2.4" stroke-linecap="round"/>'
        '<path d="M 58 82 C 150 70, 210 44, 300 40 S 400 52, 500 38 S 560 22, 592 14" fill="none" stroke="var(--accent)" stroke-width="2.8" stroke-linecap="round"/>'
        '<line x1="306" y1="10" x2="306" y2="86" stroke="#A89E8A" stroke-width="1.2" stroke-dasharray="3 5"/>'
        '<circle cx="306" cy="40" r="8" fill="var(--lime)" stroke="var(--accent-ink)" stroke-width="2.2"/>'
        '<path d="M 332 40 C 380 44, 430 44, 590 16 L 590 14 C 500 28, 430 40, 332 40 Z" fill="var(--accent)" opacity=".13"/>'
        '<rect x="420" y="58" width="164" height="26" rx="13" fill="var(--soft)" stroke="var(--accent)" stroke-width="1.2"/>'
        '<path d="M 436 71 H 568" stroke="var(--accent-ink)" stroke-width="2" stroke-dasharray="1 7" stroke-linecap="round"/>'
    )


def svg_fit() -> str:
    pts = [(82, 72), (128, 64), (166, 66), (206, 52), (248, 58), (292, 42), (334, 46), (382, 32), (426, 36), (482, 22), (536, 24)]
    parts = ['<path d="M 40 86 H 610" stroke="#C9BEA8" stroke-width="1" stroke-dasharray="2 6"/>',
             '<path d="M 46 10 V 84" stroke="#C9BEA8" stroke-width="1" stroke-dasharray="2 6"/>']
    # residuals
    for x, y in pts:
        yhat = 78 - (x - 70) * 0.115
        parts.append(f'<line x1="{x}" y1="{y}" x2="{x}" y2="{yhat:.1f}" stroke="var(--accent)" stroke-width="1.3" stroke-dasharray="2 4" opacity=".65"/>')
    parts.append('<path d="M 66 79 L 572 20" stroke="var(--accent-ink)" stroke-width="2.8" stroke-linecap="round"/>')
    for x, y in pts:
        fill = "var(--lime)" if (x // 80) % 2 == 0 else "var(--accent)"
        parts.append(f'<circle cx="{x}" cy="{y}" r="5.2" fill="{fill}" stroke="var(--accent-ink)" stroke-width="1.6"/>')
    return svg_wrap("".join(parts))


def svg_bars() -> str:
    heights = [26, 62, 38, 14, 8]
    fills = ["var(--soft)", "var(--lime)", "var(--soft)", "var(--soft)", "var(--soft)"]
    parts = ['<path d="M 70 84 H 580" stroke="#C9BEA8" stroke-width="1.2"/>']
    for i, (h, f) in enumerate(zip(heights, fills)):
        x = 150 + i * 76
        y = 84 - h
        stroke = "var(--accent-ink)" if i == 1 else "var(--accent)"
        parts.append(f'<rect x="{x}" y="{y}" width="42" height="{h}" rx="9" fill="{f}" stroke="{stroke}" stroke-width="2"/>')
        if i == 1:
            parts.append(f'<circle cx="{x + 21}" cy="{y - 10}" r="5" fill="var(--accent-ink)"/>')
    # probability distribution bar on the right
    seg = [(500, 44, "var(--soft)"), (544, 20, "var(--lime)"), (564, 30, "var(--soft)"), (594, 8, "var(--soft)")]
    for x, w, f in seg:
        parts.append(f'<rect x="{x}" y="34" width="{w}" height="16" rx="5" fill="{f}" stroke="var(--accent)" stroke-width="1.4"/>')
    return svg_wrap("".join(parts))


def svg_generic() -> str:
    return svg_wrap(
        '<path d="M 40 70 C 130 70, 170 28, 250 30 S 360 72, 450 40 S 540 22, 600 26" fill="none" stroke="var(--accent)" stroke-width="2.8" stroke-linecap="round"/>'
        + "".join(f'<circle cx="{x}" cy="{y}" r="5.5" fill="var(--lime)" stroke="var(--accent-ink)" stroke-width="1.8"/>'
                  for x, y in ((40, 70), (250, 30), (450, 40), (600, 26)))
        + '<path d="M 40 82 H 600" stroke="#C9BEA8" stroke-width="1" stroke-dasharray="2 6"/>'
    )


DIAGRAMS = {
    "contour": svg_contour, "loss": svg_loss_curve, "sigmoid": svg_sigmoid, "network": svg_network,
    "boundary": svg_boundary, "bias_variance": svg_bias_variance, "regularization": svg_regularization,
    "overfit": svg_overfit, "fit": svg_fit, "bars": svg_bars,
}


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------

_SUB_DICT = {
    "₀": "0", "₁": "1", "₂": "2", "₃": "3", "₄": "4", "₅": "5", "₆": "6", "₇": "7", "₈": "8", "₉": "9",
    "₌": "=", "₊": "+", "₋": "−", "₍": "(", "₎": ")", "ᵢ": "i", "ⱼ": "j", "ₖ": "k", "ₘ": "m", "ₙ": "n",
}
_SUP_DICT = {
    "⁰": "0", "¹": "1", "²": "2", "³": "3", "⁴": "4", "⁵": "5", "⁶": "6", "⁷": "7", "⁸": "8", "⁹": "9",
    "⁻": "−", "⁺": "+", "⁽": "(", "⁾": ")", "ᵏ": "k", "ᵐ": "m", "ˡ": "l", "ⁿ": "n", "ˣ": "x", "ʸ": "y", "ᶻ": "z",
}
_SUB_MAP = str.maketrans(_SUB_DICT)
_SUP_MAP = str.maketrans(_SUP_DICT)
_SUB_RE = re.compile("[" + "".join(_SUB_DICT.keys()) + "]+")
_SUP_RE = re.compile("[" + "".join(_SUP_DICT.keys()) + "]+")


def mathify(html: str) -> str:
    """Turn Unicode sub/superscript runs into real tags so webfonts never show tofu boxes."""
    html = _SUB_RE.sub(lambda m: f"<sub>{m.group(0).translate(_SUB_MAP)}</sub>", html)
    html = _SUP_RE.sub(lambda m: f"<sup>{m.group(0).translate(_SUP_MAP)}</sup>", html)
    return html


def render_block(block: dict) -> str:
    kind = block["kind"]
    if kind == "p":
        return f'<p>{mathify(block["text"])}</p>'
    if kind == "bullets":
        return '<ul class="bullets">' + "".join(f"<li>{mathify(x)}</li>" for x in block["items"]) + "</ul>"
    if kind == "numbered":
        return '<ol class="numbered">' + "".join(f"<li>{mathify(x)}</li>" for x in block["items"]) + "</ol>"
    if kind == "definition":
        label = block.get("label", "Definition")
        return f'<div class="definition"><div class="label">{label}</div><p>{mathify(block["text"])}</p></div>'
    if kind == "callout":
        label = block.get("label", "Intuition")
        return f'<div class="callout"><div class="label">{label}</div><p>{mathify(block["text"])}</p></div>'
    if kind == "formula":
        note = f'<div class="note">{mathify(block["note"])}</div>' if block.get("note") else ""
        return (f'<div class="formula"><div class="label">{block.get("label", "Formula")}</div>'
                f'<div class="expr">{mathify(block["expr"])}</div>{note}</div>')
    if kind == "figure":
        fn = DIAGRAMS.get(block.get("diagram", "generic"), svg_generic)
        return f'<div class="figure">{fn()}</div>'
    raise ValueError(f"unknown block kind: {kind}")


def render_page(page: dict, lecture: dict, index: int, total: int) -> str:
    css_vars = (f'--accent:{lecture["accent"]};--accent-ink:{lecture["accent_ink"]};--accent-lite:{lecture["accent_lite"]};'
                f'--soft:{lecture["soft"]};--lime:{lecture["lime"]};--lecture:{lecture["num"]:02d}')
    if page["kind"] == "cover":
        items = "".join(f'<li><span class="n">{i:02d}</span><span>{t}</span></li>' for i, t in enumerate(page["outline"], 1))
        art = (
            '<svg class="art" viewBox="0 0 600 600" xmlns="http://www.w3.org/2000/svg">'
            '<circle cx="360" cy="300" r="238" fill="none" stroke="var(--accent)" stroke-width="1.4" opacity=".7"/>'
            '<circle cx="360" cy="300" r="190" fill="none" stroke="var(--accent)" stroke-width="1.4" opacity=".5"/>'
            '<circle cx="360" cy="300" r="142" fill="var(--accent)" opacity=".92"/>'
            '<circle cx="360" cy="300" r="86" fill="none" stroke="var(--lime)" stroke-width="2" stroke-dasharray="3 12" opacity=".8"/>'
            '<circle cx="360" cy="300" r="26" fill="var(--lime)"/>'
            + "".join(
                f'<ellipse cx="360" cy="300" rx="{r}" ry="{r * 0.42:.0f}" fill="none" stroke="var(--accent-lite)" '
                f'stroke-width="1" opacity=".35" transform="rotate({a} 360 300)"/>'
                for r, a in ((262, -28), (262, 22), (220, -55), (300, 8))
            )
            + '<circle cx="134" cy="160" r="9" fill="var(--lime)"/><circle cx="548" cy="418" r="7" fill="var(--accent-lite)"/>'
            '<path d="M 40 470 C 140 420, 220 500, 330 470" fill="none" stroke="var(--lime)" stroke-width="2" stroke-dasharray="2 9" opacity=".8"/>'
            '</svg>'
        )
        art2 = (
            '<svg class="art2" viewBox="0 0 400 400" xmlns="http://www.w3.org/2000/svg">'
            '<path d="M 0 300 C 80 240, 170 330, 260 250 S 360 170, 420 190" fill="none" stroke="var(--accent)" stroke-width="1.5" opacity=".55"/>'
            '<path d="M 0 340 C 80 280, 170 370, 260 290 S 360 210, 420 230" fill="none" stroke="var(--lime)" stroke-width="1.4" opacity=".4" stroke-dasharray="4 8"/>'
            '<circle cx="300" cy="200" r="56" fill="var(--accent)" opacity=".16"/>'
            '</svg>'
        )
        return f"""
<section class="page cover" style="{css_vars}">
  <div class="spine"></div>{art}{art2}
  <div class="page-pad">
    <div class="cover-top">
      <div class="cover-brand">CS 230 · Machine Learning Foundations</div>
      <div class="cover-chip">Lecture {lecture['num']:02d} / 04</div>
    </div>
    <div class="cover-main">
      <div class="cover-kicker"><span class="bar"></span>{page['kicker']}</div>
      <h1>{page['title']}</h1>
      <div class="cover-sub">{page['subtitle']}</div>
      <p class="cover-deck">{page['deck']}</p>
      <ul class="cover-list">{items}</ul>
    </div>
    <div class="cover-bottom">
      <div class="cover-meta">
        <div>Term<b>Spring 2026</b></div>
        <div>Format<b>6 pages · 4 topics</b></div>
        <div>Study time<b>~35 minutes</b></div>
      </div>
      <div class="cover-cta">{page.get('cta', 'Read · Ask · Practise')}</div>
    </div>
  </div>
  <footer class="foot"><span><span class="dot"></span>CS 230 · Lecture {lecture['num']:02d}</span><span>Cover</span></footer>
</section>"""
    content = "".join(render_block(b) for b in page["blocks"])
    return f"""
<section class="page" style="{css_vars}">
  <div class="spine"></div>
  <div class="page-pad">
    <div class="topbar"><span><b>CS 230</b> · Machine Learning Foundations</span><span>Lecture {lecture['num']:02d} · {page.get('tag', '')}</span></div>
    <h2 class="title">{page['title']}</h2>
    <p class="deck">{page['deck']}</p>
    <div class="rule"></div>
    <div class="content">{content}</div>
  </div>
  <footer class="foot"><span><span class="dot"></span>CS 230 · {lecture['short']}</span><span>p. {index:02d} / {total:02d}</span></footer>
</section>"""


def build_html(lecture: dict) -> str:
    pages = lecture["pages"]
    body = "".join(render_page(p, lecture, i + 1, len(pages)) for i, p in enumerate(pages))
    title = f"CS 230 · Lecture {lecture['num']:02d} — {lecture['title']}"
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>{title}</title>
<style>{build_css()}</style></head>
<body>{body}</body></html>"""


MEASURE_JS = r"""
() => {
  const out = [];
  document.querySelectorAll('.page').forEach((p, i) => {
    const content = p.querySelector('.content');
    const foot = p.querySelector('.foot');
    if (!content || !foot) { out.push({page: i + 1, overflow: 0}); return; }
    const limit = foot.getBoundingClientRect().top - 12;
    const bottom = content.getBoundingClientRect().bottom;
    out.push({page: i + 1, overflow: Math.round(Math.max(0, bottom - limit)), height: Math.round(content.getBoundingClientRect().height)});
  });
  return out;
}
"""


def build_pdfs(only: list[int] | None = None) -> list[dict]:
    from playwright.sync_api import sync_playwright

    results = []
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=CHROME, headless=True, args=["--no-sandbox", "--font-render-hinting=none"])
        ctx = browser.new_context(viewport={"width": 816, "height": 1056}, device_scale_factor=1)
        for lecture in LECTURES:
            if only and lecture["num"] not in only:
                continue
            html = build_html(lecture)
            html_path = BUILD / f"lecture-{lecture['num']:02d}.html"
            html_path.write_text(html, encoding="utf-8")
            page = ctx.new_page()
            page.set_content(html, wait_until="load")
            page.evaluate("() => document.fonts.ready")
            page.wait_for_timeout(180)
            measures = page.evaluate(MEASURE_JS)
            pdf_path = OUT / lecture["file"]
            page.pdf(path=str(pdf_path), width="8.5in", height="11in", print_background=True,
                     prefer_css_page_size=True, margin={"top": "0", "right": "0", "bottom": "0", "left": "0"})
            page.close()
            results.append({
                "lecture": lecture["num"], "file": lecture["file"], "pages": len(lecture["pages"]),
                "overflow": [(m["page"], m["overflow"]) for m in measures if m["overflow"] > 0],
                "measures": measures,
            })
            print(f"[build] {lecture['file']}  overflow={[(m['page'], m['overflow']) for m in measures if m['overflow'] > 0]}")
        browser.close()
    return results


def main() -> None:
    t0 = time.time()
    only = [int(x) for x in sys.argv[1:]] if len(sys.argv) > 1 else None
    results = build_pdfs(only)
    notes_path = OUT / "section-05-optimization-study-notes.md"
    notes_path.write_text(NOTES_MD.strip() + "\n", encoding="utf-8")
    (BUILD / "build_report.json").write_text(json.dumps(results, indent=1), encoding="utf-8")
    bad = [(r["lecture"], p, ov) for r in results for p, ov in r["overflow"]]
    print(f"[build] done in {time.time() - t0:.1f}s; notes -> {notes_path.name}")
    if bad:
        print(f"[build] WARNING: content overflows the printable area on: {bad}")
        sys.exit(2)


if __name__ == "__main__":
    main()
