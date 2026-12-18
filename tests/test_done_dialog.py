"""The "done" dialog: finished actions use flash_done(), and the page turns it into a dialog."""
import pathlib
import re

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
ROUTES = ROOT / "heaven_angel" / "routes"


@pytest.mark.no_db
def test_every_success_flash_is_a_done_dialog():
    """A plain flash(..., "success") toast is only allowed for sign-in and sign-out."""
    offenders = []
    for path in ROUTES.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        for m in re.finditer(r'(?<![\w.])flash\((?:[^()]|\([^()]*\))*?"success"\s*,?\s*\)', text, re.S):
            line = text.count("\n", 0, m.start()) + 1
            offenders.append(f"{path.relative_to(ROOT)}:{line}")
    allowed = {"heaven_angel/routes/auth.py"}
    bad = [o for o in offenders if o.split(":")[0].replace("\\", "/") not in allowed]
    assert not bad, f"use flash_done() for finished actions: {bad}"


@pytest.mark.no_db
def test_done_dialog_script_is_loaded_and_exposed():
    scripts = (ROOT / "templates" / "_app_scripts.html").read_text(encoding="utf-8")
    assert "js/app/done-dialog.js" in scripts
    js = (ROOT / "static" / "js" / "app" / "done-dialog.js").read_text(encoding="utf-8")
    assert "window.showDoneDialog" in js
    assert "Motion" in js and "anime" in js
    assert "prefers-reduced-motion" in js


def test_flash_done_renders_dialog_markup(app, client):
    from heaven_angel.services.feedback import flash_done

    with client.session_transaction() as sess:
        sess.clear()
    with app.test_request_context():
        from flask import get_flashed_messages, session
        flash_done("Logged 5 units.", title="Production logged")
        assert get_flashed_messages(with_categories=True) == [
            ("done", "Production logged||Logged 5 units.")]
        session.clear()

    html = app.jinja_env.from_string(
        "{% for c, m in [('done', 'Sale recorded||Sold 2.')] %}"
        "{% if c == 'done' and '||' in m %}<div class=\"flash flash-done\" "
        "data-title=\"{{ m.split('||', 1)[0] }}\">{{ m.split('||', 1)[1] }}</div>{% endif %}{% endfor %}"
    ).render()
    assert 'data-title="Sale recorded"' in html and "Sold 2." in html
