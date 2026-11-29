from app.rules import CLAUSES, ev, inr, quoted
from app.schemas import Finding, FindingType, Severity
from app.tools import math_tools as m


def _fee_label(invoice) -> str | None:
    # only take a quoted label from a note that's actually about a fee or charge
    for note in invoice.notes:
        if any(word in note.lower() for word in ("fee", "charge")) and (label := quoted(note)):
            return label
    return None


def check(invoice, po, shipment, history) -> list[Finding]:
    other = invoice.other_charge or 0
    approved = po["approved_charges"] if po else 0
    unapproved = m.money_diff(other, approved)
    if unapproved <= 0:
        return []

    label = _fee_label(invoice)
    what = f"Extra charge of {inr(other)}{f' ({label})' if label else ''}"
    if approved > 0:
        message = (f"{what} is billed but only {inr(approved)} is approved on the PO, so {inr(unapproved)} "
                   f"isn't approved and no supporting evidence is attached.")
    else:
        message = f"{what} isn't approved on the PO and no supporting evidence is attached."

    evidence = [ev("invoice", "other_charge", other)]
    if po:
        evidence.append(ev("po", "approved_charges", approved))
    return [Finding(
        type=FindingType.UNAPPROVED_CHARGE,
        severity=Severity.HIGH,
        message=message,
        evidence=evidence,
        impact_inr=float(m.impact_with_gst(unapproved)),
        rule_ref=CLAUSES["extra_charges"],
    )]
