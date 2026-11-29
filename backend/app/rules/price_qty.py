from app.rules import APPROVAL_CLAIMS, CLAUSES, ev, find_claim, inr, units
from app.schemas import Finding, FindingType, Severity
from app.tools import math_tools as m


def check(invoice, po, shipment, history) -> list[Finding]:
    return [f for f in (_price(invoice, po, shipment), _quantity(invoice, po, shipment), _damage(shipment)) if f]


def _price(invoice, po, shipment):
    if not po or invoice.unit_rate is None or invoice.qty is None:
        return None
    if m.money_diff(invoice.unit_rate, po["unit_rate"]) <= 0:
        return None  # billing below the PO rate isn't our problem

    over = m.line_total(invoice.qty, invoice.unit_rate) - m.line_total(invoice.qty, po["unit_rate"])
    claim, claim_ev = find_claim(invoice, shipment, APPROVAL_CLAIMS)
    message = (f"Billed at {inr(invoice.unit_rate)}/unit but the PO rate is {inr(po['unit_rate'])} "
               f"({m.pct_variance(invoice.unit_rate, po['unit_rate'])}% over), {inr(over)} too much before GST.")
    if claim:
        message += f" The note mentions '{claim}', but only a signed PO amendment changes the rate."

    evidence = [ev("invoice", "unit_rate", invoice.unit_rate), ev("po", "unit_rate", po["unit_rate"]),
                ev("invoice", "qty", invoice.qty)]
    if claim_ev:
        evidence.append(claim_ev)
    return Finding(
        type=FindingType.PRICE,
        severity=Severity.HIGH,
        message=message,
        evidence=evidence,
        impact_inr=float(m.impact_with_gst(over)),
        needs_reasoning=bool(claim),
        rule_ref=CLAUSES["price"],
    )


def _quantity(invoice, po, shipment):
    if invoice.qty is None:
        return None
    if shipment and shipment.get("received_qty") is None:
        # no receiver-accepted quantity: we can't check what we're paying for, so don't guess
        return Finding(
            type=FindingType.MISSING_EVIDENCE,
            severity=Severity.HIGH,
            message=f"No receiver-accepted quantity is recorded for shipment {shipment['shipment_id']}, "
                    f"so the {units(invoice.qty)} units billed can't be checked.",
            evidence=[ev("invoice", "qty", invoice.qty), ev("shipment", "received_qty", None)],
            needs_reasoning=True,
            rule_ref=CLAUSES["quantity"],
        )

    rate = po["unit_rate"] if po else invoice.unit_rate
    received = shipment.get("received_qty") if shipment else None
    damaged = (shipment or {}).get("damaged_qty") or 0
    if received is not None and invoice.qty > received:
        extra, against = invoice.qty - received, f"the receiver accepted {units(received)}"
        evidence = [ev("invoice", "qty", invoice.qty), ev("shipment", "received_qty", received),
                    ev("shipment", "damaged_qty", damaged)]
    elif received is None and po and invoice.qty > po["qty"]:
        extra, against = invoice.qty - po["qty"], f"the PO is for {units(po['qty'])}"
        evidence = [ev("invoice", "qty", invoice.qty), ev("po", "qty", po["qty"])]
    else:
        return None

    if rate is None:
        return None
    at_risk = m.line_total(extra, rate)
    return Finding(
        type=FindingType.QTY,
        severity=Severity.HIGH,
        message=f"Billed for {units(invoice.qty)} units but {against}: {units(extra)} units "
                f"({inr(at_risk)} before GST) may not be payable.",
        evidence=evidence,
        impact_inr=float(m.impact_with_gst(at_risk)),
        # with damaged units in the picture we can't tell what's payable until there's a disposition
        needs_reasoning=damaged > 0,
        rule_ref=CLAUSES["quantity"],
    )


def _damage(shipment):
    damaged = (shipment or {}).get("damaged_qty") or 0
    if damaged <= 0 or shipment.get("disposition"):
        return None
    return Finding(
        type=FindingType.DAMAGE,
        severity=Severity.MEDIUM,
        message=f"{units(damaged)} units arrived damaged and no disposition (return, credit or accept) "
                f"is recorded, so we can't say what's payable.",
        evidence=[ev("shipment", "damaged_qty", damaged), ev("shipment", "disposition", None)],
        needs_reasoning=True,
        rule_ref=CLAUSES["quantity"],
    )
