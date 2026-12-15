"""Credit Mark paid, Stock Count, material alerts, customer contacts, list filters,
the Ctrl K record search and the daily summary."""
import pytest

from factories import (get_form_token, get_inventory_qty, last_movement_log, login, make_branch,
                       make_inventory, make_product, make_raw_material, make_user)
from heaven_angel.services import daily_digest

HQ = 1


@pytest.fixture()
def other_client(app):
    return app.test_client()


def _admin(client, sql):
    user = make_user(sql, role="Admin", branch_id=None)
    login(client, user["username"], user["password"], "Admin")
    return user


def _branch(client, sql, branch_id=None):
    branch_id = branch_id or make_branch(sql)
    user = make_user(sql, role="Branch", branch_id=branch_id)
    login(client, user["username"], user["password"], "Branch")
    return branch_id


def _sell(client, url, sku, **extra):
    data = {"sku": sku, "sale_type": "Sale", "payment_method": "Cash", "qty_sold": "1",
            "unit_price": "50.00", "form_token": get_form_token(client, url)}
    data.update(extra)
    return client.post(url, data=data)


def _one(sql, query, params=()):
    cur = sql.cursor(dictionary=True)
    cur.execute(query, params)
    row = cur.fetchone()
    cur.close()
    return row


# ---------------------------------------------------------------- credit: Mark paid
def test_branch_mark_paid_settles_that_buyers_credit_only(client, sql):
    """Branch mark paid settles that buyers credit only."""
    branch_id = _branch(client, sql)
    sku = make_product(sql, price="50.00")
    make_inventory(sql, branch_id, sku, stock_qty=10)
    _sell(client, "/branch/record-sale", sku, payment_method="Credit", buyer_name="Ana")
    _sell(client, "/branch/record-sale", sku, payment_method="Credit", buyer_name="Ben")

    resp = client.post("/branch/credit-purchases/settle", data={"buyer": "Ana"})

    assert resp.status_code == 302
    ana = _one(sql, "SELECT credit_settled_at FROM sales WHERE branch_id=%s AND buyer_name='Ana'", (branch_id,))
    ben = _one(sql, "SELECT credit_settled_at FROM sales WHERE branch_id=%s AND buyer_name='Ben'", (branch_id,))
    assert ana["credit_settled_at"] is not None
    assert ben["credit_settled_at"] is None
    assert "Ana" not in client.get("/branch/credit-purchases").get_data(as_text=True).split("By name", 1)[1]


def test_mark_paid_cannot_touch_another_branchs_credit(client, other_client, sql):
    """Mark paid cannot touch another branchs credit."""
    owner = _branch(client, sql)
    sku = make_product(sql, price="50.00")
    make_inventory(sql, owner, sku, stock_qty=10)
    _sell(client, "/branch/record-sale", sku, payment_method="Credit", buyer_name="Ana")
    _branch(other_client, sql)

    other_client.post("/branch/credit-purchases/settle", data={"buyer": "Ana"})

    row = _one(sql, "SELECT credit_settled_at FROM sales WHERE branch_id=%s AND buyer_name='Ana'", (owner,))
    assert row["credit_settled_at"] is None


def test_admin_mark_paid_settles_one_buyer_at_one_branch(client, sql):
    """Admin mark paid settles one buyer at one branch."""
    _admin(client, sql)
    sku = make_product(sql, price="50.00")
    make_inventory(sql, HQ, sku, stock_qty=10)
    _sell(client, "/admin/record-sale", sku, payment_method="Credit", buyer_name="Cora")

    client.post("/admin/credit-purchases/settle", data={"branch_id": str(HQ), "buyer": "Cora"})

    row = _one(sql, "SELECT credit_settled_at, credit_settled_by FROM sales WHERE branch_id=%s AND buyer_name='Cora'", (HQ,))
    assert row["credit_settled_at"] is not None and row["credit_settled_by"]


# ---------------------------------------------------------------- request stock helpers
def test_request_stock_offers_low_stock_fill(client, sql):
    """Request stock offers low stock fill."""
    branch_id = _branch(client, sql)
    sku = make_product(sql, price="50.00")
    make_inventory(sql, branch_id, sku, stock_qty=1, reorder_level=10)

    html = client.get("/branch/request-stock").get_data(as_text=True)

    assert "fillLowBtn" in html
    assert f'"sku": "{sku}"' in html or f'"sku":"{sku}"' in html


