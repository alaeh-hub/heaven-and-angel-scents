"""Jinja filters/globals and the shared error pages."""
import decimal

from flask import g, has_request_context, jsonify, render_template, request
from mysql.connector.errors import PoolError
from werkzeug.exceptions import HTTPException

from heaven_angel import utils
from heaven_angel.services import error_alerts

_HTTP_MESSAGES = {
    405: "That action isn't allowed on this page.",
    408: "The request took too long. Please try again.",
    413: "That upload is too large.",
    415: "That file type isn't supported.",
    503: "The system is busy right now. Please try again in a moment.",
}


def peso(value):
    """Format an amount as pesos."""
    try:
        return f"₱{decimal.Decimal(value):,.2f}"
    except (decimal.InvalidOperation, TypeError, ValueError):
        return f"₱{float(value):,.2f}"


def compact_peso(value):
    """Format an amount as compact pesos (e.g. 1.2K)."""
    try:
        n = float(value)
    except (TypeError, ValueError):
        return "₱0"
    sign, a = ("-" if n < 0 else ""), abs(n)
    for limit, suffix in ((1e9, "B"), (1e6, "M"), (1e3, "K")):
        if a >= limit:
            text = f"{a / limit:.2f}".rstrip("0").rstrip(".")
            return f"{sign}₱{text}{suffix}"
    return f"{sign}₱{a:,.0f}" if a % 1 == 0 else f"{sign}₱{a:,.2f}"


def register_template_helpers(app):
    """Register the Jinja filters and helpers."""
    app.template_filter("compact_peso")(compact_peso)
    app.template_filter("peso")(peso)
    app.template_filter("place")(utils.place_name)
    app.template_filter("unit_label")(utils.unit_label)
    app.template_filter("qty_ml")(utils.qty_with_ml)
    # Used by the product_thumb() macro (templates/_macros.html) to render
    # a per-product initials avatar in place of a photo when none is set.
    app.jinja_env.globals["product_avatar"] = utils.product_avatar


def _wants_json():
    """True for fetch/API callers, which cannot show an HTML error page."""
    path = request.path
    if "/api/" in path or path.startswith(("/ai/chat", "/ai/drafts", "/quick-search", "/scan/")):
        return True
    if request.is_json:
        return True
    best = request.accept_mimetypes.best_match(["text/html", "application/json"])
    return best == "application/json" and request.accept_mimetypes[best] > request.accept_mimetypes["text/html"]


def register_error_handlers(app):
    """Register the error pages (HTML for people, JSON for fetch/API calls)."""
    def _error_page(code, message, headers=None):
        request_id = g.get("request_id", "") if has_request_context() else ""
        if has_request_context() and _wants_json():
            body = jsonify(error=message, message=message, request_id=request_id)
            response = (body, code)
        else:
            response = (render_template("errors/error.html", code=code, message=message,
                                        request_id=request_id), code)
        return response + (headers,) if headers else response

    @app.errorhandler(400)
    def bad_request(e):
        return _error_page(400, "That request couldn't be understood.")

    @app.errorhandler(403)
    def forbidden(e):
        return _error_page(403, "You don't have access to that page.")

    @app.errorhandler(404)
    def not_found(e):
        return _error_page(404, "That page doesn't exist.")

    @app.errorhandler(429)
    def too_many_requests(e):
        return _error_page(429, "Too many requests — please slow down and try again shortly.")

    @app.errorhandler(PoolError)
    def pool_exhausted(e):
        app.logger.error("Database connection pool exhausted: %s", e)
        error_alerts.notify_server_error(e)
        return _error_page(503, "The system is busy right now. Please try again in a moment.",
                           {"Retry-After": "5"})

    @app.errorhandler(HTTPException)
    def other_http_error(e):
        """405, 413, 408 and the rest: a friendly page; redirects pass through."""
        code = e.code or 500
        if code < 400:
            return e
        if code in _HTTP_MESSAGES:
            return _error_page(code, _HTTP_MESSAGES[code])
        return _error_page(code, "That request couldn't be completed.")

    @app.errorhandler(500)
    def server_error(e):
        # Flask already logged the traceback (with the request ID). Never show it.
        original = getattr(e, "original_exception", None) or e
        error_alerts.notify_server_error(original)
        return _error_page(500, "Something went wrong on our end.")
