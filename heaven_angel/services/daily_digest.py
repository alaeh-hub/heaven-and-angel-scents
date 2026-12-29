"""Summary emails: yesterday's sales and what needs attention (daily), plus an
optional Monday summary of last week and a 1st-of-the-month summary of last month.

Settings (stored with appsettings, changed in Settings -> Backup):
  digest_auto          '1' to send the daily summary.
  digest_hour          0-23, the business-time hour it waits for.
  digest_last          business date of the last daily summary sent.
  digest_weekly        '1' to also send last week's summary on Mondays.
  digest_monthly       '1' to also send last month's summary on the 1st.
  digest_weekly_last / digest_monthly_last   the date each was last sent.
  digest_sections      comma list of optional sections to include (missing = all).
  digest_skip_quiet    '1' (default): skip a daily email when there were no sales and nothing is open.
  digest_extra_to      more HQ recipients, comma separated.
  digest_branch_to_<id>  a branch manager's address: they get a copy with that branch's numbers only.

HQ gets everything. A branch copy never carries HQ-only numbers (profit, materials,
partner inquiries, backups, other branches). One scheduler thread per process; a MySQL
advisory lock makes sure only one worker sends. Every mail has an HTML part and a
plain-text part so any inbox shows it.
"""
import datetime
import os
import re
import threading
import time

from flask import current_app
from markupsafe import escape

from heaven_angel.db import get_db, query
from heaven_angel.services import appsettings
from heaven_angel.services.finance import SALE_COST_EXPR, SALES_WITH_COST_SQL
from heaven_angel.services.mailer import mask_email, send_plain_email
from heaven_angel.services.reports import (
    get_report, parse_report_filters, render_report_pdf,
    DISCREPANCY_COUNT_SQL, DISCREPANCY_ITEM_JOIN, LOW_STOCK_WHERE,
)
from heaven_angel.services.reports.stock_now import stock_sections
from heaven_angel.utils import business_now, business_today, place_name

DEFAULTS = {"auto": False, "hour": 7}
_TICK_SECONDS = 600
_RETRY_AFTER_FAILURE = datetime.timedelta(hours=1)
_last_failure = {"at": None}
_EMAIL_RE = re.compile(r"^[^@\s,;<>]+@[^@\s,;<>]+\.[^@\s,;<>]+$")
MAX_EXTRA_RECIPIENTS = 5
LIST_SIZE = 5            # rows in the top / slowest / debtor lists
LOW_LIST_SIZE = 15
LOGO_CID = "ha-logo"
_LOGO_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                          "static", "img", "apple-touch-icon.png")

# Optional sections (the headline sales line is always there). Key, label shown in Settings.
SECTIONS = (
    ("compare", "Compare with earlier days", "Up or down against yesterday and last week"),
    ("products", "Top and slowest products", "Best sellers and what is not moving"),
    ("branches", "Each branch on its own", "A small block per branch (HQ copy only)"),
    ("low_items", "Low-stock items by name", "Which products, where, and how many are left"),
    ("credit", "Credit owed, by name", "Who owes the most and who waited longest"),
    ("profit", "Gross profit", "Sales minus cost of goods (HQ copy only)"),
    ("stock", "Stock value on hand", "Materials, oils, bulk and bottles (HQ copy only)"),
    ("activity", "Voids, discrepancies, counts", "Voided sales, damaged or short deliveries, counts"),
    ("attention", "Open items with buttons", "What needs action, with links to the page"),
)
SECTION_KEYS = tuple(row[0] for row in SECTIONS)
HQ_ONLY_SECTIONS = ("branches", "profit", "stock")
KINDS = ("daily", "weekly", "monthly", "yearly")


def digest_recipient(cfg):
    """DIGEST_NOTIFY_EMAIL, else the backup inbox, else the inquiry inbox."""
    return (cfg.get("DIGEST_NOTIFY_EMAIL") or cfg.get("BACKUP_NOTIFY_EMAIL")
            or cfg.get("PARTNER_INQUIRY_NOTIFY_EMAIL") or "")


def digest_configured(cfg):
    return bool(cfg.get("MAIL_SERVER") and cfg.get("MAIL_DEFAULT_SENDER") and digest_recipient(cfg))


def valid_email(value):
    return bool(value) and len(value) <= 120 and bool(_EMAIL_RE.match(value))


def split_emails(raw):
    """(good, bad): addresses from a comma / space / semicolon separated string, no repeats."""
    good, bad = [], []
    for part in re.split(r"[,;\s]+", raw or ""):
        part = part.strip()
        if not part:
            continue
        low = part.lower()
        if not valid_email(part):
            bad.append(part)
        elif low not in [g.lower() for g in good]:
            good.append(part)
    return good, bad


# ---------------------------------------------------------------- settings
def branch_rows():
    return query("SELECT branch_id, branch_name FROM branches WHERE is_hq = FALSE ORDER BY branch_name")


def get_settings():
    branches = branch_rows()
    keys = ["digest_auto", "digest_hour", "digest_last", "digest_weekly", "digest_monthly",
            "digest_weekly_last", "digest_monthly_last", "digest_yearly", "digest_yearly_last", "digest_sections", "digest_skip_quiet",
            "digest_extra_to"] + [f"digest_branch_to_{b['branch_id']}" for b in branches]
    saved = appsettings.get_many(keys)
    try:
        hour = min(max(int(saved.get("digest_hour", DEFAULTS["hour"])), 0), 23)
    except ValueError:
        hour = DEFAULTS["hour"]
    if "digest_sections" in saved:
        picked = [k for k in saved["digest_sections"].split(",") if k in SECTION_KEYS]
    else:
        picked = list(SECTION_KEYS)
    return {
        "auto": saved.get("digest_auto") == "1", "hour": hour, "last": saved.get("digest_last"),
        "weekly": saved.get("digest_weekly") == "1", "monthly": saved.get("digest_monthly") == "1",
        "weekly_last": saved.get("digest_weekly_last"), "monthly_last": saved.get("digest_monthly_last"),
        "yearly": saved.get("digest_yearly") == "1", "yearly_last": saved.get("digest_yearly_last"),
        "sections": picked, "skip_quiet": saved.get("digest_skip_quiet", "1") == "1",
        "extra_to": split_emails(saved.get("digest_extra_to", ""))[0],
        "branches": [dict(b, email=saved.get(f"digest_branch_to_{b['branch_id']}", "")) for b in branches],
        "section_choices": SECTIONS,
    }


