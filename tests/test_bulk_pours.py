"""Pouring batches together, and mL sent to a branch, against the real database."""
import datetime
from decimal import Decimal as D

import pytest

from factories import (get_request_item, get_in_transit_shipment_items, login, make_branch, make_raw_material,
                       make_scent, make_scent_batch, make_stock_request, make_user)


def _rows(sql, query, params=()):
    cur = sql.cursor(dictionary=True)
    cur.execute(query, params)
    found = cur.fetchall()
    cur.close()
    return found


def _run(sql, query, params=()):
    cur = sql.cursor()
    cur.execute(query, params)
    sql.commit()
    cur.close()


def _batch(sql, batch_id):
    return _rows(sql, "SELECT * FROM bulk_batches WHERE batch_id = %s", (batch_id,))[0]


def _admin(client, sql):
    user = make_user(sql, role="Admin", branch_id=None)
    login(client, user["username"], user["password"], "Admin")


def _combine(app, base):
    from heaven_angel.db import transaction
    from heaven_angel.routes.admin.production import _combine_batches

    with app.test_request_context(), transaction() as conn:
        return _combine_batches(conn.cursor(dictionary=True), base)


def test_combining_keeps_both_costs_and_remembers_the_empties(app, sql):
    """Liquid and all-in cost are weighted, and a poured batch's bottles aren't taken twice."""
    _, base = make_scent(sql)
    old = make_scent_batch(sql, base, 500, cost_per_ml="0.900000", created_at="2026-11-01 00:00:00")
    new = make_scent_batch(sql, base, 300, cost_per_ml="1.100000")
    material = make_raw_material(sql, unit="Piece")
    _run(sql, "UPDATE bulk_batches SET total_cost = 480, target_unit = '85ML', target_bottle_qty = 3 WHERE batch_id = %s",
         (new,))
    _run(sql, "INSERT INTO bulk_batch_materials (batch_id, material_id, qty_used, qty_used_unit, "
              "cost_per_unit_snapshot, line_cost, is_packaging) VALUES (%s, %s, 3, 'Piece', 1, 3, TRUE)",
         (new, material))

    _, moved, count = _combine(app, base)

    target, source = _batch(sql, old), _batch(sql, new)
    assert (moved, count) == (D(300), 2)
    assert (target["remaining_ml"], target["cost_per_ml"]) == (D(800), D("0.975000"))
    # (500 mL x 0.90 + 300 mL x 1.60 all-in) over 800 mL.
    assert target["all_in_per_ml"] == D("1.16250000")
    assert (target["packed_ready"], source["remaining_ml"]) == (3, D(0))
    assert source["unpacked_bottles"] == -1   # its empties went with the liquid
    moves = _rows(sql, "SELECT batch_id, ml FROM bulk_batch_moves WHERE batch_id IN (%s, %s)", (old, new))
    assert sorted(m["ml"] for m in moves) == [D(-300), D(300)]


def test_batches_for_different_bottle_sizes_are_not_mixed(app, sql):
    """Mixing would lock the liquid to one of the two sizes."""
    from heaven_angel.db import TransactionAborted

    _, base = make_scent(sql)
    first, second = make_scent_batch(sql, base, 500), make_scent_batch(sql, base, 300)
    _run(sql, "UPDATE bulk_batches SET target_unit = '85ML' WHERE batch_id = %s", (first,))
    _run(sql, "UPDATE bulk_batches SET target_unit = '10ML' WHERE batch_id = %s", (second,))

    with pytest.raises(TransactionAborted):
        _combine(app, base)
    assert _batch(sql, second)["remaining_ml"] == D(300)


def test_ml_sent_to_a_branch_is_recorded_like_bottles(app, client, sql):
    """Damage and shortfall reach Discrepancies, the receipt, the reports and Halo."""
    from heaven_angel.services.reports import get_report, parse_report_filters

    _, base = make_scent(sql)
    batch = make_scent_batch(sql, base, 1000, created_at="2026-01-01 00:00:00")
    branch = make_branch(sql)
    sku = f"{base}-BULK"
    request_id = make_stock_request(sql, branch, [{"sku": sku, "requested_qty": 100}], status="Pending")
    _admin(client, sql)
    client.post(f"/admin/requests/{request_id}/dispatch", data={
        "item_id[]": [str(get_request_item(sql, request_id, sku)["item_id"])], "dispatched_qty[]": ["100"]})

    other = app.test_client()
    user = make_user(sql, role="Branch", branch_id=branch)
    login(other, user["username"], user["password"], "Branch")
    shipment = get_in_transit_shipment_items(sql, request_id)[0]
    other.post("/branch/receive-stock", data={
        "shipment_id": str(shipment["shipment_id"]), "shipment_item_id[]": [str(shipment["shipment_item_id"])],
        "received_qty[]": ["60"], "damaged_qty[]": ["30"]})

    logged = {r["movement_type"]: r["change_qty"] for r in _rows(
        sql, "SELECT movement_type, change_qty FROM stock_movement_logs WHERE sku = %s", (sku,))}
    assert logged == {"DISPATCH": -100, "RECEIPT": 60, "DAMAGE": -30, "ADJUSTMENT": -10}
    for page in (client.get("/admin/discrepancies"), other.get("/branch/discrepancies")):
        assert f"Scent {base} (mL)" in page.get_data(as_text=True)

    # The warehouse figure for a past month leaves out what was sent since then.
    past = datetime.date(2026, 1, 31).isoformat()
    with app.test_request_context():
        for key in ("discrepancies", "stock_requests", "inventory_log"):
            assert get_report(key, parse_report_filters({"mode": "all"}))["rows"]
        rows = get_report("monthly_summary", parse_report_filters(
            {"mode": "range", "date_from": "2026-01-01", "date_to": past}))["rows"]
    held = {r["figure"]: r["count"] for r in rows if r["figure"].endswith("bulk (mL)")}
    assert held and _batch(sql, batch)["remaining_ml"] == D(900)


def test_a_fully_received_ml_delivery_has_a_receipt_and_halo_sees_it(app, client, sql):
    """The receipt prints, and Halo can say how much mL the branch holds."""
    from heaven_angel.routes.ai_tools.stock import check_stock
    from heaven_angel.services.receipts import build_receipt_pdf

    bottle, base = make_scent(sql)
    make_scent_batch(sql, base, 500)
    branch = make_branch(sql)
    sku = f"{base}-BULK"
    request_id = make_stock_request(sql, branch, [{"sku": sku, "requested_qty": 100}], status="Pending")
    _admin(client, sql)
    client.post(f"/admin/requests/{request_id}/dispatch", data={
        "item_id[]": [str(get_request_item(sql, request_id, sku)["item_id"])], "dispatched_qty[]": ["100"]})
    other = app.test_client()
    user = make_user(sql, role="Branch", branch_id=branch)
    login(other, user["username"], user["password"], "Branch")
    shipment = get_in_transit_shipment_items(sql, request_id)[0]
    other.post("/branch/receive-stock", data={
        "shipment_id": str(shipment["shipment_id"]), "shipment_item_id[]": [str(shipment["shipment_item_id"])],
        "received_qty[]": ["100"], "damaged_qty[]": ["0"]})

    with app.test_request_context():
        assert build_receipt_pdf(request_id)[0].getbuffer().nbytes > 1000
        found = check_stock({"sku": bottle}, {"role": "Branch", "branch_id": branch})
    assert [r["ml"] for r in found["branch_bulk_ml"]] == [100.0]
