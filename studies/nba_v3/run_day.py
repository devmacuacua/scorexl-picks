#!/usr/bin/env python3
"""NBA v3, one day: BEST / SECONDARY / NO BET for a day of the archive (default: the last).

  python3 -I studies/nba_v3/run_day.py [--day AAAA-MM-DD] [--json out.json]

The models are fitted walk-forward on every earlier day first, exactly as in the backtest.
While config.json says validated=false this output is for the shadow log, never for real stakes.
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
from nbav3.data import load_archive  # noqa: E402
from nbav3.engine import Engine, by_day  # noqa: E402
from nbav3.select import load_config  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--day")
    ap.add_argument("--json")
    a = ap.parse_args()
    cfg = load_config()
    games = load_archive()
    days = by_day(games)
    target = a.day or list(days)[-1]
    eng = Engine(cfg)
    out = None
    for d, gs in days.items():
        out = eng.run_day(d, gs, games)
        if d == target:
            break
    res = {"day": out.day, "validated": cfg["validated"], "mode": "real" if cfg["validated"] else "shadow",
           "best": [e.as_dict() for e in out.best], "secondary": [e.as_dict() for e in out.secondary],
           "no_bet": [e.as_dict() for e in out.rejected], "skipped": out.skipped}
    print(f"NBA v3 — {out.day} ({res['mode']})")
    for name, key in (("BEST PICKS OF THE DAY", "best"), ("SECONDARY OPPORTUNITIES", "secondary"), ("NO BET / REJECTED", "no_bet")):
        print(f"\n== {name} ({len(res[key])})")
        for e in res[key]:
            print(f"  {e['game']}: {e['selection']} @{e['odds']:.2f}  P {e['p_model']:.1%} vs mercado {e['p_market']:.1%}  "
                  f"valor {e['ev']:.3f}  vantagem {e['edge']:+.1%}  [{e['confidence']}]")
            if e["rejected_because"]:
                print(f"     rejeitado: {e['rejected_because']}")
            else:
                for r in e["reasons"]:
                    print(f"     + {r}")
                for r in e["risks"]:
                    print(f"     ! {r}")
    if not res["best"] and not res["secondary"]:
        print("\nNO BET: nenhuma oportunidade passa os critérios.")
    for s in out.skipped:
        print(f"  (sem análise) {s}")
    if a.json:
        with open(a.json, "w") as f:
            json.dump(res, f, indent=1, ensure_ascii=False)


if __name__ == "__main__":
    main()
