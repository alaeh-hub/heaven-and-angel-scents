"""Dropdown and date-picker lists float over the page, so no card or table can clip them."""
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
JS = (ROOT / "static" / "js" / "app" / "form-controls.js").read_text(encoding="utf-8")
CSS = (ROOT / "static" / "css" / "style.css").read_text(encoding="utf-8")


@pytest.mark.no_db
def test_select_lists_always_float():
    assert "const floating = true;" in JS
    assert "positionInCard" not in JS


@pytest.mark.no_db
def test_datalist_lists_float():
    assert JS.count("cs-panel-floating") >= 2


@pytest.mark.no_db
def test_floating_panel_sits_above_dialogs():
    block = CSS.split(".cs-panel.cs-panel-floating {", 1)[1].split("}", 1)[0]
    assert "position: fixed" in block
    assert "z-index: 10001" in block
