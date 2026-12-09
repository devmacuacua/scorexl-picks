#!/usr/bin/env python3
"""Dados de futebol sem Sportmonks: football-data.co.uk (estatísticas e resultados) + The Odds API (jogos e odds).

Uso: THEODDSAPI_KEY=... python scripts/fetch_free_football.py [--date AAAA-MM-DD] [--days 2]

Porquê: sem a subscrição da Sportmonks, o ScoreXL só tem a Escócia e a Dinamarca. Este script
volta a pôr as grandes ligas em data/football/D.json, no MESMO formato do ScoreXL (fixtures com
odds_goals + overall/venue; yesterday_results), para que scripts/football_model.py e as regras v2
funcionem sem alterações.

  - Jogos e odds de golos (Mais/Menos, jogo inteiro): The Odds API, região eu (1xBet = "onexbet",
    Pinnacle = referência). 1 crédito por liga e execução.
  - Números da época por equipa (golos, cantos, cartões; só campeonato, logo sem taças):
    CSVs grátis de https://www.football-data.co.uk (atualizados umas vezes por semana).
  - Resultados para liquidar: The Odds API /scores (golos, últimos 3 dias; 2 créditos por liga)
    completados com o football-data (cantos, intervalo, cartões) quando já lá estiverem.

Junta-se ao ficheiro do ScoreXL: as ligas que o ScoreXL já trouxer nesse dia (ex.: Escócia)
ficam como estão; as outras são acrescentadas (marcadas com "origin": "free"). Os nomes das
equipas são os da The Odds API, nos jogos e nos resultados, para a liquidação os encontrar.
"""
import argparse
import csv
import datetime as dt
import difflib
import io
import json
import os
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MAPUTO = dt.timezone(dt.timedelta(hours=2))
UK = None  # football-data.co.uk: horas do Reino Unido (só servem para a data; usamos a data do CSV)
ODDS = "https://api.the-odds-api.com/v4"
ODDS_KEY = os.environ.get("THEODDSAPI_KEY", "").strip()
FD = "https://www.football-data.co.uk/mmz4281/{season}/{code}.csv"

# código football-data → (sport_key The Odds API, nome da prova como no modelo, league_id Sportmonks/ScoreXL)
LEAGUES = {
    "E0": ("soccer_epl", "Premier League", 8),
    "SP1": ("soccer_spain_la_liga", "La Liga", 564),
    "I1": ("soccer_italy_serie_a", "Serie A", 384),
    "D1": ("soccer_germany_bundesliga", "Bundesliga", 82),
    "F1": ("soccer_france_ligue_one", "Ligue 1", 301),
    "P1": ("soccer_portugal_primeira_liga", "Liga Portugal", 462),
    "N1": ("soccer_netherlands_eredivisie", "Eredivisie", 72),
    "SC0": ("soccer_spl", "Premiership", 501),
}

