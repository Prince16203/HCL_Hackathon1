import sys
from decimal import Decimal
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi import Depends, FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import auth, config  # noqa: E402
from app.db import database  # noqa: E402
from app.graph.nodes.validate import validate_node  # noqa: E402
from app.tools import ml_risk  # noqa: E402
from app.graph.builder import run_invoice  # noqa: E402
from app.llm import client as llm_client  # noqa: E402
from app.rules.engine import run_rules  # noqa: E402
from app.schemas import DecisionType, Invoice  # noqa: E402
from app.tools import lookup_tools as lookup  # noqa: E402
from app.tools import math_tools as m  # noqa: E402


@pytest.fixture(autouse=True)
def no_llm(monkeypatch):
    # tests never call Gemini: fast, free and the same every run (extract/reasoning/explain use their fallbacks)
    monkeypatch.setattr(config, "GEMINI_API_KEY", "")
    llm_client.get_llm.cache_clear()
    yield
    llm_client.get_llm.cache_clear()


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
    inv = sample("JE-045")
    found = run_rules(inv, lookup.get_po(inv.po_no), lookup.get_shipment(inv.shipment_id), [])
    assert [f.type.value for f in found] == ["MISSING_EVIDENCE", "MISSING_EVIDENCE"]  # quantity, then delivery time
    assert all(f.needs_reasoning and f.impact_inr == 0 for f in found)
    assert "quantity" in found[0].message and "SLA" in found[1].message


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
    assert steps("DF-220") == ["validate", "match", "rules", "ml_score", "explain", "router"]
    assert steps("HL-810") == ["validate", "match", "rules", "ml_score", "reasoning", "explain", "router"]
    assert steps("AR-401") == ["validate", "match", "rules", "ml_score", "router"]  # fast path, no LLM step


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


# ---- fixes from the phase 2 review ----

def run_all_and_remember():
    for stem in EXPECTED:
        inv = sample(stem)
        run_invoice(invoice=inv, invoice_id=stem)
        remember(stem, inv)


def test_rechecking_the_original_after_its_copy_still_approves(db):
    run_all_and_remember()
    again = run_invoice(invoice=sample("AR-401"), invoice_id="AR-401")
    assert again["decision"].outcome == DecisionType.APPROVE
    copy_again = run_invoice(invoice=sample("AR-401_copy"), invoice_id="AR-401_copy")
    assert copy_again["decision"].outcome == DecisionType.REJECT_DUPLICATE


def test_copy_without_an_id_is_still_caught(db):
    remember("AR-401", sample("AR-401"))
    result = run_invoice(invoice=sample("AR-401_copy"))  # id comes from source_file, not invoice_no
    assert result["invoice_id"] == "AR-401_copy"
    assert result["decision"].outcome == DecisionType.REJECT_DUPLICATE


def test_retyped_invoice_number_is_a_duplicate(db):
    remember("EC-944", sample("EC-944"))
    retyped = sample("EC-944").model_copy(update={"invoice_no": "EC-944A", "source_file": "EC-944A.pdf"})
    result = run_invoice(invoice=retyped)
    assert result["decision"].outcome == DecisionType.REJECT_DUPLICATE
    assert [f.type.value for f in result["findings"]] == ["DUPLICATE"]  # nothing double-counted on top
    assert "new number" in result["findings"][0].message


def test_missing_received_qty_is_not_auto_approved(db):
    with database.get_conn() as conn:
        conn.execute("UPDATE shipments SET received_qty = NULL WHERE shipment_id = 'SH-701'")
    result = run_invoice(invoice=sample("AR-401"), invoice_id="AR-401")
    assert result["decision"].outcome == DecisionType.HUMAN_REVIEW
    assert any("receiver-accepted quantity" in f.message for f in result["findings"])


