"""Local development entry point: `python app.py`.

Production uses wsgi.py (see its docstring for the gunicorn command).
"""
import signal
import sys

from heaven_angel.app import app
from heaven_angel.extensions import socketio


def stop_quietly(signum, frame):
    """Ctrl+C ends the dev server cleanly instead of printing a traceback."""
    print("Server stopped.")
    sys.exit(0)


if __name__ == "__main__":
    signal.signal(signal.SIGINT, stop_quietly)
    socketio.run(app, debug=app.config["DEBUG"], port=5000)