# nomes abreviados do football-data → nome por extenso (para comparar com a The Odds API)
FD_ALIAS = {
    "Man United": "Manchester United", "Man City": "Manchester City", "Nott'm Forest": "Nottingham Forest",
    "Wolves": "Wolverhampton Wanderers", "Tottenham": "Tottenham Hotspur", "Brighton": "Brighton and Hove Albion",
    "West Ham": "West Ham United", "Newcastle": "Newcastle United", "Leeds": "Leeds United",
    "Bournemouth": "AFC Bournemouth", "Sheffield United": "Sheffield United", "Leicester": "Leicester City",
    "Ipswich": "Ipswich Town", "Luton": "Luton Town", "Norwich": "Norwich City", "Coventry": "Coventry City",
    "Ath Madrid": "Atletico Madrid", "Ath Bilbao": "Athletic Bilbao", "Sociedad": "Real Sociedad",
    "Betis": "Real Betis", "Espanol": "Espanyol", "Vallecano": "Rayo Vallecano", "Celta": "Celta Vigo",
    "La Coruna": "Deportivo La Coruna", "Sp Gijon": "Sporting Gijon", "Oviedo": "Real Oviedo",
    "Inter": "Inter Milan", "Milan": "AC Milan", "Verona": "Hellas Verona",
    "Paris SG": "Paris Saint Germain", "St Etienne": "Saint Etienne",
    "M'gladbach": "Borussia Monchengladbach", "Dortmund": "Borussia Dortmund", "Leverkusen": "Bayer Leverkusen",
    "Ein Frankfurt": "Eintracht Frankfurt", "FC Koln": "FC Koln", "Hoffenheim": "TSG Hoffenheim",
    "Mainz": "FSV Mainz 05", "Bayern Munich": "Bayern Munich", "Hamburg": "Hamburger SV",
    "Sp Lisbon": "Sporting Lisbon", "Sp Braga": "Braga", "Guimaraes": "Vitoria Guimaraes",
    "For Sittard": "Fortuna Sittard", "Nijmegen": "NEC Nijmegen", "Zwolle": "PEC Zwolle",
    "Hearts": "Heart of Midlothian",
}
# nomes da The Odds API que a comparação automática não apanha → nome no football-data
ODDS_ALIAS = {"Vitória SC": "Guimaraes", "Vitoria SC": "Guimaraes"}
STOP = {"fc", "afc", "cf", "sc", "ac", "as", "ssc", "ud", "cd", "rc", "rcd", "sv", "vfb", "vfl", "tsg", "fsv", "bv",
        "club", "calcio", "de", "sl", "sad", "bc", "ogc", "losc", "us", "sk", "fk", "1", "05", "04", "1899", "1846",
        "1910", "1907", "1913", "football", "the", "and"}
EXPAND = {"utd": "united", "man": "manchester", "st": "saint", "sp": "sporting", "ath": "athletic"}

ERRORS = []
CALLS = {"odds": 0, "scores": 0, "football_data": 0}
QUOTA = {}


def norm(name):
    s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    s = s.replace("&", " and ").replace("'", "").replace(".", " ").replace("-", " ")
    toks = [EXPAND.get(t, t) for t in re.findall(r"[a-z0-9]+", s)]
    return [t for t in toks if t not in STOP]


def similarity(a, b):
    ta, tb = norm(a), norm(b)
    if not ta or not tb:
        return 0.0
    jac = len(set(ta) & set(tb)) / len(set(ta) | set(tb))
    seq = difflib.SequenceMatcher(None, " ".join(ta), " ".join(tb)).ratio()
    return max(jac, seq)


def match_teams(odds_names, fd_names):
    """Liga cada nome da The Odds API a um do football-data (melhor par primeiro, sem repetir). None se < 0.6."""
    pairs = []
    for o in odds_names:
        if ODDS_ALIAS.get(o) in fd_names:
            pairs.append((2.0, o, ODDS_ALIAS[o]))
        for f in fd_names:
            pairs.append((max(similarity(o, f), similarity(o, FD_ALIAS.get(f, f))), o, f))
    pairs.sort(reverse=True)
    out, used = {}, set()
    for s, o, f in pairs:
        if o in out or f in used or s < 0.6:
            continue
        out[o] = f
        used.add(f)
    return out


def http(url, tries=3):
    last = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "scorexl-picks/1.0"})
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.read(), r.headers
        except urllib.error.HTTPError as e:
            if e.code in (401, 403, 404, 422):
                raise
            last = e
        except Exception as e:
            last = e
        time.sleep(5 * (i + 1))
    raise last


def odds_api(path, **q):
    q.update(apiKey=ODDS_KEY)
    body, headers = http(f"{ODDS}{path}?{urllib.parse.urlencode(q)}")
    QUOTA.update({k: headers.get(k) for k in ("x-requests-remaining", "x-requests-used") if headers.get(k)})
    return json.loads(body)


def season_code(day):
    y = day.year if day.month >= 7 else day.year - 1
    return f"{y % 100:02d}{(y + 1) % 100:02d}"


def num(v):
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return None


