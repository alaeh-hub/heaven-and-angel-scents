import os
import tempfile
import threading
import time

from flask import (
    abort, current_app, jsonify, request, session,
)
from werkzeug.security import check_password_hash

from heaven_angel.db import execute, query
from heaven_angel.decorators import _require_session, admin_required, bump_session_epoch
from heaven_angel.sockets import disconnect_all
from heaven_angel.services.audit import log_action
from heaven_angel.services import backup_jobs
from heaven_angel.services.backup import (
    RestoreError, empty_tables_missing_from_backup, prepare_restore, restore_uploads, run_restore, save_safety_backup,
)
from heaven_angel.services.backup_jobs import ALLOWED_DAYS
from heaven_angel.services.backup_jobs import backup_lock as _backup_lock
from heaven_angel.services.backup_jobs import backup_state as _backup_state
from heaven_angel.services.backup_jobs import run_backup_job as _backup_job
from heaven_angel.extensions import limiter
from heaven_angel.services.mailer import (
    BACKUP_PASSWORD_HELP, backup_email_configured, backup_password_ok, backup_recipient,
)
from heaven_angel.utils import (
    business_today,
)

from heaven_angel.routes.admin._common import bp


# Settings -> Backup: email a database snapshot to HQ. The POST starts a background
# thread; the dialog polls backup_status(), which reads the outcome from admin_actions
# (so it works across workers).
# Show only the first letter of the name, e.g. a***@example.com.
def _mask_email(address):
    name, _, domain = (address or "").partition("@")
    if not domain:
        return ""
    return f"{name[:1]}{'*' * max(2, len(name) - 1)}@{domain}"


# POST: start the background email backup (one at a time).
@bp.route("/backup/email", methods=["POST"])
@limiter.limit("12 per hour")
@admin_required
def backup_email():
    if not backup_email_configured(current_app.config):
        return jsonify(error="Email isn't set up yet - add MAIL_SERVER, MAIL_DEFAULT_SENDER and "
                             "PARTNER_INQUIRY_NOTIFY_EMAIL (or BACKUP_NOTIFY_EMAIL) to .env."), 400
    if not backup_password_ok(current_app.config):
        return jsonify(error=BACKUP_PASSWORD_HELP), 400
    if not _backup_lock.acquire(blocking=False):
        return jsonify(error="A backup is already running."), 409
    log_action("BACKUP_REQUESTED", "database backup")
    _backup_state["phase"] = "Starting"
    try:
        threading.Thread(
            target=_backup_job,
            args=(current_app._get_current_object(), session.get("user_id"), session.get("username")),
            daemon=True,
        ).start()
    except Exception:
        _backup_lock.release()
        raise
    return jsonify(state="running"), 202


# Poll: state of the running or latest email backup.
@bp.route("/backup/status")
@admin_required
def backup_status():
    # Newest success, plus the newest failure only if more recent (stale failures hide).
    rows = query(
        """SELECT action_id, actor_username, action, details, created_at
           FROM admin_actions WHERE action IN ('BACKUP_EMAIL', 'BACKUP_EMAIL_FAILED')
           ORDER BY action_id DESC LIMIT 25"""
    )

    def shape(r):
        return {"id": r["action_id"], "by": r["actor_username"], "details": r["details"],
                "at": r["created_at"].strftime("%b %d, %Y %I:%M %p")}

    last_ok = next((r for r in rows if r["action"] == "BACKUP_EMAIL"), None)
    last_failed = next((r for r in rows if r["action"] == "BACKUP_EMAIL_FAILED"
                        and (not last_ok or r["action_id"] > last_ok["action_id"])), None)
    cfg = current_app.config
    ov = backup_jobs.overview()
    return jsonify(
        configured=backup_email_configured(cfg),
        recipient=_mask_email(backup_recipient(cfg)),
        running=_backup_lock.locked(),
        phase=_backup_state["phase"],
        latest_id=rows[0]["action_id"] if rows else None,
        last_ok=shape(last_ok) if last_ok else None,
        last_failed=shape(last_failed) if last_failed else None,
        schedule={
            "days": ov["days"], "auto": ov["auto"], "hour": ov["hour"],
            "overdue": ov["overdue"], "days_since": ov["days_since"],
            "next_run": ov["next_run"].strftime("%a, %b %d, %Y %I:%M %p") if ov["auto"] else None,
            "run_soon": ov["auto"] and ov["due_now"],
        },
    )


