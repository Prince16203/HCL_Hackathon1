from app.rules import CLAUSES, ev
from app.schemas import Finding, FindingType, Severity


def _why(invoice, earlier) -> str:
    if (earlier.get("invoice_no") or "").upper() == (invoice.invoice_no or "").upper():
        return f"{invoice.invoice_no} from {invoice.vendor} is already on file"
    if earlier.get("po_no") and (earlier["po_no"] or "").upper() == (invoice.po_no or "").upper():
        return (f"{invoice.vendor} already billed PO {invoice.po_no} for the same amount as {earlier['invoice_no']}, "
                f"so {invoice.invoice_no} looks like the same bill under a new number")
    return f"the same file was already submitted as {earlier['invoice_no']}"


def check(invoice, po, shipment, history) -> list[Finding]:
    if not history:
        return []
    first = history[0]  # match only passes invoices that arrived before this one
    channel = f" This copy came in via the {invoice.channel}." if invoice.channel else ""
    return [Finding(
        type=FindingType.DUPLICATE,
        severity=Severity.HIGH,
        message=f"{_why(invoice, first)} (first received {first['created_at']}).{channel} "
                f"Paying it would pay the same bill twice.",
        evidence=[
            ev("invoice", "invoice_no", invoice.invoice_no),
            ev("invoice", "channel", invoice.channel),
            ev("history", "id", first["id"]),
            ev("history", "invoice_no", first["invoice_no"]),
            ev("history", "total", first["total"]),
        ],
        impact_inr=float(invoice.total or 0),
        rule_ref=CLAUSES["duplicate"],
    )]