def load_fd(code, day):
    """Jogos do campeonato desta época no football-data: [{date, home, away, ft, h1}]."""
    url = FD.format(season=season_code(day), code=code)
    CALLS["football_data"] += 1
    raw, _ = http(url)
    rows = []
    for r in csv.DictReader(io.StringIO(raw.decode("utf-8-sig", errors="replace"))):
        d, h, a = (r.get("Date") or "").strip(), (r.get("HomeTeam") or "").strip(), (r.get("AwayTeam") or "").strip()
        hg, ag = num(r.get("FTHG")), num(r.get("FTAG"))
        if not (d and h and a) or hg is None or ag is None:
            continue
        try:
            date = dt.datetime.strptime(d, "%d/%m/%Y" if len(d) == 10 else "%d/%m/%y").date()
        except ValueError:
            continue
        pair = lambda x, y: [x, y] if x is not None and y is not None else None
        cards = lambda s: (num(r.get(f"{s}Y")) or 0) + (num(r.get(f"{s}R")) or 0) if num(r.get(f"{s}Y")) is not None else None
        rows.append({
            "date": date, "home": h, "away": a,
            "ft": {"goals": [hg, ag], "corners": pair(num(r.get("HC")), num(r.get("AC"))),
                   "cards": pair(cards("H"), cards("A")), "shots": pair(num(r.get("HST")), num(r.get("AST"))),
                   "fouls": pair(num(r.get("HF")), num(r.get("AF"))), "offsides": None},
            "h1": {"goals": pair(num(r.get("HTHG")), num(r.get("HTAG")))},
        })
    return rows


LINES = {"goals": [0.5, 1.5, 2.5, 3.5, 4.5], "corners": [7.5, 8.5, 9.5, 10.5, 11.5, 12.5],
         "cards": [2.5, 3.5, 4.5, 5.5], "shots": [6.5, 7.5, 8.5, 9.5], "fouls": [20.5, 22.5, 24.5]}


def team_block(games, team):
    """Números de uma equipa (formato ScoreXL): jogos, média total, a favor, contra."""
    if not games:
        return {"games": 0, "avg_total": None, "for": None, "against": None}, []
    f = [g[0] if g_home else g[1] for g, g_home in games]
    a = [g[1] if g_home else g[0] for g, g_home in games]
    tot = [x + y for x, y in zip(f, a)]
    n = len(games)
    return {"games": n, "avg_total": round(sum(tot) / n, 2), "for": round(sum(f) / n, 2), "against": round(sum(a) / n, 2)}, tot


def metrics_for(rows, home, away, venue):
    out = {}
    for metric in ("goals", "corners", "cards", "shots", "fouls"):
        blocks = []
        for period in ("ft", "h1"):
            if period == "h1" and metric != "goals":
                continue
            def games(team, side):
                g = []
                for r in rows:
                    v = r[period].get(metric)
                    if v is None:
                        continue
                    if r["home"] == team and side in ("home", None):
                        g.append((v, True))
                    elif r["away"] == team and side in ("away", None):
                        g.append((v, False))
                return g
            gh, ga = games(home, "home" if venue else None), games(away, "away" if venue else None)
            if venue and (len(gh) < 3 or len(ga) < 3):  # como no ScoreXL: forma geral quando há menos de 3
                gh, ga = games(home, None), games(away, None)
            bh, th = team_block(gh, home)
            ba, ta = team_block(ga, away)
            lines = []
            for L in LINES[metric] if period == "ft" else [0.5, 1.5, 2.5]:
                hp = 100 * sum(t > L for t in th) / len(th) if th else None
                ap = 100 * sum(t > L for t in ta) / len(ta) if ta else None
                if hp is not None and ap is not None:
                    lines.append({"line": L, "home_pct": round(hp), "away_pct": round(ap), "prob": round((hp + ap) / 2)})
            exp = round((bh["avg_total"] + ba["avg_total"]) / 2, 2) if bh["games"] and ba["games"] else None
            blocks.append({"period": period, "expected": exp, "home": bh, "away": ba, "lines": lines})
        out[metric] = blocks
    return out


