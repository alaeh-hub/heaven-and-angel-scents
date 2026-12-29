import decimal

from flask import (
    Response, current_app, flash, jsonify, redirect, render_template,
    request, session, url_for,
)

from heaven_angel.services.feedback import flash_done
from heaven_angel.db import TransactionAborted, execute, query, transaction
from heaven_angel.decorators import admin_required
from heaven_angel.services.audit import log_action
from heaven_angel.services.material_prices import build_material_price_history, load_material_price_history  # noqa: F401
from heaven_angel.services.scent_oils import (
    OIL_PURCHASES_SQL, load_scent_oils, oil_summary, parse_scent_oil_csv, scent_oil_template_csv,
)
from heaven_angel.sockets import notify_all
from heaven_angel.utils import (
    MATERIAL_UNITS, ValidationError, is_duplicate_error,
    parse_non_negative_decimal, parse_optional_id,
    parse_past_date, parse_positive_decimal,
)

from heaven_angel.routes.admin._common import bp
from heaven_angel.routes.admin.batch_formulas import (
    ensure_cost_columns, load_formula_config, prepare_scent_oils, resolve_materials,
)


# ---------------------------------------------------------------- materials
@bp.route("/materials", methods=["GET", "POST"])
@admin_required
def materials():
    ensure_cost_columns()
    if request.method == "POST":
        material_name = request.form.get("material_name", "").strip()
        unit = request.form.get("unit")
        purchase_mode = request.form.get("purchase_mode", "Package")
        if purchase_mode not in ("Package", "Individual"):
            purchase_mode = "Package"
        receipt_number = request.form.get("receipt_number", "").strip() or None
        if receipt_number and len(receipt_number) > 60:
            flash("Receipt number must be under 60 characters.", "error")
            return redirect(url_for("admin.materials"))

        try:
            if not material_name or unit not in MATERIAL_UNITS:
                raise ValidationError(
                    "Please fill in every field with a valid value.")
            # Package vs Individual is descriptive; both need a real quantity.
            package_qty = parse_positive_decimal(
                request.form.get("package_qty"), "Quantity")
            package_cost = parse_non_negative_decimal(
                request.form.get("package_cost"), "Cost")
            supplier_id = parse_optional_id(
                request.form.get("supplier_id"), "Supplier")
            # Optional purchase date; blank means today.
            purchased_at = parse_past_date(
                request.form.get("purchased_at"), "Purchase date")
        except ValidationError as err:
            flash(str(err), "error")
            return redirect(url_for("admin.materials"))

        if supplier_id is not None:
            supplier_exists = query(
                "SELECT 1 FROM suppliers WHERE supplier_id = %s", (supplier_id,), fetchone=True
            )
            if not supplier_exists:
                flash("Select a valid supplier.", "error")
                return redirect(url_for("admin.materials"))

        cost_per_unit = package_cost / package_qty

        try:
            execute(
                """INSERT INTO raw_materials
                       (material_name, unit, purchase_mode, package_qty, package_cost,
                        receipt_number, cost_per_unit, stock_qty, supplier_id, created_at)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                (material_name, unit, purchase_mode, package_qty, package_cost,
                 receipt_number, cost_per_unit, package_qty, supplier_id, purchased_at),
            )
            notify_all(["materials"])
            log_action("add_material", target=material_name,
                       details=f"{package_qty:g} {unit} for ₱{package_cost:,.2f} — ₱{cost_per_unit:,.4f}/{unit.lower()}"
                       + (f" — receipt {receipt_number}" if receipt_number else ""))
            flash_done(
                f"{material_name} added at ₱{cost_per_unit:,.4f} per {unit.lower()}.", title="Material added")
        except Exception as exc:
            current_app.logger.exception(
                "add material failed for material_name=%s", material_name)
            if is_duplicate_error(exc):
                flash(f"'{material_name}' already exists in the materials list.", "error")
            else:
                flash("Couldn't save that material - check the name length and that the "
                      "quantity and cost aren't too large.", "error")
        return redirect(url_for("admin.materials"))

    materials_list = query(
        """SELECT rm.*, s.supplier_name
           FROM raw_materials rm
           LEFT JOIN suppliers s ON rm.supplier_id = s.supplier_id
           ORDER BY rm.material_name"""
    )

    # Suppliers directory merged onto this page; `suppliers` also feeds the material modals' picker.
    suppliers_list = query(
        f"""SELECT s.supplier_id, s.supplier_name, s.contact_person, s.phone, s.email,
                  s.address, s.notes, s.created_at,
                  COUNT(DISTINCT rm.material_id) AS material_count,
                  COALESCE(SUM(rm.package_cost + COALESCE(os.cost, 0)), 0) AS total_spent,
                  MAX(GREATEST(rm.created_at,
                               COALESCE(CAST(re.last_restock_at AS DATETIME), rm.created_at),
                               COALESCE(CAST(os.last_at AS DATETIME), rm.created_at))) AS last_purchase_at
           FROM suppliers s
           LEFT JOIN raw_materials rm ON rm.supplier_id = s.supplier_id
           LEFT JOIN (
               SELECT material_id, MAX(purchased_at) AS last_restock_at
               FROM material_restock_events GROUP BY material_id
           ) re ON re.material_id = rm.material_id
           LEFT JOIN {OIL_PURCHASES_SQL} os ON os.material_id = rm.material_id
           GROUP BY s.supplier_id, s.supplier_name, s.contact_person, s.phone, s.email,
                    s.address, s.notes, s.created_at
           ORDER BY total_spent DESC, s.supplier_name"""
    )
    # One row per supplier/material. Lifetime quantity and cost remain on
    # raw_materials; dated restock events add accurate purchase counts.
    material_rows = query(
        f"""SELECT rm.supplier_id, rm.material_name, rm.unit,
                  1 + COALESCE(re.restock_count, 0) + COALESCE(os.n, 0) AS purchase_count,
                  rm.package_qty + COALESCE(os.qty, 0) AS total_qty,
                  rm.package_cost + COALESCE(os.cost, 0) AS total_cost
           FROM raw_materials rm
           LEFT JOIN (
               SELECT material_id, COUNT(*) AS restock_count
               FROM material_restock_events GROUP BY material_id
           ) re ON re.material_id = rm.material_id
           LEFT JOIN {OIL_PURCHASES_SQL} os ON os.material_id = rm.material_id
           WHERE rm.supplier_id IS NOT NULL
           ORDER BY rm.material_name"""
    )
    materials_by_supplier = {}
    for row in material_rows:
        materials_by_supplier.setdefault(row["supplier_id"], []).append({
            "material_name": row["material_name"],
            "unit": row["unit"],
            "purchase_count": row["purchase_count"],
            "total_qty": float(row["total_qty"]),
            "total_cost": float(row["total_cost"]),
        })
    for s in suppliers_list:
        s["materials_supplied"] = materials_by_supplier.get(
            s["supplier_id"], [])

    supplier_totals = query(
        f"""SELECT (SELECT COUNT(*) FROM suppliers) AS supplier_count,
                  COALESCE(SUM(rm.package_cost + COALESCE(os.cost, 0)), 0) AS total_supplied_spend,
                  (SELECT COUNT(*) FROM raw_materials WHERE supplier_id IS NULL) AS unassigned_material_count
           FROM raw_materials rm
           LEFT JOIN {OIL_PURCHASES_SQL} os ON os.material_id = rm.material_id
           WHERE rm.supplier_id IS NOT NULL""",
        fetchone=True,
    )

    # Oil scent is priced and stocked per scent: the table shows one summary
    # row, and the scents are listed in their own section below it.
    scent_oils = []
    oil_material = resolve_materials(materials_list).get("oil")
    if oil_material:
        prepare_scent_oils(materials_list, load_formula_config())
        scent_oils = load_scent_oils()
        if scent_oils:
            # A pooled stock count is shared out the first time, so re-read it.
            materials_list = query(
                """SELECT rm.*, s.supplier_name
                   FROM raw_materials rm
                   LEFT JOIN suppliers s ON rm.supplier_id = s.supplier_id
                   ORDER BY rm.material_name""")

    return render_template(
        "admin/materials.html",
        materials=materials_list,
        scent_oils=scent_oils,
        oil_summary=oil_summary(scent_oils),
        oil_material_id=oil_material["material_id"] if oil_material else None,
        oil_unit=oil_material["unit"] if oil_material else "Milliliter",
        suppliers=suppliers_list,
        supplier_totals=supplier_totals,
        unit_choices=MATERIAL_UNITS,
    )


# JSON: price history of the materials for the trends chart.
@bp.route("/api/material-price-trends")
@admin_required
def material_price_trends():
    return jsonify({"materials": load_material_price_history()})


# POST: correct a material's own fields (never its stock).
@bp.route("/materials/edit", methods=["POST"])
@admin_required
def edit_material():
    material_id = request.form.get("material_id")

    # Check up front (like edit_product()): a stale id would match zero rows but flash success.
    existing = query(
        "SELECT unit FROM raw_materials WHERE material_id = %s", (material_id,), fetchone=True
    )
    if not existing:
        flash("That material no longer exists.", "error")
        return redirect(url_for("admin.materials"))

    material_name = request.form.get("material_name", "").strip()
    unit = request.form.get("unit")
    purchase_mode = request.form.get("purchase_mode", "Package")
    if purchase_mode not in ("Package", "Individual"):
        purchase_mode = "Package"
    receipt_number = request.form.get("receipt_number", "").strip() or None
    if receipt_number and len(receipt_number) > 60:
        flash("Receipt number must be under 60 characters.", "error")
        return redirect(url_for("admin.materials"))

    try:
        if not material_name or unit not in MATERIAL_UNITS:
            raise ValidationError(
                "Please fill in every field with a valid value.")
        if unit != existing["unit"]:
            raise ValidationError(
                "A material's unit cannot be changed after creation. Add a separate material with the correct unit.")
        package_qty = parse_positive_decimal(
            request.form.get("package_qty"), "Quantity")
        package_cost = parse_non_negative_decimal(
            request.form.get("package_cost"), "Cost")
        supplier_id = parse_optional_id(
            request.form.get("supplier_id"), "Supplier")
        raw_reorder = (request.form.get("reorder_level") or "").strip()
        reorder_level = (parse_non_negative_decimal(raw_reorder, "Low-stock alert level")
                         if raw_reorder else decimal.Decimal("0"))
    except ValidationError as err:
        flash(str(err), "error")
        return redirect(url_for("admin.materials"))

    if supplier_id is not None:
        supplier_exists = query(
            "SELECT 1 FROM suppliers WHERE supplier_id = %s", (supplier_id,), fetchone=True
        )
        if not supplier_exists:
            flash("Select a valid supplier.", "error")
            return redirect(url_for("admin.materials"))

    # cost_per_unit is a reference figure recomputed from the new package figures.
    cost_per_unit = package_cost / package_qty

    try:
        execute(
            """UPDATE raw_materials
               SET material_name = %s, purchase_mode = %s, package_qty = %s,
                   package_cost = %s, receipt_number = %s, cost_per_unit = %s, supplier_id = %s,
                   reorder_level = %s
               WHERE material_id = %s""",
            (material_name, purchase_mode, package_qty, package_cost,
             receipt_number, cost_per_unit, supplier_id, reorder_level, material_id),
        )
        notify_all(["materials"])
        log_action("edit_material", target=material_name,
                   details=f"{package_qty:g} {unit} for ₱{package_cost:,.2f} — ₱{cost_per_unit:,.4f}/{unit.lower()}"
                   + (f" — receipt {receipt_number}" if receipt_number else ""))
        flash_done(
            f"{material_name} updated at ₱{cost_per_unit:,.4f} per {unit.lower()}.", title="Material updated")
    except Exception as exc:
        current_app.logger.exception(
            "edit material failed for material_id=%s material_name=%s", material_id, material_name)
        if is_duplicate_error(exc):
            flash(f"'{material_name}' already exists in the materials list.", "error")
        else:
            flash("Couldn't save that material - check the name length and that the "
                  "quantity and cost aren't too large.", "error")
    return redirect(url_for("admin.materials"))


@bp.route("/materials/restock", methods=["POST"])
@admin_required
def restock_material():
    """Record buying more of a material: adds stock and re-weights cost_per_unit.

    Each restock is kept as a dated event for supplier history. edit_material() is a plain
    correction and never touches stock_qty.
    """
    material_id = request.form.get("material_id")

    try:
        qty = parse_positive_decimal(request.form.get("qty"), "Quantity")
        cost = parse_non_negative_decimal(request.form.get("cost"), "Cost")
        purchased_at = parse_past_date(request.form.get("purchased_at"), "Purchase date")
    except ValidationError as err:
        flash(str(err), "error")
        return redirect(url_for("admin.materials"))

    try:
        with transaction() as conn:
            cur = conn.cursor(dictionary=True)
            cur.execute(
                """SELECT material_id, material_name, unit, package_qty, package_cost, supplier_id
                   FROM raw_materials WHERE material_id = %s FOR UPDATE""",
                (material_id,),
            )
            existing = cur.fetchone()
            if not existing:
                raise TransactionAborted("That material no longer exists.")
            new_package_qty = existing["package_qty"] + qty
            new_package_cost = existing["package_cost"] + cost
            new_cost_per_unit = new_package_cost / new_package_qty
            cur.execute(
                """UPDATE raw_materials
                   SET package_qty = %s, package_cost = %s, cost_per_unit = %s,
                       stock_qty = stock_qty + %s
                   WHERE material_id = %s""",
                (new_package_qty, new_package_cost, new_cost_per_unit, qty, material_id),
            )
            supplier_name = None
            if existing["supplier_id"] is not None:
                cur.execute("SELECT supplier_name FROM suppliers WHERE supplier_id = %s",
                            (existing["supplier_id"],))
                supplier_row = cur.fetchone()
                supplier_name = supplier_row["supplier_name"] if supplier_row else None
            cur.execute(
                """INSERT INTO material_restock_events
                       (material_id, material_name_snapshot, unit_snapshot, qty, cost,
                        supplier_id, supplier_name_snapshot, purchased_at, created_by_user_id)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                (material_id, existing["material_name"], existing["unit"], qty, cost,
                 existing["supplier_id"], supplier_name, purchased_at, session.get("user_id")),
            )
            cur.close()
    except TransactionAborted as err:
        flash(str(err), "error")
        return redirect(url_for("admin.materials"))
    except Exception:
        current_app.logger.exception("restock failed for material_id=%s", material_id)
        flash("Couldn't record this restock — please try again.", "error")
        return redirect(url_for("admin.materials"))
    notify_all(["materials"])
    log_action("restock_material", target=existing["material_name"],
               details=f"+{qty:g} for ₱{cost:,.2f} — now ₱{new_cost_per_unit:,.4f}/unit avg")
    flash_done(
        f"{existing['material_name']} restocked — +{qty:g} in stock.", title="Material restocked")
    return redirect(url_for("admin.materials"))


