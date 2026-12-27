"""Guards for the UI polish pass: one name per thing, one search box, sizes from tokens, Halo in the top bar."""
import re
from pathlib import Path

import pytest

from heaven_angel.utils import place_name

ROOT = Path(__file__).resolve().parent.parent
pytestmark = pytest.mark.no_db


def _read(*parts):
    """One project file as text."""
    return ROOT.joinpath(*parts).read_text(encoding="utf-8")


def _templates():
    """Every template with its path."""
    return [(p.relative_to(ROOT).as_posix(), p.read_text(encoding="utf-8")) for p in (ROOT / "templates").rglob("*.html")]


def test_profit_and_the_warehouse_have_one_name_each():
    """No page or report says net profit, Main Branch or HQ Warehouse."""
    code = [(p.name, p.read_text(encoding="utf-8")) for p in (ROOT / "heaven_angel" / "services").rglob("*.py")]
    for name, text in _templates() + code:
        assert not re.search(r"net profit(?! figure)", text, re.I), name
        assert "Main Branch" not in text and "HQ Warehouse" not in text, name


def test_place_name_only_changes_the_head_office():
    """The stored head office name is shortened; other values pass through."""
    assert place_name("HQ Main Warehouse") == "Main Warehouse"
    assert place_name("Balayan Branch, HQ Main Warehouse") == "Balayan Branch, Main Warehouse"
    assert place_name("Lipa Branch") == "Lipa Branch"
    assert place_name(None) is None and place_name(5) == 5


def test_branch_names_on_admin_pages_use_the_place_filter():
    """A bare branch name in an admin page would show the stored head office name."""
    for name, text in _templates():
        if name.startswith("templates/admin/"):
            assert not re.search(r"\{\{ \w+\.(last_)?branch_name \}\}", text), name


def test_halo_opens_from_the_top_bar():
    """The Halo button is inside the top bar, before the notification bell."""
    base = _read("templates", "base.html")
    assert base.index('class="topbar-right"') < base.index('id="haloFabBtn"') < base.index('id="notifWrap"')


def test_pages_with_a_filter_bar_have_one_search_box():
    """The filter bar's search is the table's search too."""
    pages = [(n, t) for n, t in _templates() if "flt.filter_bar(" in t]
    assert len(pages) == 5
    for name, text in pages:
        assert "data-search-from-filter" in text and "smart-search-input" not in text, name


def test_search_boxes_have_a_spoken_name():
    """Every table search has an aria-label."""
    for name, text in _templates():
        for tag in re.findall(r'<input[^>]*class="smart-search-input"[^>]*>', text):
            assert "aria-label=" in tag, f"{name}: {tag}"


def test_text_sizes_come_from_tokens():
    """No page or stylesheet writes a text size between 11px and 26px by hand."""
    sheets = [(n, _read("static", "css", n)) for n in ("style.css", "shell.css", "themes.css", "mobile.css")]
    for name, text in sheets + _templates():
        for size, unit in re.findall(r"font-size:\s*([\d.]+)(px|rem)", text):
            px = float(size) * (16 if unit == "rem" else 1)
            assert not 10.9 < px < 26, f"{name}: {size}{unit}"


def test_no_tracked_capital_labels_or_side_stripes_on_reports():
    """Report labels are plain sentence case and the cards have no thick left edge."""
    for name in ("admin/reports.html", "_report_bundle.html"):
        text = _read("templates", *name.split("/"))
        assert "text-transform: uppercase" not in text and "border-left: 4px" not in text, name


def test_units_by_branch_is_a_bar_chart():
    """Branches are separate things, so the chart is bars and never a line."""
    page = _read("templates", "admin", "reports.html")
    chart = page[page.index("charts.branchSales = "):page.index("charts.capital = ")]
    assert "type: 'bar'" in chart and "type: 'line'" not in chart


