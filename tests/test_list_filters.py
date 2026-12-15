"""The URL filters shared by Sales History, the Inventory Log and the Admin Log (no database needed)."""
from datetime import date

from heaven_angel.services.list_filters import date_sql, like_sql, read_filters


def test_read_filters_cleans_dates_text_and_choices():
    """Read filters cleans dates text and choices."""
    f = read_filters({"from": "2026-12-05", "to": "bad", "q": "  ana  ", "pay": "Nope", "type": "Sale"},
                     {"pay": ("Cash", "Credit"), "type": ("Sale", "Refill")})
    assert f["from"] == "2026-12-05" and f["to"] == ""
    assert f["q"] == "ana"
    assert f["pay"] == "" and f["type"] == "Sale"
    assert f["active"] is True


def test_read_filters_swaps_a_backwards_range_and_reports_no_filters():
    """Read filters swaps a backwards range and reports no filters."""
    f = read_filters({"from": "2026-12-10", "to": "2026-12-01"})
    assert (f["from"], f["to"]) == ("2026-12-01", "2026-12-10")
    assert read_filters({})["active"] is False


def test_date_sql_includes_the_whole_last_day():
    """Date sql includes the whole last day."""
    sql, params = date_sql("s.sold_at", read_filters({"from": "2026-12-01", "to": "2026-12-02"}))
    assert sql == " AND s.sold_at >= %s AND s.sold_at < %s"
    assert params == [date(2026, 12, 1), date(2026, 12, 3)]


def test_like_sql_escapes_wildcards():
    """Like sql escapes wildcards."""
    sql, params = like_sql(["a", "b"], read_filters({"q": "50%_off"}))
    assert sql == " AND (a LIKE %s OR b LIKE %s)"
    assert params == ["%50\\%\\_off%"] * 2
    assert like_sql(["a"], read_filters({})) == ("", [])