def odds_goals(ev):
    lines = {}
    for b in ev.get("bookmakers", []):
        for m in b.get("markets", []):
            if m.get("key") != "totals":
                continue
            by = {}
            for o in m.get("outcomes", []):
                if o.get("point") is not None:
                    by.setdefault(float(o["point"]), {})[o["name"].lower()] = float(o["price"])
            for L, v in by.items():
                if "over" in v and "under" in v:
                    lines.setdefault(L, {})[b["key"]] = v
    out = []
    for L in sorted(lines):
        bk = lines[L]
        if L != int(L) + 0.5:  # linhas inteiras/asiáticas não entram nas regras
            continue
        out.append({
            "line": L, "bookmakers": len(bk),
            "best": {"over": max(v["over"] for v in bk.values()), "under": max(v["under"] for v in bk.values())},
            "pinnacle": bk.get("pinnacle"),
            "onexbet": bk.get("onexbet"),
        })
    return out


def maputo(iso):
    return dt.datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone(MAPUTO)


def comps_to_settle(first):
    """Provas com palpites dos últimos 3 dias ainda por liquidar: só nessas se gastam créditos em /scores."""
    comps = set()
    for i in range(1, 4):
        d = (first - dt.timedelta(days=i)).isoformat()
        rp, pp = ROOT / "results" / "football" / f"{d}.json", ROOT / "picks" / "football" / f"{d}.json"
        try:
            if rp.exists():
                comps |= {r.get("competition") for r in json.loads(rp.read_text()).get("results", []) if r.get("status") == "pending"}
            elif pp.exists():
                comps |= {p.get("competition") for p in json.loads(pp.read_text()).get("picks", [])}
        except Exception:
            pass
    return comps


def collect(days):
    """Para cada liga: jogos (odds), resultados (scores) e o CSV. Devolve {code: {...}}.
    Créditos: /events é grátis; /odds (1 crédito) só para ligas com jogos nos dias pedidos;
    /scores (2 créditos) só para ligas com palpites por liquidar."""
    out = {}
    first = days[0]
    settle = comps_to_settle(first)
    for code, (sport, comp, lid) in LEAGUES.items():
        L = {"events": [], "scores": [], "fd": [], "map": {}}
        try:
            L["fd"] = load_fd(code, first)
        except Exception as e:
            ERRORS.append(f"football-data {code}: {e}")
        if ODDS_KEY:
            try:
                CALLS["events"] = CALLS.get("events", 0) + 1
                evs = odds_api(f"/sports/{sport}/events")
                busy = any(maputo(e["commence_time"]).date() in days for e in evs)
            except Exception as e:
                ERRORS.append(f"the-odds-api events {sport}: {e}")
                busy = True
            if busy:
                try:
                    CALLS["odds"] += 1
                    L["events"] = odds_api(f"/sports/{sport}/odds", regions="eu", markets="totals", oddsFormat="decimal")
                except Exception as e:
                    ERRORS.append(f"the-odds-api odds {sport}: {e}")
            if comp in settle:
                try:
                    CALLS["scores"] += 1
                    L["scores"] = odds_api(f"/sports/{sport}/scores", daysFrom=3)
                except Exception as e:
                    ERRORS.append(f"the-odds-api scores {sport}: {e}")
        names = {x for ev in L["events"] + L["scores"] for x in (ev.get("home_team"), ev.get("away_team")) if x}
        fd_names = {x for r in L["fd"] for x in (r["home"], r["away"])}
        L["map"] = match_teams(sorted(names), sorted(fd_names)) if fd_names else {}
        for n in sorted(names - set(L["map"])):
            if fd_names:
                ERRORS.append(f"{comp}: equipa sem correspondência no football-data: {n}")
        out[code] = L
    return out