def save_settings(auto, hour, *, weekly=False, monthly=False, yearly=False, sections=None, skip_quiet=True,
                  extra_to=(), branch_to=None):
    values = {"digest_auto": "1" if auto else "0", "digest_hour": hour,
              "digest_weekly": "1" if weekly else "0", "digest_monthly": "1" if monthly else "0",
              "digest_yearly": "1" if yearly else "0",
              "digest_skip_quiet": "1" if skip_quiet else "0",
              "digest_extra_to": ", ".join(extra_to)}
    if sections is not None:
        values["digest_sections"] = ",".join(k for k in SECTION_KEYS if k in sections)
    for branch_id, email in (branch_to or {}).items():
        values[f"digest_branch_to_{int(branch_id)}"] = email
    appsettings.set_many(values)


# ---------------------------------------------------------------- periods
def period_for(kind="daily", today=None):
    """The window a summary covers, and the windows it is compared with."""
    today = today or business_today()
    one = datetime.timedelta(days=1)
    if kind == "weekly":
        start = today - datetime.timedelta(days=today.weekday() + 7)
        end = start + datetime.timedelta(days=7)
        compare = [("the week before", start - datetime.timedelta(days=7), start)]
        label, title = "Last week", f"Last week, {start:%b %d} to {(end - one):%b %d, %Y}"
    elif kind == "monthly":
        end = today.replace(day=1)
        start = (end - one).replace(day=1)
        prev_start = (start - one).replace(day=1)
        compare = [("the month before", prev_start, start)]
        label, title = "Last month", f"{start:%B %Y}"
    else:
        start = today - one
        end = today
        compare = [("the day before", start - one, start),
                   (f"last {start:%A}", start - datetime.timedelta(days=7), start - datetime.timedelta(days=6))]
        label, title = "Yesterday", f"{start:%A, %b %d, %Y}"
    return {"kind": kind, "start": start, "end": end, "compare": compare, "label": label, "title": title}


# ---------------------------------------------------------------- content
def _bf(alias, branch_id):
    """(' AND alias.branch_id = %s', (id,)) for a branch copy, else empty."""
    if branch_id is None:
        return "", ()
    return f" AND {alias}.branch_id = %s", (branch_id,)


def _sales_totals(start, end, branch_id):
    cond, extra = _bf("s", branch_id)
    row = query(
        f"""SELECT COALESCE(SUM(s.qty_sold * s.unit_price), 0) AS revenue,
                   COUNT(DISTINCT COALESCE(s.order_id, s.sale_id)) AS receipts
            FROM sales s WHERE s.sold_at >= %s AND s.sold_at < %s{cond}""",
        (start, end) + extra, fetchone=True)
    return float(row["revenue"]), int(row["receipts"])


