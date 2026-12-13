"""Walk-forward engine: for each day, everything is fitted on what was known before that day's games.

Used by the backtest (every day in order) and by the daily run (the last day). For day D:
  1. ratings on the games already played, pulled toward D's standings;
  2. the ensemble's weights, σ and calibration on the games of earlier days (as seen then);
  3. market view, candidates and selection for D's games.
After D's results are known its games become ensemble samples for the next days.
"""
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from . import ensemble
from .candidates import Candidate, build, grade
from .data import Game
from .market import view
from .ratings import Ratings
from .select import Entry, choose


@dataclass
class DayOut:
    day: str
    best: List[Entry]
    secondary: List[Entry]
    rejected: List[Entry]
    candidates: List[Candidate]
    fit: ensemble.Fit
    projs: Dict[int, object] = field(default_factory=dict)
    skipped: List[str] = field(default_factory=list)


def components(proj, ratings: Ratings):
    cm = {"ratings": proj.margin}
    if proj.home.net_ewma is not None and proj.away.net_ewma is not None:
        cm["form"] = proj.home.net_ewma - proj.away.net_ewma + ratings.hca
    ct = {"ratings": proj.total}
    if proj.home.pts_l10 is not None and proj.away.pts_l10 is not None:
        ct["form"] = proj.home.pts_l10 + proj.away.pts_l10
    return cm, ct


def by_day(games: List[Game]) -> "OrderedDict[str, List[Game]]":
    out = OrderedDict()
    for g in sorted(games, key=lambda x: (x.day, x.tip)):
        out.setdefault(g.day, []).append(g)
    return out


class Engine:
    def __init__(self, cfg: dict, rating_params: Optional[dict] = None, ens_params: Optional[dict] = None):
        self.cfg, self.rp, self.ep = cfg, rating_params, ens_params
        self.samples: List[ensemble.Sample] = []
        self.graded: List[tuple] = []

    def run_day(self, day: str, todays: List[Game], all_games: List[Game]) -> DayOut:
        cutoff = min(g.tip for g in todays)
        played = [g for g in all_games if g.result and g.tip < cutoff and g.day < day]
        standings = todays[0].standings
        r = Ratings(self.rp).fit(played, standings, cutoff)
        fit = ensemble.fit(self.samples, self.graded, self.ep)
        cal = lambda p: ensemble.calibrate(p, fit)
        cands, projs, skipped, pending = [], {}, [], []
        for g in todays:
            proj = r.project(g)
            mv = view(g, fit.sigma_margin, fit.sigma_total)
            if proj is None or mv is None or g.soft is None or mv.margin is None:
                skipped.append(f"{g.match}: " + ("sem odds 1xBet" if g.soft is None or mv is None else "sem margem de mercado" if mv.margin is None else "equipa sem dados"))
                continue
            cm, ct = components(proj, r)
            margin = ensemble.combine(mv.margin, cm, fit.beta_margin)
            total = ensemble.combine(mv.total, ct, fit.beta_total)
            projs[g.id] = proj
            cands += build(g, mv, margin, total, fit.sigma_margin, fit.sigma_total, cal)
            pending.append((g, mv, cm, ct))
        best, secondary, rejected = choose(cands, projs, self.cfg, fit.n)
        # learn from today once it is played
        for g, mv, cm, ct in pending:
            if g.result:
                self.samples.append(ensemble.Sample(mv.margin, mv.total, cm, ct, g.result[0] - g.result[1], sum(g.result)))
        for c in cands:
            st = grade(c)
            if st in ("win", "loss") and c.sharp:
                self.graded.append((c.p_win / (1 - c.p_push) if c.p_push < 1 else c.p_win, 1 if st == "win" else 0))
        return DayOut(day, best, secondary, rejected, cands, fit, projs, skipped)

    def run(self, games: List[Game]) -> List[DayOut]:
        return [self.run_day(d, gs, games) for d, gs in by_day(games).items()]
