"""Table tools (numbered pages, Export CSV, Columns, Select, row click, copy, undo) stay wired in."""
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
TABLES = (ROOT / "static" / "js" / "app" / "tables.js").read_text(encoding="utf-8")
ROW = (ROOT / "static" / "js" / "app" / "row-tools.js").read_text(encoding="utf-8")
SCRIPTS = (ROOT / "templates" / "_app_scripts.html").read_text(encoding="utf-8")


@pytest.mark.no_db
def test_row_tools_script_is_loaded_after_tables():
    assert SCRIPTS.index("js/app/tables.js") < SCRIPTS.index("js/app/row-tools.js")


@pytest.mark.no_db
def test_smart_tables_get_tools_and_paging():
    for name in ("addTableTools(", "addBulkSelect(", "renderPageNumbers(", "PAGE_SIZES"):
        assert name in TABLES


@pytest.mark.no_db
def test_csv_cells_cannot_run_as_formulas():
    assert "csvCell" in TABLES and "\"'\"" in TABLES


@pytest.mark.no_db
def test_row_tools_handlers():
    for name in ("data-row-primary", "[data-copy]", "form.dataset.undo"):
        assert name in ROW


@pytest.mark.no_db
def test_bulk_mark_paid_uses_the_single_settle_route():
    for who in ("admin", "branch"):
        html = (ROOT / "templates" / who / "credit_purchases.html").read_text(encoding="utf-8")
        assert "data-bulk-action=\"Mark paid\"" in html
        assert f"url_for('{who}.settle_credit_buyer')" in html and "data-bulk-form" in html


@pytest.mark.no_db
def test_page_bar_keeps_a_fixed_width():
    """Page numbers use fixed slots and the fit measures every row, so paging never shifts the bar."""
    assert "const SLOTS = 7;" in TABLES
    assert "const everyRow" in TABLES


@pytest.mark.no_db
@pytest.mark.parametrize("name", ("audit_log", "login_activity"))
def test_newer_older_pager_keeps_older_on_the_right(name):
    html = (ROOT / "templates" / "admin" / f"{name}.html").read_text(encoding="utf-8")
    assert "Older</a>\n    {% else %}<span></span>{% endif %}" in html.replace("\r\n", "\n")


@pytest.mark.no_db
def test_shared_animations_load_first_and_respect_reduced_motion():
    fx = (ROOT / "static" / "js" / "app" / "fx.js").read_text(encoding="utf-8")
    assert SCRIPTS.index("js/app/fx.js") < SCRIPTS.index("js/app/tables.js")
    assert "prefers-reduced-motion: reduce" in fx
    for name in ("menuIn", "menuOut", "rowsIn", "cellsIn", "pop", "slideIn", "countdown", "countTo"):
        assert name + "(" in fx
    assert "window.HAFx" in TABLES and "window.HAFx" in ROW


@pytest.mark.no_db
def test_one_shared_tooltip_replaces_css_bubbles():
    tip = (ROOT / "static" / "js" / "app" / "tooltips.js").read_text(encoding="utf-8")
    css = (ROOT / "static" / "css" / "style.css").read_text(encoding="utf-8")
    for source in ("data-tip", "title", "aria-label", "textOverflow"):
        assert source in tip
    assert "js/app/tooltips.js" in SCRIPTS
    assert "[data-tip]::after" not in css  # the old clippable CSS bubbles stay gone
    assert ".ha-tip.is-on" in css
