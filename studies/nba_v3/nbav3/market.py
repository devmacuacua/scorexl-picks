"""What the market says: no-margin probabilities and the margin / total they imply."""
from dataclasses import dataclass
from typing import Dict, Optional

from .data import Book, Game
from .stats import phi_inv


def fair_two_way(a: float, b: float) -> float:
    """P(first side) without the bookmaker's margin."""
    return (1 / a) / (1 / a + 1 / b)


def fair_ah(book: Optional[Book]) -> Dict[float, float]:
    """home line → P(home covers), no margin."""
    return {line: fair_two_way(o["home"], o["away"]) for line, o in (book.ah if book else {}).items()}


def fair_ou(book: Optional[Book]) -> Dict[float, float]:
    """total line → P(over), no margin."""
    return {line: fair_two_way(o["over"], o["under"]) for line, o in (book.ou if book else {}).items()}


@dataclass
class MarketView:
    ref: str                      # "Pinnacle" or "1xBet sem margem"
    sharp: bool                   # the reference is a sharp book (any market)
    sharp_ah: bool                # per market: the spread / total / moneyline reference is Pinnacle
    sharp_ou: bool
    sharp_ml: bool
    margin: Optional[float]       # implied home − away
    total: Optional[float]        # implied total
    p_home_ml: Optional[float]
    ah: Dict[float, float]        # the reference's fair curves
    ou: Dict[float, float]


def implied_margin(curve: Dict[float, float], sigma: float) -> Optional[float]:
    """From the line closest to 50/50: P(home covers L) = Φ((m + L)/σ) ⇒ m = σ·Φ⁻¹(P) − L."""
    pts = [(l, p) for l, p in curve.items() if 0.05 < p < 0.95]
    if not pts:
        return None
    line, p = min(pts, key=lambda lp: abs(lp[1] - 0.5))
    return sigma * phi_inv(p) - line


def implied_total(curve: Dict[float, float], sigma: float) -> Optional[float]:
    """P(over L) = Φ((T − L)/σ) ⇒ T = L + σ·Φ⁻¹(P)."""
    pts = [(l, p) for l, p in curve.items() if 0.05 < p < 0.95]
    if not pts:
        return None
    line, p = min(pts, key=lambda lp: abs(lp[1] - 0.5))
    return line + sigma * phi_inv(p)


def view(g: Game, sigma_m: float, sigma_t: float) -> Optional[MarketView]:
    """Pinnacle per market when it has it, else 1xBet without margin (a weaker reference)."""
    ah, ou = fair_ah(g.sharp), fair_ou(g.sharp)
    sharp_ah, sharp_ou = bool(ah), bool(ou)
    if not ah:
        ah = fair_ah(g.soft)
    if not ou:
        ou = fair_ou(g.soft)
    ml_book = g.sharp if g.sharp and g.sharp.ml else g.soft
    p_ml = fair_two_way(ml_book.ml["home"], ml_book.ml["away"]) if ml_book and ml_book.ml else None
    if not ah and not ou and p_ml is None:
        return None
    sharp = sharp_ah or sharp_ou
    return MarketView(ref="Pinnacle" if sharp else "1xBet sem margem", sharp=sharp,
                      sharp_ah=sharp_ah, sharp_ou=sharp_ou, sharp_ml=bool(g.sharp and g.sharp.ml),
                      margin=implied_margin(ah, sigma_m), total=implied_total(ou, sigma_t),
                      p_home_ml=p_ml, ah=ah, ou=ou)
