"""The Monthly Summary as a portrait A4 page: a title block, a Summary of six figures, short tables, a footer."""
import io

from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.platypus import HRFlowable, KeepTogether, Paragraph, Spacer, Table, TableStyle

from heaven_angel.services.brand_assets import BrandLockup, NumberedCanvas, plain_document, register_fonts
from heaven_angel.services.reports.formatting import ACCENT, ACCENT_INK, BORDER, INK, INK_FAINT, TOTAL_FILL_HEX, fmt_cell

register_fonts()

MARGIN = 16 * mm
GOLD_LIGHT = colors.HexColor("#E9D9A6")   # figure labels on the dark Gross profit tile
# Bold lines inside a section: the line that is the total of the ones around it.
BOLD_PREFIXES = ("All sales", "Total bottles", "Total materials")
STOCK_BLOCK = "Stock on hand now"


def _styles(f):
    base = getSampleStyleSheet()

    def style(name, **kw):
        kw["fontSize"] *= f
        kw["leading"] *= f
        return ParagraphStyle(name, parent=base["Normal"], fontName=kw.pop("font", "IBMPlexSans"),
                              textColor=kw.pop("color", INK), **kw)
    return {
        "eyebrow": style("e", font="IBMPlexSans-Bold", fontSize=9, leading=11, color=ACCENT_INK),
        "title": style("t", font="IBMPlexSans-Bold", fontSize=24, leading=28),
        "period": style("p", fontSize=11.5, leading=15, color=INK_FAINT),
        "brand": style("b", font="IBMPlexSans-Bold", fontSize=10, leading=13),
        "summary": style("sm", font="IBMPlexSans-Bold", fontSize=17, leading=21),
        "h": style("h", font="IBMPlexSans-Bold", fontSize=10, leading=12, color=ACCENT_INK),
        "th": style("th", fontSize=8.5, leading=11, color=INK_FAINT),
        "th_num": style("thn", fontSize=8.5, leading=11, color=INK_FAINT, alignment=TA_RIGHT),
        "td": style("td", fontSize=10, leading=13),
        "td_b": style("tdb", font="IBMPlexSans-Bold", fontSize=10, leading=13),
        "num": style("n", fontSize=10, leading=13, alignment=TA_RIGHT),
        "num_b": style("nb", font="IBMPlexSans-Bold", fontSize=10, leading=13, alignment=TA_RIGHT),
        "label": style("l", font="IBMPlexSans-Bold", fontSize=8.5, leading=11, color=INK_FAINT),
        "big": style("big", font="IBMPlexSans-Bold", fontSize=17, leading=21),
        "label_dark": style("ld", font="IBMPlexSans-Bold", fontSize=8.5, leading=11, color=GOLD_LIGHT),
        "big_dark": style("bd", font="IBMPlexSans-Bold", fontSize=19, leading=23, color=colors.white),
    }


def _footer_canvas(left_text):
    """A canvas that stamps the footer on every page: a hairline, the document name and 'Page n of N'."""
    class FooterCanvas(NumberedCanvas):
        def save(self):
            total = len(self._saved_page_states)
            for state in self._saved_page_states:
                self.__dict__.update(state)
                width, _ = self._pagesize
                self.setStrokeColor(BORDER)
                self.setLineWidth(0.6)
                self.line(MARGIN, 14 * mm, width - MARGIN, 14 * mm)
                self.setFont("IBMPlexSans", 8)
                self.setFillColor(INK_FAINT)
                self.drawString(MARGIN, 10 * mm, left_text)
                self.drawRightString(width - MARGIN, 10 * mm, f"Page {self._pageNumber} of {total}")
                super(NumberedCanvas, self).showPage()
            super(NumberedCanvas, self).save()
    return FooterCanvas


def _tile(label, value, s, f, dark=False):
    """One Summary figure: a small label over a large value."""
    return [Paragraph(label.upper(), s["label_dark" if dark else "label"]), Spacer(1, 3 * f),
            Paragraph(value, s["big_dark" if dark else "big"])]


def _section(name, rows, s, width, count_w, amount_w):
    """A titled table: figure, count and amount, with air between the count and the amount."""
    head = [Paragraph("Figure", s["th"]), Paragraph("Count", s["th_num"]), Paragraph("Amount", s["th_num"])]
    data = [head]
    bold_rows = []
    for i, r in enumerate(rows, start=1):
        bold = r["figure"].startswith(BOLD_PREFIXES)
        if bold:
            bold_rows.append(i)
        count = "" if r["count"] is None else fmt_cell(r["count"], "int")
        amount = "" if r["amount"] is None else fmt_cell(r["amount"], "money")
        data.append([Paragraph(r["figure"], s["td_b" if bold else "td"]),
                     Paragraph(count, s["num_b" if bold else "num"]),
                     Paragraph(amount, s["num_b" if bold else "num"])])
    table = Table(data, colWidths=[width - count_w - amount_w, count_w, amount_w])
    style = [
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 4 * s["f"]), ("BOTTOMPADDING", (0, 0), (-1, -1), 4 * s["f"]),
        ("TOPPADDING", (0, 0), (-1, 0), 2), ("BOTTOMPADDING", (0, 0), (-1, 0), 2),
        ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
        ("RIGHTPADDING", (1, 0), (1, -1), 26),                  # space between the count and the amount
        ("LINEBELOW", (0, 0), (-1, 0), 0.9, INK),                # one dark rule under the heads
        ("LINEBELOW", (0, 1), (-1, -1), 0.4, BORDER),            # hairlines between lines
    ]
    for i in bold_rows:
        style.append(("LINEABOVE", (0, i), (-1, i), 0.9, INK))
        if name == STOCK_BLOCK:
            style.append(("BACKGROUND", (0, i), (-1, i), colors.HexColor("#" + TOTAL_FILL_HEX)))
    table.setStyle(TableStyle(style))
    return KeepTogether([Paragraph(name.upper(), s["h"]), Spacer(1, 4), table, Spacer(1, 14 * s["f"])])


