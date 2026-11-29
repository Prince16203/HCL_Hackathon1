import functools

from app.schemas import AuditEvent


def _input_summary(state) -> str:
    inv = state.get("invoice")
    if inv is not None:
        return f"{inv.invoice_no} ({inv.vendor})"
    return state.get("source_file") or state.get("invoice_id", "")


def audited(step: str, actor: str = "system", describe=None):
    """Wrap a graph node so it appends one AuditEvent. Nodes that log themselves (extract) are left alone."""
    def wrap(fn):
        @functools.wraps(fn)
        def node(state):
            out = fn(state) or {}
            if "audit" in out:
                return out
            event = AuditEvent(
                invoice_id=out.get("invoice_id") or state.get("invoice_id") or "",
                step=step,
                actor=actor,
                input_summary=_input_summary(state),
                output_summary=describe(out, state) if describe else ", ".join(sorted(out)) or "no change",
            )
            return {**out, "audit": [event]}
        return node
    return wrap
