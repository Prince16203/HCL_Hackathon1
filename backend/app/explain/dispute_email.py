"""Which findings go into a dispute email, and the template version of that email."""
from app import config
from app.schemas import Finding, FindingType, Invoice

NOT_DISPUTABLE = {FindingType.DUPLICATE, FindingType.MISSING_EVIDENCE, FindingType.DAMAGE}


def disputable(findings: list[Finding]) -> list[Finding]:
    return [f for f in findings
            if f.type not in NOT_DISPUTABLE and f.impact_inr > 0
            and f.confidence >= config.LLM_CONFIDENCE_THRESHOLD]


def inr(x: float) -> str:
    return f"INR {x:,.2f}"


def template_email(invoice: Invoice, items: list[Finding]) -> str:
    total = sum(f.impact_inr for f in items)
    lines = [f"Subject: Dispute on invoice {invoice.invoice_no} (PO {invoice.po_no})", "",
             f"Dear {invoice.vendor} team,", "",
             f"We have reviewed invoice {invoice.invoice_no} dated {invoice.invoice_date} for shipment "
             f"{invoice.shipment_id} and are disputing {inr(total)} for the following reasons:", ""]
    for i, f in enumerate(items, 1):
        lines.append(f"{i}. {f.type.value.replace('_', ' ').title()}: {f.message.split(' | Reasoning')[0]} "
                     f"Amount: {inr(f.impact_inr)}." + (f" Contract: {f.rule_ref}" if f.rule_ref else ""))
    lines += ["", "Please send a corrected invoice or the supporting documents (for example a signed PO "
                  "amendment or written customer approval) within 7 days. The undisputed amount will be "
                  "processed as normal.", "", "Regards,", "Accounts Payable"]
    return "\n".join(lines)