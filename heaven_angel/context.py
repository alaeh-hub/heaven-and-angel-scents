"""Template context processors and the small JSON endpoint the top bar polls."""
from flask import session

from heaven_angel import db, utils
from heaven_angel.decorators import live_account_or_none
from heaven_angel.template_helpers import peso


def today_sales_summary(account=None):
    """Today's sales for the top bar chip — the signed-in branch's own,
    or every branch's for an admin. Same revenue formula as the branch
    dashboard (qty x unit price, voids already deleted), with the trend
    compared against yesterday up to this same time of day.

    Pass `account` (a live users row, see decorators.live_account_or_none)
    to scope by the database's current role/branch instead of the
    session's login-time copy."""
    if "user_id" not in session:
        return None
    role = account["role"] if account else session.get("role")
    branch_id = account["branch_id"] if account else session.get("branch_id")
    branch_name = account["branch_name"] if account else session.get("branch_name")
    if role == "Admin":
        scope_sql, params = "", ()
    elif role == "Branch" and branch_id:
        scope_sql, params = " AND branch_id = %s", (branch_id,)
    else:
        return None
    today = db.query(
        # "sales" = bottles sold; a line in mL counts as one, whatever its size.
        f"""SELECT COALESCE(SUM(s.qty_sold * s.unit_price), 0) AS revenue,
                   COALESCE(SUM(CASE WHEN p.unit = 'BULK' THEN 1 ELSE s.qty_sold END), 0) AS sale_count
            FROM sales s LEFT JOIN sale_catalog p ON p.sku = s.sku
            WHERE s.sold_at >= CURDATE() AND s.sold_at < CURDATE() + INTERVAL 1 DAY{scope_sql}""",
        params, fetchone=True,
    )
    yesterday = db.query(
        f"""SELECT COALESCE(SUM(qty_sold * unit_price), 0) AS revenue
            FROM sales
            WHERE sold_at >= CURDATE() - INTERVAL 1 DAY AND sold_at < NOW() - INTERVAL 1 DAY{scope_sql}""",
        params, fetchone=True,
    )
    revenue = today["revenue"]
    return {
        "revenue": float(revenue),
        "revenue_display": peso(revenue),
        "revenue_compact": utils.compact_peso(revenue),
        "count": int(today["sale_count"]),
        "trend": utils.percent_change(revenue, yesterday["revenue"]),
        "scope": "all branches" if role == "Admin" else (branch_name or "your branch"),
    }


def _count(sql, params=()):
    """Run a COUNT query and return the number."""
    row = db.query(sql, params, fetchone=True)
    return row["c"] if row else 0


def _admin_task_counts():
    """Counts of open admin tasks for the sidebar badges."""
    return {
        "pending_requests_count": _count(
            "SELECT COUNT(*) c FROM stock_requests WHERE status IN ('Pending', 'Partially Fulfilled')"),
        "new_inquiries_count": _count(
            "SELECT COUNT(*) c FROM partner_inquiries WHERE status = 'New'"),
        "pending_ai_drafts_count": _count(
            "SELECT COUNT(*) c FROM ai_stock_drafts WHERE status = 'Pending Review'"),
    }


def _branch_task_counts(branch_id):
    """Counts of open branch tasks for the sidebar badges."""
    return {
        "in_transit_count": _count(
            "SELECT COUNT(*) c FROM stock_requests WHERE branch_id = %s AND status = 'In Transit'",
            (branch_id,)),
        "pending_ai_drafts_count": _count(
            "SELECT COUNT(*) c FROM ai_stock_drafts WHERE branch_id = %s AND status = 'Pending Review'",
            (branch_id,)),
    }


def register_context_processors(app):
    """Add the shared template variables."""
    @app.context_processor
    def inject_today():
        # Today's date (ISO) to cap date pickers so no record is dated in the future.
        return {"today": utils.business_today().isoformat()}

    @app.context_processor
    def inject_login_splash():
        # Popped so the login splash shows once, on the page after login.
        return {"show_login_splash": session.pop("show_login_splash", False)}

    @app.context_processor
    def inject_today_sales():
        try:
            return {"today_sales_chip": today_sales_summary()}
        except Exception:
            app.logger.exception("Failed to compute today's sales for the top bar")
            return {"today_sales_chip": None}

    @app.context_processor
    def inject_sidebar_task_counts():
        if "user_id" not in session:
            return {}
        try:
            role = session.get("role")
            if role == "Admin":
                return _admin_task_counts()
            if role == "Branch":
                return _branch_task_counts(session.get("branch_id"))
        except Exception:
            app.logger.exception("Failed to compute sidebar task-count badges")
        return {}

    @app.route("/api/today-sales")
    def api_today_sales():
        # Re-check the account in the database so a demoted user loses revenue figures at once.
        account = live_account_or_none()
        summary = today_sales_summary(account) if account else None
        if summary is None:
            return {"error": "not signed in"}, 401
        return summary
