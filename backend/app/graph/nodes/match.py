"""[3] Match node: wraps app.match.matcher."""
from app.graph.state import InvoiceState
from app.match.matcher import match


def match_node(state: InvoiceState) -> dict:
    return match(state["invoice"], state.get("invoice_id"), state.get("source_file"))
