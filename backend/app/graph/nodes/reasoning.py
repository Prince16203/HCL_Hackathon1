"""[5] Reasoning (Phase 3, Person A): the LLM classifies each ambiguous finding and sets its confidence.
Until that's wired in, ambiguous findings pass through unchanged."""
from app.graph.state import InvoiceState


def reasoning_node(state: InvoiceState) -> dict:
    return {}
