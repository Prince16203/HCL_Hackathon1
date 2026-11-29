"""[7] Router: business policy as code. This is the only place a decision gets made."""
from app import config
from app.graph.state import InvoiceState
from app.rules import inr
from app.schemas import Decision, DecisionType, Finding, FindingType


def decide(findings: list[Finding], validation_errors: list[str]) -> Decision:
    dupes = [f for f in findings if f.type == FindingType.DUPLICATE]
    if dupes:
        return Decision(outcome=DecisionType.REJECT_DUPLICATE, reason=dupes[0].message)

    if validation_errors:
        return Decision(outcome=DecisionType.HUMAN_REVIEW,
                        reason="The invoice doesn't add up: " + "; ".join(validation_errors))

    unsure = [f for f in findings if f.type in (FindingType.MISSING_EVIDENCE, FindingType.DAMAGE)
              or f.confidence < config.LLM_CONFIDENCE_THRESHOLD]
    if unsure:
        return Decision(outcome=DecisionType.HUMAN_REVIEW, reason=unsure[0].message)

    money = [f for f in findings if f.impact_inr > 0]
    if money:
        total = sum(f.impact_inr for f in money)
        kinds = ", ".join(dict.fromkeys(f.type.value for f in money))
        return Decision(outcome=DecisionType.DISPUTE, reason=f"Recover {inr(total)} ({kinds}).")

    if findings:  # e.g. GST under-charged: nothing to recover, but someone needs a corrected invoice
        return Decision(outcome=DecisionType.HUMAN_REVIEW, reason=findings[0].message)

    return Decision(outcome=DecisionType.APPROVE, reason="No issues found against the PO, shipment and contract.")


def router_node(state: InvoiceState) -> dict:
    return {"decision": decide(state.get("findings") or [], state.get("validation_errors") or [])}
