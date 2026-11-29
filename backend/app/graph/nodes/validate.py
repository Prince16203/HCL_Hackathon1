"""[2] Validate: is the invoice complete and does it add up on its own terms?
GST vs 18% is NOT checked here; that's a rule finding (GP-332's own arithmetic is fine)."""
from app.graph.state import InvoiceState
from app.rules import inr
from app.tools import math_tools as m

REQUIRED = ("vendor", "invoice_no", "po_no", "shipment_id", "qty", "unit_rate", "line_haul", "subtotal", "gst", "total")


def validate_node(state: InvoiceState) -> dict:
    inv = state.get("invoice")
    if inv is None:
        return {"validation_errors": ["Nothing could be read from the PDF."]}

    errors = [f"{field} is missing" for field in REQUIRED if getattr(inv, field) in (None, "")]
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
