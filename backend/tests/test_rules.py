import sys
from decimal import Decimal
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import config  # noqa: E402
from app.db import database  # noqa: E402
from app.graph.builder import run_invoice  # noqa: E402
from app.llm import client as llm_client  # noqa: E402
from app.rules.engine import run_rules  # noqa: E402
from app.schemas import DecisionType, Invoice  # noqa: E402
from app.tools import lookup_tools as lookup  # noqa: E402
from app.tools import math_tools as m  # noqa: E402


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "test.db")
    database.seed()


# ---- math tools: the plan's acceptance checks ----

def test_plan_acceptance_numbers():
    assert m.sla_periods("12-Dec-2026 17:00", "13-Dec-2026 17:20") == 2
    assert m.fuel_excess(3000, 30000) == 600
    assert m.gst(16200) == Decimal("2916.00")


# ---- math tools: each case from plan.md section 1 ----

def test_ct550_rate_over_po_plus_fuel_on_correct_line_haul():
    overcharge = m.line_total(10, 550) - m.line_total(10, 500)
    extra_fuel = m.fuel_excess(440, m.line_total(10, 500))
    assert overcharge == 500 and extra_fuel == 40
    assert m.impact_with_gst(overcharge + extra_fuel) == Decimal("637.20")


def test_df220_fuel_over_cap():
    assert m.fuel_cap(30000) == 2400
    assert m.impact_with_gst(m.fuel_excess(3000, 30000)) == Decimal("708.00")


def test_ec944_receiver_time_wins_over_carrier_time():
    due = "12-Dec-2026 17:00"
    assert m.sla_periods(due, "13-Dec-2026 16:50") == 1  # carrier
    assert m.sla_periods(due, "13-Dec-2026 17:20") == 2  # receiver, the one the contract uses
    assert m.sla_credit(20000, 2) == Decimal("800.00")


def test_hl810_late_by_41_hours():
    assert m.hours_late("15-Dec-2026 17:00", "17-Dec-2026 10:10") == pytest.approx(41.17)
    assert m.sla_periods("15-Dec-2026 17:00", "17-Dec-2026 10:10") == 2
    assert m.sla_credit(12000, 2) == Decimal("480.00")


def test_fm071_waiting_fee_with_gst():
    assert m.impact_with_gst(1800) == Decimal("2124.00")


def test_gp332_gst_undercharged():
    invoiced_gst = 2810.0  # float, like schemas.Invoice gives us
    assert m.money_diff(m.gst(16200), invoiced_gst) == 106
    assert not m.same_money(m.gst(16200), invoiced_gst)


def test_correct_gst_with_paise_is_not_flagged():
    # CT-550, FM-071, HL-810: invoice floats with paise must still match exactly
    assert m.gst(5940) == m.money(1069.2)
    assert m.same_money(m.gst(m.subtotal(12000, 960, 1800)), 2656.8, tolerance=0)
    assert m.same_money(m.gst(m.subtotal(12000, 960)), 2332.8, tolerance=0)


def test_damaged_units_at_risk():
    assert m.impact_with_gst(m.line_total(2, 250)) == Decimal("590.00")  # BL-118
    assert m.line_total(2, 400) == 800  # IF-209


def test_totals_add_up_for_ar401():
    line_haul = m.line_total(10, 1000)
    sub = m.subtotal(line_haul, 800)
    assert (line_haul, sub, m.gst(sub), sub + m.gst(sub)) == (10000, 10800, 1944, 12744)


# ---- math tools: edge cases ----

def test_sla_edges():
    due = "12-Dec-2026 17:00"
    assert m.sla_periods(due, "12-Dec-2026 16:59") == 0
    assert m.sla_periods(due, due) == 0
    assert m.sla_periods(due, "13-Dec-2026 17:00") == 1  # exactly 24h is still one period
    assert m.sla_periods(due, "13-Dec-2026 17:01") == 2
    assert m.sla_periods(due, None) is None
    assert m.sla_periods(due, "Not recorded") is None
    assert m.sla_periods("2026-12-12T17:00", "2026-12-13T17:20") == 2


def test_sla_seconds_past_the_boundary_still_start_a_period():
    due = "12-Dec-2026 17:00"
    assert m.sla_periods(due, "2026-12-13T17:00:10") == 2
    assert m.sla_periods(due, "2026-12-12T17:00:01") == 1


def test_sla_credit_takes_any_number_type():
    assert m.sla_credit(20000, 2) == m.sla_credit(20000, 2.0) == m.sla_credit(20000, "2") == Decimal("800.00")


def test_fuel_at_or_under_cap_is_fine():
    assert m.fuel_excess(2400, 30000) == 0
    assert m.fuel_excess(800, 10000) == 0


def test_money_is_exact():
    assert m.line_total(0.1, 3) == Decimal("0.30")
    assert m.money(2.675) == Decimal("2.68")
    assert m.pct_variance(550, 500) == 10
    assert m.pct_variance(5, 0) is None


# ---- database + lookups ----

