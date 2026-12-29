"""The Manual Count page and its save, shared by HQ and branches. Each side counts only its own
stock: HQ the warehouse, a branch its own bottles."""
from flask import current_app, flash, redirect, render_template, request, session, url_for

from heaven_angel.db import TransactionAborted, query, transaction
from heaven_angel.services.audit import log_action
from heaven_angel.services.feedback import flash_done
from heaven_angel.routes.admin.batch_formulas import ensure_cost_columns
from heaven_angel.services.stock_count import NoChange, apply_count
from heaven_angel.sockets import notify_all
from heaven_angel.utils import (
    ValidationError, parse_non_negative_decimal, parse_non_negative_int, parse_required_text,
)

KIND_LABELS = {"bottle": "Bottles", "material": "Materials", "oil": "Scent oils", "bulk": "Mixed batches"}


def bottle_rows(branch_id):
    """The bottles one location can count, with their current numbers."""
    return query(
        """SELECT bi.branch_id, bi.sku AS ref_sku, p.item_name AS name, p.variant, bi.stock_qty AS qty, 'pcs' AS unit
           FROM branch_inventory bi JOIN products p ON p.sku = bi.sku
           WHERE p.unit <> 'BULK' AND bi.branch_id = %s
           ORDER BY LEFT(bi.sku, 1), CAST(SUBSTRING(bi.sku, 2) AS UNSIGNED), bi.sku""", (branch_id,))


def count_page(side, kind, kinds, rows):
    """`side` is "admin" or "branch": which routes the page links and posts to."""
    return render_template("admin/stock_count.html", kind=kind, kinds=kinds, rows=rows,
                           list_endpoint=f"{side}.stock_count", save_endpoint=f"{side}.stock_count_adjust")


def _parse_counts(kind, keys, values, branch_id):
    """(key, ref, counted) for every filled box; empty boxes are not counted. A bottle of any other
    location than `branch_id` is refused."""
    counts = []
    for key, value in zip(keys, values):
        if not value.strip():
            continue
        if kind == "bottle":
            counted = parse_non_negative_int(value, "Counted stock")
            posted, _, sku = key.partition("|")
            if int(posted) != branch_id:
                raise ValidationError("You can only count the stock of your own location.")
            ref = {"branch_id": branch_id, "sku": sku}
        else:
            counted = parse_non_negative_decimal(value, "Counted stock")
            ref = {"code": key} if kind == "oil" else {"id": int(key)}
        counts.append((key, ref, counted))
    return counts


def save_count(side, kinds, branch_id):
    """Set every counted item in one save (all or nothing). Stock only: money is never touched."""
    kind = request.form.get("kind", "")
    where = {"kind": kind} if kind in kinds and len(kinds) > 1 else {}
    back = redirect(url_for(f"{side}.stock_count", **where))
    # A refused save reopens the dialog with what was typed.
    retry = redirect(url_for(f"{side}.stock_count", retry=1, **where))
    try:
        if kind not in kinds:
            raise ValidationError("Pick what to change.")
        reason = parse_required_text(request.form.get("reason"), "Reason", 150)
        counts = _parse_counts(kind, request.form.getlist("key"), request.form.getlist("counted"), branch_id)
    except ValidationError as err:
        flash(str(err), "error")
        return retry
    except ValueError:
        flash("That item isn't valid. Reload the page and try again.", "error")
        return retry
    ensure_cost_columns()     # the dated record of mixed batch changes
    changed = []
    names = dict(zip(request.form.getlist("key"), request.form.getlist("label")))
    name = ""
    try:
        with transaction() as conn:
            cur = conn.cursor(dictionary=True)
            for key, ref, counted in counts:
                name = names.get(key, key)
                try:
                    changed.append(apply_count(
                        cur, kind=kind, ref=ref, counted=counted, reason=reason, user_id=session.get("user_id")))
                except NoChange:
                    continue
            cur.close()
    except TransactionAborted as err:
        flash(f"Nothing was saved. {name}: {err}", "error")
        return retry
    except Exception:
        current_app.logger.exception("manual count failed for %s %s", kind, name)
        flash("Couldn't save the count. Please try again.", "error")
        return retry
    if not changed:
        flash("Nothing changed: the boxes are empty or match the system.", "error")
        return back
    notify_all(["inventory", "movement_logs", "materials", "production"])
    for label, before, after, unit in changed:
        log_action("stock_count", target=label[:120], details=f"{before:g} -> {after:g} {unit} · {reason}"[:255])
    flash_done(f"{len(changed)} item{'s' if len(changed) != 1 else ''} updated.", title="Manual count saved")
    return back
