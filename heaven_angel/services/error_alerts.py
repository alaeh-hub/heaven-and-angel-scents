"""Email the admin when the app hits an unexpected server error.

Rules that keep this safe:
- It never raises and never blocks the request: the email goes out on a
  background thread.
- It is throttled: the same kind of error (type + page) is mailed at most once
  per ERROR_ALERT_MIN_INTERVAL_SECONDS, so an outage cannot flood the inbox.
- The email holds no form data, query string or user details: only the time,
  the page, the error type, the request ID and the last lines of the traceback.
"""
import threading
import time
import traceback

from flask import current_app, has_request_context, request

from heaven_angel.services import mailer

_lock = threading.Lock()
_last_sent = {}
_MAX_TRACKED = 200
_TRACE_LINES = 25


def alert_recipient(cfg):
    """ERROR_ALERT_EMAIL, else the backup inbox, else the inquiry inbox."""
    return (cfg.get("ERROR_ALERT_EMAIL") or cfg.get("BACKUP_NOTIFY_EMAIL")
            or cfg.get("PARTNER_INQUIRY_NOTIFY_EMAIL") or "")


def should_send(signature, now, interval):
    """True once per `interval` seconds for each signature (thread-safe)."""
    with _lock:
        last = _last_sent.get(signature)
        if last is not None and now - last < interval:
            return False
        if len(_last_sent) >= _MAX_TRACKED:
            for key, _ in sorted(_last_sent.items(), key=lambda kv: kv[1])[:_MAX_TRACKED // 2]:
                _last_sent.pop(key, None)
        _last_sent[signature] = now
        return True


def reset_throttle():
    """Forget what was sent (used by tests)."""
    with _lock:
        _last_sent.clear()


def _trace_tail(error):
    lines = "".join(traceback.format_exception(type(error), error, error.__traceback__)).splitlines()
    return "\n".join(lines[-_TRACE_LINES:])


def _build_message(error, request_id, method, path, endpoint):
    subject = f"[Heaven & Angel] Server error: {type(error).__name__} on {path}"
    body = (
        "The app hit an unexpected error.\n\n"
        f"Page: {method} {path}\n"
        f"Handler: {endpoint}\n"
        f"Error: {type(error).__name__}\n"
        f"Request ID: {request_id}\n\n"
        "Search the server log for the request ID to see the full trace.\n\n"
        f"Last lines of the trace:\n{_trace_tail(error)}\n"
    )
    return subject, body


def notify_server_error(error):
    """Queue an alert email for `error`. Safe to call from an error handler."""
    try:
        app = current_app._get_current_object()
        cfg = app.config
        recipient = alert_recipient(cfg)
        if not recipient or not cfg.get("MAIL_SERVER"):
            return False
        if has_request_context():
            method, path, endpoint = request.method, request.path, request.endpoint or "-"
            from flask import g
            request_id = g.get("request_id", "-")
        else:
            method, path, endpoint, request_id = "-", "-", "-", "-"
        signature = (type(error).__name__, endpoint, path if endpoint == "-" else "")
        interval = float(cfg.get("ERROR_ALERT_MIN_INTERVAL_SECONDS", 600))
        if not should_send(signature, time.monotonic(), interval):
            return False
        subject, body = _build_message(error, request_id, method, path, endpoint)

        def _send():
            try:
                with app.app_context():
                    mailer.send_plain_email(recipient, subject, body)
            except Exception:
                app.logger.exception("Error alert email could not be sent")

        threading.Thread(target=_send, name="error-alert", daemon=True).start()
        return True
    except Exception:
        # An alert must never turn one error into two.
        try:
            current_app.logger.exception("Error alert failed")
        except Exception:  # noqa: S110 (no app to log with)
            pass
        return False
