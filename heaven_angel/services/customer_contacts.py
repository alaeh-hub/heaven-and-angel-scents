"""HQ-only phone and note kept per customer name (table customer_contacts).

Shared by the admin Customers page, the Customers report and the Halo
get_customers tool so all three read the same data. Branch accounts never
see these fields.
"""
from heaven_angel.db import execute, query


def ensure_customer_contacts():
    """Create the table if a restored older backup left it out (schema.sql section 61)."""
    execute(
        """CREATE TABLE IF NOT EXISTS customer_contacts (
               customer_name VARCHAR(120) NOT NULL PRIMARY KEY,
               phone VARCHAR(40) NULL,
               notes VARCHAR(255) NULL,
               updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
           ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""")


def load_contacts():
    """{lower-cased customer name: {"phone": ..., "notes": ...}}"""
    ensure_customer_contacts()
    return {c["customer_name"].lower(): c
            for c in query("SELECT customer_name, phone, notes FROM customer_contacts")}
