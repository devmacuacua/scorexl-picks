#!/usr/bin/env python3
"""Recolha NBA via BALLDONTLIE (+ odds Pinnacle via The Odds API, opcional).

Substituto da parte NBA de fetch_apisports.py. Grava no MESMO formato de data/nba/D.json
(games, standings, team_quarters, yesterday_results), por defeito em data/nba_bdl/D.json
para correr em paralelo com a api-sports até ser validado.

Uso:
  BALLDONTLIE_KEY=... [THEODDSAPI_KEY=...] python scripts/fetch_balldontlie.py [--date AAAA-MM-DD] [--out data/nba]

Fontes:
  BALLDONTLIE (https://api.balldontlie.io, cabeçalho "Authorization: <chave>")
    - /nba/v1/games (plano grátis): jogos de D, resultados de D-1 com parciais, época inteira
      -> classificação, pontos a favor/contra e médias por quarto calculadas aqui.
    - /nba/v1/player_injuries (ALL-STAR ou superior): lesões. Sem acesso (401) fica em "errors".
    - /nba/v2/odds (GOAT): odds das casas americanas em "odds_us" (sem Pinnacle). Sem acesso fica em "errors".
  The Odds API (https://api.the-odds-api.com/v4, se THEODDSAPI_KEY existir)
    - Pinnacle -> "odds_sharp"; 1xBet (ou a primeira casa europeia disponível) -> "odds".
    - Convertido para o formato api-sports: "Home/Away", "Asian Handicap" ("Home X"/"Away X",
      X = linha da equipa da CASA) e "Over/Under".
Só biblioteca padrão. Erros de um pedido ficam em "errors" e não param o resto.
"""
import argparse
import datetime as dt
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from zoneinfo import ZoneInfo

BDL_KEY = os.environ.get("BALLDONTLIE_KEY", "").strip()
ODDS_KEY = os.environ.get("THEODDSAPI_KEY", "").strip()
BDL = "https://api.balldontlie.io"
ODDS = "https://api.the-odds-api.com/v4"
MAPUTO = ZoneInfo("Africa/Maputo")
NEW_YORK = ZoneInfo("America/New_York")
SOFT_PREFERRED = ("onexbet", "marathonbet", "betfair_ex_eu", "unibet_eu", "williamhill", "sport888", "betsson")
BOOK_NAMES = {"pinnacle": "Pinnacle", "onexbet": "1xBet", "marathonbet": "Marathon Bet",
              "betfair_ex_eu": "Betfair", "unibet_eu": "Unibet", "williamhill": "WilliamHill",
              "sport888": "888sport", "betsson": "Betsson"}

ERRORS = []
CALLS = {"bdl": 0, "odds": 0}
MIN_GAP = float(os.environ.get("BDL_MIN_GAP", "12.5"))  # plano grátis: 5 pedidos/min
_last = {"t": 0.0}


def http_json(url, headers=None):
    req = urllib.request.Request(url, headers=headers or {})
    with urllib.request.urlopen(req, timeout=40) as r:
        return json.loads(r.read().decode()), dict(r.headers)


