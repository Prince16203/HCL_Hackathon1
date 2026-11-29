from datetime import datetime
from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field


class Invoice(BaseModel):
    # everything is optional so a half-read PDF still parses; validate decides what's missing
    vendor: str | None = None
    invoice_no: str | None = None
    invoice_date: str | None = None
    po_no: str | None = None
    shipment_id: str | None = None
    qty: float | None = None
    unit_rate: float | None = None
    line_haul: float | None = None
    fuel: float | None = None
    other_charge: float = 0.0
    subtotal: float | None = None
    gst: float | None = None
    total: float | None = None
    # "Vendor note: ..." / "Intake note: ..." exactly as printed
    notes: list[str] = Field(default_factory=list)
    source_file: str | None = None
    channel: str | None = None  # e.g. "second channel" on AR-401_copy, None when not stated


class FindingType(str, Enum):
    DUPLICATE = "DUPLICATE"
    PRICE = "PRICE"
    QTY = "QTY"
    DAMAGE = "DAMAGE"
    FUEL_CAP = "FUEL_CAP"
    SLA = "SLA"
    GST = "GST"
    UNAPPROVED_CHARGE = "UNAPPROVED_CHARGE"
    MISSING_EVIDENCE = "MISSING_EVIDENCE"


class Severity(str, Enum):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"


class Evidence(BaseModel):
    source: Literal["invoice", "po", "shipment", "history", "contract", "note"]
    field: str
    value: str | float | None = None


class Finding(BaseModel):
    type: FindingType
    severity: Severity
    message: str = ""
    evidence: list[Evidence] = Field(default_factory=list)
    impact_inr: float = 0.0
    confidence: float = 1.0  # 1.0 for a rule with full evidence, the LLM lowers it for fuzzy claims
    needs_reasoning: bool = False
    rule_ref: str = ""  # contract clause text this finding is based on


class DecisionType(str, Enum):
    APPROVE = "APPROVE"
    DISPUTE = "DISPUTE"
    HUMAN_REVIEW = "HUMAN_REVIEW"
    REJECT_DUPLICATE = "REJECT_DUPLICATE"


class Decision(BaseModel):
    outcome: DecisionType
    reason: str


class RiskScore(BaseModel):
    score: float  # 0 to 1, how unusual the invoice looks next to normal ones from this vendor
    needs_check: bool  # score >= ML_RISK_THRESHOLD
    reasons: list[str] = Field(default_factory=list)
    model_version: str = ""


class AuditEvent(BaseModel):
    invoice_id: str
    step: str
    timestamp: datetime = Field(default_factory=datetime.now)
    input_summary: str = ""
    output_summary: str = ""
    actor: Literal["system", "llm", "user"] = "system"


# API shapes

class InvoiceResult(BaseModel):
    # POST /invoices, POST /invoices/process-all (one per file)
    id: str
    decision: Decision
    findings: list[Finding]
    summary: str
    dispute_email: str = ""
    audit: list[AuditEvent]
    risk: RiskScore | None = None


class InvoiceDetail(InvoiceResult):
    # GET /invoices/{id}: adds what the side-by-side view needs
    invoice: Invoice | None = None
    po: dict | None = None
    shipment: dict | None = None


class InvoiceListItem(BaseModel):
    # GET /invoices
    id: str
    vendor: str | None
    invoice_no: str | None
    total: float | None
    decision: DecisionType | None
    at_risk_inr: float = 0.0


class ActionRequest(BaseModel):
    # POST /invoices/{id}/action
    action: Literal["approve", "dispute", "escalate"]
    comment: str = ""
    user: str = ""  # ignored by the API: the user comes from the JWT


class DashboardStats(BaseModel):
    # GET /dashboard
    counts: dict[DecisionType, int]
    recoverable_inr: float
    at_risk_inr: float
    findings_by_type: dict[FindingType, int]
