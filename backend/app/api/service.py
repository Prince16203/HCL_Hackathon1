"""Runs the graph for an invoice and persists the result to SQLite (invoices, findings, audit_log, actions)."""
import hashlib
import json
from pathlib import Path

from app import auth, config
from app.db.database import get_conn, init_db, seed
from app.graph.builder import graph, run_invoice
from app.schemas import AuditEvent, DecisionType, FindingType

UPLOAD_DIR = config.DATA_DIR / "uploads"
STATUS_FOR_ACTION = {"approve": "APPROVED", "dispute": "DISPUTED", "escalate": "ESCALATED"}


def startup():
    init_db()
    with get_conn() as conn:
        n = conn.execute("SELECT COUNT(*) FROM purchase_orders").fetchone()[0]
    if n == 0:
        seed()
    auth.ensure_users()
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)


def file_hash(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _dump(x):
    return x.model_dump(mode="json") if hasattr(x, "model_dump") else x


def process_file(path: Path, invoice_id: str | None = None, full_check: bool = False) -> dict:
    path = Path(path)
    invoice_id = invoice_id or path.stem
    with get_conn() as conn:
        conn.execute("DELETE FROM findings WHERE invoice_id = ?", (invoice_id,))
    # the invoices row is updated in place, not deleted: its position (rowid) is how the duplicate check
    # knows the original came before the copy, and the matcher already skips the invoice's own row

    s = run_invoice(source_file=path, invoice_id=invoice_id, full_check=full_check)
    inv, decision = s.get("invoice"), s.get("decision")
    detail = {
        "id": invoice_id,
        "decision": _dump(decision),
        "findings": [_dump(f) for f in s.get("findings") or []],
        "summary": s.get("summary") or (decision.reason if decision else ""),
        "dispute_email": s.get("dispute_email") or "",
        "risk": _dump(s.get("risk")),
        "invoice": _dump(inv),
        "po": s.get("po"),
        "shipment": s.get("shipment"),
        "validation_errors": s.get("validation_errors") or [],
        "thread_id": s["thread_id"],
        "waiting_for_human": s["waiting_for_human"],
        "full_check": full_check,
        "source_file": path.name,
        "source_path": str(path),
    }
    status = "PENDING_REVIEW" if s["waiting_for_human"] else (decision.outcome.value if decision else "ERROR")
    audit = [_dump(a) for a in s.get("audit") or []]
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO invoices (id, invoice_no, vendor, po_no, shipment_id, total, hash, status, payload) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(id) DO UPDATE SET invoice_no = excluded.invoice_no, vendor = excluded.vendor, "
            "po_no = excluded.po_no, shipment_id = excluded.shipment_id, total = excluded.total, "
            "hash = excluded.hash, status = excluded.status, payload = excluded.payload",
            (invoice_id, inv.invoice_no if inv else None, inv.vendor if inv else None,
             inv.po_no if inv else None, inv.shipment_id if inv else None, inv.total if inv else None,
             file_hash(path), status, json.dumps(detail, default=str)))
        conn.executemany(
            "INSERT INTO findings (invoice_id, type, severity, impact_inr, confidence, payload) VALUES (?, ?, ?, ?, ?, ?)",
            [(invoice_id, f["type"], f["severity"], f["impact_inr"], f["confidence"], json.dumps(f))
             for f in detail["findings"]])
        # audit only ever grows: a re-run or full check is added after the earlier run, not over it
        conn.executemany(
            "INSERT INTO audit_log (invoice_id, step, actor, input_summary, output_summary, timestamp) VALUES (?, ?, ?, ?, ?, ?)",
            [(invoice_id, a["step"], a["actor"], a["input_summary"], a["output_summary"], str(a["timestamp"]))
             for a in audit])
    return get_detail(invoice_id)


def process_all() -> list[dict]:
    with get_conn() as conn:
        for t in ("findings", "audit_log", "actions", "invoices"):
            conn.execute(f"DELETE FROM {t}")
    # sorted, so AR-401.pdf is filed before AR-401_copy.pdf and the copy is caught as the duplicate
    return [process_file(p) for p in sorted(config.INVOICES_DIR.glob("*.pdf"))]