# ------------------------------------------------------------- scent oils
D = decimal.Decimal
SCENT_OILS_URL = "admin.materials"


# Load one scent's oil row, or None if it does not exist.
def _scent_oil_or_none(code):
    return query("SELECT base_code, scent_name, cost_per_unit, stock_qty FROM scent_oils WHERE base_code = %s",
                 (code,), fetchone=True)


@bp.route("/materials/scent-oils/edit", methods=["POST"])
@admin_required
def edit_scent_oil():
    """Correct one scent's oil price and stock (a count or a fix, not a purchase)."""
    code = request.form.get("base_code", "")
    row = _scent_oil_or_none(code)
    if not row:
        flash("That scent no longer exists.", "error")
        return redirect(url_for(SCENT_OILS_URL))
    try:
        price = parse_non_negative_decimal(request.form.get("cost_per_unit"), "Price")
        stock = parse_non_negative_decimal(request.form.get("stock_qty"), "Stock")
    except ValidationError as err:
        flash(str(err), "error")
        return redirect(url_for(SCENT_OILS_URL))
    execute("UPDATE scent_oils SET cost_per_unit = %s, stock_qty = %s WHERE base_code = %s",
            (price, stock, code))
    notify_all(["materials"])
    log_action("edit_scent_oil", target=row["scent_name"],
               details=f"₱{price:,.4f}/unit, {stock:g} in stock (was ₱{row['cost_per_unit']:,.4f}, {row['stock_qty']:g})")
    flash_done(f"{row['scent_name']} oil updated.", title="Oil updated")
    return redirect(url_for(SCENT_OILS_URL))


