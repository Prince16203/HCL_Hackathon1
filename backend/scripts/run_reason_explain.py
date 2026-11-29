"""Run reasoning [5] + explain [6] on hand-made findings for CT-550, IF-209, EC-944, HL-810.
Run from backend/:  python -m scripts.run_reason_explain"""
import json

from app import config
from app.graph.nodes.explain import explain_node
from app.graph.nodes.reasoning import reasoning_node
from app.schemas import Evidence, Finding, FindingType, Invoice, Severity

E = Evidence
CASES = {
    "CT-550": dict(
        po={"po_no": "PO-603", "unit_rate": 500, "qty": 10},
        shipment={"received_qty": 10, "damaged_qty": 0, "record_note": "Invoice says revised rate approved by email; signed amendment not attached."},
        findings=[
            Finding(type=FindingType.PRICE, severity=Severity.HIGH, needs_reasoning=True, impact_inr=590.00,
                    message="Unit rate INR 550.00 is above PO rate INR 500.00 for 10 units (INR 500.00 + GST INR 90.00).",
                    evidence=[E(source="invoice", field="unit_rate", value=550), E(source="po", field="unit_rate", value=500)],
                    rule_ref="The approved PO rate applies. A change needs a signed PO amendment."),
            Finding(type=FindingType.FUEL_CAP, severity=Severity.LOW, impact_inr=47.20,
                    message="Fuel INR 440.00 exceeds 8% of correct line haul INR 5,000.00 (cap INR 400.00); excess INR 40.00 + GST INR 7.20.",
                    evidence=[E(source="invoice", field="fuel", value=440), E(source="contract", field="fuel_cap_pct", value=8)],
                    rule_ref="Fuel surcharge is capped at 8% of line-haul value."),
        ]),
    "IF-209": dict(
        po={"po_no": "PO-609", "unit_rate": 400, "qty": 50},
        shipment={"received_qty": 48, "damaged_qty": 2, "record_note": "Receiver note says 2 units damaged; no disposition or credit record is included."},
        findings=[
            Finding(type=FindingType.DAMAGE, severity=Severity.MEDIUM, needs_reasoning=True, impact_inr=944.00,
                    message="Invoiced 50 units, receiver accepted 48, 2 damaged with no disposition (2 x INR 400.00 + GST).",
                    evidence=[E(source="invoice", field="qty", value=50), E(source="shipment", field="received_qty", value=48),
                              E(source="shipment", field="damaged_qty", value=2)],
                    rule_ref="Damaged goods need a recorded disposition."),
        ]),
    "EC-944": dict(
        po={"po_no": "PO-605", "due_time": "12-Dec-2026 17:00"},
        shipment={"carrier_time": "13-Dec-2026 16:50", "receiver_time": "13-Dec-2026 17:20",
                  "record_note": "Two delivery timestamps fall on different sides of the 24-hour point."},
        findings=[
            Finding(type=FindingType.SLA, severity=Severity.MEDIUM, needs_reasoning=True, impact_inr=800.00,
                    message="Receiver-confirmed delivery is 24h20m after PO due time: 2 started periods x 2% x INR 20,000.00 line haul. Carrier time would give 1 period (INR 400.00).",
                    evidence=[E(source="po", field="due_time", value="12-Dec-2026 17:00"),
                              E(source="shipment", field="receiver_time", value="13-Dec-2026 17:20"),
                              E(source="shipment", field="carrier_time", value="13-Dec-2026 16:50")],
                    rule_ref="Credit is 2% of line-haul for each started 24-hour period after the PO due time, using receiver-confirmed delivery time."),
        ]),
    "HL-810": dict(
        po={"po_no": "PO-608", "due_time": "15-Dec-2026 17:00"},
        shipment={"receiver_time": "17-Dec-2026 10:10",
                  "record_note": "Carrier note says road closure; customer approval record is not attached."},
        findings=[
            Finding(type=FindingType.SLA, severity=Severity.MEDIUM, needs_reasoning=True, impact_inr=480.00,
                    message="Receiver-confirmed delivery is 41h10m late: 2 started periods x 2% x INR 12,000.00 line haul.",
                    evidence=[E(source="po", field="due_time", value="15-Dec-2026 17:00"),
                              E(source="shipment", field="receiver_time", value="17-Dec-2026 10:10")],
                    rule_ref="A delay exception needs customer approval in writing."),
        ]),
}


def main():
    path = config.ROOT_DIR / "outputs" / "extracted.json"
    rows = {r["invoice_id"]: r for r in json.loads(path.read_text(encoding="utf-8"))}
    for inv_id, case in CASES.items():
        row = {k: v for k, v in rows[inv_id].items() if k in Invoice.model_fields}
        state = {"invoice_id": inv_id, "invoice": Invoice(**row), "po": case["po"],
                 "shipment": case["shipment"], "findings": case["findings"], "audit": []}
        state.update({k: v for k, v in reasoning_node(state).items() if k != "audit"})
        out = explain_node(state)
        print("=" * 80, f"\n{inv_id}")
        for f in state["findings"]:
            print(f"  {f.type.value:<10} impact={f.impact_inr:>8.2f} conf={f.confidence}  {f.message.split('| ')[-1]}")
        print(f"  ambiguous -> human review: {[f.type.value for f in state['ambiguous']]}")
        print("\nSUMMARY:\n" + out["summary"])
        print("\nDISPUTE EMAIL:\n" + (out["dispute_email"] or "(none: goes to human review)"))
        print("\nAUDIT:", out["audit"][0].output_summary)


if __name__ == "__main__":
    main()