def test_wrong_shipment_or_vendor_gives_no_made_up_amounts(db):
    wrong_ship = run_invoice(invoice=sample("DF-220").model_copy(update={"shipment_id": "SH-705"}), invoice_id="w1")
    assert wrong_ship["shipment"] is None
    assert not [f for f in wrong_ship["findings"] if f.type.value in ("QTY", "SLA")]
    wrong_vendor = run_invoice(invoice=sample("CT-550").model_copy(update={"vendor": "Other Co"}), invoice_id="w2")
    assert wrong_vendor["po"] is None
    assert not [f for f in wrong_vendor["findings"] if f.type.value in ("PRICE", "FUEL_CAP")]
    assert wrong_vendor["decision"].outcome == DecisionType.HUMAN_REVIEW


def test_negated_or_unrelated_words_are_not_claims(db):
    notes = ("Vendor note: No exception claimed; delivered late.", "Vendor note: Disclosure: rates per PO.",
             "Vendor note: No accident or delay reported by driver.")
    for note in notes:
        inv = sample("EC-944").model_copy(update={"notes": [note]})
        f = run_rules(inv, lookup.get_po(inv.po_no), lookup.get_shipment(inv.shipment_id))[0]
        assert f.type.value == "SLA" and not f.needs_reasoning, note
    inv = sample("CT-550").model_copy(update={"notes": ["Vendor note: No revised rate was agreed; billing error."]})
    shipment = {**lookup.get_shipment(inv.shipment_id), "note": None}  # CT-550's record note really does claim it
    price = run_rules(inv, lookup.get_po(inv.po_no), shipment)[0]
    assert price.type.value == "PRICE" and not price.needs_reasoning


def test_claim_evidence_points_at_where_the_claim_was(db):
    f = findings_for("HL-810")["SLA"]
    claim = [e for e in f.evidence if e.value and "road closure" in str(e.value).lower()]
    assert claim and (claim[0].source, claim[0].field) in {("invoice", "notes"), ("shipment", "note")}


def test_fuel_and_sla_use_the_billed_line_haul_when_under_po_rate(db):
    cheap = sample("DF-220").model_copy(update={"unit_rate": 900.0, "line_haul": 27000.0, "fuel": 2400.0,
                                                "subtotal": 29400.0, "gst": 5292.0, "total": 34692.0})
    f = {x.type.value: x for x in run_rules(cheap, lookup.get_po("PO-604"), lookup.get_shipment("SH-704"))}
    assert f["FUEL_CAP"].impact_inr == pytest.approx(283.20)  # 2400 - 8% of 27,000 = 240, + GST


def test_partly_approved_charge_states_the_right_amount(db):
    po = {**lookup.get_po("PO-606"), "approved_charges": 1000.0}
    f = run_rules(sample("FM-071"), po, lookup.get_shipment("SH-706"))
    charge = [x for x in f if x.type.value == "UNAPPROVED_CHARGE"][0]
    assert charge.impact_inr == pytest.approx(944.0)
    assert "₹1,000.00 is approved" in charge.message and "₹800.00 isn't approved" in charge.message


def test_negative_or_zero_amounts_fail_validation():
    bad = sample("HL-810").model_copy(update={"qty": -8.0})
    assert any("qty must be more than zero" in e for e in validate_node({"invoice": bad})["validation_errors"])


def test_half_read_invoice_goes_to_review_instead_of_crashing(db):
    result = run_invoice(invoice=Invoice(source_file="scan.pdf"))
    assert result["invoice_id"] == "scan"
    assert result["decision"].outcome == DecisionType.HUMAN_REVIEW and result["validation_errors"]


def test_corrupt_pdf_goes_to_review_instead_of_crashing(db, tmp_path):
    junk = tmp_path / "upload.pdf"
    junk.write_bytes(b"this is not a pdf at all")
    result = run_invoice(source_file=junk)
    assert result["audit"][0].step == "extract" and "method=failed" in result["audit"][0].output_summary
    assert result["decision"].outcome == DecisionType.HUMAN_REVIEW


