from app import config
from app.rules import CLAUSES, EXCEPTION_CLAIMS, ev, find_claim, inr
from app.rules.fuel_cap import approved_line_haul
from app.schemas import Finding, FindingType, Severity
from app.tools import math_tools as m


def _hm(hours: float) -> str:
    h = int(hours)
    return f"{h}h {round((hours - h) * 60)}m"


def check(invoice, po, shipment, history) -> list[Finding]:
    if not po or not shipment:
        return []  # match already raised MISSING_EVIDENCE for these

    due, receiver, carrier = po["due_time"], shipment.get("receiver_time"), shipment.get("carrier_time")
    if receiver is None:
        message = "No receiver-confirmed delivery time (proof of delivery) is on file, so the SLA can't be checked."
        if carrier:
            message += f" The carrier says it delivered at {carrier.replace('T', ' ')}, but carrier time doesn't count."
        return [Finding(
            type=FindingType.MISSING_EVIDENCE,
            severity=Severity.HIGH,
            message=message,
            evidence=[ev("shipment", "receiver_time", None),
                      ev("shipment", "pod_present", "yes" if shipment.get("pod_present") else "no"),
                      ev("shipment", "carrier_time", carrier)],
            needs_reasoning=True,
            rule_ref=CLAUSES["sla"],
        )]

    periods = m.sla_periods(due, receiver)
    base = approved_line_haul(invoice, po)
    if not periods or base is None or base <= 0:
        return []

    credit = m.sla_credit(base, periods)
    message = (f"Delivered {_hm(m.hours_late(due, receiver))} after the PO due time by the receiver's clock: "
               f"{periods} started 24h period{'s' if periods > 1 else ''} x {config.SLA_CREDIT_PCT:.0%} x {inr(base)} "
               f"= {inr(credit)} credit owed.")
    carrier_periods = m.sla_periods(due, carrier) if carrier else None
    if carrier_periods is not None and carrier_periods != periods:
        message += f" The carrier's time would give {carrier_periods}; the contract says use the receiver's."
    claim, claim_ev = find_claim(invoice, shipment, EXCEPTION_CLAIMS)
    if claim:
        message += f" The note mentions '{claim}', but there's no written customer approval, so the credit stands."

    return [Finding(
        type=FindingType.SLA,
        severity=Severity.HIGH,
        message=message,
        evidence=[
            ev("po", "due_time", due),
            ev("shipment", "receiver_time", receiver),
            ev("shipment", "carrier_time", carrier),
            ev("contract", "sla", f"{config.SLA_CREDIT_PCT:.0%} of line haul per started 24h"),
            *([claim_ev] if claim_ev else []),
        ],
        impact_inr=float(credit),  # pre-tax credit, GST not adjusted (plan assumption 2)
        needs_reasoning=bool(claim),
        rule_ref=CLAUSES["sla"] + (" " + CLAUSES["exceptions"] if claim else ""),
    )]
