"""[4] Rules: every contract rule, as code. Findings flagged needs_reasoning go to the LLM step."""
from app.graph.state import InvoiceState
from app.rules.engine import run_rules


def rules_node(state: InvoiceState) -> dict:
    findings = list(state.get("findings") or [])  # keep what match found
    findings += run_rules(state["invoice"], state.get("po"), state.get("shipment"), state.get("history") or [])
    return {"findings": findings, "ambiguous": [f for f in findings if f.needs_reasoning]}
