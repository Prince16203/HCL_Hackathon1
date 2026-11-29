"""[8] Human review: the graph pauses *before* this node (interrupt_before) and waits for a person.
Phase 3: POST /invoices/{id}/action resumes the same run here with the reviewer's action."""
from app.graph.state import InvoiceState


def human_review_node(state: InvoiceState) -> dict:
    return {}