# POST: save the automatic backup schedule.
@bp.route("/backup/schedule", methods=["POST"])
@limiter.limit("60 per hour")
@admin_required
def backup_schedule_save():
    data = request.get_json(silent=True) or {}
    try:
        days, hour = int(data.get("days")), int(data.get("hour"))
    except (TypeError, ValueError):
        return jsonify(error="Pick how often and what time."), 400
    auto = bool(data.get("auto"))
    if days not in ALLOWED_DAYS or not 0 <= hour <= 23:
        return jsonify(error="That schedule is not one of the choices."), 400
    if auto and not backup_email_configured(current_app.config):
        return jsonify(error="Email isn't set up yet, so automatic backups can't be turned on."), 400
    if auto and not backup_password_ok(current_app.config):
        return jsonify(error=BACKUP_PASSWORD_HELP), 400
    backup_jobs.save_schedule(days, auto, hour)
    log_action("BACKUP_SCHEDULE", "database backup",
               f"every {days} days, automatic {'on at %02d:00' % hour if auto else 'off'}")
    ov = backup_jobs.overview()
    return jsonify(
        ok=True,
        next_run=ov["next_run"].strftime("%a, %b %d, %Y %I:%M %p") if ov["auto"] else None,
        run_soon=ov["auto"] and ov["due_now"],
    )


@bp.route("/backup/snooze", methods=["POST"])
@admin_required
def backup_snooze():
    """Hide the reminder banner for the rest of today (this browser session)."""
    session["backup_snooze_date"] = business_today().isoformat()
    return jsonify(ok=True)


@bp.app_context_processor
def inject_backup_reminder():
    """Drive the reminder banner and Settings dot: signed-in admin only, not while snoozed."""
    if session.get("role") != "Admin" or request.endpoint in (None, "static"):
        return {}
    if session.get("backup_snooze_date") == business_today().isoformat():
        return {}
    try:
        return {"backup_reminder": backup_jobs.reminder()}
    except Exception:
        return {}


# Settings -> Backup -> Restore. Guards: admin only, password + typed phrase (short-lived
# session token), full validation first, safety copy on disk, one run at a time.
# Other requests get a 503 while tables are rebuilt.
_restore_lock = threading.Lock()


_upload_lock = threading.Lock()


_upload = {"path": None, "received": 0, "total": 0, "user": None}


_restore_state = {"running": False, "phase": "", "error": None, "done": False, "summary": ""}


backup_jobs.set_restore_probe(lambda: _restore_state["running"])


_RESTORE_PHRASE = "RESTORE"


_RESTORE_MAX_BYTES = 250 * 1024 * 1024


# Answer 503 to everything but status/static while a restore runs.
@bp.before_app_request
def _hold_requests_during_restore():
    if _restore_state["running"] and request.endpoint not in ("admin.restore_status", "static"):
        return ("The system is being restored from a backup. Please wait a minute, then refresh.", 503)


# Background thread: run the restore and log the outcome.
def _restore_job(app, path, actor_id, actor_name):
    with app.app_context():
        zf = None
        safety = None
        restored = False
        action, details = "RESTORE_FAILED", "The restore failed (see the server log)."
        try:
            _restore_state.update(phase="Checking the backup file", error=None, done=False, summary="")
            statements, tables, zf = prepare_restore(path)
            _restore_state["phase"] = "Saving a safety copy of the current data"
            safety = save_safety_backup()
            _restore_state["phase"] = "Restoring the database"
            restored = True  # users may have changed, even if it stops part-way
            run_restore(statements)
            # Backups older than a feature lack its columns (e.g. chemist/labor): re-run the
            # once-per-process checks now so the app works without a restart.
            try:
                from heaven_angel.routes.admin.batch_formulas import reapply_data_fixes
                reapply_data_fixes()
            except Exception:
                app.logger.exception("Could not re-check the database after the restore")
            emptied = empty_tables_missing_from_backup(tables)
            photos = 0
            try:
                _restore_state["phase"] = "Restoring product photos"
                photos = restore_uploads(zf)
            except Exception:
                app.logger.exception("Photos could not be restored")
            action = "RESTORE_OK"
            details = f"{len(tables)} tables restored, {photos} photos; previous data saved as {os.path.basename(safety)}"
            if emptied:
                details += "; this backup predates " + ", ".join(emptied) + ", so those were emptied"
            _restore_state["summary"] = details
        except RestoreError as exc:
            details = str(exc)
            _restore_state["error"] = details
        except Exception:
            app.logger.exception("Database restore failed")
            details = ("The restore stopped part-way."
                       + (f" Your previous data is saved as {os.path.basename(safety)} in the backups folder." if safety else ""))
            _restore_state["error"] = details
        finally:
            if zf:
                zf.close()
            try:
                os.remove(path)
            except OSError:
                pass
            if restored:
                try:
                    bump_session_epoch()  # old cookies must not match the restored accounts
                    disconnect_all()
                except Exception:
                    app.logger.exception("Could not sign everyone out after the restore")
            try:
                execute(
                    """INSERT INTO admin_actions (actor_user_id, actor_username, action, target, details)
                       VALUES (%s, %s, %s, %s, %s)""",
                    (actor_id, actor_name, action, "database restore", details[:255]),
                )
            except Exception:
                app.logger.exception("Could not record the restore result")
            _restore_state.update(running=False, done=True, phase="")
            _restore_lock.release()