def build_day(day, data):
    """Jogos de `day` e resultados dos 3 dias anteriores, no formato ScoreXL."""
    fixtures, results = [], []
    for code, (sport, comp, lid) in LEAGUES.items():
        L = data[code]
        past = [r for r in L["fd"] if r["date"] < day]
        for ev in L["events"]:
            ko = maputo(ev["commence_time"])
            if ko.date() != day:
                continue
            h, a = ev["home_team"], ev["away_team"]
            fh, fa = L["map"].get(h), L["map"].get(a)
            fx = {
                "id": ev["id"], "competition": comp, "league_id": lid,
                "kickoff_maputo": ko.isoformat(timespec="seconds"), "status": "NS",
                "home": h, "away": a, "url": None, "origin": "free",
                "odds_goals": odds_goals(ev),
            }
            if fh and fa:
                fx["venue"] = {"metrics": metrics_for(past, fh, fa, True), "outcomes": []}
                fx["overall"] = {"metrics": metrics_for(past, fh, fa, False), "outcomes": []}
            else:
                fx["venue"] = fx["overall"] = None
            fixtures.append(fx)
        # resultados: The Odds API (golos, rápido) + football-data (cantos, intervalo, cartões)
        fd_by = {(r["home"], r["away"], r["date"]): r for r in L["fd"]}
        seen = set()
        for ev in L["scores"]:
            if not ev.get("completed") or not ev.get("scores"):
                continue
            ko = maputo(ev["commence_time"])
            if not (day - dt.timedelta(days=3) <= ko.date() < day):
                continue
            h, a = ev["home_team"], ev["away_team"]
            sc = {s["name"]: num(s["score"]) for s in ev["scores"]}
            if sc.get(h) is None or sc.get(a) is None:
                continue
            fd = None
            for dd in (0, -1, 1):  # a data do CSV é a do Reino Unido
                fd = fd_by.get((L["map"].get(h), L["map"].get(a), ko.date() + dt.timedelta(days=dd)))
                if fd:
                    break
            pair = lambda p: {"home": p[0], "away": p[1], "total": p[0] + p[1]} if p else None
            ft = {k: pair((fd or {"ft": {}})["ft"].get(k)) for k in ("corners", "cards", "shots", "fouls", "offsides")}
            ft["goals"] = pair([sc[h], sc[a]])
            h1 = {"goals": pair(fd["h1"].get("goals")) if fd else None, "corners": None, "cards": None}
            results.append({"id": ev["id"], "competition": comp, "league_id": lid, "origin": "free",
                            "kickoff_maputo": ko.isoformat(timespec="seconds"), "home": h, "away": a,
                            "full_time": ft, "first_half": h1})
            seen.add((h, a))
        # jogos que só o football-data tem (ex.: The Odds API sem /scores para a liga)
        rev = {v: k for k, v in L["map"].items()}
        for r in L["fd"]:
            if not (day - dt.timedelta(days=3) <= r["date"] < day):
                continue
            h, a = rev.get(r["home"], r["home"]), rev.get(r["away"], r["away"])
            if (h, a) in seen:
                continue
            pair = lambda p: {"home": p[0], "away": p[1], "total": p[0] + p[1]} if p else None
            results.append({"id": None, "competition": comp, "league_id": lid, "origin": "free",
                            "kickoff_maputo": f"{r['date'].isoformat()}T12:00:00+02:00", "home": h, "away": a,
                            "full_time": {k: pair(r["ft"].get(k)) for k in ("goals", "corners", "cards", "shots", "fouls", "offsides")},
                            "first_half": {"goals": pair(r["h1"].get("goals")), "corners": None, "cards": None}})
    fixtures.sort(key=lambda f: f["kickoff_maputo"])
    return fixtures, results


