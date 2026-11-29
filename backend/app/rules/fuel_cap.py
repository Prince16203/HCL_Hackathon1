from app import config
from app.rules import CLAUSES, ev, inr
from app.schemas import Finding, FindingType, Severity
from app.tools import math_tools as m


def approved_line_haul(invoice, po):
    """Line haul the fuel cap and SLA credit are based on: what was billed, but never more than the PO rate
    allows, so an inflated rate can't inflate the allowed fuel or the credit base."""
    billed = m.money(invoice.line_haul) if invoice.line_haul is not None else None
    if po and invoice.qty is not None:
        at_po_rate = m.line_total(invoice.qty, po["unit_rate"])
        return at_po_rate if billed is None else min(billed, at_po_rate)
    return billed


def check(invoice, po, shipment, history) -> list[Finding]:
    base = approved_line_haul(invoice, po)
    if invoice.fuel is None or base is None or base <= 0:
        return []
    excess = m.fuel_excess(invoice.fuel, base)
    if excess <= 0:
        return []

    at_po_rate = invoice.line_haul is not None and base < m.money(invoice.line_haul)
    return [Finding(
        type=FindingType.FUEL_CAP,
        severity=Severity.HIGH,
        message=f"Fuel surcharge {inr(invoice.fuel)} is {m.pct_of(invoice.fuel, base)}% of line haul {inr(base)}"
                f"{' (at the PO rate)' if at_po_rate else ''}. The cap is {config.FUEL_CAP_PCT:.0%} "
                f"({inr(m.fuel_cap(base))}), so {inr(excess)} is over.",
        evidence=[
            ev("invoice", "fuel", invoice.fuel),
            ev("invoice", "line_haul", invoice.line_haul),
            *([ev("po", "unit_rate", po["unit_rate"])] if at_po_rate else []),
            ev("contract", "fuel", f"capped at {config.FUEL_CAP_PCT:.0%} of line haul"),
        ],
        impact_inr=float(m.impact_with_gst(excess)),
        rule_ref=CLAUSES["fuel"],
    )]
