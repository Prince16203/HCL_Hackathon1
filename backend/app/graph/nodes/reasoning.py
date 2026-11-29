"""[5] Reasoning node: only runs on findings with needs_reasoning=True."""
from app.graph.state import InvoiceState
from app.reasoning.reasoner import reason
from app.schemas import AuditEvent


def reasoning_node(state: InvoiceState) -> dict:
    findings = state.get("findings") or []
    resolved, ambiguous, method, error = reason(
        findings, state.get("invoice"), state.get("po"), state.get("shipment"))
    n = sum(1 for f in findings if f.needs_reasoning)
    audit = AuditEvent(
        invoice_id=state["invoice_id"],
        step="reasoning",
        actor="llm" if method == "llm" else "system",
        input_summary=f"{n} finding(s) needing reasoning",
        output_summary=f"method={method} " + "; ".join(
            f"{f.type.value} conf={f.confidence}" for f in resolved if "Reasoning:" in f.message)
            + (f" error={error}" if error else ""),
    )
    return {"findings": resolved, "ambiguous": ambiguous, "audit": [audit]}