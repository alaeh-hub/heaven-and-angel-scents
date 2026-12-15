"""Sales-history filters shared by the HQ and branch pages (see list_filters.py)."""
from heaven_angel.services.list_filters import date_sql, like_sql
from heaven_angel.utils import PAYMENT_METHODS, SALE_TYPES

SALE_FILTER_CHOICES = {"pay": PAYMENT_METHODS, "type": SALE_TYPES}


def sale_filter_choices():
    """The dropdowns the filter bar shows: (field, label, values)."""
    return [("pay", "Payment", list(PAYMENT_METHODS)), ("type", "Type", list(SALE_TYPES))]


def apply_sale_filters(sql, params, f):
    """Append the active filters to a query over `sales s` / `sale_catalog p`. Returns (sql, params)."""
    params = list(params)
    extra, extra_params = date_sql("s.sold_at", f)
    sql += extra
    params += extra_params
    if f["pay"]:
        sql += " AND s.payment_method = %s"
        params.append(f["pay"])
    if f["type"]:
        sql += " AND s.sale_type = %s"
        params.append(f["type"])
    extra, extra_params = like_sql(
        ["p.item_name", "s.sku", "s.customer_name", "s.buyer_name"], f)
    sql += extra
    params += extra_params
    return sql, params