def build_digest(day=None, *, kind="daily", branch_id=None):
    """The numbers for one period (default: yesterday), plus what is open today.

    `branch_id` makes a branch copy: only that branch's numbers, never HQ-only data.
    """
    today = business_today()
    p = period_for(kind, today)
    if day is not None and kind == "daily":
        p = dict(p, start=day, end=day + datetime.timedelta(days=1), title=f"{day:%A, %b %d, %Y}",
                 compare=[("the day before", day - datetime.timedelta(days=1), day),
                          (f"last {day:%A}", day - datetime.timedelta(days=7), day - datetime.timedelta(days=6))])
    start, end = p["start"], p["end"]
    is_hq = branch_id is None
    branch_name = None
    if not is_hq:
        row = query("SELECT branch_name FROM branches WHERE branch_id = %s", (branch_id,), fetchone=True)
        branch_name = row["branch_name"] if row else f"Branch {branch_id}"

    revenue, receipts = _sales_totals(start, end, branch_id)
    compare = []
    for label, c_start, c_end in p["compare"]:
        c_rev, c_rec = _sales_totals(c_start, c_end, branch_id)
        compare.append({"label": label, "revenue": c_rev, "receipts": c_rec})

    cond, extra = _bf("s", branch_id)
    top = query(
        f"""SELECT p.item_name, p.unit, SUM(s.qty_sold) AS qty, SUM(s.qty_sold * s.unit_price) AS revenue
            FROM sales s JOIN sale_catalog p ON p.sku = s.sku
            WHERE s.sold_at >= %s AND s.sold_at < %s{cond}
            GROUP BY s.sku, p.item_name, p.unit ORDER BY p.unit = 'BULK', qty DESC, revenue DESC LIMIT {LIST_SIZE}""",
        (start, end) + extra)
    bcond, bextra = _bf("bi", branch_id)
    slow_from = end - datetime.timedelta(days=30)
    scond, sextra = _bf("sales", branch_id)
    slow = query(
        f"""SELECT p.item_name, p.unit, SUM(bi.stock_qty) AS in_stock, COALESCE(x.sold, 0) AS sold_qty
            FROM products p JOIN branch_inventory bi ON bi.sku = p.sku{bcond}
            LEFT JOIN (SELECT sku, SUM(qty_sold) AS sold FROM sales
                       WHERE sold_at >= %s AND sold_at < %s{scond} GROUP BY sku) x ON x.sku = p.sku
            WHERE p.unit <> 'BULK'
            GROUP BY p.sku, p.item_name, p.unit, x.sold
            HAVING SUM(bi.stock_qty) > 0
            ORDER BY sold_qty ASC, in_stock DESC LIMIT {LIST_SIZE}""",
        bextra + (slow_from, end) + sextra)

    low_cond, low_extra = _bf("bi", branch_id)
    low_items = query(
        f"""SELECT b.branch_name, p.item_name, p.unit, bi.stock_qty, bi.reorder_level
            FROM branch_inventory bi JOIN products p ON p.sku = bi.sku
            JOIN branches b ON b.branch_id = bi.branch_id
            WHERE {LOW_STOCK_WHERE}{low_cond}
            ORDER BY bi.stock_qty ASC, b.branch_name, LEFT(p.sku, 1), CAST(SUBSTRING(p.sku, 2) AS UNSIGNED), p.sku LIMIT {LOW_LIST_SIZE}""", low_extra)
    for row in low_items:
        row["branch_name"] = place_name(row["branch_name"])
    low_stock = query(
        f"""SELECT COUNT(*) AS c FROM branch_inventory bi JOIN products p ON p.sku = bi.sku
            WHERE {LOW_STOCK_WHERE}{low_cond}""", low_extra, fetchone=True)["c"]

    cr_cond, cr_extra = _bf("s", branch_id)
    credit_rows = query(
        f"""SELECT COALESCE(NULLIF(s.buyer_name, ''), u.username, 'Unknown') AS buyer,
                   SUM(s.qty_sold * s.unit_price) AS owed, MIN(s.sold_at) AS oldest
            FROM sales s LEFT JOIN users u ON u.user_id = s.buyer_user_id
            WHERE s.payment_method = 'Credit' AND s.credit_settled_at IS NULL{cr_cond}
            GROUP BY buyer""", cr_extra)
    owed = sum(float(r["owed"]) for r in credit_rows)
    oldest_all = min((r["oldest"] for r in credit_rows if r["oldest"]), default=None)
    top_debtors = sorted(credit_rows, key=lambda r: -float(r["owed"]))[:3]
    longest = sorted((r for r in credit_rows if r["oldest"]), key=lambda r: r["oldest"])[:3]

    v_cond, v_extra = _bf("v", branch_id)
    voids = query(
        f"""SELECT COUNT(*) AS c, COALESCE(SUM(v.qty_sold * v.unit_price), 0) AS amount
            FROM sale_voids v WHERE v.voided_at >= %s AND v.voided_at < %s{v_cond}""",
        (start, end) + v_extra, fetchone=True)
    m_cond, m_extra = _bf("sml", branch_id)
    disc = query(
        f"""SELECT COUNT(DISTINCT sml.reference_id) AS deliveries,
                   COALESCE(SUM({DISCREPANCY_COUNT_SQL}), 0) AS units
            FROM stock_movement_logs sml {DISCREPANCY_ITEM_JOIN}
            WHERE sml.reference_type = 'STOCK_REQUEST' AND sml.movement_type IN ('DAMAGE', 'ADJUSTMENT')
              AND sml.created_at >= %s AND sml.created_at < %s{m_cond}""",
        (start, end) + m_extra, fetchone=True)
    if is_hq:       # HQ also counts materials, oils and bulk, which only the Admin Log records
        counts = query(
            "SELECT COUNT(*) AS c FROM admin_actions WHERE action = 'stock_count' "
            "AND created_at >= %s AND created_at < %s", (start, end), fetchone=True)["c"]
    else:
        counts = query(
            f"""SELECT COUNT(*) AS c FROM stock_movement_logs sml
                WHERE sml.movement_type = 'ADJUSTMENT' AND sml.reference_type IS NULL
                  AND (sml.notes LIKE 'Manual count:%%' OR sml.notes LIKE 'Stock count:%%') AND sml.created_at >= %s AND sml.created_at < %s{m_cond}""",
            (start, end) + m_extra, fetchone=True)["c"]

    r_cond, r_extra = _bf("sr", branch_id)
    pending = query(
        f"SELECT COUNT(*) AS c FROM stock_requests sr WHERE sr.status IN ('Pending', 'Partially Fulfilled'){r_cond}",
        r_extra, fetchone=True)["c"]

    d = {
        "kind": kind, "label": p["label"], "title": p["title"], "day": start, "start": start, "end": end,
        "branch_id": branch_id, "branch_name": branch_name, "is_hq": is_hq,
        "revenue": revenue, "receipts": receipts, "compare": compare,
        "top_products": top, "slow_products": slow, "low_items": low_items, "low_stock": low_stock,
        "credit_owed": owed, "credit_buyers": len(credit_rows), "credit_oldest": oldest_all,
        "top_debtors": top_debtors, "longest_debtors": longest,
        "voids": int(voids["c"]), "void_amount": float(voids["amount"]),
        "discrepancy_deliveries": int(disc["deliveries"]), "discrepancy_units": int(disc["units"]),
        "stock_counts": int(counts), "pending_requests": pending,
        "by_branch": [], "branch_cards": [], "cogs": None, "profit": None,
        "low_materials": 0, "new_inquiries": 0, "last_backup": None,
        "low_oils": 0, "oil_batch_ml": None, "stock_value": [],
    }
    if is_hq:
        d.update(_hq_only(start, end, revenue))
        d["by_branch"] = query(
            """SELECT b.branch_name, COALESCE(SUM(s.qty_sold * s.unit_price), 0) AS revenue
               FROM sales s JOIN branches b ON b.branch_id = s.branch_id
               WHERE s.sold_at >= %s AND s.sold_at < %s
               GROUP BY b.branch_id, b.branch_name ORDER BY revenue DESC""", (start, end))
        for row in d["by_branch"]:
            row["branch_name"] = place_name(row["branch_name"])
        d["branch_cards"] = _branch_cards(p, start, end)
    return d