def bdl(path, params=None, paginate=True):
    """GET à BALLDONTLIE com paginação por cursor; devolve a lista 'data' ou None se falhar.
    Caminhos NBA com prefixo /nba (especificação OpenAPI); num 404 tenta o caminho antigo sem /nba."""
    out, cursor, fallback = [], None, path.startswith("/nba/")
    while True:
        q = list((params or {}).items()) if isinstance(params, dict) else list(params or [])
        q.append(("per_page", 100))
        if cursor:
            q.append(("cursor", cursor))
        url = f"{BDL}{path}?{urllib.parse.urlencode(q)}"
        for attempt in range(4):
            wait = MIN_GAP - (time.time() - _last["t"])
            if wait > 0:
                time.sleep(wait)
            _last["t"] = time.time()
            CALLS["bdl"] += 1
            try:
                body, _ = http_json(url, {"Authorization": BDL_KEY})
                break
            except urllib.error.HTTPError as e:
                if e.code == 404 and fallback:
                    path, fallback = path[len("/nba"):], False
                    url = f"{BDL}{path}?{urllib.parse.urlencode(q)}"
                    continue
                if e.code == 429 and attempt < 3:
                    time.sleep(30)
                    continue
                ERRORS.append({"source": "balldontlie", "path": path, "status": e.code,
                               "error": "sem acesso neste plano" if e.code == 401 else str(e)})
                return None
            except Exception as e:  # rede, JSON
                if attempt < 3:
                    time.sleep(5)
                    continue
                ERRORS.append({"source": "balldontlie", "path": path, "error": str(e)})
                return None
        out.extend(body.get("data", []))
        cursor = (body.get("meta") or {}).get("next_cursor")
        if not paginate or not cursor:
            return out


def tipoff(g):
    s = g.get("datetime")
    if not s:
        return None
    t = dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
    return t.astimezone(MAPUTO).isoformat(timespec="minutes")


def is_final(g):
    return g.get("status_state") == "final" or str(g.get("status", "")).lower().startswith("final")


def status_code(g):
    st = g.get("status_state")
    if st == "final" or is_final(g):
        return "FT"
    if st in ("postponed", "canceled", "suspended", "abandoned", "delayed"):
        return {"postponed": "POST", "canceled": "CANC", "suspended": "SUSP",
                "abandoned": "ABD", "delayed": "DEL"}[st]
    if st == "in_progress" or (st is None and (g.get("period") or 0) > 0):
        return "LIVE"
    return "NS"


def quarters(g):
    q = {f"q{i}": [g.get(f"home_q{i}"), g.get(f"visitor_q{i}")] for i in range(1, 5)}
    ots = [(g.get(f"home_ot{i}"), g.get(f"visitor_ot{i}")) for i in range(1, 4)]
    ots = [o for o in ots if o[0] is not None or o[1] is not None]
    q["ot"] = [sum(o[0] or 0 for o in ots), sum(o[1] or 0 for o in ots)] if ots else [None, None]
    return q


def build_season_tables(season_games, before_date):
    """Classificação e médias por quarto a partir dos jogos terminados antes de before_date."""
    done = sorted((g for g in season_games if is_final(g) and g["date"][:10] < before_date
                   and g.get("home_team_score") is not None), key=lambda g: g["date"])
    teams = {}
    for g in done:
        for side, opp in (("home", "visitor"), ("visitor", "home")):
            t = g[f"{side}_team"]
            r = teams.setdefault(t["full_name"], {"team": t, "won": 0, "lost": 0, "pf": 0, "pa": 0,
                                                  "qs": [], "home": [0, 0], "road": [0, 0]})
            pf, pa = g[f"{side}_team_score"], g[f"{opp}_team_score"]
            win = pf > pa
            r["won"] += win
            r["lost"] += not win
            r["pf"] += pf
            r["pa"] += pa
            rec = r["home"] if side == "home" else r["road"]
            rec[0 if win else 1] += 1
            if g.get(f"{side}_q1") is not None:
                r["qs"].append((g[f"{side}_q1"], g[f"{opp}_q1"], g[f"{side}_q2"], g[f"{opp}_q2"]))
    standings, tq = [], {}
    for conf in ("East", "West"):
        rows = [r for r in teams.values() if r["team"].get("conference") == conf]
        rows.sort(key=lambda r: (-(r["won"] / max(1, r["won"] + r["lost"])), -(r["pf"] - r["pa"])))
        for i, r in enumerate(rows, 1):
            standings.append({"team": r["team"]["full_name"], "group": f"{'Eastern' if conf == 'East' else 'Western'} Conference",
                              "position": i, "won": r["won"], "lost": r["lost"],
                              "points_for": r["pf"], "points_against": r["pa"],
                              "home_record": f"{r['home'][0]}-{r['home'][1]}",
                              "road_record": f"{r['road'][0]}-{r['road'][1]}", "form": None,
                              "computed_from_games": True})
    for name, r in teams.items():
        def avg(rows):
            n = len(rows)
            if not n:
                return None
            return {k: round(sum(x[i] for x in rows) / n, 2)
                    for i, k in enumerate(("q1_for", "q1_against", "q2_for", "q2_against"))}
        tq[name] = {"games": r["won"] + r["lost"], "season": avg(r["qs"]), "last_10": avg(r["qs"][-10:])}
    return standings, tq


