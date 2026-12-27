"""Stock count corrections done in the app (same rules as scripts/stock_count_correction.py).

Only the current stock number changes, never money: costs, prices, capital,
restocks and batch costs stay as they are. A bottle correction also writes an
ADJUSTMENT row to the inventory log dated now, so past months do not change.
"""
import decimal

from heaven_angel.db import TransactionAborted

D = decimal.Decimal
KINDS = ("bottle", "material", "oil", "bulk")


class NoChange(TransactionAborted):
    """The counted number already matches the system."""


def _change(system, counted):
    delta = D(counted) - D(system)
    if delta == 0:
        raise NoChange("The count is the same as the system. No change needed.")
    return delta


def apply_count(cur, *, kind, ref, counted, reason, user_id):
    """Set one item's stock to `counted`. Returns (label, before, after, unit).

    `ref` is {"branch_id", "sku"} for a bottle, {"id"} for a material or bulk batch,
    {"code"} for a scent oil. Raises TransactionAborted with a message to show as is.
    """
    if kind == "bottle":
        cur.execute("SELECT bi.stock_qty, p.unit FROM branch_inventory bi JOIN products p ON p.sku = bi.sku "
                    "WHERE bi.branch_id = %s AND bi.sku = %s FOR UPDATE", (ref["branch_id"], ref["sku"]))
        row = cur.fetchone()
        if not row or row["unit"] == "BULK":
            raise TransactionAborted("That bottle has no stock row there.")
        before, after = int(row["stock_qty"]), int(counted)
        delta = _change(before, after)
        cur.execute("UPDATE branch_inventory SET stock_qty = %s WHERE branch_id = %s AND sku = %s",
                    (after, ref["branch_id"], ref["sku"]))
        cur.execute(
            """INSERT INTO stock_movement_logs (branch_id, sku, change_qty, movement_type, notes,
                   created_by_user_id, before_qty, after_qty)
               VALUES (%s, %s, %s, 'ADJUSTMENT', %s, %s, %s, %s)""",
            (ref["branch_id"], ref["sku"], int(delta), f"Manual count: {reason}"[:255], user_id, before, after))
        return ref["sku"], before, after, "pcs"
    if kind == "material":
        cur.execute("SELECT material_name, unit, stock_qty FROM raw_materials WHERE material_id = %s FOR UPDATE",
                    (ref["id"],))
        row = cur.fetchone()
        if not row:
            raise TransactionAborted("That material no longer exists.")
        before, after = D(row["stock_qty"]), D(counted)
        _change(before, after)
        cur.execute("UPDATE raw_materials SET stock_qty = %s WHERE material_id = %s", (after, ref["id"]))
        return row["material_name"], before, after, row["unit"].lower()
    if kind == "oil":
        cur.execute("SELECT scent_name, stock_qty FROM scent_oils WHERE base_code = %s FOR UPDATE", (ref["code"],))
        row = cur.fetchone()
        if not row:
            raise TransactionAborted("That scent oil no longer exists.")
        before, after = D(row["stock_qty"]), D(counted)
        _change(before, after)
        cur.execute("UPDATE scent_oils SET stock_qty = %s WHERE base_code = %s", (after, ref["code"]))
        return f"{ref['code']} oil", before, after, "mL"
    if kind == "bulk":
        cur.execute("SELECT batch_code, scent_name, remaining_ml, total_volume_ml + moved_ml AS capacity FROM bulk_batches "
                    "WHERE batch_id = %s FOR UPDATE", (ref["id"],))
        row = cur.fetchone()
        if not row:
            raise TransactionAborted("That batch no longer exists.")
        before, after = D(row["remaining_ml"]), D(counted)
        if after > D(row["capacity"]):
            raise TransactionAborted(f"That is more than the whole batch ({D(row['capacity']):g} mL).")
        _change(before, after)
        cur.execute("UPDATE bulk_batches SET remaining_ml = %s WHERE batch_id = %s", (after, ref["id"]))
        return row["batch_code"] or f"batch #{ref['id']}", before, after, "mL"
    raise TransactionAborted("Pick what to change.")