def _smallest_batch_ml():
    """mL of oil the smallest formula batch takes: a scent with less than this cannot be mixed."""
    from heaven_angel.routes.admin.batch_formulas import load_formula_config

    sizes = [size for spec in load_formula_config()["formulas"].values() for size in spec["sizes"]]
    return min(sizes) if sizes else None


def _hq_only(start, end, revenue):
    """Numbers only HQ may see: cost of goods, materials, partner inquiries, backups."""
    cogs = float(query(
        f"SELECT COALESCE(SUM({SALE_COST_EXPR}), 0) AS v FROM {SALES_WITH_COST_SQL} "
        "WHERE s.sold_at >= %s AND s.sold_at < %s", (start, end), fetchone=True)["v"])
    try:
        low_materials = query(
            "SELECT COUNT(*) AS c FROM raw_materials WHERE reorder_level > 0 AND stock_qty <= reorder_level",
            fetchone=True)["c"]
    except Exception:                                   # column not added yet on an old database
        low_materials = 0
    new_inquiries = query(
        "SELECT COUNT(*) AS c FROM partner_inquiries WHERE status = 'New'", fetchone=True)["c"]
    backup = query(
        "SELECT created_at FROM admin_actions WHERE action = 'BACKUP_EMAIL' ORDER BY created_at DESC LIMIT 1",
        fetchone=True)
    oil_batch_ml = _smallest_batch_ml()
    low_oils = 0 if oil_batch_ml is None else query(
        "SELECT COUNT(*) AS c FROM scent_oils WHERE stock_qty < %s", (oil_batch_ml,), fetchone=True)["c"]
    return {"cogs": cogs, "profit": revenue - cogs, "low_materials": low_materials,
            "low_oils": low_oils, "oil_batch_ml": oil_batch_ml,
            "stock_value": stock_sections()[1],  # the same totals the summary reports print
            "new_inquiries": new_inquiries, "last_backup": backup["created_at"] if backup else None}


def _branch_cards(p, start, end):
    """One small block per branch, so each branch's numbers read on their own."""
    prev_start, prev_end = p["compare"][0][1], p["compare"][0][2]
    def per_branch(sql, params):
        return {r["branch_id"]: r for r in query(sql, params)}
    now = per_branch(
        """SELECT branch_id, SUM(qty_sold * unit_price) AS revenue,
                  COUNT(DISTINCT COALESCE(order_id, sale_id)) AS receipts
           FROM sales WHERE sold_at >= %s AND sold_at < %s GROUP BY branch_id""", (start, end))
    before = per_branch(
        """SELECT branch_id, SUM(qty_sold * unit_price) AS revenue FROM sales
           WHERE sold_at >= %s AND sold_at < %s GROUP BY branch_id""", (prev_start, prev_end))
    low = per_branch(
        f"""SELECT bi.branch_id, COUNT(*) AS c FROM branch_inventory bi JOIN products p ON p.sku = bi.sku
            WHERE {LOW_STOCK_WHERE} GROUP BY bi.branch_id""", ())
    credit = per_branch(
        """SELECT branch_id, SUM(qty_sold * unit_price) AS owed FROM sales
           WHERE payment_method = 'Credit' AND credit_settled_at IS NULL GROUP BY branch_id""", ())
    voids = per_branch(
        """SELECT branch_id, COUNT(*) AS c FROM sale_voids
           WHERE voided_at >= %s AND voided_at < %s GROUP BY branch_id""", (start, end))
    cards = []
    for b in query("SELECT branch_id, branch_name, is_hq FROM branches ORDER BY is_hq DESC, branch_name"):
        i = b["branch_id"]
        card = {
            "name": place_name(b["branch_name"]),
            "revenue": float(now.get(i, {}).get("revenue") or 0), "receipts": int(now.get(i, {}).get("receipts") or 0),
            "before": float(before.get(i, {}).get("revenue") or 0), "low": int(low.get(i, {}).get("c") or 0),
            "credit": float(credit.get(i, {}).get("owed") or 0), "voids": int(voids.get(i, {}).get("c") or 0),
        }
        if not b["is_hq"] or card["revenue"] or card["low"] or card["credit"]:
            cards.append(card)
    cards.sort(key=lambda c: -c["revenue"])
    return cards


# ---------------------------------------------------------------- shared wording
def _peso(value):
    return "PHP " + f"{float(value):,.2f}"


def _peso0(value):
    return "PHP " + f"{float(value):,.0f}"


def _plural(n, one, many=None):
    return f"{n} {one if n == 1 else (many or one + 's')}"


def change_of(now, before):
    """('up', 12) / ('down', 5) / ('same', 0) / (None, None) when there is nothing to compare with."""
    if not before:
        return (None, None) if not now else ("up", None)
    change = (now - before) / before * 100
    pct = int(abs(change) + 0.5)               # half rounds up, not to even
    if pct == 0:
        return "same", 0
    return ("up" if change > 0 else "down"), pct


def _arrow_text(now, before):
    way, pct = change_of(now, before)
    if way is None:
        return "nothing to compare"
    if way == "same":
        return "same"
    word = "▲ up" if way == "up" else "▼ down"
    return f"{word} {pct}%" if pct is not None else f"{word} (nothing before)"


def has_activity(d):
    return bool(d["revenue"] or d["receipts"] or d["voids"] or d["discrepancy_deliveries"] or d["stock_counts"]
                or attention_items(d))


