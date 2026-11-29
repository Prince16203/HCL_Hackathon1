"""[1] Extract node: wraps app.extract.extractor and writes an audit event."""
from pathlib import Path

from app.extract.extractor import extract_invoice
from app.graph.state import InvoiceState
from app.schemas import AuditEvent


def extract_node(state: InvoiceState) -> dict:
    path = Path(state["source_file"])
    inv, text, method, error = extract_invoice(path)
    invoice_id = state.get("invoice_id") or path.stem  # AR-401_copy keeps its own id
    audit = AuditEvent(
        invoice_id=invoice_id,
        step="extract",
        actor="llm" if method == "llm" else "system",
        input_summary=f"{path.name} ({len(text)} chars)",
        output_summary=f"method={method} invoice_no={inv.invoice_no} total={inv.total}"
                       + (f" error={error}" if error else ""),
    )
    return {"invoice_id": invoice_id, "invoice": inv, "raw_text": text, "audit": [audit]}