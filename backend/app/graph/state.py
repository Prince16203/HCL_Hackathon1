import operator
from typing import Annotated, TypedDict

from app.schemas import AuditEvent, Decision, Finding, Invoice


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
    summary: str
    dispute_email: str
    decision: Decision | None
    audit: Annotated[list[AuditEvent], operator.add]  # nodes can only append