def attention_items(d, base=""):
    """[(text, path)] of things open today. Paths differ for HQ and a branch copy."""
    hq = d["is_hq"]
    pre = "/admin" if hq else "/branch"
    items = []
    if d["pending_requests"]:
        text = f"{d['pending_requests']} stock request(s) waiting for dispatch" if hq else \
            f"{d['pending_requests']} stock request(s) not yet fulfilled"
        items.append((text, f"{pre}/requests" if hq else "/branch/stock-requests"))
    if d["low_stock"]:
        items.append((f"{d['low_stock']} product(s) at or below reorder level",
                      "/admin/low-stock" if hq else "/branch/inventory"))
    if d["low_materials"]:
        items.append((f"{d['low_materials']} raw material(s) running low", "/admin/stock-count"))
    if d["low_oils"]:
        items.append((f"{_plural(d['low_oils'], 'scent oil')} below one batch ({d['oil_batch_ml']} mL)",
                      "/admin/materials"))
    if d["new_inquiries"]:
        items.append((f"{_plural(d['new_inquiries'], 'new partner inquiry', 'new partner inquiries')}",
                      "/admin/partners/inquiries"))
    if d["credit_owed"]:
        since = f", oldest from {d['credit_oldest']:%b %d}" if d["credit_oldest"] else ""
        items.append((f"{_peso(d['credit_owed'])} unpaid credit from {d['credit_buyers']} buyer(s){since}",
                      f"{pre}/credit-purchases"))
    if hq and (not d["last_backup"] or (business_now() - d["last_backup"]).days >= 7):
        items.append(("No backup email in the last 7 days", None))
    return items


def _link(base, path):
    return f"{base.rstrip('/')}{path}" if base and path else None


def link_base(cfg):
    return (cfg.get("DIGEST_LINK_BASE") or "").strip()


def subject_for(d):
    who = f"{d['branch_name']}, " if d["branch_name"] else ""
    lead = d["label"].lower() if d["branch_name"] else d["label"]
    return f"{who}{lead}: {_peso0(d['revenue'])} from {_plural(d['receipts'], 'receipt')}"


def _sold_text(row):
    """A top seller's quantity: bulk lines are mL, the rest are bottles."""
    return f"{int(row['qty'])} mL" if row["unit"] == "BULK" else f"{int(row['qty'])} sold"


def _stock_value_text(figure):
    """(quantity, pesos) of one stock total; either may be empty."""
    count = "" if figure["count"] is None else f"{figure['count']:,}"
    return count, "" if figure["amount"] is None else _peso(figure["amount"])


def _chosen(d, sections, key):
    if sections is None:
        sections = SECTION_KEYS
    if key in HQ_ONLY_SECTIONS and not d["is_hq"]:
        return False
    return key in sections


# ---------------------------------------------------------------- plain text
def render_text(d, sections=None, base=""):
    """Plain-text body, short enough to read on a phone."""
    pick = lambda key: _chosen(d, sections, key)           # noqa: E731
    head = "Heaven & Angel Scents"
    if d["branch_name"]:
        head += f" · {d['branch_name']}"
    lines = [f"{head}: summary for {d['title']}", ""]
    lines.append(f"Sales: {_peso(d['revenue'])} from {_plural(d['receipts'], 'receipt')}")
    if pick("compare"):
        for c in d["compare"]:
            lines.append(f"  vs {c['label']}: {_arrow_text(d['revenue'], c['revenue'])} ({_peso(c['revenue'])})")
    if pick("profit") and d["profit"] is not None:
        margin = f", {d['profit'] / d['revenue'] * 100:.0f}% margin" if d["revenue"] else ""
        lines.append(f"Gross profit: {_peso(d['profit'])} (cost of goods sold {_peso(d['cogs'])}{margin})")
    if pick("branches") and d["branch_cards"]:
        lines += ["", "Each branch"]
        for c in d["branch_cards"]:
            extra = []
            if c["low"]:
                extra.append(f"{c['low']} low stock")
            if c["credit"]:
                extra.append(f"{_peso(c['credit'])} credit owed")
            if c["voids"]:
                extra.append(f"{c['voids']} void(s)")
            lines.append(f"  - {c['name']}: {_peso(c['revenue'])} from {_plural(c['receipts'], 'receipt')}, "
                         f"{_arrow_text(c['revenue'], c['before'])}" + (f" · {', '.join(extra)}" if extra else ""))
    elif pick("branches") and d["by_branch"]:
        lines += [f"  - {r['branch_name']}: {_peso(r['revenue'])}" for r in d["by_branch"]]
    if pick("products"):
        if d["top_products"]:
            lines += ["", "Top sellers"]
            lines += [f"  {i}. {r['item_name']} ({r['unit']}): {_sold_text(r)}, {_peso(r['revenue'])}"
                      for i, r in enumerate(d["top_products"], 1)]
        if d["slow_products"]:
            lines += ["", "Slowest movers (last 30 days, still in stock)"]
            lines += [f"  - {r['item_name']} ({r['unit']}): {int(r['sold_qty'])} sold, {int(r['in_stock'])} in stock"
                      for r in d["slow_products"]]
    if pick("activity") and (d["voids"] or d["discrepancy_deliveries"] or d["stock_counts"]):
        lines += ["", "Activity"]
        if d["voids"]:
            lines.append(f"  - {_plural(d['voids'], 'voided sale')} ({_peso(d['void_amount'])})")
        if d["discrepancy_deliveries"]:
            lines.append(f"  - {_plural(d['discrepancy_units'], 'unit')} damaged or short on "
                         f"{_plural(d['discrepancy_deliveries'], 'delivery', 'deliveries')}")
        if d["stock_counts"]:
            lines.append(f"  - {_plural(d['stock_counts'], 'manual count')} done")
    if pick("stock") and d["stock_value"]:
        lines += ["", "Stock on hand now"]
        for figure in d["stock_value"]:
            count, amount = _stock_value_text(figure)
            lines.append(f"  - {figure['figure']}: " + ", ".join(v for v in (count, amount) if v))
    lines += ["", "Needs attention"]
    items = attention_items(d)
    lines += [f"  - {t}" + (f"\n    {_link(base, path)}" if pick("attention") and _link(base, path) else "")
              for t, path in items] or ["  Nothing. All clear."]
    if pick("low_items") and d["low_items"]:
        lines += ["", "Low stock"]
        lines += [f"  - {r['item_name']} ({r['unit']}), {r['branch_name']}: {r['stock_qty']} left "
                  f"(reorder at {r['reorder_level']})" for r in d["low_items"]]
        more = d["low_stock"] - len(d["low_items"])
        if more > 0:
            lines.append(f"  ...and {more} more")
    if pick("credit") and d["credit_owed"]:
        lines += ["", "Credit owed"]
        lines += [f"  - {r['buyer']}: {_peso(r['owed'])}" for r in d["top_debtors"]]
        if d["longest_debtors"]:
            lines.append("  Waiting longest:")
            today = business_today()
            lines += [f"  - {r['buyer']}: since {r['oldest']:%b %d} ({(today - r['oldest'].date()).days} days)"
                      for r in d["longest_debtors"]]
    return "\n".join(lines)


