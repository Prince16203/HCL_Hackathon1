"""[6] Explain + draft node: summary for AP and a dispute email for the vendor."""
from app.explain.explainer import explain
from app.graph.state import InvoiceState
from app.schemas import AuditEvent


def explain_node(state: InvoiceState) -> dict:
    invoice = state["invoice"]
    findings = state.get("findings") or []
    summary, email, method, note = explain(invoice, findings)
    audit = AuditEvent(
        invoice_id=state["invoice_id"],
        step="explain",
        actor="llm" if method == "llm" else "system",
        input_summary=f"{len(findings)} finding(s)",
        output_summary=f"method={method} email={'yes' if email else 'no'} {note}",
    )
    return {"summary": summary, "dispute_email": email, "audit": [audit]}