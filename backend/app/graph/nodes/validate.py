"""[2] Validate node: wraps app.validate.validator."""
from app.graph.state import InvoiceState
from app.validate.validator import validate


def validate_node(state: InvoiceState) -> dict:
    return {"validation_errors": validate(state.get("invoice"))}
