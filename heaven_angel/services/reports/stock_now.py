"""Stock on hand now, attached to the Weekly, Monthly and Yearly summaries: bottles per
location, mixed batches, mL held by branches, scent oils and materials."""
from heaven_angel.db import query
from heaven_angel.services.reports.constants import sku_order
from heaven_angel.services.reports.totals import compute_totals
from heaven_angel.utils import business_now, place_name

SUMMARY_TYPES = ("weekly_summary", "monthly_summary", "yearly_summary")
# A printed page holds only so many location columns; more locations continue in a table below.
LOCATIONS_PER_TABLE = 6


def _bottles():
    """One line per bottled product, one column per location (every row, zero stock included)."""
    branches = query("SELECT branch_id, branch_name FROM branches ORDER BY is_hq DESC, branch_name")
    items = {}
    for r in query(f"""SELECT p.sku, p.item_name, p.unit, p.price, bi.branch_id, bi.stock_qty
                       FROM products p LEFT JOIN branch_inventory bi ON bi.sku = p.sku
                       WHERE p.unit <> 'BULK' ORDER BY {sku_order('p.sku')}"""):
        row = items.get(r["sku"])
        if row is None:
            row = items[r["sku"]] = {"sku": r["sku"], "item_name": r["item_name"], "unit": r["unit"], "total": 0, "value": 0.0,
                                     **{f"b{b['branch_id']}": 0 for b in branches}}
        if r["branch_id"] is not None:
            row[f"b{r['branch_id']}"] = int(r["stock_qty"])
            row["total"] += int(r["stock_qty"])
            row["value"] += int(r["stock_qty"]) * float(r["price"])
    columns = ([("sku", "SKU", "str"), ("item_name", "Perfume", "str"), ("unit", "Size", "str")]
               + [(f"b{b['branch_id']}", place_name(b["branch_name"]), "int") for b in branches]
               + [("total", "Total", "int")])
    return "Perfume bottles", columns, list(items.values())


def _batches():
    """Mixed batches that still hold liquid in the warehouse."""
    rows = query(f"""SELECT base_code, scent_name, DATE(created_at) AS mixed_on, GREATEST(total_volume_ml + moved_ml, remaining_ml, 0) AS size_ml, remaining_ml,
                            remaining_ml * cost_per_ml AS value
                     FROM bulk_batches WHERE remaining_ml > 0 ORDER BY {sku_order('base_code')}, created_at""")
    for r in rows:
        r["base_code"] = r["base_code"] or "—"
        r["mixed_on"] = f"{r['mixed_on']:%b} {r['mixed_on'].day}, {r['mixed_on'].year}"
        for key in ("size_ml", "remaining_ml", "value"):
            r[key] = float(r[key])
    columns = [("base_code", "Code", "str"), ("scent_name", "Scent", "str"), ("mixed_on", "Mixed", "str"),
               ("size_ml", "Size (mL)", "num"), ("remaining_ml", "Remaining (mL)", "num"),
               ("value", "Value left", "money")]
    return "Mixed batches", columns, rows


def _branch_ml():
    """mL that branches hold."""
    rows = query(f"""SELECT b.branch_name, bb.base_code, bb.scent_name, s.ml, s.ml * bb.cost_per_ml AS value
                    FROM branch_bulk_stock s JOIN branches b ON b.branch_id = s.branch_id
                    JOIN bulk_batches bb ON bb.batch_id = s.batch_id
                    WHERE s.ml > 0 ORDER BY b.branch_name, {sku_order('bb.base_code')}""")
    for r in rows:
        r["branch_name"], r["ml"], r["value"] = place_name(r["branch_name"]), float(r["ml"]), float(r["value"])
        r["base_code"] = r["base_code"] or "—"
    columns = [("branch_name", "Branch", "str"), ("base_code", "Code", "str"), ("scent_name", "Scent", "str"),
               ("ml", "mL held", "num"), ("value", "Value", "money")]
    return "Bulk held by branches", columns, rows


