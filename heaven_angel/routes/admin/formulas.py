import decimal

from flask import (
    flash, redirect, render_template,
    request, url_for,
)

from heaven_angel.services.feedback import flash_done
from heaven_angel.db import execute, query
from heaven_angel.decorators import admin_required
from heaven_angel.services.audit import log_action
from heaven_angel.services.base_cost import reference_costs_by_unit, reference_rate_per_ml
from heaven_angel.sockets import notify_all
from heaven_angel.utils import (
    FORMULA_UNITS, ValidationError,
    parse_non_negative_decimal,
)

from heaven_angel.routes.admin._common import bp
from heaven_angel.routes.admin.batch_formulas import load_formula_config


# ---------------------------------------------------------------- unit formulas (COGS)
@bp.route("/formulas")
@admin_required
def formulas():
    """Cost-of-goods settings: Bulk/Refill rate per mL and flat base cost per Bottled size.

    Formula items per size are reference only; production() charges the base cost.
    References come from active batches that targeted that size (none if untargeted).
    """
    bulk_rate = query(
        "SELECT rate_per_ml FROM bulk_rate_settings WHERE id = 1", fetchone=True,
    )["rate_per_ml"]
    # Bulk/Refill reference: average all-in cost per mL across active batches (same
    # figure as the Mixed Batches page). Informational; Save rate is manual.
    rate_reference, rate_batch_count = reference_rate_per_ml()
    cogs_rows = query(
        "SELECT unit, base_cost_per_unit FROM unit_cogs_settings")
    cogs_by_unit = {r["unit"]: r["base_cost_per_unit"] for r in cogs_rows}
    # Per-size reference: averaged cost_per_new/refill_bottle of active batches that
    # targeted this size; none if no batch did.
    references = reference_costs_by_unit()
    # FORMULA_UNITS is PRODUCT_UNITS minus BULK; every size gets a row (default 0).
    units = []
    for u in FORMULA_UNITS:
        cost_per_new, cost_per_refill, batch_count = references.get(u, (None, None, 0))
        units.append({
            "unit": u,
            "base_cost_per_unit": cogs_by_unit.get(u, decimal.Decimal("0")),
            "reference_cost_per_new": cost_per_new,
            "reference_cost_per_refill": cost_per_refill,
            "reference_batch_count": batch_count,
        })
    return render_template(
        "admin/formulas.html",
        units=units,
        bottle_unit=load_formula_config()["bottle_unit"],
        bulk_rate=bulk_rate,
        reference_rate_per_ml=rate_reference,
        reference_rate_batch_count=rate_batch_count,
    )


@bp.route("/formulas/save-bulk-rate", methods=["POST"])
@admin_required
def save_bulk_rate():
    """Update the single shared ₱-per-mL rate every Bulk/Refill product is
    produced/sold at (see bulk_rate_settings in schema.sql). Production
    still lets this be overridden per batch (raw material costs
    fluctuate); Record Sale always uses this rate as-is.
    """
    try:
        rate = parse_non_negative_decimal(
            request.form.get("rate_per_ml"), "Rate per mL")
    except ValidationError as err:
        flash(str(err), "error")
        return redirect(url_for("admin.formulas"))

    execute("UPDATE bulk_rate_settings SET rate_per_ml = %s WHERE id = 1", (rate,))
    notify_all(["materials"])
    log_action("save_bulk_rate", details=f"₱{rate:.4f}/mL")
    flash_done(f"Bulk/Refill rate set to ₱{rate:.4f} per mL.", title="Rate saved")
    return redirect(url_for("admin.formulas"))


@bp.route("/formulas/save-unit-cogs", methods=["POST"])
@admin_required
def save_unit_cogs():
    """Set the flat base cost of goods for one Bottled packaging size
    (see unit_cogs_settings in schema.sql) — this is what production()
    logs as cogs_per_unit for that size, independent of whichever mixed
    batch a run happens to draw from (a batch's own real cost/mL stays
    informational, shown on the Mixed Batches page only).
    """
    unit = request.form.get("unit")
    if unit not in FORMULA_UNITS:
        flash("Select a valid packaging size.", "error")
        return redirect(url_for("admin.formulas"))

    try:
        base_cost = parse_non_negative_decimal(
            request.form.get("base_cost_per_unit"), "Base cost per unit")
    except ValidationError as err:
        flash(str(err), "error")
        return redirect(url_for("admin.formulas"))

    execute(
        """INSERT INTO unit_cogs_settings (unit, base_cost_per_unit) VALUES (%s, %s)
           ON DUPLICATE KEY UPDATE base_cost_per_unit = VALUES(base_cost_per_unit)""",
        (unit, base_cost),
    )
    notify_all(["materials"])
    log_action("save_unit_cogs", target=unit,
               details=f"₱{base_cost:,.4f}/unit")
    flash_done(f"{unit} base cost of goods set to ₱{base_cost:,.4f} per unit.", title="Base cost saved")
    return redirect(url_for("admin.formulas"))