def merge(path, day, fixtures, results):
    """Acrescenta ao ficheiro do ScoreXL as ligas que ele não trouxe nesse dia."""
    old = {}
    if path.exists():
        try:
            old = json.loads(path.read_text())
        except Exception:
            old = {}
    keep_fx = [f for f in old.get("fixtures", []) if f.get("origin") != "free"]
    keep_res = [y for y in old.get("yesterday_results", []) if y.get("origin") != "free"]
    # Por liga, fica a fonte com mais jogos com odd da 1xBet (empate → ScoreXL, que tem números mais completos).
    with_1x = lambda fs, lid: sum(1 for f in fs if f.get("league_id") == lid and any(o.get("onexbet") for o in f.get("odds_goals") or []))
    ours = {f["league_id"] for f in fixtures}
    swap = {lid for lid in ours if with_1x(fixtures, lid) > with_1x(keep_fx, lid)}
    keep_fx = [f for f in keep_fx if f.get("league_id") not in swap]
    sx_leagues = {f.get("league_id") for f in keep_fx}
    add_fx = [f for f in fixtures if f["league_id"] not in sx_leagues]
    # Os resultados entram sempre (a liquidação procura pelo nome das equipas; um jogo nosso de uma liga
    # que noutro dia veio do ScoreXL continua a encontrar o seu resultado). Duplicados não fazem mal.
    add_res = results
    has_sx = bool(keep_fx or keep_res) or "scorexl.com" in (old.get("source") or "")
    src = "football-data.co.uk + the-odds-api (formato scorexl)"
    errors = [e for e in old.get("errors", []) if not str(e).startswith("[free]")] + [f"[free] {e}" for e in ERRORS]
    out = {
        "date": day.isoformat(), "sport": "football",
        "source": f"scorexl.com (Sportmonks + The Odds API) + {src}" if has_sx else src,
        "generated_at": old.get("generated_at") if has_sx else dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "generated_at_free": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "note": (old.get("note") or "odds_goals: Mais/Menos golos do jogo todo (best = melhor odd, pinnacle = referência, onexbet = 1xBet). "
                 "overall = todos os jogos do campeonato; venue = casa em casa e visitante fora.")
                + " Jogos com origin=free: football-data.co.uk (números da época, só campeonato) + The Odds API (odds e resultados).",
        "fixtures": sorted(keep_fx + add_fx, key=lambda f: f.get("kickoff_maputo") or ""),
        "yesterday_results": keep_res + add_res,
        "errors": errors,
        "free_api_calls": CALLS, "odds_api_quota": QUOTA,
    }
    path.write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n")
    return out, len(add_fx), len(add_res)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", help="AAAA-MM-DD (vazio = hoje em Maputo)")
    ap.add_argument("--days", type=int, default=1)
    args = ap.parse_args()
    if not ODDS_KEY:
        ERRORS.append("THEODDSAPI_KEY em falta: sem jogos nem odds")
    start = dt.date.fromisoformat(args.date) if args.date else dt.datetime.now(MAPUTO).date()
    days = [start + dt.timedelta(days=i) for i in range(args.days)]
    data = collect(days)
    for code, L in data.items():
        print(f"{code}: {len(L['events'])} jogos com odds, {len(L['scores'])} em /scores, {len(L['fd'])} no CSV, "
              f"{len(L['map'])} equipas ligadas: " + "; ".join(f"{o} = {f}" for o, f in sorted(L["map"].items()) if o != f))
    total = 0
    for day in days:
        fixtures, results = build_day(day, data)
        path = ROOT / "data" / "football" / f"{day.isoformat()}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        out, nf, nr = merge(path, day, fixtures, results)
        with_1x = sum(1 for f in out["fixtures"] if any(o.get("onexbet") for o in f.get("odds_goals") or []))
        print(f"{path.relative_to(ROOT)}: +{nf} jogos e +{nr} resultados (free); total {len(out['fixtures'])} jogos, "
              f"{with_1x} com 1xBet, {len(out['errors'])} erros")
        total += nf
    print("créditos The Odds API:", QUOTA, "| chamadas:", CALLS)
    for e in ERRORS:
        print("ERRO:", e)
    if not ODDS_KEY or all(not L["events"] and not L["fd"] for L in data.values()):
        sys.exit("Nenhuma fonte respondeu")


if __name__ == "__main__":
    main()
