"""Every report in one PDF or one Excel workbook, grouped, behind a contents page."""
import datetime
import io
import re
from xml.sax.saxutils import escape

from reportlab.lib.units import mm

from heaven_angel.services.reports.definitions import REPORT_GROUPS, report_catalog
from heaven_angel.services.reports.excel import render_report_excel
from heaven_angel.services.reports.filters import parse_report_filters
from heaven_angel.services.reports.pdf import render_report_pdf
from heaven_angel.services.reports.registry import get_report
from heaven_angel.utils import business_today

# What the "Period" choice means; reports that are a snapshot (stock now, accounts) ignore it.
PERIODS = {
    "last_month": "Last month",
    "this_month": "This month",
    "last_30": "Last 30 days",
    "this_year": "This year",
    "all": "All time",
}


def period_args(period, today=None):
    """The report filters for a period choice, as querystring-style args, and its plain label."""
    today = today or business_today()
    if period not in PERIODS:
        period = "last_month"
    if period == "all":
        return {"mode": "all"}, PERIODS[period]
    if period in ("last_month", "this_month"):
        first = today.replace(day=1)
        if period == "last_month":
            first = (first - datetime.timedelta(days=1)).replace(day=1)
        label = first.strftime("%B %Y")
        return {"mode": "month", "month": first.strftime("%Y-%m")}, label
    if period == "last_30":
        start = today - datetime.timedelta(days=29)
        return ({"mode": "range", "date_from": start.isoformat(), "date_to": today.isoformat()},
                f"{start.strftime('%b')} {start.day} to {today.strftime('%b')} {today.day}, {today.year}")
    start = datetime.date(today.year, 1, 1)
    return ({"mode": "range", "date_from": start.isoformat(), "date_to": today.isoformat()},
            f"{today.year} so far")


# Plain logs are not part of "Download everything" (the weekly, monthly and yearly summaries are added instead).
# Material Costing is many sheets of its own, so it is downloaded by itself.
LEFT_OUT = {"material_costing", "production_log", "cogs_logs", "inventory_log", "admin_log", "login_activity", "monthly_summary"}


def _summary_args(args):
    """(report key, label, filters) for the weekly, monthly and yearly summary of the chosen period."""
    today = business_today()
    if args.get("mode") == "month":
        month = args["month"]
    else:
        month = (today.replace(day=1) - datetime.timedelta(days=1)).strftime("%Y-%m")
    year = month[:4] if args.get("mode") == "month" else str(today.year)
    return [
        ("weekly_summary", "Weekly", {"week": (today - datetime.timedelta(days=7)).isoformat()}),
        ("monthly_summary", "Monthly", {"mode": "month", "month": month}),
        ("yearly_summary", "Yearly", {"year": year}),
    ]


def _safe(name):
    """A file or folder name that is safe on every system."""
    return re.sub(r'[\\/:*?"<>|]+', "-", name).strip()


def build_report_bundle(role, period, fmt, branch_scope=None, actor_label=""):
    """(file as BytesIO, download name, mimetype): every report this role can run in ONE PDF or ONE
    Excel workbook, in group order, behind a contents page. Reports with no rows are left out and
    listed on the contents page."""
    args, period_label = period_args(period)
    filters = parse_report_filters(args)
    ext = "xlsx" if fmt == "xlsx" else "pdf"
    render = render_report_excel if ext == "xlsx" else render_report_pdf
    catalog = report_catalog(role)

    made, skipped = [], []   # made: (group, label, rows, rendered file)
    if role == "Admin":
        # The three one-click summaries lead the file, each for the period asked for.
        for key, label, summary_args in _summary_args(args):
            report = get_report(key, parse_report_filters(summary_args), branch_scope=branch_scope,
                                actor_label=actor_label)
            report.pop("stock", None)  # the file already has the stock reports
            made.append(("Summaries", f"{label}: {report['subtitle']}", report["row_count"], render(report)))
    for group in REPORT_GROUPS:
        for entry in (e for e in catalog if e["group"] == group and e["key"] not in LEFT_OUT):
            report = get_report(entry["key"], filters, branch_scope=branch_scope, actor_label=actor_label)
            if report["row_count"] == 0:
                skipped.append(entry["label"])
                continue
            made.append((group, entry["label"], report["row_count"], render(report)))

    merge = _merge_excel if ext == "xlsx" else _merge_pdf
    buf = merge(period_label, made, skipped)
    name = f"Heaven and Angel reports - {_safe(period_label)} ({business_today().isoformat()}).{ext}"
    mimetype = ("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" if ext == "xlsx"
                else "application/pdf")
    return buf, name, mimetype


