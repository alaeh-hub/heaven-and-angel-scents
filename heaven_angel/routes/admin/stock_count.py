"""Stock Count: fix a stock number when it differs from the physical count (HQ only)."""
from flask import current_app, flash, redirect, render_template, request, session, url_for

from heaven_angel.services.feedback import flash_done
from heaven_angel.db import TransactionAborted, query, transaction
from heaven_angel.decorators import admin_required
from heaven_angel.services.audit import log_action
from heaven_angel.services.stock_count import KINDS, apply_count
from heaven_angel.sockets import notify_all
from heaven_angel.utils import (
    ValidationError, parse_non_negative_decimal, parse_non_negative_int, parse_required_text,
)

from heaven_angel.routes.admin._common import bp

_KIND_LABELS = {"bottle": "Bottles", "material": "Materials", "oil": "Scent oils", "bulk": "Bulk batches"}


@bp.route("/stock-count")
@admin_required
def stock_count():
    """List what can be corrected for one kind of stock, with its current number."""
    kind = request.args.get("kind", "bottle")
    if kind not in KINDS:
        kind = "bottle"
    branches = query("SELECT branch_id, branch_name, is_hq FROM branches ORDER BY is_hq DESC, branch_name")
    branch_filter = request.args.get("branch_id", "")
    if kind == "bottle":
        sql = """SELECT bi.branch_id, b.branch_name, bi.sku AS ref_sku, p.item_name AS name, p.variant,
                        bi.stock_qty AS qty, 'pcs' AS unit
                 FROM branch_inventory bi JOIN branches b ON b.branch_id = bi.branch_id
                 JOIN products p ON p.sku = bi.sku WHERE p.unit <> 'BULK'"""
        params = []
        if branch_filter.isdigit():
            sql += " AND bi.branch_id = %s"
            params.append(int(branch_filter))
        rows = query(sql + " ORDER BY p.item_name, bi.sku, b.is_hq DESC, b.branch_name", tuple(params))
    elif kind == "material":
        rows = query("""SELECT material_id AS ref_id, material_name AS name, stock_qty AS qty, LOWER(unit) AS unit
                        FROM raw_materials ORDER BY material_name""")
    elif kind == "oil":
        rows = query("""SELECT base_code AS ref_code, CONCAT(scent_name, ' (', base_code, ')') AS name,
                               stock_qty AS qty, 'mL' AS unit FROM scent_oils ORDER BY base_code""")
    else:
        rows = query("""SELECT batch_id AS ref_id, CONCAT(COALESCE(batch_code, CONCAT('#', batch_id)), ' · ', scent_name) AS name,
                               remaining_ml AS qty, 'mL' AS unit, total_volume_ml AS max_qty
                        FROM bulk_batches ORDER BY created_at DESC, batch_id DESC""")
    return render_template("admin/stock_count.html", kind=kind, kinds=_KIND_LABELS, rows=rows,
                           branches=branches, branch_filter=branch_filter)


@bp.route("/stock-count/adjust", methods=["POST"])
@admin_required
def stock_count_adjust():
    """Set one item's stock to what was counted. Stock only: money is never touched."""
    kind = request.form.get("kind", "")
    back = redirect(url_for("admin.stock_count", kind=kind if kind in KINDS else None,
                            branch_id=request.form.get("return_branch") or None))
    try:
        if kind not in KINDS:
            raise ValidationError("Pick what to change.")
        reason = parse_required_text(request.form.get("reason"), "Reason", 150)
        if kind == "bottle":
            counted = parse_non_negative_int(request.form.get("counted"), "Counted stock")
            ref = {"branch_id": int(request.form.get("branch_id", "")), "sku": request.form.get("sku", "")}
        else:
            counted = parse_non_negative_decimal(request.form.get("counted"), "Counted stock")
            ref = {"code": request.form.get("code", "")} if kind == "oil" else {"id": int(request.form.get("id", ""))}
    except ValidationError as err:
        flash(str(err), "error")
        return back
    except ValueError:
        flash("That item isn't valid. Reload the page and try again.", "error")
        return back
    try:
        with transaction() as conn:
            cur = conn.cursor(dictionary=True)
            label, before, after, unit = apply_count(
                cur, kind=kind, ref=ref, counted=counted, reason=reason, user_id=session.get("user_id"))
            cur.close()
    except TransactionAborted as err:
        flash(str(err), "error")
        return back
    except Exception:
        current_app.logger.exception("stock count adjust failed for %s %s", kind, ref)
        flash("Couldn't save that count. Please try again.", "error")
        return back
    notify_all(["inventory", "movement_logs", "materials", "production"])
    log_action("stock_count", target=label[:120], details=f"{before:g} -> {after:g} {unit} · {reason}"[:255])
    flash_done(f"{label}: stock set from {before:g} to {after:g} {unit}.", title="Stock count saved")
    return back
