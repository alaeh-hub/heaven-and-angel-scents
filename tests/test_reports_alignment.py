"""Reports stay aligned with the pages: every report builds and renders (PDF + Excel)
for the allowed roles in every time mode, and the page rules (low stock, Closed-only
package sales, bulk mL apart, branch-only filters) hold in the data.
"""
import pytest
from factories import make_branch, make_inventory, make_product, unique_suffix
from heaven_angel.services.reports import REPORT_TYPES, get_report, parse_report_filters, render_report_excel, render_report_pdf


def test_every_report_builds_and_renders(app, sql):
    """Every report builds and renders."""
    branch_id = make_branch(sql)
    sku = make_product(sql)
    make_inventory(sql, branch_id, sku, stock_qty=1, reorder_level=10)
    with app.test_request_context():
        for key, meta in REPORT_TYPES.items():
            modes = ("recent", "all", "month") if meta["windowed"] else ("recent",)
            scopes = [None] + ([branch_id] if meta["branch"] else [])
            for mode in modes:
                for scope in scopes:
                    report = get_report(key, parse_report_filters({"mode": mode}), branch_scope=scope)
                    if report["rows"]:
                        assert render_report_pdf(report).getvalue(), key
                        assert render_report_excel(report).getvalue(), key


def test_low_stock_report_matches_low_stock_rule(app, sql):
    """Low stock report matches low stock rule."""
    branch_id = make_branch(sql)
    low = make_product(sql)
    make_inventory(sql, branch_id, low, stock_qty=2, reorder_level=10)
    with app.test_request_context():
        report = get_report("low_stock", parse_report_filters({}), branch_scope=branch_id)
    skus = {r["sku"] for r in report["rows"]}
    assert low in skus
    assert not any(sku.endswith("-BULK") for sku in skus)


def test_branch_filter_only_labels_reports_that_use_it(app, sql):
    """Branch filter only labels reports that use it."""
    branch_id = make_branch(sql)
    with app.test_request_context():
        products = get_report("products", parse_report_filters({"branch_id": str(branch_id)}))
    # Products ignores the Branch filter, so a leftover branch_id must not
    # put a branch name in the subtitle.
    assert products["subtitle"] == "Snapshot as of now"


def test_partner_inquiry_amounts_only_total_closed_sales(app, sql):
    """Partner inquiry amounts only total closed sales."""
    cur = sql.cursor()
    cur.execute(
        """INSERT INTO partner_inquiries (partner_type, company_name, contact_person, phone, email,
                                          package_name_snapshot, order_amount, status)
           VALUES ('Reseller', 'Lead Co', 'A', '0917', 'a@example.com', 'Starter (5 items)', 1000, 'New'),
                  ('Reseller', 'Buyer Co', 'B', '0918', 'b@example.com', 'Starter (5 items)', 2500, 'Closed')"""
    )
    sql.commit()
    cur.close()
    with app.test_request_context():
        report = get_report("partner_inquiries", parse_report_filters({"mode": "all"}))
    rows = {r["company_name"].split(" — ")[0]: r for r in report["rows"]}
    assert rows["Lead Co"]["sale_amount"] is None
    assert rows["Buyer Co"]["sale_amount"] == 2500
    assert rows["Buyer Co"]["package_name_snapshot"] == "Starter"
    assert "package_value" not in (report["totals"] or {})


def _scent_oil_with_restock(sql, code, name, price, qty, cost, purchased="2026-11-04"):
    cur = sql.cursor()
    cur.execute("INSERT INTO scent_oils (base_code, scent_name, cost_per_unit, stock_qty) VALUES (%s, %s, %s, %s)",
                (code, name, price, qty))
    cur.execute("INSERT INTO scent_oil_restocks (base_code, qty, cost, purchased_at) VALUES (%s, %s, %s, %s)",
                (code, qty, cost, purchased))
    sql.commit()
    cur.close()


