from app.db.database import get_conn

# Missing data returns None / [] instead of raising: a missing PO or POD is a finding, not a crash.


def _key(value: str | None) -> str | None:
    return value.strip().upper() if value and value.strip() else None


def get_po(po_no: str | None) -> dict | None:
    po_no = _key(po_no)
    if not po_no:
        return None
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM purchase_orders WHERE upper(po_no) = ?", (po_no,)).fetchone()
    return dict(row) if row else None


def get_shipment(shipment_id: str | None) -> dict | None:
    shipment_id = _key(shipment_id)
    if not shipment_id:
        return None
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM shipments WHERE upper(shipment_id) = ?", (shipment_id,)).fetchone()
    if not row:
        return None
    shipment = dict(row)
    shipment["pod_present"] = bool(shipment["pod_present"])
    return shipment


def get_invoice(invoice_id: str | None) -> dict | None:
    if not invoice_id:
        return None
    with get_conn() as conn:
        row = conn.execute("SELECT rowid AS seq, * FROM invoices WHERE id = ?", (invoice_id,)).fetchone()
    return dict(row) if row else None


def get_history(vendor: str | None, invoice_no: str | None, file_hash: str | None = None,
                exclude_id: str | None = None, po_no: str | None = None, total: float | None = None,
                before_seq: int | None = None, tolerance: float = 1.0) -> list[dict]:
    """Invoices already on file that look like the same bill: same vendor + invoice number, the exact same
    file, or same vendor + PO + amount (a re-typed invoice number). before_seq keeps only ones received earlier."""
    if not (vendor and (invoice_no or po_no)) and not file_hash:
        return []
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT rowid AS seq, id, invoice_no, vendor, po_no, shipment_id, total, hash, status, created_at
            FROM invoices
            WHERE ((upper(vendor) = ? AND upper(invoice_no) = ?)
                   OR (? IS NOT NULL AND hash = ?)
                   OR (upper(vendor) = ? AND upper(po_no) = ? AND ? IS NOT NULL AND abs(total - ?) <= ?))
              AND (? IS NULL OR id != ?)
              AND (? IS NULL OR rowid < ?)
            ORDER BY rowid
            """,
            (_key(vendor), _key(invoice_no), file_hash, file_hash,
             _key(vendor), _key(po_no), total, total, tolerance,
             exclude_id, exclude_id, before_seq, before_seq),
        ).fetchall()
    return [dict(r) for r in rows]
