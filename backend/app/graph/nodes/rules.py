from app.graph.state import InvoiceState
from app.rules.engine import run_rules


def rules_node(state: InvoiceState) -> dict:
    findings = list(state.get("findings") or [])
    findings += run_rules(state["invoice"], state.get("po"), state.get("shipment"), state.get("history") or [])
    return {"findings": findings, "ambiguous": [f for f in findings if f.needs_reasoning]}