def test_scent_oil_purchases_show_in_the_materials_and_scent_oils_reports(app, sql):
    """Scent oil purchases show in the materials and scent oils reports."""
    code = "ZZ" + unique_suffix().upper()
    _scent_oil_with_restock(sql, code, "Report Oil", "3.8", 250, 950)
    with app.test_request_context():
        scents = get_report("scent_oils", parse_report_filters({"search": code}))
        materials = get_report("materials", parse_report_filters({"mode": "all", "search": "Report Oil"}))
    assert [r["scent_name"] for r in scents["rows"]] == ["Report Oil"]
    row = scents["rows"][0]
    assert (row["stock_qty"], row["cost_per_unit"], row["stock_value"]) == (250.0, 3.8, 950.0)
    assert (row["bought_qty"], row["bought_cost"]) == (250.0, 950.0)
    bought = [r for r in materials["rows"] if r["material_name"].endswith("Report Oil")]
    assert len(bought) == 1 and bought[0]["package_cost"] == 950.0 and bought[0]["cost_per_unit"] == 3.8


def test_raw_materials_purchased_includes_oil_bought_per_scent(app, sql):
    """Raw materials purchased includes oil bought per scent."""
    def purchased():
        with app.test_request_context():
            report = get_report("financial_summary", parse_report_filters({"mode": "all"}))
        return next(r["figure_amount"] for r in report["rows"] if r["figure"].startswith("Raw materials purchased"))
    before = purchased()
    _scent_oil_with_restock(sql, "ZZ" + unique_suffix().upper(), "Spend Oil", "4", 100, 400)
    assert purchased() == before + 400


def test_oil_bought_per_scent_counts_toward_the_oil_materials_supplier(app, client, sql):
    """Oil bought per scent counts toward the oil materials supplier."""
    from factories import login, make_raw_material, make_user
    name = f"Oil Supplier {unique_suffix()}"
    cur = sql.cursor()
    cur.execute("INSERT INTO suppliers (supplier_name) VALUES (%s)", (name,))
    supplier_id = cur.lastrowid
    oil = make_raw_material(sql, unit="Milliliter", package_qty="100", package_cost="100.00")
    cur.execute("UPDATE raw_materials SET supplier_id = %s WHERE material_id = %s", (supplier_id, oil))
    cur.execute("UPDATE batch_formula_materials SET material_id = %s WHERE role = 'oil'", (oil,))
    sql.commit()
    cur.close()

    def spent():
        with app.test_request_context():
            return get_report("suppliers", parse_report_filters({"search": name}))["rows"][0]["total_spent"]

    before = spent()                                    # the material's own 100, plus any oil already bought
    assert before >= 100.0
    _scent_oil_with_restock(sql, "ZZ" + unique_suffix().upper(), "Supplier Oil", "4", 100, 400)
    assert spent() == before + 400.0                    # 400 more of oil bought lands on the supplier

    user = make_user(sql, role="Admin", branch_id=None)
    login(client, user["username"], user["password"], "Admin")
    page = client.get("/admin/materials").get_data(as_text=True)
    assert name in page and f"{before + 400:,.2f}" in page


def test_monthly_summary_agrees_with_financial_summary(app, client, sql):
    """The monthly roll-up shows the same money as Financial Summary, and its download button works."""
    from factories import login, make_user
    filters = parse_report_filters({"mode": "month", "month": "2020-01"})
    with app.test_request_context():
        monthly = get_report("monthly_summary", filters)
        money = get_report("financial_summary", filters)
    amounts = {r["figure"]: r["amount"] for r in monthly["rows"] if r["section"] == "Summary"}
    expected = {r["figure"]: r["figure_amount"] for r in money["rows"]}
    assert amounts["Total sales"] == expected["Total revenue"]
    assert amounts["Cost of goods sold"] == expected["Cost of goods sold"]
    assert monthly["subtitle"].startswith("January 2020")
    user = make_user(sql, role="Admin", branch_id=None)
    login(client, user["username"], user["password"], "Admin")
    for fmt in ("pdf", "xlsx"):
        resp = client.get(f"/admin/reports/generate?type=monthly_summary&mode=month&month=2020-01&format={fmt}")
        assert resp.status_code == 200 and resp.get_data()


def test_monthly_summary_shows_month_end_stock_and_hides_unfinished_lines(app):
    """Month-end stock is listed per location; package, delivery and lead lines stay out until planned."""
    with app.test_request_context():
        report = get_report("monthly_summary", parse_report_filters({"mode": "month", "month": "2020-01"}))
    sections = {r["section"] for r in report["rows"]}
    assert "Stock remaining on Jan 31, 2020" in sections
    assert not {"Deliveries and leads"} & sections
    assert not any("package orders" in r["figure"].lower() for r in report["rows"])