# ---------------------------------------------------------------- HTML
_INK, _MUTED, _LINE, _GOLD, _PAPER = "#241f31", "#6b6577", "#e7e2d8", "#a97c2c", "#f6f3ec"
_GOOD, _BAD = "#2e7d4f", "#b3402f"
_FONT = "-apple-system,'Segoe UI',Roboto,Helvetica,Arial,sans-serif"


def _h(value):
    return str(escape(value))


def _arrow_html(now, before):
    way, pct = change_of(now, before)
    if way is None:
        return f'<span style="color:{_MUTED}">nothing to compare</span>'
    if way == "same":
        return f'<span style="color:{_MUTED}">same</span>'
    color, mark = (_GOOD, "▲") if way == "up" else (_BAD, "▼")
    text = f"{mark} {pct}%" if pct is not None else f"{mark} new"
    return f'<span style="color:{color};font-weight:600">{text}</span>'


def _section(title, inner):
    return (f'<tr><td style="padding:18px 28px 0"><div style="font:600 12px {_FONT};letter-spacing:.08em;'
            f'text-transform:uppercase;color:{_GOLD};padding-bottom:6px;border-bottom:1px solid {_LINE}">'
            f'{_h(title)}</div><div style="padding-top:8px">{inner}</div></td></tr>')


def _table(rows, widths=None, head=None):
    """rows: list of lists of already-safe HTML cells. The first cell is left, the rest right-aligned."""
    out = [f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
           f'style="font:14px/1.45 {_FONT};color:{_INK}">']
    if head:
        out.append("<tr>" + "".join(
            f'<td style="padding:4px 0;color:{_MUTED};font-size:12px;text-align:{"left" if i == 0 else "right"}">'
            f"{_h(c)}</td>" for i, c in enumerate(head)) + "</tr>")
    for row in rows:
        out.append("<tr>" + "".join(
            f'<td style="padding:5px 0;border-top:1px solid {_LINE};text-align:{"left" if i == 0 else "right"}">'
            f"{c}</td>" for i, c in enumerate(row)) + "</tr>")
    out.append("</table>")
    return "".join(out)


def _button(url, text):
    return (f'<a href="{_h(url)}" style="display:inline-block;margin:4px 6px 0 0;padding:7px 14px;'
            f'background:{_INK};color:#fff;text-decoration:none;border-radius:6px;font:600 13px {_FONT}">{_h(text)}</a>')


