"""[6] Explain + draft (Phase 3, Person A): LLM summary with citations and the dispute email.
For now a plain summary built from the findings, so the rest of the graph has something to show."""
from app.graph.state import InvoiceState


def explain_node(state: InvoiceState) -> dict:
    findings = state.get("findings") or []
    if not findings:
        return {"summary": "No issues found against the PO, the shipment record and the contract."}
    return {"summary": " ".join(f.message for f in findings)}
