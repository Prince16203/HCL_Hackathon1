from app import config
from app.rules import CLAUSES, ev, inr
from app.schemas import Finding, FindingType, Severity
from app.tools import math_tools as m


def approved_line_haul(invoice, po):
    # line haul at the PO rate, so an inflated rate can't inflate the allowed fuel (or the SLA credit base)
    if po and invoice.qty is not None:
        return m.line_total(invoice.qty, po["unit_rate"])
    return m.money(invoice.line_haul) if invoice.line_haul is not None else None


def check(invoice, po, shipment, history) -> list[Finding]:
    base = approved_line_haul(invoice, po)
    if invoice.fuel is None or base is None:
        return []
    excess = m.fuel_excess(invoice.fuel, base)
    if excess <= 0:
        return []

    at_po_rate = po is not None and not m.same_money(base, invoice.line_haul or 0, tolerance=0)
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
            ev("contract", "fuel_cap_pct", config.FUEL_CAP_PCT * 100),
        ],
        impact_inr=float(m.impact_with_gst(excess)),
        rule_ref=CLAUSES["fuel"],
    )]