def full_check(invoice_id: str) -> dict | None:
    d = get_detail(invoice_id)
    if d is None or not Path(d.get("source_path", "")).is_file():
        return None
    return process_file(Path(d["source_path"]), invoice_id, full_check=True)


def _row_to_detail(row) -> dict:
    d = json.loads(row["payload"])
    d["status"] = row["status"]
    with get_conn() as conn:
        d["audit"] = [dict(r) for r in conn.execute(
            "SELECT step, actor, input_summary, output_summary, timestamp, invoice_id FROM audit_log "
            "WHERE invoice_id = ? ORDER BY id", (row["id"],))]
        d["actions"] = [dict(r) for r in conn.execute(
            "SELECT action, comment, user, timestamp FROM actions WHERE invoice_id = ? ORDER BY id", (row["id"],))]
    return d


def get_detail(invoice_id: str) -> dict | None:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM invoices WHERE id = ?", (invoice_id,)).fetchone()
    return _row_to_detail(row) if row else None


def at_risk(d: dict) -> float:
    return round(sum(f["impact_inr"] for f in d["findings"]), 2)


def list_invoices() -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM invoices ORDER BY id").fetchall()
    out = []
    for r in rows:
        d = json.loads(r["payload"])
        out.append({"id": r["id"], "vendor": r["vendor"], "invoice_no": r["invoice_no"], "total": r["total"],
                    "decision": (d.get("decision") or {}).get("outcome"), "status": r["status"],
                    "at_risk_inr": at_risk(d), "risk_score": (d.get("risk") or {}).get("score"),
                    "finding_types": sorted({f["type"] for f in d["findings"]})})
    return out


def take_action(invoice_id: str, action: str, comment: str, user: str) -> dict | None:
    d = get_detail(invoice_id)
    if d is None:
        return None
    status = STATUS_FOR_ACTION[action]
    event = AuditEvent(invoice_id=invoice_id, step="human_action", actor="user",
                       input_summary=f"{user}: {action}", output_summary=comment or f"status -> {status}")
    thread = {"configurable": {"thread_id": d["thread_id"]}}
    try:
        # resume the paused run if this process still has it; after a restart the action is still recorded below
        if d.get("waiting_for_human") and graph.get_state(thread).next:
            graph.update_state(thread, {"audit": [event]})
            graph.invoke(None, thread)
    except Exception:
        pass
    with get_conn() as conn:
        conn.execute("INSERT INTO actions (invoice_id, action, comment, user) VALUES (?, ?, ?, ?)",
                     (invoice_id, action, comment, user))
        conn.execute("INSERT INTO audit_log (invoice_id, step, actor, input_summary, output_summary, timestamp) "
                     "VALUES (?, ?, ?, ?, ?, ?)",
                     (invoice_id, event.step, event.actor, event.input_summary, event.output_summary,
                      event.timestamp.isoformat()))
        payload = json.loads(conn.execute("SELECT payload FROM invoices WHERE id = ?", (invoice_id,)).fetchone()[0])
        payload["waiting_for_human"] = False
        conn.execute("UPDATE invoices SET status = ?, payload = ? WHERE id = ?",
                     (status, json.dumps(payload, default=str), invoice_id))
    return get_detail(invoice_id)


def stats() -> dict:
    items = [get_detail(r["id"]) for r in list_invoices()]
    counts = {t.value: 0 for t in DecisionType}
    by_type = {t.value: 0 for t in FindingType}
    recoverable = at_risk_total = 0.0
    for d in items:
        outcome = (d.get("decision") or {}).get("outcome")
        if outcome:
            counts[outcome] += 1
        for f in d["findings"]:
            by_type[f["type"]] += 1
        if outcome == "DISPUTE":
            recoverable += at_risk(d)
        elif outcome in ("HUMAN_REVIEW", "REJECT_DUPLICATE"):
            at_risk_total += at_risk(d)
    status_counts = {}
    for d in items:
        status_counts[d["status"]] = status_counts.get(d["status"], 0) + 1
    return {"counts": counts, "recoverable_inr": round(recoverable, 2), "at_risk_inr": round(at_risk_total, 2),
            "findings_by_type": {k: v for k, v in by_type.items() if v}, "total_invoices": len(items),
            "status_counts": status_counts}
