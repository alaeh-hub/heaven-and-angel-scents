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
        "kind": "bottle", "key": f"{HQ}|{sku}", "counted": "7", "reason": "Physical count"})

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
        "kind": "bottle", "key": f"{HQ}|{sku}", "counted": "7", "reason": ""})
    client.post("/admin/stock-count/adjust", data={
        "kind": "bottle", "key": f"{HQ}|{sku}", "counted": "10", "reason": "same"})

    assert get_inventory_qty(sql, HQ, sku) == 10


def test_stock_count_changes_material_stock_but_not_its_cost(client, sql):
    """Stock count changes material stock but not its cost."""
    _admin(client, sql)
    material_id = make_raw_material(sql, unit="Gram", package_qty="100.000", package_cost="100.00")

    client.post("/admin/stock-count/adjust", data={
        "kind": "material", "key": str(material_id), "counted": "40", "reason": "Spilled"})

    row = _one(sql, "SELECT stock_qty, package_cost, cost_per_unit FROM raw_materials WHERE material_id=%s", (material_id,))
    assert float(row["stock_qty"]) == 40.0
    assert float(row["package_cost"]) == 100.0 and float(row["cost_per_unit"]) == 1.0


def test_stock_count_is_admin_only(client, sql):
    """Stock count is admin only."""
    _branch(client, sql)
    assert client.get("/admin/stock-count").status_code == 403
    assert client.post("/admin/stock-count/adjust", data={"kind": "bottle"}).status_code == 403


def test_each_location_counts_only_its_own_bottles(client, sql):
    """HQ cannot change a branch's bottles; the branch counts its own and nobody else's."""
    sku = make_product(sql, price="50.00")
    make_inventory(sql, HQ, sku, stock_qty=10)
    _admin(client, sql)
    branch_id = make_branch(sql)
    make_inventory(sql, branch_id, sku, stock_qty=15)

    client.post("/admin/stock-count/adjust", data={
        "kind": "bottle", "key": f"{branch_id}|{sku}", "counted": "1", "reason": "Physical count"})
    assert get_inventory_qty(sql, branch_id, sku) == 15

    client.post("/logout")
    user = make_user(sql, role="Branch", branch_id=branch_id)
    login(client, user["username"], user["password"], "Branch")
    page = client.get("/branch/stock-count").get_data(as_text=True)
    assert "15 pcs in system" in page and "10 pcs in system" not in page
    client.post("/branch/stock-count/adjust", data={
        "kind": "bottle", "key": f"{HQ}|{sku}", "counted": "1", "reason": "Physical count"})
    client.post("/branch/stock-count/adjust", data={
        "kind": "bottle", "key": f"{branch_id}|{sku}", "counted": "12", "reason": "Physical count"})
    assert get_inventory_qty(sql, HQ, sku) == 10
    assert get_inventory_qty(sql, branch_id, sku) == 12


def test_manual_count_saves_many_items_at_once_or_none(client, sql):
    """Empty boxes are left alone; one bad number saves nothing."""
    _admin(client, sql)
    skus = [make_product(sql, price="50.00") for _ in range(3)]
    for sku in skus:
        make_inventory(sql, HQ, sku, stock_qty=10)
    keys = [f"{HQ}|{sku}" for sku in skus]

    client.post("/admin/stock-count/adjust", data={
        "kind": "bottle", "key": keys, "counted": ["4", "", "12"], "reason": "Shelf count"})
    assert [get_inventory_qty(sql, HQ, sku) for sku in skus] == [4, 10, 12]

    refused = client.post("/admin/stock-count/adjust", data={
        "kind": "bottle", "key": [keys[0], f"{HQ}|NO-SUCH"], "counted": ["9", "1"], "reason": "Shelf count"})
    assert get_inventory_qty(sql, HQ, skus[0]) == 4
    assert "retry=1" in refused.headers["Location"]     # the dialog reopens with what was typed

    page = client.get("/admin/stock-count").get_data(as_text=True)
    assert "Manual Count" in page and "Count all" in page
    assert 'data-row="0"' in page                        # one "Count" button per item
    assert "4 pcs in system" in page

    make_raw_material(sql, unit="Gram", package_qty="12.500", package_cost="100.00")
    materials = client.get("/admin/stock-count?kind=material").get_data(as_text=True)
    assert "12.5 gram in system" in materials and 'placeholder="12.5"' in materials    # no trailing zeros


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


