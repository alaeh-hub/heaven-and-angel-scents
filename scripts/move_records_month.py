"""Make late-logged records really belong to a month: production, costs and sales.

Use it when a whole month of work was typed in during the next month, so the next month's
Monthly report (Sales, Cost, Net profit) shows it instead of staying at 0. Every record dated
on or after the 1st of the following month is moved to the last day of --month (noon).
Records already inside the month are left alone. Run it on the server, after a backup, ONCE:

    python scripts/move_records_month.py --month 2026-11            # report only
    python scripts/move_records_month.py --month 2026-11 --apply    # do it

--until YYYY-MM-DD (optional, exclusive) stops at a date, so real later records are kept:
    python scripts/move_records_month.py --month 2026-11 --until 2026-12-10 --apply

Moved: production runs, their cost of goods and stock movement dates, material usage, mixed
batches, sales (sold date) and Closed package orders.
Not moved: material and scent oil purchase dates (they are entered with their own date),
quantities, prices, users, products, the entry time of a sale, or the Admin Log.
Everything moved lands on the last day of the month, so the Daily view shows it on that day.
"""
import argparse
import datetime
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

# (label, table, date column, extra condition)
TARGETS = [
    ("production runs", "production_logs", "produced_at", ""),
    ("cost of goods rows", "cogs_logs", "created_at", ""),
    ("material usage rows", "material_usage_logs", "created_at", ""),
    ("stock movements (production)", "stock_movement_logs", "created_at", "movement_type = 'PRODUCTION'"),
    ("mixed batches", "bulk_batches", "created_at", ""),
    ("sales", "sales", "sold_at", ""),
    ("closed package orders", "partner_inquiries", "closed_at", "status = 'Closed'"),
]


def month_bounds(month):
    """(first day of next month, noon on the last day of the month) for 'YYYY-MM'."""
    first = datetime.datetime.strptime(month, "%Y-%m")
    nxt = (first.replace(day=28) + datetime.timedelta(days=4)).replace(day=1)
    return nxt, (nxt - datetime.timedelta(days=1)).replace(hour=12)


def _where(col, extra, until):
    sql = f"{col} >= %s"
    if until:
        sql += f" AND {col} < %s"
    return f"{sql} AND {extra}" if extra else sql


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--month", required=True, help="the month the work was really done, YYYY-MM")
    ap.add_argument("--until", help="only move records before this date, YYYY-MM-DD (optional)")
    ap.add_argument("--apply", action="store_true", help="make the change (otherwise only report)")
    args = ap.parse_args()
    since, when = month_bounds(args.month)
    until = args.until
    params = (since, until) if until else (since,)

    from heaven_angel.app import create_app
    from heaven_angel.db import query, transaction
    with create_app().app_context():
        window = f"on or after {since:%Y-%m-%d}" + (f" and before {until}" if until else "")
        print(f"Records dated {window} would be moved to {when:%Y-%m-%d %H:%M}:")
        total = 0
        for label, table, col, extra in TARGETS:
            row = query(f"SELECT COUNT(*) AS n FROM {table} WHERE {_where(col, extra, until)}", params, fetchone=True)
            total += int(row["n"])
            print(f"  {label:<32}{int(row['n'])}")
        if not args.apply:
            print("Report only. Add --apply to make the change.")
            return
        if not total:
            print("Nothing to move.")
            return
        if input("Type YES to apply: ").strip() != "YES":
            print("Cancelled.")
            return
        with transaction() as conn:
            cur = conn.cursor()
            for _label, table, col, extra in TARGETS:
                cur.execute(f"UPDATE {table} SET {col} = %s WHERE {_where(col, extra, until)}", (when, *params))
            cur.close()
        print("Done.")


if __name__ == "__main__":
    main()
