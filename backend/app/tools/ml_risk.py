"""Unusual-invoice score. An Isolation Forest learns what a *normal* invoice looks like from ~2,000 synthetic
normal invoices built from the real master data (we have far too few real invoices to train on, and no labels).

Isolation Forest is good at odd combinations but under-scores a value beyond anything it saw in training
(10% fuel when training never went past 8%), so each feature is also checked against the vendor's normal
range. The score is the higher of the two. It never decides money or the route: at most it says "look closer".
"""
import math
from functools import lru_cache

import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest

from app import config
from app.rules import APPROVAL_CLAIMS, EXCEPTION_CLAIMS, find_claim
from app.schemas import RiskScore
from app.tools import math_tools as m

MODEL_VERSION = "iforest-v1"
SEED = 42
N_NORMAL = 2000

FEATURES = ["fuel_pct", "rate_var_pct", "qty_vs_po_pct", "qty_vs_received_pct", "damage_pct", "gst_diff_pct",
            "hours_late", "other_charge_pct", "missing_pod", "seen_before", "note_claim"]
# smallest band width per feature, so a tiny wobble outside a very tight normal range isn't a big deal
MIN_WIDTH = {"fuel_pct": 1.0, "rate_var_pct": 1.0, "qty_vs_po_pct": 1.0, "qty_vs_received_pct": 1.0,
             "damage_pct": 1.0, "gst_diff_pct": 0.5, "hours_late": 4.0, "other_charge_pct": 1.0,
             "missing_pod": 0.25, "seen_before": 0.25, "note_claim": 0.25}


def _num(value) -> float:
    return float(value) if value is not None else 0.0


def features(invoice, po, shipment, history) -> dict[str, float]:
    line_haul, subtotal = _num(invoice.line_haul), _num(invoice.subtotal)
    po_rate, po_qty = (po["unit_rate"], po["qty"]) if po else (None, None)
    received = shipment.get("received_qty") if shipment else None
    damaged = (shipment or {}).get("damaged_qty") or 0
    late = m.hours_late(po["due_time"], shipment.get("receiver_time")) if po and shipment else None
    claim, _ = find_claim(invoice, shipment, APPROVAL_CLAIMS + EXCEPTION_CLAIMS)
    return {
        "fuel_pct": _num(m.pct_of(invoice.fuel or 0, line_haul)) if line_haul else 0.0,
        "rate_var_pct": _num(m.pct_variance(invoice.unit_rate, po_rate)) if po_rate and invoice.unit_rate is not None else 0.0,
        "qty_vs_po_pct": _num(m.pct_variance(invoice.qty, po_qty)) if po_qty and invoice.qty is not None else 0.0,
        "qty_vs_received_pct": _num(m.pct_variance(invoice.qty, received)) if received and invoice.qty is not None else 0.0,
        "damage_pct": _num(m.pct_of(damaged, (received or 0) + damaged)) if damaged else 0.0,
        "gst_diff_pct": _num(m.pct_variance(invoice.gst, m.gst(subtotal))) if subtotal and invoice.gst is not None else 0.0,
        "hours_late": late if late is not None else 0.0,
        "other_charge_pct": _num(m.pct_of(invoice.other_charge or 0, subtotal)) if subtotal else 0.0,
        "missing_pod": 0.0 if shipment and shipment.get("pod_present") else 1.0,
        "seen_before": 1.0 if history else 0.0,
        "note_claim": 1.0 if claim else 0.0,
    }


def synthetic_normal(n: int = N_NORMAL, seed: int = SEED) -> tuple[np.ndarray, list[str]]:
    """Normal invoices for the real vendors: PO rate and qty, fuel 5-8% (often right at the 8% cap, like the
    real ones), delivered on time or a few hours early, GST exactly 18%, no extras, POD on file."""
    rng = np.random.default_rng(seed)
    master = pd.read_excel(config.MASTER_XLSX, sheet_name="Case Data")["Vendor"].to_list()
    rows, vendors = [], []
    for _ in range(n):
        fuel = 8.0 if rng.random() < 0.6 else rng.uniform(5.0, 8.0)
        rows.append([
            fuel,
            rng.normal(0, 0.05),            # rate: PO rate, tiny rounding noise
            rng.normal(0, 0.05),            # qty vs PO
            rng.normal(0, 0.05),            # qty vs received
            abs(rng.normal(0, 0.05)),       # damage
            rng.normal(0, 0.02),            # GST rounding
            -rng.uniform(0, 8),             # hours late (negative = early)
            abs(rng.normal(0, 0.05)),       # extra charges
            abs(rng.normal(0, 0.02)),       # missing POD / seen before / note claim are ~0 when normal
            abs(rng.normal(0, 0.02)),
            abs(rng.normal(0, 0.02)),
        ])
        vendors.append(master[rng.integers(len(master))])
    return np.array(rows), vendors