# ---------------------------------------------------------------- Stock Count
def test_stock_count_sets_bottle_stock_and_logs_an_adjustment(client, sql):
    """Stock count sets bottle stock and logs an adjustment."""
    _admin(client, sql)
    sku = make_product(sql, price="50.00")
    make_inventory(sql, HQ, sku, stock_qty=10)

    resp = client.post("/admin/stock-count/adjust", data={
        "kind": "bottle", "branch_id": str(HQ), "sku": sku, "counted": "7", "reason": "Physical count"})

    assert resp.status_code == 302
    assert get_inventory_qty(sql, HQ, sku) == 7
    log = last_movement_log(sql, HQ, sku)
    assert log["movement_type"] == "ADJUSTMENT" and log["change_qty"] == -3
    assert (log["before_qty"], log["after_qty"]) == (10, 7)


def test_stock_count_needs_a_reason_and_a_real_change(client, sql):
    """Stock count needs a reason and a real change."""
    _admin(client, sql)
    sku = make_product(sql, price="50.00")
    make_inventory(sql, HQ, sku, stock_qty=10)

    client.post("/admin/stock-count/adjust", data={
        "kind": "bottle", "branch_id": str(HQ), "sku": sku, "counted": "7", "reason": ""})
    client.post("/admin/stock-count/adjust", data={
        "kind": "bottle", "branch_id": str(HQ), "sku": sku, "counted": "10", "reason": "same"})

    assert get_inventory_qty(sql, HQ, sku) == 10


def test_stock_count_changes_material_stock_but_not_its_cost(client, sql):
    """Stock count changes material stock but not its cost."""
    _admin(client, sql)
    material_id = make_raw_material(sql, unit="Gram", package_qty="100.000", package_cost="100.00")

    client.post("/admin/stock-count/adjust", data={
        "kind": "material", "id": str(material_id), "counted": "40", "reason": "Spilled"})

    row = _one(sql, "SELECT stock_qty, package_cost, cost_per_unit FROM raw_materials WHERE material_id=%s", (material_id,))
    assert float(row["stock_qty"]) == 40.0
    assert float(row["package_cost"]) == 100.0 and float(row["cost_per_unit"]) == 1.0


def test_stock_count_is_admin_only(client, sql):
    """Stock count is admin only."""
    _branch(client, sql)
    assert client.get("/admin/stock-count").status_code == 403
    assert client.post("/admin/stock-count/adjust", data={"kind": "bottle"}).status_code == 403


# ---------------------------------------------------------------- material low-stock alert
def test_material_reorder_level_flags_low_materials(client, sql):
    """Material reorder level flags low materials."""
    _admin(client, sql)
    material_id = make_raw_material(sql, unit="Gram", package_qty="100.000", package_cost="100.00")
    row = _one(sql, "SELECT * FROM raw_materials WHERE material_id=%s", (material_id,))

    client.post("/admin/materials/edit", data={
        "material_id": str(material_id), "material_name": row["material_name"], "unit": row["unit"],
        "purchase_mode": "Package", "package_qty": "100", "package_cost": "100", "reorder_level": "150"})

    saved = _one(sql, "SELECT reorder_level FROM raw_materials WHERE material_id=%s", (material_id,))
    assert float(saved["reorder_level"]) == 150.0
    assert "low material" in client.get("/admin/").get_data(as_text=True)


# ---------------------------------------------------------------- customers
def test_customer_contact_is_saved_and_shown(client, sql):
    """Customer contact is saved and shown."""
    _admin(client, sql)
    sku = make_product(sql, price="50.00")
    make_inventory(sql, HQ, sku, stock_qty=10)
    _sell(client, "/admin/record-sale", sku, customer_name="Dana Reyes")

    client.post("/admin/customers/contact", data={"customer_name": "Dana Reyes", "phone": "0917 555 1234", "notes": "VIP"})

    html = client.get("/admin/customers").get_data(as_text=True)
    assert "0917 555 1234" in html and "VIP" in html
    assert "Dana Reyes" not in client.get("/admin/customers?lapsed=30").get_data(as_text=True).split("Customer directory", 1)[1].split("customerContactOverlay", 1)[0]


def test_customer_contact_rejects_a_bad_phone(client, sql):
    """Customer contact rejects a bad phone."""
    _admin(client, sql)
    client.post("/admin/customers/contact", data={"customer_name": "Eli", "phone": "call me <b>"})
    assert _one(sql, "SELECT 1 AS x FROM customer_contacts WHERE customer_name='Eli'") is None


