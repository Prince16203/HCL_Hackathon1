import re

from app.schemas import Evidence

CLAUSES = {
    "fuel": "Fuel surcharge is capped at 8% of line-haul value.",
    "price": "The approved PO rate applies. A change needs a signed PO amendment.",
    "quantity": "Compare invoice quantity with receiver-accepted quantity. Damaged goods need a recorded disposition.",
    "extra_charges": "An accessorial charge needs PO approval or supporting evidence.",
    "sla": "Credit is 2% of line-haul for each started 24-hour period after the PO due time, "
           "using receiver-confirmed delivery time.",
    "exceptions": "A delay exception needs customer approval in writing.",
    "tax": "Use 18% GST for this exercise.",
    "duplicate": "Each invoice is paid once (duplicate submission check).",
}

# free-text claims the contract cares about. A claim is never evidence; it only flags the finding for reasoning.
APPROVAL_CLAIMS = ("approved by email", "approval by email", "approved via email", "email approval",
                   "revised rate", "verbal approval", "approved on call", "approved over phone")
EXCEPTION_CLAIMS = ("road closure", "road closed", "bad weather", "weather delay", "due to weather", "heavy rain",
                    "flood", "strike", "accident", "force majeure", "exception")
NEGATION = re.compile(r"\b(no|not|without|never|nor)\b[^.;]{0,25}$")


def ev(source, field, value=None) -> Evidence:
    if value is not None and not isinstance(value, str):
        value = float(value)
    return Evidence(source=source, field=field, value=value)


def inr(amount) -> str:
    return f"₹{float(amount):,.2f}"


def units(qty) -> str:
    return f"{float(qty):g}"


def find_claim(invoice, shipment, claims):
    """First claim mentioned in the invoice notes or the shipment note, as (claim, evidence).
    Whole words only, and "no exception claimed" style negations don't count."""
    sources = [("invoice", "notes", note) for note in invoice.notes]
    if shipment and shipment.get("note"):
        sources.append(("shipment", "note", shipment["note"]))
    for source, field, text in sources:
        lowered = text.lower()
        for claim in claims:
            for m in re.finditer(rf"\b{re.escape(claim)}\b", lowered):
                if not NEGATION.search(lowered[:m.start()]):
                    return claim, ev(source, field, text)
    return None, None


def quoted(text: str) -> str | None:
    m = re.search(r"[“\"]([^”\"]+)[”\"]", text)
    return m.group(1) if m else None
