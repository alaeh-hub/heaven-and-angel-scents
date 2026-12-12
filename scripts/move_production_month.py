"""Move production logged late into the month it was really made.

Bottles for November were logged in December, so the monthly report counted them in December.
This changes the date of those production runs (and their cost of goods and stock movement
records) to the last day of the month you give, so every report asks November and gets them.
Run it on the server (it uses the app's database):

    python scripts/move_production_month.py --month 2026-11 --since 2026-12-01            # report only
    python scripts/move_production_month.py --month 2026-11 --since 2026-12-01 --apply    # do it

--since is the first day of the wrong month: only runs logged on or after it are moved.
Apply ONCE, after a backup. Stock quantities do not change, only the dates.
"""
import argparse
import datetime
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))


def target_date(month):
    """Noon on the last day of 'YYYY-MM'."""
    first = datetime.datetime.strptime(month, "%Y-%m")
    nxt = (first.replace(day=28) + datetime.timedelta(days=4)).replace(day=1)
    return (nxt - datetime.timedelta(days=1)).replace(hour=12)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--month", required=True, help="the month the bottles were made, YYYY-MM")
    ap.add_argument("--since", required=True, help="move runs logged on or after this date, YYYY-MM-DD")
    ap.add_argument("--apply", action="store_true", help="make the change (otherwise only report)")
    args = ap.parse_args()
    when, since = target_date(args.month), args.since

    from heaven_angel.app import create_app
    from heaven_angel.db import query, transaction
    with create_app().app_context():
        runs = query(
            "SELECT COUNT(*) AS n, COALESCE(SUM(qty_produced), 0) AS q FROM production_logs WHERE produced_at >= %s",
            (since,), fetchone=True)
        print(f"{runs['n']} production run(s), {int(runs['q'])} bottle(s), logged on or after {since}.")
        print(f"They would be dated {when:%Y-%m-%d %H:%M}.")
        if not args.apply:
            print("Report only. Add --apply to make the change.")
            return
        if input("Type YES to apply: ").strip() != "YES":
            print("Cancelled.")
            return
        with transaction() as conn:
            cur = conn.cursor()
            cur.execute("UPDATE production_logs SET produced_at = %s WHERE produced_at >= %s", (when, since))
            cur.execute("UPDATE cogs_logs SET created_at = %s WHERE created_at >= %s AND production_log_id IS NOT NULL",
                        (when, since))
            cur.execute("UPDATE stock_movement_logs SET created_at = %s "
                        "WHERE movement_type = 'PRODUCTION' AND created_at >= %s", (when, since))
            cur.close()
        print("Done.")


if __name__ == "__main__":
    main()
