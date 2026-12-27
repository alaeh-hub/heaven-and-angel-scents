from flask import current_app

from heaven_angel.utils import place_name


from heaven_angel.routes.ai_tools.insights import find_report, get_inventory_log, get_material_price_history, get_voided_sales
from heaven_angel.routes.ai_tools.catalog import get_bulk_batches, get_formulas, get_packages, get_partner_inquiries, get_production_costs, get_raw_materials, get_scent_oils, get_suppliers
from heaven_angel.routes.ai_tools.sales import get_branch_performance, get_credit_purchases, get_customers, get_financials, get_recent_sales, get_sales_summary
from heaven_angel.routes.ai_tools.stock import check_stock, get_discrepancies, get_low_stock, get_pending_deliveries, propose_stock_request


_TOOL_IMPL = {
    "check_stock": check_stock,
    "get_low_stock": get_low_stock,
    "get_pending_deliveries": get_pending_deliveries,
    "get_sales_summary": get_sales_summary,
    "get_credit_purchases": get_credit_purchases,
    "get_customers": get_customers,
    "get_recent_sales": get_recent_sales,
    "get_discrepancies": get_discrepancies,
    "get_branch_performance": get_branch_performance,
    "get_financials": get_financials,
    "get_raw_materials": get_raw_materials,
    "get_scent_oils": get_scent_oils,
    "get_suppliers": get_suppliers,
    "get_formulas": get_formulas,
    "get_bulk_batches": get_bulk_batches,
    "get_production_costs": get_production_costs,
    "get_packages": get_packages,
    "get_partner_inquiries": get_partner_inquiries,
    "get_material_price_history": get_material_price_history,
    "get_voided_sales": get_voided_sales,
    "get_inventory_log": get_inventory_log,
    "find_report": find_report,
    "propose_stock_request": propose_stock_request,
}


# HQ-side data a Branch session must never see. Enforced in dispatch(),
# not only by leaving these out of a Branch session's declarations.
_ADMIN_ONLY = {
    "get_raw_materials", "get_scent_oils", "get_suppliers", "get_formulas", "get_bulk_batches",
    "get_production_costs", "get_packages", "get_partner_inquiries",
    "get_branch_performance", "get_financials", "get_material_price_history",
}


def _shown_names(value):
    """Give every place in a tool result the name people see on the pages."""
    if isinstance(value, dict):
        return {k: _shown_names(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_shown_names(v) for v in value]
    return place_name(value)


def dispatch(name, args, ctx):
    """Run a tool by name. Never raises — always returns a JSON-safe dict,
    since this result goes straight back to the model as a functionResponse."""
    fn = _TOOL_IMPL.get(name)
    if fn is None:
        return {"error": f"Unknown tool '{name}'."}
    if name in _ADMIN_ONLY and ctx.get("role") != "Admin":
        return {"error": "That information is only available to HQ admins."}
    try:
        return _shown_names(fn(args or {}, ctx))
    except Exception:
        current_app.logger.exception("AI tool '%s' failed", name)
        return {"error": "That lookup failed unexpectedly."}
