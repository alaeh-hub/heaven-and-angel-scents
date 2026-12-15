"""Backup CSV cells that start like a formula are neutralised; the .sql keeps the exact text."""
from heaven_angel.services.backup import _csv_cell


def test_formula_looking_text_gets_a_quote():
    for text in ("=1+1", "+1", "-1", "@SUM(A1)", "\tx"):
        assert _csv_cell(text) == "'" + text


def test_normal_values_are_unchanged():
    assert _csv_cell("Juan") == "Juan"
    assert _csv_cell(5) == 5
    assert _csv_cell(None) == ""
