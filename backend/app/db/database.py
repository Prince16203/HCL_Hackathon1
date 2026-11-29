import sqlite3
from contextlib import contextmanager
from datetime import datetime

import pandas as pd

from app import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS purchase_orders (
    po_no            TEXT PRIMARY KEY,
    vendor           TEXT NOT NULL,
    unit_rate        REAL NOT NULL,
    qty              REAL NOT NULL,
    due_time         TEXT NOT NULL,
    approved_charges REAL NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS shipments (
    shipment_id   TEXT PRIMARY KEY,
    po_no         TEXT NOT NULL REFERENCES purchase_orders(po_no),
    received_qty  REAL,
    damaged_qty   REAL,
    disposition   TEXT,
    carrier_time  TEXT,
    receiver_time TEXT,
    pod_present   INTEGER NOT NULL DEFAULT 0,
    note          TEXT
);

CREATE TABLE IF NOT EXISTS invoices (
    id          TEXT PRIMARY KEY,
    invoice_no  TEXT,
    vendor      TEXT,
    po_no       TEXT,
    shipment_id TEXT,
    total       REAL,
    hash        TEXT,
    status      TEXT,
    payload     TEXT,
    created_at  TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_invoices_vendor_no ON invoices(vendor, invoice_no);
CREATE INDEX IF NOT EXISTS idx_invoices_hash ON invoices(hash);

CREATE TABLE IF NOT EXISTS findings (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    invoice_id TEXT NOT NULL REFERENCES invoices(id),
    type       TEXT NOT NULL,
    severity   TEXT,
    impact_inr REAL NOT NULL DEFAULT 0,
    confidence REAL NOT NULL DEFAULT 1,
    payload    TEXT
);

CREATE TABLE IF NOT EXISTS audit_log (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    invoice_id     TEXT NOT NULL,
    step           TEXT NOT NULL,
    actor          TEXT NOT NULL,
    input_summary  TEXT,
    output_summary TEXT,
    timestamp      TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS actions (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    invoice_id TEXT NOT NULL,
    action     TEXT NOT NULL,
    comment    TEXT,
    user       TEXT NOT NULL,
    timestamp  TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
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


def _num(value):
    if value is None or pd.isna(value):
        return None
    return float(value)


def _time(value):
    if value is None or pd.isna(value):
        return None
    text = str(value).strip()
    if not text or text.lower() == "not recorded":
        return None
    return datetime.strptime(text, "%d-%b-%Y %H:%M").isoformat(timespec="minutes")


def seed(xlsx_path=None) -> tuple[int, int]:
    """Load the Case Data sheet into purchase_orders and shipments. Safe to run again."""
    init_db()
    df = pd.read_excel(xlsx_path or config.MASTER_XLSX, sheet_name="Case Data")

    pos, shipments = [], []
    for _, row in df.iterrows():
        receiver_time = _time(row["Receiver_Delivery_Time"])
        received_qty = _num(row["Received_Qty"])
        pos.append((
            row["PO_No"].strip(),
            row["Vendor"].strip(),
            _num(row["PO_Unit_Rate_INR"]),
            _num(row["PO_Qty"]),
            _time(row["PO_Due_Time"]),
            0.0,  # the PO sheet lists no approved accessorial charges for anyone
        ))
        shipments.append((
            row["Shipment_ID"].strip(),
            row["PO_No"].strip(),
            received_qty,
            _num(row["Damaged_Qty"]),
            None,  # no disposition recorded anywhere in the data
            _time(row["Carrier_Delivery_Time"]),
            receiver_time,
            int(receiver_time is not None and received_qty is not None),
            None if pd.isna(row["Record_Note"]) else str(row["Record_Note"]).strip(),
        ))

    with get_conn() as conn:
        conn.executemany("INSERT OR REPLACE INTO purchase_orders VALUES (?, ?, ?, ?, ?, ?)", pos)
        conn.executemany("INSERT OR REPLACE INTO shipments VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", shipments)
    return len(pos), len(shipments)


if __name__ == "__main__":
    n_pos, n_ship = seed()
    print(f"seeded {n_pos} purchase orders and {n_ship} shipments into {config.DB_PATH}")
