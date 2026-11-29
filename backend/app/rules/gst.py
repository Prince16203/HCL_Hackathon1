from app import config
from app.rules import CLAUSES, ev, inr
from app.schemas import Finding, FindingType, Severity
from app.tools import math_tools as m


def check(invoice, po, shipment, history) -> list[Finding]:
    if invoice.subtotal is None or invoice.gst is None:
        return []
    expected = m.gst(invoice.subtotal)
    diff = m.money_diff(invoice.gst, expected)
    if diff == 0:
        return []

    evidence = [ev("invoice", "gst", invoice.gst), ev("invoice", "subtotal", invoice.subtotal),
                ev("contract", "tax", f"{config.GST_RATE:.0%} GST")]
    if diff > 0:
        return [Finding(
            type=FindingType.GST,
            severity=Severity.HIGH,
            message=f"GST charged {inr(invoice.gst)} but {config.GST_RATE:.0%} of {inr(invoice.subtotal)} is "
                    f"{inr(expected)}, so it's over-charged by {inr(diff)}.",
            evidence=evidence,
            impact_inr=float(diff),
            rule_ref=CLAUSES["tax"],
        )]
    # under-charged: we wouldn't overpay, but the tax invoice is wrong and needs correcting
    return [Finding(
        type=FindingType.GST,
        severity=Severity.MEDIUM,
        message=f"GST charged {inr(invoice.gst)} but {config.GST_RATE:.0%} of {inr(invoice.subtotal)} is "
                f"{inr(expected)}, so it's under-charged by {inr(-diff)}. Ask for a corrected invoice; "
                f"it's a tax-compliance issue, not an overpayment.",
        evidence=evidence,
        rule_ref=CLAUSES["tax"],
    )]
