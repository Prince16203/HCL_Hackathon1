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

# free-text claims the contract cares about; a claim is never evidence, it just flags the finding for reasoning
APPROVAL_CLAIMS = ("approved by email", "approval by email", "revised rate", "verbal approval", "approved on call")
EXCEPTION_CLAIMS = ("road closure", "closure", "weather", "strike", "flood", "accident", "force majeure", "exception")


def ev(source, field, value=None) -> Evidence:
    if value is not None and not isinstance(value, str):
        value = float(value)
    return Evidence(source=source, field=field, value=value)


def inr(amount) -> str:
    return f"₹{float(amount):,.2f}"


def units(qty) -> str:
    return f"{float(qty):g}"


def notes_text(invoice, shipment) -> str:
    parts = list(invoice.notes)
    if shipment and shipment.get("note"):
        parts.append(shipment["note"])
    return " ".join(parts).lower()


def find_claim(text: str, claims) -> str | None:
    return next((c for c in claims if c in text), None)


def quoted(text: str) -> str | None:
    m = re.search(r"[“\"]([^”\"]+)[”\"]", text)
    return m.group(1) if m else None
