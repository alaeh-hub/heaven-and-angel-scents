"""Settings -> Backup -> Daily summary: turn the emails on or off, pick the sections, add recipients, send one now."""
import time

from flask import current_app, flash, redirect, request, session, url_for

from heaven_angel.services.feedback import flash_done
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
                         configured=daily_digest.digest_configured(current_app.config))
            value["to"] = daily_digest.recipient_hint(current_app.config, value)
            value["main"] = daily_digest.recipient_hint(current_app.config)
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
    extra, bad = daily_digest.split_emails(request.form.get("extra_to", ""))
    if bad:
        flash("These addresses don't look right: " + ", ".join(bad[:3]), "error")
        return _back()
    if len(extra) > daily_digest.MAX_EXTRA_RECIPIENTS or len(", ".join(extra)) > 255:
        flash(f"Add at most {daily_digest.MAX_EXTRA_RECIPIENTS} more addresses.", "error")
        return _back()
    branch_to = {}
    for branch in daily_digest.branch_rows():
        raw = (request.form.get(f"branch_to_{branch['branch_id']}") or "").strip()
        if raw and not daily_digest.valid_email(raw):
            flash(f"{branch['branch_name']}: that address doesn't look right.", "error")
            return _back()
        branch_to[branch["branch_id"]] = raw
    sections = None
    if request.form.get("sections_present"):
        sections = [k for k in request.form.getlist("sections") if k in daily_digest.SECTION_KEYS]
    daily_digest.save_settings(
        auto, hour, weekly=request.form.get("weekly") == "1", monthly=request.form.get("monthly") == "1",
        yearly=request.form.get("yearly") == "1",
        sections=sections, skip_quiet=request.form.get("skip_quiet") == "1", extra_to=extra, branch_to=branch_to)
    _cache["at"] = 0.0
    log_action("DIGEST_SCHEDULE", "daily summary", f"{'on at %02d:00' % hour if auto else 'off'}")
    flash_done(f"Daily summary {'will be emailed at %d:00' % hour if auto else 'is off'}.", title="Summary schedule saved")
    return _back()


@bp.route("/digest/send", methods=["POST"])
@limiter.limit("10 per hour")
@admin_required
def digest_send():
    ok, reason = daily_digest.send_digest(force=True)
    if ok:
        log_action("DIGEST_SENT", "daily summary", "sent by hand")
        flash_done(f"Summary sent to {daily_digest.sent_to_text(current_app.config)}. Check your inbox.", title="Summary sent")
        if reason:
            flash(reason, "error")
    else:
        flash(reason or "Couldn't send the summary.", "error")
    return _back()
