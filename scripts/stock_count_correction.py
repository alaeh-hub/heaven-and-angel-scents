"""Console for fixing a stock count when the system and the physical count differ.

    python scripts/stock_count_correction.py

It asks what you want to change (1 bottle, 2 material, 3 scent oil, 4 bulk batch), lists
everything of that kind with its stock, asks which one and what you counted, shows the change,
and only changes anything after you type YES. Then it asks if you want another change.
Run it in the dev copy (see docs/PRODUCTION.md), after a backup.

It ONLY updates the current stock number (up or down). It never touches money: costs, prices,
capital, production records, restocks and batch costs stay exactly as they are.

  bottle    sets that branch's stock and writes an ADJUSTMENT movement log dated now.
  material  sets the material's stock.
  scent oil sets the scent oil's stock (mL).
  bulk      sets the mL left in one batch (cannot be more than the batch's original volume).

Because the change is dated now, past months are not affected (bottle month-end stock reads
the movement log). Every correction is written to the Admin Log and to
docs/private/stock_corrections.log (git-ignored). The Admin Log in dev is NOT carried to the
server on restore; the movement log is.
"""
import datetime
import decimal
import os
import sys

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, ROOT)

D = decimal.Decimal
LOCAL_LOG = os.path.join(ROOT, "docs", "private", "stock_corrections.log")


class Problem(Exception):
    """Something the person can fix by choosing differently; the message is shown as is."""


class _Rollback(Exception):
    """Raised on purpose to undo the preview pass."""


def change_for(system, counted):
    """counted - system; Problem when there is nothing to change."""
    delta = D(counted) - D(system)
    if delta == 0:
        raise Problem("The count is the same as the system. No change needed.")
    return delta


def record(cur, kind, target, details):
    """Admin Log row plus one line in the local, git-ignored log file."""
    cur.execute("INSERT INTO admin_actions (actor_username, action, target, details) VALUES (%s, %s, %s, %s)",
                ("script", "stock_count_correction", target[:120], details[:255]))
    os.makedirs(os.path.dirname(LOCAL_LOG), exist_ok=True)
    with open(LOCAL_LOG, "a", encoding="utf-8") as fh:
        fh.write(f"{datetime.datetime.now():%Y-%m-%d %H:%M}  {kind}  {target}  {details}\n")


# ---- the four kinds: each takes the cursor and a choice, prints the change, and returns
# ---- (delta, apply) where apply() makes it. Only the stock number is ever written.

def fix_bottle(cur, branch, sku, counted):
    cur.execute("SELECT stock_qty FROM branch_inventory WHERE branch_id = %s AND sku = %s FOR UPDATE", (branch, sku))
    inv = cur.fetchone()
    if not inv:
        raise Problem(f"No stock row for {sku} at branch {branch}.")
    system, counted = int(inv["stock_qty"]), int(counted)
    delta = change_for(system, counted)
    print(f"{sku}: system {system}, counted {counted}, change {delta:+g} pcs.")

    def apply():
        cur.execute("UPDATE branch_inventory SET stock_qty = %s WHERE branch_id = %s AND sku = %s",
                    (counted, branch, sku))
        cur.execute("""INSERT INTO stock_movement_logs (branch_id, sku, change_qty, movement_type, notes,
                       before_qty, after_qty) VALUES (%s, %s, %s, 'ADJUSTMENT', %s, %s, %s)""",
                    (branch, sku, int(delta), f"Stock count correction: {system} -> {counted}", system, counted))
        record(cur, "bottle", sku, f"{system} -> {counted} pcs (branch {branch})")
    return delta, apply


def fix_material(cur, material_id, counted):
    cur.execute("SELECT material_name, unit, stock_qty FROM raw_materials WHERE material_id = %s FOR UPDATE",
                (material_id,))
    m = cur.fetchone()
    if not m:
        raise Problem("That material no longer exists.")
    system, counted = D(m["stock_qty"]), D(counted)
    delta = change_for(system, counted)
    print(f"{m['material_name']}: system {system:g}, counted {counted:g}, change {delta:+g} {m['unit']}.")

    def apply():
        cur.execute("UPDATE raw_materials SET stock_qty = %s WHERE material_id = %s", (counted, material_id))
        record(cur, "material", m["material_name"], f"{system:g} -> {counted:g} {m['unit']}")
    return delta, apply


def fix_oil(cur, code, counted):
    cur.execute("SELECT scent_name, stock_qty FROM scent_oils WHERE base_code = %s FOR UPDATE", (code,))
    o = cur.fetchone()
    if not o:
        raise Problem("That scent oil no longer exists.")
    system, counted = D(o["stock_qty"]), D(counted)
    delta = change_for(system, counted)
    print(f"{o['scent_name']} oil ({code}): system {system:g}, counted {counted:g}, change {delta:+g} mL.")

    def apply():
        cur.execute("UPDATE scent_oils SET stock_qty = %s WHERE base_code = %s", (counted, code))
        record(cur, "oil", f"{code} oil", f"{system:g} -> {counted:g} mL")
    return delta, apply


