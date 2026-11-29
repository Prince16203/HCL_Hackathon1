"""[5] Reasoning logic: classify findings that depend on free-text notes.
The LLM may only classify and set confidence. It can never change impact_inr or delete a finding."""
import json
from typing import Literal

from pydantic import BaseModel

from app import config
from app.llm.client import load_prompt, structured
from app.schemas import Finding, FindingType, Invoice

Classification = Literal[
    "UNVERIFIED_APPROVAL_CLAIM", "EXCEPTION_WITHOUT_WRITTEN_APPROVAL", "MISSING_DISPOSITION",
    "MISSING_EVIDENCE", "CONFLICTING_RECORDS", "DOCUMENTED_EXCEPTION", "OTHER",
]

# Below config.LLM_CONFIDENCE_THRESHOLD (0.7) the router sends the invoice to a human.
ACTIONABLE_CONFIDENCE = {
    "UNVERIFIED_APPROVAL_CLAIM": 0.9,
    "EXCEPTION_WITHOUT_WRITTEN_APPROVAL": 0.8,
    "CONFLICTING_RECORDS": 0.85,
    "MISSING_DISPOSITION": 0.5,
    "MISSING_EVIDENCE": 0.3,
    "DOCUMENTED_EXCEPTION": 0.4,
    "OTHER": 0.5,
}


class Assessment(BaseModel):
    index: int
    classification: Classification
    evidence_present: bool
    confidence: float
    rationale: str


class ReasoningOutput(BaseModel):
    assessments: list[Assessment]


def _notes(invoice: Invoice | None, shipment: dict | None) -> list[str]:
    notes = list(invoice.notes) if invoice else []
    if shipment and shipment.get("note"):  # the shipments table column is "note"
        notes.append(f"Record note: {shipment['note']}")
    return notes


def rule_based(f: Finding, notes: list[str]) -> Assessment:
    """Deterministic fallback when the LLM is unavailable. Keyword + finding type."""
    text = " ".join(notes + [f.message]).lower()
    if f.type == FindingType.MISSING_EVIDENCE or "pod" in text or "not recorded" in text:
        c, r = "MISSING_EVIDENCE", "Required receiver-confirmed record is missing, so the check cannot be completed."
    elif f.type in (FindingType.DAMAGE, FindingType.QTY) and "damag" in text:
        c, r = "MISSING_DISPOSITION", "Damaged units have no recorded disposition or credit."
    elif "approved" in text and ("email" in text or "amendment" in text):
        c, r = "UNVERIFIED_APPROVAL_CLAIM", "Note claims approval, but no signed PO amendment is attached."
    elif f.type == FindingType.SLA and any(k in text for k in ("closure", "weather", "strike", "exception")):
        c, r = "EXCEPTION_WITHOUT_WRITTEN_APPROVAL", "Delay reason claimed without written customer approval."
    elif f.type == FindingType.SLA and "timestamp" in text:
        c, r = "CONFLICTING_RECORDS", "Carrier and receiver times differ; contract uses receiver-confirmed time."
    else:
        c, r = "OTHER", "No rule matched; needs a human look."
    return Assessment(index=0, classification=c, evidence_present=False, confidence=1.0, rationale=r)


def llm_assess(targets: list[Finding], notes: list[str], po: dict | None, shipment: dict | None):
    model = structured(ReasoningOutput)
    if model is None:
        return None
    findings_txt = "\n".join(
        f"[{i}] type={f.type.value} impact_inr={f.impact_inr} message={f.message} "
        f"evidence={[e.model_dump() for e in f.evidence]}"
        for i, f in enumerate(targets))
    prompt = (load_prompt("reasoning")
              .replace("{notes}", "\n".join(notes) or "(none)")
              .replace("{records}", json.dumps({"po": po, "shipment": shipment}, default=str))
              .replace("{findings}", findings_txt))
    out: ReasoningOutput = model.invoke(prompt)
    return {a.index: a for a in out.assessments}


def apply(f: Finding, a: Assessment) -> Finding:
    """Merge the assessment into the finding under code-enforced limits."""
    llm_conf = max(0.0, min(1.0, a.confidence))
    conf = min(ACTIONABLE_CONFIDENCE[a.classification], max(llm_conf, 0.3))
    if a.evidence_present and a.classification != "DOCUMENTED_EXCEPTION":
        conf = min(conf, 0.6)
    return f.model_copy(update={
        "confidence": round(conf, 2),
        "message": f"{f.message} | Reasoning: {a.classification}: {a.rationale}".strip(" |"),
        "needs_reasoning": False,
        # impact_inr is deliberately untouched
    })


def reason(findings: list[Finding], invoice: Invoice | None, po: dict | None, shipment: dict | None):
    """Returns (updated_findings, ambiguous_findings, method, error)."""
    targets = [f for f in findings if f.needs_reasoning]
    if not targets:
        return findings, [], "skipped", ""
    notes = _notes(invoice, shipment)
    method, error, by_idx = "llm", "", None
    try:
        by_idx = llm_assess(targets, notes, po, shipment)
    except Exception as e:
        error = f"{type(e).__name__}: {e}"[:200]
    if by_idx is None:
        method = "rule_fallback"
        by_idx = {}

    resolved, it = [], iter(range(len(targets)))
    for f in findings:
        if f.needs_reasoning:
            i = next(it)
            a = by_idx.get(i) or rule_based(f, notes)
            resolved.append(apply(f, a))
        else:
            resolved.append(f)
    ambiguous = [f for f in resolved if f.confidence < config.LLM_CONFIDENCE_THRESHOLD]
    return resolved, ambiguous, method, error