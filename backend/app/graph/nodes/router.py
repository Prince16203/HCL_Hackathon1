"""[7] Router: business policy as code. This is the only place a decision gets made."""
from app import config
from app.graph.state import InvoiceState
from app.rules import inr
from app.schemas import Decision, DecisionType, Finding, FindingType, RiskScore


def decide(findings: list[Finding], validation_errors: list[str], risk: RiskScore | None = None) -> Decision:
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

    # no rule fired: the ML score only decides whether a person should take a closer look
    if risk is not None and risk.needs_check:
        return Decision(outcome=DecisionType.HUMAN_REVIEW,
                        reason=f"No rule fired, but it looks unusual (risk {risk.score:.2f}): " + "; ".join(risk.reasons))
    if risk is not None:
        return Decision(outcome=DecisionType.APPROVE, reason=f"No check required (risk {risk.score:.2f}).")
    return Decision(outcome=DecisionType.APPROVE, reason="No issues found against the PO, shipment and contract.")


def router_node(state: InvoiceState) -> dict:
    return {"decision": decide(state.get("findings") or [], state.get("validation_errors") or [], state.get("risk"))}
