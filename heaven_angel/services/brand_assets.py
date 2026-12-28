"""Shared letterhead mark for generated PDFs (reports.py, receipts.py):
the brand icon (static/img/apple-touch-icon.png, cut from the new
icon.png) so every PDF carries the same icon as the web UI's tab favicon
and the sidebar's collapsed-rail mark, instead of a text-only wordmark.

Kept out of utils.py deliberately: utils.py is imported by every route
blueprint for its form-parsing helpers, and there's no reason to pull
reportlab's graphics stack into that import path just for the two
modules (reports.py, receipts.py) that render PDFs.
"""
import os

from reportlab.lib import colors
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas as pdfcanvas
from reportlab.platypus import BaseDocTemplate, Flowable, Frame, Image, PageTemplate

FOOTER_INK = colors.HexColor("#5B5445")
BRAND_INK = colors.HexColor("#17140F")
BRAND_GOLD = colors.HexColor("#A07C1C")

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_ICON_PATH = os.path.join(_ROOT, "static", "img", "apple-touch-icon.png")
_FONTS_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "fonts")


def plain_document(buf, **kwargs):
    """A document whose text frame has no inner padding.

    SimpleDocTemplate pads its frame by 6pt, so paragraphs start 6pt in from the margin while a table (like
    the header or the data table) runs flush to it, and the two never line up. Here every flowable shares
    the margin as its left edge. Takes the same keyword arguments as SimpleDocTemplate (pagesize, margins,
    title) and is used with doc.build(story, canvasmaker=NumberedCanvas) the same way."""
    doc = BaseDocTemplate(buf, **kwargs)
    frame = Frame(doc.leftMargin, doc.bottomMargin, doc.width, doc.height, id="body",
                  leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)
    doc.addPageTemplates([PageTemplate(id="main", frames=[frame], pagesize=doc.pagesize)])
    return doc


def register_fonts():
    """Register the vendored IBM Plex Sans (regular + bold) under the
    names "IBMPlexSans" / "IBMPlexSans-Bold", and return that pair.

    The single implementation for all three PDF-generating modules
    (reports.py, receipts.py, and this one's own NumberedCanvas) —
    previously each had its own copy of this registration logic, which
    meant the font files/names/directory could only be changed by
    editing three places in sync. Idempotent and safe to call from
    every module's import time: pdfmetrics is a process-wide registry,
    so whichever module runs first does the real work and the rest just
    get the already-registered names back immediately.

    Built-in PDF fonts (Helvetica etc.) only cover Latin-1 and have no
    glyph for the peso sign (₱) — it silently renders as a black "tofu"
    box instead of erroring. IBM Plex Sans does have that glyph, and
    matches the IBM Plex Mono already used for SKU/mono styling
    elsewhere in the app. Vendored into fonts/ so this doesn't depend on
    the deploy target happening to have it installed at the OS level.
    If the vendored files are ever missing, this quietly falls back to
    Helvetica — every peso sign would then render as a box, but the PDF
    still generates instead of raising.
    """
    if "IBMPlexSans" in pdfmetrics.getRegisteredFontNames():
        return "IBMPlexSans", "IBMPlexSans-Bold"
    regular = os.path.join(_FONTS_DIR, "IBMPlexSans-Regular.ttf")
    bold = os.path.join(_FONTS_DIR, "IBMPlexSans-Bold.ttf")
    if os.path.exists(regular) and os.path.exists(bold):
        pdfmetrics.registerFont(TTFont("IBMPlexSans", regular))
        pdfmetrics.registerFont(TTFont("IBMPlexSans-Bold", bold))
        return "IBMPlexSans", "IBMPlexSans-Bold"
    return "Helvetica", "Helvetica-Bold"


def logo_drawing(size):
    """The brand icon as a size x size pt flowable. Drop into any Table
    cell or draw directly onto a canvas like any other flowable. The
    180px source is ~400 dpi at the 26-40pt sizes the PDFs use."""
    return Image(_ICON_PATH, width=size, height=size)


class BrandLockup(Flowable):
    """The report letterhead: the icon, "Heaven & Angel" beside it and a widely spaced "SCENTS" under the
    name, the two lines together exactly as tall as the icon."""
    ICON, GAP = 36, 9
    NAME, SUB = "Heaven & Angel", "SCENTS"
    NAME_SIZE, SUB_SIZE, SUB_SPACING = 13.5, 7.5, 4.2

    def __init__(self):
        Flowable.__init__(self)
        self.regular, self.bold = register_fonts()
        name_w = pdfmetrics.stringWidth(self.NAME, self.bold, self.NAME_SIZE)
        sub_w = (pdfmetrics.stringWidth(self.SUB, self.bold, self.SUB_SIZE)
                 + self.SUB_SPACING * (len(self.SUB) - 1))
        self.width = self.ICON + self.GAP + max(name_w, sub_w)
        self.height = self.ICON

    def wrap(self, *_):
        return self.width, self.height

    def draw(self):
        c, x = self.canv, self.ICON + self.GAP
        c.drawImage(_ICON_PATH, 0, 0, width=self.ICON, height=self.ICON, mask="auto")
        c.setFillColor(BRAND_INK)
        c.setFont(self.bold, self.NAME_SIZE)
        c.drawString(x, 19.5, self.NAME)
        line = c.beginText(x, 5)
        line.setFont(self.bold, self.SUB_SIZE)
        line.setFillColor(BRAND_GOLD)
        line.setCharSpace(self.SUB_SPACING)
        line.textOut(self.SUB)
        line.setCharSpace(0)  # the spacing would otherwise carry into later text
        c.drawText(line)


class NumberedCanvas(pdfcanvas.Canvas):
    """A canvas that stamps "Page X of Y" bottom-right on every page.

    SimpleDocTemplate flowables only ever know the *current* page while
    drawing it — the total page count doesn't exist yet, since later
    pages haven't been laid out. The standard reportlab workaround (used
    here) is to defer every page's actual render until save(): showPage()
    just snapshots the canvas's state and starts a fresh page instead of
    finalizing anything, and save() replays each snapshot once, by which
    point len(snapshots) is the true total — so it can stamp "Page N of
    total" on every one of them before finally calling the real showPage.

    Pass as SimpleDocTemplate(..., canvasmaker=NumberedCanvas). Used by
    both reports.py (landscape) and receipts.py's goods-received receipt
    (portrait) — margins differ, but the footer position is computed from
    each page's own size/margin at draw time, so one class serves both.
    """

    def __init__(self, *args, **kwargs):
        pdfcanvas.Canvas.__init__(self, *args, **kwargs)
        self._saved_page_states = []
        register_fonts()

    def showPage(self):
        self._saved_page_states.append(dict(self.__dict__))
        self._startPage()

    def save(self):
        total_pages = len(self._saved_page_states)
        for state in self._saved_page_states:
            self.__dict__.update(state)
            if total_pages > 1:
                self._draw_page_number(total_pages)
            pdfcanvas.Canvas.showPage(self)
        pdfcanvas.Canvas.save(self)

    def _draw_page_number(self, total_pages):
        # reportlab only exposes `_pagesize`; `pagesize` raised on multi-page PDFs.
        page_w, _ = self._pagesize
        font, _ = register_fonts()
        self.setFont(font, 7.3)
        self.setFillColor(FOOTER_INK)
        self.drawRightString(
            page_w - 16 * mm, 10 * mm,
            f"Page {self._pageNumber} of {total_pages}",
        )