@bp.route("/materials/scent-oils/restock", methods=["POST"])
@admin_required
def restock_scent_oil():
    """Record buying more oil for one scent: adds stock and averages the price
    with what is on hand."""
    code = request.form.get("base_code", "")
    try:
        qty = parse_positive_decimal(request.form.get("qty"), "Quantity")
        cost = parse_non_negative_decimal(request.form.get("cost"), "Cost")
        purchased_at = parse_past_date(request.form.get("purchased_at"), "Purchase date")
    except ValidationError as err:
        flash(str(err), "error")
        return redirect(url_for(SCENT_OILS_URL))
    try:
        with transaction() as conn:
            cur = conn.cursor(dictionary=True)
            cur.execute("SELECT scent_name, cost_per_unit, stock_qty FROM scent_oils "
                        "WHERE base_code = %s FOR UPDATE", (code,))
            row = cur.fetchone()
            if not row:
                raise TransactionAborted("That scent no longer exists.")
            new_stock = row["stock_qty"] + qty
            new_price = ((row["stock_qty"] * row["cost_per_unit"] + cost) / new_stock).quantize(D("0.000001"))
            cur.execute("UPDATE scent_oils SET cost_per_unit = %s, stock_qty = %s WHERE base_code = %s",
                        (new_price, new_stock, code))
            cur.execute(
                """INSERT INTO scent_oil_restocks (base_code, qty, cost, purchased_at, created_by_user_id)
                   VALUES (%s, %s, %s, %s, %s)""",
                (code, qty, cost, purchased_at, session.get("user_id")))
            cur.close()
    except TransactionAborted as err:
        flash(str(err), "error")
        return redirect(url_for(SCENT_OILS_URL))
    except Exception:
        current_app.logger.exception("scent oil restock failed for %s", code)
        flash("Couldn't record this restock. Please try again.", "error")
        return redirect(url_for(SCENT_OILS_URL))
    notify_all(["materials"])
    log_action("restock_scent_oil", target=row["scent_name"],
               details=f"+{qty:g} for ₱{cost:,.2f} — now ₱{new_price:,.4f}/unit avg")
    flash_done(f"{row['scent_name']} oil restocked, +{qty:g} in stock.", title="Oil restocked")
    return redirect(url_for(SCENT_OILS_URL))


