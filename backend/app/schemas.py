from datetime import datetime
from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field


class Invoice(BaseModel):
    # all optional so a half-read PDF still parses; validate decides what's missing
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
    notes: list[str] = Field(default_factory=list)  # "Vendor note: ..." / "Intake note: ..." as printed
    source_file: str | None = None
    channel: str | None = None  # "second channel" on AR-401_copy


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
    confidence: float = 1.0  # 1.0 for a rule with full evidence, reasoning lowers it for fuzzy claims
    needs_reasoning: bool = False
    rule_ref: str = ""


class DecisionType(str, Enum):
    APPROVE = "APPROVE"
    DISPUTE = "DISPUTE"
    HUMAN_REVIEW = "HUMAN_REVIEW"
    REJECT_DUPLICATE = "REJECT_DUPLICATE"


class Decision(BaseModel):
    outcome: DecisionType
    reason: str


class RiskScore(BaseModel):
    score: float  # 0 to 1, how unusual the invoice looks for this vendor
    needs_check: bool
    reasons: list[str] = Field(default_factory=list)
    model_version: str = ""


class AuditEvent(BaseModel):
    invoice_id: str
    step: str
    timestamp: datetime = Field(default_factory=datetime.now)
    input_summary: str = ""
    output_summary: str = ""
    actor: Literal["system", "llm", "user"] = "system"


class ActionRequest(BaseModel):
    action: Literal["approve", "dispute", "escalate"]
    comment: str = ""
    user: str = ""  # ignored, the user comes from the JWT
