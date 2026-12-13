"""Team strength from what was known before tip-off: ridge ratings for the margin and the total.

Margin:  home − away = r_home − r_away + hca + b2b_home·δh + b2b_away·δa
Points:  pts(team vs opp) = μ + off_team + def_opp + home·h + b2b(team)·βo + b2b(opp)·βd

Both are weighted by recency (half-life in days) and pulled toward the day's standings (points
for/against per game), so a team with few logged games falls back on its season numbers. The
priors' strengths are parameters the backtest can tune, not fixed opinions.
"""
from dataclasses import dataclass
from datetime import datetime
from typing import Dict, List, Optional

from .data import Game, Standing
from .stats import ewma, mean, ridge, std

DEFAULTS = {
    "half_life_days": 45,
    "team_prior_games": 6,      # the standings count as this many games of evidence per team
    "hca_prior": 2.5, "hca_prior_games": 40,
    "b2b_prior": -1.5, "b2b_prior_games": 40,
    "pts_prior_games": 6,
}


@dataclass
class TeamForm:
    games: int
    rest_days: Optional[float]
    b2b: bool
    net_l5: Optional[float]
    net_l10: Optional[float]
    net_l15: Optional[float]
    net_ewma: Optional[float]
    net_std: Optional[float]       # consistency: spread of its margins
    pts_l10: Optional[float]
    season_net: Optional[float]    # standings
    season_pts: Optional[float]


@dataclass
class Projection:
    margin: float                  # expected home − away
    total: float                   # expected points
    home: TeamForm
    away: TeamForm
    n_logged: int                  # completed games the ratings were fitted on


class Ratings:
    def __init__(self, params: Optional[dict] = None):
        self.p = {**DEFAULTS, **(params or {})}

    def fit(self, played: List[Game], standings: Dict[str, Standing], at: datetime):
        p = self.p
        self.at, self.standings, self.played = at, standings, played
        teams = sorted({t for g in played for t in (g.home, g.away)} | set(standings))
        self.ix = {t: i for i, t in enumerate(teams)}
        n = len(teams)
        lg = mean(s.pf / s.n for s in standings.values()) or 112.0
        self.lg = lg

        def w(g):
            return 0.5 ** (max((at - g.tip).total_seconds(), 0) / 86400 / p["half_life_days"])

        # margin model: [ratings..., hca, b2b_home, b2b_away]
        k = n + 3
        rows = []
        for g in played:
            x = {self.ix[g.home]: 1.0, self.ix[g.away]: -1.0, n: 1.0}
            if g.b2b_home:
                x[n + 1] = 1.0
            if g.b2b_away:
                x[n + 2] = 1.0
            rows.append((x, g.result[0] - g.result[1], w(g)))
        prior = [0.0] * k
        alpha = [0.0] * k
        for t, i in self.ix.items():
            s = standings.get(t)
            prior[i] = (s.pf - s.pa) / s.n if s else 0.0
            alpha[i] = p["team_prior_games"] if s else 1.0
        prior[n], alpha[n] = p["hca_prior"], p["hca_prior_games"]
        # b2b_prior is the tired team's own margin effect (−1.5): home tired lowers home − away, away tired raises it.
        prior[n + 1], alpha[n + 1] = p["b2b_prior"], p["b2b_prior_games"]
        prior[n + 2], alpha[n + 2] = -p["b2b_prior"], p["b2b_prior_games"]
        beta = ridge(rows, k, alpha, prior)
        self.r = {t: beta[i] for t, i in self.ix.items()}
        self.hca, self.b2b_h, self.b2b_a = beta[n], beta[n + 1], beta[n + 2]

        # points model: [μ, off..., def..., home, b2b_team, b2b_opp]
        k2 = 1 + 2 * n + 3
        rows2 = []
        for g in played:
            for team, opp, pts, home, b2b_t, b2b_o in (
                    (g.home, g.away, g.result[0], 1.0, g.b2b_home, g.b2b_away),
                    (g.away, g.home, g.result[1], 0.0, g.b2b_away, g.b2b_home)):
                x = {0: 1.0, 1 + self.ix[team]: 1.0, 1 + n + self.ix[opp]: 1.0}
                if home:
                    x[1 + 2 * n] = 1.0
                if b2b_t:
                    x[2 + 2 * n] = 1.0
                if b2b_o:
                    x[3 + 2 * n] = 1.0
                rows2.append((x, pts, w(g)))
        prior2, alpha2 = [0.0] * k2, [0.0] * k2
        prior2[0], alpha2[0] = lg, 1.0
        for t, i in self.ix.items():
            s = standings.get(t)
            prior2[1 + i] = s.pf / s.n - lg if s else 0.0
            prior2[1 + n + i] = s.pa / s.n - lg if s else 0.0
            alpha2[1 + i] = alpha2[1 + n + i] = p["pts_prior_games"] if s else 1.0
        prior2[1 + 2 * n], alpha2[1 + 2 * n] = p["hca_prior"] / 2, p["hca_prior_games"]
        alpha2[2 + 2 * n] = alpha2[3 + 2 * n] = p["b2b_prior_games"]
        beta2 = ridge(rows2, k2, alpha2, prior2)
        self.mu = beta2[0]
        self.off = {t: beta2[1 + i] for t, i in self.ix.items()}
        self.dfn = {t: beta2[1 + n + i] for t, i in self.ix.items()}
        self.home_pts, self.b2b_off, self.b2b_def = beta2[1 + 2 * n], beta2[2 + 2 * n], beta2[3 + 2 * n]
        return self

    def _form(self, team: str, b2b: bool, tip: datetime) -> TeamForm:
        log = [(g.tip, (g.result[0] - g.result[1]) * (1 if g.home == team else -1), g.result[0] if g.home == team else g.result[1])
               for g in self.played if team in (g.home, g.away)]
        log.sort()
        nets, pts = [x[1] for x in log], [x[2] for x in log]
        s = self.standings.get(team)
        last = log[-1][0] if log else None
        return TeamForm(
            games=len(log), rest_days=(tip - last).total_seconds() / 86400 if last else None, b2b=b2b,
            net_l5=mean(nets[-5:]) if len(nets) >= 3 else None, net_l10=mean(nets[-10:]) if len(nets) >= 5 else None,
            net_l15=mean(nets[-15:]) if len(nets) >= 8 else None, net_ewma=ewma(nets, 5),
            net_std=std(nets[-15:]), pts_l10=mean(pts[-10:]) if len(pts) >= 5 else None,
            season_net=(s.pf - s.pa) / s.n if s else None, season_pts=s.pf / s.n if s else None)

    def project(self, g: Game) -> Optional[Projection]:
        if g.home not in self.r or g.away not in self.r:
            return None
        m = self.r[g.home] - self.r[g.away] + self.hca + (self.b2b_h if g.b2b_home else 0) + (self.b2b_a if g.b2b_away else 0)
        ph = self.mu + self.off[g.home] + self.dfn[g.away] + self.home_pts + (self.b2b_off if g.b2b_home else 0) + (self.b2b_def if g.b2b_away else 0)
        pa = self.mu + self.off[g.away] + self.dfn[g.home] + (self.b2b_off if g.b2b_away else 0) + (self.b2b_def if g.b2b_home else 0)
        return Projection(m, ph + pa, self._form(g.home, g.b2b_home, g.tip), self._form(g.away, g.b2b_away, g.tip), len(self.played))