def test_paged_tables_do_not_scroll_inside_a_box_and_counts_have_real_plurals():
    """The height cap is off for paged tables, and the count line knows batches and branches."""
    css = _read("static", "css", "style.css")
    assert re.search(r"\[data-smart-table\] \.table-wrap\.table-wrap,[^{]*\{\s*max-height: none", css)
    script = _read("static", "js", "app", "tables.js")
    assert "function countWord(" in script and "countWord(countLabel, count)" in script


def test_optional_style_fonts_load_only_when_chosen():
    """The page head no longer asks for four extra font families on every visit."""
    base = _read("templates", "base.html")
    assert "loadStyleFont" in base and not re.search(r"<link[^>]*fonts\.googleapis", base)
    themes = _read("static", "css", "themes.css")
    for style in re.findall(r'html\[data-style="(\w+)"\]\[data-theme="dark"\] \{\n  --font: \'(?:Space|Nunito|Fraunces|Pixelify)', themes):
        assert re.search(rf"\b{style}: ", base), style


def test_column_switch_keeps_its_knob_when_off():
    """The general checkbox tick scales to nothing when unchecked; the switch knob must reset that."""
    css = _read("static", "css", "style.css")
    start = css.index(".tool-menu-row input.tool-switch::after {")
    assert "transform: none;" in css[start:css.index("}", start)]


def test_new_sale_dialog_does_not_scroll_because_of_closed_lists():
    """Closed dropdown lists take no room in any dialog, the New sale one included."""
    css = _read("static", "css", "style.css")
    assert 'div[id$="Overlay"]>.card .cs-select:not(.cs-open)>.cs-panel {' in css


def test_every_page_gets_the_dialog_style_from_the_shared_sheet():
    """A page using the pop-up dialog must not need its own copy of the style."""
    css = _read("static", "css", "style.css")
    assert "\n.pg-overlay {" in css
    assert "position: fixed;" in css[css.index("\n.pg-overlay {"):][:200]


def test_a_mixed_refill_shares_one_typed_price_by_ml(app):
    """The lines of a mix add up to the typed price, centavo for centavo."""
    from decimal import Decimal

    from werkzeug.datastructures import MultiDict

    from heaven_angel.services import sale_entry
    form = MultiDict([("sale_type", "Refill"), ("payment_method", "Cash"), ("mix_sku_a", "A1-BULK"),
                      ("mix_sku_b", "A4-BULK"), ("mix_ml", "85"), ("mix_price", "100")])
    with app.test_request_context():
        sales = sale_entry.parse_sale_order_form(
            form, qty_label="Quantity", sale_type_prompt="x", product_prompt="x")
    amounts = [(s.qty * s.unit_price).quantize(Decimal("0.01")) for s in sales]
    assert sum(amounts) == Decimal("100.00")
    assert amounts == [Decimal("50.59"), Decimal("49.41")]


def test_bottles_and_ml_are_never_added_into_one_number():
    """A delivery can carry both; the screens show them side by side."""
    from heaven_angel.utils import qty_with_ml, unit_label
    assert qty_with_ml(10, 500) == "10 + 500 mL"
    assert qty_with_ml(0, 500) == "500 mL"
    assert qty_with_ml(10, 0) == "10"
    assert unit_label("BULK") == "mL"


def test_freebie_is_offered_for_ml_and_branches_have_no_refill():
    """HQ can give mL away; a branch holds mL but does not refill."""
    hq = (ROOT / "templates/admin/record_sale.html").read_text(encoding="utf-8")
    assert "(kind === 'bottle' || kind === 'loose')" in hq
    branch = (ROOT / "templates/branch/record_sale.html").read_text(encoding="utf-8")
    assert 'data-value="Refill"' not in branch and 'data-value="mix"' not in branch