def test_seed_loads_10_pos_and_10_shipments(db):
    with database.get_conn() as conn:
        assert conn.execute("SELECT count(*) FROM purchase_orders").fetchone()[0] == 10
        assert conn.execute("SELECT count(*) FROM shipments").fetchone()[0] == 10


def test_seed_twice_does_not_duplicate(db):
    assert database.seed() == (10, 10)
    with database.get_conn() as conn:
        assert conn.execute("SELECT count(*) FROM purchase_orders").fetchone()[0] == 10


def test_get_po(db):
    po = lookup.get_po("PO-603")
    assert po["vendor"] == "Cedar Transport" and po["unit_rate"] == 500 and po["qty"] == 10
    assert po["due_time"] == "2026-12-10T17:00"
    assert lookup.get_po(" po-603 ")["po_no"] == "PO-603"
    assert lookup.get_po("PO-999") is None
    assert lookup.get_po(None) is None


def test_get_shipment(db):
    bl = lookup.get_shipment("SH-702")
    assert (bl["received_qty"], bl["damaged_qty"], bl["pod_present"]) == (18, 2, True)
    assert bl["disposition"] is None

    ec = lookup.get_shipment("SH-705")
    assert (ec["carrier_time"], ec["receiver_time"]) == ("2026-12-13T16:50", "2026-12-13T17:20")

    assert lookup.get_shipment("SH-999") is None


def test_je045_has_no_proof_of_delivery(db):
    je = lookup.get_shipment("SH-710")
    assert je["received_qty"] is None and je["receiver_time"] is None
    assert je["pod_present"] is False
    assert je["carrier_time"] == "2026-12-17T16:10"


def test_get_history_finds_earlier_copy(db):
    with database.get_conn() as conn:
        conn.execute(
            "INSERT INTO invoices (id, invoice_no, vendor, po_no, total, hash) VALUES (?, ?, ?, ?, ?, ?)",
            ("inv-1", "AR-401", "Apex Roadways", "PO-601", 12744, "abc123"),
        )
    assert [h["id"] for h in lookup.get_history("apex roadways", "ar-401")] == ["inv-1"]
    assert lookup.get_history("Apex Roadways", "AR-401", exclude_id="inv-1") == []
    assert [h["id"] for h in lookup.get_history(None, None, file_hash="abc123")] == ["inv-1"]
    assert lookup.get_history("Delta Freight", "AR-401") == []
    assert lookup.get_history(None, None) == []


# ---- phase 2: rules on the 10 cases (golden invoices in data/samples) ----

def sample(stem) -> Invoice:
    return Invoice.model_validate_json((config.DATA_DIR / "samples" / f"{stem}.json").read_text(encoding="utf-8"))


def findings_for(stem, history=()):
    inv = sample(stem)
    found = run_rules(inv, lookup.get_po(inv.po_no), lookup.get_shipment(inv.shipment_id), list(history))
    return {f.type.value: f for f in found}


def remember(stem, inv):
    # phase 3's API does this after each run; tests do it by hand so duplicates can be caught
    with database.get_conn() as conn:
        conn.execute("INSERT INTO invoices (id, invoice_no, vendor, po_no, shipment_id, total) VALUES (?, ?, ?, ?, ?, ?)",
                     (stem, inv.invoice_no, inv.vendor, inv.po_no, inv.shipment_id, inv.total))


def test_c01_ar401_is_clean(db):
    assert findings_for("AR-401") == {}


def test_c01_copy_is_a_duplicate(db):
    remember("AR-401", sample("AR-401"))
    inv = sample("AR-401_copy")
    history = lookup.get_history(inv.vendor, inv.invoice_no, exclude_id="AR-401_copy")
    f = findings_for("AR-401_copy", history)
    assert list(f) == ["DUPLICATE"]
    assert f["DUPLICATE"].impact_inr == 12744 and "second channel" in f["DUPLICATE"].message


def test_c02_bl118_short_and_damaged(db):
    f = findings_for("BL-118")
    assert set(f) == {"QTY", "DAMAGE"}
    assert f["QTY"].impact_inr == 590 and f["QTY"].needs_reasoning
    assert f["DAMAGE"].needs_reasoning and f["DAMAGE"].impact_inr == 0


def test_c03_ct550_rate_and_fuel(db):
    f = findings_for("CT-550")
    assert set(f) == {"PRICE", "FUEL_CAP"}
    assert f["PRICE"].impact_inr == 590 and f["PRICE"].needs_reasoning  # "approved by email" claim
    assert f["FUEL_CAP"].impact_inr == pytest.approx(47.20)
    assert f["PRICE"].impact_inr + f["FUEL_CAP"].impact_inr == pytest.approx(637.20)


def test_c04_df220_fuel(db):
    f = findings_for("DF-220")
    assert list(f) == ["FUEL_CAP"] and f["FUEL_CAP"].impact_inr == 708
    assert "10.00%" in f["FUEL_CAP"].message


def test_c05_ec944_receiver_time(db):
    f = findings_for("EC-944")
    assert list(f) == ["SLA"] and f["SLA"].impact_inr == 800 and not f["SLA"].needs_reasoning
    assert "carrier's time would give 1" in f["SLA"].message
    assert {(e.source, e.field) for e in f["SLA"].evidence} >= {("shipment", "receiver_time"), ("shipment", "carrier_time")}


