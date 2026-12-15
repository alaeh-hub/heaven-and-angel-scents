"""Daily summary email to HQ: yesterday's sales and what needs attention today.

Settings (stored with appsettings, changed in Settings -> Backup):
  digest_auto  - '1' to send the summary every day.
  digest_hour  - 0-23, the business-time hour it waits for.
  digest_last  - the business date of the last summary sent.

One scheduler thread per process; a MySQL advisory lock makes sure only one
worker sends a given day's email. The mail is plain text so every inbox shows it.
"""
import datetime
import threading
import time

from flask import current_app

from heaven_angel.db import get_db, query
from heaven_angel.services import appsettings
from heaven_angel.services.mailer import mask_email, send_plain_email
from heaven_angel.services.reports import LOW_STOCK_WHERE
from heaven_angel.utils import business_now, business_today

DEFAULTS = {"auto": False, "hour": 7}
_TICK_SECONDS = 600
_RETRY_AFTER_FAILURE = datetime.timedelta(hours=1)
_last_failure = {"at": None}


def digest_recipient(cfg):
    """DIGEST_NOTIFY_EMAIL, else the backup inbox, else the inquiry inbox."""
    return (cfg.get("DIGEST_NOTIFY_EMAIL") or cfg.get("BACKUP_NOTIFY_EMAIL")
            or cfg.get("PARTNER_INQUIRY_NOTIFY_EMAIL") or "")


def digest_configured(cfg):
    return bool(cfg.get("MAIL_SERVER") and cfg.get("MAIL_DEFAULT_SENDER") and digest_recipient(cfg))


# ---------------------------------------------------------------- settings
def get_settings():
    saved = appsettings.get_many(("digest_auto", "digest_hour", "digest_last"))
    try:
        hour = min(max(int(saved.get("digest_hour", DEFAULTS["hour"])), 0), 23)
    except ValueError:
        hour = DEFAULTS["hour"]
    return {"auto": saved.get("digest_auto") == "1", "hour": hour, "last": saved.get("digest_last")}


def save_settings(auto, hour):
    appsettings.set_many({"digest_auto": "1" if auto else "0", "digest_hour": hour})


# ---------------------------------------------------------------- content
def build_digest(day=None):
    """The numbers for one business day (default: yesterday) plus today's open items."""
    day = day or business_today() - datetime.timedelta(days=1)
    start, end = day, day + datetime.timedelta(days=1)
    totals = query(
        """SELECT COALESCE(SUM(qty_sold * unit_price), 0) AS revenue, COUNT(DISTINCT COALESCE(order_id, sale_id)) AS receipts
           FROM sales WHERE sold_at >= %s AND sold_at < %s""", (start, end), fetchone=True)
    by_branch = query(
        """SELECT b.branch_name, COALESCE(SUM(s.qty_sold * s.unit_price), 0) AS revenue
           FROM sales s JOIN branches b ON b.branch_id = s.branch_id
           WHERE s.sold_at >= %s AND s.sold_at < %s
           GROUP BY b.branch_id, b.branch_name ORDER BY revenue DESC""", (start, end))
    credit = query(
        """SELECT COALESCE(SUM(qty_sold * unit_price), 0) AS owed,
                  COUNT(DISTINCT COALESCE(buyer_name, buyer_user_id)) AS buyers,
                  MIN(sold_at) AS oldest
           FROM sales WHERE payment_method = 'Credit' AND credit_settled_at IS NULL""", fetchone=True)
    low_stock = query(
        f"""SELECT COUNT(*) AS c FROM branch_inventory bi JOIN products p ON p.sku = bi.sku
            WHERE {LOW_STOCK_WHERE}""", fetchone=True)["c"]
    try:
        low_materials = query(
            "SELECT COUNT(*) AS c FROM raw_materials WHERE reorder_level > 0 AND stock_qty <= reorder_level",
            fetchone=True)["c"]
    except Exception:                                   # column not added yet on an old database
        low_materials = 0
    pending = query(
        "SELECT COUNT(*) AS c FROM stock_requests WHERE status IN ('Pending', 'Partially Fulfilled')",
        fetchone=True)["c"]
    new_inquiries = query(
        "SELECT COUNT(*) AS c FROM partner_inquiries WHERE status = 'New'", fetchone=True)["c"]
    backup = query(
        "SELECT created_at FROM admin_actions WHERE action = 'BACKUP_EMAIL' ORDER BY created_at DESC LIMIT 1",
        fetchone=True)
    return {
        "day": day, "revenue": totals["revenue"], "receipts": totals["receipts"], "by_branch": by_branch,
        "credit_owed": credit["owed"], "credit_buyers": credit["buyers"], "credit_oldest": credit["oldest"],
        "low_stock": low_stock, "low_materials": low_materials, "pending_requests": pending,
        "new_inquiries": new_inquiries, "last_backup": backup["created_at"] if backup else None,
    }


