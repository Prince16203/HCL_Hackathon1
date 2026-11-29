import sqlite3
from contextlib import contextmanager
from datetime import datetime

import pandas as pd

from app import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS purchase_orders (po_no TEXT PRIMARY KEY, vendor TEXT NOT NULL, unit_rate REAL NOT NULL,
    qty REAL NOT NULL, due_time TEXT NOT NULL, approved_charges REAL NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS shipments (shipment_id TEXT PRIMARY KEY, po_no TEXT NOT NULL REFERENCES purchase_orders(po_no),
    received_qty REAL, damaged_qty REAL, disposition TEXT, carrier_time TEXT, receiver_time TEXT,
    pod_present INTEGER NOT NULL DEFAULT 0, note TEXT);
CREATE TABLE IF NOT EXISTS invoices (id TEXT PRIMARY KEY, invoice_no TEXT, vendor TEXT, po_no TEXT, shipment_id TEXT,
    total REAL, hash TEXT, status TEXT, payload TEXT, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
CREATE INDEX IF NOT EXISTS idx_invoices_vendor_no ON invoices(vendor, invoice_no);
CREATE TABLE IF NOT EXISTS findings (id INTEGER PRIMARY KEY AUTOINCREMENT, invoice_id TEXT NOT NULL REFERENCES invoices(id),
    type TEXT NOT NULL, severity TEXT, impact_inr REAL NOT NULL DEFAULT 0, confidence REAL NOT NULL DEFAULT 1, payload TEXT);
CREATE TABLE IF NOT EXISTS audit_log (id INTEGER PRIMARY KEY AUTOINCREMENT, invoice_id TEXT NOT NULL, step TEXT NOT NULL,
    actor TEXT NOT NULL, input_summary TEXT, output_summary TEXT, timestamp TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS actions (id INTEGER PRIMARY KEY AUTOINCREMENT, invoice_id TEXT NOT NULL, action TEXT NOT NULL,
    comment TEXT, user TEXT NOT NULL, timestamp TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
"""


@contextmanager
def get_conn():
    conn = sqlite3.connect(config.DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db():
    with get_conn() as conn:
        conn.executescript(SCHEMA)


def _num(v):
    return None if v is None or pd.isna(v) else float(v)


def _time(v):
    if v is None or pd.isna(v) or str(v).strip().lower() in ("", "not recorded"):
        return None
    return datetime.strptime(str(v).strip(), "%d-%b-%Y %H:%M").isoformat(timespec="minutes")


def seed(xlsx_path=None) -> tuple[int, int]:
    """Load the Case Data sheet into purchase_orders and shipments. Safe to run again."""
    init_db()
    df = pd.read_excel(xlsx_path or config.MASTER_XLSX, sheet_name="Case Data")
    pos, ships = [], []
    for _, r in df.iterrows():
        received, receiver = _num(r["Received_Qty"]), _time(r["Receiver_Delivery_Time"])
        # no approved accessorial charges and no damage disposition anywhere in the sheet
        pos.append((r["PO_No"].strip(), r["Vendor"].strip(), _num(r["PO_Unit_Rate_INR"]), _num(r["PO_Qty"]),
                    _time(r["PO_Due_Time"]), 0.0))
        ships.append((r["Shipment_ID"].strip(), r["PO_No"].strip(), received, _num(r["Damaged_Qty"]), None,
                      _time(r["Carrier_Delivery_Time"]), receiver, int(receiver is not None and received is not None),
                      None if pd.isna(r["Record_Note"]) else str(r["Record_Note"]).strip()))
    with get_conn() as conn:
        conn.executemany("INSERT OR REPLACE INTO purchase_orders VALUES (?, ?, ?, ?, ?, ?)", pos)
        conn.executemany("INSERT OR REPLACE INTO shipments VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", ships)
    return len(pos), len(ships)


if __name__ == "__main__":
    print("seeded %d purchase orders and %d shipments into %s" % (*seed(), config.DB_PATH))