def _merge_pdf(period_label, made, skipped):
    """One PDF: a contents page, then each report, with bookmarks by group and report."""
    from pypdf import PdfReader, PdfWriter
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.platypus import Paragraph, Spacer

    from heaven_angel.services.brand_assets import plain_document
    from heaven_angel.services.reports.formatting import INK, INK_FAINT

    base = getSampleStyleSheet()["Normal"]
    title = ParagraphStyle("t", parent=base, fontName="IBMPlexSans-Bold", fontSize=18, leading=24, textColor=INK)
    head = ParagraphStyle("h", parent=base, fontName="IBMPlexSans-Bold", fontSize=11, leading=16, textColor=INK, spaceBefore=10)
    line = ParagraphStyle("l", parent=base, fontName="IBMPlexSans", fontSize=9.5, leading=14, textColor=INK, leftIndent=10)
    faint = ParagraphStyle("f", parent=base, fontName="IBMPlexSans", fontSize=9, leading=13, textColor=INK_FAINT)

    cover = io.BytesIO()
    doc = plain_document(cover, pagesize=A4, topMargin=20 * mm, bottomMargin=18 * mm, leftMargin=20 * mm,
                         rightMargin=20 * mm, title="All reports", author="Heaven & Angel Scents")
    story = [Paragraph("All reports", title), Paragraph(escape(period_label), faint),
             Paragraph("Reports about stock now, accounts and similar lists ignore the period.", faint)]
    group = None
    for g, label, rows, _ in made:
        if g != group:
            group = g
            story.append(Paragraph(escape(g), head))
        story.append(Paragraph(f"{escape(label)} <font color='#7A7260'>({rows:,} row{'s' if rows != 1 else ''})</font>", line))
    if skipped:
        story += [Spacer(1, 6), Paragraph("Left out (no rows for this period)", head)]
        story += [Paragraph(escape(s), line) for s in skipped]
    doc.build(story)
    cover.seek(0)

    writer = PdfWriter()
    writer.append(PdfReader(cover))
    group, parent = None, None
    for g, label, _, rendered in made:
        rendered.seek(0)
        start = len(writer.pages)
        writer.append(PdfReader(rendered))
        if g != group:
            group = g
            parent = writer.add_outline_item(g, start)
        writer.add_outline_item(label, start, parent=parent)
    writer.add_metadata({"/Title": f"All reports, {period_label}", "/Author": "Heaven & Angel Scents"})
    out = io.BytesIO()
    writer.write(out)
    out.seek(0)
    return out


def _merge_excel(period_label, made, skipped):
    """One workbook: a Contents sheet that links to a sheet per report."""
    from copy import copy

    from openpyxl import Workbook, load_workbook
    from openpyxl.styles import Font

    wb = Workbook()
    index = wb.active
    index.title = "Contents"
    index.sheet_view.showGridLines = False
    wb.properties.creator = "Heaven & Angel Scents"
    wb.properties.title = f"All reports, {period_label}"
    index["A1"] = "All reports"
    index["A1"].font = Font(name="Calibri", size=15, bold=True)
    index["A2"] = period_label
    index["A3"] = "Reports about stock now, accounts and similar lists ignore the period."
    index["A2"].font = index["A3"].font = Font(name="Calibri", size=10, color="5B5445")

    used = {"Contents"}
    row, group = 5, None
    for g, label, rows, rendered in made:
        rendered.seek(0)
        src = load_workbook(rendered).active
        name = re.sub(r"[\\/*?:\[\]]", "-", label)[:31]
        n = 2
        while name.lower() in {u.lower() for u in used}:
            name = f"{name[:28]}-{n}"
            n += 1
        used.add(name)
        ws = wb.create_sheet(name)
        for r in src.iter_rows():
            for c in r:
                d = ws.cell(row=c.row, column=c.column, value=c.value)
                if c.has_style:
                    d.font, d.border, d.alignment = copy(c.font), copy(c.border), copy(c.alignment)
                    d.fill, d.number_format = copy(c.fill), c.number_format
        for k, dim in src.column_dimensions.items():
            ws.column_dimensions[k].width = dim.width
        for k, dim in src.row_dimensions.items():
            if dim.height:
                ws.row_dimensions[k].height = dim.height
        ws.sheet_view.showGridLines = False
        ws.freeze_panes = src.freeze_panes
        if src.auto_filter.ref:
            ws.auto_filter.ref = src.auto_filter.ref
        ws.page_setup.orientation = src.page_setup.orientation
        ws.page_setup.paperSize = src.page_setup.paperSize
        ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, 0
        ws.sheet_properties.pageSetUpPr = copy(src.sheet_properties.pageSetUpPr)
        if src.print_title_rows:
            ws.print_title_rows = src.print_title_rows
        ws.oddHeader.right.text = "Heaven & Angel Scents"
        ws.oddFooter.right.text = "Page &P of &N"
        if g != group:
            group = g
            row += 1
            index.cell(row=row, column=1, value=g).font = Font(name="Calibri", size=11, bold=True)
            row += 1
        link = index.cell(row=row, column=1, value=label)
        link.hyperlink = f"#'{name}'!A1"
        link.font = Font(name="Calibri", size=10, color="0563C1", underline="single")
        index.cell(row=row, column=2, value=rows).number_format = "#,##0"
        row += 1
    if skipped:
        row += 1
        index.cell(row=row, column=1, value="Left out (no rows for this period)").font = Font(name="Calibri", size=11, bold=True)
        for s in skipped:
            row += 1
            index.cell(row=row, column=1, value=s).font = Font(name="Calibri", size=10)
    index.column_dimensions["A"].width = 44
    index.column_dimensions["B"].width = 10
    out = io.BytesIO()
    wb.save(out)
    out.seek(0)
    return out
