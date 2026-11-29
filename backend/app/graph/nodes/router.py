"""[7] Router node: wraps app.router.router."""
from app.graph.state import InvoiceState
from app.router.router import decide


def router_node(state: InvoiceState) -> dict:
    return {"decision": decide(state.get("findings") or [], state.get("validation_errors") or [], state.get("risk"))}