# ---------------------------------------------------------------- summary email content
def _fake_digest(is_hq=True):
    """A digest dict like build_digest() returns, so the wording can be tested without a database."""
    import datetime
    day = datetime.date(2026, 12, 15)
    d = {
        "kind": "daily", "label": "Yesterday", "title": "Tuesday, Dec 15, 2026", "day": day, "start": day,
        "end": day + datetime.timedelta(days=1), "branch_id": None if is_hq else 2,
        "branch_name": None if is_hq else "Balayan Branch", "is_hq": is_hq,
        "revenue": 12450.0, "receipts": 31,
        "compare": [{"label": "the day before", "revenue": 10000.0, "receipts": 20},
                    {"label": "last Tuesday", "revenue": 0.0, "receipts": 0}],
        "top_products": [{"item_name": "Oud <Royal>", "unit": "50ML", "qty": 9, "revenue": 4500}],
        "slow_products": [{"item_name": "Musk", "unit": "10ML", "sold_qty": 0, "in_stock": 12}],
        "low_items": [{"branch_name": "Balayan Branch", "item_name": "Rose", "unit": "50ML",
                       "stock_qty": 2, "reorder_level": 10}],
        "low_stock": 4, "credit_owed": 900.0, "credit_buyers": 1,
        "credit_oldest": datetime.datetime(2026, 12, 1, 10, 0),
        "top_debtors": [{"buyer": "Ana", "owed": 900, "oldest": datetime.datetime(2026, 12, 1, 10, 0)}],
        "longest_debtors": [{"buyer": "Ana", "owed": 900, "oldest": datetime.datetime(2026, 12, 1, 10, 0)}],
        "voids": 1, "void_amount": 150.0, "discrepancy_deliveries": 1, "discrepancy_units": 3,
        "stock_counts": 2, "pending_requests": 2, "by_branch": [], "cogs": None, "profit": None,
        "low_materials": 0, "new_inquiries": 0, "last_backup": None, "low_oils": 0, "oil_batch_ml": None, "stock_value": [],
        "branch_cards": [], "branch_cards_note": None,
    }
    if is_hq:
        d.update(cogs=5000.0, profit=7450.0, low_materials=1, new_inquiries=2,
                 branch_cards=[{"name": "Balayan Branch", "revenue": 12450.0, "receipts": 31, "before": 10000.0,
                                "low": 4, "credit": 900.0, "voids": 1}])
    return d


@pytest.mark.no_db
def test_summary_subject_has_the_key_number():
    """Summary subject has the key number."""
    d = _fake_digest()
    assert daily_digest.subject_for(d) == "Yesterday: PHP 12,450 from 31 receipts"
    assert daily_digest.subject_for(_fake_digest(False)) == "Balayan Branch, yesterday: PHP 12,450 from 31 receipts"


@pytest.mark.no_db
def test_summary_period_windows():
    """Summary period windows."""
    import datetime
    mon = datetime.date(2026, 12, 14)
    week = daily_digest.period_for("weekly", mon)
    assert (week["start"], week["end"]) == (datetime.date(2026, 12, 7), mon)
    month = daily_digest.period_for("monthly", datetime.date(2027, 1, 1))
    assert (month["start"], month["end"]) == (datetime.date(2026, 12, 1), datetime.date(2027, 1, 1))
    day = daily_digest.period_for("daily", datetime.date(2026, 12, 16))
    assert day["start"] == datetime.date(2026, 12, 15) and len(day["compare"]) == 2


@pytest.mark.no_db
def test_summary_html_and_text_show_the_sections():
    """Summary html and text show the sections."""
    d = _fake_digest()
    html = daily_digest.render_html(d, base="https://app.example.com")
    text = daily_digest.render_text(d, base="https://app.example.com")
    for needle in ("12,450.00", "Gross profit", "Rose", "Ana", "Each branch"):
        assert needle in html and needle in text
    assert "Oud &lt;Royal&gt;" in html and "<Royal>" not in html            # names are escaped
    assert "https://app.example.com/admin/credit-purchases" in html
    assert "https://app.example.com/admin/credit-purchases" in text
    assert "▲ 25%" in html and "▲ up 25%" in text


@pytest.mark.no_db
def test_summary_sections_can_be_switched_off():
    """Summary sections can be switched off."""
    d = _fake_digest()
    text = daily_digest.render_text(d, sections=[])
    for gone in ("Gross profit", "Top sellers", "Low stock", "Credit owed", "vs the day before", "Each branch"):
        assert gone not in text
    assert "Sales: PHP 12,450.00" in text and "Needs attention" in text


@pytest.mark.no_db
def test_branch_copy_never_shows_hq_only_numbers():
    """Branch copy never shows HQ only numbers."""
    d = _fake_digest(is_hq=False)
    for out in (daily_digest.render_html(d, base="https://x.test"), daily_digest.render_text(d, base="https://x.test")):
        assert "Gross profit" not in out and "Each branch" not in out
        assert "/admin/" not in out and "partner inquir" not in out and "raw material" not in out
        assert "backup" not in out.lower()
    assert "/branch/" in daily_digest.render_text(d, base="https://x.test")


