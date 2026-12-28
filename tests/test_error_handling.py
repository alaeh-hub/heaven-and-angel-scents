"""Error pages, JSON errors, the server-error alert email and the Gemini retry."""
from unittest import mock

import pytest
import requests

from heaven_angel.routes import ai as ai_routes
from heaven_angel.services import error_alerts


@pytest.mark.no_db
def test_the_test_run_cannot_send_real_email():
    """The real .env mail settings must never reach a test: these tests raise errors on purpose."""
    from heaven_angel.app import create_app
    config = create_app().config
    assert not config["MAIL_SERVER"] and not config["MAIL_PASSWORD"]
    assert not error_alerts.alert_recipient(config)


@pytest.fixture()
def boom_app():
    """A fresh app with routes that fail on purpose (routes must be added before the first request)."""
    from flask import abort, redirect

    from heaven_angel.app import create_app
    application = create_app()
    application.config.update(TESTING=True, WTF_CSRF_ENABLED=False)
    # Let the 500 handler run, as it does in production.
    application.config["PROPAGATE_EXCEPTIONS"] = False

    @application.route("/_boom")
    def _boom():
        raise RuntimeError("secret internal detail")

    @application.route("/_boom/api/thing")
    def _boom_api():
        raise RuntimeError("secret internal detail")

    @application.route("/_post_only", methods=["POST"])
    def _post_only():
        return "ok"

    @application.route("/_teapot")
    def _teapot():
        abort(418)

    @application.route("/_redir")
    def _redir():
        return redirect("/healthz")

    return application


def test_unhandled_error_shows_page_with_reference_and_hides_detail(boom_app):
    resp = boom_app.test_client().get("/_boom")
    text = resp.get_data(as_text=True)
    assert resp.status_code == 500
    assert "Something went wrong on our end." in text
    assert "secret internal detail" not in text
    assert "RuntimeError" not in text
    assert "Reference:" in text
    assert resp.headers["X-Request-ID"] in text


def test_api_paths_get_json_errors(boom_app):
    resp = boom_app.test_client().get("/_boom/api/thing")
    assert resp.status_code == 500
    body = resp.get_json()
    assert body["error"] == "Something went wrong on our end."
    assert body["request_id"] == resp.headers["X-Request-ID"]
    assert "secret" not in resp.get_data(as_text=True)


def test_json_accept_header_gets_json_for_not_found(boom_app):
    resp = boom_app.test_client().get("/nope", headers={"Accept": "application/json"})
    assert resp.status_code == 404
    assert resp.get_json()["error"] == "That page doesn't exist."


def test_other_http_errors_use_the_friendly_page(boom_app):
    client = boom_app.test_client()
    wrong_method = client.get("/_post_only")
    assert wrong_method.status_code == 405
    assert "allowed on this page" in wrong_method.get_data(as_text=True)
    teapot = client.get("/_teapot")
    assert teapot.status_code == 418
    assert "be completed" in teapot.get_data(as_text=True)


def test_redirects_are_not_turned_into_error_pages(boom_app):
    resp = boom_app.test_client().get("/_redir")
    assert resp.status_code == 302


@pytest.mark.no_db
def test_alert_is_throttled_per_error_kind():
    error_alerts.reset_throttle()
    key = ("RuntimeError", "x", "")
    assert error_alerts.should_send(key, 1000.0, 600) is True
    assert error_alerts.should_send(key, 1100.0, 600) is False
    assert error_alerts.should_send(("ValueError", "x", ""), 1100.0, 600) is True
    assert error_alerts.should_send(key, 1601.0, 600) is True
    error_alerts.reset_throttle()


@pytest.mark.no_db
def test_alert_recipient_falls_back_in_order():
    pick = error_alerts.alert_recipient
    assert pick({"ERROR_ALERT_EMAIL": "a@x.com", "BACKUP_NOTIFY_EMAIL": "b@x.com"}) == "a@x.com"
    assert pick({"BACKUP_NOTIFY_EMAIL": "b@x.com", "PARTNER_INQUIRY_NOTIFY_EMAIL": "c@x.com"}) == "b@x.com"
    assert pick({"PARTNER_INQUIRY_NOTIFY_EMAIL": "c@x.com"}) == "c@x.com"
    assert pick({}) == ""


def test_server_error_sends_one_alert_without_private_data(boom_app):
    error_alerts.reset_throttle()
    boom_app.config.update(MAIL_SERVER="smtp.test", MAIL_DEFAULT_SENDER="from@x.com",
                           ERROR_ALERT_EMAIL="admin@x.com")
    sent = []
    done = __import__("threading").Event()

    def fake_send(to, subject, body, html=None):
        sent.append((to, subject, body))
        done.set()
        return True, None

    with mock.patch("heaven_angel.services.mailer.send_plain_email", fake_send):
        client = boom_app.test_client()
        client.get("/_boom?token=abc123")
        assert done.wait(5)
        client.get("/_boom?token=abc123")  # same error again: throttled
    error_alerts.reset_throttle()
    assert len(sent) == 1
    to, subject, body = sent[0]
    assert to == "admin@x.com"
    assert "RuntimeError" in subject and "/_boom" in subject
    assert "abc123" not in body and "abc123" not in subject
    assert "Request ID:" in body


def test_alert_failure_never_breaks_the_error_page(boom_app):
    error_alerts.reset_throttle()
    boom_app.config.update(MAIL_SERVER="smtp.test", MAIL_DEFAULT_SENDER="from@x.com",
                           ERROR_ALERT_EMAIL="admin@x.com")
    with mock.patch("heaven_angel.services.mailer.send_plain_email", side_effect=OSError("smtp down")):
        resp = boom_app.test_client().get("/_boom")
    error_alerts.reset_throttle()
    assert resp.status_code == 500
    assert "Something went wrong" in resp.get_data(as_text=True)


def test_no_alert_when_mail_is_not_configured(boom_app):
    error_alerts.reset_throttle()
    boom_app.config.update(MAIL_SERVER="", ERROR_ALERT_EMAIL="", BACKUP_NOTIFY_EMAIL="",
                           PARTNER_INQUIRY_NOTIFY_EMAIL="")
    with mock.patch("threading.Thread") as thread:
        resp = boom_app.test_client().get("/_boom")
    assert resp.status_code == 500
    thread.assert_not_called()


# ---- Gemini retry ----------------------------------------------------------

class _Resp:
    def __init__(self, status, payload=None):
        self.status_code = status
        self._payload = payload or {}

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"{self.status_code}")

    def json(self):
        return self._payload


def _call(app, responses):
    app.config["GEMINI_API_KEY"] = "test-key"
    with app.app_context(), \
            mock.patch.object(ai_routes.requests, "post", side_effect=responses) as post, \
            mock.patch.object(ai_routes.time, "sleep"):
        result = ai_routes._call_gemini_raw({"contents": []})
    return result, post.call_count


def test_gemini_retries_once_on_a_server_blip(app):
    (data, error), calls = _call(app, [_Resp(503), _Resp(200, {"ok": 1})])
    assert (data, error, calls) == ({"ok": 1}, None, 2)


def test_gemini_retries_after_a_timeout_then_gives_up_politely(app):
    (data, error), calls = _call(app, [requests.Timeout(), requests.Timeout()])
    assert data is None and "Couldn't reach the AI service" in error and calls == 2


def test_gemini_does_not_retry_a_bad_request(app):
    (data, error), calls = _call(app, [_Resp(400)])
    assert data is None and "Couldn't reach the AI service" in error and calls == 1
