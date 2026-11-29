import sys
from decimal import Decimal
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import config  # noqa: E402
from app.db import database  # noqa: E402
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