def test_c06_fm071_waiting_fee(db):
    f = findings_for("FM-071")
    assert list(f) == ["UNAPPROVED_CHARGE"] and f["UNAPPROVED_CHARGE"].impact_inr == 2124
    assert "Waiting fee" in f["UNAPPROVED_CHARGE"].message


def test_c07_gp332_gst_under(db):
    f = findings_for("GP-332")
    assert list(f) == ["GST"] and f["GST"].impact_inr == 0
    assert "under-charged by ₹106.00" in f["GST"].message


def test_c08_hl810_late_with_unproven_exception(db):
    f = findings_for("HL-810")
    assert list(f) == ["SLA"] and f["SLA"].impact_inr == 480
    assert f["SLA"].needs_reasoning and "road closure" in f["SLA"].message


def test_c09_if209_short_and_damaged(db):
    f = findings_for("IF-209")
    assert set(f) == {"QTY", "DAMAGE"}
    assert f["QTY"].impact_inr == 944  # 2 x 400 + GST, same basis as BL-118


def test_c10_je045_no_pod(db):
    f = findings_for("JE-045")
    assert list(f) == ["MISSING_EVIDENCE"] and f["MISSING_EVIDENCE"].needs_reasoning


def test_every_finding_points_at_real_fields(db):
    invoice_fields = set(Invoice.model_fields)
    for stem in ("BL-118", "CT-550", "DF-220", "EC-944", "FM-071", "GP-332", "HL-810", "IF-209", "JE-045"):
        for f in findings_for(stem).values():
            assert f.message and f.rule_ref and f.evidence
            for e in f.evidence:
                if e.source == "invoice":
                    assert e.field in invoice_fields, (stem, e.field)


# ---- phase 2: the graph end to end ----

EXPECTED = {
    "AR-401": "APPROVE", "AR-401_copy": "REJECT_DUPLICATE", "BL-118": "HUMAN_REVIEW", "CT-550": "DISPUTE",
    "DF-220": "DISPUTE", "EC-944": "DISPUTE", "FM-071": "DISPUTE", "GP-332": "HUMAN_REVIEW",
    "HL-810": "DISPUTE", "IF-209": "HUMAN_REVIEW", "JE-045": "HUMAN_REVIEW",
}


def test_graph_routes_all_11_like_the_plan(db):
    for stem, expected in EXPECTED.items():
        inv = sample(stem)
        result = run_invoice(invoice=inv, invoice_id=stem)
        remember(stem, inv)
        assert result["decision"].outcome.value == expected, stem
        assert result["waiting_for_human"] == (expected == "HUMAN_REVIEW"), stem


def test_audit_lists_every_step_in_order(db):
    steps = lambda stem: [a.step for a in run_invoice(invoice=sample(stem), invoice_id=stem)["audit"]]
    assert steps("DF-220") == ["validate", "match", "rules", "explain", "router"]
    assert steps("HL-810") == ["validate", "match", "rules", "reasoning", "explain", "router"]


def test_broken_totals_go_to_human_review(db):
    bad = sample("AR-401").model_copy(update={"total": 13000.0})
    result = run_invoice(invoice=bad, invoice_id="bad")
    assert result["validation_errors"] and "total" in result["validation_errors"][0]
    assert result["decision"].outcome == DecisionType.HUMAN_REVIEW and result["waiting_for_human"]
    assert [a.step for a in result["audit"]] == ["validate", "router"]


def test_missing_fields_go_to_human_review(db):
    result = run_invoice(invoice=sample("AR-401").model_copy(update={"qty": None}), invoice_id="noqty")
    assert "qty is missing" in result["validation_errors"]
    assert result["decision"].outcome == DecisionType.HUMAN_REVIEW


def test_unknown_po_and_wrong_vendor(db):
    unknown = run_invoice(invoice=sample("DF-220").model_copy(update={"po_no": "PO-999"}), invoice_id="x1")
    assert unknown["decision"].outcome == DecisionType.HUMAN_REVIEW
    assert any("PO-999" in f.message for f in unknown["findings"])

    wrong = run_invoice(invoice=sample("AR-401").model_copy(update={"vendor": "Someone Else"}), invoice_id="x2")
    assert wrong["decision"].outcome == DecisionType.HUMAN_REVIEW
    assert any("belongs to Apex Roadways" in f.message for f in wrong["findings"])


def test_pdf_through_the_whole_graph_without_llm(db, monkeypatch):
    monkeypatch.setattr(config, "GEMINI_API_KEY", "")
    llm_client.get_llm.cache_clear()
    try:
        result = run_invoice(source_file=config.INVOICES_DIR / "DF-220.pdf")
    finally:
        llm_client.get_llm.cache_clear()
    assert result["audit"][0].step == "extract" and "regex_fallback" in result["audit"][0].output_summary
    assert result["decision"].outcome == DecisionType.DISPUTE
    assert [f.type.value for f in result["findings"]] == ["FUEL_CAP"]