@lru_cache(maxsize=1)
def _model():
    X, vendors = synthetic_normal()
    forest = IsolationForest(n_estimators=200, max_samples=256, random_state=SEED).fit(X)
    raw = forest.score_samples(X)  # higher = more normal

    # map the raw score to 0..1 so 99% of normal invoices land under the threshold
    edge, typical = np.percentile(raw, 1), np.median(raw)
    logit = lambda p: math.log(p / (1 - p))
    scale = (typical - edge) / (logit(config.ML_RISK_THRESHOLD) - logit(0.02))

    bands = {}
    for vendor in set(vendors):
        rows = X[[v == vendor for v in vendors]]
        bands[vendor] = (rows.min(axis=0), rows.max(axis=0))
    bands[None] = (X.min(axis=0), X.max(axis=0))
    return forest, edge, scale, bands


def _forest_risk(x: np.ndarray) -> float:
    forest, edge, scale, _ = _model()
    s = forest.score_samples(x.reshape(1, -1))[0]
    z = math.log(config.ML_RISK_THRESHOLD / (1 - config.ML_RISK_THRESHOLD)) + (edge - s) / scale
    return 1 / (1 + math.exp(-z))


def _describe(name: str, value: float, lo: float, hi: float, vendor: str) -> str:
    who = vendor or "this vendor"
    return {
        "fuel_pct": f"fuel is {value:.1f}% of line haul; normal for {who} is {lo:.1f} to {hi:.1f}%",
        "rate_var_pct": f"unit rate is {value:+.1f}% vs the PO rate; normally it matches",
        "qty_vs_po_pct": f"billed quantity is {value:+.1f}% vs the PO",
        "qty_vs_received_pct": f"billed quantity is {value:+.1f}% vs what the receiver accepted",
        "damage_pct": f"{value:.1f}% of the units arrived damaged",
        "gst_diff_pct": f"GST is {value:+.2f}% off 18% of the subtotal",
        "hours_late": f"delivered {value:.1f} h after the due time; normally on time or early",
        "other_charge_pct": f"extra charges are {value:.1f}% of the subtotal; normally there are none",
        "missing_pod": "no proof of delivery on file",
        "seen_before": "an invoice like this one is already on file",
        "note_claim": "a note makes a claim (an approval or a delay excuse)",
    }[name]


def score(feats: dict[str, float], vendor: str | None = None) -> RiskScore:
    _, _, _, bands = _model()
    lo, hi = bands.get(vendor) or bands[None]
    x = np.array([feats[name] for name in FEATURES])

    outside = []  # (how far outside the vendor's normal range, in band widths, reason)
    for i, name in enumerate(FEATURES):
        width = max(hi[i] - lo[i], MIN_WIDTH[name])
        gap = max(x[i] - hi[i], lo[i] - x[i], 0.0) / width
        if gap > 0:
            outside.append((gap, _describe(name, x[i], lo[i], hi[i], vendor)))
    outside.sort(reverse=True)

    range_risk = outside[0][0] / (outside[0][0] + 1) if outside else 0.0
    risk = round(max(_forest_risk(x), range_risk), 2)
    needs_check = risk >= config.ML_RISK_THRESHOLD
    reasons = [reason for gap, reason in outside if gap / (gap + 1) >= config.ML_RISK_THRESHOLD][:3]
    if needs_check and not reasons:
        reasons = ["an unusual combination of values for this vendor"]
    return RiskScore(score=risk, needs_check=needs_check, reasons=reasons, model_version=MODEL_VERSION)


def assess(invoice, po, shipment, history) -> RiskScore:
    return score(features(invoice, po, shipment, history), invoice.vendor)
