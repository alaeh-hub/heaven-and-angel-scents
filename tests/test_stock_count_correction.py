"""The stock count correction script only works out the stock change; it never touches money."""
import os
import sys
from decimal import Decimal as D

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts"))

import stock_count_correction as scc  # noqa: E402


def test_change_is_counted_minus_system():
    assert scc.change_for(10, 5) == D("-5")
    assert scc.change_for(D("250.000"), D("260")) == D("10")


def test_same_count_is_refused():
    with pytest.raises(scc.Problem):
        scc.change_for(10, 10)


def test_script_has_no_cost_writes():
    src = open(scc.__file__, encoding="utf-8").read()
    for table in ("cogs_logs", "production_logs", "material_restock_events", "scent_oil_restocks"):
        assert f"UPDATE {table}" not in src and f"DELETE FROM {table}" not in src
