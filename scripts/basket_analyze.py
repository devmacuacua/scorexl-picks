#!/usr/bin/env python3
"""Analisa data/<liga>/<D>.json com os parâmetros de algos/params.json e propõe palpites.

Uso: python scripts/basket_analyze.py <liga> [--date AAAA-MM-DD] [--write]
  --write grava o rascunho em picks/<liga>/<D>.json (a tarefa revê lesões antes de publicar).

Modelo (ver algos/COMMON.md):
  margem esperada da casa M = w·M_mercado + (1−w)·M_modelo
    M_mercado = −(linha do Asian Handicap com odds Home/Away mais equilibradas)
    M_modelo  = s·(saldo/jogo casa − saldo/jogo fora) + hca,  s = n/(n+shrink_k)
  P(cobrir linha X do lado L) = Φ((M_L + X)/σ);  P(vitória) = Φ(M_L/σ)
  total esperado T = w·T_mercado + (1−w)·(média + s·(T_classificação − média)); P(Over N) = Φ((T−N)/(1.5σ))
Convenção api-sports: "Home N" = casa com handicap N; "Away N" = lado contrário (fora com −N).

Modelo "ridge" (params model="ridge", Euroliga desde 08/12/2026): M_modelo = r_casa − r_fora + hca_ajustado,
  ratings por mínimos quadrados ponderados com penalização (ridge_alpha), peso 0.5^(idade/ridge_half_days),
  épocas anteriores × ridge_prev_weight; hca estimado pelos dados. Jogos: data/meta/<liga>_history.json
  (épocas anteriores) + season_results do ficheiro do dia. Sem dados suficientes -> modelo da classificação.
Filtros por liga (sobrepõem common): min_odds, max_odds, ev_min; dog_points_min = linha mínima do mercado
  para considerar o azarão com pontos; dog_max_line = máximo de pontos recebidos pelo azarão.
Só biblioteca padrão.
"""
import argparse
import datetime as dt
import json
import math
import os
import sys
from zoneinfo import ZoneInfo

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
MAPUTO = ZoneInfo("Africa/Maputo")