def test_an_imported_mix_row_keeps_its_one_price(app):
    """'A10+A13' at 111 is one 85ML refill: two bulk lines adding back to exactly 111."""
    from heaven_angel.services.sales_import import _split_mix_row
    row = ("A10+A13", None, 1, 111, "Refill", "Cash", None, "Andrei", None, None, None)
    with app.app_context():
        from heaven_angel.services.sales_import import _parse_row
        lines = _split_mix_row(_parse_row(3, row))
    assert [(x["sku"], x["qty"]) for x in lines] == [("A10-BULK", 43), ("A13-BULK", 42)]
    assert round(sum(x["qty"] * x["unit_price"] for x in lines), 2) == 111
    assert lines[0]["receipt"] == lines[1]["receipt"]


def test_a_new_batch_cannot_be_poured_into_another_scent():
    """Pour into takes only a batch of the same scent that still has mL."""
    from heaven_angel.db import TransactionAborted
    from heaven_angel.routes.admin.production import _pour_new_batch

    class Cursor:
        def execute(self, sql, params=()):
            pass

        def fetchone(self):
            return {"batch_id": 1, "base_code": "A1", "remaining_ml": 10, "cost_per_ml": 1}

    with pytest.raises(TransactionAborted):
        _pour_new_batch(Cursor(), into_batch=1, new_batch=2, base_code="A9")


def test_reports_list_products_by_code_not_name():
    """A1, A2 ... A10, then H1: the number counts, not the text."""
    from heaven_angel.services.reports.constants import sku_order

    assert sku_order("p.sku") == "LEFT(p.sku, 1), CAST(SUBSTRING(p.sku, 2) AS UNSIGNED), p.sku"
    text = (Path(__file__).resolve().parent.parent / "heaven_angel/services/reports/builders_inventory.py").read_text("utf-8")
    assert "ORDER BY p.item_name" not in text and ", p.item_name LIMIT" not in text


def test_product_lists_are_in_code_order():
    """The pages list A1, A2 ... A10, H1, as the reports do."""
    from heaven_angel.utils import sku_key

    codes = ["H1-85ML", "A10-85ML", "A2-BULK", "A1-85ML"]
    assert sorted(codes, key=sku_key) == ["A1-85ML", "A2-BULK", "A10-85ML", "H1-85ML"]


def test_bulk_sold_counts_only_sales():
    """Refills, mixes and freebies are not "sold" mL."""
    import re
    for path in (Path(__file__).resolve().parent.parent / "heaven_angel").rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        assert not re.search(r"unit = 'BULK' THEN sa?\.qty_sold", text), path.name


def test_report_emails_go_out_on_the_right_dates():
    """Weekly on Monday, monthly on the 1st, yearly on January 1, once."""
    import datetime

    from heaven_angel.services.daily_digest import _due

    on = {"auto": True, "weekly": True, "monthly": True, "yearly": True,
          "weekly_last": None, "monthly_last": None, "yearly_last": None, "last": None}
    day = datetime.date
    assert _due("yearly", on, day(2027, 1, 1)) and _due("monthly", on, day(2027, 1, 1))
    assert not _due("yearly", on, day(2027, 2, 1)) and _due("monthly", on, day(2027, 2, 1))
    assert _due("weekly", on, day(2027, 1, 4)) and not _due("weekly", on, day(2027, 1, 5))
    assert not _due("yearly", dict(on, yearly_last="2027-01-01"), day(2027, 1, 1))


def test_today_chip_counts_bottles_and_each_ml_line_once(app, client, sql):
    """2 + 3 bottles and two lines in mL show as 7 sales."""
    from flask import session

    from factories import make_branch, make_bulk_sale, make_product, make_scent

    from heaven_angel.context import today_sales_summary

    branch = make_branch(sql)
    sku = make_product(sql)
    cur = sql.cursor()
    for qty in (2, 3):
        cur.execute("INSERT INTO sales (branch_id, sku, qty_sold, unit_price) VALUES (%s, %s, %s, 10)",
                    (branch, sku, qty))
    cur.close()
    _, base = make_scent(sql)
    for ml in (80, 100):
        make_bulk_sale(sql, branch, base, ml)
    with app.test_request_context():
        session.update(user_id=1, role="Branch", branch_id=branch)
        assert today_sales_summary()["count"] == 7
