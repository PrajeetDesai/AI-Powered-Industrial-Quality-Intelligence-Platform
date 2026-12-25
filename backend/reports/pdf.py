"""PDF version of a report: landscape A4, tables that continue over pages, and small vector charts."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
from xml.sax.saxutils import escape

import pandas as pd
from reportlab.graphics.shapes import Circle, Drawing, Line, PolyLine, Rect, String
from reportlab.lib.colors import HexColor
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import BaseDocTemplate, CondPageBreak, Frame, KeepTogether, PageTemplate, Paragraph, Spacer, Table

from backend.reports.content import number_text

FONTS = Path(__file__).parent / "fonts"
TEXT, BOLD, SIZE, PAD = "DejaVuSans", "DejaVuSans-Bold", 7.2, 8
INK, MUTED, LINE, HEAD, BLUE, RED = (HexColor(c) for c in ("#191919", "#5c6368", "#dfe3e6", "#f1f4f5", "#257de0", "#dc3c3d"))
MARGIN, MAX_ROWS = 14 * mm, 400
WIDTH = landscape(A4)[0] - 2 * MARGIN

for _n in (TEXT, BOLD):
    pdfmetrics.registerFont(TTFont(_n, str(FONTS / f"{_n}.ttf")))
CELL = ParagraphStyle("cell", fontName=TEXT, fontSize=SIZE, leading=SIZE * 1.3, textColor=INK)
HEADER = ParagraphStyle("header", parent=CELL, fontName=BOLD)
HEADER_RIGHT = ParagraphStyle("header_right", parent=HEADER, alignment=TA_RIGHT)
H1 = ParagraphStyle("h1", fontName=BOLD, fontSize=16, leading=20, textColor=INK)
H2 = ParagraphStyle("h2", fontName=BOLD, fontSize=10.5, leading=14, spaceBefore=11, spaceAfter=3, textColor=INK)
NOTE = ParagraphStyle("note", fontName=TEXT, fontSize=7.6, leading=10.5, spaceAfter=5, textColor=MUTED)


class _Pages(Canvas):
    """Writes "Page 2 of 7", the title and the data notice on every page once the number of pages is known."""

    def __init__(self, *args, title: str, notice: str | None, **kwargs):
        super().__init__(*args, **kwargs)
        self._title_text, self._notice, self._states = title, notice, []

    def showPage(self):
        self._states.append(dict(self.__dict__))
        self._startPage()

    def save(self):
        for i, state in enumerate(self._states, 1):
            self.__dict__.update(state)
            self.setFont(TEXT, 7)
            self.setFillColor(MUTED)
            self.drawString(MARGIN, 8 * mm, f"Industrial AI, {self._title_text}")
            self.drawRightString(MARGIN + WIDTH, 8 * mm, f"Page {i} of {len(self._states)}")
            if self._notice:
                self.setFont(BOLD, 7)
                self.setFillColor(HexColor("#7a5200"))
                self.drawCentredString(MARGIN + WIDTH / 2, 8 * mm, "DEMO DATA, not real production")
            super().showPage()
        super().save()


def _texts(t: pd.DataFrame) -> pd.DataFrame:
    """Cells as text. A column that measures one thing gets the same number of decimals in every row."""
    out = pd.DataFrame({c: t[c].map(number_text) for c in t.columns}, dtype=object)
    if "Parameter" not in t.columns:
        for c in t.columns:
            if pd.api.types.is_float_dtype(t[c]):
                digits = max((len(s.partition(".")[2]) for s in out[c]), default=0)
                out[c] = [f"{v:.{digits}f}" if s else "" for v, s in zip(t[c], out[c])]
    return out.drop(columns=[c for c in ("Line", "Product", "Note", "Remarks") if c in out and (out[c] == "").all()])


def _widths(t: pd.DataFrame) -> list[float]:
    """Give every column its longest word; share the rest of the page by how much longer the cells are."""
    least, full = [], []
    for c in t.columns:
        cells = t[c].head(150)
        words = max((stringWidth(w, f, SIZE) for text, f in [(str(c), BOLD), *((x, TEXT) for x in cells)] for w in text.split()), default=0)
        least.append(min(words, 130) + PAD + 0.5)
        full.append(min(max((stringWidth(x, TEXT, SIZE) for x in cells), default=0), 330) + PAD + 0.5)
    full = [max(a, b) for a, b in zip(least, full)]
    if sum(least) >= WIDTH:
        return [w * WIDTH / sum(least) for w in least]
    rest, wish = WIDTH - sum(least), sum(f - a for a, f in zip(least, full))
    if wish > rest:
        return [a + rest * (f - a) / wish for a, f in zip(least, full)]
    return [f + (rest - wish) * f / sum(full) for f in full] if sum(full) > WIDTH * 0.6 else full


def _grid(t: pd.DataFrame) -> Table:
    text = _texts(t)
    widths, numeric = _widths(text), [pd.api.types.is_numeric_dtype(t[c]) for c in text.columns]

    def cell(s, width):
        return Paragraph(escape(s), CELL) if stringWidth(s, TEXT, SIZE) > width - PAD else s

    rows = [[Paragraph(escape(str(c)), HEADER_RIGHT if n else HEADER) for c, n in zip(text.columns, numeric)]] + [[cell(s, w) for s, w in zip(r, widths)] for r in text.itertuples(index=False)]
    out = Table(rows, colWidths=widths, repeatRows=1, hAlign="LEFT")
    out.setStyle([("FONT", (0, 0), (-1, -1), TEXT, SIZE), ("TEXTCOLOR", (0, 0), (-1, -1), INK), ("LEADING", (0, 0), (-1, -1), SIZE * 1.3), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                  ("BACKGROUND", (0, 0), (-1, 0), HEAD), ("LINEBELOW", (0, 0), (-1, -1), 0.4, LINE), ("LEFTPADDING", (0, 0), (-1, -1), PAD / 2), ("RIGHTPADDING", (0, 0), (-1, -1), PAD / 2),
                  ("TOPPADDING", (0, 0), (-1, -1), 2.6), ("BOTTOMPADDING", (0, 0), (-1, -1), 2.6), *(("ALIGN", (i, 1), (i, -1), "RIGHT") for i, n in enumerate(numeric) if n)])
    return out


# --- figures ----------------------------------------------------------------------------------------------------------
def _label(x, y, text, anchor="start", size=6.5, color=MUTED, font=TEXT):
    return String(x, y, text, fontName=font, fontSize=size, fillColor=color, textAnchor=anchor)


def _cut(text: str, width: float, size: float) -> str:
    while text and stringWidth(text, TEXT, size) > width:
        text = text[:-2].rstrip("…") + "…"
    return text


def _frame(d: Drawing, title: str):
    d.add(_label(0, d.height - 8, title, size=7.5, color=INK, font=BOLD))


def _axis(lo: float, hi: float, room: float = 0.08) -> tuple[float, float]:
    pad = (hi - lo) * room or abs(hi) * 0.01 or 1
    return lo - pad, hi + pad


def _trend(f: dict, w: float, h: float) -> Drawing:
    d, v = Drawing(w, h), f["values"]
    _frame(d, f["title"])
    limits = [x for x in (f["lsl"], f["usl"]) if x is not None]
    lo, hi = _axis(min(v + limits), max(v + limits), 0.17)
    x0, y0, pw, ph = 34, 14, w - 40, h - 30

    def y(value):
        return y0 + ph * (value - lo) / (hi - lo)

    for i in range(4):
        at = lo + (hi - lo) * i / 3
        d.add(Line(x0, y(at), x0 + pw, y(at), strokeColor=LINE, strokeWidth=0.4))
        d.add(_label(x0 - 3, y(at) - 2, f"{at:.{f['decimals']}f}", "end"))
    for name, value in (("Upper limit", f["usl"]), ("Lower limit", f["lsl"])):
        if value is not None:
            d.add(Line(x0, y(value), x0 + pw, y(value), strokeColor=RED, strokeWidth=0.8, strokeDashArray=[4, 2]))
            d.add(_label(x0 + pw, y(value) + 2, name, "end", 6))
    points = [(x0 + pw * i / max(1, len(v) - 1), y(value)) for i, value in enumerate(v)]
    if len(points) > 1:
        d.add(PolyLine([c for p in points for c in p], strokeColor=BLUE, strokeWidth=1.1))
    for px, py in points if len(points) <= 60 else []:
        d.add(Circle(px, py, 1.1, fillColor=BLUE, strokeColor=None))
    d.add(_label(x0, 3, f["ends"][0]))
    d.add(_label(x0 + pw, 3, f["ends"][1], "end"))
    return d


def _scatter(f: dict, w: float, h: float) -> Drawing:
    d = Drawing(w, h)
    _frame(d, f["title"])
    if not f["points"]:
        return d
    lo, hi = _axis(min(min(p) for p in f["points"]), max(max(p) for p in f["points"]))
    x0, y0, pw, ph = 34, 14, w - 44, h - 30

    def at(value, start, size):
        return start + size * (value - lo) / (hi - lo)

    for i in range(4):
        v = lo + (hi - lo) * i / 3
        d.add(Line(x0, at(v, y0, ph), x0 + pw, at(v, y0, ph), strokeColor=LINE, strokeWidth=0.4))
        d.add(_label(x0 - 3, at(v, y0, ph) - 2, f"{v:.{f['decimals']}f}", "end"))
        d.add(_label(at(v, x0, pw), 4, f"{v:.{f['decimals']}f}", "middle"))
    d.add(Line(x0, y0, x0 + pw, y0 + ph, strokeColor=MUTED, strokeWidth=0.7))
    for a, p in f["points"]:
        d.add(Circle(at(a, x0, pw), at(p, y0, ph), 1.9, fillColor=BLUE, strokeColor=HexColor("#ffffff"), strokeWidth=0.4))
    return d


def _bars(f: dict, w: float, h: float) -> Drawing:
    d, v = Drawing(w, h), f["values"]
    _frame(d, f["title"])
    top, left = max((abs(x) for x in v), default=0) or 1, w * 0.5
    room, mid, step = (w - left) / 2 - 26, left + (w - left) / 2, (h - 18) / max(1, len(v))
    d.add(Line(mid, 2, mid, h - 16, strokeColor=MUTED, strokeWidth=0.5))
    for i, (name, value) in enumerate(zip(f["labels"], v)):
        y, size = h - 18 - step * (i + 1), room * abs(value) / top
        d.add(Rect(mid if value > 0 else mid - size, y + step * 0.2, max(size, 0.4), step * 0.6, fillColor=RED if value > 0 else BLUE, strokeColor=None))
        d.add(_label(left - 4, y + step * 0.32, _cut(name, left - 6, 6.2), "end", 6.2, INK))
        d.add(_label(mid + size + 2 if value > 0 else mid - size - 2, y + step * 0.32, f"{value:+.3g}", "start" if value > 0 else "end", 6))
    return d


def _figures(figures: list[dict]) -> Table:
    n = min(3, max(2, len(figures)))
    w = WIDTH / n - 10
    draw = {"trend": (_trend, 92), "scatter": (_scatter, 130), "bars": (_bars, 88)}
    cells = [draw[f["type"]][0](f, w, draw[f["type"]][1]) for f in figures]
    cells += [""] * (-len(cells) % n)
    return Table([cells[i:i + n] for i in range(0, len(cells), n)], colWidths=[WIDTH / n] * n, hAlign="LEFT", style=[("LEFTPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 8)])


# --- document ---------------------------------------------------------------------------------------------------------
def write_pdf(path: Path, title: str, sections, notice: str | None, created: datetime) -> None:
    story = [Paragraph(escape(title), H1), Paragraph(f"Industrial AI, created {created:%Y-%m-%d %H:%M}", NOTE)]
    if notice:
        story.append(Table([[Paragraph(escape(notice), HEADER)]], colWidths=[WIDTH], style=[("BACKGROUND", (0, 0), (-1, -1), HexColor("#fff3d1")), ("BOX", (0, 0), (-1, -1), 0.6, HexColor("#d9a400"))]))
    for s in sections:
        story.append(CondPageBreak((80 if s.figures else 32) * mm))
        head = [Paragraph(escape(s.name), H2)] + ([Paragraph(escape(s.note), NOTE)] if s.note else [])
        if s.table.empty:
            story.append(KeepTogether([*head, Paragraph("None recorded.", CELL)]))
            continue
        story += head
        if s.figures:
            story.append(_figures(s.figures))
        if len(s.table) > MAX_ROWS:
            story.append(Paragraph(f"The first {MAX_ROWS} of {len(s.table):,} rows. The Excel and CSV versions of this report contain all of them.", NOTE))
        story.append(_grid(s.table.head(MAX_ROWS)))
    story.append(Spacer(1, 4))
    doc = BaseDocTemplate(str(path), pagesize=landscape(A4), title=title, author="Industrial AI", subject=notice or "Production data", creator="Industrial AI")
    doc.addPageTemplates(PageTemplate(frames=[Frame(MARGIN, 13 * mm, WIDTH, landscape(A4)[1] - 25 * mm, 0, 0, 0, 0)]))
    doc.build(story, canvasmaker=lambda *a, **k: _Pages(*a, title=title, notice=notice, **k))