def phi(x):
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def phi_inv(p):
    lo, hi = -10.0, 10.0
    for _ in range(80):
        mid = (lo + hi) / 2
        if phi(mid) < p:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def fnum(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def parse_ah(values):
    """{N: {"home": odd, "away": odd}} com N = handicap da casa."""
    lines = {}
    for v in values or []:
        parts = (v.get("value") or "").split()
        if len(parts) != 2:
            continue
        side, n, odd = parts[0].lower(), fnum(parts[1]), fnum(v.get("odd"))
        if side in ("home", "away") and n is not None and odd:
            lines.setdefault(n, {})[side] = odd
    return lines


def parse_ou(values):
    lines = {}
    for v in values or []:
        parts = (v.get("value") or "").split()
        if len(parts) != 2:
            continue
        side, n, odd = parts[0].lower(), fnum(parts[1]), fnum(v.get("odd"))
        if side in ("over", "under") and n is not None and odd:
            lines.setdefault(n, {})[side] = odd
    return lines


def balanced(lines, a, b):
    best = None
    for n, o in lines.items():
        if a in o and b in o:
            gap = abs(o[a] - o[b])
            if best is None or gap < best[0]:
                best = (gap, n, o)
    return best


def standings_map(rows):
    """Primeira entrada por equipa (época regular / grupo principal)."""
    out = {}
    for r in rows:
        t = r.get("team")
        if not t or t in out:
            continue
        n = r.get("played") or ((r.get("won") or 0) + (r.get("lost") or 0))
        if not n:
            continue
        out[t] = {"n": n, "won": r.get("won"), "lost": r.get("lost"),
                  "pf": r["points_for"] / n, "pa": r["points_against"] / n,
                  "net": (r["points_for"] - r["points_against"]) / n}
    return out


def solve(A, b):
    """Eliminação de Gauss com pivô parcial (sistemas pequenos)."""
    n = len(b)
    M = [row[:] + [b[i]] for i, row in enumerate(A)]
    for c in range(n):
        piv = max(range(c, n), key=lambda r: abs(M[r][c]))
        M[c], M[piv] = M[piv], M[c]
        if abs(M[c][c]) < 1e-12:
            continue
        for r in range(n):
            if r != c and M[r][c]:
                f = M[r][c] / M[c][c]
                M[r] = [x - f * y for x, y in zip(M[r], M[c])]
    return [M[i][n] / M[i][i] if abs(M[i][i]) > 1e-12 else 0.0 for i in range(n)]


def ridge_ratings(key, data, day, p):
    """{"ratings": {equipa: r}, "hca": h, "n": jogos usados} ou None."""
    games = []
    hist = os.path.join(ROOT, "data", "meta", f"{key}_history.json")
    cur = data.get("season_results") or []
    cur_season = str(data.get("season"))
    if os.path.exists(hist):
        hd = json.load(open(hist))
        for s, rows in hd.get("seasons", {}).items():
            prev = s != cur_season
            if not prev and cur:
                continue  # época atual vem do ficheiro do dia (mais fresca)
            for g in rows:
                if g.get("status") in ("FT", "AOT") and g.get("score_home") is not None:
                    games.append((g, prev))
    games += [(g, False) for g in cur]
    t0 = dt.datetime.fromisoformat(day + "T00:00")
    rows, n_cur = [], 0
    for g, prev in games:
        try:
            t = dt.datetime.fromisoformat(g["date"][:16])
        except (KeyError, ValueError):
            continue
        if t >= t0:
            continue
        age = (t0 - t).days
        w = 0.5 ** (age / p.get("ridge_half_days", 180)) * (p.get("ridge_prev_weight", 0.7) if prev else 1)
        if w > 1e-3:
            rows.append((g["home"], g["away"], g["score_home"] - g["score_away"], w))
            n_cur += 0 if prev else 1
    if len(rows) < 40 or n_cur < 20:
        return None
    teams = sorted({r[0] for r in rows} | {r[1] for r in rows})
    ix = {t: i for i, t in enumerate(teams)}
    k = len(teams) + 1
    A = [[0.0] * k for _ in range(k)]
    b = [0.0] * k
    for h, a, m, w in rows:
        x = {ix[h]: 1.0, ix[a]: -1.0, k - 1: 1.0}
        for i, xi in x.items():
            b[i] += w * xi * m
            for j, xj in x.items():
                A[i][j] += w * xi * xj
    for i in range(k - 1):
        A[i][i] += p.get("ridge_alpha", 4)
    beta = solve(A, b)
    return {"ratings": {t: beta[ix[t]] for t in teams}, "hca": beta[-1], "n": len(rows)}


def fmt_line(x):
    return f"{x:+g}"


def fair_curve(ah_sharp):
    """Probabilidade justa da CASA cobrir cada linha da casa (sem margem), a partir da casa de referência."""
    return {n: (1 / o["home"]) / (1 / o["home"] + 1 / o["away"])
            for n, o in ah_sharp.items() if "home" in o and "away" in o}


def consensus_curve(books, min_books=3):
    """Mediana, linha a linha, da probabilidade sem margem da CASA cobrir (todas as casas com a linha)."""
    per_line = {}
    for name, bets in books.items():
        for n, ph in fair_curve(parse_ah((bets or {}).get("Asian Handicap"))).items():
            if 0.05 < ph < 0.95:
                per_line.setdefault(n, []).append(ph)
    out = {}
    for n, v in per_line.items():
        if len(v) >= min_books:
            v = sorted(v)
            k = len(v)
            out[n] = v[k // 2] if k % 2 else (v[k // 2 - 1] + v[k // 2]) / 2
    nb = sum(1 for b in books.values() if parse_ah((b or {}).get("Asian Handicap")))
    return out, nb


def analyze_lean(key, day, data, c, p, write):
    """Modo "pinnacle_lean" (ACB v2, 08/12/2026; ver algos/<liga>.md).
    Mercado = linha justa da Pinnacle (sem margem); se faltar, a linha equilibrada da 1xBet sem margem.
    Modelo = classificação (saldo/jogo regredido + casa). Inclinação = modelo − mercado.
    Joga-se o lado para onde o modelo inclina (|inclinação| ≥ lean_min), na linha .5 da 1xBet com maior
    valor = P_justa(Pinnacle) × odd 1xBet, se valor ≥ value_min (+0.02 se a linha for interpolada).
    valor ≥ value_strong → "valor" (stake_value); senão "inclinacao" (stake_lean)."""
    st = standings_map(data.get("standings", []))
    sigma, hca, w = p["sigma"], p["hca"], p["w_market"]
    rid = ridge_ratings(key, data, day, p) if p.get("model") == "ridge" else None
    cands, avoid, games_out = [], [], []
    now = dt.datetime.now(MAPUTO)
    for g in data.get("games", []):
        h, a = g["home"], g["away"]
        match = f"{h} vs {a}"
        tip = dt.datetime.fromisoformat(g["tipoff_maputo"])
        if g.get("status") != "NS":
            avoid.append({"match": match, "reason": f"estado {g.get('status')}"}); continue
        if tip <= now:
            avoid.append({"match": match, "reason": "já começou"}); continue
        bets = (g.get("odds") or {}).get("bets") or {}
        book = (g.get("odds") or {}).get("bookmaker")
        ah = parse_ah(bets.get("Asian Handicap"))
        if book != "1xBet" or not ah:
            avoid.append({"match": match, "reason": "sem Asian Handicap da 1xBet"}); continue
        sharp = g.get("odds_sharp") or {}
        fair, ref = {}, None
        if p.get("ref") == "consensus":   # mediana sem margem de todas as casas (Euroliga v2)
            fair, nb = consensus_curve(g.get("odds_books") or {}, p.get("consensus_min_books", 3))
            ref = f"consenso de {nb} casas" if fair else None
        if not fair:
            fair = fair_curve(parse_ah((sharp.get("bets") or {}).get("Asian Handicap")))
            ref = sharp.get("bookmaker") if fair else None
        if not fair:   # sem Pinnacle: 1xBet sem margem
            fair = fair_curve(ah)
            ref = "1xBet sem margem"
        if not fair:
            avoid.append({"match": match, "reason": "sem linhas completas"}); continue
        main = min(fair, key=lambda n: abs(fair[n] - 0.5))
        m_mkt = sigma * phi_inv(fair[main]) - main       # margem justa da casa
        sh, sa = st.get(h), st.get(a)
        if rid and h in rid["ratings"] and a in rid["ratings"]:
            s, model_name = 1.0, "ridge"
            m_model = rid["ratings"][h] - rid["ratings"][a] + rid["hca"]
        elif sh and sa:
            s, model_name = min(sh["n"], sa["n"]) / (min(sh["n"], sa["n"]) + p["shrink_k"]), "classificacao"
            m_model = s * (sh["net"] - sa["net"]) + hca
        else:
            avoid.append({"match": match, "reason": "sem classificação das duas equipas"}); continue
        lean = m_model - m_mkt
        M = w * m_mkt + (1 - w) * m_model
        b2b = g.get("back_to_back") or {}
        side = "home" if lean > 0 else "away"
        team = h if side == "home" else a
        games_out.append({"match": match, "tipoff_maputo": g["tipoff_maputo"], "ref": ref,
                          "margin_market": round(m_mkt, 1), "margin_model": round(m_model, 1),
                          "lean": round(lean, 1), "margin_blend": round(M, 1), "shrink": round(s, 2),
                          "model": model_name})
        if abs(lean) < p["lean_min"]:
            avoid.append({"match": match, "reason": f"modelo de acordo com o mercado (casa {m_mkt:+.1f} vs modelo {m_model:+.1f}; inclinação {abs(lean):.1f} < {p['lean_min']})"}); continue
        if b2b.get(side):
            avoid.append({"match": match, "reason": f"{team} em back-to-back"}); continue
        best = None
        for n, o in ah.items():
            if n % 1 == 0 or side not in o:
                continue
            line = n if side == "home" else -n
            odd = o[side]
            if not (c["min_odds"] <= odd <= p["max_odds_lean"]):
                continue
            if line < 0 and -line > (p["max_line_home"] if side == "home" else p["max_line_away"]):
                continue
            interp = n not in fair
            ph = fair[n] if not interp else phi((m_mkt + n) / sigma)
            pr = ph if side == "home" else 1 - ph
            val = pr * odd
            need = p["value_min"] + (0.02 if interp else 0)
            pb = phi(((M if side == "home" else -M) + line) / sigma)
            if p.get("value_basis") == "blend":
                # Euroliga v2: a 1xBet fica ~5% abaixo do justo; decide P combinada (mercado+modelo) × odd,
                # com um travão no preço face ao justo (fair_min)
                if pb * odd < need or val < p.get("fair_min", 0.92):
                    continue
                key_ = (round(pb * odd, 3), line)
            elif val < need:
                continue
            else:
                key_ = (round(val, 3), line)
            if best is None or key_ > best[0]:
                best = (key_, dict(match=match, tipoff_maputo=tip.isoformat(timespec="seconds"), game_id=g["id"],
                                   bookmaker=book, market="handicap", selection=f"{team} {fmt_line(line)}",
                                   side=side, line=line, odds_ref=odd, win_prob=round(pr, 3),
                                   win_prob_blend=round(pb, 3), valor=round(val, 3), interpolada=interp,
                                   ev=round(val, 3)))
        if not best:
            avoid.append({"match": match, "reason": f"{team} (inclinação {lean:+.1f}) sem linha .5 da 1xBet 1.80-{p['max_odds_lean']} com valor ≥ {p['value_min']} vs {ref}"}); continue
        x = best[1]
        strong = x["valor"] >= p["value_strong"]
        x.update(strategy="valor" if strong else "inclinacao",
                 stake_units=p["stake_value"] if strong else p["stake_lean"], confidence="media" if strong else "baixa",
                 min_odds=max(c["min_odds"], round((p["value_min"] + (0.02 if x["interpolada"] else 0)) / x["win_prob"] + 0.005, 2)))
        if p.get("value_basis") == "blend":
            x["valor_combinado"] = round(x["win_prob_blend"] * x["odds_ref"], 3)
            x["min_odds"] = max(c["min_odds"], round(max((p["value_min"] + (0.02 if x["interpolada"] else 0)) / x["win_prob_blend"],
                                                         p.get("fair_min", 0.92) / x["win_prob"]) + 0.005, 2))
        x["reason"] = (f"Mercado justo ({ref}) casa {m_mkt:+.1f}; modelo {model_name} {m_model:+.1f} (inclinação {lean:+.1f} para {team}). "
                       f"P justa {x['win_prob']:.1%} × {x['odds_ref']} = valor {x['valor']}"
                       f"{' (linha interpolada)' if x['interpolada'] else ''}; P combinada {x['win_prob_blend']:.1%}"
                       f"{(' × odd = ' + str(x['valor_combinado'])) if 'valor_combinado' in x else ''}.")
        cands.append(x)
    cands.sort(key=lambda x: (-x["valor"], -abs(x["win_prob_blend"])))
    picks = cands[:c["max_picks"]]
    for x in cands[c["max_picks"]:]:
        avoid.append({"match": x["match"], "reason": f"reserva: {x['selection']} @{x['odds_ref']} valor {x['valor']} (máx. palpites)"})
    out = {"date": day, "sport": p["name"], "league_key": key, "rules": p.get("rules_version"),
           "note": f"Rascunho automático (generated_at dos dados {data.get('generated_at')}). Falta rever lesões.",
           "picks": picks, "avoid": avoid}
    if write:
        dst = os.path.join(ROOT, "picks", key, f"{day}.json")
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        json.dump(out, open(dst, "w"), ensure_ascii=False, indent=2)
    return out, games_out


def analyze(key, day, write=False):
    params = json.load(open(os.path.join(ROOT, "algos", "params.json")))
    p = params[key]
    c = dict(params["common"], **{k: p[k] for k in ("min_odds", "max_odds", "ev_min") if k in p})
    path = os.path.join(ROOT, "data", key, f"{day}.json")
    if not os.path.exists(path):
        sys.exit(f"falta {path}")
    data = json.load(open(path))
    if p.get("mode") == "pinnacle_lean":
        return analyze_lean(key, day, data, c, p, write)
    st = standings_map(data.get("standings", []))
    sigma, hca, w = p["sigma"], p["hca"], p["w_market"]
    rid = ridge_ratings(key, data, day, p) if p.get("model") == "ridge" else None
    cands, avoid, games_out = [], [], []
    now = dt.datetime.now(MAPUTO)

    for g in data.get("games", []):
        h, a = g["home"], g["away"]
        match = f"{h} vs {a}"
        tip = dt.datetime.fromisoformat(g["tipoff_maputo"])
        if g.get("status") != "NS":
            avoid.append({"match": match, "reason": f"estado {g.get('status')}"})
            continue
        if tip <= now:
            avoid.append({"match": match, "reason": "já começou"})
            continue
        bets = (g.get("odds") or {}).get("bets") or {}
        book = (g.get("odds") or {}).get("bookmaker")
        ml = {x["value"].lower(): fnum(x["odd"]) for x in bets.get("Home/Away", []) if fnum(x.get("odd"))}
        if not ml.get("home") or not ml.get("away"):
            avoid.append({"match": match, "reason": "sem odds; a rever (entra se houver odds 1.80-2.00 com P×odd ≥ 1.03)"})
            continue
        ph = (1 / ml["home"]) / (1 / ml["home"] + 1 / ml["away"])
        ah = parse_ah(bets.get("Asian Handicap"))
        bal = balanced(ah, "home", "away")
        m_mkt = -bal[1] if bal else sigma * phi_inv(ph)
        sh, sa = st.get(h), st.get(a)
        if sh and sa:
            s = min(sh["n"], sa["n"]) / (min(sh["n"], sa["n"]) + p["shrink_k"])
            m_model = s * (sh["net"] - sa["net"]) + hca
            if rid and h in rid["ratings"] and a in rid["ratings"]:
                m_model = rid["ratings"][h] - rid["ratings"][a] + rid["hca"]
            t_raw = (sh["pf"] + sa["pa"]) / 2 + (sa["pf"] + sh["pa"]) / 2
            t_model = p["avg_total"] + s * (t_raw - p["avg_total"])
        else:
            s, m_model, t_model = 0, m_mkt, None
        M = w * m_mkt + (1 - w) * m_model
        ou = parse_ou(bets.get("Over/Under"))
        obal = balanced(ou, "over", "under")
        t_mkt = obal[1] if obal else None
        T = (w * t_mkt + (1 - w) * t_model) if (t_mkt is not None and t_model is not None) else None
        b2b = g.get("back_to_back") or {}
        info = {"match": match, "tipoff_maputo": g["tipoff_maputo"], "p_home_market": round(ph, 3),
                "home_line_market": bal[1] if bal else None, "margin_market": round(m_mkt, 1),
                "margin_model": round(m_model, 1), "margin_blend": round(M, 1),
                "p_home_blend": round(phi(M / sigma), 3), "total_market": t_mkt,
                "total_model": round(t_model, 1) if t_model else None, "total_blend": round(T, 1) if T else None,
                "back_to_back": b2b, "shrink": round(s, 2),
                "model": "ridge" if (rid and h in rid["ratings"] and a in rid["ratings"]) else "classificacao"}
        games_out.append(info)

        fav = "home" if M >= 0 else "away"
        fav_team, dog_team = (h, a) if fav == "home" else (a, h)
        m_fav = abs(M)
        p_fav = phi(m_fav / sigma)
        base = {"match": match, "tipoff_maputo": tip.isoformat(timespec="seconds"),
                "game_id": g["id"], "bookmaker": book}
        game_c = []
        # handicap do favorito
        why = []
        if p_fav < p["fav_min"]:
            why.append(f"favorito {fav_team} {p_fav:.0%} < {p['fav_min']:.0%}")
        if b2b.get(fav):
            why.append(f"{fav_team} em back-to-back")
        if not why:
            maxl = p["max_line_home"] if fav == "home" else p["max_line_away"]
            for n, o in ah.items():
                line = n if fav == "home" else -n   # handicap do favorito
                odd = o.get(fav)
                if odd is None or line >= 0 or -line > maxl or not (c["min_odds"] <= odd <= c["max_odds"]):
                    continue
                pr = phi((m_fav + line) / sigma)
                ev = pr * odd
                if ev >= c["ev_min"]:
                    game_c.append(dict(base, market="handicap", selection=f"{fav_team} {fmt_line(line)}",
                                       side=fav, line=line, odds_ref=odd, win_prob=round(pr, 3), ev=round(ev, 3)))
        # azarão com pontos (ex.: GBL contra Olympiacos/Panathinaikos)
        if p.get("dog_points_min") is not None and bal and abs(bal[1]) >= p["dog_points_min"]:
            dog = "away" if fav == "home" else "home"
            for n, o in ah.items():
                line = n if dog == "home" else -n
                odd = o.get(dog)
                if odd is None or line <= 0 or line > p.get("dog_max_line", 99) or not (c["min_odds"] <= odd <= c["max_odds"]):
                    continue
                pr = phi((line - m_fav) / sigma)
                ev = pr * odd
                if ev >= c["ev_min"]:
                    game_c.append(dict(base, market="handicap", selection=f"{dog_team} {fmt_line(line)}",
                                       side=dog, line=line, odds_ref=odd, win_prob=round(pr, 3), ev=round(ev, 3)))
        # moneyline da equipa da casa (jogos equilibrados com vantagem do modelo)
        odd = ml["home"]
        if c["min_odds"] <= odd <= c["max_odds"] and not b2b.get("home"):
            pr = phi(M / sigma)
            ev = pr * odd
            if ev >= p["ml_ev_min"]:
                game_c.append(dict(base, market="moneyline", selection=f"{h} (vitória)", side="home", line=0,
                                   odds_ref=odd, win_prob=round(pr, 3), ev=round(ev, 3)))
        # Overs
        if p.get("overs") and T is not None and t_mkt is not None and T - t_mkt >= 0 and \
                (t_model - t_mkt) >= c["over_margin_min"]:
            for n, o in ou.items():
                odd = o.get("over")
                if odd is None or n % 1 == 0 or not (c["min_odds"] <= odd <= c["max_odds"]):
                    continue
                pr = phi((T - n) / (1.5 * sigma))
                ev = pr * odd
                if ev >= c["ev_min"]:
                    game_c.append(dict(base, market="total_over", selection=f"Over {n:g}", side="total", line=n,
                                       odds_ref=odd, win_prob=round(pr, 3), ev=round(ev, 3)))
        if game_c:
            best = max(game_c, key=lambda x: (x["ev"], x["win_prob"]))
            best["reason"] = (f"Mercado {fav_team} {abs(m_mkt):.1f} pts (P casa {ph:.0%}); modelo {m_model:+.1f} "
                              f"(casa, {info['model']}); combinado {M:+.1f}, σ {sigma}. P {best['win_prob']:.0%} × {best['odds_ref']} = {best['ev']}.")
            if best["market"] == "total_over":
                best["reason"] = f"Total mercado {t_mkt}, modelo {t_model:.1f}, combinado {T:.1f}. P {best['win_prob']:.0%} × {best['odds_ref']} = {best['ev']}."
            cands.append(best)
        else:
            avoid.append({"match": match, "reason": "; ".join(why) or
                          f"sem linha 1.80-2.00 com P×odd ≥ {c['ev_min']} (mercado {fav_team} {abs(m_mkt):.1f}, combinado {m_fav:.1f})"})

    cands.sort(key=lambda x: -x["ev"])
    picks, n_main, n_over = [], 0, 0
    for x in cands:
        if x["market"] == "total_over":
            if n_over >= c["max_overs"]:
                avoid.append({"match": x["match"], "reason": f"reserva: {x['selection']} @{x['odds_ref']} (máx. Overs)"}); continue
            n_over += 1
        else:
            if n_main >= c["max_picks"]:
                avoid.append({"match": x["match"], "reason": f"reserva: {x['selection']} @{x['odds_ref']} (máx. palpites)"}); continue
            n_main += 1
        x.update(min_odds=max(c["min_odds"], round(1 / x["win_prob"] + 0.005, 2)),
                 confidence="media", stake_units=c["stake"])
        picks.append(x)

    out = {"date": day, "sport": p["name"], "league_key": key,
           "note": f"Rascunho automático (generated_at dos dados {data.get('generated_at')}). Falta rever lesões.",
           "picks": picks, "avoid": avoid}
    if write:
        dst = os.path.join(ROOT, "picks", key, f"{day}.json")
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        json.dump(out, open(dst, "w"), ensure_ascii=False, indent=2)
    return out, games_out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("league")
    ap.add_argument("--date", default=dt.datetime.now(MAPUTO).date().isoformat())
    ap.add_argument("--write", action="store_true")
    a = ap.parse_args()
    out, games = analyze(a.league, a.date, a.write)
    print(json.dumps({"games": games, "draft": out}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