# ---------- The Odds API -> formato api-sports ----------

def odds_api_events():
    if not ODDS_KEY:
        ERRORS.append({"source": "the-odds-api", "error": "THEODDSAPI_KEY em falta: sem odds Pinnacle"})
        return [], None
    q = {"apiKey": ODDS_KEY, "regions": "eu", "markets": "h2h,spreads,totals", "oddsFormat": "decimal"}
    url = f"{ODDS}/sports/basketball_nba/odds?{urllib.parse.urlencode(q)}"
    try:
        CALLS["odds"] += 1
        body, headers = http_json(url)
        quota = {k: headers.get(k) for k in ("x-requests-remaining", "x-requests-used", "x-requests-last")}
        return body, quota
    except urllib.error.HTTPError as e:
        ERRORS.append({"source": "the-odds-api", "status": e.code, "error": e.read().decode()[:300]})
    except Exception as e:
        ERRORS.append({"source": "the-odds-api", "error": str(e)})
    return [], None


def fmt(x):
    return f"{x:g}"


def to_apisports(book, home, away):
    """Converte um bookmaker da The Odds API para {"bookmaker", "bets": {...}} estilo api-sports."""
    bets = {}
    for m in book.get("markets", []):
        oc = m.get("outcomes", [])
        if m["key"] == "h2h":
            d = {o["name"]: o["price"] for o in oc}
            if home in d and away in d:
                bets["Home/Away"] = [{"value": "Home", "odd": f"{d[home]:.2f}"},
                                     {"value": "Away", "odd": f"{d[away]:.2f}"}]
        elif m["key"] == "spreads":
            lst = []
            for o in oc:
                if o.get("point") is None:
                    continue
                home_line = o["point"] if o["name"] == home else -o["point"]
                side = "Home" if o["name"] == home else "Away"
                lst.append({"value": f"{side} {'+' if home_line > 0 else ''}{fmt(home_line)}", "odd": f"{o['price']:.2f}"})
            if lst:
                bets["Asian Handicap"] = lst
        elif m["key"] == "totals":
            lst = [{"value": f"{o['name']} {fmt(o['point'])}", "odd": f"{o['price']:.2f}"}
                   for o in oc if o.get("point") is not None]
            if lst:
                bets["Over/Under"] = lst
    return {"bookmaker": BOOK_NAMES.get(book["key"], book.get("title")), "bets": bets,
            "last_update": book.get("last_update")}


