from pathlib import Path
from uuid import uuid4

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.graph import END, START, StateGraph

from app.audit.audit_log import audited
from app.graph.nodes.explain import explain_node
from app.graph.nodes.extract import extract_node
from app.graph.nodes.human_review import human_review_node
from app.graph.nodes.match import match_node
from app.graph.nodes.ml_score import ml_score_node
from app.graph.nodes.reasoning import reasoning_node
from app.graph.nodes.router import router_node
from app.graph.nodes.rules import rules_node
from app.graph.nodes.validate import validate_node
from app.graph.state import InvoiceState
from app.schemas import DecisionType

# the checkpointer only reloads types it's told about (needed to pause for human review and resume)
STATE_TYPES = ["Invoice", "Finding", "FindingType", "Severity", "Evidence", "Decision", "DecisionType", "AuditEvent", "RiskScore"]


def _said_validate(out, s):
    return "totals add up" if not out["validation_errors"] else "; ".join(out["validation_errors"])


def _said_match(out, s):
    found = lambda k: "found" if out[k] else "missing"
    return f"PO {found('po')}, shipment {found('shipment')}, {len(out['history'])} earlier copies"


def _said_rules(out, s):
    listed = ", ".join(f"{f.type.value} ₹{f.impact_inr:,.2f}" for f in out["findings"])
    return f"{len(out['findings'])} finding(s){': ' + listed if listed else ''}; {len(out['ambiguous'])} need reasoning"


def _said_risk(out, s):
    r = out["risk"]
    return f"risk {r.score:.2f} ({'look closer' if r.needs_check else 'normal'})" + (f": {r.reasons[0]}" if r.reasons else "")


def _after_ml(state):
    if state.get("ambiguous"):
        return "reasoning"
    if state.get("findings") or state.get("full_check"):
        return "explain"
    return "router"  # fast path: nothing fired, no LLM call needed


def build_graph(checkpointer=None):
    g = StateGraph(InvoiceState)
    g.add_node("extract", extract_node)  # extract, reasoning and explain log their own audit events
    g.add_node("validate", audited("validate", describe=_said_validate)(validate_node))
    g.add_node("match", audited("match", describe=_said_match)(match_node))
    g.add_node("rules", audited("rules", describe=_said_rules)(rules_node))
    g.add_node("ml_score", audited("ml_score", describe=_said_risk)(ml_score_node))
    g.add_node("reasoning", reasoning_node)
    g.add_node("explain", explain_node)
    g.add_node("router", audited("router", describe=lambda out, s: f"{out['decision'].outcome.value}: {out['decision'].reason}")(router_node))
    g.add_node("human_review", audited("human_review", actor="user", describe=lambda out, s: "reviewer action recorded")(human_review_node))

    # skip extraction when the invoice is already known (tests, re-runs)
    g.add_conditional_edges(START, lambda s: "validate" if s.get("invoice") is not None else "extract", ["extract", "validate"])
    g.add_edge("extract", "validate")
    # failures go through the router too, so it stays the only place a decision is made
    g.add_conditional_edges("validate", lambda s: "router" if s.get("validation_errors") else "match", ["match", "router"])
    g.add_edge("match", "rules")
    g.add_edge("rules", "ml_score")
    g.add_conditional_edges("ml_score", _after_ml, ["reasoning", "explain", "router"])
    g.add_edge("reasoning", "explain")
    g.add_edge("explain", "router")
    g.add_conditional_edges("router", lambda s: "human_review" if s["decision"].outcome == DecisionType.HUMAN_REVIEW else END,
                            ["human_review", END])
    g.add_edge("human_review", END)
    serde = JsonPlusSerializer(allowed_msgpack_modules=[("app.schemas", t) for t in STATE_TYPES])
    return g.compile(checkpointer=checkpointer or InMemorySaver(serde=serde), interrupt_before=["human_review"])


graph = build_graph()


def default_id(source_file=None, invoice=None) -> str:
    # the file name, not the invoice number: a duplicate copy has the same invoice number as its original
    if source_file:
        return Path(source_file).stem
    if invoice is not None and invoice.source_file:
        return Path(invoice.source_file).stem
    return (invoice.invoice_no if invoice is not None else None) or uuid4().hex[:12]


def run_invoice(source_file=None, invoice=None, invoice_id: str | None = None, full_check: bool = False) -> dict:
    """Run one invoice: a PDF path, or an already-extracted Invoice to skip [1].
    full_check=True skips the fast path, so even a clean low-risk invoice goes through every step."""
    invoice_id = invoice_id or default_id(source_file, invoice)
    thread = {"configurable": {"thread_id": f"{invoice_id}-{uuid4().hex[:8]}"}}
    state = {"invoice_id": invoice_id, "source_file": str(source_file or ""), "raw_text": "", "invoice": invoice,
             "validation_errors": [], "po": None, "shipment": None, "history": [], "findings": [], "ambiguous": [],
             "risk": None, "full_check": full_check, "summary": "", "dispute_email": "", "decision": None, "audit": []}
    graph.invoke(state, thread)
    snap = graph.get_state(thread)
    return {**snap.values, "thread_id": thread["configurable"]["thread_id"], "waiting_for_human": "human_review" in snap.next}
