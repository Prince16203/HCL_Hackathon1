"""Entry point for running invoices through the pipeline:
extract -> validate -> match -> rules -> ml_score -> (reasoning) -> explain -> router -> (human review).
The graph itself is wired in app/graph/builder.py; the API goes through app/api/service.py."""
from app.graph.builder import build_graph, graph, run_invoice

__all__ = ["build_graph", "graph", "run_invoice"]
