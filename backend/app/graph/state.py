import operator
from typing import Annotated, TypedDict

from app.schemas import AuditEvent, Decision, Finding, Invoice, RiskScore


class InvoiceState(TypedDict):
    invoice_id: str
    source_file: str
    raw_text: str
    invoice: Invoice | None
    validation_errors: list[str]
    po: dict | None
    shipment: dict | None
    history: list[dict]
    findings: list[Finding]
    ambiguous: list[Finding]
    risk: RiskScore | None
    full_check: bool  # "Run full check anyway": no fast path even when nothing fired
    summary: str
    dispute_email: str
    decision: Decision | None
    audit: Annotated[list[AuditEvent], operator.add]  # nodes can only append
