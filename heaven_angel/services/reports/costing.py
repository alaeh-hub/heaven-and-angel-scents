"""Material Costing (admin): what the system charges beside the averages from the batches, what each
formula needs and costs, the cost per bottle for every scent and every material's price."""
from heaven_angel.db import query
from heaven_angel.services.base_cost import reference_costs_by_unit, reference_rate_per_ml
from heaven_angel.services.reports.constants import sku_order
from heaven_angel.utils import FORMULA_UNITS, business_now


def _compared(system, average):
    """How the average sits against what the system charges, in words."""
    if average is None:
        return "No batch to compare"
    gap = round(float(average) - float(system), 4)
    if not gap:
        return "Same"
    text = f"{abs(gap):,.4f}".rstrip("0").rstrip(".")
    return f"₱{text} {'higher' if gap > 0 else 'lower'}"


def report_material_costing(filters, branch_scope):
    """Set in the system beside the averages from the active batches."""
    from heaven_angel.routes.admin.batch_formulas import load_formula_config

    bottle_unit = load_formula_config()["bottle_unit"]
    by_unit = reference_costs_by_unit()
    system = {r["unit"]: r["base_cost_per_unit"]
              for r in query("SELECT unit, base_cost_per_unit FROM unit_cogs_settings")}
    rows = []
    for unit in FORMULA_UNITS:
        new, refill, count = by_unit.get(unit, (None, None, 0))
        charged = system.get(unit, 0)
        rows.append({"item": f"{unit} bottle, cost of goods", "system": float(charged),
                     "average": None if new is None else float(new),
                     "refill": None if refill is None else float(refill),
                     "compared": _compared(charged, new),
                     "batches": f"{count} {'perfumes' if unit == bottle_unit else 'batches'}"})
    rate = query("SELECT rate_per_ml FROM bulk_rate_settings WHERE id = 1", fetchone=True)["rate_per_ml"]
    average, count = reference_rate_per_ml()
    rows.append({"item": "Bulk and refill, rate per mL", "system": float(rate),
                 "average": None if average is None else float(average), "refill": None,
                 "compared": _compared(rate, average), "batches": f"{count} perfumes"})
    columns = [("item", "What", "str"), ("system", "Set in the system", "price"),
               ("average", "Average from batches", "price"), ("refill", "Average refill, liquid only", "price"),
               ("compared", "Average is", "str"), ("batches", "Averaged over", "str")]
    return columns, rows, False, "Full cost averaged over every perfume, packaging at today's prices"


def _qty(value):
    return f"{float(value):,.3f}".rstrip("0").rstrip(".")


def _section(title, columns, rows, actor_label, note="", totals=None, new_page=True):
    return {"report_type": "costing", "title": title, "subtitle": note or "As of now", "note": note,
            "actor_label": actor_label, "generated_at": business_now(), "columns": columns, "rows": rows,
            "row_count": len(rows), "truncated": False, "totals": totals, "new_page": new_page}


def _formula_table(name, costs, actor_label, new_page):
    """One formula: each material with what every batch size needs of it and what that costs."""
    sizes = list(costs)
    rows = {}
    for size, calc in costs.items():
        used = ([(ln["label"], ln["material_name"], ln["qty_unit"], ln["rate"], ln["qty"], ln["line_cost"])
                 for ln in calc["lines"]]
                + [(p["name"], p["name"], p["unit"], p["rate"], p["qty"], p["line_cost"])
                   for p in calc["packaging"]]
                + [(x["name"], x["name"], "Bottle", x["rate"], x["qty"], x["line_cost"])
                   for x in calc["extras"]])
        for label, _material, unit, rate, qty, cost in used:
            row = rows.setdefault(label, {"material": label, "unit": unit, "cost_per_unit": float(rate)})
            row[f"need{size}"], row[f"cost{size}"] = _qty(qty), float(cost)
    columns = [("material", "Material", "str"), ("unit", "Unit", "str"), ("cost_per_unit", "Cost / unit", "price")]
    for size in sizes:
        columns += [(f"need{size}", f"{size} mL oil: need", "str"), (f"cost{size}", "Cost", "money")]
    totals = {f"cost{size}": float(calc["total_cost"]) for size, calc in costs.items()}
    return _section(f"Formula {name}", columns, list(rows.values()), actor_label,
                    note="What one batch of each size needs and costs.", totals=totals, new_page=new_page)