@pytest.mark.no_db
def test_summary_without_link_base_has_no_buttons():
    """Summary without link base has no buttons."""
    assert "<a href" not in daily_digest.render_html(_fake_digest())


@pytest.mark.no_db
def test_quiet_day_has_nothing_to_report():
    """Quiet day has nothing to report."""
    d = _fake_digest()
    d.update(revenue=0, receipts=0, voids=0, discrepancy_deliveries=0, stock_counts=0, pending_requests=0,
             low_stock=0, low_materials=0, new_inquiries=0, credit_owed=0, last_backup=daily_digest.business_now())
    assert not daily_digest.has_activity(d)
    d["pending_requests"] = 1
    assert daily_digest.has_activity(d)


@pytest.mark.no_db
def test_summary_address_helpers():
    """Summary address helpers."""
    good, bad = daily_digest.split_emails("a@x.com, b@y.org; a@x.com nonsense")
    assert good == ["a@x.com", "b@y.org"] and bad == ["nonsense"]
    assert daily_digest.recipient_hint({"DIGEST_NOTIFY_EMAIL": "owner@x.com"}, {"extra_to": ["boss@y.org"]}) \
        == "o****@x.com, b***@y.org"


def test_summary_digest_builds_for_hq_and_a_branch(app, sql):
    """Summary digest builds for HQ and a branch, with the same shape and no HQ-only numbers on the branch copy."""
    branch_id = make_branch(sql)
    sku = make_product(sql, price="50.00")
    make_inventory(sql, branch_id, sku, stock_qty=1, reorder_level=5)
    with app.app_context():
        hq = daily_digest.build_digest()
        mine = daily_digest.build_digest(branch_id=branch_id)
        weekly = daily_digest.build_digest(kind="weekly")
        monthly = daily_digest.build_digest(kind="monthly", branch_id=branch_id)
    assert hq["profit"] is not None and mine["profit"] is None and mine["by_branch"] == []
    assert mine["new_inquiries"] == 0 and mine["last_backup"] is None
    assert any(r["item_name"] for r in mine["low_items"]) and mine["low_stock"] >= 1
    assert weekly["label"] == "Last week" and monthly["label"] == "Last month"
    with app.app_context():
        assert "Low stock" in daily_digest.render_text(mine)
        assert daily_digest.render_html(hq).startswith("<!DOCTYPE html>")


def test_summary_email_shows_stock_logo_and_low_oils_to_hq_only(app, sql):
    """HQ gets stock value, low scent oils and the logo; a branch copy gets no HQ-only numbers. mL stays mL."""
    branch_id = make_branch(sql)
    with app.app_context():
        hq = daily_digest.build_digest()
        mine = daily_digest.build_digest(branch_id=branch_id)
        assert "Stock on hand now" in daily_digest.render_text(hq)
        assert "Stock on hand now" not in daily_digest.render_text(mine)
        assert "Stock on hand now" not in daily_digest.render_html(mine)
        assert "cid:ha-logo" in daily_digest.render_html(mine)
    assert hq["stock_value"] and not mine["stock_value"] and mine["low_oils"] == 0
    assert daily_digest._sold_text({"unit": "BULK", "qty": 350}) == "350 mL"
    assert daily_digest._sold_text({"unit": "85ML", "qty": 20}) == "20 sold"


def test_summary_settings_save_sections_and_addresses(app, client, sql):
    """Summary settings save sections and addresses."""
    _admin(client, sql)
    branch_id = make_branch(sql)
    client.post("/admin/digest/save", data={
        "hour": "8", "auto": "0", "sections_present": "1", "sections": ["compare", "profit"],
        "skip_quiet": "1", "weekly": "1", "extra_to": "boss@example.com", f"branch_to_{branch_id}": "mgr@example.com",
        "next": "/admin/"})
    with app.app_context():                 # services read the database, so they need an app context
        saved = daily_digest.get_settings()
    assert saved["sections"] == ["compare", "profit"] and saved["weekly"] and not saved["monthly"]
    assert saved["extra_to"] == ["boss@example.com"]
    assert [b["email"] for b in saved["branches"] if b["branch_id"] == branch_id] == ["mgr@example.com"]
    client.post("/admin/digest/save", data={"hour": "8", "auto": "0", "extra_to": "not-an-email", "next": "/admin/"})
    with app.app_context():
        assert daily_digest.get_settings()["extra_to"] == ["boss@example.com"]      # a bad address saves nothing