def _peso(value):
    return "PHP " + f"{float(value):,.2f}"


def render_text(d):
    """Plain-text body, short enough to read on a phone."""
    lines = [f"Heaven & Angel Scents: summary for {d['day'].strftime('%A, %b %d, %Y')}", ""]
    lines.append(f"Sales: {_peso(d['revenue'])} from {d['receipts']} receipt{'' if d['receipts'] == 1 else 's'}")
    for row in d["by_branch"]:
        lines.append(f"  - {row['branch_name']}: {_peso(row['revenue'])}")
    lines += ["", "Needs attention"]
    items = []
    if d["pending_requests"]:
        items.append(f"{d['pending_requests']} stock request(s) waiting for dispatch")
    if d["low_stock"]:
        items.append(f"{d['low_stock']} product(s) at or below reorder level")
    if d["low_materials"]:
        items.append(f"{d['low_materials']} raw material(s) running low")
    if d["new_inquiries"]:
        items.append(f"{d['new_inquiries']} new partner inquir{'y' if d['new_inquiries'] == 1 else 'ies'}")
    if d["credit_owed"]:
        since = f", oldest from {d['credit_oldest'].strftime('%b %d')}" if d["credit_oldest"] else ""
        items.append(f"{_peso(d['credit_owed'])} unpaid credit from {d['credit_buyers']} buyer(s){since}")
    if not d["last_backup"] or (business_now() - d["last_backup"]).days >= 7:
        items.append("No backup email in the last 7 days")
    lines += [f"  - {i}" for i in items] or ["  Nothing. All clear."]
    return "\n".join(lines)


# ---------------------------------------------------------------- sending
def send_digest(*, force=False):
    """Build and email the summary. Returns (True, None) or (False, reason). Never raises."""
    cfg = current_app.config
    if not digest_configured(cfg):
        return False, "Email isn't set up (MAIL_SERVER, MAIL_DEFAULT_SENDER and a recipient are required)."
    try:
        d = build_digest()
        subject = f"Daily summary: {_peso(d['revenue'])} on {d['day'].strftime('%b %d')}"
        ok, reason = send_plain_email(digest_recipient(cfg), subject, render_text(d))
    except Exception:
        current_app.logger.exception("Could not build or send the daily summary")
        return False, "Something went wrong building the summary. See the server log."
    if ok and not force:
        appsettings.set_many({"digest_last": business_today().isoformat()})
    return ok, reason


def recipient_hint(cfg):
    return mask_email(digest_recipient(cfg))


# ---------------------------------------------------------------- scheduler
def _tick(app):
    with app.app_context():
        if not digest_configured(app.config):
            return
        s = get_settings()
        now = business_now()
        if not s["auto"] or now.hour < s["hour"] or s["last"] == business_today().isoformat():
            return
        if _last_failure["at"] and now - _last_failure["at"] < _RETRY_AFTER_FAILURE:
            return
        conn = get_db()
        cur = conn.cursor()
        cur.execute("SELECT GET_LOCK('ha_daily_digest', 0)")
        got = cur.fetchone()[0]
        cur.close()
        if got != 1:
            return
        try:
            # Re-read inside the lock: another worker may have just sent it.
            if get_settings()["last"] == business_today().isoformat():
                return
            ok, reason = send_digest()
            if ok:
                _last_failure["at"] = None
                app.logger.info("Daily summary sent")
            else:
                _last_failure["at"] = now
                app.logger.warning("Daily summary not sent: %s", reason)
        finally:
            cur = conn.cursor()
            cur.execute("SELECT RELEASE_LOCK('ha_daily_digest')")
            cur.fetchone()
            cur.close()


def start_scheduler(app):
    """Start the background thread that sends the daily summary."""
    def loop():
        time.sleep(60)
        while True:
            try:
                _tick(app)
            except Exception:
                app.logger.exception("Daily summary tick failed")
            time.sleep(_TICK_SECONDS)

    threading.Thread(target=loop, name="daily-digest", daemon=True).start()
