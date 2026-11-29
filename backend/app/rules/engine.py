from app.rules import duplicate, fuel_cap, gst, price_qty, sla, unapproved_charge
from app.schemas import Finding, Invoice

RULES = (price_qty, fuel_cap, sla, gst, unapproved_charge)


def run_rules(invoice: Invoice, po: dict | None = None, shipment: dict | None = None,
              history: list[dict] | None = None) -> list[Finding]:
    # a duplicate is rejected whole; its impact already includes everything the other rules would find
    dupes = duplicate.check(invoice, po, shipment, history or [])
    if dupes:
        return dupes
    findings = []
    for rule in RULES:
        findings.extend(rule.check(invoice, po, shipment, history or []))
    return findings
