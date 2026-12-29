"""Regressions for the bug scan of 2026-12-29."""
import io
from types import SimpleNamespace

import pytest
from factories import get_form_token, make_product, make_raw_material, login, make_scent, make_scent_batch, make_user, unique_suffix

from heaven_angel.routes.admin.production import _combine_batches, _deduct_packaging
from heaven_angel.services.list_filters import read_filters
from openpyxl import Workbook

from heaven_angel.db import TransactionAborted, transaction
from heaven_angel.services.reports import get_report, parse_report_filters, render_report_excel
from heaven_angel.services.sales_import import parse_sales_import_workbook
from heaven_angel.services.scent_oils import parse_scent_oil_csv
from heaven_angel.services.stock_count import apply_count
from heaven_angel.utils import ValidationError, clean_text, parse_email, parse_non_negative_decimal, parse_optional_text, parse_positive_int


def _admin(client, sql):
    user = make_user(sql, role="Admin", branch_id=None)
    login(client, user["username"], user["password"], "Admin")


@pytest.mark.no_db
def test_hidden_characters_are_refused_or_removed():
    """A control character in an email or name used to crash the Excel reports."""
    with pytest.raises(ValidationError):
        parse_email("a\x01@b.co")
    assert parse_optional_text("Ana\x01 Cruz") == "Ana Cruz"
    assert clean_text("a\x07b\tc\n") == "ab\tc\n"


@pytest.mark.no_db
def test_excel_builds_from_old_rows_with_hidden_characters():
    """Rows saved before the input check still download."""
    report = {"report_type": "customers", "title": "Customers", "subtitle": "x\x01", "actor_label": "",
              "generated_at": __import__("datetime").datetime(2026, 1, 1), "columns": [("name", "Name", "str")],
              "rows": [{"name": "Ana\x01"}], "row_count": 1, "truncated": False, "totals": {}}
    assert render_report_excel(report).getvalue()[:2] == b"PK"


@pytest.mark.no_db
def test_extreme_dates_are_ignored():
    """The year 9999 used to give an error page."""
    assert read_filters({"to": "9999-12-31"})["to"] == ""
    filters = parse_report_filters({"week": "9999-12-31", "month": "9999-12", "date_to": "9999-12-31"})
    assert filters["week"] is None and filters["month"] is None and filters["date_to"] is None


def test_damaged_delivery_rows_do_not_change_earlier_month_stock(app, sql):
    """Damaged units never entered branch stock, so a past month must not take them out again."""
    sku, _ = make_scent(sql, unit="85ML")
    cur = sql.cursor()
    cur.execute("SELECT branch_id, branch_name FROM branches WHERE is_hq = FALSE ORDER BY branch_id LIMIT 1")
    branch_id, branch_name = cur.fetchone()
    cur.execute("INSERT INTO branch_inventory (branch_id, sku, stock_qty) VALUES (%s, %s, 50)", (branch_id, sku))
    sql.commit()

    def bottles():
        with app.test_request_context():
            rows = get_report("monthly_summary", parse_report_filters({"mode": "month", "month": "2020-01"}))["rows"]
        return next(r["count"] for r in rows if r["figure"] == f"{branch_name} bottles")

    before = bottles()
    cur.execute("""INSERT INTO stock_movement_logs (branch_id, sku, change_qty, movement_type, notes,
                       reference_type, reference_id) VALUES (%s, %s, -2, 'DAMAGE', %s, 'STOCK_REQUEST', 1)""",
                (branch_id, sku, unique_suffix()))
    sql.commit()
    cur.close()
    assert bottles() == before


def test_write_off_keeps_a_dated_record(client, sql):
    """The mL written off is logged as a move, so earlier month ends can count it."""
    _admin(client, sql)
    _, code = make_scent(sql)
    batch_id = make_scent_batch(sql, code, 200)
    client.post(f"/admin/bulk-batches/{batch_id}/write-off", data={"reason": "Too little to use"})
    cur = sql.cursor()
    cur.execute("SELECT ml FROM bulk_batch_moves WHERE batch_id = %s", (batch_id,))
    rows = cur.fetchall()
    cur.close()
    assert [float(r[0]) for r in rows] == [-200.0]