def fix_bulk(cur, batch_id, counted):
    cur.execute("SELECT batch_code, scent_name, remaining_ml, total_volume_ml + moved_ml AS capacity FROM bulk_batches "
                "WHERE batch_id = %s FOR UPDATE", (batch_id,))
    b = cur.fetchone()
    if not b:
        raise Problem("That batch no longer exists.")
    system, counted = D(b["remaining_ml"]), D(counted)
    if counted > D(b["capacity"]):
        raise Problem(f"That is more than the whole batch ({D(b['capacity']):g} mL).")
    delta = change_for(system, counted)
    label = b["batch_code"] or f"batch #{batch_id}"
    print(f"{label} ({b['scent_name']}): system {system:g} mL, counted {counted:g}, change {delta:+g} mL.")
    print("  Note: past months' bulk stock reads from the batch, so it will show this change too.")

    def apply():
        cur.execute("UPDATE bulk_batches SET remaining_ml = %s WHERE batch_id = %s", (counted, batch_id))
        record(cur, "bulk", label, f"{system:g} -> {counted:g} mL")
    return delta, apply


# ---- the console

def ask(prompt):
    return input(prompt).strip()


def pick(rows, line, what):
    """Show a numbered list and return the chosen row, or None to go back."""
    for i, row in enumerate(rows, 1):
        print(f"  {i:>3}. {line(row)}")
    while True:
        raw = ask(f"Number of the {what} (Enter to go back): ")
        if not raw:
            return None
        if raw.isdigit() and 1 <= int(raw) <= len(rows):
            return rows[int(raw) - 1]
        print("  Not on the list, try again.")


def choose_bottle(query):
    needle = ask("Part of the SKU to search, e.g. A1 (Enter for all): ").upper()
    rows = query("""SELECT bi.branch_id, b.branch_name, bi.sku, bi.stock_qty
                    FROM branch_inventory bi JOIN branches b ON b.branch_id = bi.branch_id
                    WHERE bi.sku LIKE %s
                    ORDER BY bi.sku, b.is_hq DESC, b.branch_name""", (f"%{needle}%",))
    if not rows:
        print("  No bottles match that.")
        return None
    row = pick(rows, lambda r: f"{r['sku']:<14}{r['branch_name']:<24}{r['stock_qty']} pcs", "bottle")
    return (fix_bottle, (row["branch_id"], row["sku"]), True) if row else None


def choose_material(query):
    rows = query("SELECT material_id, material_name, unit, stock_qty FROM raw_materials ORDER BY material_name")
    row = pick(rows, lambda r: f"{r['material_name']:<38}{D(r['stock_qty']):g} {r['unit']}", "material")
    return (fix_material, (row["material_id"],), False) if row else None


def choose_oil(query):
    rows = query("SELECT base_code, scent_name, stock_qty FROM scent_oils ORDER BY base_code")
    row = pick(rows, lambda r: f"{r['base_code']:<8}{r['scent_name']:<38}{D(r['stock_qty']):g} mL", "scent oil")
    return (fix_oil, (row["base_code"],), False) if row else None


def choose_bulk(query):
    rows = query("""SELECT batch_id, batch_code, scent_name, remaining_ml, created_at FROM bulk_batches
                    ORDER BY created_at DESC, batch_id DESC""")
    row = pick(rows, lambda r: f"{(r['batch_code'] or '#' + str(r['batch_id'])):<14}{r['scent_name']:<38}"
                               f"{D(r['remaining_ml']):g} mL left  ({r['created_at']:%Y-%m-%d})", "batch")
    return (fix_bulk, (row["batch_id"],), False) if row else None


MENU = [("Bottle", choose_bottle), ("Material", choose_material),
        ("Scent oil", choose_oil), ("Bulk batch", choose_bulk)]


def run_once(query, transaction):
    """One correction: choose, preview, confirm, apply. Returns False when the person quits."""
    print("\nWhat do you want to change?")
    for i, (name, _) in enumerate(MENU, 1):
        print(f"  {i}. {name}")
    print("  0. Quit")
    raw = ask("Choose: ")
    if raw == "0":
        return False
    if not (raw.isdigit() and 1 <= int(raw) <= len(MENU)):
        print("Please type one of the numbers above.")
        return True
    print()
    chosen = MENU[int(raw) - 1][1](query)
    if not chosen:
        return True
    fix, key, whole = chosen
    try:
        counted = D(ask("What did you count (the real stock now)? "))
    except decimal.InvalidOperation:
        print("That is not a number.")
        return True
    if counted < 0 or (whole and counted != counted.to_integral_value()):
        print("Use a whole number, zero or more." if whole else "Use a number, zero or more.")
        return True

    # Pass 1: show what would change, then undo it.
    try:
        with transaction() as conn:
            cur = conn.cursor(dictionary=True)
            fix(cur, *key, counted)
            cur.close()
            raise _Rollback
    except _Rollback:
        pass
    except Problem as err:
        print(f"  {err}")
        return True
    print("\nOnly the stock number changes. Costs, prices and capital stay as they are.")
    if ask("Type YES to apply (anything else cancels): ") != "YES":
        print("Cancelled, nothing changed.")
        return True

    # Pass 2: do it, in one transaction.
    try:
        with transaction() as conn:
            cur = conn.cursor(dictionary=True)
            _, apply = fix(cur, *key, counted)
            apply()
            cur.close()
    except Problem as err:
        print(f"  {err}")
        return True
    print("Done. Refresh any open pages to see it.")
    return True


def main():
    from heaven_angel.app import create_app
    from heaven_angel.db import query, transaction
    with create_app().app_context():
        print("Stock count correction. Nothing changes until you type YES.")
        while run_once(query, transaction):
            if ask("\nDo you want another change? (y/n): ").lower() not in ("y", "yes"):
                break
        print("Bye.")


if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        print("\nStopped, nothing more was changed.")
