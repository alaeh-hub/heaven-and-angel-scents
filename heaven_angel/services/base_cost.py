"""The reference figures shown beside Base Cost of Goods: averages from the batches that still hold
liquid. The page and the Material Costing report both read them here."""
import decimal

from heaven_angel.db import query

D = decimal.Decimal


def _average(values, places):
    return (sum(values, D("0")) / len(values)).quantize(D(places)) if values else None


def _bottle_extras(config):
    """What a filled bottle costs on top of its liquid, at today's prices: packaging, chemist and labor."""
    from heaven_angel.routes.admin.batch_formulas import PACKAGING_ROLES, resolve_materials

    resolved = resolve_materials(query("SELECT * FROM raw_materials"))
    packaging = sum((config["packaging"].get(role, D("0")) * resolved[role]["cost_per_unit"]
                     for role in PACKAGING_ROLES if role in resolved), D("0"))
    return packaging + config["chemist_per_bottle"] + config["labor_per_bottle"]


def _liquid_cost_per_perfume(config):
    """One liquid cost per mL for every perfume sold in the formulas' bottle size: the average of its
    batches that still hold liquid, or its latest batch once they are used up. A perfume never mixed
    has no figure."""
    from heaven_angel.routes.admin.batch_formulas import load_scent_choices

    active, latest = {}, {}
    for b in query("SELECT base_code, cost_per_ml, remaining_ml FROM bulk_batches ORDER BY created_at, batch_id"):
        latest[b["base_code"]] = b["cost_per_ml"]
        if b["remaining_ml"] > 0:
            active.setdefault(b["base_code"], []).append(b["cost_per_ml"])
    costs = []
    for choice in load_scent_choices(config):
        code = choice["code"]
        if code in active:
            costs.append(sum(active[code], D("0")) / len(active[code]))
        elif code in latest:
            costs.append(latest[code])
    return costs


def bottle_averages():
    """The formulas' bottle size averaged over every perfume, or None.

    Each perfume counts once: its liquid cost per mL, filled into one bottle. A new bottle adds packaging,
    chemist and labor at today's prices, so opening stock (recorded as liquid only) compares fairly."""
    from heaven_angel.routes.admin.batch_formulas import load_formula_config

    config = load_formula_config()
    if not config["bottle_ml"]:
        return None
    per_ml = _liquid_cost_per_perfume(config)
    if not per_ml:
        return None
    ml = D(config["bottle_ml"])
    liquid = sum(per_ml, D("0")) / len(per_ml) * ml
    full = liquid + _bottle_extras(config)
    return {"unit": config["bottle_unit"], "new": full.quantize(D("0.01")), "refill": liquid.quantize(D("0.01")),
            "per_ml": (full / ml).quantize(D("0.0001")), "perfumes": len(per_ml)}


def reference_rate_per_ml():
    """(average full cost per mL over the perfumes or None, how many perfumes)."""
    averages = bottle_averages()
    return (averages["per_ml"], averages["perfumes"]) if averages else (None, 0)


def reference_costs_by_unit():
    """{size: (average cost per new bottle, average per refill bottle, batches)}. The formulas' bottle size
    averages every perfume (bottle_averages); other sizes only the active batches that targeted them."""
    batches = query("""SELECT batch_id, target_unit, target_bottle_qty, total_cost FROM bulk_batches
                       WHERE remaining_ml > 0 AND target_unit IS NOT NULL AND target_bottle_qty > 0""")
    by_unit = _targeted(batches)
    averages = bottle_averages()
    if averages:
        by_unit[averages["unit"]] = (averages["new"], averages["refill"], averages["perfumes"])
    return by_unit


def _targeted(batches):
    if not batches:
        return {}
    placeholders = ",".join(["%s"] * len(batches))
    liquid = {r["batch_id"]: r["subtotal"] for r in query(
        f"""SELECT batch_id, SUM(line_cost) AS subtotal FROM bulk_batch_materials
            WHERE is_packaging = FALSE AND batch_id IN ({placeholders}) GROUP BY batch_id""",
        tuple(b["batch_id"] for b in batches))}
    by_unit = {}
    for b in batches:
        new = (b["total_cost"] / b["target_bottle_qty"]).quantize(D("0.01"))
        refill = (liquid.get(b["batch_id"], D("0")) / b["target_bottle_qty"]).quantize(D("0.01"))
        by_unit.setdefault(b["target_unit"], []).append((new, refill))
    return {unit: (_average([r[0] for r in refs], "0.01"), _average([r[1] for r in refs], "0.01"), len(refs))
            for unit, refs in by_unit.items()}
