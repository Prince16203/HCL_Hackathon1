""" Extract node wraps app.extract.extractor and writes an audit event."""
from pathlib import Path

from app.extract.extractor import extract_invoice
from app.graph.state import InvoiceState
from app.schemas import AuditEvent


def extract_node(state: InvoiceState) -> dict:
    path = Path(state["source_file"])
    invoice_id = state.get("invoice_id") or path.stem  # AR-401_copy keeps its own id
    try:
        inv, text, method, error = extract_invoice(path)
    except Exception as e:  # corrupt / not a PDF / missing file: let validate send it to a human
        audit = AuditEvent(invoice_id=invoice_id, step="extract", input_summary=path.name,
                           output_summary=f"method=failed error={type(e).__name__}: {e}"[:200])
        return {"invoice_id": invoice_id, "invoice": None, "raw_text": "", "audit": [audit]}
    audit = AuditEvent(
        invoice_id=invoice_id,
        step="extract",
        actor="llm" if method == "llm" else "system",
        input_summary=f"{path.name} ({len(text)} chars)",
        output_summary=f"method={method} invoice_no={inv.invoice_no} total={inv.total}"
                       + (f" error={error}" if error else ""),
    )
    return {"invoice_id": invoice_id, "invoice": inv, "raw_text": text, "audit": [audit]}