# ---- ML risk score ----

def risk_for(stem):
    inv = sample(stem)
    return ml_risk.assess(inv, lookup.get_po(inv.po_no), lookup.get_shipment(inv.shipment_id), [])


def test_ar401_needs_no_check(db):
    risk = risk_for("AR-401")
    assert risk.score < config.ML_RISK_THRESHOLD and not risk.needs_check
    result = run_invoice(invoice=sample("AR-401"), invoice_id="AR-401")
    assert result["decision"].outcome == DecisionType.APPROVE and "No check required" in result["decision"].reason
    assert result["risk"].score == risk.score


def test_known_problem_invoices_score_high_with_the_right_reason(db):
    assert any("fuel is 10.0%" in r for r in risk_for("DF-220").reasons)
    assert any("extra charges" in r for r in risk_for("FM-071").reasons)
    assert any("unit rate is +10.0%" in r for r in risk_for("CT-550").reasons)
    for stem in ("DF-220", "FM-071", "CT-550"):
        assert risk_for(stem).needs_check, stem


def test_fresh_normal_invoices_mostly_score_low():
    X, vendors = ml_risk.synthetic_normal(n=1500, seed=7)
    scores = [ml_risk.score(dict(zip(ml_risk.FEATURES, row)), v).score for row, v in zip(X, vendors)]
    assert sum(s < config.ML_RISK_THRESHOLD for s in scores) / len(scores) >= 0.98


def test_rule_clean_but_unusual_goes_to_a_person(db):
    # fuel at 1% breaks no rule, but nobody bills like that
    odd = sample("AR-401").model_copy(update={"fuel": 100.0, "subtotal": 10100.0, "gst": 1818.0, "total": 11918.0,
                                              "source_file": "odd.pdf"})
    result = run_invoice(invoice=odd)
    assert result["findings"] == []
    assert result["decision"].outcome == DecisionType.HUMAN_REVIEW and "looks unusual" in result["decision"].reason


def test_full_check_runs_every_step_and_ar401_stays_clean(db):
    result = run_invoice(invoice=sample("AR-401"), invoice_id="AR-401", full_check=True)
    assert "explain" in [a.step for a in result["audit"]]
    assert result["decision"].outcome == DecisionType.APPROVE


# ---- JWT login ----

def test_passwords_are_hashed_and_checked(db):
    stored = auth.hash_password("clerk123")
    assert stored != "clerk123" and auth.verify_password("clerk123", stored)
    assert not auth.verify_password("wrong", stored)
    assert auth.authenticate("approver@demo.in", "approver123")["role"] == "approver"
    assert auth.authenticate("approver@demo.in", "nope") is None


def test_tokens_roles_and_expiry(db):
    app = FastAPI()

    @app.get("/me")
    def me(user=Depends(auth.current_user)):
        return user

    @app.post("/approve")
    def approve(user=Depends(auth.require_role("approver"))):
        return {"ok": True, "by": user["email"]}

    client = TestClient(app)
    clerk = auth.create_token(auth.authenticate("clerk@demo.in", "clerk123"))
    approver = auth.create_token(auth.authenticate("approver@demo.in", "approver123"))

    def bearer(token):
        return {"Authorization": f"Bearer {token}"}

    assert client.get("/me").status_code == 401
    assert client.get("/me", headers=bearer("garbage")).status_code == 401
    assert client.get("/me", headers=bearer(clerk)).json()["email"] == "clerk@demo.in"
    assert client.post("/approve", headers=bearer(clerk)).status_code == 403
    assert client.post("/approve", headers=bearer(approver)).json() == {"ok": True, "by": "approver@demo.in"}

    expired = auth.create_token({"email": "x@demo.in", "name": "x", "role": "approver"}, expires_minutes=-1)
    assert client.get("/me", headers=bearer(expired)).status_code == 401
