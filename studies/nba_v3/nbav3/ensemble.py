"""Prediction ensemble: the market as the anchor, each model as a correction learned on past games.

For the margin (and, separately, the total) every component gives an estimate; the stack is

    estimate = market + Σ β_j · (component_j − market)

with β fitted by ridge regression on games already played (walk-forward), shrunk toward 0: with
little evidence the ensemble *is* the market, and a model earns weight only by having beaten it
out of sample. No weight is set by hand. The spread of the residuals gives σ, and a logistic
recalibration of the final probabilities is fitted once there are enough graded bets.

Components today: ratings (ridge, recency-weighted, rest/b2b) and recent form (EWMA of margins).
Tree models (XGBoost, Random Forest) plug in as more components through `extra` once a season-
scale dataset exists; on ~150 games they would only fit noise, so they are not used yet.
"""
import math
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from .stats import logit, ridge, sigm

DEFAULTS = {
    "shrink_games": 60,          # β prior strength (in games) toward "trust the market"
    "sigma_margin_prior": 12.5, "sigma_total_prior": 18.0, "sigma_prior_games": 40,
    "calib_min": 400,            # graded probabilities before the logistic recalibration is fitted
}


@dataclass
class Sample:
    """One played game, as the ensemble saw it before tip-off."""
    market_margin: float
    market_total: Optional[float]
    comps_margin: Dict[str, float]
    comps_total: Dict[str, float]
    margin: int
    total: int


@dataclass
class Fit:
    beta_margin: Dict[str, float] = field(default_factory=dict)
    beta_total: Dict[str, float] = field(default_factory=dict)
    sigma_margin: float = 12.5
    sigma_total: float = 18.0
    calib: tuple = (0.0, 1.0)    # p' = σ(a + b·logit p)
    n: int = 0


def _stack(samples: List[Sample], kind: str, shrink: float) -> Dict[str, float]:
    key = "comps_margin" if kind == "m" else "comps_total"
    names = sorted({k for s in samples for k in getattr(s, key)})
    if not names:
        return {}
    ix = {k: i for i, k in enumerate(names)}
    rows = []
    for s in samples:
        anchor = s.market_margin if kind == "m" else s.market_total
        if anchor is None:
            continue
        y = (s.margin if kind == "m" else s.total) - anchor
        x = {ix[k]: v - anchor for k, v in getattr(s, key).items()}
        rows.append((x, y, 1.0))
    if not rows:
        return {k: 0.0 for k in names}
    beta = ridge(rows, len(names), [shrink * 25.0] * len(names))   # ×25: deviations are in points (σ≈5 between models)
    return {k: beta[ix[k]] for k in names}


def combine(anchor: Optional[float], comps: Dict[str, float], beta: Dict[str, float]) -> Optional[float]:
    if anchor is None:
        return None
    return anchor + sum(beta.get(k, 0.0) * (v - anchor) for k, v in comps.items())


def fit(samples: List[Sample], graded: List[tuple], params: Optional[dict] = None) -> Fit:
    p = {**DEFAULTS, **(params or {})}
    f = Fit(n=len(samples))
    f.beta_margin = _stack(samples, "m", p["shrink_games"])
    f.beta_total = _stack(samples, "t", p["shrink_games"])
    k = p["sigma_prior_games"]
    rm = [(s.margin - combine(s.market_margin, s.comps_margin, f.beta_margin)) ** 2 for s in samples]
    rt = [(s.total - combine(s.market_total, s.comps_total, f.beta_total)) ** 2 for s in samples if s.market_total is not None]
    f.sigma_margin = math.sqrt((sum(rm) + k * p["sigma_margin_prior"] ** 2) / (len(rm) + k))
    f.sigma_total = math.sqrt((sum(rt) + k * p["sigma_total_prior"] ** 2) / (len(rt) + k))
    if len(graded) >= p["calib_min"]:
        f.calib = _platt(graded)
    return f


def _platt(graded: List[tuple]) -> tuple:
    """Logistic recalibration (a, b) by Newton steps, ridge toward identity (0, 1)."""
    a, b, lam = 0.0, 1.0, 10.0
    for _ in range(30):
        ga = gb = haa = hab = hbb = 0.0
        for pr, y in graded:
            x = logit(pr)
            q = sigm(a + b * x)
            r = q - y
            wq = q * (1 - q)
            ga += r
            gb += r * x
            haa += wq
            hab += wq * x
            hbb += wq * x * x
        ga += lam * a
        gb += lam * (b - 1)
        haa += lam
        hbb += lam
        det = haa * hbb - hab * hab
        if abs(det) < 1e-12:
            break
        a -= (hbb * ga - hab * gb) / det
        b -= (haa * gb - hab * ga) / det
    return (a, b)


def calibrate(p: float, f: Fit) -> float:
    a, b = f.calib
    return p if (a, b) == (0.0, 1.0) else sigm(a + b * logit(p))
