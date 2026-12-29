"""Shared filters for the long list pages (sales history, inventory log, admin log).

The filters live in the URL (GET), so a filtered view can be bookmarked or shared.
Everything is parameterised; nothing from the URL is put into SQL text.
"""
from datetime import date, timedelta


def _parse_date(raw):
    try:
        day = date.fromisoformat((raw or "").strip())
    except ValueError:
        return None
    return day if 2000 <= day.year <= 2100 else None   # the year 9999 would overflow "next day"


def read_filters(args, choices=None):
    """Read from/to/q plus any `choices` ({name: allowed values}) from request.args.

    Returns a dict with the cleaned values ("" when unset) and `active` (True if
    any filter is on).
    """
    start = _parse_date(args.get("from"))
    end = _parse_date(args.get("to"))
    if start and end and start > end:
        start, end = end, start
    out = {
        "from": start.isoformat() if start else "",
        "to": end.isoformat() if end else "",
        "q": (args.get("q") or "").strip()[:80],
        "_start": start, "_end": end,
    }
    for name, allowed in (choices or {}).items():
        value = (args.get(name) or "").strip()
        out[name] = value if value in allowed else ""
    out["active"] = any(out[k] for k in ("from", "to", "q", *(choices or {}).keys()))
    return out


def date_sql(column, f):
    """` AND column >= start AND column < end + 1 day` for whichever bounds are set."""
    sql, params = "", []
    if f["_start"]:
        sql += f" AND {column} >= %s"
        params.append(f["_start"])
    if f["_end"]:
        sql += f" AND {column} < %s"
        params.append(f["_end"] + timedelta(days=1))
    return sql, params


def like_sql(columns, f):
    """` AND (c1 LIKE %s OR c2 LIKE %s ...)` for the free-text box, or nothing."""
    if not f["q"]:
        return "", []
    needle = "%" + f["q"].replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    return " AND (" + " OR ".join(f"{c} LIKE %s" for c in columns) + ")", [needle] * len(columns)
