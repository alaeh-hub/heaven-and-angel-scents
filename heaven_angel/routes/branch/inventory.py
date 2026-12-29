
from flask import render_template, request

from heaven_angel.db import query
from heaven_angel.decorators import branch_required
from heaven_angel.services.list_filters import read_filters
from heaven_angel.services.movement_filters import MOVEMENT_TYPES, apply_movement_filters
from heaven_angel.services import bulk_stock
from heaven_angel.utils import (
    BOTTLE_UNITS,
)

from heaven_angel.routes.branch._common import _branch_id, bp


# ---------------------------------------------------------------- inventory
# This branch's stock list (bottles), and its mL below.
@bp.route("/inventory")
@branch_required
def inventory():
    bid = _branch_id()
    rows = query(
        """SELECT p.sku, p.item_name, p.variant, p.unit, p.price, p.image_path,
                  bi.stock_qty, bi.reorder_level
           FROM branch_inventory bi JOIN products p ON bi.sku = p.sku
           WHERE bi.branch_id = %s AND p.unit <> 'BULK'
           ORDER BY LEFT(p.sku, 1), CAST(SUBSTRING(p.sku, 2) AS UNSIGNED), p.sku""",
        (bid,),
    )
    # Bottles only: branches never stock BULK, so a row would be a false alert.
    return render_template("branch/inventory.html", rows=rows, unit_choices=BOTTLE_UNITS,
                           bulk_rows=bulk_stock.branch_rows(bid))


# ---------------------------------------------------------------- movement logs
@bp.route("/movement-logs")
@branch_required
def movement_logs():
    """Production/Sale/Refill activity only, scoped to this branch.

    Same exclusion as admin.movement_logs(): stock-request-driven
    movements (DISPATCH, RECEIPT, DAMAGE, ADJUSTMENT — every row tagged
    reference_type='STOCK_REQUEST' by dispatch_request() /
    receive_stock()) are left out here, since a delivery's own review
    page and receipt PDF already show that history in full. See
    Receive Shipment for that instead.
    """
    bid = _branch_id()
    filters = read_filters(request.args, {"move": MOVEMENT_TYPES})
    sql, params = apply_movement_filters(
        """SELECT sml.*, p.item_name, p.unit
           FROM stock_movement_logs sml
           JOIN sale_catalog p ON sml.sku = p.sku
           WHERE sml.branch_id = %s
             AND (sml.reference_type IS NULL OR sml.reference_type != 'STOCK_REQUEST')""",
        [bid], filters)
    sql += f" ORDER BY sml.created_at DESC LIMIT {1000 if filters['active'] else 200}"
    logs = query(sql, tuple(params))
    return render_template("branch/movement_logs.html", logs=logs, filters=filters,
                           filter_choices=[("move", "Movement", list(MOVEMENT_TYPES))])


# ---------------------------------------------------------------- shipment discrepancies
@bp.route("/discrepancies")
@branch_required
def discrepancies():
    """The flip side of movement_logs() above: only DAMAGE and ADJUSTMENT
    rows tied to a delivery (reference_type='STOCK_REQUEST') — units
    reported damaged in transit, or dispatched but never received/
    reported damaged (see receive_stock()'s shortfall handling). Each
    delivery's own receipt already shows this per-item, but there's no
    other place to see "which deliveries have had problems" across
    time without opening every Fulfilled receipt one by one.
    """
    bid = _branch_id()
    rows = query(
        """SELECT sml.*, CONCAT(p.item_name, IF(p.unit = 'BULK', ' (mL)', '')) AS item_name, sr.delivery_number
           FROM stock_movement_logs sml
           JOIN sale_catalog p ON sml.sku = p.sku
           LEFT JOIN stock_requests sr
             ON sml.reference_type = 'STOCK_REQUEST' AND sml.reference_id = sr.request_id
           WHERE sml.branch_id = %s
             AND sml.reference_type = 'STOCK_REQUEST'
             AND sml.movement_type IN ('DAMAGE', 'ADJUSTMENT')
           ORDER BY sml.created_at DESC LIMIT 200""",
        (bid,),
    )
    return render_template("branch/discrepancies.html", rows=rows)
