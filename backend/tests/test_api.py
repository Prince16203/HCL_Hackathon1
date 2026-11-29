import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient  # noqa: E402

from app import config  # noqa: E402
from app.api import service  # noqa: E402
from app.llm import client as llm_client  # noqa: E402
from app.main import app  # noqa: E402

EXPECTED = {
    "AR-401": "APPROVE", "AR-401_copy": "REJECT_DUPLICATE", "BL-118": "HUMAN_REVIEW", "CT-550": "DISPUTE",
    "DF-220": "DISPUTE", "EC-944": "DISPUTE", "FM-071": "DISPUTE", "GP-332": "HUMAN_REVIEW",
    "HL-810": "DISPUTE", "IF-209": "HUMAN_REVIEW", "JE-045": "HUMAN_REVIEW",
}


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "GEMINI_API_KEY", "")  # no Gemini calls from tests
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "api.db")
    monkeypatch.setattr(service, "UPLOAD_DIR", tmp_path / "uploads")
    llm_client.get_llm.cache_clear()
    with TestClient(app) as c:
        yield c
    llm_client.get_llm.cache_clear()


def login(client, email, password):
    r = client.post("/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.fixture
def approver(client):
    return login(client, "approver@demo.in", "approver123")


@pytest.fixture
def clerk(client):
    return login(client, "clerk@demo.in", "clerk123")


def test_login_and_token_required(client):
    assert client.post("/auth/login", json={"email": "approver@demo.in", "password": "nope"}).status_code == 401
    assert client.get("/invoices").status_code == 401
    assert client.get("/stats", headers={"Authorization": "Bearer junk"}).status_code == 401
    headers = login(client, "clerk@demo.in", "clerk123")
    assert client.get("/auth/me", headers=headers).json()["role"] == "clerk"
    assert client.get("/health").json()["ok"] is True


def test_run_all_matches_the_plan(client, approver):
    r = client.post("/invoices/run-all", headers=approver)
    assert r.status_code == 200 and r.json()["processed"] == 11
    decisions = {row["id"]: row["decision"] for row in client.get("/invoices", headers=approver).json()}
    assert decisions == EXPECTED

    s = client.get("/stats", headers=approver).json()
    assert s["counts"] == {"APPROVE": 1, "DISPUTE": 5, "HUMAN_REVIEW": 4, "REJECT_DUPLICATE": 1}
    assert s["recoverable_inr"] == pytest.approx(4749.20)
    assert s["at_risk_inr"] == pytest.approx(590 + 944 + 12744)
    assert s["total_invoices"] == 11


def test_detail_has_risk_records_and_audit(client, approver):
    client.post("/invoices/run-all", headers=approver)
    ar = client.get("/invoices/AR-401", headers=approver).json()
    assert ar["decision"]["outcome"] == "APPROVE" and ar["risk"]["score"] < config.ML_RISK_THRESHOLD
    assert ar["po"]["po_no"] == "PO-601" and ar["shipment"]["shipment_id"] == "SH-701"
    assert [a["step"] for a in ar["audit"]] == ["extract", "validate", "match", "rules", "ml_score", "router"]

    df = client.get("/invoices/DF-220", headers=approver).json()
    assert df["risk"]["needs_check"] and "Dear Delta Freight" in df["dispute_email"]
    assert client.get("/invoices/NOPE", headers=approver).status_code == 404


def test_roles_on_actions(client, approver, clerk):
    client.post("/invoices/run-all", headers=approver)
    assert client.post("/invoices/BL-118/action", headers=clerk, json={"action": "approve"}).status_code == 403
    assert client.post("/invoices/BL-118/action", headers=clerk, json={"action": "dispute"}).status_code == 403

    esc = client.post("/invoices/JE-045/action", headers=clerk, json={"action": "escalate", "comment": "need POD"})
    assert esc.status_code == 200 and esc.json()["status"] == "ESCALATED"

    ok = client.post("/invoices/BL-118/action", headers=approver,
                     json={"action": "approve", "comment": "disposition confirmed", "user": "someone-else"})
    body = ok.json()
    assert body["status"] == "APPROVED"
    assert body["actions"][-1]["user"] == "approver@demo.in"  # from the token, not the body
    assert body["audit"][-1]["step"] == "human_action"


def test_full_check_and_rerun_keep_ar401_clean(client, approver):
    client.post("/invoices/run-all", headers=approver)
    full = client.post("/invoices/AR-401/full-check", headers=approver).json()
    assert full["decision"]["outcome"] == "APPROVE" and full["full_check"] is True
    steps = [a["step"] for a in full["audit"]]
    assert "explain" in steps and steps.count("router") == 2  # first run kept, full check added after it

    rerun = client.post("/invoices/run", headers=approver, json={"filename": "AR-401.pdf"}).json()
    assert rerun["decision"]["outcome"] == "APPROVE"  # not mistaken for a copy of its own copy
    copy = client.post("/invoices/run", headers=approver, json={"filename": "AR-401_copy.pdf"}).json()
    assert copy["decision"]["outcome"] == "REJECT_DUPLICATE"


def test_uploads(client, approver):
    junk = client.post("/invoices", headers=approver, files={"file": ("x.pdf", b"not a pdf", "application/pdf")})
    assert junk.status_code == 400
    assert client.post("/invoices", headers=approver,
                       files={"file": ("x.txt", b"%PDF-1.4", "text/plain")}).status_code == 400

    client.post("/invoices/run-all", headers=approver)
    pdf = (config.INVOICES_DIR / "DF-220.pdf").read_bytes()
    up = client.post("/invoices", headers=approver, files={"file": ("../../sneaky-DF-220.pdf", pdf, "application/pdf")})
    assert up.status_code == 200
    body = up.json()
    assert body["id"] == "sneaky-DF-220" and body["decision"]["outcome"] == "REJECT_DUPLICATE"
    assert (service.UPLOAD_DIR / "sneaky-DF-220.pdf").is_file()
