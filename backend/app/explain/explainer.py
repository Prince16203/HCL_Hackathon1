"""[6] Explain + draft: LLM writes the summary and dispute email from findings only.
A number guard rejects any amount not present in the data; the template is the fallback."""
import json
import re

from pydantic import BaseModel

from app.explain.dispute_email import disputable, inr, template_email
from app.llm.client import load_prompt, structured
from app.schemas import Finding, Invoice


class ExplainOutput(BaseModel):
    summary: str
    dispute_email: str


ID_OR_DATE = re.compile(r"\b[A-Z]{2,}-\d+\b|\b\d{1,2}-[A-Za-z]{3}-\d{4}\b|\b\d{1,2}:\d{2}\b|\b\d{4}-\d{2}-\d{2}\b")
NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")


def _numbers(text: str) -> set[float]:
    text = ID_OR_DATE.sub(" ", text)
    out = set()
    for m in NUMBER.findall(text):
        try:
            out.add(round(float(m.replace(",", "")), 2))
        except ValueError:
            pass
    return out


def allowed_numbers(invoice: Invoice, findings: list[Finding]) -> set[float]:
    nums = set()
    for v in invoice.model_dump().values():
        if isinstance(v, (int, float)):
            nums.add(round(float(v), 2))
    for f in findings:
        nums.add(round(f.impact_inr, 2))
        nums |= _numbers(f.message + " " + f.rule_ref)
        for e in f.evidence:
            nums |= _numbers(str(e.value))
    nums.add(round(sum(f.impact_inr for f in disputable(findings)), 2))
    return nums


def unsupported_numbers(text: str, allowed: set[float]) -> set[float]:
    """Numbers in LLM text not found in the data. Small integers (counts, %, days) are allowed."""
    return {n for n in _numbers(text) if n not in allowed and not (n.is_integer() and n <= 100)}


def template_summary(invoice: Invoice, findings: list[Finding]) -> str:
    if not findings:
        return f"Invoice {invoice.invoice_no}: no issues found against PO, shipment and contract rules."
    lines = [f"Invoice {invoice.invoice_no} ({invoice.vendor}, total {inr(invoice.total or 0)}): "
             f"{len(findings)} issue(s)."]
    for f in findings:
        cites = ", ".join(f"[{e.source}.{e.field}]" for e in f.evidence)
        lines.append(f"- {f.type.value}: {f.message} Impact {inr(f.impact_inr)}, confidence {f.confidence:.2f}. {cites}")
    return "\n".join(lines)


def llm_explain(invoice: Invoice, findings: list[Finding], items: list[Finding]) -> ExplainOutput | None:
    model = structured(ExplainOutput)
    if model is None:
        return None
    email_instruction = (
        "a short, polite email to the vendor disputing ONLY these finding types: "
        + ", ".join(sorted({f.type.value for f in items}))
        + ". Include a subject line, each amount and the contract clause, and ask for a corrected invoice or documents."
        if items else 'return an empty string "".')
    prompt = (load_prompt("explain")
              .replace("{email_instruction}", email_instruction)
              .replace("{invoice}", invoice.model_dump_json(exclude={"source_file"}))
              .replace("{findings}", json.dumps([f.model_dump(mode="json") for f in findings], indent=1))
              .replace("{total_disputed}", f"{sum(f.impact_inr for f in items):,.2f}"))
    return model.invoke(prompt)


def explain(invoice: Invoice, findings: list[Finding]):
    """Returns (summary, dispute_email, method, note)."""
    items = disputable(findings)
    t_summary = template_summary(invoice, findings)
    t_email = template_email(invoice, items) if items else ""
    if not findings:
        return t_summary, "", "template", "no findings"
    try:
        out = llm_explain(invoice, findings, items)
    except Exception as e:
        return t_summary, t_email, "template", f"llm_error={type(e).__name__}: {e}"[:200]
    if out is None:
        return t_summary, t_email, "template", "no LLM configured"

    allowed = allowed_numbers(invoice, findings)
    bad = unsupported_numbers(out.summary + " " + out.dispute_email, allowed)
    if bad:
        return t_summary, t_email, "template", f"number_guard rejected {sorted(bad)}"
    email = out.dispute_email if items else ""
    return out.summary, email, "llm", "number_guard passed"