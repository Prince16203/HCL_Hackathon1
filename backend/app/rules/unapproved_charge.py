from app.rules import CLAUSES, ev, inr, quoted
from app.schemas import Finding, FindingType, Severity
from app.tools import math_tools as m


def check(invoice, po, shipment, history) -> list[Finding]:
    other = invoice.other_charge or 0
    approved = po["approved_charges"] if po else 0
    unapproved = m.money_diff(other, approved)
    if unapproved <= 0:
        return []

    label = next((q for note in invoice.notes if (q := quoted(note))), None)
    return [Finding(
        type=FindingType.UNAPPROVED_CHARGE,
        severity=Severity.HIGH,
        message=f"Extra charge of {inr(other)}{f' ({label})' if label else ''} isn't approved on the PO and no "
                f"supporting evidence is attached.",
        evidence=[ev("invoice", "other_charge", other), ev("po", "approved_charges", approved)],
        impact_inr=float(m.impact_with_gst(unapproved)),
        rule_ref=CLAUSES["extra_charges"],
    )]