def costing_sections(actor_label=""):
    """The pages that follow the comparison: formulas, bottle costs, scents and materials."""
    from heaven_angel.routes.admin.batch_formulas import (
        ROLES, compute_formula, load_formula_config, load_scent_choices, resolve_materials)

    config = load_formula_config()
    materials = query("SELECT * FROM raw_materials ORDER BY material_name")
    resolved = resolve_materials(materials)
    catalog = {}
    if config["bottle_unit"] and all(role in resolved for role in ROLES):
        catalog = {name: {size: compute_formula(name, size, resolved, config) for size in spec["sizes"]}
                   for name, spec in config["formulas"].items() if spec["sizes"]}
    sections = []

    per_bottle = [{"formula": name, "size": f"{size} mL", "made": _qty(c["total_ml"]), "bottles": str(c["bottles"]),
                   "total": float(c["total_cost"]),
                   "new": None if c["cost_per_new_bottle"] is None else float(c["cost_per_new_bottle"]),
                   "refill": None if c["cost_per_refill_bottle"] is None else float(c["cost_per_refill_bottle"])}
                  for name, costs in catalog.items() for size, c in costs.items()]
    if per_bottle:
        sections.append(_section(
            "Cost per bottle by formula",
            [("formula", "Formula", "str"), ("size", "Oil in batch", "str"), ("made", "Liquid made (mL)", "str"),
             ("bottles", "Bottles", "str"), ("total", "Batch cost", "money"), ("new", "Per new bottle", "money"),
             ("refill", "Per refill bottle", "money")],
            per_bottle, actor_label, note=f"Bottles of {config['bottle_unit']}, at the Oil Scent material price.",
            new_page=False))
        mixes = [{"formula": name, "size": f"{size} mL", "mix": _qty(c["mix_ml"]), "alcohol": _qty(c["alcohol_ml"]),
                  "water": _qty(c["water_ml"]), "batches": str(c["mix_batches"]),
                  "prepared": _qty(c["mix_prepared_ml"]), "leftover": _qty(c["mix_leftover_ml"])}
                 for name, costs in catalog.items() for size, c in costs.items()]
        alcohol, water = config["alcohol_parts"], config["water_parts"]
        sections.append(_section(
            "How the alcohol is mixed",
            [("formula", "Formula", "str"), ("size", "Oil in batch", "str"), ("mix", "Mix needed (mL)", "str"),
             ("alcohol", "Alcohol (mL)", "str"), ("water", "Distilled water (mL)", "str"),
             ("batches", "Mixes to prepare", "str"), ("prepared", "Mix prepared (mL)", "str"),
             ("leftover", "Mix left over (mL)", "str")],
            mixes, actor_label,
            note=f"One mix is {_qty(alcohol)} mL alcohol and {_qty(water)} mL distilled water, "
                 f"{_qty(alcohol + water)} mL in all. Only the mix used is costed."))
        for i, (name, costs) in enumerate(catalog.items()):
            sections.append(_formula_table(name, costs, actor_label, new_page=i == 0))

        oils = {r["base_code"]: r["cost_per_unit"] for r in query(
            f"SELECT base_code, cost_per_unit FROM scent_oils ORDER BY {sku_order('base_code')}")}
        scents = []
        for choice in load_scent_choices(config):
            name = choice["formula"]
            if name not in catalog:
                continue
            size = max(catalog[name])
            price = oils.get(choice["code"], resolved["oil"]["cost_per_unit"])
            calc = compute_formula(name, size, {**resolved, "oil": {**resolved["oil"], "cost_per_unit": price}},
                                   config)
            if calc["bottles"]:
                scents.append({"code": choice["code"], "scent": choice["name"], "formula": name,
                               "batch": f"{size} mL", "cost_per_unit": float(price),
                               "new": float(calc["cost_per_new_bottle"]),
                               "refill": float(calc["cost_per_refill_bottle"])})
        if scents:
            sections.append(_section(
                "Cost per bottle by scent",
                [("code", "Code", "str"), ("scent", "Scent", "str"), ("formula", "Formula", "str"),
                 ("batch", "Oil in batch", "str"), ("cost_per_unit", "Oil price / mL", "price"),
                 ("new", "Per new bottle", "money"), ("refill", "Per refill bottle", "money")],
                scents, actor_label, note="Each scent with its own oil price and formula."))

    used_as = {m["material_id"]: ROLES[role][0] for role, m in resolved.items()}
    prices = [{"material": m["material_name"], "unit": m["unit"], "cost_per_unit": float(m["cost_per_unit"]),
               "used_as": used_as.get(m["material_id"], "Not in the formulas")} for m in materials]
    if prices:
        sections.append(_section(
            "Material prices",
            [("material", "Material", "str"), ("unit", "Unit", "str"), ("cost_per_unit", "Cost / unit", "price"),
             ("used_as", "Used in formulas as", "str")], prices, actor_label))
    return sections
