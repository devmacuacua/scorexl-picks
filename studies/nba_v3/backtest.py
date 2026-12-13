#!/usr/bin/env python3
"""NBA v3 backtest: chronological, out of sample, against the market and against v2.

  python3 -I studies/nba_v3/backtest.py            # the scorexl-picks archive
  python3 -I studies/nba_v3/backtest.py --json out.json

Every day is predicted with models fitted only on earlier days (engine.py). Reports:
  - selected picks (BEST / SECONDARY): W-L-P, hit rate, ROI at flat stake, by market, tier, confidence;
  - probability quality on every graded candidate with a Pinnacle reference: Brier and log loss of
    the ensemble against the market's own no-margin probability (does the model add anything?);
  - the threshold grid: the same days re-selected under other gates (sensitivity, not tuning);
  - v2: the production picks of the same days (results/nba) for comparison;
  - CLV: not measurable on this archive (one odds snapshot per game) — the shadow run stores more.
"""
import argparse
import glob
import json
import os
import sys
from collections import defaultdict

sys.path.insert(0, os.path.dirname(__file__))
from nbav3.candidates import grade  # noqa: E402
from nbav3.data import load_archive  # noqa: E402
from nbav3.engine import Engine  # noqa: E402
from nbav3.select import choose, load_config  # noqa: E402
from nbav3.stats import brier, log_loss  # noqa: E402

RESULTS = os.path.join(os.path.dirname(__file__), "..", "..", "results", "nba")


def settle(entries):
    rows = []
    for e in entries:
        st = grade(e.c)
        if st is None:
            continue
        profit = (e.c.odd - 1) if st == "win" else -1.0 if st == "loss" else 0.0
        rows.append({"day": e.c.game.day, "market": e.c.market, "tier": e.tier, "confidence": e.confidence,
                     "selection": e.c.label, "match": e.c.game.match, "odds": e.c.odd, "p": e.c.p_win,
                     "p_market": e.c.p_market, "ev": e.c.ev, "status": st, "profit": profit})
    return rows


def summary(rows):
    n = len(rows)
    w = sum(r["status"] == "win" for r in rows)
    l = sum(r["status"] == "loss" for r in rows)
    p = sum(r["profit"] for r in rows)
    return {"bets": n, "wins": w, "losses": l, "pushes": n - w - l, "hit": w / (w + l) if w + l else None,
            "profit": round(p, 3), "roi": p / n if n else None}


def fmt(s):
    hit = f"{s['hit']:.0%}" if s["hit"] is not None else "-"
    roi = f"{s['roi']:+.1%}" if s["roi"] is not None else "-"
    return f"{s['bets']:3d} apostas  {s['wins']}-{s['losses']}-{s['pushes']}  acerto {hit:>4}  lucro {s['profit']:+6.2f}u  ROI {roi}"


def v2_record(days):
    rows = []
    for f in sorted(glob.glob(os.path.join(RESULTS, "2*.json"))):
        d = json.load(open(f))
        if d["date"] not in days:
            continue
        for r in d["results"]:
            if r.get("status") in ("win", "loss", "push"):
                stake = r.get("stake_units") or 0
                rows.append({"status": r["status"], "profit": (r.get("profit_units") or 0) / stake if stake else 0.0})
    return summary(rows)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", help="write the full report here")
    a = ap.parse_args()
    cfg = load_config()
    games = load_archive()
    eng = Engine(cfg)
    outs = eng.run(games)
    warm = cfg["warmup_days"]
    test = outs[warm:]
    days = {o.day for o in test}
    print(f"NBA v3 backtest — {len(games)} jogos, {len(outs)} dias; teste fora da amostra em {len(test)} dias "
          f"({test[0].day} → {test[-1].day}), {warm} dias de aquecimento")
    print(f"ensemble no fim: β margem {test[-1].fit.beta_margin}, β total {test[-1].fit.beta_total}, "
          f"σ margem {test[-1].fit.sigma_margin:.1f}, σ total {test[-1].fit.sigma_total:.1f}, calibração {test[-1].fit.calib}")

    picks = settle([e for o in test for e in o.best + o.secondary])
    print("\n== Palpites selecionados (stake fixo 1u)")
    print("  TOTAL            " + fmt(summary(picks)))
    for key in ("market", "tier", "confidence"):
        groups = defaultdict(list)
        for r in picks:
            groups[r[key]].append(r)
        for k, rs in sorted(groups.items()):
            print(f"  {key} {k:<10} " + fmt(summary(rs)))
    nobet = sum(1 for o in test if not o.best and not o.secondary)
    print(f"  dias sem nenhum palpite (NO BET): {nobet} de {len(test)}")

    print("\n== Qualidade das probabilidades (candidatos com Pinnacle, sem pushes)")
    ps, pm, ys = [], [], []
    for o in test:
        for c in o.candidates:
            st = grade(c)
            if c.sharp and st in ("win", "loss"):
                ps.append(c.p_win / (1 - c.p_push))
                pm.append(c.p_market)
                ys.append(1 if st == "win" else 0)
    if ys:
        print(f"  {len(ys)} probabilidades; Brier modelo {brier(ps, ys):.4f} vs mercado {brier(pm, ys):.4f}; "
              f"log loss modelo {log_loss(ps, ys):.4f} vs mercado {log_loss(pm, ys):.4f}  (menor = melhor)")

    print("\n== Sensibilidade aos limiares (mesmos dias, só a seleção muda)")
    grid = []
    for ev in (1.00, 1.02, 1.03, 1.05, 1.08):
        for sharp in (True, False):
            for agree in (True, False):
                c2 = {**cfg, "ev_secondary": ev, "require_sharp": sharp, "require_agreement": agree,
                      "max_secondary": 99, "max_best": 99}
                sel = []
                for o in test:
                    b, s, _ = choose(o.candidates, o.projs, c2, o.fit.n)
                    sel += b + s
                sm = summary(settle(sel))
                grid.append({"ev_min": ev, "require_sharp": sharp, "require_agreement": agree, **sm})
                print(f"  valor≥{ev:.2f} pinnacle={'sim' if sharp else 'não'} concordância={'sim' if agree else 'não'}  " + fmt(sm))

    v2 = v2_record(days)
    print("\n== v2 em produção nos mesmos dias (ROI por unidade apostada)")
    print("  v2               " + fmt(v2))
    print("\n== CLV: não mensurável neste arquivo (uma só leitura de odds por jogo); o shadow guarda as linhas ao longo do dia.")

    if a.json:
        with open(a.json, "w") as f:
            json.dump({"picks": picks, "summary": summary(picks), "grid": grid, "v2": v2,
                       "brier": {"model": brier(ps, ys), "market": brier(pm, ys)} if ys else None}, f, indent=1, default=str)


if __name__ == "__main__":
    main()