def _oils():
    """Oil on hand for every scent."""
    rows = query(f"""SELECT base_code, scent_name, stock_qty, cost_per_unit, stock_qty * cost_per_unit AS value
                     FROM scent_oils ORDER BY {sku_order('base_code')}""")
    for r in rows:
        for key in ("stock_qty", "cost_per_unit", "value"):
            r[key] = float(r[key])
    columns = [("base_code", "Code", "str"), ("scent_name", "Scent", "str"), ("stock_qty", "On hand (mL)", "num"),
               ("cost_per_unit", "Price / mL", "price"), ("value", "Value", "money")]
    return "Scent oils", columns, rows


def _materials(has_scent_oils):
    """Every material. The pooled oil row is left out once oil is stocked per scent."""
    from heaven_angel.routes.admin.batch_formulas import resolve_materials

    materials = query("SELECT * FROM raw_materials ORDER BY material_name")
    oil = resolve_materials(materials).get("oil") if has_scent_oils else None
    rows = [{"material_name": m["material_name"], "unit": m["unit"], "stock_on_hand": float(m["stock_qty"]),
             "cost_per_unit": float(m["cost_per_unit"]),
             "value": float(m["stock_qty"]) * float(m["cost_per_unit"])}
            for m in materials if not oil or m["material_id"] != oil["material_id"]]
    columns = [("material_name", "Material", "str"), ("unit", "Unit", "str"), ("stock_on_hand", "On hand", "num"),
               ("cost_per_unit", "Cost / unit", "price"), ("value", "Value", "money")]
    return "Materials", columns, rows


def _figures(bottles, batches, branch_ml, oils, materials):
    """The stock totals printed on a summary's first page, from the same rows as the lists."""
    def line(figure, rows, amount="value", count=None):
        return {"figure": figure, "count": None if count is None else round(sum(r[count] for r in rows)),
                "amount": sum(r[amount] for r in rows)}

    at_cost = [line("Raw materials in inventory", materials[2]),
               line("Scent oils (mL)", oils[2], count="stock_qty"),
               line("Mixed batches (mL)", batches[2], count="remaining_ml")]
    if branch_ml[2]:
        at_cost.append(line("Bulk held by branches (mL)", branch_ml[2], count="ml"))
    total = {"figure": "Total materials, oils and bulk, at cost", "count": None,
             "amount": sum(f["amount"] for f in at_cost)}
    perfume = [line("Perfume bottles, at selling price", bottles[2], count="total")]
    # one line per location (the list's location columns)
    perfume += [{"figure": f"{label} bottles", "count": sum(r[key] for r in bottles[2]), "amount": None}
                for key, label, _ in bottles[1][3:-1]]
    return at_cost + [total] + perfume


def _fit_to_page(title, columns, rows):
    """The bottle list cut into tables of a few locations each. The Total (all locations) is on the first."""
    fixed, locations, total = columns[:3], columns[3:-1], columns[-1]
    tables = []
    for start in range(0, max(len(locations), 1), LOCATIONS_PER_TABLE):
        part = fixed + locations[start:start + LOCATIONS_PER_TABLE] + ([] if start else [total])
        tables.append((f"Bottles, locations {start // LOCATIONS_PER_TABLE + 1}" if start else title, part, rows))
    return tables


def stock_sections(actor_label=""):
    """(one report dict per stock list, the first-page totals), for the PDF and Excel writers.
    Empty lists are left out."""
    now = business_now()
    oils = _oils()
    lists = (_bottles(), _batches(), _branch_ml(), oils, _materials(bool(oils[2])))
    sections = []
    for title, columns, rows in _fit_to_page(*lists[0]) + list(lists[1:]):
        if not rows:
            continue
        sections.append({
            "report_type": "stock_now", "title": title, "actor_label": actor_label, "generated_at": now,
            "subtitle": f"On hand as of {now.strftime('%b')} {now.day}, {now.year} "
                        f"{now.strftime('%I:%M %p').lstrip('0')}",
            "columns": columns, "rows": rows, "row_count": len(rows), "truncated": False,
            "totals": compute_totals(columns, rows),
            # the two bulk lists stay together, and so does a continued bottle list
            "new_page": title != "Bulk held by branches" and not title.startswith("Bottles, locations"),
        })
    return sections, _figures(*lists)