# Download the CSV template for importing scent oil prices and stock.
@bp.route("/materials/scent-oils/template.csv")
@admin_required
def scent_oil_template():
    csv_text = scent_oil_template_csv(load_scent_oils())
    return Response(csv_text, mimetype="text/csv",
                    headers={"Content-Disposition": "attachment; filename=scent_oils.csv"})


@bp.route("/materials/scent-oils/import", methods=["POST"])
@admin_required
def import_scent_oils():
    """Set many scents' price and/or stock from the CSV template. All rows are
    checked first; nothing is changed if any row is bad. A blank cell keeps
    that value as it is."""
    upload = request.files.get("file")
    if not upload or not upload.filename:
        flash("Choose the CSV file to import.", "error")
        return redirect(url_for(SCENT_OILS_URL))
    raw = upload.read(1_000_001)
    if len(raw) > 1_000_000:
        flash("That file is too large.", "error")
        return redirect(url_for(SCENT_OILS_URL))
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        flash("The file must be a UTF-8 CSV (save as CSV from Excel).", "error")
        return redirect(url_for(SCENT_OILS_URL))
    known = {r["base_code"] for r in load_scent_oils()}
    try:
        rows = parse_scent_oil_csv(text, known)
    except ValidationError as err:
        flash(str(err), "error")
        return redirect(url_for(SCENT_OILS_URL))
    stock_changes = []
    try:
        with transaction() as conn:
            cur = conn.cursor()
            for code, price, stock in rows:
                # Lock the row; write stock only if it differs, so a price-only upload
                # cannot restore oil production already used.
                cur.execute("SELECT stock_qty FROM scent_oils WHERE base_code = %s FOR UPDATE", (code,))
                current = cur.fetchone()
                if price is not None:
                    cur.execute("UPDATE scent_oils SET cost_per_unit = %s WHERE base_code = %s", (price, code))
                if stock is not None and current and current[0] != stock:
                    cur.execute("UPDATE scent_oils SET stock_qty = %s WHERE base_code = %s", (stock, code))
                    stock_changes.append(f"{code}: {current[0]:g}->{stock:g}")
            cur.close()
    except Exception:
        current_app.logger.exception("scent oil import failed")
        flash("Couldn't import that file - nothing was changed.", "error")
        return redirect(url_for(SCENT_OILS_URL))
    notify_all(["materials"])
    log_action("import_scent_oils", target="Scent oils",
               details=f"{len(rows)} scents; stock set: {'; '.join(stock_changes)[:400] or 'none'}")
    flash_done(f"Updated the oil for {len(rows)} scent{'s' if len(rows) != 1 else ''}.", title="Oils updated")
    return redirect(url_for(SCENT_OILS_URL))


