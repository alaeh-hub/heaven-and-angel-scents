"""One place for the "done" dialog that opens after a finished action.

A plain flash() shows a small toast that fades. flash_done() is for the moments that
matter (a sale recorded, a batch logged, a delivery sent): the page opens a dialog with an
animated check instead. The message travels as "title||text" in the "done" category, so
the template and the soft-nav script can both read it and an old page still shows text.
"""
from flask import flash

DONE_CATEGORY = "done"
_SEP = "||"


def flash_done(message, title="Done"):
    """Queue a completion dialog. Keep the title short; the message is the detail line."""
    flash(f"{str(title).replace(_SEP, ' ')}{_SEP}{message}", DONE_CATEGORY)