def test_monthly_summary_capital_and_supplier_spend_follow_the_pages(app, sql):
    """Total capital and capital tied up in batches both read 0 in an empty month."""
    with app.test_request_context():
        report = get_report("monthly_summary", parse_report_filters({"mode": "month", "month": "2020-01"}))
    figures = {r["figure"]: r["amount"] for r in report["rows"]}
    assert figures["Total capital"] == 0.0
    assert figures["Cost of bulk batches made"] == 0.0


def test_weekly_and_yearly_summaries_list_every_day_and_month(app, client, sql):
    """Weekly lists 7 days (Monday to Sunday), yearly lists 12 months, both add up and download."""
    from factories import login, make_user
    with app.test_request_context():
        week = get_report("weekly_summary", parse_report_filters({"week": "2020-01-15"}))
        year = get_report("yearly_summary", parse_report_filters({"year": "2020"}))
    assert [r["label"] for r in week["rows"]][0] == "Mon, Jan 13" and len(week["rows"]) == 7
    assert week["subtitle"] == "Jan 13 to Jan 19, 2020"
    assert len(year["rows"]) == 12 and year["subtitle"] == "2020"
    for report in (week, year):
        assert report["totals"]["sales"] == sum(r["sales"] for r in report["rows"])
        assert all(r["profit"] == r["sales"] - r["cogs"] for r in report["rows"])
    user = make_user(sql, role="Admin", branch_id=None)
    login(client, user["username"], user["password"], "Admin")
    for url in ("type=weekly_summary&week=2020-01-15", "type=yearly_summary&year=2020"):
        for fmt in ("pdf", "xlsx"):
            resp = client.get(f"/admin/reports/generate?{url}&format={fmt}")
            assert resp.status_code == 200 and resp.get_data()


def test_summaries_list_current_stock_on_landscape_pages(app):
    """Weekly, monthly and yearly carry the stock lists: portrait summary, landscape stock, extra sheets."""
    import io

    from openpyxl import load_workbook
    from pypdf import PdfReader

    from heaven_angel.services.reports import render_report_excel, render_report_pdf
    with app.test_request_context():
        for kind, args in (("weekly", {"week": "2020-01-15"}), ("monthly", {"mode": "month", "month": "2020-01"}),
                           ("yearly", {"year": "2020"})):
            report = get_report(f"{kind}_summary", parse_report_filters(args))
            titles = [section["title"] for section in report["stock"]]
            assert "Perfume bottles" in titles and "Materials" in titles
            figures = {f["figure"]: f["amount"] for f in report["stock_figures"]}
            materials = next(x for x in report["stock"] if x["title"] == "Materials")
            assert figures["Raw materials in inventory"] == pytest.approx(materials["totals"]["value"])
            assert all(len(section["columns"]) <= 10 for section in report["stock"])  # fits the page
            pages = PdfReader(io.BytesIO(render_report_pdf(report).getvalue())).pages
            assert pages[0].mediabox.width < pages[0].mediabox.height
            assert pages[-1].mediabox.width > pages[-1].mediabox.height  # many locations add a summary page
            assert set(titles) <= set(load_workbook(render_report_excel(report)).sheetnames)
        assert "stock" not in get_report("financial_summary", parse_report_filters({"mode": "all"}))


def test_stock_pages_still_print_with_many_locations(app, sql):
    """A column per location once ran off the page; many locations now continue in further tables."""
    from heaven_angel.services.reports import render_report_excel, render_report_pdf
    for _ in range(80):
        make_branch(sql)
    make_inventory(sql, make_branch(sql), make_product(sql), stock_qty=3, reorder_level=1)
    with app.test_request_context():
        report = get_report("yearly_summary", parse_report_filters({"year": "2020"}))
        bottles = [s for s in report["stock"] if s["title"] == "Perfume bottles" or s["title"].startswith("Bottles, ")]
        assert len(bottles) > 10 and all(len(s["columns"]) <= 10 for s in bottles)
        assert all(len(s["title"]) <= 31 for s in report["stock"])  # an Excel tab name
        assert render_report_pdf(report).getvalue()
        assert render_report_excel(report).getvalue()