def test_clear_data_keeps_the_app_settings():
    """Email, backup and sign-in settings survive Clear data."""
    from heaven_angel.routes.admin.clear_data import CLEAR_DATA_KEEP_TABLES

    assert "app_settings" in CLEAR_DATA_KEEP_TABLES


def test_extreme_date_in_the_address_still_loads(client, sql):
    """Sales History with a year-9999 filter renders."""
    _admin(client, sql)
    assert client.get("/admin/sales-history?to=9999-12-31").status_code in (200, 302)


def test_manual_count_hides_used_up_batches_until_asked(client, sql):
    """A batch with no mL left is marked empty, so it stays out until "Show empty" is ticked."""
    _admin(client, sql)
    _, code = make_scent(sql)
    batch_id = make_scent_batch(sql, code, 100)
    cur = sql.cursor()
    cur.execute("UPDATE bulk_batches SET remaining_ml = 0 WHERE batch_id = %s", (batch_id,))
    sql.commit()
    cur.close()
    page = client.get("/admin/stock-count?kind=bulk").get_data(as_text=True)
    assert "data-show-empty" in page and 'data-empty="1"' in page


def test_manual_count_accepts_more_than_the_batch_was_made_at(app, sql):
    """A mixed batch has no upper limit in Manual Count."""
    _, code = make_scent(sql)
    batch_id = make_scent_batch(sql, code, 100)
    with app.test_request_context():
        with transaction() as conn:
            cur = conn.cursor(dictionary=True)
            apply_count(cur, kind="bulk", ref={"id": batch_id}, counted=250, reason="test", user_id=None)
    cur = sql.cursor()
    sql.commit()
    cur.execute("SELECT remaining_ml FROM bulk_batches WHERE batch_id = %s", (batch_id,))
    assert float(cur.fetchone()[0]) == 250
    cur.close()


def test_undoing_a_sale_gives_back_all_ml_to_a_batch_counted_above_its_size(client, app, sql):
    """Count 1,200 on a 1,000 mL batch, sell 300, undo: 1,200 again."""
    _admin(client, sql)
    _, code = make_scent(sql)
    batch_id = make_scent_batch(sql, code, 1000)
    with app.test_request_context():
        with transaction() as conn:
            cur = conn.cursor(dictionary=True)
            apply_count(cur, kind="bulk", ref={"id": batch_id}, counted=1200, reason="test", user_id=None)
    token = get_form_token(client, "/admin/record-sale")
    client.post("/admin/record-sale", data={"sku": f"{code}-BULK", "qty_sold": "300", "unit_price": "5",
                                            "sale_type": "Sale", "payment_method": "Cash", "form_token": token})
    cur = sql.cursor()
    sql.commit()
    cur.execute("SELECT sale_id FROM sale_batch_usage WHERE batch_id = %s", (batch_id,))
    sale_id = cur.fetchone()[0]
    client.post(f"/admin/sales/{sale_id}/void", data={"reason": "Wrong entry"})
    sql.commit()
    cur.execute("SELECT remaining_ml FROM bulk_batches WHERE batch_id = %s", (batch_id,))
    assert float(cur.fetchone()[0]) == 1200
    cur.execute("SELECT ml FROM bulk_batch_moves WHERE batch_id = %s", (batch_id,))
    assert [float(r[0]) for r in cur.fetchall()] == [200.0]
    cur.close()


@pytest.mark.no_db
def test_numbers_too_large_for_the_database_are_refused():
    """They used to give an error page."""
    with pytest.raises(ValidationError):
        parse_non_negative_decimal("1e30")
    with pytest.raises(ValidationError):
        parse_positive_int("100000000000")


