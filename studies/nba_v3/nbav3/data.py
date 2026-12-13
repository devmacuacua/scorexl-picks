"""Games for the NBA v3 model: odds snapshot, context and (once played) the result.

One loader today: the scorexl-picks archive (data/nba/D.json, the engine's daily input until
09/12/2026, plus the next days' yesterday_results). Other sources (a BALLDONTLIE download, an
export of the backend's engine tables) only need to yield the same Game records.
"""
import glob
import json
import os
from dataclasses import dataclass, field
from datetime import datetime
from typing import Dict, List, Optional, Tuple

ARCHIVE = os.path.join(os.path.dirname(__file__), "..", "..", "..", "data", "nba")


@dataclass
class Book:
    name: str
    ml: Dict[str, float] = field(default_factory=dict)                 # {"home": odd, "away": odd}
    ah: Dict[float, Dict[str, float]] = field(default_factory=dict)    # home line → {"home": odd, "away": odd}
    ou: Dict[float, Dict[str, float]] = field(default_factory=dict)    # total line → {"over": odd, "under": odd}


@dataclass
class Standing:
    team: str
    group: Optional[str]
    won: int
    lost: int
    pf: float
    pa: float

    @property
    def n(self) -> int:
        return self.won + self.lost


@dataclass
class Game:
    id: int
    day: str                       # the engine's day (Maputo) whose input carried this game
    tip: datetime
    home: str
    away: str
    b2b_home: bool
    b2b_away: bool
    snapshot: Optional[str]        # when the odds were read
    soft: Optional[Book]           # 1xBet: the book we bet at
    sharp: Optional[Book]          # Pinnacle: the reference
    standings: Dict[str, Standing]
    result: Optional[Tuple[int, int]] = None   # (home, away) final, overtime included

    @property
    def match(self) -> str:
        return f"{self.home} vs {self.away}"


def _num(s):
    try:
        return float(str(s).strip())
    except (TypeError, ValueError):
        return None


def parse_book(o) -> Optional[Book]:
    if not o or not o.get("bets"):
        return None
    bets = o["bets"]
    b = Book(o.get("bookmaker") or "?")
    for v in bets.get("Home/Away") or []:
        odd = _num(v.get("odd"))
        if odd and v.get("value") in ("Home", "Away"):
            b.ml[v["value"].lower()] = odd
    # api-sports layout: "Home -6.5" / "Away -6.5" are the two sides of the same HOME line -6.5.
    for v in bets.get("Asian Handicap") or []:
        p = str(v.get("value", "")).split()
        if len(p) == 2 and p[0] in ("Home", "Away"):
            line, odd = _num(p[1]), _num(v.get("odd"))
            if line is not None and odd:
                b.ah.setdefault(line, {})[p[0].lower()] = odd
    for v in bets.get("Over/Under") or []:
        p = str(v.get("value", "")).split()
        if len(p) == 2 and p[0] in ("Over", "Under"):
            line, odd = _num(p[1]), _num(v.get("odd"))
            if line is not None and odd:
                b.ou.setdefault(line, {})[p[0].lower()] = odd
    b.ah = {k: x for k, x in b.ah.items() if len(x) == 2}
    b.ou = {k: x for k, x in b.ou.items() if len(x) == 2}
    if len(b.ml) < 2:
        b.ml = {}
    return b if (b.ml or b.ah or b.ou) else None


def parse_standings(rows) -> Dict[str, Standing]:
    """First row per team = the full-season conference row (later rows: division, NBA Cup...)."""
    out = {}
    for r in rows or []:
        t = r.get("team")
        if not t or t in out or not (r.get("won", 0) + r.get("lost", 0)):
            continue
        out[t] = Standing(t, r.get("group"), r["won"], r["lost"], r.get("points_for") or 0, r.get("points_against") or 0)
    return out


def load_archive(folder: str = ARCHIVE) -> List[Game]:
    files = sorted(glob.glob(os.path.join(folder, "*.json")))
    results = {}
    for f in files:
        for r in json.load(open(f)).get("yesterday_results") or []:
            if r.get("status") in ("FT", "AOT") and r.get("score_home") is not None:
                results[r["id"]] = (int(r["score_home"]), int(r["score_away"]))
    games = {}
    for f in files:
        d = json.load(open(f))
        st = parse_standings(d.get("standings"))
        for g in d.get("games") or []:
            b2b = g.get("back_to_back") or {}
            soft = parse_book(g.get("odds"))
            games[g["id"]] = Game(
                id=g["id"], day=d["date"], tip=datetime.fromisoformat(g["tipoff_maputo"]),
                home=g["home"], away=g["away"], b2b_home=bool(b2b.get("home")), b2b_away=bool(b2b.get("away")),
                snapshot=d.get("generated_at"),
                soft=soft if soft and soft.name == "1xBet" else None,
                sharp=parse_book(g.get("odds_sharp")),
                standings=st, result=results.get(g["id"]))
    return sorted(games.values(), key=lambda x: (x.tip, x.id))
