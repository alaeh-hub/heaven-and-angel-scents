"""Settings -> Backup -> Daily summary: turn the morning email on or off, or send one now."""
import time

from flask import current_app, flash, redirect, request, session, url_for

from heaven_angel.decorators import admin_required
from heaven_angel.extensions import limiter
from heaven_angel.services import daily_digest
from heaven_angel.services.audit import log_action

from heaven_angel.routes.admin._common import bp

_cache = {"at": 0.0, "value": None}


def _back():
    """Back to the page the dialog was opened on (only ever a path inside this app)."""
    target = request.form.get("next") or ""
    if not target.startswith("/") or target.startswith("//"):
        target = url_for("admin.dashboard")
    return redirect(target)


@bp.app_context_processor
def inject_digest_settings():
    """Current daily-summary settings for the Settings dialog (admin only, cached briefly)."""
    if session.get("role") != "Admin" or request.endpoint in (None, "static"):
        return {}
    now = time.time()
    if now - _cache["at"] > 30 or _cache["value"] is None:
        try:
            value = dict(daily_digest.get_settings(),
                         configured=daily_digest.digest_configured(current_app.config),
                         to=daily_digest.recipient_hint(current_app.config))
        except Exception:
            return {}
        _cache.update(at=now, value=value)
    return {"digest_settings": _cache["value"]}


@bp.route("/digest/save", methods=["POST"])
@limiter.limit("60 per hour")
@admin_required
def digest_save():
    try:
        hour = int(request.form.get("hour", ""))
    except ValueError:
        hour = -1
    auto = request.form.get("auto") == "1"
    if not 0 <= hour <= 23:
        flash("Pick a time for the daily summary.", "error")
        return _back()
    if auto and not daily_digest.digest_configured(current_app.config):
        flash("Email isn't set up yet, so the daily summary can't be turned on.", "error")
        return _back()
    daily_digest.save_settings(auto, hour)
    _cache["at"] = 0.0
    log_action("DIGEST_SCHEDULE", "daily summary", f"{'on at %02d:00' % hour if auto else 'off'}")
    flash(f"Daily summary {'will be emailed at %d:00' % hour if auto else 'is off'}.", "success")
    return _back()


@bp.route("/digest/send", methods=["POST"])
@limiter.limit("10 per hour")
@admin_required
def digest_send():
    ok, reason = daily_digest.send_digest(force=True)
    if ok:
        log_action("DIGEST_SENT", "daily summary", "sent by hand")
        flash("Summary sent. Check your inbox.", "success")
    else:
        flash(reason or "Couldn't send the summary.", "error")
    return _back()