# ---------------------------------------------------------------- suppliers
# Suppliers live on the Materials page; both routes redirect back to admin.materials.
@bp.route("/materials/suppliers/add", methods=["POST"])
@admin_required
def add_supplier():
    supplier_name = request.form.get("supplier_name", "").strip()
    contact_person = request.form.get("contact_person", "").strip() or None
    phone = request.form.get("phone", "").strip() or None
    email = request.form.get("email", "").strip() or None
    address = request.form.get("address", "").strip() or None
    notes = request.form.get("notes", "").strip() or None

    if not supplier_name:
        flash("Supplier name is required.", "error")
        return redirect(url_for("admin.materials"))
    if len(supplier_name) > 100:
        flash("Supplier name is too long (max 100 characters).", "error")
        return redirect(url_for("admin.materials"))

    try:
        # Optional onboarding date; blank means today.
        added_on = parse_past_date(
            request.form.get("added_on"), "Date added")
    except ValidationError as err:
        flash(str(err), "error")
        return redirect(url_for("admin.materials"))

    try:
        execute(
            """INSERT INTO suppliers (supplier_name, contact_person, phone, email, address, notes, created_at)
               VALUES (%s, %s, %s, %s, %s, %s, %s)""",
            (supplier_name, contact_person, phone, email, address, notes, added_on),
        )
        notify_all(["materials"])
        log_action("add_supplier", target=supplier_name,
                   details=contact_person or None)
        flash_done(f"Supplier '{supplier_name}' added.", title="Supplier added")
    except Exception as err:
        current_app.logger.exception(
            "add supplier failed for supplier_name=%s", supplier_name)
        flash(f"'{supplier_name}' already exists in the suppliers list." if is_duplicate_error(err)
              else "Couldn't save the supplier. Check how long each field is and try again.", "error")
    return redirect(url_for("admin.materials"))