def render_html(d, sections=None, base=""):
    """The HTML version: header, headline number, tables per section, buttons to the right pages."""
    pick = lambda key: _chosen(d, sections, key)           # noqa: E731
    parts = []
    who = f" · {_h(d['branch_name'])}" if d["branch_name"] else ""
    parts.append(
        f'<tr><td style="background:{_INK};padding:22px 28px">'
        f'<img src="cid:{LOGO_CID}" width="44" height="44" alt="" style="display:block;margin-bottom:12px;border:0">'
        f'<div style="font:600 11px {_FONT};letter-spacing:.14em;text-transform:uppercase;color:{_GOLD}">'
        f'Heaven &amp; Angel Scents{who}</div>'
        f'<div style="font:600 20px {_FONT};color:#fff;margin-top:4px">{_h(d["title"])}</div></td></tr>')
    compare = ""
    if pick("compare"):
        compare = "".join(
            f'<div style="font:13px {_FONT};color:{_MUTED};margin-top:2px">{_arrow_html(d["revenue"], c["revenue"])} '
            f'vs {_h(c["label"])} ({_h(_peso(c["revenue"]))})</div>' for c in d["compare"])
    profit = ""
    if pick("profit") and d["profit"] is not None:
        margin = f" · {d['profit'] / d['revenue'] * 100:.0f}% margin" if d["revenue"] else ""
        profit = (f'<div style="font:14px {_FONT};margin-top:10px">Gross profit '
                  f'<strong>{_h(_peso(d["profit"]))}</strong> <span style="color:{_MUTED}">'
                  f'(cost of goods sold {_h(_peso(d["cogs"]))}{margin})</span></div>')
    parts.append(
        f'<tr><td style="padding:22px 28px 4px"><div style="font:13px {_FONT};color:{_MUTED}">Sales</div>'
        f'<div style="font:700 32px {_FONT};color:{_INK}">{_h(_peso(d["revenue"]))}</div>'
        f'<div style="font:14px {_FONT};color:{_MUTED}">from {_h(_plural(d["receipts"], "receipt"))}</div>'
        f"{compare}{profit}</td></tr>")

    if pick("branches") and d["branch_cards"]:
        rows = []
        for c in d["branch_cards"]:
            notes = []
            if c["low"]:
                notes.append(f"{c['low']} low stock")
            if c["credit"]:
                notes.append(f"{_peso0(c['credit'])} credit owed")
            if c["voids"]:
                notes.append(f"{c['voids']} void(s)")
            sub = (f'<div style="font-size:12px;color:{_MUTED}">{_h(" · ".join(notes))}</div>') if notes else ""
            rows.append([f"<strong>{_h(c['name'])}</strong>{sub}",
                         f"{_h(_peso(c['revenue']))}<div style=\"font-size:12px\">{_arrow_html(c['revenue'], c['before'])}"
                         f" · {_h(_plural(c['receipts'], 'receipt'))}</div>"])
        parts.append(_section("Each branch", _table(rows)))
    if pick("products"):
        if d["top_products"]:
            rows = [[_h(f"{i}. {r['item_name']} ({r['unit']})"), _h(_sold_text(r)), _h(_peso(r["revenue"]))]
                    for i, r in enumerate(d["top_products"], 1)]
            parts.append(_section("Top sellers", _table(rows)))
        if d["slow_products"]:
            rows = [[_h(f"{r['item_name']} ({r['unit']})"), _h(f"{int(r['sold_qty'])} sold in 30 days"),
                     _h(f"{int(r['in_stock'])} in stock")] for r in d["slow_products"]]
            parts.append(_section("Slowest movers", _table(rows)))
    if pick("activity") and (d["voids"] or d["discrepancy_deliveries"] or d["stock_counts"]):
        rows = []
        if d["voids"]:
            rows.append([_h(_plural(d["voids"], "voided sale")), _h(_peso(d["void_amount"]))])
        if d["discrepancy_deliveries"]:
            rows.append([_h(f"Damaged or short on {_plural(d['discrepancy_deliveries'], 'delivery', 'deliveries')}"),
                         _h(_plural(d["discrepancy_units"], "unit"))])
        if d["stock_counts"]:
            rows.append([_h("Manual counts done"), _h(str(d["stock_counts"]))])
        parts.append(_section("Activity", _table(rows)))

    if pick("stock") and d["stock_value"]:
        rows = [[_h(f["figure"])] + [_h(v) for v in _stock_value_text(f)] for f in d["stock_value"]]
        parts.append(_section("Stock on hand now", _table(rows)))

    items = attention_items(d)
    if items:
        inner = "".join(f'<div style="font:14px/1.5 {_FONT};color:{_INK};padding:3px 0">• {_h(t)}</div>' for t, _ in items)
        if pick("attention") and base:
            seen, buttons = set(), []
            labels = {"/requests": "Stock requests", "/stock-requests": "Stock requests",
                      "/low-stock": "Low stock", "/inventory": "Inventory", "/stock-count": "Manual count",
                      "/partners/inquiries": "Inquiries", "/credit-purchases": "Credit", "/materials": "Materials"}
            for _, path in items:
                url = _link(base, path)
                if url and url not in seen:
                    seen.add(url)
                    label = next((v for k, v in labels.items() if path.endswith(k)), "Open")
                    buttons.append(_button(url, label))
            inner += f'<div style="padding-top:8px">{"".join(buttons)}</div>'
    else:
        inner = f'<div style="font:14px {_FONT};color:{_GOOD}">Nothing. All clear.</div>'
    parts.append(_section("Needs attention", inner))

    if pick("low_items") and d["low_items"]:
        rows = [[_h(f"{r['item_name']} ({r['unit']})") + f'<div style="font-size:12px;color:{_MUTED}">{_h(r["branch_name"])}</div>',
                 f'<strong style="color:{_BAD}">{r["stock_qty"]}</strong> left'
                 f'<div style="font-size:12px;color:{_MUTED}">reorder at {r["reorder_level"]}</div>']
                for r in d["low_items"]]
        more = d["low_stock"] - len(d["low_items"])
        tail = f'<div style="font:12px {_FONT};color:{_MUTED};padding-top:6px">...and {more} more</div>' if more > 0 else ""
        parts.append(_section("Low stock", _table(rows) + tail))
    if pick("credit") and d["credit_owed"]:
        rows = [[_h(r["buyer"]), _h(_peso(r["owed"]))] for r in d["top_debtors"]]
        today = business_today()
        late = [[_h(r["buyer"]), _h(f"since {r['oldest']:%b %d} ({(today - r['oldest'].date()).days} days)")]
                for r in d["longest_debtors"]]
        inner = (f'<div style="font:12px {_FONT};color:{_MUTED}">Owes the most</div>{_table(rows)}'
                 f'<div style="font:12px {_FONT};color:{_MUTED};padding-top:10px">Waiting longest</div>{_table(late)}')
        parts.append(_section(f"Credit owed: {_peso(d['credit_owed'])}", inner))

    body = "".join(parts)
    return (
        '<!DOCTYPE html><html><body style="margin:0;padding:0;background:' + _PAPER + '">'
        f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:{_PAPER};padding:18px 0">'
        '<tr><td align="center"><table role="presentation" width="600" cellpadding="0" cellspacing="0" '
        f'style="width:100%;max-width:600px;background:#fff;border:1px solid {_LINE};border-radius:8px;overflow:hidden">'
        f'{body}<tr><td style="padding:22px 28px;font:12px {_FONT};color:{_MUTED}">Sent automatically by Heaven &amp; Angel. '
        'Numbers are in Philippine time.</td></tr></table></td></tr></table></body></html>')


# ---------------------------------------------------------------- sending
def _recipients_for(cfg, settings):
    """HQ recipients: the main inbox plus any extra addresses (no repeats)."""
    out = [digest_recipient(cfg)]
    for extra in settings["extra_to"][:MAX_EXTRA_RECIPIENTS]:
        if extra.lower() not in [o.lower() for o in out]:
            out.append(extra)
    return [o for o in out if o]


