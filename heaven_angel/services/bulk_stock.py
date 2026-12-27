"""Bulk mL held by branches: sent from HQ's batches and received.

A branch's mL is kept per HQ batch (branch_bulk_stock), so its cost stays known. Branches
do not sell it yet (docs/PENDING.md). Bulk is sold and requested under the
'<code>-BULK' key of the sale_catalog view; it never sits in branch_inventory.
"""
import decimal

from heaven_angel.db import TransactionAborted, query

SUFFIX = "-BULK"


def is_bulk(sku):
    """True for a '<code>-BULK' key, the mL form of a scent."""
    return (sku or "").endswith(SUFFIX)


def code_of(sku):
    """The product code behind a bulk key (A1-BULK is A1)."""
    return sku[:-len(SUFFIX)]


def requestable_rows():
    """Scents a branch can ask for by the mL: those HQ has bulk of right now."""
    rows = query(
        """SELECT c.sku, c.item_name, c.variant, c.unit, r.rate_per_ml AS price
           FROM sale_catalog c
           JOIN (SELECT base_code, SUM(remaining_ml) AS ml FROM bulk_batches
                 WHERE base_code IS NOT NULL GROUP BY base_code) b ON CONCAT(b.base_code, '-BULK') = c.sku
           JOIN bulk_rate_settings r ON r.id = 1
           WHERE c.unit = 'BULK' AND b.ml >= 1 ORDER BY LEFT(c.sku, 1), CAST(SUBSTRING(c.sku, 2) AS UNSIGNED), c.sku""")
    return rows


def branch_rows(branch_id):
    """A branch's own mL per scent, shaped like its stock rows on Record Sale."""
    return query(
        """SELECT c.sku, c.item_name, c.variant, c.category, c.unit, c.price,
                  CAST(FLOOR(SUM(s.ml)) AS SIGNED) AS stock_qty
           FROM branch_bulk_stock s
           JOIN bulk_batches b ON b.batch_id = s.batch_id
           JOIN sale_catalog c ON c.sku = CONCAT(b.base_code, '-BULK')
           WHERE s.branch_id = %s
           GROUP BY c.sku, c.item_name, c.variant, c.category, c.unit, c.price
           HAVING stock_qty >= 1 ORDER BY LEFT(c.sku, 1), CAST(SUBSTRING(c.sku, 2) AS UNSIGNED), c.sku""",
        (branch_id,))


def _take(batches, ml, what):
    """Split `ml` over batches oldest first; [(batch, amount)] or a message if short."""
    have = sum((b["ml"] for b in batches), decimal.Decimal("0"))
    if have < ml:
        raise TransactionAborted(f"Not enough {what}: need {ml:g} mL, have {have:g} mL.")
    left, taken = decimal.Decimal(ml), []
    for batch in batches:
        if left <= 0:
            break
        amount = min(batch["ml"], left)
        if amount > 0:
            taken.append((batch, amount))
            left -= amount
    return taken


def send_from_hq(cur, *, shipment_item_id, sku, ml):
    """Take a shipment line's mL out of HQ's batches and remember which batches."""
    cur.execute(
        """SELECT batch_id, remaining_ml AS ml FROM bulk_batches
           WHERE base_code = %s AND remaining_ml > 0 ORDER BY created_at, batch_id FOR UPDATE""",
        (code_of(sku),))
    for batch, amount in _take(cur.fetchall(), ml, f"{code_of(sku)} bulk at the Main Warehouse"):
        cur.execute("UPDATE bulk_batches SET remaining_ml = remaining_ml - %s WHERE batch_id = %s",
                    (amount, batch["batch_id"]))
        cur.execute("INSERT INTO shipment_bulk_batches (shipment_item_id, batch_id, ml) VALUES (%s, %s, %s)",
                    (shipment_item_id, batch["batch_id"], amount))


def give_to_branch(cur, *, branch_id, batch_id, ml):
    """Add mL of one batch to a branch's stock."""
    cur.execute(
        """INSERT INTO branch_bulk_stock (branch_id, batch_id, ml) VALUES (%s, %s, %s)
           ON DUPLICATE KEY UPDATE ml = ml + VALUES(ml)""",
        (branch_id, batch_id, ml))


def receive(cur, *, branch_id, shipment_item_id, ml):
    """Put the received part of a shipment line into the branch's stock; the rest is lost."""
    cur.execute(
        """SELECT x.batch_id, x.ml FROM shipment_bulk_batches x JOIN bulk_batches b ON b.batch_id = x.batch_id
           WHERE x.shipment_item_id = %s ORDER BY b.created_at, b.batch_id""",
        (shipment_item_id,))
    for batch, amount in _take(cur.fetchall(), ml, "mL on this shipment"):
        give_to_branch(cur, branch_id=branch_id, batch_id=batch["batch_id"], ml=amount)

