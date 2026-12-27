"""Record search behind the sidebar "Jump to…" box (Ctrl K).

The box filters menu pages in the browser; this endpoint adds the records
(products, customers, receipt numbers) so staff can jump straight to one.
Scope follows the role: Admin sees everything, Branch only its own branch.
"""
import re

from flask import Blueprint, jsonify, request, session, url_for

from heaven_angel.db import query
from heaven_angel.decorators import login_required
from heaven_angel.extensions import limiter
from heaven_angel.utils import place_name

bp = Blueprint("quick_search", __name__, url_prefix="/quick-search")

_RECEIPT_NO = re.compile(r"^(?:sr-?)?0*(\d{1,9})$", re.IGNORECASE)
_PER_GROUP = 5


def _like(text):
    return "%" + text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


@bp.route("/")
@login_required
@limiter.limit("120 per minute")
def search():
    q = (request.args.get("q") or "").strip()[:60]
    if len(q) < 2:
        return jsonify(results=[])
    is_admin = session.get("role") == "Admin"
    branch_id = None if is_admin else session.get("branch_id")
    prefix = "admin" if is_admin else "branch"
    like = _like(q)
    results = []

    m = _RECEIPT_NO.match(q)
    if m:
        number = int(m.group(1))
        sql = ("SELECT s.sale_id, s.sold_at, b.branch_name FROM sales s JOIN branches b ON b.branch_id = s.branch_id "
               "WHERE s.sale_id = %s AND (s.order_id IS NULL OR s.order_id = s.sale_id)")
        params = [number]
        if branch_id is not None:
            sql += " AND s.branch_id = %s"
            params.append(branch_id)
        sale = query(sql, tuple(params), fetchone=True)
        if sale:
            results.append({
                "group": "Receipts", "title": f"Receipt SR-{sale['sale_id']:06d}",
                "sub": f"{place_name(sale['branch_name'])} · {sale['sold_at'].strftime('%b %d, %Y')}",
                "url": url_for(f"{prefix}.sale_receipt", sale_id=sale["sale_id"]),
            })

    if is_admin:
        products = query(
            "SELECT sku, item_name FROM products WHERE item_name LIKE %s OR sku LIKE %s "
            "ORDER BY LEFT(sku, 1), CAST(SUBSTRING(sku, 2) AS UNSIGNED), sku LIMIT %s", (like, like, _PER_GROUP))
    else:
        products = query(
            "SELECT p.sku, p.item_name FROM branch_inventory bi JOIN products p ON p.sku = bi.sku "
            "WHERE bi.branch_id = %s AND p.unit <> 'BULK' AND (p.item_name LIKE %s OR p.sku LIKE %s) "
            "ORDER BY LEFT(p.sku, 1), CAST(SUBSTRING(p.sku, 2) AS UNSIGNED), p.sku LIMIT %s", (branch_id, like, like, _PER_GROUP))
    for p in products:
        results.append({
            "group": "Products", "title": p["item_name"], "sub": p["sku"],
            "url": url_for("admin.products" if is_admin else "branch.inventory", q=p["sku"]),
        })

    sql = "SELECT DISTINCT customer_name FROM sales WHERE customer_name LIKE %s"
    params = [like]
    if branch_id is not None:
        sql += " AND branch_id = %s"
        params.append(branch_id)
    sql += " ORDER BY customer_name LIMIT %s"
    params.append(_PER_GROUP)
    for c in query(sql, tuple(params)):
        results.append({
            "group": "Customers", "title": c["customer_name"], "sub": "Customer",
            "url": url_for(f"{prefix}.customers", q=c["customer_name"]),
        })
    return jsonify(results=results)
