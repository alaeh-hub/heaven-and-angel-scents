"""Inventory-log filters shared by the HQ and branch pages (see list_filters.py)."""
from heaven_angel.services.list_filters import date_sql, like_sql

# The `movement_type` values stock_movement_logs can hold, minus delivery-only ones the
# log pages leave out anyway.
MOVEMENT_TYPES = ("PRODUCTION", "SALE", "REFILL", "FREEBIE", "ADJUSTMENT", "DAMAGE",
                  "PACKAGE_ORDER", "PACKAGE_RETURN", "SALE_VOID")


def apply_movement_filters(sql, params, f):
    """Append the active filters to a query over `stock_movement_logs sml` / `products p`."""
    params = list(params)
    extra, extra_params = date_sql("sml.created_at", f)
    sql += extra
    params += extra_params
    if f["move"]:
        sql += " AND sml.movement_type = %s"
        params.append(f["move"])
    extra, extra_params = like_sql(["p.item_name", "sml.sku", "sml.notes"], f)
    sql += extra
    params += extra_params
    return sql, params
