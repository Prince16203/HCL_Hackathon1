import sys
from decimal import Decimal
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi import Depends, FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import auth, config  # noqa: E402
from app.db import database  # noqa: E402
from app.graph.builder import run_invoice  # noqa: E402
from app.llm import client as llm_client  # noqa: E402
from app.rules.engine import run_rules  # noqa: E402
from app.schemas import DecisionType, Invoice  # noqa: E402
from app.tools import lookup_tools as lookup, math_tools as m, ml_risk  # noqa: E402

EXPECTED = {  # plan.md section 1
    "AR-401": "APPROVE", "AR-401_copy": "REJECT_DUPLICATE", "BL-118": "HUMAN_REVIEW", "CT-550": "DISPUTE",
    "DF-220": "DISPUTE", "EC-944": "DISPUTE", "FM-071": "DISPUTE", "GP-332": "HUMAN_REVIEW",
    "HL-810": "DISPUTE", "IF-209": "HUMAN_REVIEW", "JE-045": "HUMAN_REVIEW",
}
IMPACT = {"BL-118": 590, "CT-550": 637.20, "DF-220": 708, "EC-944": 800, "FM-071": 2124, "HL-810": 480, "IF-209": 944}


@pytest.fixture(autouse=True)
def no_llm(monkeypatch):
    monkeypatch.setattr(config, "GEMINI_API_KEY", "")  # tests never call Gemini, fallbacks only
    llm_client.get_llm.cache_clear()
    yield
    llm_client.get_llm.cache_clear()


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "test.db")
    database.seed()


def sample(stem, **changes) -> Invoice:
    inv = Invoice.model_validate_json((config.DATA_DIR / "samples" / f"{stem}.json").read_text(encoding="utf-8"))
    return inv.model_copy(update=changes)


def rules_for(inv, shipment=None):
    return run_rules(inv, lookup.get_po(inv.po_no), shipment or lookup.get_shipment(inv.shipment_id))


def remember(stem, inv):
    with database.get_conn() as conn:
        conn.execute("INSERT INTO invoices (id, invoice_no, vendor, po_no, shipment_id, total) VALUES (?, ?, ?, ?, ?, ?)",
                     (stem, inv.invoice_no, inv.vendor, inv.po_no, inv.shipment_id, inv.total))


def run_all():
    out = {}
    for stem in EXPECTED:
        out[stem] = run_invoice(invoice=sample(stem), invoice_id=stem)
        remember(stem, sample(stem))
    return out


# ---- math ----

def test_math():
    assert m.sla_periods("12-Dec-2026 17:00", "13-Dec-2026 17:20") == 2  # started periods count
    assert m.sla_periods("12-Dec-2026 17:00", "13-Dec-2026 16:50") == 1
    assert m.sla_periods("12-Dec-2026 17:00", "13-Dec-2026 17:00") == 1
    assert m.sla_periods("12-Dec-2026 17:00", "2026-12-13T17:00:10") == 2
    assert m.sla_periods("12-Dec-2026 17:00", None) is None
    assert m.fuel_excess(3000, 30000) == 600 and m.fuel_excess(2400, 30000) == 0
    assert m.gst(16200) == Decimal("2916.00") and m.gst(5940) == m.money(1069.2)
    assert m.money_diff(m.gst(16200), 2810.0) == 106
    assert m.sla_credit(20000, 2.0) == Decimal("800.00") and m.impact_with_gst(1800) == Decimal("2124.00")
    assert m.line_total(0.1, 3) == Decimal("0.30") and m.money(2.675) == Decimal("2.68")


# ---- database ----

def test_seed_and_lookups(db):
    assert database.seed() == (10, 10)  # safe to run twice
    assert lookup.get_po(" po-603 ")["unit_rate"] == 500 and lookup.get_po("PO-999") is None
    assert lookup.get_shipment("SH-710")["pod_present"] is False  # JE-045 has no POD
    assert lookup.get_shipment("SH-705")["receiver_time"] == "2026-12-13T17:20"


# ---- the 11 sample invoices end to end ----

def test_all_11_like_the_plan(db):
    results = run_all()
    for stem, expected in EXPECTED.items():
        r = results[stem]
        assert r["decision"].outcome.value == expected, stem
        assert r["waiting_for_human"] == (expected == "HUMAN_REVIEW"), stem
        if stem in IMPACT:
            assert sum(f.impact_inr for f in r["findings"]) == pytest.approx(IMPACT[stem]), stem
    assert results["AR-401"]["decision"].reason.startswith("No check required")
    assert "carrier's time would give 1" in results["EC-944"]["findings"][0].message
    assert "under-charged by ₹106.00" in results["GP-332"]["findings"][0].message
    assert [f.type.value for f in results["JE-045"]["findings"]] == ["MISSING_EVIDENCE", "MISSING_EVIDENCE"]
    steps = lambda stem: [a.step for a in results[stem]["audit"]]
    assert steps("AR-401") == ["validate", "match", "rules", "ml_score", "router"]
    assert steps("HL-810") == ["validate", "match", "rules", "ml_score", "reasoning", "explain", "router"]


def test_pdf_path_without_llm(db):
    r = run_invoice(source_file=config.INVOICES_DIR / "DF-220.pdf")
    assert "regex_fallback" in r["audit"][0].output_summary and r["decision"].outcome == DecisionType.DISPUTE