# POST: edit a supplier.
@bp.route("/materials/suppliers/edit", methods=["POST"])
@admin_required
def edit_supplier():
    supplier_id = request.form.get("supplier_id")

    # Existence check, like edit_material(): a stale id would flash success on zero rows.
    existing = query(
        "SELECT 1 FROM suppliers WHERE supplier_id = %s", (supplier_id,), fetchone=True
    )
    if not existing:
        flash("That supplier no longer exists.", "error")
        return redirect(url_for("admin.materials"))

    supplier_name = request.form.get("supplier_name", "").strip()
    contact_person = request.form.get("contact_person", "").strip() or None
    phone = request.form.get("phone", "").strip() or None
    email = request.form.get("email", "").strip() or None
    address = request.form.get("address", "").strip() or None
    notes = request.form.get("notes", "").strip() or None

    if not supplier_name:
        flash("Supplier name is required.", "error")
        return redirect(url_for("admin.materials"))
    if len(supplier_name) > 100:
        flash("Supplier name is too long (max 100 characters).", "error")
        return redirect(url_for("admin.materials"))

    try:
        execute(
            """UPDATE suppliers
               SET supplier_name = %s, contact_person = %s, phone = %s, email = %s, address = %s, notes = %s
               WHERE supplier_id = %s""",
            (supplier_name, contact_person, phone,
             email, address, notes, supplier_id),
        )
        notify_all(["materials"])
        log_action("edit_supplier", target=supplier_name,
                   details=contact_person or None)
        flash_done(f"Supplier '{supplier_name}' updated.", title="Supplier updated")
    except Exception as err:
        current_app.logger.exception(
            "edit supplier failed for supplier_id=%s supplier_name=%s", supplier_id, supplier_name)
        flash(f"'{supplier_name}' already exists in the suppliers list." if is_duplicate_error(err)
              else "Couldn't save the supplier. Check how long each field is and try again.", "error")
    return redirect(url_for("admin.materials"))


@bp.route("/suppliers")
@admin_required
def suppliers():
    """Old Suppliers tab: redirects to the Materials page for old bookmarks."""
    return redirect(url_for("admin.materials"))


# ---------------------------------------------------------------- capital
# /capital is removed: Total Capital is derived (see dashboard()); manage spend on Materials.
