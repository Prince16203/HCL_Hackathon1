"""[3] Match: invoice <-> PO <-> shipment <-> earlier invoices. Missing records become findings, not errors."""
import hashlib
from pathlib import Path

from app import config
from app.graph.state import InvoiceState
from app.rules import ev
from app.schemas import Finding, FindingType, Severity
from app.tools.lookup_tools import get_history, get_invoice, get_po, get_shipment


def _missing(message, *evidence) -> Finding:
    return Finding(type=FindingType.MISSING_EVIDENCE, severity=Severity.HIGH, message=message, evidence=list(evidence))


def _file_hash(path: str | None) -> str | None:
    if not path or not Path(path).is_file():
        return None
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def match_node(state: InvoiceState) -> dict:
    inv = state["invoice"]
    po = get_po(inv.po_no)
    shipment = get_shipment(inv.shipment_id)

    # only invoices received *before* this one can make it a duplicate, otherwise re-checking the
    # original after its copy is on file would reject the original
    own = get_invoice(state.get("invoice_id"))
    history = get_history(inv.vendor, inv.invoice_no, file_hash=_file_hash(state.get("source_file")),
                          exclude_id=state.get("invoice_id"), po_no=inv.po_no, total=inv.total,
                          before_seq=own["seq"] if own else None, tolerance=config.ROUNDING_TOLERANCE_INR)

    findings = []
    if po is None:
        findings.append(_missing(f"No purchase order {inv.po_no} on file, so price, quantity and SLA can't be checked.",
                                 ev("invoice", "po_no", inv.po_no)))
    elif inv.vendor and po["vendor"].strip().lower() != inv.vendor.strip().lower():
        findings.append(_missing(f"PO {po['po_no']} belongs to {po['vendor']}, not {inv.vendor}.",
                                 ev("invoice", "vendor", inv.vendor), ev("po", "vendor", po["vendor"])))
        po = None  # someone else's PO; don't price this invoice against it

    if shipment is None:
        findings.append(_missing(f"No shipment record {inv.shipment_id} on file.",
                                 ev("invoice", "shipment_id", inv.shipment_id)))
    elif inv.po_no and shipment["po_no"].upper() != inv.po_no.strip().upper():
        findings.append(_missing(f"Shipment {shipment['shipment_id']} is for {shipment['po_no']}, not {inv.po_no}.",
                                 ev("invoice", "po_no", inv.po_no), ev("shipment", "po_no", shipment["po_no"])))
        shipment = None

    return {"po": po, "shipment": shipment, "history": history, "findings": findings}
