"""Run what CI runs, before you push: lint, then the whole test suite.

    python scripts/check.py           # ruff + every test; fails if MySQL is not available
    python scripts/check.py --quick   # ruff + only the tests that need no database

The full run uses REQUIRE_DB_TESTS=1, so a missing database is an error and never a quiet
skip. Set MYSQL_CLIENT to your mysql binary if it is not found (see tests/conftest.py).
To run this automatically before every push:  git config core.hooksPath .githooks
"""
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def run(label, cmd, env=None):
    print(f"\n== {label}: {' '.join(cmd)}", flush=True)
    code = subprocess.run(cmd, cwd=ROOT, env=env).returncode
    if code:
        print(f"\nFAILED: {label}", file=sys.stderr)
        sys.exit(code)


def main():
    quick = "--quick" in sys.argv[1:]
    py = sys.executable
    run("lint", [py, "-m", "ruff", "check", "."])
    env = dict(os.environ)
    if quick:
        run("tests without a database", [py, "-m", "pytest", "-q", "-m", "no_db"], env)
        print("\nQuick check passed. The database tests were NOT run; CI will run them.")
        return
    env["REQUIRE_DB_TESTS"] = "1"
    run("all tests", [py, "-m", "pytest", "-q"], env)
    print("\nAll checks passed.")


if __name__ == "__main__":
    main()
