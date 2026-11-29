from app.rules import CLAUSES, ev
from app.schemas import Finding, FindingType, Severity


def check(invoice, po, shipment, history) -> list[Finding]:
    if not history:
        return []
    first = history[0]
    channel = f" This copy came in via the {invoice.channel}." if invoice.channel else ""
    return [Finding(
        type=FindingType.DUPLICATE,
        severity=Severity.HIGH,
        message=f"{invoice.invoice_no} from {invoice.vendor} is already on file (first received "
                f"{first['created_at']}).{channel} Paying it would pay the same bill twice.",
        evidence=[
            ev("invoice", "invoice_no", invoice.invoice_no),
            ev("invoice", "channel", invoice.channel),
            ev("history", "id", first["id"]),
            ev("history", "total", first["total"]),
        ],
        impact_inr=float(invoice.total or 0),
        rule_ref=CLAUSES["duplicate"],
    )]
