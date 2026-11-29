"""Unusual-invoice score. An Isolation Forest learns what a normal invoice looks like from ~2,000 synthetic
normal invoices built from the real master data (10 real invoices is far too few to train on, and there are
no labels). Isolation Forest under-scores values beyond anything it saw in training, so every feature is also
checked against the vendor's normal range and the score is the higher of the two. It never decides money or
the route, it only says "look closer"."""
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
# feature -> (smallest band width, reason when it's outside the vendor's normal range)
FEATURES = {
    "fuel_pct": (1.0, "fuel is {v:.1f}% of line haul; normal for {who} is {lo:.1f} to {hi:.1f}%"),
    "rate_var_pct": (1.0, "unit rate is {v:+.1f}% vs the PO rate; normally it matches"),
    "qty_vs_po_pct": (1.0, "billed quantity is {v:+.1f}% vs the PO"),
    "qty_vs_received_pct": (1.0, "billed quantity is {v:+.1f}% vs what the receiver accepted"),
    "damage_pct": (1.0, "{v:.1f}% of the units arrived damaged"),
    "gst_diff_pct": (0.5, "GST is {v:+.2f}% off 18% of the subtotal"),
    "hours_late": (4.0, "delivered {v:.1f} h after the due time; normally on time or early"),
    "other_charge_pct": (1.0, "extra charges are {v:.1f}% of the subtotal; normally there are none"),
    "missing_pod": (0.25, "no proof of delivery on file"),
    "seen_before": (0.25, "an invoice like this one is already on file"),
    "note_claim": (0.25, "a note makes a claim (an approval or a delay excuse)"),
}
NAMES = list(FEATURES)


def _f(x) -> float:
    return float(x) if x is not None else 0.0


def features(inv, po, shipment, history) -> dict[str, float]:
    lh, sub = _f(inv.line_haul), _f(inv.subtotal)
    received = shipment.get("received_qty") if shipment else None
    damaged = (shipment or {}).get("damaged_qty") or 0
    late = m.hours_late(po["due_time"], shipment.get("receiver_time")) if po and shipment else None
    return {
        "fuel_pct": _f(m.pct_of(inv.fuel or 0, lh)) if lh else 0.0,
        "rate_var_pct": _f(m.pct_variance(inv.unit_rate, po["unit_rate"])) if po and inv.unit_rate is not None else 0.0,
        "qty_vs_po_pct": _f(m.pct_variance(inv.qty, po["qty"])) if po and inv.qty is not None else 0.0,
        "qty_vs_received_pct": _f(m.pct_variance(inv.qty, received)) if received and inv.qty is not None else 0.0,
        "damage_pct": _f(m.pct_of(damaged, (received or 0) + damaged)) if damaged else 0.0,
        "gst_diff_pct": _f(m.pct_variance(inv.gst, m.gst(sub))) if sub and inv.gst is not None else 0.0,
        "hours_late": late if late is not None else 0.0,
        "other_charge_pct": _f(m.pct_of(inv.other_charge or 0, sub)) if sub else 0.0,
        "missing_pod": 0.0 if shipment and shipment.get("pod_present") else 1.0,
        "seen_before": 1.0 if history else 0.0,
        "note_claim": 1.0 if find_claim(inv, shipment, APPROVAL_CLAIMS + EXCEPTION_CLAIMS)[0] else 0.0,
    }


def synthetic_normal(n: int = 2000, seed: int = SEED):
    """PO rate and qty, fuel 5-8% (often right at the 8% cap like the real ones), on time or a few hours early,
    GST exactly 18%, no extras, POD on file. Small noise so no feature is perfectly constant."""
    rng = np.random.default_rng(seed)
    vendors = pd.read_excel(config.MASTER_XLSX, sheet_name="Case Data")["Vendor"].to_list()
    rows, who = [], []
    for _ in range(n):
        fuel = 8.0 if rng.random() < 0.6 else rng.uniform(5.0, 8.0)
        rows.append([fuel, rng.normal(0, 0.05), rng.normal(0, 0.05), rng.normal(0, 0.05), abs(rng.normal(0, 0.05)),
                     rng.normal(0, 0.02), -rng.uniform(0, 8), abs(rng.normal(0, 0.05)),
                     abs(rng.normal(0, 0.02)), abs(rng.normal(0, 0.02)), abs(rng.normal(0, 0.02))])
        who.append(vendors[rng.integers(len(vendors))])
    return np.array(rows), who


def _logit(p):
    return math.log(p / (1 - p))


@lru_cache(maxsize=1)
def _model():
    X, who = synthetic_normal()
    forest = IsolationForest(n_estimators=200, max_samples=256, random_state=SEED).fit(X)
    raw = forest.score_samples(X)  # higher = more normal
    edge, typical = np.percentile(raw, 1), np.median(raw)
    # scaled so 99% of normal invoices land under the threshold and a typical one around 0.02
    scale = (typical - edge) / (_logit(config.ML_RISK_THRESHOLD) - _logit(0.02))
    bands = {v: (X[[w == v for w in who]].min(axis=0), X[[w == v for w in who]].max(axis=0)) for v in set(who)}
    bands[None] = (X.min(axis=0), X.max(axis=0))
    return forest, edge, scale, bands


def score(feats: dict[str, float], vendor: str | None = None) -> RiskScore:
    forest, edge, scale, bands = _model()
    lo, hi = bands.get(vendor) or bands[None]
    x = np.array([feats[n] for n in NAMES])
    s = forest.score_samples(x.reshape(1, -1))[0]
    forest_risk = 1 / (1 + math.exp(-(_logit(config.ML_RISK_THRESHOLD) + (edge - s) / scale)))

    outside = []  # (how far outside the normal range, in band widths, reason)
    for i, (name, (min_width, text)) in enumerate(FEATURES.items()):
        gap = max(x[i] - hi[i], lo[i] - x[i], 0.0) / max(hi[i] - lo[i], min_width)
        if gap > 0:
            outside.append((gap, text.format(v=x[i], lo=lo[i], hi=hi[i], who=vendor or "this vendor")))
    outside.sort(reverse=True)

    risk = round(max(forest_risk, outside[0][0] / (outside[0][0] + 1) if outside else 0.0), 2)
    needs_check = risk >= config.ML_RISK_THRESHOLD
    reasons = [r for g, r in outside if g / (g + 1) >= config.ML_RISK_THRESHOLD][:3]
    if needs_check and not reasons:
        reasons = ["an unusual combination of values for this vendor"]
    return RiskScore(score=risk, needs_check=needs_check, reasons=reasons, model_version=MODEL_VERSION)


def assess(inv, po, shipment, history) -> RiskScore:
    return score(features(inv, po, shipment, history), inv.vendor)