@pytest.mark.no_db
def test_oil_import_leaves_untouched_stock_alone():
    """Stock left as downloaded must not overwrite what production has used since."""
    head = "code,scent,price_per_unit,stock,stock_at_download\n"
    assert parse_scent_oil_csv(head + "A1,x,2,500,500\n", {"A1"})[0][2] is None
    assert parse_scent_oil_csv(head + "A1,x,2,450,500\n", {"A1"})[0][2] == 450


@pytest.mark.no_db
def test_sales_import_reports_rows_it_would_skip():
    """A row far below the others is an error, not silently dropped."""
    book = Workbook()
    book.active.cell(row=2000, column=1, value="A1-85ML")
    data = io.BytesIO()
    book.save(data)
    data.seek(0)
    with pytest.raises(ValidationError):
        parse_sales_import_workbook(data)


def test_marking_credit_paid_settles_the_whole_receipt_after_its_first_line_is_gone(client, sql):
    """The scanner sends the first row still there, which is not the receipt's number any more."""
    _admin(client, sql)
    cur = sql.cursor()
    cur.execute("SELECT branch_id FROM branches WHERE is_hq = TRUE LIMIT 1")
    hq = cur.fetchone()[0]
    skus = [make_product(sql) for _ in range(3)]
    for sku in skus:
        cur.execute("INSERT INTO branch_inventory (branch_id, sku, stock_qty) VALUES (%s, %s, 9)", (hq, sku))
    sql.commit()
    token = get_form_token(client, "/admin/record-sale")
    client.post("/admin/record-sale", data={
        "cart_sku": skus, "cart_qty": ["1"] * 3, "cart_price": ["10"] * 3, "sale_type": "Sale",
        "payment_method": "Credit", "buyer_name": "Ana", "form_token": token})
    sql.commit()
    cur.execute("SELECT sale_id FROM sales WHERE sku IN (%s, %s, %s) ORDER BY sale_id", skus)
    first, second, third = [r[0] for r in cur.fetchall()]
    cur.execute("DELETE FROM sales WHERE sale_id = %s", (first,))
    sql.commit()
    client.post(f"/scan/sales/{second}/settle-credit", json={})
    sql.commit()
    cur.execute("SELECT COUNT(*) FROM sales WHERE sale_id IN (%s, %s) AND credit_settled_at IS NOT NULL",
                (second, third))
    assert cur.fetchone()[0] == 2
    cur.close()


def test_liquid_poured_into_a_packaged_batch_still_needs_packaging(app, sql):
    """Three empties came with the batch; two more bottles' worth was poured in without any."""
    _, code = make_scent(sql)
    old = make_scent_batch(sql, code, 255, created_at="2026-11-01 00:00:00")
    make_scent_batch(sql, code, 170)
    material = make_raw_material(sql, unit="Piece")
    cur = sql.cursor()
    cur.execute("UPDATE bulk_batches SET target_unit = '85ML', target_bottle_qty = 3 WHERE batch_id = %s", (old,))
    cur.execute("INSERT INTO bulk_batch_materials (batch_id, material_id, qty_used, qty_used_unit, "
                "cost_per_unit_snapshot, line_cost, is_packaging) VALUES (%s, %s, 3, 'Piece', 1, 3, TRUE)",
                (old, material))
    sql.commit()

    def waiting():
        sql.commit()
        cur.execute("SELECT unpacked_bottles FROM bulk_batches WHERE batch_id = %s", (old,))
        return cur.fetchone()[0]

    with app.test_request_context(), transaction() as conn:
        _combine_batches(conn.cursor(dictionary=True), code)
    assert waiting() == 2
    # Five bottles: three have their empties, the other two must come out of stock (none here).
    with pytest.raises(TransactionAborted, match="package 2 bottle"):
        with app.test_request_context(), transaction() as conn:
            run = SimpleNamespace(bulk_batch_id=old, qty=5, unit="85ML")
            inside = conn.cursor(dictionary=True)
            # other tests may have left stock; the refusal below rolls this back
            inside.execute("UPDATE raw_materials SET stock_qty = 0")
            _deduct_packaging(inside, run)
    cur.close()
