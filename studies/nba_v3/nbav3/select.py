"""Daily selection: rank every candidate, keep one per game, sort into BEST / SECONDARY / NO BET.

Ranking is by the expected value of the calibrated probability. Reliability enters as gates
(sharp reference, games of evidence, odds window, model agreement), and every threshold lives in
config.json, where the backtest records which values were validated. Nothing is forced: a day
where no candidate clears the gates returns only NO BET.
"""
import json
import os
from dataclasses import dataclass, field
from typing import List, Optional

from .candidates import Candidate
from .ratings import Projection

CONFIG = os.path.join(os.path.dirname(__file__), "..", "config.json")


def load_config(path: str = CONFIG) -> dict:
    with open(path) as f:
        return json.load(f)


@dataclass
class Entry:
    c: Candidate
    tier: str                     # best | secondary | rejected
    confidence: str               # alta | media | baixa
    reasons: List[str] = field(default_factory=list)
    risks: List[str] = field(default_factory=list)
    rejected_because: Optional[str] = None

    def as_dict(self) -> dict:
        c = self.c
        return {
            "game": c.game.match, "game_id": c.game.id, "tipoff": c.game.tip.isoformat(), "player": None,
            "market": c.market, "selection": c.label, "side": c.side, "line": c.line, "odds": c.odd,
            "p_model": round(c.p_win, 4), "p_push": round(c.p_push, 4), "p_market": round(c.p_market, 4),
            "ev": round(c.ev, 4), "edge": round(c.edge, 4), "confidence": self.confidence, "tier": self.tier,
            "reasons": self.reasons, "risks": self.risks, "rejected_because": self.rejected_because,
        }


def _gate(c: Candidate, proj: Projection, cfg: dict) -> Optional[str]:
    if not (cfg["odds_min"] <= c.odd <= cfg["odds_max"]):
        return f"odd {c.odd:.2f} fora de {cfg['odds_min']}-{cfg['odds_max']}"
    if c.market not in cfg["markets"]:
        return f"mercado {c.market} desligado"
    if cfg["require_sharp"] and not c.sharp:
        return "sem referência Pinnacle neste mercado"
    if min(proj.home.games, proj.away.games) < cfg["min_logged_games"] and cfg["min_logged_games"] > 0:
        return f"poucos jogos registados ({min(proj.home.games, proj.away.games)})"
    if cfg["require_agreement"] and not c.agrees:
        return "o modelo não corrige o mercado para este lado"
    if c.ev < cfg["ev_secondary"]:
        return f"valor {c.ev:.3f} < {cfg['ev_secondary']}"
    if c.ev > cfg.get("ev_max", 99):
        # Far above the sharp price is more often a stale or wrong quote than a real edge
        # (backtest to 07/12/2026: value ≥ 1.06 went 35-144 on spreads and totals).
        return f"valor suspeito {c.ev:.3f} > {cfg['ev_max']} (provável odd desatualizada)"
    if cfg.get("require_exact") and not c.exact:
        return "linha sem preço exato na referência"
    if c.edge < cfg["edge_min"]:
        return f"vantagem {c.edge:+.3f} < {cfg['edge_min']}"
    return None


def _reasons(c: Candidate, proj: Projection) -> List[str]:
    g = c.game
    out = [f"P modelo {c.p_win:.1%} vs mercado {c.p_market:.1%} (vantagem {c.edge:+.1%}); {c.odd:.2f} × P = valor {c.ev:.3f}"]
    if c.market == "total":
        out.append(f"total esperado {c.est:.1f} vs mercado {c.est_market:.1f}")
    else:
        out.append(f"margem esperada casa {c.est:+.1f} vs mercado {c.est_market:+.1f}")
    for team, f in ((g.home, proj.home), (g.away, proj.away)):
        bits = []
        if f.net_l10 is not None:
            bits.append(f"L10 {f.net_l10:+.1f}")
        if f.season_net is not None:
            bits.append(f"época {f.season_net:+.1f}")
        if f.b2b:
            bits.append("back-to-back")
        elif f.rest_days is not None and f.rest_days >= 2.5:
            bits.append(f"{f.rest_days:.0f} dias de descanso")
        if bits:
            out.append(f"{team}: " + ", ".join(bits))
    return out


def _risks(c: Candidate, proj: Projection, fit_n: int) -> List[str]:
    out = ["lesões não verificadas pelo modelo (sem dados de lesões neste histórico)"]
    if not c.sharp:
        out.append("referência = 1xBet sem margem (sem Pinnacle)")
    side_form = proj.home if c.side == "home" else proj.away if c.side == "away" else None
    if side_form and side_form.b2b:
        out.append("a equipa escolhida joga em back-to-back")
    for f, team in ((proj.home, c.game.home), (proj.away, c.game.away)):
        if f.net_std is not None and f.net_std >= 15:
            out.append(f"{team} irregular (desvio {f.net_std:.0f} pts)")
    if min(proj.home.games, proj.away.games) < 10:
        out.append(f"pouca forma registada ({min(proj.home.games, proj.away.games)} jogos)")
    if fit_n < 300:
        out.append(f"ensemble treinado em só {fit_n} jogos")
    if c.market == "spread" and abs(c.line) <= 3.5:
        out.append("linha curta: jogo de moeda ao ar")
    return out


def choose(cands: List[Candidate], projs: dict, cfg: dict, fit_n: int):
    """→ (best, secondary, rejected) Entry lists, best first."""
    by_game = {}
    for c in cands:
        by_game.setdefault(c.game.id, []).append(c)
    kept, rejected = [], []
    for gid, cs in by_game.items():
        proj = projs[gid]
        ok = [(c, _gate(c, proj, cfg)) for c in cs]
        passing = sorted([c for c, why in ok if why is None], key=lambda c: -c.ev)
        if passing:
            # one bet per game: spread, moneyline and total of one game are correlated
            for c in passing[: cfg["max_per_game"]]:
                kept.append(c)
        else:
            best, why = max(ok, key=lambda cw: cw[0].ev)
            rejected.append(Entry(best, "rejected", "-", _reasons(best, proj), _risks(best, proj, fit_n), why))
    kept.sort(key=lambda c: -c.ev)
    best, secondary = [], []
    for c in kept:
        proj = projs[c.game.id]
        strong = c.ev >= cfg["ev_best"] and c.edge >= cfg["edge_best"]
        tier = "best" if strong and len(best) < cfg["max_best"] else "secondary"
        if tier == "secondary" and len(secondary) >= cfg["max_secondary"]:
            rejected.append(Entry(c, "rejected", "-", _reasons(c, proj), _risks(c, proj, fit_n), "fora do limite diário"))
            continue
        conf = "alta" if tier == "best" and c.ev >= cfg["ev_high"] else "media" if tier == "best" else "baixa"
        e = Entry(c, tier, conf, _reasons(c, proj), _risks(c, proj, fit_n))
        (best if tier == "best" else secondary).append(e)
    return best, secondary, rejected
