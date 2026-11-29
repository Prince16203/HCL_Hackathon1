"""[4c] ML risk score: how unusual does this invoice look next to normal ones from the same vendor?
Rules have already run and always win; this only decides whether the slow LLM path and a human are needed."""
from app.graph.state import InvoiceState
from app.tools.ml_risk import assess


def ml_score_node(state: InvoiceState) -> dict:
    inv = state["invoice"]
    risk = assess(inv, state.get("po"), state.get("shipment"), state.get("history") or [])
    out = {"risk": risk}
    if not state.get("findings") and not state.get("full_check"):
        # fast path: no rule fired, so explain is skipped and this is the summary
        if risk.needs_check:
            out["summary"] = (f"No contract rule fired, but the invoice looks unusual for {inv.vendor} "
                              f"(risk {risk.score:.2f}): " + "; ".join(risk.reasons) + ".")
        else:
            out["summary"] = (f"No contract rule fired and the invoice looks normal for {inv.vendor} "
                              f"(risk {risk.score:.2f}). No check required.")
    return out
