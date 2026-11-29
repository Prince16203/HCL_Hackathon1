import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient  # noqa: E402

from app import config  # noqa: E402
from app.api import service  # noqa: E402
from app.llm import client as llm_client  # noqa: E402
from app.main import app  # noqa: E402


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "GEMINI_API_KEY", "")
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "api.db")
    monkeypatch.setattr(service, "UPLOAD_DIR", tmp_path / "uploads")
    llm_client.get_llm.cache_clear()
    with TestClient(app) as c:
        yield c
    llm_client.get_llm.cache_clear()


def login(c, email, password):
    return {"Authorization": "Bearer " + c.post("/auth/login", json={"email": email, "password": password}).json()["access_token"]}


def test_full_flow(client):
    c = client
    assert c.post("/auth/login", json={"email": "approver@demo.in", "password": "x"}).status_code == 401
    assert c.get("/invoices").status_code == 401
    A, C = login(c, "approver@demo.in", "approver123"), login(c, "clerk@demo.in", "clerk123")

    assert c.post("/invoices/run-all", headers=A).json()["processed"] == 11
    s = c.get("/stats", headers=A).json()
    assert s["counts"] == {"APPROVE": 1, "DISPUTE": 5, "HUMAN_REVIEW": 4, "REJECT_DUPLICATE": 1}
    assert s["recoverable_inr"] == pytest.approx(4749.20) and s["at_risk_inr"] == pytest.approx(590 + 944 + 12744)

    ar = c.get("/invoices/AR-401", headers=A).json()
    assert ar["risk"]["score"] < 0.15 and ar["po"]["po_no"] == "PO-601"
    assert "Dear Delta Freight" in c.get("/invoices/DF-220", headers=A).json()["dispute_email"]

    # roles: a clerk can only escalate, and the user always comes from the token
    assert c.post("/invoices/BL-118/action", headers=C, json={"action": "approve"}).status_code == 403
    assert c.post("/invoices/JE-045/action", headers=C, json={"action": "escalate"}).json()["status"] == "ESCALATED"
    ok = c.post("/invoices/BL-118/action", headers=A, json={"action": "approve", "user": "someone-else"}).json()
    assert ok["status"] == "APPROVED" and ok["actions"][-1]["user"] == "approver@demo.in"

    full = c.post("/invoices/AR-401/full-check", headers=A).json()
    assert full["decision"]["outcome"] == "APPROVE" and [a["step"] for a in full["audit"]].count("router") == 2
    assert c.post("/invoices/run", headers=A, json={"filename": "AR-401.pdf"}).json()["decision"]["outcome"] == "APPROVE"


def test_uploads(client):
    A = login(client, "approver@demo.in", "approver123")
    assert client.post("/invoices", headers=A, files={"file": ("x.pdf", b"not a pdf")}).status_code == 400
    client.post("/invoices/run-all", headers=A)
    pdf = (config.INVOICES_DIR / "DF-220.pdf").read_bytes()
    up = client.post("/invoices", headers=A, files={"file": ("../../again-DF-220.pdf", pdf)}).json()
    assert up["id"] == "again-DF-220" and up["decision"]["outcome"] == "REJECT_DUPLICATE"