def _title_block(doc, s, f, title, period):
    """The header: label, title and period on the left, the brand on the right, a gold rule, then 'Summary'."""
    brand = BrandLockup()
    left = [Paragraph("BUSINESS REPORT", s["eyebrow"]), Spacer(1, 4),
            Paragraph(title, s["title"]), Paragraph(period, s["period"])]
    header = Table([[left, brand]], colWidths=[doc.width - brand.width, brand.width])
    header.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                                ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                                ("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 0)]))
    story = [header, Spacer(1, 8), HRFlowable(width="100%", thickness=2, color=ACCENT, spaceAfter=12 * f),
             Paragraph("Summary", s["summary"]), Spacer(1, 7 * f)]
    return story


def _summary_band(doc, s, f, money, margin, bottles):
    """The six headline figures; money is {name: amount} for Total sales, Cost of goods sold, Gross profit, Total capital."""
    # Top row follows the money: sales, what the goods cost, what is left (the dark tile). Below it the extras.
    cells = [
        _tile("Total sales", fmt_cell(money.get("Total sales"), "money"), s, f),
        _tile("Cost of goods sold", fmt_cell(money.get("Cost of goods sold"), "money"), s, f),
        _tile("Gross profit", fmt_cell(money.get("Gross profit"), "money"), s, f, dark=True),
        _tile("Total capital", fmt_cell(money.get("Total capital"), "money"), s, f),
        _tile("Profit margin", margin, s, f),
        _tile("Bottles sold", fmt_cell(bottles, "int"), s, f),
    ]
    band = Table([cells[0:3], cells[3:6]], colWidths=[doc.width / 3] * 3)
    band.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 12), ("RIGHTPADDING", (0, 0), (-1, -1), 8),
        ("TOPPADDING", (0, 0), (-1, -1), 10 * f), ("BOTTOMPADDING", (0, 0), (-1, -1), 10 * f),
        ("BOX", (0, 0), (-1, -1), 0.8, BORDER), ("INNERGRID", (0, 0), (-1, -1), 0.8, BORDER),
        ("LINEABOVE", (0, 0), (-1, 0), 3, ACCENT),
        ("BACKGROUND", (2, 0), (2, 0), INK),
        ("LINEABOVE", (2, 0), (2, 0), 3, ACCENT),
    ]))
    return [band, Spacer(1, 18 * f)]


def _stock_block(figures, s, width, f):
    """What is on hand now, in pesos and quantities."""
    widest = max(stringWidth(fmt_cell(r["amount"] or 0, "money"), "IBMPlexSans-Bold", 10 * f) for r in figures)
    return _section(STOCK_BLOCK, figures, s, width, 100 * f, widest + 24 * f)


def render_monthly_summary_pdf(report):
    """Return a BytesIO portrait A4 PDF for the monthly_summary report dict; always one page when it can
    fit: the text and spacing shrink step by step until it does."""
    buf = None
    for f in (1.0, 0.94, 0.88, 0.82, 0.76, 0.7, 0.64, 0.58):
        buf, pages = _build(report, f)
        if pages == 1:
            break
    return buf


def _build(report, f):
    """Draw the page at scale f (1 = normal); returns the PDF and how many pages it took."""
    s = _styles(f)
    s["f"] = f
    buf = io.BytesIO()
    doc = plain_document(buf, pagesize=A4, topMargin=MARGIN, bottomMargin=20 * mm,
                         leftMargin=MARGIN, rightMargin=MARGIN,
                         title="Monthly Summary", author="Heaven & Angel Scents")
    sections = {}
    for r in report["rows"]:
        sections.setdefault(r["section"], []).append(r)
    summary = sections.pop("Summary", [])
    money = {r["figure"].split(" (")[0]: r["amount"] for r in summary}
    margin = next((r["percent"] for r in summary if r["figure"].startswith("Profit margin")), "—")
    bottles = next((r["count"] for r in summary if r["figure"].startswith("Bottles sold")), None)

    period = report["subtitle"]
    gen = report["generated_at"]
    generated = f"Generated {gen.strftime('%b')} {gen.day}, {gen.year} {gen.strftime('%I:%M %p').lstrip('0')}"

    story = _title_block(doc, s, f, "Monthly Summary", period)

    story += _summary_band(doc, s, f, money, margin, bottles)

    # One width for the count column and one for the amount column, so every table lines up the same.
    widest = max((stringWidth(fmt_cell(r["amount"], "money"), "IBMPlexSans-Bold", 10 * f)
                  for rows in sections.values() for r in rows if r["amount"] is not None), default=0)
    amount_w, count_w = widest + 24 * f, 100 * f
    if report.get("stock_figures"):
        story.append(_stock_block(report["stock_figures"], s, doc.width, f))
    for name, rows in sections.items():
        story.append(_section(name, rows, s, doc.width, count_w, amount_w))

    footer = f"Heaven & Angel Scents  ·  Monthly Summary  ·  {period}  ·  {generated}"
    doc.build(story, canvasmaker=_footer_canvas(footer))
    buf.seek(0)
    return buf, doc.page
