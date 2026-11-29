"""[2] Validate: is the invoice complete and does it add up on its own terms?
GST vs 18% is NOT checked here; that's a rule finding (GP-332's own arithmetic is fine)."""
from app.graph.state import InvoiceState
from app.rules import inr
from app.tools import math_tools as m

REQUIRED = ("vendor", "invoice_no", "po_no", "shipment_id", "qty", "unit_rate", "line_haul", "subtotal", "gst", "total")
MUST_BE_POSITIVE = ("qty", "unit_rate", "line_haul", "subtotal", "total")
NOT_NEGATIVE = ("fuel", "other_charge", "gst")


def validate_node(state: InvoiceState) -> dict:
    inv = state.get("invoice")
    if inv is None:
        return {"validation_errors": ["Nothing could be read from the PDF."]}

    errors = [f"{field} is missing" for field in REQUIRED if getattr(inv, field) in (None, "")]
    if errors:
        return {"validation_errors": errors}

    # credit notes and negative lines need their own process, not this one
    errors += [f"{field} must be more than zero (got {getattr(inv, field)})"
               for field in MUST_BE_POSITIVE if getattr(inv, field) <= 0]
    errors += [f"{field} can't be negative (got {getattr(inv, field)})"
               for field in NOT_NEGATIVE if (getattr(inv, field) or 0) < 0]
    if errors:
        return {"validation_errors": errors}

    checks = (
        ("line haul", inv.line_haul, m.line_total(inv.qty, inv.unit_rate), "qty x unit rate"),
        ("subtotal", inv.subtotal, m.subtotal(inv.line_haul, inv.fuel or 0, inv.other_charge or 0),
         "line haul + fuel + other"),
        ("total", inv.total, m.invoice_total(inv.subtotal, inv.gst), "subtotal + GST"),
    )
    for name, printed, expected, how in checks:
        if not m.same_money(printed, expected):
            errors.append(f"{name} is printed as {inr(printed)} but {how} = {inr(expected)}")
    return {"validation_errors": errors}
