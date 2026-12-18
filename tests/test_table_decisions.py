"""Guard: a new table cannot be added without deciding what backup, restore and Clear data do with it.

Reads schema.sql only (no database). If this fails, follow CLAUDE.md sections 7 and 8, then record the decision.
"""
import re
from pathlib import Path

import pytest

from heaven_angel.routes.admin.clear_data import CLEAR_DATA_KEEP_TABLES
from heaven_angel.services.backup import EMPTY_IF_MISSING, PRESERVE_ON_RESTORE

SCHEMA = Path(__file__).resolve().parent.parent / "schema.sql"

# Decided on purpose: dumped by backup, restored as is, wiped by "Clear data".
# Add a table here ONLY after reading CLAUDE.md sections 7 and 8 and deciding.
DECIDED_PLAIN = {
    "ai_stock_draft_items",
    "ai_stock_drafts",
    "batch_formula_materials",
    "branch_inventory",
    "branches",
    "bulk_batch_materials",
    "bulk_batches",
    "bulk_rate_settings",
    "cogs_logs",
    "material_restock_events",
    "material_usage_logs",
    "package_items",
    "packages",
    "partner_inquiries",
    "partner_inquiry_items",
    "partner_investments",
    "partners",
    "production_logs",
    "products",
    "raw_materials",
    "sale_batch_usage",
    "sale_voids",
    "sales",
    "stock_movement_logs",
    "stock_request_items",
    "stock_request_shipment_items",
    "stock_request_shipments",
    "stock_requests",
    "suppliers",
    "unit_cogs_settings",
    "unit_formula_items",
    "users",
}


def _schema_tables():
    """Every table schema.sql creates."""
    text = SCHEMA.read_text(encoding="utf-8")
    return set(re.findall(r"CREATE TABLE IF NOT EXISTS\s+`?(\w+)`?", text))


@pytest.mark.no_db
def test_every_table_has_a_backup_and_clear_data_decision():
    """A table missing from every list below was added without the CLAUDE.md section 7/8 decisions."""
    decided = DECIDED_PLAIN | set(PRESERVE_ON_RESTORE) | set(EMPTY_IF_MISSING) | set(CLEAR_DATA_KEEP_TABLES)
    undecided = sorted(_schema_tables() - decided)
    assert not undecided, (
        f"New table(s) {undecided}: decide backup/restore (PRESERVE_ON_RESTORE, EMPTY_IF_MISSING in "
        "services/backup.py), Clear data (CLEAR_DATA_KEEP_TABLES), the self-heal in batch_formulas.py, "
        "reports and Halo; then add the name to DECIDED_PLAIN here. See CLAUDE.md sections 1, 2, 7, 8."
    )


@pytest.mark.no_db
def test_decided_plain_has_no_stale_names():
    """Renamed or removed tables must leave DECIDED_PLAIN too."""
    assert not sorted(DECIDED_PLAIN - _schema_tables())
