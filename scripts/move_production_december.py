"""Ready-made version of move_production_month.py for December 2026.

Use it when December bottles were logged in January, so the December report is empty.
It moves every production run logged on or after 2027-01-01 to 2026-12-31 (and their cost of
goods and stock movement dates). Run it on the server, after a backup, ONCE:

    python scripts/move_production_december.py            # report only
    python scripts/move_production_december.py --apply    # do it

Do not run it before January 2027 has real runs you want to keep in January: it moves ALL runs
logged on or after 2027-01-01. Stock quantities do not change, only the dates.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import move_production_month  # noqa: E402

if __name__ == "__main__":
    sys.argv = [sys.argv[0], "--month", "2026-12", "--since", "2027-01-01", *sys.argv[1:]]
    move_production_month.main()
