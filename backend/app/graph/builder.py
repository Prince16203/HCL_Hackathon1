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
from app.graph.nodes.reasoning import reasoning_node
from app.graph.nodes.router import router_node
from app.graph.nodes.rules import rules_node
from app.graph.nodes.validate import validate_node
from app.graph.state import InvoiceState
from app.schemas import DecisionType

# the checkpointer only reloads types it's told about (needed to pause for human review and resume)
STATE_TYPES = ["Invoice", "Finding", "FindingType", "Severity", "Evidence", "Decision", "DecisionType", "AuditEvent"]


def _checkpointer():
    return InMemorySaver(serde=JsonPlusSerializer(allowed_msgpack_modules=[("app.schemas", t) for t in STATE_TYPES]))


def _validate_said(out, state):
    errors = out["validation_errors"]
    return "totals add up" if not errors else f"{len(errors)} problem(s): " + "; ".join(errors)


def _match_said(out, state):
    return (f"PO {'found' if out['po'] else 'missing'}, shipment {'found' if out['shipment'] else 'missing'}, "
            f"{len(out['history'])} earlier copies")


def _rules_said(out, state):
    findings = out["findings"]
    listed = ", ".join(f"{f.type.value} ₹{f.impact_inr:,.2f}" for f in findings)
    return f"{len(findings)} finding(s){': ' + listed if listed else ''}; {len(out['ambiguous'])} need reasoning"


def _start(state):
    # skip extraction when the invoice is already known (tests, re-runs, "full check")
    return "validate" if state.get("invoice") is not None else "extract"


def _after_validate(state):
    # failures go through the router so it stays the only place that sets a decision
    return "router" if state.get("validation_errors") else "match"


def _after_rules(state):
    return "reasoning" if state.get("ambiguous") else "explain"


def _after_router(state):
    return "human_review" if state["decision"].outcome == DecisionType.HUMAN_REVIEW else END


def build_graph(checkpointer=None):
    g = StateGraph(InvoiceState)
    g.add_node("extract", extract_node)  # logs its own audit event
    g.add_node("validate", audited("validate", describe=_validate_said)(validate_node))
    g.add_node("match", audited("match", describe=_match_said)(match_node))
    g.add_node("rules", audited("rules", describe=_rules_said)(rules_node))
    g.add_node("reasoning", audited("reasoning", actor="llm",
                                    describe=lambda out, s: f"{len(s['ambiguous'])} ambiguous finding(s) passed through")(reasoning_node))
    g.add_node("explain", audited("explain", actor="llm", describe=lambda out, s: "summary written")(explain_node))
    g.add_node("router", audited("router", describe=lambda out, s: f"{out['decision'].outcome.value}: {out['decision'].reason}")(router_node))
    g.add_node("human_review", audited("human_review", actor="user", describe=lambda out, s: "reviewer action recorded")(human_review_node))

    g.add_conditional_edges(START, _start, ["extract", "validate"])
    g.add_edge("extract", "validate")
    g.add_conditional_edges("validate", _after_validate, ["match", "router"])
    g.add_edge("match", "rules")
    g.add_conditional_edges("rules", _after_rules, ["reasoning", "explain"])
    g.add_edge("reasoning", "explain")
    g.add_edge("explain", "router")
    g.add_conditional_edges("router", _after_router, ["human_review", END])
    g.add_edge("human_review", END)
    return g.compile(checkpointer=checkpointer or _checkpointer(), interrupt_before=["human_review"])


graph = build_graph()


def initial_state(invoice_id: str, source_file=None, invoice=None) -> InvoiceState:
    return {
        "invoice_id": invoice_id, "source_file": str(source_file or ""), "raw_text": "", "invoice": invoice,
        "validation_errors": [], "po": None, "shipment": None, "history": [], "findings": [], "ambiguous": [],
        "summary": "", "dispute_email": "", "decision": None, "audit": [],
    }


def run_invoice(source_file=None, invoice=None, invoice_id: str | None = None) -> dict:
    """Run one invoice. Pass a PDF path, or an already-extracted Invoice to skip [1]."""
    invoice_id = invoice_id or (Path(source_file).stem if source_file else invoice.invoice_no)
    thread = {"configurable": {"thread_id": f"{invoice_id}-{uuid4().hex[:8]}"}}
    graph.invoke(initial_state(invoice_id, source_file, invoice), thread)
    snapshot = graph.get_state(thread)
    return {**snapshot.values, "thread_id": thread["configurable"]["thread_id"],
            "waiting_for_human": "human_review" in snapshot.next}