def test_material_costing_agrees_with_base_cost_page(app):
    """System prices and batch averages in the report are the ones Base Cost of Goods shows."""
    from heaven_angel.db import query
    from heaven_angel.services.base_cost import reference_rate_per_ml
    with app.test_request_context():
        report = get_report("material_costing", parse_report_filters({}))
        system = float(query("SELECT rate_per_ml FROM bulk_rate_settings WHERE id = 1",
                             fetchone=True)["rate_per_ml"])
        average, _ = reference_rate_per_ml()
    rate = report["rows"][-1]
    assert rate["system"] == system
    assert rate["average"] == (None if average is None else float(average))
    bottle = report["rows"][0]
    if average is not None:  # the rate is the full bottle cost shared over its 85 mL
        assert abs(bottle["average"] / 85 - float(average)) < 0.001
    sections = {section["title"]: section for section in report["sections"]}
    assert "Material prices" in sections
    for mix in sections["How the alcohol is mixed"]["rows"]:
        parts = [float(mix[key].replace(",", "")) for key in ("alcohol", "water", "mix")]
        assert abs(parts[0] + parts[1] - parts[2]) < 0.01


def test_products_report_counts_hq_stock_only(app, sql):
    """All Products and its report show what HQ has; a branch's bottles are not added in."""
    sku = make_product(sql)
    make_inventory(sql, make_branch(sql), sku, stock_qty=15, reorder_level=1)
    with app.test_request_context():
        report = get_report("products", parse_report_filters({"search": sku}))
    assert [r["total_stock"] for r in report["rows"] if r["sku"] == sku] == [0]


def test_all_products_stock_follows_the_location_filter(app, client, sql):
    """All Products counts the warehouse by default; a branch or all locations can be picked."""
    import re

    from factories import login, make_user
    sku = make_product(sql)
    make_inventory(sql, 1, sku, stock_qty=4, reorder_level=1)
    branch_id = make_branch(sql)
    make_inventory(sql, branch_id, sku, stock_qty=15, reorder_level=1)
    user = make_user(sql, role="Admin", branch_id=None)
    login(client, user["username"], user["password"], "Admin")
    for query_string, expected in (("", "4"), (f"?location={branch_id}", "15"), ("?location=all", "19")):
        page = client.get(f"/admin/products{query_string}").get_data(as_text=True)
        row = next(r for r in page.split("<tr")[1:] if sku in r)
        assert re.search(r'data-label="Stock"[^>]*>(\d+)<', row).group(1) == expected


def test_renaming_a_product_renames_its_scent_oil_and_batches(client, sql):
    """The oil and bulk batches of a scent follow the product's new name."""
    from factories import login, make_user
    sku = make_product(sql)
    code = sku  # a test SKU has no size suffix, so it is its own product code
    cur = sql.cursor()
    cur.execute("INSERT INTO scent_oils (base_code, scent_name) VALUES (%s, 'Old Name')", (code,))
    sql.commit()
    cur.close()
    user = make_user(sql, role="Admin", branch_id=None)
    login(client, user["username"], user["password"], "Admin")
    client.post("/admin/products/edit", data={"sku": sku, "item_name": "New Name", "variant": "Male", "price": "170"})
    cur = sql.cursor()
    cur.execute("SELECT scent_name FROM scent_oils WHERE base_code = %s", (code,))
    assert cur.fetchone()[0] == "New Name"
    cur.close()


def test_report_bundle_is_one_pdf_or_one_workbook(app, client, sql):
    """Download everything: one PDF or one Excel file with a contents page, not a ZIP."""
    import io

    from factories import login, make_user
    from openpyxl import load_workbook
    admin = make_user(sql, role="Admin", branch_id=None)
    login(client, admin["username"], admin["password"], "Admin")
    pdf = client.get("/admin/reports/bundle?period=all&format=pdf")
    assert pdf.status_code == 200 and pdf.mimetype == "application/pdf" and pdf.get_data()[:5] == b"%PDF-"
    xlsx = client.get("/admin/reports/bundle?period=all&format=xlsx")
    assert xlsx.status_code == 200 and "spreadsheetml" in xlsx.mimetype
    names = load_workbook(io.BytesIO(xlsx.get_data())).sheetnames
    assert names[0] == "Contents" and any(n.startswith("Weekly") for n in names) and not any("Log" in n or "Login" in n for n in names)
    assert client.get("/admin/reports/bundle?format=exe").status_code == 404