# ---------------------------------------------------------------- list filters
def test_sales_history_filters_by_payment_and_text(client, sql):
    """Sales history filters by payment and text."""
    _admin(client, sql)
    cash_sku = make_product(sql, price="50.00")
    credit_sku = make_product(sql, price="50.00")
    make_inventory(sql, HQ, cash_sku, stock_qty=10)
    make_inventory(sql, HQ, credit_sku, stock_qty=10)
    _sell(client, "/admin/record-sale", cash_sku)
    _sell(client, "/admin/record-sale", credit_sku, payment_method="Credit", buyer_name="Fay")

    html = client.get("/admin/sales-history?pay=Credit").get_data(as_text=True)
    assert credit_sku in html and cash_sku not in html
    html = client.get(f"/admin/sales-history?q={cash_sku}").get_data(as_text=True)
    assert cash_sku in html and credit_sku not in html
    html = client.get("/admin/sales-history?from=2000-01-01&to=2000-01-02").get_data(as_text=True)
    assert cash_sku not in html and "No sales match" in html


def test_branch_sales_history_filter_stays_in_its_branch(client, other_client, sql):
    """Branch sales history filter stays in its branch."""
    owner = _branch(client, sql)
    sku = make_product(sql, price="50.00")
    make_inventory(sql, owner, sku, stock_qty=10)
    _sell(client, "/branch/record-sale", sku)
    _branch(other_client, sql)

    mine = client.get(f"/branch/sales-history?q={sku}").get_data(as_text=True)
    assert f"Test Product {sku}" in mine
    # The search box echoes the text back, so check the empty state, not the SKU.
    theirs = other_client.get(f"/branch/sales-history?q={sku}").get_data(as_text=True)
    assert "No sales match" in theirs and f"Test Product {sku}" not in theirs


# ---------------------------------------------------------------- Ctrl K record search
def test_quick_search_finds_products_receipts_and_stays_in_scope(client, other_client, sql):
    """Quick search finds products receipts and stays in scope."""
    owner = _branch(client, sql)
    sku = make_product(sql, price="50.00")
    make_inventory(sql, owner, sku, stock_qty=10)
    _sell(client, "/branch/record-sale", sku, customer_name="Gina Cruz")
    sale_id = _one(sql, "SELECT MAX(sale_id) AS id FROM sales WHERE branch_id=%s", (owner,))["id"]
    _branch(other_client, sql)

    mine = client.get(f"/quick-search/?q={sku}").get_json()["results"]
    assert any(r["group"] == "Products" for r in mine)
    assert any(r["group"] == "Receipts" for r in client.get(f"/quick-search/?q=SR-{sale_id:06d}").get_json()["results"])
    assert any(r["group"] == "Customers" for r in client.get("/quick-search/?q=Gina").get_json()["results"])
    theirs = other_client.get(f"/quick-search/?q=SR-{sale_id:06d}").get_json()["results"]
    assert not [r for r in theirs if r["group"] == "Receipts"]
    assert not other_client.get("/quick-search/?q=Gina").get_json()["results"]
    assert client.get("/quick-search/?q=a").get_json()["results"] == []


def test_quick_search_needs_a_login(client):
    """Quick search needs a login."""
    assert client.get("/quick-search/?q=abc").status_code == 302


# ---------------------------------------------------------------- daily summary
def test_daily_summary_builds_and_reads_plainly(app, sql):
    """Daily summary builds and reads plainly."""
    with app.app_context():
        text = daily_digest.render_text(daily_digest.build_digest())
    assert text.startswith("Heaven & Angel Scents: summary for")
    assert "Sales: PHP" in text


def test_daily_summary_refuses_without_mail_settings(app):
    """Daily summary refuses without mail settings."""
    saved = app.config["MAIL_SERVER"]
    app.config["MAIL_SERVER"] = ""
    try:
        with app.app_context():
            ok, reason = daily_digest.send_digest(force=True)
    finally:
        app.config["MAIL_SERVER"] = saved
    assert ok is False and "set up" in reason


def test_daily_summary_settings_round_trip(client, sql):
    """Daily summary settings round trip."""
    _admin(client, sql)
    client.post("/admin/digest/save", data={"hour": "9", "auto": "0", "next": "/admin/"})
    assert "Daily summary" in client.get("/admin/").get_data(as_text=True)