def match_odds(events, home, away):
    for ev in events:
        if ev.get("home_team") == home and ev.get("away_team") == away:
            return ev
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default=dt.datetime.now(MAPUTO).date().isoformat())
    ap.add_argument("--out", default="data/nba")
    a = ap.parse_args()
    D = a.date
    d0 = dt.date.fromisoformat(D)
    prev = (d0 - dt.timedelta(days=1)).isoformat()
    season = d0.year if d0.month >= 9 else d0.year - 1

    if not BDL_KEY:
        sys.exit("BALLDONTLIE_KEY em falta: nada gravado")

    season_games = bdl("/nba/v1/games", [("seasons[]", season), ("end_date", D)])
    if season_games is None:
        sys.exit(f"Jogos da época indisponíveis: nada gravado. Erros: {ERRORS}")
    today = [g for g in season_games if g["date"][:10] == D]
    if BDL_KEY and not today:  # a época pode não trazer jogos futuros: pedir o dia diretamente
        today = bdl("/nba/v1/games", [("dates[]", D)]) or []
    yday = [g for g in season_games if g["date"][:10] == prev]
    played_prev = {g[s]["full_name"] for g in yday for s in ("home_team", "visitor_team")}

    standings, tq = build_season_tables(season_games, D)

    injuries = None
    if BDL_KEY:
        raw = bdl("/nba/v1/player_injuries")
        if raw is not None:
            injuries = {}
            for i in raw:
                p = i.get("player") or {}
                team = (p.get("team") or {}).get("full_name") or p.get("team_id")
                injuries.setdefault(str(team), []).append({
                    "player": f"{p.get('first_name', '')} {p.get('last_name', '')}".strip(),
                    "status": i.get("status"), "return_date": i.get("return_date"),
                    "description": i.get("description")})

    odds_us = {}
    if BDL_KEY and today:
        raw = bdl("/nba/v2/odds", [("dates[]", D)])
        for o in raw or []:
            odds_us.setdefault(o["game_id"], []).append({k: o.get(k) for k in (
                "vendor", "spread_home_value", "spread_home_odds", "spread_away_value", "spread_away_odds",
                "moneyline_home_odds", "moneyline_away_odds", "total_value", "total_over_odds",
                "total_under_odds", "updated_at")})

    events, quota = odds_api_events() if today else ([], None)

    games = []
    for g in sorted(today, key=lambda g: g.get("datetime") or ""):
        home, away = g["home_team"]["full_name"], g["visitor_team"]["full_name"]
        ev = match_odds(events, home, away)
        books = {b["key"]: b for b in (ev or {}).get("bookmakers", [])}
        sharp = books.get("pinnacle") or books.get("betfair_ex_eu")
        soft_key = next((k for k in SOFT_PREFERRED if k in books and k != (sharp or {}).get("key")
                         and books[k].get("markets")), None)
        games.append({
            "id": g["id"], "home": home, "away": away, "tipoff_maputo": tipoff(g),
            "status": status_code(g),
            "back_to_back": {"home": home in played_prev, "away": away in played_prev},
            "odds": to_apisports(books[soft_key], home, away) if soft_key else None,
            "odds_sharp": to_apisports(sharp, home, away) if sharp else None,
            "bookmakers_available": [BOOK_NAMES.get(k, books[k].get("title")) for k in books],
            "odds_us": odds_us.get(g["id"]),
            "injuries": {"home": (injuries or {}).get(home), "away": (injuries or {}).get(away)} if injuries is not None else None,
        })

    yesterday_results = [{
        "id": g["id"], "home": g["home_team"]["full_name"], "away": g["visitor_team"]["full_name"],
        "status": status_code(g), "score_home": g.get("home_team_score"), "score_away": g.get("visitor_team_score"),
        "quarters": quarters(g)} for g in yday]

    out = {"date": D, "sport": "NBA", "season": season,
           "note": "date = data americana; tipoff_maputo é a madrugada seguinte em Maputo. Classificação e "
                   "médias por quarto calculadas a partir dos jogos BALLDONTLIE; odds via The Odds API.",
           "games": games, "yesterday_results": yesterday_results, "standings": standings,
           "team_quarters": tq,
           "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
           "source": "balldontlie+the-odds-api", "api_calls": CALLS, "odds_api_quota": quota,
           "errors": ERRORS}
    os.makedirs(a.out, exist_ok=True)
    path = os.path.join(a.out, f"{D}.json")
    with open(path, "w") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print(f"{path}: {len(games)} jogos, {len(yesterday_results)} resultados de {prev}, "
          f"{len(standings)} equipas, chamadas {CALLS}, erros {len(ERRORS)}")


if __name__ == "__main__":
    main()