# POST: check password + phrase, then allow a restore for 5 minutes.
@bp.route("/restore/verify", methods=["POST"])
@limiter.limit("6 per hour")
@admin_required
def restore_verify():
    data = request.get_json(silent=True) or {}
    user = query("SELECT password_hash FROM users WHERE user_id = %s", (session["user_id"],), fetchone=True)
    if data.get("phrase") != _RESTORE_PHRASE:
        return jsonify(error=f"Type {_RESTORE_PHRASE} exactly to confirm."), 400
    if not user or not check_password_hash(user["password_hash"], data.get("password") or ""):
        log_action("RESTORE_DENIED", "database restore", "wrong password")
        return jsonify(error="That password is not correct."), 403
    session["restore_ok_until"] = time.time() + 300
    return jsonify(ok=True)


@bp.route("/restore/chunk", methods=["POST"])
@admin_required
def restore_chunk():
    # Backup arrives in ~4 MB raw pieces (CSRF in X-CSRFToken): the request limit is far
    # smaller than a backup. Pieces must arrive in order; the last starts the restore.
    until = session.get("restore_ok_until", 0)
    if time.time() > until:
        return jsonify(error="Confirm your password again, then upload."), 403
    session["restore_ok_until"] = time.time() + 120      # keep a slow upload alive

    try:
        offset = int(request.args.get("offset", ""))
        total = int(request.args.get("total", ""))
    except ValueError:
        return jsonify(error="Bad upload request."), 400
    if total <= 0 or total > _RESTORE_MAX_BYTES or offset < 0:
        return jsonify(error="That file is too large to restore here."), 413
    chunk = request.get_data()
    if not chunk or offset + len(chunk) > total:
        return jsonify(error="Bad upload piece."), 400

    with _upload_lock:
        if offset == 0:
            if _upload["path"] and os.path.exists(_upload["path"]):
                os.remove(_upload["path"])
            fd, path = tempfile.mkstemp(prefix="restore-", suffix=".upload")
            os.close(fd)
            _upload.update(path=path, received=0, total=total, user=session.get("user_id"))
        if (not _upload["path"] or _upload["received"] != offset or _upload["total"] != total
                or _upload["user"] != session.get("user_id")):
            return jsonify(error="The upload got out of step - start again."), 409
        with open(_upload["path"], "ab") as out:
            out.write(chunk)
        _upload["received"] += len(chunk)
        if _upload["received"] < total:
            return jsonify(received=_upload["received"])

        # Complete: hand it to the restore job.
        path, _upload["path"] = _upload["path"], None
        session.pop("restore_ok_until", None)
        if not _restore_lock.acquire(blocking=False):
            os.remove(path)
            return jsonify(error="A restore is already running."), 409
        log_action("RESTORE_STARTED", "database restore", f"{total / 1024 / 1024:.1f} MB uploaded")
        _restore_state.update(running=True, done=False, error=None, summary="", phase="Starting",
                              owner=(session.get("user_id"), session.get("sid")))
        try:
            threading.Thread(
                target=_restore_job,
                args=(current_app._get_current_object(), path, session.get("user_id"), session.get("username")),
                daemon=True,
            ).start()
        except Exception:
            _restore_state["running"] = False
            _restore_lock.release()
            raise
    return jsonify(state="running"), 202


@bp.route("/restore/status")
def restore_status():
    # Session-only check on purpose: mid-restore the users table is being rebuilt.
    if session.get("role") != "Admin":
        abort(403)
    # Otherwise do the full check (account active, password unchanged). A finished restore signs
    # everyone out, so only the sign-in that started it may still read the result.
    mine = _restore_state.get("owner") == (session.get("user_id"), session.get("sid"))
    if not _restore_state["running"] and not (_restore_state["done"] and mine):
        deny = _require_session(required_role="Admin")
        if deny is not None:
            return deny
    return jsonify(
        running=_restore_state["running"], done=_restore_state["done"],
        phase=_restore_state["phase"], error=_restore_state["error"], summary=_restore_state["summary"],
    )
