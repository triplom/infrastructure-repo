#!/usr/bin/env python3
"""Render a text log as terminal-style PNG pages for the thesis (presentation only: the log is the evidence).

usage: term_shot.py LOG OUT_PREFIX [--title TEXT] [--lines N] [--cols N]
Writes OUT_PREFIX-01.png, OUT_PREFIX-02.png, ... The images carry no date, so rendering the same log twice gives the same file.
Needs Pillow; uses DejaVu Sans Mono when available.
"""
import argparse
import pathlib
import re
import sys
import textwrap

from PIL import Image, ImageDraw, ImageFont

BG, FG, DIM = (30, 30, 30), (212, 212, 212), (140, 140, 140)
COLOURS = [(re.compile(r"^ok\b"), (106, 190, 114)), (re.compile(r"^FAIL\b|^ERROR\b"), (240, 96, 96)),
           (re.compile(r"^(--|==)"), (86, 182, 214)), (re.compile(r"^RESULT\b"), (229, 192, 123)),
           (re.compile(r"^MEASURE\b"), (198, 120, 221)), (re.compile(r"^WARNING\b"), (229, 192, 123))]
FONTS = ["/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf", "/usr/share/fonts/dejavu/DejaVuSansMono.ttf"]


def load_font(size):
    for f in FONTS:
        if pathlib.Path(f).exists():
            return ImageFont.truetype(f, size)
    return ImageFont.load_default()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("log")
    ap.add_argument("out_prefix")
    ap.add_argument("--title", default="")
    ap.add_argument("--lines", type=int, default=44)
    ap.add_argument("--cols", type=int, default=112)
    a = ap.parse_args()
    lines = []
    for raw in pathlib.Path(a.log).read_text(errors="replace").splitlines():
        raw = re.sub(r"\x1b\[[0-9;]*m", "", raw).expandtabs(4)
        lines += textwrap.wrap(raw, a.cols, subsequent_indent="     ", drop_whitespace=False) or [""]
    pages = [lines[i:i + a.lines] for i in range(0, len(lines), a.lines)] or [[]]
    font, size, lh, margin, bar = load_font(15), 15, 21, 18, 34
    cw = font.getlength("M")
    width = int(cw * a.cols + 2 * margin)
    out = pathlib.Path(a.out_prefix)
    out.parent.mkdir(parents=True, exist_ok=True)
    for n, page in enumerate(pages, 1):
        img = Image.new("RGB", (width, bar + margin + lh * a.lines + margin), BG)
        d = ImageDraw.Draw(img)
        d.rectangle([0, 0, width, bar], fill=(45, 45, 45))
        for i, c in enumerate(((255, 95, 86), (255, 189, 46), (39, 201, 63))):
            d.ellipse([margin + i * 22, 11, margin + i * 22 + 12, 23], fill=c)
        d.text((margin + 84, 8), f"{a.title}   [{n}/{len(pages)}]".strip(), font=font, fill=DIM)
        y = bar + margin
        for line in page:
            colour = next((c for rx, c in COLOURS if rx.search(line)), FG)
            d.text((margin, y), line, font=font, fill=colour)
            y += lh
        img.save(f"{a.out_prefix}-{n:02d}.png", optimize=True)
    print(f"wrote {len(pages)} PNG page(s) with prefix {a.out_prefix}")


if __name__ == "__main__":
    sys.exit(main())
