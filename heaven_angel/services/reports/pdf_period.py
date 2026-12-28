"""Weekly and Yearly Summary as a portrait A4 page: the period's headline totals, then one line per day or month."""
import io

from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.platypus import Paragraph, Spacer, Table, TableStyle

from heaven_angel.services.brand_assets import plain_document
from heaven_angel.services.reports.formatting import BORDER, INK, fmt_cell
from heaven_angel.services.reports.pdf_monthly import MARGIN, _footer_canvas, _stock_block, _styles, _summary_band, _title_block

TITLES = {"weekly_summary": ("Weekly Summary", "Day by day"), "yearly_summary": ("Yearly Summary", "Month by month")}
# Table columns: key, head, type. Total capital is in the top band only, to keep the page readable.
TABLE_COLUMNS = (("sales", "Total sales", "money"), ("cogs", "Cost of goods sold", "money"),
                 ("profit", "Gross profit", "money"), ("bottles", "Bottles sold", "int"))


def _table(report, s, width, f):
    """One line per day or month, then a bold total line."""
    first = report["columns"][0][1]
    totals = report["totals"] or {}
    heads = [Paragraph(first, s["th"])] + [Paragraph(h, s["th_num"]) for _, h, _ in TABLE_COLUMNS]
    data = [heads]
    for r in report["rows"]:
        data.append([Paragraph(r["label"], s["td"])] +
                    [Paragraph(fmt_cell(r[k], ct), s["num"]) for k, _, ct in TABLE_COLUMNS])
    data.append([Paragraph("Total", s["td_b"])] +
                [Paragraph(fmt_cell(totals.get(k, 0), ct), s["num_b"]) for k, _, ct in TABLE_COLUMNS])
    money_w = max(stringWidth(fmt_cell(totals.get(k, 0), "money"), "IBMPlexSans-Bold", 10 * f)
                  for k, _, ct in TABLE_COLUMNS if ct == "money") + 20 * f
    money_w = max(money_w, 74 * f)
    widths = [width - 3 * money_w - 62 * f, money_w, money_w, money_w, 62 * f]
    table = Table(data, colWidths=widths, repeatRows=1)
    last = len(data) - 1
    table.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 5 * f), ("BOTTOMPADDING", (0, 0), (-1, -1), 5 * f),
        ("TOPPADDING", (0, 0), (-1, 0), 2), ("BOTTOMPADDING", (0, 0), (-1, 0), 2),
        ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
        ("RIGHTPADDING", (0, 0), (-2, -1), 14 * f),
        ("LINEBELOW", (0, 0), (-1, 0), 0.9, INK),
        ("LINEBELOW", (0, 1), (-1, -2), 0.4, BORDER),
        ("LINEABOVE", (0, last), (-1, last), 0.9, INK),
    ]))
    return table


def render_period_summary_pdf(report):
    """Return a BytesIO portrait A4 PDF for a weekly_summary or yearly_summary report dict;
    one page: the text and spacing shrink step by step until it fits."""
    buf = None
    for f in (1.0, 0.94, 0.88, 0.82, 0.76, 0.7, 0.64, 0.58):
        buf, pages = _build(report, f)
        if pages == 1:
            break
    return buf


def _build(report, f):
    """Draw the page at scale f (1 = normal); returns the PDF and how many pages it took."""
    title, heading = TITLES[report["report_type"]]
    s = _styles(f)
    s["f"] = f
    buf = io.BytesIO()
    doc = plain_document(buf, pagesize=A4, topMargin=MARGIN, bottomMargin=20 * mm,
                         leftMargin=MARGIN, rightMargin=MARGIN, title=title, author="Heaven & Angel Scents")
    totals = report["totals"] or {}
    sales = totals.get("sales", 0)
    money = {"Total sales": sales, "Cost of goods sold": totals.get("cogs", 0),
             "Gross profit": totals.get("profit", 0), "Total capital": totals.get("capital", 0)}
    margin = f"{totals.get('profit', 0) / sales * 100:,.1f}%" if sales else "—"
    period = report["subtitle"]
    gen = report["generated_at"]
    generated = f"Generated {gen.strftime('%b')} {gen.day}, {gen.year} {gen.strftime('%I:%M %p').lstrip('0')}"

    story = _title_block(doc, s, f, title, period)
    story += _summary_band(doc, s, f, money, margin, totals.get("bottles", 0))
    if report.get("stock_figures"):
        story.append(_stock_block(report["stock_figures"], s, doc.width, f))
    story += [Paragraph(heading.upper(), s["h"]), Spacer(1, 6 * f), _table(report, s, doc.width, f)]
    footer = f"Heaven & Angel Scents  ·  {title}  ·  {period}  ·  {generated}"
    doc.build(story, canvasmaker=_footer_canvas(footer))
    buf.seek(0)
    return buf, doc.page
