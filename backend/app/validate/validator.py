"""[2] Validate + normalize: is the invoice complete and does it add up on its own terms?
GST vs 18% is NOT checked here; that's a rule finding (GP-332's own arithmetic is fine)."""
from app.rules import inr
from app.schemas import Invoice
from app.tools import math_tools as m

REQUIRED = ("vendor", "invoice_no", "po_no", "shipment_id", "qty", "unit_rate", "line_haul", "subtotal", "gst", "total")
MUST_BE_POSITIVE = ("qty", "unit_rate", "line_haul", "subtotal", "total")
NOT_NEGATIVE = ("fuel", "other_charge", "gst")


def validate(inv: Invoice | None) -> list[str]:
    if inv is None:
        return ["Nothing could be read from the PDF."]

    errors = [f"{field} is missing" for field in REQUIRED if getattr(inv, field) in (None, "")]
    if errors:
        return errors

    # credit notes and negative lines need their own process, not this one
    errors += [f"{field} must be more than zero (got {getattr(inv, field)})"
               for field in MUST_BE_POSITIVE if getattr(inv, field) <= 0]
    errors += [f"{field} can't be negative (got {getattr(inv, field)})"
               for field in NOT_NEGATIVE if (getattr(inv, field) or 0) < 0]
    if errors:
        return errors

    checks = (
        ("line haul", inv.line_haul, m.line_total(inv.qty, inv.unit_rate), "qty x unit rate"),
        ("subtotal", inv.subtotal, m.subtotal(inv.line_haul, inv.fuel or 0, inv.other_charge or 0),
         "line haul + fuel + other"),
        ("total", inv.total, m.invoice_total(inv.subtotal, inv.gst), "subtotal + GST"),
    )
    for name, printed, expected, how in checks:
        if not m.same_money(printed, expected):
            errors.append(f"{name} is printed as {inr(printed)} but {how} = {inr(expected)}")
    return errors
