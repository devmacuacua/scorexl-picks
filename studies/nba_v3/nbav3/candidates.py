"""Every bet on offer at 1xBet for a game (moneyline, spread, total; both sides; every line),
with the ensemble's probability, the market's, the expected value and the edge."""
from dataclasses import dataclass
from typing import List, Optional

from .data import Game
from .market import MarketView
from .stats import phi


@dataclass
class Candidate:
    game: Game
    market: str          # moneyline | spread | total
    side: str            # home | away | over | under
    line: Optional[float]  # the side's own line (spread: +5.5 for the side receiving 5.5); total: the total
    odd: float
    p_win: float         # ensemble, calibrated
    p_push: float
    p_market: float      # no-margin market probability of the same outcome
    sharp: bool          # the market reference for this market is Pinnacle
    agrees: bool         # the model's correction to the market points to this side
    est: float           # the ensemble's margin (spread/ML) or total
    est_market: float
    exact: bool = True   # the reference has this very line (else its probability comes from the normal curve)

    @property
    def ev(self) -> float:
        return self.p_win * self.odd + self.p_push

    @property
    def edge(self) -> float:
        return self.p_win - self.p_market

    @property
    def label(self) -> str:
        team = self.game.home if self.side == "home" else self.game.away
        if self.market == "moneyline":
            return f"{team} ML"
        if self.market == "spread":
            return f"{team} {self.line:+g}"
        return f"{'Over' if self.side == 'over' else 'Under'} {self.line:g}"


def _cover(x: float, sigma: float, integer: bool):
    """(P win, P push) for X ~ N(x, σ) where the bet wins when X > 0 (X takes whole values)."""
    if integer:
        return phi((x - 0.5) / sigma), phi((x + 0.5) / sigma) - phi((x - 0.5) / sigma)
    return phi(x / sigma), 0.0


def build(g: Game, mv: MarketView, margin: float, total: Optional[float], sigma_m: float, sigma_t: float,
          calibrate) -> List[Candidate]:
    out: List[Candidate] = []
    soft = g.soft
    if soft is None:
        return out
    mm, mt = mv.margin, mv.total
    if soft.ml and mv.p_home_ml is not None and mm is not None:
        ph = phi(margin / sigma_m)
        for side, p, pm in (("home", ph, mv.p_home_ml), ("away", 1 - ph, 1 - mv.p_home_ml)):
            out.append(Candidate(g, "moneyline", side, None, soft.ml[side], calibrate(p), 0.0, pm, mv.sharp_ml,
                                 (margin - mm) * (1 if side == "home" else -1) > 0, margin, mm))
    if mm is not None:
        for hl, o in soft.ah.items():
            integer = float(hl).is_integer()
            for side in ("home", "away"):
                s = 1 if side == "home" else -1
                pw, pp = _cover(s * (margin + hl), sigma_m, integer)
                if hl in mv.ah and not integer:
                    pm = mv.ah[hl] if side == "home" else 1 - mv.ah[hl]
                else:
                    pm, _ = _cover(s * (mm + hl), sigma_m, integer)
                out.append(Candidate(g, "spread", side, hl if side == "home" else -hl, o[side], calibrate(pw), pp, pm,
                                     mv.sharp_ah, s * (margin - mm) > 0, margin, mm, hl in mv.ah and not integer))
    if total is not None and mt is not None:
        for line, o in soft.ou.items():
            integer = float(line).is_integer()
            for side in ("over", "under"):
                s = 1 if side == "over" else -1
                pw, pp = _cover(s * (total - line), sigma_t, integer)
                if line in mv.ou and not integer:
                    pm = mv.ou[line] if side == "over" else 1 - mv.ou[line]
                else:
                    pm, _ = _cover(s * (mt - line), sigma_t, integer)
                out.append(Candidate(g, "total", side, line, o[side], calibrate(pw), pp, pm, mv.sharp_ou,
                                     s * (total - mt) > 0, total, mt, line in mv.ou and not integer))
    return out


def grade(c: Candidate) -> Optional[str]:
    """win / loss / push from the final score (overtime included); None before the result."""
    if c.game.result is None:
        return None
    h, a = c.game.result
    if c.market == "moneyline":
        return "win" if (h > a) == (c.side == "home") else "loss"
    if c.market == "spread":
        x = (h - a if c.side == "home" else a - h) + c.line
    else:
        x = (h + a - c.line) * (1 if c.side == "over" else -1)
    return "win" if x > 0 else "loss" if x < 0 else "push"
