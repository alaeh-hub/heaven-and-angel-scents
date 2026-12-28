"""Manual Count for a branch: its own bottles only."""
from heaven_angel.decorators import branch_required

from heaven_angel.routes.branch._common import _branch_id, bp
from heaven_angel.routes.manual_count import KIND_LABELS, bottle_rows, count_page, save_count

_KINDS = {"bottle": KIND_LABELS["bottle"]}


@bp.route("/stock-count")
@branch_required
def stock_count():
    """This branch's bottles with their current numbers."""
    return count_page("branch", "bottle", _KINDS, bottle_rows(_branch_id()))


@bp.route("/stock-count/adjust", methods=["POST"])
@branch_required
def stock_count_adjust():
    """Save the branch's counted numbers."""
    return save_count("branch", _KINDS, _branch_id())