# ---- duplicates ----

def test_duplicates(db):
    run_all()
    assert run_invoice(invoice=sample("AR-401"), invoice_id="AR-401")["decision"].outcome == DecisionType.APPROVE
    assert run_invoice(invoice=sample("AR-401_copy"))["decision"].outcome == DecisionType.REJECT_DUPLICATE  # id from the file
    retyped = run_invoice(invoice=sample("EC-944", invoice_no="EC-944A", source_file="EC-944A.pdf"))
    assert retyped["decision"].outcome == DecisionType.REJECT_DUPLICATE and len(retyped["findings"]) == 1


# ---- things that must go to a person instead of a silent approve or a crash ----

def test_missing_or_broken_data_goes_to_review(db, tmp_path):
    with database.get_conn() as conn:
        conn.execute("UPDATE shipments SET received_qty = NULL WHERE shipment_id = 'SH-701'")
    review = DecisionType.HUMAN_REVIEW
    assert run_invoice(invoice=sample("AR-401"), invoice_id="a")["decision"].outcome == review
    assert run_invoice(invoice=sample("AR-401", total=13000.0), invoice_id="b")["validation_errors"]
    assert run_invoice(invoice=sample("HL-810", qty=-8.0), invoice_id="c")["decision"].outcome == review
    assert run_invoice(invoice=Invoice(source_file="scan.pdf"))["decision"].outcome == review
    junk = tmp_path / "junk.pdf"
    junk.write_bytes(b"not a pdf")
    assert run_invoice(source_file=junk)["decision"].outcome == review

    wrong = run_invoice(invoice=sample("DF-220", shipment_id="SH-705"), invoice_id="d")
    assert wrong["shipment"] is None and not [f for f in wrong["findings"] if f.type.value in ("QTY", "SLA")]
    other = run_invoice(invoice=sample("CT-550", vendor="Other Co"), invoice_id="e")
    assert other["po"] is None and other["decision"].outcome == review


def test_claims_and_edge_amounts(db):
    no_claim = rules_for(sample("EC-944", notes=["Vendor note: No exception claimed; delivered late."]))[0]
    assert no_claim.type.value == "SLA" and not no_claim.needs_reasoning
    cheap = sample("DF-220", unit_rate=900.0, line_haul=27000.0, fuel=2400.0, subtotal=29400.0, gst=5292.0, total=34692.0)
    assert rules_for(cheap)[0].impact_inr == pytest.approx(283.20)  # fuel cap on the billed line haul
    po = {**lookup.get_po("PO-606"), "approved_charges": 1000.0}
    charge = run_rules(sample("FM-071"), po, lookup.get_shipment("SH-706"))[0]
    assert charge.impact_inr == pytest.approx(944.0) and "₹800.00 isn't approved" in charge.message


# ---- ML risk score ----

def test_ml_risk(db):
    risk = lambda stem: ml_risk.assess(sample(stem), lookup.get_po(sample(stem).po_no),
                                       lookup.get_shipment(sample(stem).shipment_id), [])
    assert risk("AR-401").score < config.ML_RISK_THRESHOLD
    assert any("fuel is 10.0%" in r for r in risk("DF-220").reasons)
    assert any("extra charges" in r for r in risk("FM-071").reasons)
    assert any("unit rate is +10.0%" in r for r in risk("CT-550").reasons)

    X, who = ml_risk.synthetic_normal(n=1000, seed=7)
    scores = [ml_risk.score(dict(zip(ml_risk.NAMES, row)), v).score for row, v in zip(X, who)]
    assert sum(s < config.ML_RISK_THRESHOLD for s in scores) / len(scores) >= 0.98

    odd = run_invoice(invoice=sample("AR-401", fuel=100.0, subtotal=10100.0, gst=1818.0, total=11918.0, source_file="odd.pdf"))
    assert odd["findings"] == [] and "looks unusual" in odd["decision"].reason  # no rule broken, still unusual
    full = run_invoice(invoice=sample("AR-401"), invoice_id="AR-401", full_check=True)
    assert "explain" in [a.step for a in full["audit"]] and full["decision"].outcome == DecisionType.APPROVE


# ---- JWT ----

def test_jwt(db):
    app = FastAPI()
    app.get("/me")(lambda user=Depends(auth.current_user): user)
    app.post("/approve")(lambda user=Depends(auth.require_role("approver")): {"by": user["email"]})
    c = TestClient(app)
    bearer = lambda email, pw: {"Authorization": f"Bearer {auth.create_token(auth.authenticate(email, pw))}"}

    assert auth.authenticate("approver@demo.in", "nope") is None
    assert c.get("/me").status_code == 401 and c.get("/me", headers={"Authorization": "Bearer x"}).status_code == 401
    assert c.post("/approve", headers=bearer("clerk@demo.in", "clerk123")).status_code == 403
    assert c.post("/approve", headers=bearer("approver@demo.in", "approver123")).json() == {"by": "approver@demo.in"}
    expired = auth.create_token({"email": "x", "name": "x", "role": "approver"}, expires_minutes=-1)
    assert c.get("/me", headers={"Authorization": f"Bearer {expired}"}).status_code == 401
