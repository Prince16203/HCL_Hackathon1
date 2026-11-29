"""Extraction logic: PDF -> text (pdfplumber) -> Gemini structured output -> validated Invoice.
If the LLM is unavailable or fails, a regex parser for the 'Label  Value' layout takes over."""
import re
from pathlib import Path

import pdfplumber

from app.llm.client import load_prompt, structured
from app.schemas import Invoice

FIELDS = {  # printed label -> Invoice field
    "Vendor": "vendor", "Invoice number": "invoice_no", "Invoice date": "invoice_date",
    "PO number": "po_no", "Shipment ID": "shipment_id", "Quantity": "qty",
    "Unit rate": "unit_rate", "Line haul": "line_haul", "Fuel surcharge": "fuel",
    "Other charge": "other_charge", "Subtotal": "subtotal", "GST": "gst", "Invoice total": "total",
}
NOTE_LABELS = ("Intake note", "Vendor note")
NUMERIC = {"qty", "unit_rate", "line_haul", "fuel", "other_charge", "subtotal", "gst", "total"}


def pdf_to_text(path: Path) -> str:
    with pdfplumber.open(path) as pdf:
        return "\n".join(page.extract_text() or "" for page in pdf.pages)


def _num(s: str) -> float | None:
    try:
        return float(s.replace("INR", "").replace(",", "").strip())
    except ValueError:
        return None


def _line(text: str, label: str) -> str | None:
    m = re.search(rf"^\s*{re.escape(label)}\s+(.+?)\s*$", text, re.MULTILINE)
    return m.group(1).strip() if m else None


def regex_extract(text: str) -> Invoice:
    data = {}
    for label, field in FIELDS.items():
        val = _line(text, label)
        if val is not None:
            data[field] = _num(val) if field in NUMERIC else val
    data["notes"] = [f"{lb}: {v}" for lb in NOTE_LABELS if (v := _line(text, lb))]
    return Invoice(**data)


def llm_extract(text: str) -> Invoice | None:
    model = structured(Invoice)
    if model is None:
        return None
    return model.invoke(load_prompt("extract").replace("{invoice_text}", text))


def _finish(inv: Invoice, path: Path) -> Invoice:
    """Deterministic post-processing the LLM must not decide."""
    inv.source_file = path.name
    if inv.other_charge is None:
        inv.other_charge = 0.0
    joined = " ".join(inv.notes).lower()
    inv.channel = "second channel" if "second channel" in joined and "intake note" in joined else None
    return inv


def extract_invoice(path: Path) -> tuple[Invoice, str, str, str]:
    """Returns (invoice, raw_text, method, error). method is 'llm' or 'regex_fallback'."""
    path = Path(path)
    text = pdf_to_text(path)
    method, error = "llm", ""
    try:
        inv = llm_extract(text)
        if inv is None:
            method, inv = "regex_fallback", regex_extract(text)
    except Exception as e:  # LLM down, quota, timeout, invalid JSON
        method, error, inv = "regex_fallback", f"{type(e).__name__}: {e}"[:200], regex_extract(text)
    return _finish(inv, path), text, method, error