def report_attachment(kind, today=None):
    """(file name, PDF bytes) of the finished week's, month's or year's report."""
    today = today or business_today()
    if kind == "weekly":
        args = {"week": (today - datetime.timedelta(days=7)).isoformat()}
    elif kind == "monthly":
        args = {"mode": "month", "month": (today.replace(day=1) - datetime.timedelta(days=1)).strftime("%Y-%m")}
    else:
        args = {"year": str(today.year - 1)}
    report = get_report(f"{kind}_summary", parse_report_filters(args), actor_label="Automatic email")
    label = args.get("week") or args.get("month") or args.get("year")
    return f"Heaven and Angel {kind} report {label}.pdf", render_report_pdf(report).getvalue()


def _logo():
    """The header's icon, sent inside the email."""
    with open(_LOGO_PATH, "rb") as f:
        return [(LOGO_CID, f.read())]


def _send_one(cfg, settings, kind, branch_id, to, *, force):
    d = build_digest(kind=kind, branch_id=branch_id)
    if not force and kind == "daily" and settings["skip_quiet"] and not has_activity(d):
        return None, "skipped"
    base = link_base(cfg)
    sections = settings["sections"]
    # The report PDF has profit in it, so only the HQ copy gets it.
    attachments = [report_attachment(kind)] if branch_id is None and kind != "daily" else []
    ok, reason = send_plain_email(to, subject_for(d), render_text(d, sections, base),
                                  html=render_html(d, sections, base), attachments=attachments, images=_logo())
    return ok, reason


def send_digest(*, force=False, kind="daily"):
    """Build and email the summary: HQ first, then each branch manager that has an address.

    Returns (True, note_or_None) or (False, reason). Never raises. A quiet daily summary is skipped
    (still (True, None)) unless `force` (a hand-sent test always sends).
    """
    cfg = current_app.config
    if not digest_configured(cfg):
        return False, "Email isn't set up (MAIL_SERVER, MAIL_DEFAULT_SENDER and a recipient are required)."
    try:
        settings = get_settings()
        if kind == "yearly":     # no summary text for a year, just the report
            name, data = report_attachment(kind)
            return send_plain_email(_recipients_for(cfg, settings), f"Heaven & Angel: {name[:-4]}",
                                    "Last year's report is attached.", attachments=[(name, data)])
        ok, reason = _send_one(cfg, settings, kind, None, _recipients_for(cfg, settings), force=force)
        if ok is False:
            return False, reason
        if ok is None:
            current_app.logger.info("%s summary skipped: nothing to report", kind)
        failed = []
        for b in settings["branches"]:
            if not valid_email(b["email"]):
                continue
            b_ok, b_reason = _send_one(cfg, settings, kind, b["branch_id"], b["email"], force=force)
            if b_ok is False:
                failed.append(b["branch_name"])
                current_app.logger.warning("Summary for %s not sent: %s", b["branch_name"], b_reason)
        if failed:     # HQ's copy went out; do not resend it just because a branch address failed
            return True, "HQ summary sent, but not to: " + ", ".join(failed) + "."
    except Exception:
        current_app.logger.exception("Could not build or send the %s summary", kind)
        return False, "Something went wrong building the summary. See the server log."
    return True, None


def recipient_hint(cfg, settings=None):
    """Masked list of who gets the HQ copy, e.g. 'a***@x.com, b***@y.com'."""
    out = [mask_email(digest_recipient(cfg))]
    for extra in (settings or {}).get("extra_to", [])[:MAX_EXTRA_RECIPIENTS]:
        m = mask_email(extra)
        if m not in out:
            out.append(m)
    return ", ".join(o for o in out if o)


def sent_to_text(cfg):
    """For the 'Send one now' message: who it went to, masked."""
    settings = get_settings()
    text = recipient_hint(cfg, settings)
    n = sum(1 for b in settings["branches"] if valid_email(b["email"]))
    return text + (f" and {_plural(n, 'branch manager')}" if n else "")


# ---------------------------------------------------------------- scheduler
def _due(kind, s, today):
    """Is this summary due and not yet sent today? Weekly = Monday, monthly = the 1st."""
    if kind == "daily":
        return s["auto"] and s["last"] != today.isoformat()
    if kind == "weekly":
        return s["auto"] and s["weekly"] and today.weekday() == 0 and s["weekly_last"] != today.isoformat()
    if kind == "yearly":
        return (s["auto"] and s["yearly"] and (today.month, today.day) == (1, 1)
                and s["yearly_last"] != today.isoformat())
    return s["auto"] and s["monthly"] and today.day == 1 and s["monthly_last"] != today.isoformat()


def _mark_sent(kind, today):
    key = {"daily": "digest_last", "weekly": "digest_weekly_last", "monthly": "digest_monthly_last",
           "yearly": "digest_yearly_last"}[kind]
    appsettings.set_many({key: today.isoformat()})


def _tick(app):
    with app.app_context():
        if not digest_configured(app.config):
            return
        s = get_settings()
        now = business_now()
        today = now.date()
        if not s["auto"] or now.hour < s["hour"]:
            return
        if not any(_due(k, s, today) for k in KINDS):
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
            s = get_settings()
            for kind in KINDS:
                if not _due(kind, s, today):
                    continue
                ok, reason = send_digest(kind=kind)
                if ok:
                    _mark_sent(kind, today)
                    _last_failure["at"] = None
                    app.logger.info("%s summary sent", kind.capitalize())
                else:
                    _last_failure["at"] = now
                    app.logger.warning("%s summary not sent: %s", kind.capitalize(), reason)
                    break
        finally:
            cur = conn.cursor()
            cur.execute("SELECT RELEASE_LOCK('ha_daily_digest')")
            cur.fetchone()
            cur.close()


def start_scheduler(app):
    """Start the background thread that sends the summaries."""
    def loop():
        time.sleep(60)
        while True:
            try:
                _tick(app)
            except Exception:
                app.logger.exception("Daily summary tick failed")
            time.sleep(_TICK_SECONDS)

    threading.Thread(target=loop, name="daily-digest", daemon=True).start()
