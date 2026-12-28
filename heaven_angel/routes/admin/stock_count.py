"""Manual Count for HQ: fix a warehouse stock number when it differs from the physical count.
Branches count their own bottles (routes/branch/stock_count.py)."""
from flask import request

from heaven_angel.db import query
from heaven_angel.decorators import admin_required
from heaven_angel.services.stock_count import KINDS

from heaven_angel.routes.admin._common import bp
from heaven_angel.routes.manual_count import KIND_LABELS, bottle_rows, count_page, save_count


def _hq_id():
    row = query("SELECT branch_id FROM branches WHERE is_hq = TRUE ORDER BY branch_id LIMIT 1", fetchone=True)
    return row["branch_id"] if row else None


@bp.route("/stock-count")
@admin_required
def stock_count():
    """List what can be corrected for one kind of stock, with its current number."""
    kind = request.args.get("kind", "bottle")
    if kind not in KINDS:
        kind = "bottle"
    if kind == "bottle":
        rows = bottle_rows(_hq_id())
    elif kind == "material":
        rows = query("""SELECT material_id AS ref_id, material_name AS name, stock_qty AS qty, LOWER(unit) AS unit
                        FROM raw_materials ORDER BY material_name""")
    elif kind == "oil":
        rows = query("""SELECT base_code AS ref_code, CONCAT(scent_name, ' (', base_code, ')') AS name,
                               stock_qty AS qty, 'mL' AS unit FROM scent_oils ORDER BY base_code""")
    else:
        rows = query("""SELECT batch_id AS ref_id, CONCAT(COALESCE(batch_code, CONCAT('#', batch_id)), ' · ', scent_name) AS name,
                               remaining_ml AS qty, 'mL' AS unit, total_volume_ml + moved_ml AS max_qty
                        FROM bulk_batches ORDER BY created_at DESC, batch_id DESC""")
    return count_page("admin", kind, KIND_LABELS, rows)


@bp.route("/stock-count/adjust", methods=["POST"])
@admin_required
def stock_count_adjust():
    """Save the warehouse's counted numbers."""
    return save_count("admin", KIND_LABELS, _hq_id())
